"""Run as python -m tests.browser from the repository root."""

import asyncio
import io
import sys
import tempfile
from pathlib import Path

import zxingcpp
from PIL import Image
from playwright.async_api import async_playwright

from pickup import Receiver, serve


async def run():
    with tempfile.TemporaryDirectory() as folder:
        receiver = Receiver(Path(folder), True)
        desktop, url = await serve(receiver.desktop(), "127.0.0.1")
        try:
            async with async_playwright() as pw:
                engine = pw.webkit if "--webkit" in sys.argv else pw.chromium
                browser = await engine.launch()
                errors = []
                pc = await browser.new_page(viewport={"width": 1160, "height": 785})
                phone = await browser.new_page(
                    viewport={"width": 390, "height": 810},
                    has_touch=True,
                    is_mobile=True,
                )
                for page in [pc, phone]:
                    page.set_default_timeout(12000)
                    page.on("pageerror", lambda exc: errors.append(str(exc)))
                await pc.goto(url + "/#" + receiver.secret)
                await pc.locator("#help").click()
                await pc.locator("dialog button").click()
                await pc.locator("#open").click()
                await pc.locator("#qr").wait_for()
                image = Image.open(io.BytesIO(await pc.locator("#qr").screenshot()))
                qr = zxingcpp.read_barcode(image)
                assert qr and qr.text.endswith(receiver.invite)
                await phone.goto(qr.text)
                assert not await phone.evaluate(
                    "performance.getEntriesByName(location.origin+'/meadow.png').length"
                )
                await pc.locator("#approve").wait_for()
                assert (
                    await phone.locator("#code").text_content()
                    == await pc.locator("#code").text_content()
                )
                await pc.locator("#approve").click()
                await phone.locator("#choose").wait_for()
                payload = b"abcd" * (5 * 1024 * 256)
                file = {
                    "name": "Sample recording.bin",
                    "mimeType": "application/octet-stream",
                    "buffer": payload,
                }

                async def fail_second(route):
                    await route.abort()

                await phone.route("**/chunk/*/262144", fail_second, times=1)
                await phone.locator("#picker").set_input_files(file)
                await phone.locator("#resume").wait_for()
                assert next(iter(receiver.files.values())).offset == 262144

                await phone.reload()
                await phone.locator("#choose").wait_for()
                await phone.locator("#picker").set_input_files(
                    [
                        file,
                        {
                            "name": "Notes.txt",
                            "mimeType": "text/plain",
                            "buffer": b"Example",
                        },
                    ]
                )
                await phone.get_by_text("Verified · Notes.txt").wait_for()
                assert (Path(folder) / file["name"]).read_bytes() == payload
                await pc.get_by_text("Notes.txt").wait_for()

                await phone.locator("#picker").set_input_files(file)
                await phone.get_by_text("Already saved", exact=False).wait_for()
                retry_file = dict(file, name="Retry.bin", buffer=payload + b"!")

                async def lost_reply(route):
                    await asyncio.sleep(0.35)
                    await route.fetch()
                    await route.abort()

                await phone.route("**/chunk/*/262144", lost_reply, times=1)
                await phone.locator("#picker").set_input_files(retry_file)
                await phone.locator("#resume").wait_for()
                await pc.get_by_text("/s avg", exact=False).first.wait_for()

                await phone.get_by_text("Verified · Retry.bin").wait_for(timeout=12000)
                assert (Path(folder) / "Retry.bin").read_bytes() == retry_file["buffer"]
                # A dropped final acknowledgement must not create another copy.
                await phone.route("**/finish/*", lost_reply, times=1)
                await phone.locator("#picker").set_input_files(
                    dict(file, name="Empty.txt", buffer=b"")
                )
                await phone.get_by_text("Verified · Empty.txt").wait_for()
                assert (Path(folder) / "Empty.txt").read_bytes() == b""

                # Same sample and size, different tail. It must not be skipped.
                other = dict(file, name="Other.bin", buffer=payload[:-1] + b"!")
                await phone.locator("#picker").set_input_files(other)
                await phone.get_by_text("Verified · Other.bin").wait_for()
                assert (Path(folder) / "Other.bin").read_bytes() == other["buffer"]
                # Exercise a blocked worker, a multi-request file, and a bad
                # filename that must not strand the rest of the batch.
                await phone.evaluate("window.Worker = undefined")
                large = dict(file, name="Large.bin", buffer=payload * 2)
                invalid = dict(file, name="x" * 190, buffer=b"bad")
                await phone.locator("#picker").set_input_files([invalid, large])
                await phone.locator("#skip").click()
                await phone.get_by_text("Verified · Large.bin").wait_for(timeout=25000)
                assert (Path(folder) / "Large.bin").read_bytes() == large["buffer"]
                assert not errors, errors
                pc.on("dialog", lambda msg: msg.accept())
                await pc.locator("#close").click()
                await pc.locator("#open").wait_for()
                assert len(list(Path(folder).iterdir())) == 6
                print(
                    "QR, approval, interruption, reload, resume, multi-file, exact bytes, dedup and shutdown passed."
                )
                await browser.close()
        finally:
            await receiver.close()
            await desktop.cleanup()


asyncio.run(run())
