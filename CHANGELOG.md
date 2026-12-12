# Release notes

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
