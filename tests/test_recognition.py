import unittest

import numpy as np

from stt.faster_whisper_stt import rejection_reason
from stt.segmenter import FRAME, SpeechSegmenter


def make(probabilities, **options):
    """A segmenter fed one frame per probability; frame i holds the value i."""
    it = iter(probabilities)
    options = dict(threshold=0.5, min_speech_ms=64, min_silence_ms=160, speech_pad_ms=64) | options
    seg = SpeechSegmenter(probability=lambda frame: next(it), **options)
    pcm = np.repeat(np.arange(len(probabilities), dtype=np.int16), FRAME)
    return seg, pcm


def span(utterance):
    return int(utterance[0]), int(utterance[-1])


class SegmenterTest(unittest.TestCase):
    def test_splits_at_pause_and_pads(self):
        seg, pcm = make([0] * 5 + [1] * 10 + [0] * 10 + [1] * 10 + [0] * 10)
        # Odd chunk sizes, as the audio sources deliver them
        out = [u for i in range(0, len(pcm), 777) for u in seg.feed(pcm[i : i + 777].tobytes())]
        self.assertEqual([span(u) for u in out], [(3, 16), (23, 36)])

    def test_short_pause_does_not_split(self):
        seg, pcm = make([1] * 10 + [0] * 3 + [1] * 10 + [0] * 6)
        self.assertEqual(len(seg.feed(pcm.tobytes())), 1)

    def test_long_speech_is_cut_at_quiet_moment_without_loss(self):
        probs = [1] * 24 + [0.4] * 3 + [1] * 30
        seg, pcm = make(probs, max_speech_s=1.0)
        out = seg.feed(pcm.tobytes())
        out.append(seg.flush())
        self.assertIn(span(out[0])[1], (24, 25, 26))
        np.testing.assert_array_equal(np.concatenate(out), pcm)

    def test_click_is_ignored(self):
        seg, pcm = make([0] * 5 + [1] + [0] * 10)
        self.assertEqual(seg.feed(pcm.tobytes()), [])

    def test_flush_ends_open_utterance(self):
        seg, pcm = make([1] * 10)
        self.assertEqual(seg.feed(pcm.tobytes()), [])
        self.assertEqual(span(seg.flush()), (0, 9))
        self.assertIsNone(seg.flush())


class WhisperFilterTest(unittest.TestCase):
    def reason(self, text, no_speech, logprob):
        return rejection_reason(text, no_speech, logprob, 0.7)

    def test_confident_speech_is_kept_despite_no_speech_prob(self):
        self.assertEqual(self.reason("回復アイテムを使う", 0.83, -0.19), "")

    def test_unsure_text_without_speech_is_dropped(self):
        self.assertTrue(self.reason("次の曲は", 0.83, -1.4))

    def test_greetings_are_only_dropped_without_speech(self):
        self.assertEqual(self.reason("ありがとうございます。", 0.1, -0.2), "")
        self.assertTrue(self.reason("ありがとうございます。", 0.8, -0.2))

    def test_known_hallucination_is_dropped(self):
        self.assertTrue(self.reason("ご視聴ありがとうございました", 0.0, -0.1))


if __name__ == "__main__":
    unittest.main()
