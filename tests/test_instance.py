import socket
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from core import instance
from core.config import AppConfig, save_config


class InstanceTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.base = self.root / "config.yaml"
        config = AppConfig(glossary="ペコラ")
        config.translation.gemini_api_key = "test-key"
        config.display.position_x, config.display.position_y = 100, 200
        config.display.click_through = True
        save_config(config, self.base)

    def test_new_config_copies_settings_but_can_run_beside_the_original(self):
        path = instance.create_config("二號", 8770, self.base, self.root)
        self.assertEqual(path.name, "config-二號.yaml")
        new = instance.read_config(path)
        self.assertEqual((new.glossary, new.translation.gemini_api_key), ("ペコラ", "test-key"))
        self.assertEqual(new.audio.ws_port, 8770)
        self.assertEqual((new.display.position_x, new.display.position_y), (140, 240))
        self.assertFalse(new.hotkeys.enabled)
        self.assertFalse(new.display.click_through)
        self.assertEqual(instance.list_configs(self.root), [self.base, path])

    def test_bad_or_taken_names_are_refused(self):
        instance.create_config("a", 8770, None, self.root)
        for name in ("", "  ", "../x", "a/b", "a:b", "x.", "a", "A"):
            with self.subTest(name), self.assertRaises(ValueError):
                instance.create_config(name, 8770, None, self.root)

    def test_broken_file_is_not_read_as_defaults(self):
        self.base.write_text("audio: [broken", encoding="utf-8")
        with self.assertRaises(Exception):
            instance.read_config(self.base)

    def test_ports(self):
        self.assertEqual(instance.next_free_port([8765, 8766, 8768]), 8767)
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            s.listen()
            self.assertFalse(instance.port_is_free(s.getsockname()[1]))

    def test_command_reaches_only_the_process_listening_for_it_once(self):
        code = (
            "import sys; from core import instance\n"
            "instance.listen(sys.argv[1], 'stop', 'reload')\n"
            "for _ in sys.stdin: print(*(instance.received(sys.argv[1], c)"
            " for c in ('stop', 'reload')), flush=True)"
        )
        self.assertFalse(instance.send(self.base, instance.RELOAD))
        with subprocess.Popen(
            [sys.executable, "-c", code, str(self.base)], cwd=instance.ROOT,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, bufsize=1,
        ) as other:
            def ask():
                other.stdin.write("\n")
                return other.stdout.readline().strip()

            self.assertEqual(ask(), "False False")
            self.assertFalse(instance.send(self.root / "config2.yaml", instance.RELOAD))
            self.assertTrue(instance.send(self.base, instance.RELOAD))
            self.assertEqual([ask(), ask()], ["False True", "False False"])
            other.stdin.close()

    def test_running_is_seen_by_other_processes_until_exit(self):
        code = (
            "import sys; from core import instance\n"
            "print(instance.claim(sys.argv[1]), flush=True); sys.stdin.read()"
        )
        self.assertFalse(instance.is_running(self.base))
        with subprocess.Popen(
            [sys.executable, "-c", code, str(self.base)], cwd=instance.ROOT,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
        ) as other:
            self.assertEqual(other.stdout.readline().strip(), "True")
            self.assertTrue(instance.is_running(self.base))
            self.assertFalse(instance.claim(self.base))
            other.stdin.close()
            other.wait(10)
        self.assertFalse(instance.is_running(self.base))


if __name__ == "__main__":
    unittest.main()
