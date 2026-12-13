# Release notes

## 0.2.0 — Earlier first upload and finer recovery

- Start new transfers with up to 256 KiB. Check file contents in parallel with sending and verify SHA-256 before saving.
- Recover from partial requests at 256 KiB checkpoints. Retry after 1, 2 and 4 seconds, or skip a failed queue item.
- Load a lightweight phone background. Show the version on both screens.
- Reopen the running Windows dashboard on a second launch. Preserve existing file names on Windows without requiring hard links.
- Add a packaged loopback self-test, WebKit coverage and a [reproducible benchmark](docs/performance.md).

The transfer protocol changed. Finish active transfers before upgrading and scan a fresh code.

## 0.1.1 — Live transfer feedback

- Show phone upload progress within a block and confirmed transfer rates on the computer.
- Reuse the initial read for files up to 8 MiB.
- Recover from stalled transfers, missing acknowledgements and changed offsets.
- Bound dashboard polling requests and refresh on return to the tab.
- Test interrupted 5 MiB uploads, lost replies and browser hashing without Web Crypto.

## 0.1.0 ? Windows preview

Scan the code on your PC, confirm the six digits and choose files in your phone browser. No account or mobile app is required.

- Reopen the page and select the same file to resume an interrupted upload while the receiver is running.
- Skip duplicate files and verify completed transfers with SHA-256.
- Keep the receiver in the Windows tray and optionally launch it at sign-in.

Use a trusted private network. Transfers use unencrypted HTTP. This preview supports phone-to-PC transfers only. Browser tests cover simulated mobile screens. Physical iPhone testing is still pending.
