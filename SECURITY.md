# Security and privacy

This is an experimental, single-user remote-control tool, not a hardened enterprise remote-management service. Deploy only to computers you own or are authorized to control. Avoid using it on shared, regulated or sensitive production systems until independently reviewed. Keep the machine physically private, Windows updated, and your tailnet access policies restrictive. Never expose the service on the public Internet or use Tailscale Funnel for it.

## Boundaries

- The application listener binds to loopback only. Tailscale Serve supplies HTTPS and identity headers. The host checks the Tailscale account and iOS peer, and a passkey is tied to the enrolled device. Other software running locally on the PC is trusted; this is not a defense against local malware or compromised administrator accounts.
- Screen images, keyboard/mouse input and microphone/speaker audio can reveal sensitive data. These are conveyed during the private live session; the app does not intentionally write recordings or transcripts. Avoid viewing sensitive material while connected. Do not type secrets through the web control interface. Only allow device access you intend.
- State is created locally at `%LOCALAPPDATA%\SkydiveRemote`, outside the source tree. Preserve privacy of the passkey registration, Tailscale identity, and optional recovery marker. The app does not store your Windows Hello PIN. The optional RustDesk password is managed by RustDesk, not this project.
- The host runs without an administrator token. Optional elevated microphone access is limited to guarded Skydive start/stop operations; review the C# source before opting in. Never elevate the web server.
- Windows lock recovery uses **separate** RustDesk authentication and exact-peer firewall restrictions. It is not Face ID directly unlocking Windows. The optional setup requires physical access, separate passwords, manual tests and revocation when the enrolled device changes. Do not rely on it until the test checklist passes.
- Network, OS, browser and Skydive changes can break operation. The project does not claim a third-party security audit or reliable pre-boot access. No automatic update mechanism is included; review releases before applying them.

## Reporting an issue

Use GitHub's private vulnerability reporting if enabled; otherwise open an issue requesting a private contact without publishing exploit details or private logs. Include generic Windows/iOS versions and the app version. Never attach a screenshot of the real pairing screen, local state, a password, authentication token, private address, or a public key associated with a real account. Use placeholders or a disposable test environment for reproduction.
