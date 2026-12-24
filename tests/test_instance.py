import socket
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from core import instance
from core.config import API_KEYS_FILE, AppConfig, move_api_keys, read_config, save_config
from core.types import STTEngineType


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
        new = read_config(path)
        self.assertEqual((new.glossary, new.translation.gemini_api_key), ("ペコラ", "test-key"))
        self.assertEqual(new.audio.ws_port, 8770)
        self.assertEqual((new.display.position_x, new.display.position_y), (140, 240))
        self.assertFalse(new.hotkeys.enabled)
        self.assertFalse(new.display.click_through)
        self.assertEqual(instance.list_configs(self.root), [self.base, path])

    def test_api_keys_are_only_in_the_secret_file(self):
        self.assertNotIn("api_key", self.base.read_text(encoding="utf-8"))
        self.assertIn("test-key", (self.root / API_KEYS_FILE).read_text(encoding="utf-8"))
        self.assertEqual(read_config(self.base).translation.gemini_api_key, "test-key")

    def test_each_config_has_its_own_keys(self):
        path = instance.create_config("b", 8770, self.base, self.root)
        config = read_config(path)
        config.translation.gemini_api_key = ""
        config.translation.openai_api_key = "other"
        save_config(config, path)
        first, second = read_config(self.base).translation, read_config(path).translation
        self.assertEqual((first.gemini_api_key, first.openai_api_key), ("test-key", ""))
        self.assertEqual((second.gemini_api_key, second.openai_api_key), ("", "other"))

    def test_keys_move_out_of_a_config_of_an_older_version(self):
        old = self.root / "config-old.yaml"
        old.write_text(
            "stt:\n  api_key: ''\ntranslation:\n  gemini_api_key: old-key\n  timeout: 7.0\n",
            encoding="utf-8")
        move_api_keys(old)
        self.assertNotIn("api_key", old.read_text(encoding="utf-8"))
        config = read_config(old)
        self.assertEqual((config.translation.gemini_api_key, config.translation.timeout),
                         ("old-key", 7.0))
        self.assertEqual(read_config(self.base).translation.gemini_api_key, "test-key")

    def test_broken_secret_file_is_not_overwritten(self):
        secret = self.root / API_KEYS_FILE
        broken = "config.yaml: [secret-key"
        secret.write_text(broken, encoding="utf-8")
        before = self.base.read_text(encoding="utf-8")
        with self.assertRaises(Exception):
            read_config(self.base)
        with self.assertLogs("core.config", "ERROR") as logs, self.assertRaises(Exception):
            save_config(AppConfig(), self.base)
        self.assertNotIn("secret-key", "".join(logs.output))
        self.assertEqual(secret.read_text(encoding="utf-8"), broken)
        self.assertEqual(self.base.read_text(encoding="utf-8"), before)

    def test_config_with_the_removed_vosk_engine_uses_whisper(self):
        old = self.root / "config-old.yaml"
        old.write_text("stt:\n  engine: vosk\n  language: en\n", encoding="utf-8")
        config = read_config(old)
        self.assertEqual((config.stt.engine, config.stt.language),
                         (STTEngineType.FASTER_WHISPER, "en"))
        save_config(config, old)
        self.assertIn("engine: faster_whisper", old.read_text(encoding="utf-8"))

    def test_bad_or_taken_names_are_refused(self):
        instance.create_config("a", 8770, None, self.root)
        for name in ("", "  ", "../x", "a/b", "a:b", "x.", "a", "A"):
            with self.subTest(name), self.assertRaises(ValueError):
                instance.create_config(name, 8770, None, self.root)

    def test_broken_file_is_not_read_as_defaults(self):
        self.base.write_text("audio: [broken", encoding="utf-8")
        with self.assertRaises(Exception):
            read_config(self.base)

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
