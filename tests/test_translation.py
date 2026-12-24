import time
import unittest

from core.config import AppConfig
from core.events import EventBus
from core.pipeline import Pipeline, create_translator
from core.types import STTResult, TranslationBackend, TranslationResult
from translation.hy_mt import HyMTTranslator
from utils.glossary import parse_glossary, recognizer_keywords

GLOSSARY = """
# names
シマジロウ || 巧虎
鬼滅の刃 | きめつのやいば、キメツ | 鬼滅之刃
ペコラ
"""


class GlossaryTest(unittest.TestCase):
    def test_keywords_get_a_reading(self):
        self.assertEqual(
            recognizer_keywords(parse_glossary(GLOSSARY)),
            ["シマジロウ=しまじろう", "鬼滅の刃=きめつのやいば,キメツ", "ペコラ=ぺこら"],
        )

    def test_hy_mt_prompt_has_only_matching_terms(self):
        prompt = HyMTTranslator("hy-mt3", "http://x/v1", parse_glossary(GLOSSARY)).build_prompt(
            "シマジロウだ", "zh-TW"
        )
        self.assertIn("シマジロウ 翻译成 巧虎", prompt)
        self.assertNotIn("鬼滅", prompt)
        self.assertTrue(prompt.endswith("\n\nシマジロウだ"))

    def test_other_backends_get_glossary_in_system_prompt(self):
        config = AppConfig(glossary=GLOSSARY)
        config.translation.backend = TranslationBackend.OLLAMA
        config.translation.ollama_model = "qwen2.5:7b"
        translator = create_translator(config)
        self.assertIn("シマジロウ → 巧虎", translator._custom_prompt)
        self.assertIn("JSON", translator._custom_prompt)


class FakeAudio:
    def start(self): pass
    def stop(self): pass
    def read_chunk(self, num_samples=4800): return None


class FakeSTT:
    def start(self, on_result): self.say = lambda t: on_result(STTResult(text=t))
    def stop(self): pass
    def feed_audio(self, chunk): pass


class FakeTranslator:
    """Takes as many seconds as the text says."""
    def is_available(self): return True

    def translate(self, text, source, target, context, is_stale=None):
        time.sleep(float(text))
        return TranslationResult(source=text, romaji="", translation="" if is_stale() else text)


class FakeDisplay:
    def __init__(self): self.shown = []
    def show_status(self, message): pass
    def show_translation(self, result): self.shown.append((result.source, result.translation))


class OrderTest(unittest.TestCase):
    def run_lines(self, lines, backend, timeout=5.0):
        config = AppConfig()
        config.translation.backend = backend
        config.translation.timeout = timeout
        display, stt = FakeDisplay(), FakeSTT()
        import core.pipeline as module
        original = module.create_translator
        module.create_translator = lambda c: FakeTranslator()
        try:
            pipeline = Pipeline(config, EventBus(), display)
            pipeline.start(audio_source=FakeAudio(), stt_engine=stt)
        finally:
            module.create_translator = original
        for line in lines:
            stt.say(line)
        time.sleep(sum(map(float, lines)) + 0.3)
        pipeline.stop()
        return display.shown

    def test_fast_speech_loses_nothing(self):
        self.assertEqual(
            self.run_lines(["0.1", "0.11", "0.12"], TranslationBackend.OLLAMA),
            [("0.1", "0.1"), ("0.11", "0.11"), ("0.12", "0.12")],
        )

    def test_parallel_results_are_shown_in_order(self):
        self.assertEqual(
            self.run_lines(["0.4", "0.1"], TranslationBackend.GEMINI),
            [("0.4", "0.4"), ("0.1", "0.1")],
        )

    def test_line_past_deadline_shows_source_without_blocking_the_next(self):
        self.assertEqual(
            self.run_lines(["0.6", "0.1"], TranslationBackend.GEMINI, timeout=0.3),
            [("0.6", "(translation timed out)"), ("0.1", "0.1")],
        )


if __name__ == "__main__":
    unittest.main()
