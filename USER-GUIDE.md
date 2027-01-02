# Skydive Remote for Windows

**Windows setup or recurring screen-recording prompt:** Open **Settings → Privacy & security → Screenshot borders** and check the individual **ChatGPT** switch under **Let apps turn off the screenshot border**. If you consent to borderless capture, turn that switch On yourself. See [Windows screen-recording permission (Skydive setup)](README.md#windows-screen-recording-permission-skydive-setup) for the exact steps, direct Settings shortcut, privacy implications, and local test procedure. Skydive Remote never changes this permission automatically.

This prototype sends the PC's primary display and optional speaker sound to Safari and passes your phone microphone to VB-CABLE. Skydive runs in ChatGPT on Windows. The phone displays Skydive's responses and does not synthesize speech.

## Start on the PC

1. Complete the VB-CABLE restart after saving work. For first-time setup, sign in to ChatGPT and finish Skydive setup. Check the Windows Sound panel. The microphone should be **CABLE Output** and speaker playback should be **physical speakers**. Keep the cable's “Listen to this device” setting off. Apps using CABLE Output may also receive your phone audio.
2. Keep the PC awake, signed in and unlocked in a physically private location. Close sensitive windows and hide notifications. Connect both devices to your Tailscale account. The prototype will not unlock Windows.
3. Open **Skydive Remote** on the PC desktop. If using the archive, extract all files together and double-click **Start-Skydive.cmd**. Keep the server at normal user permissions. After installing the optional mic helper, the mic shortcut should say **Ready**. For first-time installation or manual approval, see **Local mic shortcut** below.
4. If you already have a passkey, scan the QR on **Ready for your iPhone** or open the address in Safari and select **Unlock with passkey**. This QR contains only the address. It does not pair another phone or unlock the remote. For a tab left open from an older version, open the address in a new tab with **/?v=13** after the port number. Check for **Tailscale / v13** in the header or landscape drawer after unlocking. For a first connection, scan the QR with the iPhone camera and open it in Safari. Alternatively open the address printed on the PC and enter its eight-digit PIN. Keep the QR and PIN private. The code rotates after ten minutes and is single use. To return remotely, follow **Pair once** below before leaving the PC.
5. In Safari, use **Tap** with **Auto-start Skydive** checked. Press **Tap to talk** once and allow microphone access. Wait for the PC to show **Listening** or the live waveform before speaking. Try "Open Calculator." The remote checks for the Skydive task window or active Windows capture by the verified Skydive process before sending phone audio. Both the expanded Talk or type bar and the compact Listening badge are supported. If a task is already open the remote skips Ctrl+D. A task can also be working or muted, so check the toolbar.
6. **Open Skydive** focuses the app without starting the microphone. In portrait it also zooms to the microphone. If Safari reports a focus problem, tap **Open Skydive**, wait for the blue outline, then try **Tap to talk** again. **Fit** restores the desktop. For manual use, uncheck **Auto-start Skydive** or select **Hold**. Start the PC mic with the Stream Deck key or physical Ctrl+D in the focused, idle toolbar first. The phone meter shows local input and **PC received** counts audio accepted by the PC.
7. To finish, tap **Stop** once and wait for **Stop confirmed**. This mutes the phone immediately, turns off Control, and asks Skydive to end the current task, including work in progress. The host checks for a stable idle toolbar and no active Windows recording session for Skydive. If the phone says **Stop unconfirmed**, reconnect if needed, tap **Open Skydive** and check the toolbar. If you still see a waveform or Listening, retry Stop with Skydive visible or use its square on the PC. An unconfirmed stop may still be consuming usage.

**Tap to mute** pauses only the phone. **End**, switching apps, closing Safari, and stopping the remote host do not end a Skydive task. If you already tapped Stop and then lost the connection, the PC attempts to finish the request. Check the PC after reconnecting. A saved passkey stays registered until you forget the iPhone. Select **Stop server** on the PC to shut down the private listener after confirming Skydive stopped.

[OpenAI's Skydive guide](https://help.openai.com/en/articles/20001745-using-skydive-on-mac-and-windows) explains how background listening counts toward plan usage. The status in Safari checks local Windows activity. It does not report OpenAI billing.

## Landscape view

Turn the connected iPhone sideways to fit the entire desktop in the available screen. For more space in Safari, use **Share > Add to Home Screen**, turn on **Open as Web App** if offered and launch the saved icon. Unlock with the same passkey.

- Tap the arrow on the right for **Control**, **Type**, **Sound**, **Open Skydive**, **Replies** and session settings. Tap outside the drawer to dismiss it without clicking the desktop. When a reply opens, tap **Desktop** to return. Turn off **Auto** in the drawer to stay on the desktop.
- **Fit** keeps all four corners visible and selects Scroll. **Fill** covers the display, can crop the edges, and selects Pan. In the drawer, enable Control, then choose Scroll (vertical or horizontal, even zoomed), Drag (move Windows objects or select text), or Pan (move the view). Pinch to zoom in all modes; hold still for at least 550 ms and lift to right-click. A drag releases on lift, cancellation, mode change, control disable or disconnect; the host also has a two-second inactivity lease.
- The floating phone mic is amber while starting and red while live. In Tap mode, press it to talk or mute. In Hold mode, release to mute. Use the separate square above it to stop Skydive on the PC. Wait for confirmation.

## Hear the PC on your iPhone

Unlock the remote in Safari and tap **Sound** beside **End**. The speaker turns green once the PC and phone are ready. Adjust the iPhone media volume. Tap **Sound** again to mute the feed. You can listen without turning on the microphone, activating Skydive or enabling desktop control.

- Sound includes notifications and other apps playing through the default Windows output. Keep the PC speakers selected. Audio routed elsewhere or protected by the playback app may be unavailable. This feature does not change the PC volume or speak text replies.
- Output uses shared Windows speaker loopback. The host rejects VB-CABLE as a sound source. Audio is sent in short mono packets over the authenticated session and is never written to disk. If the output device changes, select the intended Windows output and tap **Sound** again.
- Headphones help prevent echo. The phone reduces speaker volume while its mic is active. **Stop** still ends Skydive and mutes the phone microphone independently of **Sound**.
- The PC panel shows when sound is being sent. Locking Windows, leaving Safari, ending the connection or revoking the phone turns the feed off. Tap **Sound** again after unlocking.

## Start at Windows sign-in

If you enable Start at sign-in during installation, the current user's Startup folder contains a **Skydive Remote** shortcut. **Settings > Apps > Startup** calls this entry **Python**. ChatGPT's own Startup switch can stay off. Tailscale should remain enabled at sign-in.

1. Skydive Remote opens at normal user permissions after sign-in. It waits for Tailscale and retries while the network is getting ready. Use **Stop server** to cancel.
2. Once the private host is ready and Windows is unlocked, the remote checks for Skydive. If it is closed, the remote uses the installed Skydive shortcut. This starts ChatGPT with its Skydive option. A running toolbar or task is left alone. The check runs once and never starts voice or reopens an app you close later.
3. Look for **Skydive detected at startup** on the passkey panel. If the toolbar is missing, press **Open Skydive** on the phone. Allow up to 30 seconds for the toolbar to appear. If necessary, sign in to ChatGPT on the PC.
4. Before leaving the PC, check that the panel says **Ready** for the mic shortcut. This only arms the controls. The phone mic stays off until you choose to talk.

To pause automatic startup, disable the corresponding Python entry in Windows Startup settings. To remove the shortcut, open **shell:startup** in File Explorer and remove only **Skydive Remote**. This leaves the desktop launcher and your passkey intact.

Restoring the archive elsewhere does not change Windows startup settings. Run **Start-Skydive.cmd** manually for setup. To opt in at sign-in, add a shortcut named **Skydive Remote** to **shell:startup**. Point it to your Python 3.11 **pythonw.exe**, pass **-B "FULL_PATH_TO_SUPERVISOR.PY" --startup**, and use the extracted project folder as the working directory. The sign-in shortcut does not install packages or request administrator privileges.

## Recovery after an interruption

- The desktop shortcut and the Windows Startup entry both launch **supervisor.py** under your regular account. **X** hides the PC panel in the system tray. Click its **Skydive Remote** icon near the clock, check the hidden icons under **^**, or reopen the desktop shortcut to restore it. **Minimize** keeps it on the taskbar. Both leave the phone connection and mic shortcut running. If the tray is unavailable, X falls back to the taskbar.
- If Windows hides the waveform icon and the hidden icon menu is off, open **Settings > Personalization > Taskbar > Other system tray icons**. Windows may label the waveform icon **Python**. Hover over the tray icon to confirm it says **Skydive Remote**.
- **Stop server** shuts down the remote and its supervisor until you relaunch it or sign in again.
- If the host process crashes, its private Tailscale Serve process is released. If the Serve process exits unexpectedly, the host closes its panel and signals failure. The supervisor retries after 2, 5, 10, 20, 40 and 60 seconds. Five minutes of stable operation resets the retry count. If failures continue past the limit, the PC reports the problem and requires a relaunch.
- If the monitor itself disappears, the independent Windows task **Skydive Remote - Recovery** checks once a minute. It can take over monitoring an existing host or restart both processes. Check for **monitor-missing**, **host-ready** and **mic-ready** in the local logs. A missing monitor can have no recorded exit code.
- Leave the remote tab open in Safari. While visible, the page checks for the PC after 2, 4, 8 and 16 seconds, then every 30 seconds. You can also tap **Check connection** or reload after a minute. Unlock using your existing passkey. Desktop control, speaker audio and the phone mic remain off until you enable them.
- If an interruption happened while listening, check the PC toolbar as soon as you reconnect. Use **Stop** and wait for confirmation. A server restart does not guarantee that an existing Skydive task ended.
- Windows must still be signed in, awake and unlocked for desktop access. Recovery handles missing processes. It cannot unlock Windows, wake the PC, repair a stopped Tailscale service or detect every frozen process. If access stays down, check Tailscale on your phone. Use the desktop shortcut through another authorized connection or at the PC if Windows needs attention.

### Independent recovery task

To enable independent recovery,  run **Install-Recovery.ps1** once from a regular PowerShell window while signed in as the desktop user. It creates a fixed Task Scheduler action for the current user's Python 3.11 and the local supervisor. It runs without an administrator token, stored password or extra listener. The separate mic shortcut task is unchanged.

The normal desktop shortcut or Startup entry arms recovery for the current Windows sign-in. The marker **recovery.active** contains only the Windows session number and sign-in time. A missing or stale marker keeps the task inactive. **Stop server** removes the marker. A repeated launch failure that exhausts the retry budget also disarms recovery. Reopen Skydive Remote to arm it again. To turn off the additional check, disable **Skydive Remote - Recovery** in Task Scheduler. This does not change the sign-in shortcut or the mic helper.

### Local crash diagnostics

Press **Win+R**, enter **%LOCALAPPDATA%\SkydiveRemote**, and press **Enter**. The two logs stay on the PC. Keep **phone.json** private. It is separate from the logs.

- **crash.log** records the component, local time with time zone, process ID, uptime and Python version. For Python errors it includes the error type and up to ten application stack frames with filenames, functions and line numbers. A sudden process exit may leave only an exit code. A power loss or termination of the supervisor itself can leave no final entry.
- **recovery.log** records startup, exit codes, retry delays and mic readiness. After a failure, look for **host-ready** and **mic-ready**. These indicate that the server and shortcut are available. Listening must still be checked in Skydive.
- The logger omits error messages, source text, variables, credentials, addresses, keystrokes, screen images, replies and audio. It limits repeated component errors to one per minute per category. It keeps the current and previous crash logs at up to 256 KiB each. Recovery logs rotate at 32 KiB.
- A normal **Stop server** ends the session without triggering crash recovery. Automatic recovery restarts the existing software. To investigate a recurring issue, ask for a review of the PC crash and recovery logs around the time of the incident. The app does not upload the logs or change its own code.

## Reading replies

With **Auto** checked, a new floating Skydive answer opens **Replies** when desktop control and typing are off. While the Skydive overlay is present, the PC looks for white, black and charcoal reply bubbles anywhere on the captured display. It filters out square tiles with tall graphics before sending a close-up. Windows then reads the text locally so you can select it on the phone. No extra microphone session is needed. **Stop** ends listening and leaves the reader available while connected.

- Use **A−** and **A+** to change the size. Scroll inside the reply for long answers. Use the arrows to revisit up to 12 replies from this connection.
- Tap **Original** to check the cropped image, especially for names and numbers. **Text** switches back. If recognition is unavailable, the image remains.
- Tap **Desktop** to see the full PC. Uncheck **Auto** to stay there. With Auto off, scanning runs only while **Replies** is open. Opening the reader can also pick up a reply already on screen.
- After a temporary reader failure the phone retries three times. Tap **Replies** to retry manually. The reader uses the existing desktop capture. It keeps replies in memory for this connection and clears the phone's list on disconnect or lock. The reader does not write a transcript or send images to an external recognition service.
- A covered bubble, a low-contrast background or a change in Skydive's layout can cause a miss. A visually similar control can be mistaken for a reply. Check **Desktop** if something looks wrong.

## Local mic shortcut

With **Auto-start Skydive** enabled, the PC checks that Skydive has an active Windows recording session before forwarding speech. An open task can still show **Couldn’t start the task** and **Retry**. If that happens, tap **Stop**. If the error stays on screen and Stop is unconfirmed, use the square on the PC to clear the task. Wait for **Control computer**, then try **Tap to talk** again. If **Set Up Skydive** appears, review the setup steps on the PC. The remote will not approve permissions for you.

The optional elevated mic-helper setup creates a one-time approved Windows task called **Skydive Remote - Mic shortcut**. A passkey must be enrolled. When the private host is ready on an unlocked desktop, it requests the helper for this signed-in Windows user. The helper reconnects automatically if it exits. There is no trigger at boot, stored Windows password or automatic start of listening.

Only **C:\Program Files\Skydive Remote\SkydiveMic.exe** runs elevated. Task Scheduler starts that fixed file with **--host**. Only administrators and SYSTEM can modify the installed folder and task. The executable checks the panel process, current user, local Python 3.11 executable and pipe owner. The host verifies the connected executable. The executable exits when its connection to the host closes. Keep the server, launcher and Python at normal privileges.

The helper is optional and installed separately from the app. From the project folder run **python -B mic_setup.py check** for preflight, then **python -B mic_setup.py install** for one-time setup. Review and approve only the expected **SkydiveMicSetup.exe** prompt. The helper and installer are built locally from the included C# sources, so Windows may report an unknown publisher. Source changes require review and updated digests. To remove the task and helper, stop the server, wait for the helper to exit, then run **python -B mic_setup.py remove** and approve removal. This leaves the remote, startup shortcut and passkey intact.

Without the installed helper, use **Enable mic shortcut** on the PC and approve **SkydiveMic.exe** once per launch. If the button is unavailable, disconnect the phone first. **Disable shortcut** pauses automatic recovery for that host session.

The helper has two fixed actions. Start sends a single 100 ms Ctrl+D to a verified idle Skydive toolbar. Stop looks for the square within Skydive's own controls, checks its position, shape and window owner before and after hover, then clicks it once. If it cannot click the square, the helper can send two rapid Escape presses while Skydive owns the foreground. It verifies the window before each press. No arbitrary keys or phone coordinates are accepted by the helper. Keep the PC mouse and keyboard idle during activation.

The helper accepts only the host's action number, local timestamp and Windows task handle over a single local pipe. It has no network listener and accepts no commands to run programs. Changes to the Skydive layout, display scaling, window visibility or focus can prevent the shortcut from working. The microphone check queries session metadata through Windows Core Audio. It does not record audio.

With the phone disconnected and Skydive idle, select **Test both** on the PC to test a brief start and stop. Listening during the test counts toward usage. If it stays on, use Skydive's square. **Disable shortcut** or **Stop server** ends the helper. With automatic setup installed, restarting the host restores the helper.

## Pair once

1. On the original iPhone, open the current PC QR link in Safari or sign in with the current PIN. Within five minutes of this fresh pairing, scroll below the mic and tap **Save passkey**. A temporary reconnect cannot enroll a new device.
2. Choose **Passwords** (Apple's app) and approve the prompt. If Microsoft Authenticator opens, choose another provider. On iPhone, check Settings > General > AutoFill & Passwords and enable Passwords if needed. Microsoft Authenticator only supports Microsoft Entra passkeys.
3. Wait for **Passkey saved**. Bookmark the clean address in Safari or use Share > Add to Home Screen. Do not save a screenshot of the QR or a URL containing a pairing code.
4. Try switching apps and returning while still near the PC. Tap **Unlock with passkey** and verify with Face ID or the device method iOS offers. Your desktop should return in view-only mode, with the phone mic off. You can close Safari and reopen the same address.

When you leave Safari, the phone mic and screen stream stop. The PC can still be running a Skydive task. To send more speech after unlocking, tap **Tap to talk**. Live sessions last up to 30 minutes. A saved passkey works after a host restart as long as you reopen the host, keep the PC unlocked and use the original Tailscale iPhone. A different Tailscale device cannot use a synced passkey by itself.

**Lock remote**, **End**, and the PC's **Disconnect** close the live link. **Stop server** stops the listener. These keep your registered passkey. To revoke it, disconnect the phone, choose **Forget iPhone** on the PC and confirm. The PC will issue a new QR. You can delete the old passkey in Apple Passwords separately.

If you prefer temporary access, skip passkey setup and select **Reconnect for 8 hours**. Select **Pause & return later**, then **Reconnect** in the same browser. Temporary access ends with End, Disconnect on the PC, New code, a host restart, or a Windows lock during the live session. Without either option, return to the same tab within three minutes of a normal pause.

## Controls and recovery

- Optional manual control: configure a local hotkey to send Ctrl+D only while the verified Skydive toolbar is focused and idle. Do not use that shortcut in other apps.
- Pinch to zoom; in Control mode select Pan to move the view, Scroll to swipe vertically or horizontally even while zoomed, or Drag to move Windows items. Fit resets to Scroll. Hold still then lift to right-click. Switch to Low data on cellular. Tap Type only after checking the destination field. Do not send passwords through this prototype.
- Windows can block simulated input to applications with higher permissions. Do not run the remote as administrator. Keep the PC's actual mouse available. If the toolbar is hidden, use the Skydive taskbar icon.
- If PC received advances but Skydive does not respond, check that the Skydive microphone is listening and CABLE Output is selected. Quit and reopen Skydive if Windows changed audio endpoints.
- For normal laptop dictation or calls after testing, switch Windows Settings > System > Sound > Input back to **Microphone Array**. Change it to **CABLE Output** when using this remote. This program never changes the system default for you.
- If the private page is unavailable, check both Tailscale clients, the active panel, and your phone's browser. Use the current address on the panel. A lock screen, sleep, or stopping the host will interrupt access.

## Technical notes

The Windows host uses Python 3.11 with Tk, Pillow, qrcode, aiohttp and webauthn. The launcher checks for libraries and can fetch missing wheels from PyPI into **%LOCALAPPDATA%\SkydiveRemote\packages**. The program listens on loopback port 18764. A foreground Tailscale Serve process proxies private HTTPS port 9443. Other port assignments remain in place. The host uses no Funnel, public URL, firewall exception or keyboard hook.

Only the Tailscale account that owns the PC and its iOS peer addresses at launch can reach the pairing page through Serve. A fresh passkey assertion requires user verification, the exact site origin, the registered Tailscale device and the account on the PC. Only the public credential and device binding are saved under %LOCALAPPDATA%/SkydiveRemote/phone.json outside the project. The host never receives biometric data. No temporary reconnect token grants access once a passkey is registered. A single paired browser receives JPEG frames over a secure WebSocket and sends 24 kHz mono PCM while talking. No desktop recordings or audio files are created by the host. The active QR and PIN are generated at runtime. Other programs on the PC are part of the trusted local environment.

Run **python -B -m unittest -v test_server test_voice_start test_reply_reader test_supervisor test_tray test_crash_log test_speaker** on Windows to check the protocol and toolbar guards with fake devices. Crash tests use a disposable child process and temporary logs. Set the environment variable **SKY_TEST_OCR** to **1** to include the Windows text recognition test. Set **SKY_TEST_TRAY** to **1** to include a temporary Windows panel that tests minimize, tray activation and restoring from the desktop shortcut. **python -B test_browser.py** uses Playwright and Edge with a simulated desktop and fake microphone. **python -B test_passkey_browser.py** exercises enrollment, app switching, reauthentication, server outages, restart and revocation with a simulated platform authenticator. **python -B test_cable.py** sends a brief quiet synthetic test through only the named VB-CABLE devices. Turn off Skydive and other recording apps before running that hardware diagnostic.

[Windows Skydive guide](https://learn.chatgpt.com/docs/features/skydive) · [Tailscale Serve](https://tailscale.com/docs/features/tailscale-serve) · [VB-CABLE](https://vb-audio.com/Cable/) · [Windows input restrictions](https://learn.microsoft.com/en-us/windows/win32/api/winuser/nf-winuser-sendinput)

[Apple passkeys](https://support.apple.com/guide/iphone/use-passkeys-to-sign-in-to-websites-and-apps-iphf538ea8d0/ios) | [Microsoft Authenticator limitations](https://learn.microsoft.com/en-us/entra/identity/authentication/passkey-faq) | [Stream Deck Mobile networking](https://help.elgato.com/hc/en-us/articles/360030677052-Elgato-Stream-Deck-Mobile-Pairing-and-Connection-Troubleshooting)

[Microsoft Task Scheduler security contexts](https://learn.microsoft.com/en-us/windows/win32/taskschd/security-contexts-for-running-tasks)

## Windows lock recovery (v13)

The locked screen distinguishes Windows authentication from Skydive Remote Face ID. It checks Windows availability while the existing paired iPhone is viewing the page, shows a separate RustDesk recovery address only after a local administrator verifies setup, and returns to the passkey prompt once the PC is ready. It never accepts the Windows PIN. See WINDOWS-RECOVERY.md before installing the optional companion. Do not rely on this path before local acceptance testing.
