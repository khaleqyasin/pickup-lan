"""Local performance comparison. No external traffic or personal files."""

import asyncio
import statistics
import tempfile
import time
from pathlib import Path

from aiohttp import web
from playwright.async_api import async_playwright

from pickup import Receiver, serve


async def run():
    with (
        tempfile.TemporaryDirectory() as folder,
        tempfile.TemporaryDirectory() as source,
    ):
        target = Path(folder)
        receiver = Receiver(target, local=True)
        started = 0
        events = []
        original = receiver.mobile

        @web.middleware
        async def sample(request, handler):
            if request.path.startswith("/chunk/"):
                events.append((time.monotonic() - started) * 1000)
            response = await handler(request)
            if request.method == "POST":
                await asyncio.sleep(0.040)
            return response

        def mobile():
            app = original()
            app.middlewares.append(sample)
            return app

        receiver.mobile = mobile
        desktop, url = await serve(receiver.desktop(), "127.0.0.1")
        try:
            async with async_playwright() as pw:
                browser = await pw.chromium.launch()
                pc = await browser.new_page()
                phone = await browser.new_page(viewport={"width": 390, "height": 810})
                await phone.add_init_script(
                    "Object.defineProperty(crypto,'subtle',{value:undefined})"
                )
                session = await phone.context.new_cdp_session(phone)
                await session.send("Emulation.setCPUThrottlingRate", {"rate": 4})
                await pc.goto(url + "/#" + receiver.secret)
                await pc.locator("#open").click()
                await pc.locator("#qr").wait_for()
                port = receiver.runner.addresses[0][1]
                await phone.goto(f"http://127.0.0.1:{port}/#" + receiver.invite)
                await pc.locator("#approve").click()
                await phone.locator("#choose").wait_for()
                print(
                    "Page bytes:",
                    await phone.evaluate(
                        "performance.getEntriesByType('resource').reduce((n,r)=>n+r.encodedBodySize,0)"
                    ),
                )
                for size in (5, 24):
                    rows = []
                    for i in range(3):
                        events.clear()
                        path = Path(source) / f"Sample-{size}-{i}.bin"
                        payload = bytes([i + 1]) * (size * 1024**2)
                        path.write_bytes(payload)
                        started = time.monotonic()
                        await phone.locator("#picker").set_input_files(path)
                        await phone.wait_for_function(
                            "name => document.querySelector('#items').textContent.includes('Verified · ' + name)",
                            arg=path.name,
                        )
                        end = (time.monotonic() - started) * 1000
                        assert (target / path.name).read_bytes() == payload
                        rows.append((round(events[0]), round(end), len(events)))
                    print(
                        size,
                        "MiB (first body request ms, verified ms, body requests)",
                        rows,
                        "median",
                        tuple(map(statistics.median, zip(*rows))),
                    )
                await browser.close()
        finally:
            await receiver.close()
            await desktop.cleanup()


if __name__ == "__main__":
    asyncio.run(run())
