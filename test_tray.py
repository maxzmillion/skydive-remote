"""Tray tests. SKY_TEST_TRAY=1 also exercises a temporary real Windows icon."""
import ctypes as c
from ctypes import wintypes as w
import os
from pathlib import Path
import time
import tkinter as tk
from unittest.mock import Mock, patch
import unittest
import win_tray as tray

ICON = str(Path(__file__).resolve().with_name("Skydive.ico"))


class TrayTests(unittest.TestCase):
    def setUp(self):
        self.root = Mock()
        self.root.state.return_value = "normal"
        self.shell = {}
        for name in ("_top", "_load", "_create", "_subclass", "_notify", "_register",
                     "_remove", "_destroy", "_free", "_visible", "_focus"):
            self.shell[name] = self.enterContext(patch.object(tray, name, return_value=1))
        self.shell["_visible"].return_value = 0
        self.icon = tray.Tray(self.root, ICON)

    def test_add_failure_leaves_taskbar_and_frees_resources(self):
        self.shell["_notify"].return_value = False
        self.icon.hide()
        self.root.withdraw.assert_not_called()
        self.root.iconify.assert_called_once()
        self.shell["_destroy"].assert_called_once()
        self.shell["_free"].assert_called_once()

    def test_icon_only_while_hidden(self):
        self.icon.hide()
        self.icon.hide()
        self.root.withdraw.assert_called_once()
        self.root.iconify.assert_not_called()
        self.icon._message(1, tray.CALLBACK, 0, 0x10000 | 0x0401, 1, 0)
        self.icon._poll()
        self.root.deiconify.assert_called_once()
        self.icon.close()
        self.shell["_destroy"].assert_called_once()
        self.shell["_free"].assert_called_once()
        self.assertEqual([v.args[0] for v in self.shell["_notify"].call_args_list],
                         [tray.NIM_ADD,tray.NIM_SETVERSION,tray.NIM_DELETE])

    def test_explorer_restart(self):
        self.icon.hide()
        self.icon._message(1, self.icon.restart, 0, 0, 1, 0)
        self.shell["_notify"].side_effect = [0, 1, 1]
        self.icon._poll()
        self.root.deiconify.assert_not_called()
        self.assertEqual(self.shell["_notify"].call_args.args[0], tray.NIM_SETVERSION)
        self.icon._message(1, self.icon.restart, 0, 0, 1, 0)
        self.shell["_notify"].side_effect = None
        self.shell["_notify"].return_value = False
        self.icon._poll()
        self.root.deiconify.assert_called_once()

    def test_status_contains_no_connection_details(self):
        self.icon.hide()
        self.icon.update({"connected":True,"mic":True,"pin":"SECRET","url":"PRIVATE"})
        self.assertIn("Phone mic live",self.icon.tip)
        self.assertNotIn("SECRET",self.icon.tip)
        self.assertNotIn("PRIVATE",self.icon.tip)
        self.icon.close()
        self.root.after_cancel.assert_called_once()


@unittest.skipUnless(os.getenv("SKY_TEST_TRAY")=="1","Optional Explorer smoke test")
class ExplorerTests(unittest.TestCase):
    def test_native_window(self):
        u=c.WinDLL("user32")
        u.FindWindowW.restype=w.HWND
        root=tk.Tk()
        root.title("Skydive tray test "+str(os.getpid()))
        root.geometry("120x64+40+40")
        root.minsize(120,64)
        root.maxsize(120,64)
        root.resizable(False,False)
        root.iconbitmap(ICON)
        icon=tray.Tray(root,ICON)
        root.protocol("WM_DELETE_WINDOW",icon.hide)
        self.addCleanup(root.destroy)
        self.addCleanup(icon.close)
        def pump(seconds=.32):
            end=time.monotonic()+seconds
            while time.monotonic()<end:
                root.update()
                time.sleep(.01)
        pump()
        hwnd=tray._top(root.winfo_id(),2)
        self.assertTrue(hwnd)
        def window_size():
            rect=w.RECT()
            self.assertTrue(u.GetWindowRect(w.HWND(hwnd),c.byref(rect)))
            return rect.right-rect.left, rect.bottom-rect.top
        initial_size=window_size()
        def command(op):
            self.assertTrue(u.PostMessageW(w.HWND(hwnd),0x0112,op,0))
            pump()
        command(0xf020)  # Native minimize
        self.assertTrue(u.IsIconic(w.HWND(hwnd)))
        self.assertTrue(tray._visible(hwnd))
        self.assertFalse(icon.hwnd)
        u.ShowWindow(w.HWND(hwnd),9)
        pump()
        self.assertEqual(window_size(),initial_size)
        for restore in ("tray","desktop"):
            command(0xf060)  # Native close
            self.assertFalse(tray._visible(hwnd))
            self.assertTrue(icon.hwnd)
            self.assertEqual(root.state(),"withdrawn")
            self.assertEqual(u.FindWindowW("TkTopLevel",root.title()),hwnd)
            if restore=="desktop":
                u.ShowWindow(w.HWND(hwnd),9)
            else:
                self.assertTrue(u.PostMessageW(w.HWND(icon.hwnd),tray.CALLBACK,0,0x10000|0x0202))
            pump()
            self.assertTrue(tray._visible(hwnd))
            self.assertEqual(root.state(),"normal")
            self.assertFalse(icon.hwnd)
            self.assertEqual(tray._top(root.winfo_id(),2),hwnd)
            self.assertEqual(window_size(),initial_size)

if __name__=="__main__":
    unittest.main()
