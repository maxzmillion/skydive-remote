"""Main-thread pairing and disconnect controls for the private Windows host."""
import os
import tkinter as tk
import crash_log


BG = "#0a1419"
CARD = "#132228"
LINE = "#283940"
WHITE = "#f0f8f7"
MUTED = "#afc1c6"
MINT = "#75e5bf"
AMBER = "#ffcc87"
ROSE = "#ffacac"
FONT = "Segoe UI"
WIDTH, HEIGHT = 466, 666
BOARD = 212


def _qr_image(value, master):
    """Render locally, retaining a four-module quiet zone and integral pixels."""
    import qrcode
    from PIL import Image, ImageTk

    qr = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M, border=4)
    qr.add_data(value)
    qr.make(fit=True)
    matrix = qr.get_matrix()
    side = len(matrix)
    scale = BOARD // side
    if scale < 2:
        raise ValueError("Pairing URL too long to scan reliably")
    image = Image.new("L", (side, side))
    image.putdata([0 if dot else 255 for row in matrix for dot in row])
    nearest = getattr(Image, "Resampling", Image).NEAREST
    image = image.resize((side * scale, side * scale), resample=nearest)
    return ImageTk.PhotoImage(image, master=master)


def run(snapshot, rotate, revoke, quit_server, forget, shortcut, test_mic, supervised=False):
    """Run on the main thread. All callbacks must return without blocking."""
    try:
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Community.SkydiveRemote.Panel")
    except (OSError, AttributeError):
        pass
    root = tk.Tk()
    root.report_callback_exception = lambda kind, exc, tb: crash_log.record("callback", exc)
    root.title("Skydive Remote")
    icon = os.path.join(os.path.dirname(__file__), "Skydive.ico")
    if os.path.isfile(icon):
        try: root.iconbitmap(icon)
        except tk.TclError: pass
    root.configure(bg=BG)
    root.geometry(f"{WIDTH}x{HEIGHT}")
    root.minsize(WIDTH, HEIGHT)
    root.maxsize(WIDTH, HEIGHT)
    root.resizable(False, False)
    def on_map(event):
        if event.widget is root and root.state() == "normal":
            # Native SW_RESTORE can report the title bar's minimum size first.
            root.after_idle(restore_size)
    def restore_size():
        if root.state()=="normal" and (root.winfo_width(),root.winfo_height())!=(WIDTH,HEIGHT):
            root.geometry(f"{WIDTH}x{HEIGHT}")
    root.bind("<Map>",on_map,add="+")
    closed = False
    last_qr = None
    photo = None
    last_view = None

    def stop():
        nonlocal closed
        if closed:
            return
        closed = True
        try:
            quit_server()
        finally:
            root.destroy()

    # Keep the normal minimize button and Windows taskbar behavior untouched.
    # X hides the panel, while Stop server is the explicit shutdown action.
    try:
        from win_tray import Tray
        tray = Tray(root, icon)
    except (ImportError, OSError, AttributeError):
        tray = None
    root.protocol("WM_DELETE_WINDOW", tray.hide if tray else root.iconify)

    def label(parent, x, y, width, height, text="", size=14, color=WHITE,
              bold=False, align="center", family=FONT):
        item = tk.Label(
            parent, text=text, font=(family, -size, "bold" if bold else "normal"),
            fg=color, bg=parent.cget("bg"), anchor="w" if align == "left" else "center",
            justify=align, wraplength=width - 2, bd=0, padx=0, pady=0, highlightthickness=0,
        )
        item.place(x=x, y=y, width=width, height=height)
        return item

    def button(x, width, title, command, bg, fg, hover, y=607):
        item = tk.Button(
            root, text=title, font=(FONT, -14, "bold"), bd=0, relief="flat", cursor="hand2",
            bg=bg, fg=fg, activebackground=hover, activeforeground=fg, command=command,
            highlightthickness=0, padx=0, pady=0, takefocus=True,
        )
        item.place(x=x, y=y, width=width, height=41)
        item.bind("<Enter>", lambda event: item.configure(bg=hover))
        item.bind("<Leave>", lambda event: item.configure(bg=bg))
        return item

    logo = tk.Canvas(root, bg="#133b34", bd=0, highlightthickness=0)
    logo.place(x=18, y=17, width=40, height=40)
    for i, half in enumerate((3, 8, 13, 6, 3)):
        x = 8 + 6 * i
        logo.create_line(x, 20 - half, x, 20 + half, fill=MINT, width=3, capstyle="round")
    label(root, 70, 11, 238, 31, "Skydive Remote", 21, bold=True, align="left")
    label(root, 71, 41, 232, 18, "Windows host  /  Tailscale  /  v13", 12, MUTED, align="left")
    badge = label(root, 314, 23, 134, 28, "STARTING", 12, AMBER, True)
    badge.configure(bg="#29302d")

    def card():
        frame = tk.Frame(root, bg=CARD, highlightbackground=LINE, highlightthickness=1)
        frame.place(x=18, y=74, width=430, height=408)
        return frame

    pair = card()
    label(pair, 12, 10, 406, 31, "Pair your iPhone", 21, bold=True)
    scan_hint = label(pair, 10, 42, 410, 21, size=14, color=MUTED)
    code = label(pair, (430 - BOARD) // 2, 74, BOARD, BOARD, size=15, color=MINT, bold=True)
    address = label(pair, 9, 291, 412, 36, size=13, family="Consolas")
    pin_hint = label(pair, 10, 332, 410, 19, size=12, color=MUTED, bold=True)
    digits = label(pair, 10, 351, 410, 43, size=30, color=MINT, bold=True, family="Consolas")

    active = card()
    label(active, 12, 13, 406, 35, "iPhone connected", 22, bold=True)
    stream = label(active, 17, 54, 396, 42, size=15, color=MINT, bold=True)
    stream.configure(bg="#133b34")
    audio_title = label(active, 22, 107, 386, 23, size=15, bold=True, align="left")
    audio_note = label(active, 22, 132, 386, 65, size=14, color=MUTED, align="left")
    for y in (203, 306):
        tk.Frame(active, bg=LINE).place(x=22, y=y, width=386, height=1)
    label(active, 22, 214, 386, 23, "Speak to Skydive", 15, bold=True, align="left")
    label(active, 22, 238, 386, 61,
          "With the mic shortcut ready, tap to talk on the iPhone. Wait for Listening. For manual audio, turn off Auto-start Skydive and use Stream Deck.",
          14, MUTED, align="left")
    label(active, 22, 316, 386, 23, "Before disconnecting", 15, bold=True, align="left")
    label(active, 22, 341, 386, 56,
          "Tap Stop and wait for Stop confirmed. Disconnect only ends the remote link. Skydive may keep listening on this PC.",
          14, MUTED, align="left")

    waiting = card()
    wait_title = label(waiting, 18, 95, 394, 45, "Starting the host", 21, bold=True)
    wait_details = label(waiting, 26, 146, 378, 158, size=15, color=MUTED)
    saved = card()
    label(saved, 18, 8, 394, 34, "Ready for your iPhone", 21, bold=True)
    label(saved, 16, 41, 398, 31,
          "Scan in Camera, then unlock with your passkey.", 14, MUTED)
    saved_code = label(saved, (430 - BOARD) // 2, 77, BOARD, BOARD, size=14, color=MINT)
    saved_url = label(saved, 13, 298, 404, 54, size=13, family="Consolas")
    saved_url.configure(bg=BG, fg=MINT)
    startup_status = label(saved, 19, 359, 392, 34, "Checking Skydive", 14, MINT, True)
    status = label(root, 20, 544, 426, 58, size=13, color=MUTED)
    mic_status = label(root, 19, 488, 164, 51, size=13, color=MUTED, align="left")
    def local_mic():
        if not any(snapshot().get(key) for key in ("connected","testing","stopping")):
            shortcut.toggle_local(root.winfo_id())
    enable = button(183, 160, "Enable mic shortcut", local_mic, "#23363f", WHITE, "#304852", 495)
    test = button(351, 97, "Test both", test_mic, "#23363f", WHITE, "#304852", 495)

    def sound():
        try:
            os.startfile("ms-settings:sound")
        except (OSError, AttributeError):
            status.configure(text="Open Windows Settings, then System and Sound.", fg=AMBER)

    def confirm_forget():
        from tkinter import messagebox
        if messagebox.askyesno("Forget iPhone?",
                "Revoke this passkey on the PC? You will need a new pairing code to reconnect.",
                parent=root, default=messagebox.NO):
            forget()

    action = button(18, 135, "New code", rotate, MINT, BG, "#9bf1d4")
    button(163, 150, "Sound settings", sound, "#23363f", WHITE, "#304852")
    button(323, 125, "Stop server", stop, "#42282f", ROSE, "#5e313b")

    def draw(state):
        nonlocal photo, last_qr, last_view
        connected = bool(state.get("connected"))
        ready = bool(state.get("ready"))
        helper = shortcut.status()
        busy = helper in ("Waiting for Windows","Connecting") or state.get("testing") or state.get("stopping")
        enabled = helper == "Ready"
        mic_status.configure(text="Mic shortcut\n"+("Stopping" if state.get("stopping") else "Testing" if state.get("testing") else helper),
                             fg=MINT if enabled else AMBER)
        enable.configure(text="Disable shortcut" if enabled else "Enable mic shortcut",
                         state="disabled" if connected or busy or not ready else "normal")
        test.configure(state="normal" if ready and enabled and not connected and not busy and state.get("voiceReady") else "disabled")
        mic = connected and bool(state.get("mic"))
        seconds = max(0, int(state.get("seconds") or 0))
        pin = str(state.get("pin") or "") if ready and not connected and seconds else ""
        qr = str(state.get("qr") or "") if ready and not connected and seconds else ""
        secure = bool(state.get("secured"))
        view = active if connected else (saved if ready and secure else pair if pin or qr else waiting)
        if qr != last_qr:
            last_qr = qr
            code.configure(image="", text="")
            photo = None
            if qr:
                try:
                    photo = _qr_image(qr, root)
                except Exception:
                    # The numeric fallback still works if QR support is absent.
                    pass
            if photo is not None:
                code.configure(bg="white", image=photo)
            else:
                code.configure(bg=BG, text="Open the address below in Safari and enter the PIN.")
        if view != last_view:
            if view is not pair:
                digits.configure(text="")
                pin_hint.configure(text="")
                address.configure(text="")
            view.lift()
            action.configure(text="Disconnect" if connected else "Forget iPhone" if view is saved else "New code",
                             command=revoke if connected else confirm_forget if view is saved else rotate)
            last_view = view

        message = str(state.get("status") or "")
        if connected:
            badge.configure(text="MIC LIVE" if mic else "CONNECTED", fg=MINT, bg="#133b34")
            stream.configure(text="Phone microphone streaming" if mic else "Phone microphone idle",
                             fg=MINT if mic else MUTED, bg="#133b34" if mic else "#203138")
            if state.get("playback"):
                title = "Restore your speakers"
                detail = "In Sound settings, choose your physical speakers under Output. Avoid sending desktop audio into the virtual microphone."
            elif not state.get("cable"):
                title = "Virtual microphone unavailable"
                detail = "Desktop viewing still works. To send voice from your iPhone, install VB-CABLE on the PC and restart Windows."
            elif not state.get("preferred"):
                title = "Choose the virtual microphone"
                detail = "In Sound settings, select CABLE Output under Input. Keep your physical speakers selected under Output."
            else:
                title = "Virtual microphone ready"
                detail = "Windows is set to receive your voice through CABLE Output. Check that Skydive is listening before speaking."
            audio_title.configure(text=title, fg=MINT if state.get("preferred") and state.get("cable") and not state.get("playback") else AMBER)
            audio_note.configure(text=detail)
        elif view is saved:
            badge.configure(text="LOCKED", fg=MINT, bg="#133b34")
            startup_status.configure(text=str(state.get("app_status") or ""))
            # Address only. A saved iPhone still has to authenticate.
            url=str(state.get("url") or "")
            if saved_url.cget("text")!=url:
                saved_url.configure(text=url)
                try:
                    saved_code.photo=_qr_image(url+"/?v=11",root)
                    saved_code.configure(image=saved_code.photo,bg="white",text="")
                except Exception:
                    saved_code.configure(image="",bg=BG,text="Open the address below in Safari.")
        elif view is pair:
            badge.configure(text="PAIRING", fg=MINT, bg="#133b34")
            scan_hint.configure(text="Turn on Tailscale and scan with your iPhone camera."
                                if photo is not None else "Turn on Tailscale and use the PIN below.")
            address.configure(text=str(state.get("url") or ""))
            timer = f"{seconds // 60}:{seconds % 60:02d}"
            pin_hint.configure(text=(f"SAFARI PIN   ·   EXPIRES IN {timer}" if pin else f"EXPIRES IN {timer}"))
            digits.configure(text=pin[:4] + "  " + pin[4:] if pin else "")
        else:
            badge.configure(text="STANDBY" if ready else "WAITING", fg=AMBER, bg="#353028")
            wait_title.configure(text="Waiting for your iPhone" if ready else "Waiting for the host")
            wait_details.configure(text="Reconnect from your phone or select New code to pair again."
                                   if ready else (message or "Preparing the private connection."))
        seconds_left=state.get("remembered",0)
        if ready and secure:
            message=state.get("key_error") or ("Passkey saved. Disconnect ends only the live session." if connected else
                                                "No live session. Stop server keeps your passkey.")
        if connected and state.get("sound") and not state.get("key_error"):
            message="PC sound is streaming to the iPhone. Turn off Sound on the phone or select Disconnect here."
        if seconds_left and ready:
            message=f"Reconnect enabled for {(seconds_left+59)//60} more min. " + ("Disconnect to revoke." if connected else "New code revokes access.")
        if not connected and ready:
            if enabled:
                message=("X sends the remote to the system tray. Minimize keeps it on the taskbar. Stop server shuts it down."
                         if tray else "X minimizes the remote. Stop server shuts it down.")
            elif helper=="Connecting":
                message="Connecting to the Windows mic shortcut. Your microphone stays off."
            else:
                message="Enable the shortcut for remote start and stop. Approve the Windows prompt if asked."
            message=state.get("mic_test") or message
        status.configure(text=message if ready or connected else "Pairing is paused until the host is ready.",
                         fg=MUTED if ready else AMBER)

    def tick():
        if closed:
            return
        state_failed = False
        try:
            state=snapshot()
            if state.get("worker_failed"):
                state_failed = True
                root.destroy()
                return
            draw(state)
            if tray:
                tray.update(state)
        except Exception as exc:
            crash_log.record("panel", exc)
            # Never keep a stale pairing secret on screen after a status failure.
            draw({"status": "Unable to read host status. Retrying the connection."})
        finally:
            if not closed and not state_failed:
                root.after(400, tick)

    try:
        tick()
        root.mainloop()
    finally:
        if tray:
            tray.close()
