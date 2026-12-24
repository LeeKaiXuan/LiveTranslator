import tkinter as tk
import unittest

from core.config import AppConfig
from ui.settings_panel import SettingsPanel, merge


class SettingsPanelTest(unittest.TestCase):
    def setUp(self):
        self.root = tk.Tk()
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        self.config = AppConfig(glossary="ペコラ")
        self.config.display.opacity = 0.4139534
        self.panel = SettingsPanel(self.root, self.config)

    def test_only_edits_are_changes(self):
        self.assertEqual(self.panel.changes(), {})
        self.panel._ws_port_var.set(8790)
        self.panel._glossary_text.insert("end", "\nミコ")
        self.assertEqual(
            self.panel.changes(), {"audio": {"ws_port": 8790}, "glossary": "ペコラ\nミコ"}
        )

    def test_applying_keeps_what_the_instance_saved_meanwhile(self):
        self.panel._font_size_var.set(30)
        on_disk = self.config.model_copy(deep=True)
        on_disk.display.position_x = 555  # the subtitles were dragged
        on_disk.display.click_through = True
        new = merge(on_disk, self.panel.changes())
        self.assertEqual(new.display.font_size_translation, 30)
        self.assertEqual((new.display.position_x, new.display.click_through), (555, True))
        self.panel.mark_applied(new)
        self.assertEqual(self.panel.changes(), {})

    def test_invalid_number_is_reported(self):
        self.root.setvar(str(self.panel._ws_port_var), "abc")
        with self.assertRaises(ValueError):
            self.panel.changes()

    def test_process_picked_earlier_does_not_override_another_source(self):
        self.panel._processes = [type("P", (), {"pid": 42})]
        self.panel._audio_source_var.set("process")
        self.panel._update_process_list_state()
        self.panel._process_listbox.insert("end", "x")
        self.panel._process_listbox.selection_set(0)
        self.assertEqual(
            self.panel.changes(), {"audio": {"source_type": "process", "process_pid": 42}}
        )
        self.panel._audio_source_var.set("chrome_tab")
        self.assertEqual(self.panel.changes(), {"audio": {"source_type": "chrome_tab"}})

    def test_choosing_a_template_replaces_a_custom_prompt(self):
        self.config.translation.custom_prompt = "My own prompt"
        panel = SettingsPanel(self.root, self.config)
        self.assertEqual(panel.changes(), {})
        panel._prompt_template_var.set("formal")
        panel._on_template_changed()
        self.assertEqual(
            panel.changes(), {"translation": {"prompt_template": "formal", "custom_prompt": ""}}
        )

    def test_tabs_show_the_values_in_the_form(self):
        self.panel._audio_source_var.set("chrome_tab")
        self.root.setvar(str(self.panel._ws_port_var), "")  # being edited
        self.panel._ollama_model_var.set("hy-mt3:1.8b")
        self.panel.show_values()
        self.assertEqual(
            self.panel._tabs._values,
            ["Chrome tab :?", "Whisper, Japanese", "hy-mt3:1.8b", "1 term", "18 pt, 41%", "On"],
        )


if __name__ == "__main__":
    unittest.main()
