# Pickup LAN

**Send files from a phone browser to a computer over Wi-Fi. Resume a dropped upload without resending the bytes already received.**

Scan a one-time QR code, compare six digits on both screens, then choose files. Only the computer runs an app. All browser assets are bundled locally. Pickup needs no account, internet connection or API key.

[Windows preview and checksum](../../releases/tag/v0.2.0) · [Run from source](#try-it) · [Test a phone](CONTRIBUTING.md) · [Performance and troubleshooting](docs/performance.md) · [Security](SECURITY.md)

![Pickup LAN desktop](docs/start.png)

<p align="center">
  <img src="docs/inbox.png" width="70%" alt="Computer showing two verified files in its inbox">
  <img src="docs/phone.png" width="22%" alt="Phone browser with the completed upload queue">
</p>

*The desktop inbox shows verified files. The phone shows the same transfer from the sender’s side.*

## Try it

**Preview status** · Phone to computer only. Automated tests use Chromium and WebKit. Real iPhone Safari and Android results are still needed.

Use a **trusted private network**. Pickup uses plain HTTP. Anyone able to observe or modify local traffic could read or change transfers. Use an encrypted alternative for sensitive files.

**Upgrading from 0.1.x?** Finish current transfers, quit each old receiver from the tray, replace its executable in the same folder and launch the new copy. Check for **v0.2.0** in the footer and scan a fresh QR code. An earlier session cannot migrate between versions.

**Windows portable build** — download the unsigned `PickupLAN.exe` from the [release assets](../../releases/tag/v0.2.0) and run it. The dashboard opens in your browser. Click the smiling computer in the Windows tray to reopen it, or right-click it to quit. **Start at sign-in** is optional and disabled by default. When enabled, the app starts in the tray for the current Windows user. The phone listener starts only after you click **Show QR code**. Turn off sign-in launch before moving or deleting the executable.

**From source** — use Python 3.12. Run these commands from the repository root in a virtual environment.

```sh
python -m pip install -r requirements.txt
python pickup.py
```

1. On the computer, choose the private IPv4 address on the same network as your phone. Click **Show QR code**.
2. Scan with the phone's camera and open the link in its browser. Check both screens and click **Approve phone** only if the codes match.
3. Tap **Choose files**. Keep the tab in the foreground. New files start with up to 256 KiB. Checksum calculation overlaps the upload.
4. Click **Open folder** to find completed files in `~/Downloads/Pickup`. Use **End session** to disconnect or **Quit Pickup** to stop the app. Closing the dashboard tab alone leaves the process running.

## Reading the live transfer display

**Reading first block** means the phone is opening the original. **Checking duplicate** and **Checking saved bytes** only appear when Pickup needs to verify a possible match or recover an interrupted upload.

**Sending** shows browser progress, average speed for the current attempt and estimated time remaining. **Verifying** waits for confirmation from the receiver. The PC shows saved checkpoints and average speed since the first upload request, including pauses. The two displays can differ briefly. Only **Verified** means the file was saved.

Traffic stays on the local network. Internet speed tests do not measure the path between your phone and PC. Try a locally stored sample with both devices near the access point and the phone screen awake.

## What happens if Wi-Fi drops?

After a network failure or 15 seconds without chunk progress or a reply, the phone retries in 1, 2 and 4 seconds. Tap **Resume upload** to retry immediately. If the tab was reloaded, choose the same files again with their original names in that tab. Pickup rechecks the local bytes and asks the computer for the last confirmed offset. This works while the original receiver session and browser session storage are still available. You can skip a failed file to continue a batch. Partial data stays in the session until it ends.

- The receiver checks the complete SHA-256 digest before publishing a file. A mismatch discards the partial file.
- Identical content is saved once per session, including files selected under different names. Different contents with the same name get a numbered suffix.
- One phone can pair per session. A QR code lasts five minutes. The approval window lasts two minutes. After 30 minutes without upload activity the session ends.
- Up to 500 unique files and 16 GiB total per session. Closing the session deletes incomplete transfers. A forced exit can leave a hidden `.pickup-*` staging directory in the output folder.
- The receiver accepts uploads only. It has no endpoint for listing or downloading the computer's files.

## Local setup

```sh
python pickup.py --folder ./inbox
python pickup.py --local-test
```

The first command selects a destination. Windows uses a non-overwriting rename. On macOS and Linux, use a filesystem with hard links such as APFS or ext4. The second runs a loopback-only session for testing on one computer. Run one command at a time.

If a phone cannot reach the page, check the selected network, private-network firewall permission and whether the Wi-Fi access point allows devices to talk to each other. A guest network may isolate clients. If an invitation expired, end the session and generate a new one.

## Build and verify

```sh
python -m unittest discover -s tests -v
python pickup.py --self-test
python -m pip install pyinstaller==6.22.3
python -m PyInstaller --onefile --windowed --name PickupLAN --icon web/pickup.ico --add-data "web:web" pickup.py
```

The command above builds a Windows tray app in `dist/` on Windows. Run `PickupLAN.exe --self-test` to test the packaged receiver on loopback with a temporary 5 MiB sample. Success returns exit code 0. Use the source entry point for other platforms. For the optional browser test, use a separate development environment with the runtime requirements and run the following.

```sh
python -m pip install playwright pillow zxing-cpp
python -m playwright install chromium webkit
python -m tests.browser
python -m tests.browser --webkit
```

The browser test decodes the rendered QR code, pairs two local browser contexts, interrupts the second chunk, reloads the mobile page and verifies saved bytes and duplicate handling. It runs on loopback with synthetic files. Physical iPhone Safari and Android device testing is still pending.

## Why this project?

Two recurring requests shaped the scope: [receiving from a browser](https://github.com/localsend/localsend/issues/2988) and [avoiding repeated work after an interrupted transfer](https://github.com/localsend/localsend/issues/1313). Pickup focuses on that one direction. For full two-way transfers, see [LocalSend](https://localsend.org/) or [PairDrop](https://github.com/schlagmichdoch/PairDrop).

## Contribute

A useful first contribution is a device report with the OS version, browser version, approximate test-file size and whether resume worked. Use synthetic data. Leave out pairing links, codes, real device names and network addresses. For code changes, include a regression test and run the receiver suite.

## Desktop design

The interface uses pixel icons, a meadow wallpaper and a segmented progress meter. The icons were drawn for Pickup LAN. The meadow artwork was generated for this project with OpenAI image generation.

## License

[MIT](LICENSE). The browser bundles [js-sha256 0.11.1](https://github.com/emn178/js-sha256) with its [original MIT notice](web/sha256.LICENSE.txt). Python dependencies are listed in [requirements.txt](requirements.txt).
