import asyncio
import hashlib
import sys
import tempfile
import time
import unittest
import uuid
from pathlib import Path

from aiohttp.test_utils import TestClient, TestServer

from pickup import CHECKPOINT, LIMIT, Receiver


class ReceiverTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.server = Receiver(self.folder, local=True)
        self.admin = TestClient(TestServer(self.server.desktop()))
        await self.admin.start_server()
        self.addAsyncCleanup(self.admin.close)
        self.addAsyncCleanup(self.server.close)
        result = await self.control("open")
        self.assertEqual(result.status, 200)
        self.url = "http://127.0.0.1:" + str(self.server.runner.addresses[0][1])
        self.client = self.admin.session
        self.invite = self.server.invite
        res = await self.client.post(
            self.url + "/pair", headers={"X-Pickup": self.invite}
        )
        pair = await res.json()
        self.token = {"X-Pickup": pair["token"]}
        self.code = pair["code"]

    async def control(self, action, code=""):
        return await self.admin.post(
            "/control",
            headers={"X-Pickup": self.server.secret},
            json={"action": action, "ip": "127.0.0.1", "code": code},
        )

    async def begin(self, data, name="example.txt"):
        self.digest = hashlib.sha256(data).hexdigest()
        self.upload = hashlib.sha256(name.encode() + data).hexdigest()
        return await self.client.post(
            self.url + "/begin",
            headers=self.token,
            json={
                "digest": self.digest,
                "size": len(data),
                "name": name,
                "id": self.upload,
                "sample": hashlib.sha256(data[:65536]).hexdigest(),
            },
        )

    async def finish(self):
        return await self.client.post(
            f"{self.url}/finish/{self.upload}",
            headers=self.token,
            json={"digest": self.digest},
        )

    async def send(self, data, offset=0):
        return await self.client.post(
            f"{self.url}/chunk/{self.upload}/{offset}", headers=self.token, data=data
        )

    async def test_one_time_invite_and_approval(self):
        res = await self.client.post(
            self.url + "/pair", headers={"X-Pickup": self.invite}
        )
        self.assertEqual(res.status, 403)
        self.assertEqual((await self.control("approve", "wrong")).status, 409)
        self.assertEqual((await self.begin(b"demo")).status, 403)
        self.assertEqual((await self.admin.post("/control")).status, 403)

    async def test_interrupt_resume_and_skip(self):
        await self.control("approve", self.code)
        await self.begin(b"example")
        await self.send(b"exa")
        self.assertEqual((await self.send(b"exa")).status, 409)
        state = await (await self.begin(b"example")).json()
        self.assertEqual(state["offset"], 3)
        await self.send(b"mple", 3)
        self.assertFalse((self.folder / "example.txt").exists())
        self.assertEqual((await self.finish()).status, 200)
        self.assertEqual((await self.finish()).status, 200)
        self.assertEqual((self.folder / "example.txt").read_bytes(), b"example")
        duplicate = await (await self.begin(b"example", "other.txt")).json()
        self.assertTrue(duplicate["done"])
        self.assertFalse((self.folder / "other.txt").exists())

    async def test_wrong_content(self):
        await self.control("approve", self.code)
        await self.begin(b"one")
        await self.send(b"two")
        self.assertEqual((await self.finish()).status, 409)
        self.assertFalse(self.server.files)
        self.assertFalse((self.folder / "example.txt").exists())

    async def test_safe_paths_and_conflicts(self):
        await self.control("approve", self.code)
        (self.folder / "example.txt").write_bytes(b"first")
        await self.begin(b"second")
        await self.send(b"second")
        await self.finish()
        self.assertEqual((self.folder / "example (1).txt").read_bytes(), b"second")
        self.assertEqual((self.folder / "example.txt").read_bytes(), b"first")
        await self.begin(b"", "../empty.txt")
        name = (await (await self.finish()).json())["name"]
        self.assertEqual(Path(name).name, name)
        self.assertEqual((self.folder / name).read_bytes(), b"")

    async def test_expired_session(self):
        await self.control("approve", self.code)
        self.server.deadline = time.monotonic() - 1
        self.assertEqual((await self.begin(b"test")).status, 403)

    async def test_quota_and_partial_cleanup(self):
        await self.control("approve", self.code)
        res = await self.client.post(
            self.url + "/begin",
            headers=self.token,
            json={"id": "a" * 64, "sample": "b" * 64, "size": LIMIT + 1, "name": "big"},
        )
        self.assertEqual(res.status, 400)
        await self.begin(b"unfinished")
        await self.send(b"un")
        await self.control("close")
        self.assertEqual(list(self.folder.iterdir()), [])

    async def test_checkpoint_survives_socket_loss(self):
        await self.control("approve", self.code)
        data = b"x" * CHECKPOINT + b"end"
        await self.begin(data)
        # Close a real localhost connection in the middle of the request body.
        port = self.server.runner.addresses[0][1]
        _, writer = await asyncio.open_connection("127.0.0.1", port)
        try:
            headers = (
                f"POST /chunk/{self.upload}/0 HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n"
                f"X-Pickup: {self.server.phone}\r\nContent-Length: {len(data)}\r\n\r\n"
            )
            writer.write(headers.encode() + data[:-1])
            await writer.drain()
            item = self.server.files[self.upload]
            for _ in range(200):
                if item.offset:
                    break
                await asyncio.sleep(0.01)
            self.assertEqual(item.offset, CHECKPOINT)
            self.assertEqual((await self.send(b"end", CHECKPOINT)).status, 409)
        finally:
            writer.close()
            await writer.wait_closed()
        for _ in range(200):
            if not item.busy:
                break
            await asyncio.sleep(0.01)
        state = await (await self.begin(data)).json()
        self.assertEqual(state["offset"], CHECKPOINT)
        self.assertEqual((await self.send(b"end", CHECKPOINT)).status, 200)
        self.assertEqual((await self.finish()).status, 200)
        self.assertEqual((self.folder / "example.txt").read_bytes(), data)

    async def test_first_block_is_not_identity(self):
        await self.control("approve", self.code)
        for suffix in (b"a", b"b"):
            data = b"z" * 65536 + suffix
            await self.begin(data)
            self.assertEqual((await self.finish()).status, 409)
            self.assertEqual((await self.send(data + b"!")).status, 400)
            self.assertEqual((await self.send(data)).status, 200)
            self.assertEqual((await self.finish()).status, 200)
        self.assertEqual(len(self.server.completed), 2)
        self.assertEqual((self.folder / "example (1).txt").read_bytes(), data)

    async def test_approval_and_size_checks_apply_to_finish(self):
        await self.control("approve", self.code)
        await self.begin(b"test")
        await self.send(b"test")
        bad = await self.client.post(f"{self.url}/finish/{self.upload}", json={})
        self.assertEqual(bad.status, 403)
        self.server.deadline = time.monotonic() - 1
        self.assertEqual((await self.finish()).status, 403)
        await self.control("close")
        self.assertEqual(list(self.folder.iterdir()), [])


@unittest.skipUnless(sys.platform == "win32", "Windows-only tray behavior")
class InstanceTests(unittest.TestCase):
    def test_second_launch_notifies_first(self):
        from windows_app import DashboardEvent

        name = "Local\\PickupLAN.Test." + uuid.uuid4().hex
        first = DashboardEvent(name)
        self.addCleanup(first.close)
        second = DashboardEvent(name)
        self.addCleanup(second.close)
        self.assertFalse(first.existing)
        self.assertTrue(second.existing)
        self.assertTrue(second.signal(second.handle))
        self.assertEqual(first.wait(first.handle, 0), 0)
        self.assertEqual(first.wait(first.handle, 0), 258)
