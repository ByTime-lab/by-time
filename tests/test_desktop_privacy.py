"""The desktop diagnostics boundary uses synthetic faults, never a real WebView or tray."""

from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import logging
from pathlib import Path
import sys
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

import desktop
import desktop_tray


SENTINEL = "synthetic-private"
DETAIL = f"测试目录/{SENTINEL}照片.jpg?" + f"invitation={SENTINEL}#私有凭证"


def background_fault():
    raise RuntimeError(DETAIL)


class DesktopPrivacyTests(unittest.TestCase):
    def setUp(self):
        cache = Path(__file__).resolve().parents[1] / ".cache" / "desktop-tests"
        cache.mkdir(parents=True, exist_ok=True)
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(dir=cache)))
        self.cache = self.root / SENTINEL
        self.args = ["--data-dir", str(self.root), "--db", str(self.root / "unused.sqlite3"),
                     "--cache-dir", str(self.cache)]

    def check_private(self, *values):
        for value in values:
            # Never copy potentially private diagnostics into a failure report.
            self.assertFalse(any(marker in str(value) for marker in
                                 (SENTINEL, "Traceback", "照片.jpg", "invitation=", "私有凭证")))

    def test_driver_messages_background_exception_and_failed_startup(self):
        console, previous_sink = StringIO(), StringIO()
        logger = logging.getLogger("synthetic.driver")
        handler = logging.StreamHandler(previous_sink)
        logger.addHandler(handler)
        self.addCleanup(logger.removeHandler, handler)
        before = logging.root.manager.disable, sys.stdout, sys.stderr, threading.excepthook

        def launch(*_):
            print(DETAIL)
            print(DETAIL, file=sys.stderr)
            logger.error("driver %s", DETAIL)
            worker = threading.Thread(target=background_fault, name=SENTINEL)
            worker.start()
            worker.join()
            try:
                background_fault()
            except RuntimeError:
                logger.exception("driver")
                raise OSError(DETAIL)

        with patch.object(desktop, "show_window", launch), redirect_stdout(console), redirect_stderr(console):
            self.assertEqual(desktop.main(self.args), 1)
        self.assertEqual(before, (logging.root.manager.disable, sys.stdout, sys.stderr, threading.excepthook))
        self.check_private(console.getvalue(), previous_sink.getvalue(),
                           (self.cache / "desktop.log").read_text(encoding="utf-8"))
        self.assertIn("步时", console.getvalue())
        self.assertFalse((self.root / "unused.sqlite3").exists())

    def test_startup_paths_and_unknown_cli_values_are_not_echoed(self):
        warnings = StringIO()
        with redirect_stderr(warnings), patch.object(desktop, "desktop_paths", side_effect=ValueError(DETAIL)):
            self.assertEqual(desktop.main(self.args), 1)
        with redirect_stderr(warnings), self.assertRaises(SystemExit):
            desktop.main(["--bad-option", DETAIL])
        self.check_private(warnings.getvalue())

    def test_only_controlled_startup_messages_are_shown(self):
        for key in ("target", "untrusted"):
            error = desktop.StartupError(key if key == "target" else DETAIL)
            console = StringIO()
            with patch.object(desktop, "show_window", side_effect=error), redirect_stderr(console):
                self.assertEqual(desktop.main(self.args), 1)
            self.check_private(console.getvalue(), (self.cache / "desktop.log").read_text(encoding="utf-8"))
            if key == "target":
                self.assertIn("缓存目录", console.getvalue())

    def test_driver_exit_message_cannot_escape_after_stderr_is_restored(self):
        for code, expected in [(None, 0), (0, 0), (1, 1), (DETAIL, 1)]:
            console = StringIO()
            with patch.object(desktop, "show_window", side_effect=SystemExit(code)), redirect_stderr(console):
                self.assertEqual(desktop.main(self.args), expected)
            self.check_private(console.getvalue(), (self.cache / "desktop.log").read_text(encoding="utf-8"))

    def test_http_worker_failure_does_not_print_request_or_address(self):
        server = object.__new__(desktop.DesktopHTTPServer)
        warnings = StringIO()
        with redirect_stderr(warnings):
            try:
                background_fault()
            except RuntimeError:
                server.handle_error(None, (SENTINEL, 123))
        self.check_private(warnings.getvalue())

    def test_tray_start_and_shutdown_warnings_never_keep_exception_details(self):
        companion, reminders = MagicMock(), MagicMock()
        companion.dispose.side_effect = RuntimeError(DETAIL)
        reminders.attach.side_effect = RuntimeError(DETAIL)
        tray = desktop_tray.WindowsTray(MagicMock(), MagicMock(), companion, reminders)
        with self.assertLogs("desktop_tray", logging.WARNING) as messages:
            tray.attach()
            tray.dispose()
            with patch.dict(sys.modules, {"System.Windows": SimpleNamespace(Forms=None)}):
                desktop_tray.attach_tray(MagicMock())
        self.assertEqual(len(messages.records), 3)
        self.assertTrue(all(record.exc_info is None for record in messages.records))
        self.check_private(*messages.output)


if __name__ == "__main__":
    unittest.main()
