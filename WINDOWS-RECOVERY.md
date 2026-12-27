# v13: Windows recovery pilot

This does NOT enable PIN entry in the Skydive web server. Windows Hello remains the only Windows authentication path. RustDesk is a separately authenticated remote desktop companion; use its native iOS client to type the Windows PIN at the real Windows sign-in screen.

## Before installing

- Have physical access to the PC and iPhone. Save work first. Keep the existing Windows credential providers enabled.
- Open an elevated PowerShell window **as the same Windows user who enrolled the iPhone**. In that window, change directory to this project's original folder.
- Run `.\Setup-RustDesk-Recovery.ps1 -Mode Prepare` (the dot and backslash are part of the path).
- If execution policy blocks the reviewed local script, do not change machine-wide policy. Consult the local administrator for approved script execution.
- The script identifies the existing approved iOS Tailscale node from the saved passkey registration (never reads or asks for a Windows PIN), requires an enabled Windows firewall, and stages exact-peer block and allow rules for the default installed RustDesk executable path. It aborts on ambiguous identity, existing installation or unexpected firewall state. It prints both the exact approved iPhone IP to whitelist and PC private direct-IP address.

## Install and configure, locally

1. Download the stable Windows x64 MSI from the official release page: https://github.com/rustdesk/rustdesk/releases/latest. Verify the published hash or vendor signature and install to the default C:\Program Files\RustDesk path. Do not install a nightly or portable version.
2. Confirm RustDesk is installed as an automatic Windows service and is running. Under Settings > Security, enable Direct IP access (default port 21118). Set the IP whitelist to the exact iPhone address printed in Prepare, not the entire tailnet. Set a separate high-entropy permanent RustDesk password directly in the app, never your Windows PIN/password. Disable file transfer, clipboard sync, TCP tunneling, camera and other unnecessary capabilities. Under Network configure ID and relay servers to loopback instead of public infrastructure. Verify numeric-ID/public relay cannot connect; never expose a router port. If the firewall, vendor settings or service fail to provide private-only access, stop immediately.
3. On iPhone, install https://apps.apple.com/us/app/rustdesk-remote-desktop/id1581225015, leave Tailscale enabled, and connect to the private IP:port shown from Prepare. Save the PC connection as a favorite. If Apple Passwords is offered for the separate RustDesk credential, it may be used at the owner's discretion; AutoFill is not guaranteed. Never store the Windows PIN in RustDesk or Skydive.
4. Optionally make an iPhone Shortcuts action named **Open RustDesk**: add Open App and choose RustDesk. The locked screen offers a link to run that shortcut; it opens the app, not an unverified direct-IP deep link. If absent, open RustDesk from the home screen and use the PC favorite.
5. Confirm Tailscale's Run Unattended feature is enabled on Windows if recovery after reboot/sign-out is wanted. Do not turn off Windows lock, Hello or Secure Desktop.
6. Run `.\Setup-RustDesk-Recovery.ps1 -Mode Verify` locally as administrator. Review and, if correct, disable any extra installer-created RustDesk-only inbound allow rules it lists. Before answering VERIFIED, perform the following consumer-controlled tests with local recovery nearby:
   - iPhone on cellular with Tailscale: direct-IP connection works.
   - Tailscale off, unapproved peer and non-Tailscale LAN: connection fails. Numeric-ID or public relay attempts fail.
   - Lock Windows, enter the PIN personally using the RustDesk iPhone keyboard, confirm Windows actually unlocks. Test display sleep and return to Skydive Remote. Do not enter PIN into Skydive.
   - Reboot only with explicit permission and saved work; confirm RustDesk and Tailscale become available before local sign-in. Sign in remotely, then verify Skydive reconnects using Face ID. In case of BitLocker or pre-boot issue use local recovery.
   - Test revocation with local recovery. Check that no Windows PIN is retained by the web app.
   If all pass, type VERIFIED. Otherwise abort and use Revoke. Only then is the non-secret recovery marker published. The marker is bound to this passkey registration and Tailscale node; it does not claim live service health. No new port is exposed by the Skydive application.
7. If away from home after a reboot and the Skydive app has not started yet, open RustDesk directly from its saved PC favorite. The existing Skydive server starts at Windows sign-in.

## Revoke / rollback

Run `.\Setup-RustDesk-Recovery.ps1 -Mode Revoke` locally elevated to remove the recovery marker and stop/disable RustDesk service, retaining restrictive firewall rules. Also revoke the approved phone in Tailscale, rotate the RustDesk password and forget the old iPhone in the Skydive local panel if needed. A passkey change hides the recovery button but doesn't by itself revoke RustDesk's own service. Firewall rules are not expanded automatically for a new phone. Review and uninstall the companion locally if no longer needed. Never disable protections to make a connection work.

Source references:
- https://tailscale.com/docs/solutions/access-remote-desktops-with-rustdesk
- https://rustdesk.com/docs/en/self-host/client-configuration/advanced-settings/
- https://rustdesk.com/blog/rustdesk-unattended-access-setup/
- https://tailscale.com/docs/how-to/run-unattended

