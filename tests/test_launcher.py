import tempfile
import tkinter as tk
import unittest
from pathlib import Path
from unittest import mock

import launcher
from core import instance
from core.config import AppConfig, save_config


class SecondLauncherTest(unittest.TestCase):
    """With a launcher already open, another one shows it and exits."""

    def run_second(self, argv, listening):
        sent = []

        def send(path, command):
            sent.append((path, command))
            return path in listening

        with mock.patch.object(instance, "claim", return_value=False), \
                mock.patch.object(instance, "send", send), \
                mock.patch.object(launcher.tk, "Tk") as window, \
                mock.patch("sys.argv", ["launcher.py", *argv]), \
                self.assertRaises(SystemExit):
            launcher.main()
        window.assert_not_called()
        return sent

    def test_shows_the_open_one(self):
        self.assertEqual(
            self.run_second([], [instance.LAUNCHER]), [(instance.LAUNCHER, instance.SHOW)]
        )

    def test_selects_the_requested_config(self):
        path = Path("config2.yaml")
        self.assertEqual(self.run_second(["--select", str(path)], [path]), [(path, instance.SHOW)])


class LauncherTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "config.yaml"
        save_config(AppConfig(), self.path)
        self.broken = Path(folder.name) / "config-broken.yaml"
        self.broken.write_text("audio: [", encoding="utf-8")

        self.running = set()
        self.process = mock.Mock(**{"poll.return_value": None})
        for name, replacement in {
            "list_configs": lambda: [self.path, self.broken],
            "is_running": lambda path: path in self.running,
            "start": mock.Mock(return_value=self.process),
            "send": mock.Mock(return_value=True),
            "listen": mock.Mock(),
        }.items():
            patch = mock.patch.object(instance, name, replacement)
            patch.start()
            self.addCleanup(patch.stop)

        self.root = tk.Tk()
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        self.launcher = launcher.Launcher(self.root)

    def button(self):
        button = self.launcher._run_button
        return button.cget("text"), button.instate(["!disabled"])

    def test_one_button_starts_and_stops(self):
        self.assertEqual(self.button(), ("Start", True))
        self.launcher._run_button.invoke()
        instance.start.assert_called_once_with(self.path)
        # A double click must not stop it again
        self.assertEqual(self.button(), ("Start", False))

        self.running.add(self.path)
        self.launcher._update_state()
        self.assertEqual(self.button(), ("Stop", True))
        self.launcher._run_button.invoke()
        instance.send.assert_called_once_with(self.path, instance.STOP)
        self.assertEqual(self.button(), ("Stop", False))

    def test_broken_config_can_not_be_started(self):
        self.launcher._select(str(self.broken))
        self.assertEqual(self.button(), ("Start", False))
        self.launcher.start()
        instance.start.assert_not_called()

    def test_error_stays_until_the_edits_change(self):
        panel = self.launcher._shown
        panel._audio_source_var.set("chrome_tab")
        panel._ws_port_var.set(80)
        self.launcher._update_state()
        self.assertEqual(self.launcher._message.cget("text"), "Changes not applied yet")
        self.assertFalse(self.launcher.apply())
        self.launcher._update_state()
        self.assertIn("1024", self.launcher._message.cget("text"))
        self.launcher.revert()
        self.assertEqual(self.launcher._message.cget("text"), "")


if __name__ == "__main__":
    unittest.main()
