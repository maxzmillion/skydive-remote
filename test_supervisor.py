"""Tests of recovery policy without starting the host, Tailscale or Windows UI."""
import ctypes
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, call, patch

import supervisor as sup


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        self.record = self.enterContext(patch.object(sup, "_record"))
        self.sleep = self.enterContext(patch.object(sup.time, "sleep"))
        self.run_host = self.enterContext(patch.object(sup, "_run_host"))

    def test_manual_exit_is_final(self):
        self.run_host.return_value = 0
        self.assertEqual(sup.watch(), 0)
        self.run_host.assert_called_once_with()
        self.sleep.assert_not_called()

    def test_crash_and_launch_error_then_intentional_close(self):
        self.run_host.side_effect = [0xC0000005, OSError(2, "private text"), 0]
        self.assertEqual(sup.watch(), 0)
        self.assertEqual(self.sleep.call_args_list, [call(2), call(5)])
        self.assertNotIn("private text", str(self.record.call_args_list))

    def test_no_restart_storm(self):
        self.run_host.return_value = 1
        self.assertEqual(sup.watch(), 1)
        self.assertEqual(self.run_host.call_count, 1 + len(sup.RETRY_DELAYS))
        self.assertEqual(self.sleep.call_args_list, [call(d) for d in sup.RETRY_DELAYS])

    def test_healthy_period_resets_retry_budget(self):
        self.run_host.side_effect = [1, 1, 1, 0]
        with patch.object(sup.time, "monotonic", side_effect=[0, 1, 3, 4, 9, 320, 322]):
            self.assertEqual(sup.watch(), 0)
        self.assertEqual(self.sleep.call_args_list, [call(2), call(5), call(2)])

    def test_log_event_rejects_arbitrary_data(self):
        sup.log_event("serve-exit")
        sup.log_event("private text")
        sup.log_event({"host-ready": False})
        self.record.assert_called_once_with("serve-exit")


class RecoveryMarkerTests(unittest.TestCase):
    def test_marker_is_limited_to_the_same_sign_in(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(sup,"_marker",return_value=Path(tmp)/"recovery.active"), \
                patch.object(sup,"_session_key",return_value="1-1000") as key:
            self.assertFalse(sup.recovery_enabled())
            self.assertTrue(sup.set_recovery(True))
            self.assertTrue(sup.recovery_enabled())
            key.return_value="1-2000"
            self.assertFalse(sup.recovery_enabled())
            key.side_effect=OSError()
            self.assertFalse(sup.recovery_enabled())
            self.assertTrue(sup.set_recovery(False))
            self.assertFalse(sup.recovery_enabled())


class RestoreWindowTests(unittest.TestCase):
    def test_offscreen_panel_is_centered_without_resizing(self):
        with patch.object(sup, "_existing_window", return_value=42), \
                patch.object(ctypes, "windll", create=True) as dll:
            u = dll.user32
            def rect(hwnd, ptr):
                r = ptr._obj
                r.left, r.top, r.right, r.bottom = -32000, -32000, -31516, -31287
                return 1
            def work(action, param, ptr, flags):
                r = ptr._obj
                r.left, r.top, r.right, r.bottom = 0, 0, 1920, 1040
                return 1
            u.GetWindowRect.side_effect = rect
            u.MonitorFromRect.return_value = 0
            u.SystemParametersInfoW.side_effect = work
            self.assertTrue(sup._show_existing())
            self.assertEqual(u.SetWindowPos.call_args.args[2:], (718, 163, 0, 0, 0x13))
            u.SetForegroundWindow.assert_called_once()

    def test_visible_panel_preserves_position(self):
        with patch.object(sup, "_existing_window", return_value=42), \
                patch.object(ctypes, "windll", create=True) as dll:
            u = dll.user32
            u.GetWindowRect.return_value = 1
            u.MonitorFromRect.return_value = 1
            self.assertTrue(sup._show_existing())
            u.SetWindowPos.assert_not_called()


class HostTests(unittest.TestCase):
    def setUp(self):
        self.kernel = self.enterContext(patch.object(sup, "_kernel")).return_value
        self.windll = self.enterContext(patch.object(ctypes, "windll", create=True))
        self.windll.shell32.IsUserAnAdmin.return_value = 0
        self.record = self.enterContext(patch.object(sup, "_record"))
        self.watch = self.enterContext(patch.object(sup, "watch", return_value=0))
        self.show = self.enterContext(patch.object(sup, "_show_existing"))
        self.window = self.enterContext(patch.object(sup, "_existing_window",return_value=0))
        self.change = self.enterContext(patch.object(sup, "set_recovery",return_value=True))
        self.active = self.enterContext(patch.object(sup, "recovery_enabled",return_value=True))
        self.get_error = self.enterContext(patch.object(ctypes, "get_last_error", create=True, return_value=0))
        self.enterContext(patch.object(ctypes, "set_last_error", create=True))
        self.kernel.CreateEventW.return_value = 87

    def test_scheduler_never_rearms_after_stop_or_sign_out(self):
        self.active.return_value=False
        self.assertEqual(sup.main(False,recover=True),0)
        self.kernel.CreateEventW.assert_not_called()
        self.active.side_effect=[True,False]
        self.assertEqual(sup.main(False,recover=True),0)
        self.watch.assert_not_called()
        self.change.assert_not_called()

    def test_scheduler_recovers_both_and_leaves_healthy_host_alone(self):
        self.get_error.return_value=sup.ERROR_ALREADY_EXISTS
        self.assertEqual(sup.main(False,recover=True),0)
        self.show.assert_not_called()
        self.watch.assert_not_called()
        self.kernel.SetEvent.assert_not_called()
        self.get_error.return_value=0
        self.assertEqual(sup.main(False,recover=True),0)
        self.watch.assert_called_once()
        self.change.assert_not_called()

    def test_orphan_survives_until_stopped(self):
        self.window.side_effect=[19,19,0]
        self.active.side_effect=[True,True,False]
        self.kernel.WaitForSingleObject.return_value=258
        self.assertEqual(sup.main(False,recover=True),0)
        self.show.assert_not_called()
        self.watch.assert_not_called()
        self.kernel.WaitForSingleObject.assert_called_once_with(87,2000)

    def test_recovery_budget_exhaustion_disarms_task(self):
        self.watch.return_value=1
        self.assertEqual(sup.main(False,recover=True),1)
        self.change.assert_called_once_with(False)

    def test_launch_is_fixed_unelevated_and_waited(self):
        with patch.object(subprocess, "Popen") as popen, \
                patch.object(subprocess, "CREATE_NO_WINDOW", 0x08000000, create=True):
            popen.return_value.wait.return_value = 17
            self.assertEqual(sup._run_host(), 17)
            args = popen.call_args.args[0]
            self.assertEqual(Path(args[0]).name, "pythonw.exe")
            self.assertEqual(args[1:], ["-B", str(sup.ROOT / "server.py"), "--startup", "--supervised"])
            self.assertEqual(popen.call_args.kwargs["cwd"], sup.ROOT)
            self.assertTrue(popen.call_args.kwargs["close_fds"])
            self.assertFalse(popen.call_args.kwargs.get("shell"))

    def test_duplicate_is_quiet_at_signin_and_restores_on_manual_launch(self):
        self.get_error.return_value = sup.ERROR_ALREADY_EXISTS
        self.assertEqual(sup.main(True), 0)
        self.show.assert_not_called()
        self.assertEqual(sup.main(False), 0)
        self.show.assert_called_once_with()
        self.watch.assert_not_called()
        self.kernel.SetEvent.assert_not_called()
        self.assertEqual(self.kernel.CloseHandle.call_args_list, [call(87), call(87)])

    def test_manual_launch_during_retry_wakes_sleeping_owner(self):
        self.get_error.return_value = sup.ERROR_ALREADY_EXISTS
        self.show.return_value = False
        self.assertEqual(sup.main(False), 0)
        self.watch.assert_not_called()
        self.kernel.SetEvent.assert_called_once_with(87)

    def test_single_owner_releases_lock_on_exit(self):
        self.assertEqual(sup.main(True), 0)
        self.watch.assert_called_once()
        self.kernel.CloseHandle.assert_called_once_with(87)

    def test_owner_uses_interruptible_retry_delay(self):
        self.kernel.WaitForSingleObject.return_value = 0
        self.watch.side_effect = lambda wait: wait(5) or 0
        self.assertEqual(sup.main(False), 0)
        self.kernel.WaitForSingleObject.assert_called_once_with(87, 5000)

    def test_rejects_elevated_start(self):
        self.windll.shell32.IsUserAnAdmin.return_value = 1
        self.assertEqual(sup.main(True), 1)
        self.watch.assert_not_called()

    def test_serve_guard_owns_only_the_foreground_child_handle(self):
        child = Mock(args=["tailscale.exe", "serve", "--https=9443"], _handle=421)
        self.kernel.CreateJobObjectW.return_value = 97
        def check_limits(job, kind, info, size):
            self.assertEqual((job, kind, size), (97, 9, ctypes.sizeof(sup.ExtendedLimits)))
            limits = ctypes.cast(info, ctypes.POINTER(sup.ExtendedLimits)).contents
            self.assertEqual(limits.BasicLimitInformation.LimitFlags, 0x2000)
            return True
        self.kernel.SetInformationJobObject.side_effect = check_limits
        with patch.object(sup.atexit, "register") as on_exit:
            sup.guard_serve(child)
            self.kernel.AssignProcessToJobObject.assert_called_once_with(97,421)
            on_exit.assert_called_once_with(self.kernel.CloseHandle, 97)
            self.kernel.CloseHandle.assert_not_called()

    def test_guard_refuses_unrelated_apps(self):
        for args in (["ChatGPT.exe"], ["tailscale.exe","status"], ["pythonw.exe","server.py"]):
            with self.assertRaises(ValueError):
                sup.guard_serve(Mock(args=args))
        self.kernel.CreateJobObjectW.assert_not_called()

    def test_job_handle_released_on_assignment_error(self):
        child = Mock(args=["tailscale.exe", "serve"], _handle=7)
        self.kernel.CreateJobObjectW.return_value = 31
        self.kernel.AssignProcessToJobObject.side_effect = OSError()
        with self.assertRaises(OSError):
            sup.guard_serve(child)
        self.kernel.CloseHandle.assert_called_once_with(31)


if __name__ == "__main__":
    unittest.main()
