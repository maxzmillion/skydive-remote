# Skydive Remote Community

A free, independent Windows-to-iPhone remote desktop and voice-control companion for Skydive in ChatGPT/Codex. This community beta is not affiliated with or endorsed by OpenAI, Apple, Tailscale, VB-Audio or RustDesk.

## What it does

- Secure private desktop viewing and optional touch control, including horizontal/vertical scrolling, long-press right-click and explicit dragging.
- iPhone microphone forwarding through VB-CABLE, optional PC speaker audio, and guarded start/stop controls for Skydive.
- Passkey enrollment on one approved iPhone, with biometric verification performed by iOS (not received by the PC).
- An optional RustDesk companion for entering your Windows Hello PIN at the real Windows lock screen.
- Local startup, crash recovery, and a desktop panel that can be restored from the system tray.

## Install (Windows x64)

**Experimental beta:** test locally before depending on it remotely. This is a single-user tool for devices you own or are authorized to control. The original prototype was tested on one Windows PC; clean-machine, different-hardware and iOS coverage remains incomplete. Only x64 Windows with Python 3.11 and iPhone Safari is targeted.

1. Download the release ZIP or select **Code → Download ZIP** on GitHub. Extract the entire archive to a local folder. Review the source if desired.
2. Double-click **Install-Skydive-Remote.cmd** as your normal Windows user. The installer offers Python 3.11 via Microsoft's Windows Package Manager if missing, downloads Python dependencies from PyPI, installs per-user files, and creates Desktop and Start-menu shortcuts. Startup is opt-in. There is no need to run the host as administrator. Do not approve an unexpected elevation prompt.
3. Install [Tailscale for Windows](https://tailscale.com/download/windows) and [Tailscale for iPhone](https://tailscale.com/download/ios), connect both to your own tailnet/account, and enable MagicDNS and HTTPS certificates if Tailscale prompts. The app uses private Tailscale Serve, not Funnel. Review your tailnet access policy; no router forwarding is needed.
4. Install and sign in to the official Windows ChatGPT/Codex application and finish Skydive setup. For remote voice only, obtain [VB-CABLE](https://vb-audio.com/Cable/) from its official vendor, follow its driver installation/reboot instructions, select **CABLE Output** as the microphone and keep your actual speakers selected. Do not enable Listen to this device.
5. Launch **Skydive Remote Community** on the desktop. Scan the private QR from the iPhone, pair locally, and save a passkey as instructed. Verify the device can reconnect on cellular before relying on it remotely. Do not share screenshots of the live panel or pairing code.

For automatic microphone start/stop, the optional elevated helper needs a separate local administrator approval. The unprivileged application works without that helper; see [User guide](USER-GUIDE.md). It is not bundled as a precompiled elevated binary. Optional [Windows lock recovery](WINDOWS-RECOVERY.md) requires RustDesk and a separate, locally verified firewall setup; **do not install the companion before running its preparation procedure**.

## Upgrade or uninstall

This initial-release installer deliberately refuses to overwrite an existing state folder or prototype. For upgrades, stop the host and back up the existing application and state privately, then update the source files in the installed `app` directory only after reviewing changes; keep `phone.json` private and outside the source tree. Do not run two copies. To remove the app, stop the server, remove its own Desktop/Start-menu/Startup shortcuts, optionally remove the recovery task and elevated mic helper following [the user guide](USER-GUIDE.md), revoke optional RustDesk recovery, and remove the app and its local state if desired. Removing the state revokes local app enrollment. Tailscale, VB-CABLE, ChatGPT and RustDesk are managed separately.

## Development and security

- Full [user guide](USER-GUIDE.md) and [Windows recovery guide](WINDOWS-RECOVERY.md).
- [Security and privacy model](SECURITY.md), including known limitations.
- `python -B install_community.py --check` validates the installer manifest without installing anything.
- Run `python -B -m unittest test_server test_voice_start test_reply_reader test_supervisor test_tray test_crash_log test_speaker test_gesture_input test_installer` on Windows with the dependencies installed. `node test_gestures.js` and `node test_recovery_ui.js` exercise mobile input logic.
- Never share a production state directory, live QR, passkey registration, recovery marker, passwords, or actual network addresses in an issue.

The original project source is MIT licensed; third-party software and Python dependencies remain subject to their own terms. No third-party installer, executable, account, or credential is included. OpenAI features and usage remain subject to the user's ChatGPT/Codex access and plan.

## Windows screen-recording permission (Skydive setup)

The installer checks the current user's ChatGPT screenshot-border consent before installing. If the permission is off, pending, or cannot be verified, it offers to open the exact Settings page and rechecks after you return. You can skip this step and continue installing; complete native Skydive setup later. The check is best-effort and read-only. To check again without installing or opening Settings, run `python -B install_community.py --check-screen-permission` from the extracted source folder.

Before relying on remote voice control, finish native Skydive setup locally on the Windows PC. If **Set Up Skydive** repeatedly opens at **Skydive works with Windows → Screen Recording**, disappears when you move the mouse, or the toolbar reports **Couldn't start the task**, check the ChatGPT-specific screenshot-border permission. This was observed on Windows 11 even when ordinary screen capture and microphone access were allowed; it is a troubleshooting step, not a guaranteed fix for every startup error.

1. Open Windows **Settings → Privacy & security → Screenshot borders**. Alternatively, search Settings for **Screenshot borders**, or press Win+R, enter `ms-settings:privacy-graphicscapturewithoutborder`, and press Enter.
2. Confirm **Screenshot border settings access** and **Let apps turn off the screenshot border** are On. Expand the latter if needed.
3. Find **ChatGPT** in the application list and, if you consent to native Skydive capturing without the usual Windows screenshot border, turn its individual switch **On**. Do not change unrelated apps or override administrator-managed policies.
4. Return to native Skydive, complete its setup if prompted, and retry **Open Skydive → Tap to talk** from your iPhone. Verify listening and Stop locally before leaving the PC.

Screenshot-border access is separate from ordinary Windows screen capture and microphone permissions. It permits the selected app to capture without the visible screenshot border, so make an informed local choice and keep sensitive windows closed. Skydive Remote never changes these privacy settings or approves them automatically. If the option is already On, unavailable or the problem persists, check native ChatGPT/Skydive setup and seek support rather than weakening other security settings. See [Microsoft's Windows Settings documentation](https://learn.microsoft.com/en-us/windows/apps/develop/launch/launch-settings) and [screen-capture documentation](https://learn.microsoft.com/en-us/windows/uwp/audio-video-camera/screen-capture).
