"""Run as python -m tests.browser from the repository root."""

import asyncio
import io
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
                browser = await pw.chromium.launch()
                pc = await browser.new_page(viewport={"width": 1160, "height": 785})
                phone = await browser.new_page(
                    viewport={"width": 390, "height": 810},
                    has_touch=True,
                    is_mobile=True,
                )
                for page in [pc, phone]:
                    page.set_default_timeout(6000)
                    page.on("pageerror", lambda exc: print("error", str(exc)))
                await pc.goto(url + "/#" + receiver.secret)
                await pc.locator("#help").click()
                await pc.locator("dialog button").click()
                await pc.locator("#open").click()
                await pc.locator("#qr").wait_for()
                image = Image.open(io.BytesIO(await pc.locator("#qr").screenshot()))
                qr = zxingcpp.read_barcode(image)
                assert qr and qr.text.endswith(receiver.invite)
                await phone.goto(qr.text)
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

                await phone.route("**/chunk/*/2097152", fail_second, times=1)
                await phone.locator("#picker").set_input_files(file)
                await phone.locator("#resume").wait_for()
                assert next(iter(receiver.files.values())).offset == 2097152
                # Plain LAN origins typically lack Web Crypto.
                await phone.add_init_script("Object.defineProperty(crypto, 'subtle', {value: undefined})")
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

                await phone.route("**/chunk/*/2097152", lost_reply, times=1)
                async def pause_final(route):
                    await asyncio.sleep(1.2)
                    await route.continue_()

                await phone.route("**/chunk/*/4194304", pause_final, times=1)
                await phone.locator("#picker").set_input_files(retry_file)
                await phone.locator("#resume").wait_for()
                await pc.get_by_text("/s avg", exact=False).first.wait_for()
                await phone.get_by_text("5.00 MiB", exact=False).wait_for()
                await phone.get_by_text("Verified · Retry.bin").wait_for(timeout=12000)
                assert (Path(folder) / "Retry.bin").read_bytes() == retry_file["buffer"]
                pc.on("dialog", lambda msg: msg.accept())
                await pc.locator("#close").click()
                await pc.locator("#open").wait_for()
                assert len(list(Path(folder).iterdir())) == 3
                print(
                    "QR, approval, interruption, reload, resume, multi-file, exact bytes, dedup and shutdown passed."
                )
                await browser.close()
        finally:
            await receiver.close()
            await desktop.cleanup()


asyncio.run(run())
