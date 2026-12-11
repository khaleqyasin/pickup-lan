import hashlib
import tempfile
import time
import unittest
from pathlib import Path

from aiohttp.test_utils import TestClient, TestServer

from pickup import LIMIT, Receiver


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
        return await self.client.post(
            self.url + "/begin",
            headers=self.token,
            json={"digest": self.digest, "size": len(data), "name": name},
        )

    async def send(self, data, offset=0):
        return await self.client.post(
            f"{self.url}/chunk/{self.digest}/{offset}", headers=self.token, data=data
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
        self.assertEqual((self.folder / "example.txt").read_bytes(), b"example")
        duplicate = await (await self.begin(b"example", "other.txt")).json()
        self.assertTrue(duplicate["done"])
        self.assertFalse((self.folder / "other.txt").exists())

    async def test_wrong_content(self):
        await self.control("approve", self.code)
        await self.begin(b"one")
        self.assertEqual((await self.send(b"two")).status, 409)
        self.assertFalse((self.folder / "example.txt").exists())

    async def test_safe_paths_and_conflicts(self):
        await self.control("approve", self.code)
        (self.folder / "example.txt").write_bytes(b"first")
        await self.begin(b"second")
        await self.send(b"second")
        self.assertEqual((self.folder / "example (1).txt").read_bytes(), b"second")
        self.assertEqual((self.folder / "example.txt").read_bytes(), b"first")
        res = await self.begin(b"", "../empty.txt")
        name = (await res.json())["name"]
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
            json={"digest": "a" * 64, "size": LIMIT + 1, "name": "big"},
        )
        self.assertEqual(res.status, 400)
        await self.begin(b"unfinished")
        await self.send(b"un")
        await self.control("close")
        self.assertEqual(list(self.folder.iterdir()), [])
