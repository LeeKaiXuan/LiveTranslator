import unittest
from pathlib import Path
from unittest import mock

import launcher
from core import instance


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


if __name__ == "__main__":
    unittest.main()
