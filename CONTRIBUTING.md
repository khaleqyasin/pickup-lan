# Contributing to Pickup LAN

The most useful test right now is a real phone on a trusted home network. Use a disposable file and leave personal photos and documents out of the test.

## Test a phone

1. Generate a 32 MiB sample on a computer with `python -c "from pathlib import Path; Path('sample.bin').write_bytes(bytes(32 * 1024**2))"` and copy it to the phone, or use a similarly sized synthetic file already on the phone.
2. Follow the [pairing steps](README.md#try-it). With the upload in progress, briefly disconnect the phone from Wi-Fi. Reconnect to the same network with the original tab open.
3. Check whether progress resumes. If the page reloads, select the same file again. If the upload finished too quickly, record the interruption test as untested.
4. Send the same file again within the session. Check that the folder contains one copy. Compare SHA-256 hashes locally if possible.
5. Open a device report in Issues. Include failed steps as well as successes. Never attach the file, raw logs, a pairing screen or a network address.

## Submit a change

Follow [Build and verify](README.md#build-and-verify) with Python 3.12. Add a regression test for behavior changes. For interface changes run the browser suite and check both screen sizes. Describe the user-visible result and list any platforms you could not test. Keep browser assets local and use synthetic fixtures.
