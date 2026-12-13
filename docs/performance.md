# How long before sending starts?

## Local measurements

One Windows machine, synthetic files, three transfers per size and release. Values are medians in milliseconds. “First request” starts at Playwright file selection and ends when the server enters the first upload handler. “Verified” ends when the phone page reports a successful save. All saved bytes were compared with the source.

| Version | 5 MiB first request | 5 MiB verified | 24 MiB first request | 24 MiB verified |
| --- | ---: | ---: | ---: | ---: |
| 0.1.0 | 438 | 625 | 1,765 | 2,547 |
| 0.1.1 | 468 | 1,391 | 1,828 | 2,656 |
| 0.2.0 | 94 | 328 | 94 | 672 |

This is a regression test on loopback. Chromium runs the phone page with a 4× CPU slowdown setting, Web Crypto disabled, and an extra 40 ms before each phone POST response. Worker scheduling can differ from a physical phone. The test does not simulate radio interference, bandwidth limits, cloud downloads, background suspension or the native picker. It cannot predict your Wi-Fi speed.

Run `python -m tests.benchmark` after installing the [browser test dependencies](../README.md#build-and-verify). To compare an older source tree, copy the same benchmark into its tests folder. Run one version at a time on the same machine. The page resource count is sampled before file selection and excludes later worker requests.

## What changed

Previously, the phone computed the entire digest before opening an upload. Now it reads up to 256 KiB and fingerprints at most 64 KiB to look for duplicate candidates. Only a full SHA-256 match can skip a file. Possible duplicates and resumed transfers can still require reading more data before the next request.

The first upload carries up to 256 KiB. Subsequent requests adapt to transfer time, up to 8 MiB. The sender passes the same block to a [background worker](https://developer.mozilla.org/en-US/docs/Web/API/Web_Workers_API/Transferable_objects) while the browser sends a snapshot. The PC [reads the body incrementally](https://docs.aiohttp.org/en/stable/streams.html) and saves checkpoints every 256 KiB and at request boundaries. The receiver only publishes after checking the sender's full digest against its own.

## Diagnosing a slow transfer

| Last visible step | What to check |
| --- | --- |
| Waiting for file selection | The phone may be exporting or downloading the original. Try a local file from the Files app. |
| Reading first block | Compare a locally stored sample against a cloud-backed sample. |
| Contacting receiver | Confirm that the PC is awake and both devices remain on the same private network. |
| Checking duplicate or saved bytes | The sender is checking a candidate or rebuilding the checksum of a partial transfer. |
| Sending | Keep the tab visible and check that the PC's received byte count increases. |
| Verifying | The phone is waiting for the checksum and save confirmation. Look for an error on the phone before starting another copy. |

For a useful bug report, include the app version shown in the footer, last visible step, approximate duration and synthetic file size. Omit file names, codes, URLs, network addresses and device identifiers.
