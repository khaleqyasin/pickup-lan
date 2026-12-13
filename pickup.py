"""Pickup LAN - receive browser uploads on a trusted network."""

import argparse
import asyncio
import hashlib
import ipaddress
import os
import re
import secrets
import shutil
import socket
import sys
import tempfile
import time
import webbrowser
from pathlib import Path

import psutil
import segno
from aiohttp import web

PACKAGED_WINDOWS = sys.platform == "win32" and getattr(sys, "frozen", False)
if PACKAGED_WINDOWS:
    import windows_app

WEB = Path(__file__).resolve().parent / "web"
VERSION = "0.2.0"
CHUNK = 8 * 1024 * 1024
CHECKPOINT = 256 * 1024
LIMIT = 16 * 1024**3
MAX_FILES = 500
IDLE = 30 * 60
NETWORKS = [
    ipaddress.ip_network(s) for s in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")
]


def addresses():
    candidates = set()
    for interface in psutil.net_if_addrs().values():
        for entry in interface:
            if entry.family != socket.AF_INET:
                continue
            if any(ipaddress.ip_address(entry.address) in net for net in NETWORKS):
                candidates.add(entry.address)
    return sorted(candidates)


def safe_name(name):
    if not isinstance(name, str):
        raise web.HTTPBadRequest(text="Missing filename.")
    name = re.sub(r'[\x00-\x1f<>:"/\\|?*\u202a-\u202e\u2066-\u2069]', "_", name).strip(
        " ."
    )
    if (
        not name
        or len(name.encode("utf-8", errors="replace")) > 180
        or not name.isprintable()
    ):
        raise web.HTTPBadRequest(text="Choose a shorter filename.")
    if re.match(r"^(aux|con|prn|nul|com\d|lpt\d)(\.|$)", name, re.IGNORECASE):
        name = "_" + name
    return name


def publish(part, folder, name):
    """Create the final name atomically, never overwriting an existing file."""
    path = Path(name)
    for i in range(10000):
        dest = folder / (name if not i else f"{path.stem} ({i}){path.suffix}")
        try:
            if sys.platform == "win32":
                # Windows rename fails if dest exists, including on exFAT.
                part.rename(dest)
                return dest.name
            os.link(part, dest)
        except FileExistsError:
            continue
        part.unlink(missing_ok=True)
        return dest.name
    raise web.HTTPConflict(text="Too many files with the same name.")


class Upload:
    def __init__(self, path, name, size, sample):
        self.sample = sample
        self.busy = False
        self.path = path
        self.name = name
        self.size = size
        self.offset = 0
        self.started = time.monotonic()
        self.elapsed = 0.0
        self.hasher = hashlib.sha256()
        self.done = False

    def info(self):
        return {
            "name": self.name,
            "size": self.size,
            "offset": self.offset,
            "done": self.done,
            "elapsed": self.elapsed,
        }

    def write(self, output, data):
        if output.write(data) != len(data):
            raise OSError("Short write")
        self.hasher.update(data)
        self.offset += len(data)
        self.elapsed = time.monotonic() - self.started


@web.middleware
async def headers(request, handler):
    try:
        response = await handler(request)
    except web.HTTPException as exc:
        response = web.Response(status=exc.status, text=exc.text)
    except ConnectionResetError:
        response = web.Response(status=408, text="Connection interrupted.")
    except OSError:
        response = web.Response(
            status=507, text="Check disk space and folder permissions."
        )
    response.headers.update(
        {
            "Content-Security-Policy": "default-src 'self'; img-src 'self' data:; frame-ancestors 'none'; base-uri 'none'",
            "X-Content-Type-Options": "nosniff",
            "Referrer-Policy": "no-referrer",
            "Cache-Control": "no-store",
        }
    )
    if isinstance(response, web.FileResponse) and request.path in {
        "/file.png",
        "/pickup.png",
        "/folder.png",
        "/sha256.js",
        "/hash-worker.js",
    }:
        response.headers["Cache-Control"] = "private, max-age=300"
    return response


def app_for(page, scripts):
    app = web.Application(middlewares=[headers], client_max_size=4096)

    async def static(request):
        return web.FileResponse(WEB / (request.path[1:] or page))

    for asset in [
        "",
        "style.css",
        "meadow.png",
        "pickup.ico",
        "pickup.png",
        "folder.png",
        "mail.png",
        "scan.png",
        "file.png",
        *scripts,
    ]:
        app.router.add_get("/" + asset, static)
    return app


async def serve(app, address):
    runner = web.AppRunner(app, access_log=None, shutdown_timeout=2)
    await runner.setup()
    try:
        await web.TCPSite(runner, address, 0).start()
    except Exception:
        await runner.cleanup()
        raise
    return runner, f"http://{address}:{runner.addresses[0][1]}"


class Receiver:
    def __init__(self, folder, local=False):
        self.folder = folder
        self.local = local
        self.secret = secrets.token_urlsafe(32)
        self.stopped = asyncio.Event()
        self.lock = asyncio.Lock()
        self.runner = None
        self.session = None
        self.files = {}
        self.completed = {}
        self.writes = set()
        self.invite = self.phone = self.code = self.qr = ""
        self.approved = False
        self.deadline = 0

    def desktop(self):
        app = app_for("desktop.html", ["desktop.js"])
        app.router.add_post("/control", self.control)
        return app

    def mobile(self):
        app = app_for("phone.html", ["phone.js", "sha256.js", "hash-worker.js"])
        app.router.add_post("/pair", self.pair)
        app.router.add_post("/status", self.status)
        app.router.add_post("/begin", self.begin)
        app.router.add_post("/chunk/{upload}/{offset}", self.chunk)
        app.router.add_post("/finish/{upload}", self.finish)
        return app

    async def close(self):
        self.invite = self.phone = self.code = self.qr = ""
        self.approved = False
        if self.runner:
            await self.runner.cleanup()
            self.runner = None
        if self.writes:
            await asyncio.gather(*self.writes, return_exceptions=True)
        self.files.clear()
        self.completed.clear()
        if self.session:
            self.session.cleanup()
            self.session = None

    async def expire(self):
        while True:
            await asyncio.sleep(2)
            async with self.lock:
                if self.runner and time.monotonic() >= self.deadline:
                    await self.close()

    async def control(self, request):
        if request.headers.get("X-Pickup") != self.secret:
            raise web.HTTPForbidden()
        try:
            body = await request.json()
        except ValueError:
            raise web.HTTPBadRequest()
        if not isinstance(body, dict):
            raise web.HTTPBadRequest()
        action = body.get("action")
        async with self.lock:
            if action == "open" and not self.runner:
                ip = body.get("ip")
                if ip not in (["127.0.0.1"] if self.local else addresses()):
                    raise web.HTTPBadRequest(
                        text="Choose an available private network."
                    )
                self.folder.mkdir(parents=True, exist_ok=True)
                self.session = tempfile.TemporaryDirectory(
                    dir=self.folder, prefix=".pickup-"
                )
                try:
                    self.runner, url = await serve(self.mobile(), ip)
                except OSError:
                    await self.close()
                    raise web.HTTPServiceUnavailable(
                        text="Network unavailable. Choose another address."
                    )
                self.invite = secrets.token_urlsafe(24)
                self.qr = segno.make_qr(
                    url + "/#" + self.invite, error="m"
                ).svg_data_uri()
                self.deadline = time.monotonic() + 300
            elif action == "approve":
                if (
                    not self.code
                    or self.code != body.get("code")
                    or time.monotonic() >= self.deadline
                ):
                    raise web.HTTPConflict(text="Pairing expired.")
                self.approved = True
                self.deadline = time.monotonic() + IDLE
            elif action in ("close", "quit"):
                await self.close()
                if action == "quit":
                    self.stopped.set()
            elif action == "startup":
                if (
                    self.local
                    or not PACKAGED_WINDOWS
                    or type(body.get("enabled")) is not bool
                ):
                    raise web.HTTPForbidden()
                try:
                    windows_app.set_startup(body["enabled"])
                except OSError:
                    raise web.HTTPForbidden(
                        text="Windows could not change your sign-in setting."
                    )
            elif action == "folder":
                if self.local:
                    raise web.HTTPForbidden()
                self.folder.mkdir(parents=True, exist_ok=True)
                if sys.platform == "win32":
                    os.startfile(self.folder)
                else:
                    await asyncio.create_subprocess_exec(
                        "open" if sys.platform == "darwin" else "xdg-open",
                        str(self.folder),
                    )
            return web.json_response(
                {
                    "version": VERSION,
                    "startup": windows_app.starts_at_login()
                    if PACKAGED_WINDOWS and not self.local
                    else None,
                    "networks": (["127.0.0.1"] if self.local else addresses())
                    if not self.runner
                    else [],
                    "open": bool(self.runner),
                    "qr": self.qr if self.invite else "",
                    "code": self.code,
                    "approved": self.approved,
                    "files": [item.info() for item in self.files.values()],
                    "remaining": max(0, int(self.deadline - time.monotonic()))
                    if self.runner
                    else 0,
                }
            )

    async def pair(self, request):
        if (
            not self.invite
            or request.headers.get("X-Pickup") != self.invite
            or time.monotonic() >= self.deadline
        ):
            raise web.HTTPForbidden(text="This QR code expired. Start a new session.")
        self.invite = ""
        self.phone = secrets.token_urlsafe(32)
        self.code = f"{secrets.randbelow(1000000):06}"
        self.deadline = time.monotonic() + 120
        return web.json_response({"token": self.phone, "code": self.code})

    def check(self, request, pending=False):
        if (
            not self.phone
            or request.headers.get("X-Pickup") != self.phone
            or time.monotonic() >= self.deadline
        ):
            raise web.HTTPForbidden(text="Session ended. Scan a new code.")
        if not pending and not self.approved:
            raise web.HTTPForbidden(text="Approve on the computer first.")

    async def status(self, request):
        self.check(request, pending=True)
        return web.json_response(
            {"approved": self.approved, "code": self.code, "chunk": CHUNK}
        )

    async def metadata(self, request):
        self.check(request)
        try:
            body = await request.json()
        except (ValueError, UnicodeError):
            raise web.HTTPBadRequest(text="Invalid request.")
        self.check(request)
        if not isinstance(body, dict):
            raise web.HTTPBadRequest(text="Invalid metadata.")
        return body

    @staticmethod
    def validate_hash(value):
        if not isinstance(value, str) or not re.fullmatch("[0-9a-f]{64}", value):
            raise web.HTTPBadRequest(text="Invalid checksum.")
        return value

    async def begin(self, request):
        body = await self.metadata(request)
        upload = self.validate_hash(body.get("id"))
        sample = self.validate_hash(body.get("sample"))
        size = body.get("size")
        if type(size) is not int or not 0 <= size <= LIMIT:
            raise web.HTTPBadRequest(text="Maximum size is 16 GiB.")
        name = safe_name(body.get("name"))
        self.deadline = time.monotonic() + IDLE
        item = self.files.get(upload)
        if item:
            if (size, sample) != (item.size, item.sample):
                raise web.HTTPConflict(text="File changed. Select the file again.")
            if item.busy:
                raise web.HTTPConflict(text="Offset changed. Resume to sync.")
            if not item.done:
                return web.json_response(item.info())

        # A first-block match is only a hint. Never skip or publish on that basis.
        if "digest" in body:
            digest = self.validate_hash(body["digest"])
            saved = self.completed.get(digest)
            if saved and saved.size == size:
                return web.json_response({**saved.info(), "duplicate": True})
            if item:
                raise web.HTTPConflict(text="File changed. Select the file again.")
        elif item or any(
            f.sample == sample and f.size == size for f in self.completed.values()
        ):
            return web.json_response({"probe": True})

        if (
            len(self.files) >= MAX_FILES
            or sum(f.size for f in self.files.values()) + size > LIMIT
        ):
            raise web.HTTPRequestEntityTooLarge(
                max_size=LIMIT, actual_size=size, text="Session limit reached."
            )
        if shutil.disk_usage(self.folder).free < size + 16 * 1024**2:
            raise web.HTTPInsufficientStorage(text="Insufficient disk space.")
        item = Upload(Path(self.session.name) / upload, name, size, sample)
        item.path.touch(exist_ok=False)
        self.files[upload] = item
        return web.json_response(item.info())

    async def finish(self, request):
        body = await self.metadata(request)
        digest = self.validate_hash(body.get("digest"))
        upload = request.match_info["upload"]
        item = self.files.get(upload)
        if not item or item.busy or item.offset != item.size:
            raise web.HTTPConflict(text="Offset changed. Resume to sync.")
        if item.hasher.hexdigest() != digest:
            if not item.done:
                item.path.unlink(missing_ok=True)
                del self.files[upload]
            raise web.HTTPConflict(text="Checksum mismatch. Select the file again.")
        if not item.done:
            if digest in self.completed:
                item.path.unlink(missing_ok=True)
                del self.files[upload]
                return web.json_response(
                    {**self.completed[digest].info(), "duplicate": True}
                )
            item.name = publish(item.path, self.folder, item.name)
            item.done = True
            self.completed[digest] = item
            item.elapsed = time.monotonic() - item.started
        self.deadline = time.monotonic() + IDLE
        return web.json_response(item.info())

    async def chunk(self, request):
        self.check(request)
        item = self.files.get(request.match_info["upload"])
        if (
            not item
            or item.done
            or item.busy
            or request.match_info["offset"] != str(item.offset)
        ):
            raise web.HTTPConflict(text="Offset changed. Resume to sync.")
        length = request.content_length
        if (
            not length
            or length > min(CHUNK, item.size - item.offset)
            or request.headers.get("Content-Encoding")
        ):
            raise web.HTTPBadRequest(text="Invalid chunk size.")
        item.busy = True
        try:
            # Persist checkpoints while the body arrives. A dropped connection
            # can lose at most the uncommitted tail, not an entire request.
            with item.path.open("r+b", buffering=0) as output:
                output.seek(item.offset)
                while length:
                    try:
                        data = await asyncio.wait_for(
                            request.content.readexactly(min(CHECKPOINT, length)),
                            timeout=30,
                        )
                    except (TimeoutError, asyncio.IncompleteReadError):
                        raise web.HTTPRequestTimeout(text="Transfer interrupted.")
                    self.check(request)
                    write = asyncio.create_task(
                        asyncio.to_thread(item.write, output, data)
                    )
                    self.writes.add(write)
                    write.add_done_callback(self.writes.discard)
                    try:
                        await asyncio.shield(write)
                    except asyncio.CancelledError:
                        await write
                        raise
                    length -= len(data)
                    self.deadline = time.monotonic() + IDLE
        finally:
            item.busy = False
        return web.json_response(item.info())


async def main(folder, local, tray_only=False, event=None):
    receiver = Receiver(folder, local)
    desktop, url = await serve(receiver.desktop(), "127.0.0.1")
    expiry = asyncio.create_task(receiver.expire())
    dashboard = url + "/#" + receiver.secret
    tray = None
    watcher = asyncio.create_task(event.watch(dashboard)) if event else None
    try:
        if PACKAGED_WINDOWS:
            tray = windows_app.start_tray(dashboard, receiver.stopped)
        else:
            print("Pickup LAN is running. Keep this window open. Press Ctrl+C to quit.")
        if not (tray_only and tray) and not webbrowser.open(dashboard) and not tray:
            print("No default browser found. Set a default browser and relaunch.")
            return
        await receiver.stopped.wait()
    finally:
        if watcher:
            watcher.cancel()
        if tray:
            tray.stop()
        expiry.cancel()
        await desktop.cleanup()
        await receiver.close()


async def self_test():
    """Exercise the actual bundled assets and upload handlers without opening a browser."""
    from aiohttp import ClientSession

    with tempfile.TemporaryDirectory() as folder:
        receiver = Receiver(Path(folder), local=True)
        desktop, url = await serve(receiver.desktop(), "127.0.0.1")
        try:
            async with ClientSession() as client:

                async def post(endpoint, secret, **kwargs):
                    async with client.post(
                        endpoint, headers={"X-Pickup": secret}, **kwargs
                    ) as result:
                        result.raise_for_status()
                        return await result.json()

                async def asset(endpoint):
                    async with client.get(endpoint) as result:
                        result.raise_for_status()
                        if not await result.read():
                            raise RuntimeError("Empty asset")

                await asset(url + "/")
                await asset(url + "/desktop.js")
                await post(
                    url + "/control",
                    receiver.secret,
                    json={"action": "open", "ip": "127.0.0.1"},
                )
                phone = f"http://127.0.0.1:{receiver.runner.addresses[0][1]}"
                for path in (
                    "",
                    "phone.js",
                    "sha256.js",
                    "hash-worker.js",
                    "style.css",
                ):
                    await asset(phone + "/" + path)
                pair = await post(phone + "/pair", receiver.invite)
                await post(
                    url + "/control",
                    receiver.secret,
                    json={"action": "approve", "code": pair["code"]},
                )
                data = b"demo" * (5 * 1024 * 256)
                key = secrets.token_hex(32)
                await post(
                    phone + "/begin",
                    pair["token"],
                    json={
                        "id": key,
                        "name": "Sample.bin",
                        "size": len(data),
                        "sample": hashlib.sha256(data[:65536]).hexdigest(),
                    },
                )
                await post(f"{phone}/chunk/{key}/0", pair["token"], data=data)
                await post(
                    f"{phone}/finish/{key}",
                    pair["token"],
                    json={"digest": hashlib.sha256(data).hexdigest()},
                )
                if (Path(folder) / "Sample.bin").read_bytes() != data:
                    raise RuntimeError("File mismatch")
        finally:
            await receiver.close()
            await desktop.cleanup()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--folder", type=Path, default=Path.home() / "Downloads" / "Pickup"
    )
    parser.add_argument(
        "--local-test", action="store_true", help="bind the sender to loopback only"
    )
    parser.add_argument(
        "--tray", action="store_true", help="start minimized in the Windows tray"
    )
    parser.add_argument(
        "--self-test",
        action="store_true",
        help="check the package on loopback and exit",
    )
    options = parser.parse_args()
    if options.self_test:
        asyncio.run(self_test())
        sys.exit(0)
    event = (
        windows_app.DashboardEvent()
        if PACKAGED_WINDOWS and not options.local_test
        else None
    )
    try:
        if event and event.existing:
            if not options.tray:
                event.signal(event.handle)
        else:
            asyncio.run(
                main(options.folder.resolve(), options.local_test, options.tray, event)
            )
    except KeyboardInterrupt:
        pass
    finally:
        if event:
            event.close()
