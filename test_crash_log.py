"""Private temporary logs and disposable child processes. No live host needed."""
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch

import crash_log as log
import supervisor


class CrashLogTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path = self.folder / "SkydiveRemote" / "crash.log"
        self.enterContext(patch.dict(os.environ, LOCALAPPDATA=str(self.folder)))
        self.enterContext(patch.object(log, "_role", "host"))
        self.enterContext(patch.object(log, "_recent", {}))

    def rows(self, path=None):
        return [json.loads(line) for line in (path or self.path).read_text().splitlines()]

    def test_allowlisted_metadata_only(self):
        # A trusted application frame with deliberately private local data.
        scope = {}
        exec(compile("def capture():\n    secret='private123'\n    raise OSError(5,secret)",
                     str(log.ROOT / "win_desktop.py"), "exec"), scope)
        try:
            scope["capture"]()
        except OSError as exc:
            exc.add_note("private123")
            log.record("capture", exc)
        row, = self.rows()
        self.assertEqual(row["frames"], ["win_desktop.py:3 in capture"])
        self.assertEqual(row["errno"], 5)
        self.assertEqual(row["error"], "OSError")
        self.assertEqual(row["pid"], os.getpid())
        for private in ("private123", "secret", "test_crash_log.py", str(log.ROOT)):
            self.assertNotIn(private, str(row))

    def test_rejects_free_text_and_does_not_format_exceptions(self):
        class PrivateException(Exception):
            def __str__(self):
                raise AssertionError("unexpected formatting")
        log.record("https://private.invalid")
        log.record({"startup-failed": True})
        log.record("thread", PrivateException("secret"), code="private", host_pid="secret")
        row, = self.rows()
        self.assertEqual(row["error"], "Exception")
        self.assertNotIn("exit_code", row)
        self.assertNotIn("host_pid", row)

    def test_callbacks_are_limited_but_crashes_are_kept(self):
        with patch.object(log, "monotonic", return_value=log._start + 1) as now:
            for _ in range(25):
                log.record("callback", ValueError("secret"))
            log.record("host-exit", code=0xC0000005, host_pid=123)
            log.record("host-exit", code=0xC0000005, host_pid=456)
            now.return_value += 60
            log.record("callback")
        rows = self.rows()
        self.assertEqual([r["event"] for r in rows], ["callback", "host-exit", "host-exit", "callback"])
        self.assertEqual(rows[1]["exit_hex"], "0xC0000005")
        self.assertEqual(rows[2]["host_pid"], 456)

    def test_two_bounded_files(self):
        with patch.object(log, "MAX_BYTES", 500):
            for i in range(20):
                log.record("host-exit", code=i)
        previous = self.path.with_name("crash.previous.log")
        self.assertEqual(set(self.path.parent.iterdir()), {previous, self.path})
        self.assertLessEqual(self.path.stat().st_size, 500)
        self.assertLessEqual(previous.stat().st_size, 500)
        self.assertEqual(self.rows()[-1]["exit_code"], 19)
        self.assertLess(self.rows(previous)[-1]["exit_code"], 19)

    def test_io_failure_does_not_prevent_recovery(self):
        self.path.parent.write_text("occupied")
        with patch.object(supervisor, "_run_host", side_effect=[OSError(5, "private"), 0]):
            wait = Mock()
            self.assertEqual(supervisor.watch(wait), 0)
            wait.assert_called_once_with(2)
        self.assertEqual(self.path.parent.read_text(), "occupied")

    def test_thread_and_async_hooks_exclude_context(self):
        with patch.object(sys, "excepthook"), patch.object(threading, "excepthook"), \
                patch.object(threading, "__excepthook__"):
            log.install("host")
            thread = threading.Thread(target=lambda: 1 / 0, name="private-thread")
            thread.start()
            thread.join(3)
        log.async_error(Mock(), {"message":"secret", "exception":RuntimeError("secret")})
        rows = self.rows()
        self.assertEqual([r["error"] for r in rows], ["ZeroDivisionError", "RuntimeError"])
        self.assertNotIn("secret", str(rows))
        self.assertNotIn("private-thread", str(rows))

    def test_clean_stop_is_not_a_crash(self):
        with patch.object(supervisor, "_run_host", return_value=0):
            self.assertEqual(supervisor.watch(), 0)
        self.assertFalse(self.path.exists())

    @unittest.skipUnless(os.name=="nt", "Uses the Windows pythonw launcher")
    def test_real_child_exception_abrupt_exit_and_recovery(self):
        # Only this stub executes. It never imports the production server or
        # touches the device, the network, credentials or the live supervisor.
        shutil.copyfile(log.__file__, self.folder / "crash_log.py")
        (self.folder / "server.py").write_text(
            "import os, pathlib, crash_log\n"
            "crash_log.install('host')\n"
            "marker = pathlib.Path('stage')\n"
            "if not marker.exists():\n"
            "    marker.write_text('failed')\n"
            "    raise ValueError('private123')\n"
            "if marker.read_text() == 'failed':\n"
            "    marker.write_text('abrupt')\n"
            "    os._exit(27)\n"
            "crash_log.record('host-ready')\n")
        delays = []
        with patch.object(supervisor, "ROOT", self.folder), patch.object(log, "_role", "supervisor"):
            self.assertEqual(supervisor.watch(delays.append), 0)
        self.assertEqual(delays, [2, 5])
        rows = self.rows()
        self.assertEqual([row["event"] for row in rows],
                         ["unhandled", "host-exit", "host-exit", "host-ready"])
        self.assertEqual(rows[0]["frames"], ["server.py:6 in module"])
        self.assertEqual(rows[0]["pid"], rows[1]["host_pid"])
        self.assertEqual(rows[2]["exit_code"], 27)
        self.assertNotIn("private123", str(rows))
        self.assertNotIn("private123", self.path.with_name("recovery.log").read_text())


if __name__ == "__main__":
    unittest.main()
