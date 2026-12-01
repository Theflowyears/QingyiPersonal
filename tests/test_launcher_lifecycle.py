"""Process-level locks and startup cleanup, without starting the bot."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

import launcher


class LauncherLifecycleTests(unittest.TestCase):
    def test_managed_lock_allows_recovery_after_pid_reuse(self):
        with tempfile.TemporaryDirectory() as root:
            folder = Path(root)
            (folder / ".launcher.guard").write_bytes(b"1")
            (folder / "launcher.lock").write_text("42", encoding="ascii")
            self.addCleanup(launcher.release_lock, folder)
            with patch("bot.launcher_lock._pid_alive", return_value=True) as probe:
                self.assertTrue(launcher.acquire_lock(folder)[0])
                probe.assert_not_called()
            launcher.release_lock(folder)

    def test_competing_process_cannot_acquire_held_lock(self):
        with tempfile.TemporaryDirectory() as root:
            command = [sys.executable, "-B", "-c",
                       "import json,sys; from bot.launcher_lock import acquire_lock; "
                       "print(json.dumps(acquire_lock(sys.argv[1])))", root]

            self.assertTrue(launcher.acquire_lock(root)[0])
            try:
                blocked = subprocess.check_output(command, text=True, timeout=15)
                self.assertFalse(json.loads(blocked)[0])
            finally:
                launcher.release_lock(root)

            acquired = subprocess.check_output(command, text=True, timeout=15)
            self.assertTrue(json.loads(acquired)[0])

    def test_second_child_failed_start_stops_first_child(self):
        with tempfile.TemporaryDirectory() as root:
            folder = Path(root)
            child = Mock(pid=42)
            child.poll.return_value = None
            factory = Mock(side_effect=[child, OSError("fake startup failure")])
            with patch.object(launcher, "__file__", str(folder / "launcher.py")), \
                 patch.object(launcher, "load_env", return_value=True), \
                 patch.dict("os.environ", {"DATA_DIR": str(folder / "data"),
                                           "CEYLAN_ADMIN_HASH": "isolated"}), \
                 patch.object(launcher.subprocess, "Popen", factory), \
                 patch.object(launcher.signal, "signal"), patch.object(launcher.time, "sleep"):
                self.assertEqual(launcher.main(), 1)
            child.terminate.assert_called_once_with()
            child.wait.assert_called_once()
            self.assertFalse((folder / "data" / "launcher.lock").exists())
