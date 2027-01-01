import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import threads_maker as maker
from threads.hook_agent import review_post
from video_creation import threads_video


class StopAtVoice(Exception):
    pass


class HookTest(unittest.TestCase):
    def setUp(self):
        self.response = dict(
            scores=[16] * 5, hooks=["Bất ngờ quá!", "Chuyện gì xảy ra?", "Bạn thấy sao?"], best=1
        )
        self.args = maker.build_arg_parser().parse_args(
            ["--hook-style", "auto", "--min-viral-score", "80"]
        )
        self.post = {"thread_title": "Hôm qua mình đi ăn.", "comments": []}

    def process(self):
        with patch.object(maker, "extract_threads_post", return_value=self.post), patch.object(
            maker, "generate_threads_tts", side_effect=StopAtVoice
        ):
            maker._process_single_thread("https://www.threads.com/@demo/post/abc123", self.args, [])

    @patch("threads.hook_agent.ai_generate_short_text")
    def test_threshold_and_narration(self, ai):
        ai.return_value = json.dumps(self.response)
        with self.assertRaises(StopAtVoice):
            self.process()
        with tempfile.TemporaryDirectory() as tmp, patch.object(
            threads_video, "_synthesize_text", side_effect=StopAtVoice
        ) as voice, self.assertRaises(StopAtVoice):
            threads_video.generate_threads_tts(self.post, Path(tmp), silence_duration=0)
        self.assertEqual(voice.call_args.args[0], "Chuyện gì xảy ra? Hôm qua mình đi ăn.")
        self.assertEqual(self.post["thread_title"], "Hôm qua mình đi ăn.")

    @patch("threads.hook_agent.ai_generate_short_text")
    def test_skips_before_voice(self, ai):
        self.args.min_viral_score = 81
        for ai.return_value in (json.dumps(self.response), None, "bad json"):
            with self.assertRaises(maker.ReviewSkipped):
                self.process()

    @patch("threads.hook_agent.ai_generate_short_text")
    def test_disabled(self, ai):
        self.args.hook_style = "off"
        self.args.min_viral_score = 0
        with self.assertRaises(StopAtVoice):
            self.process()
        ai.assert_not_called()

    @patch("threads.hook_agent.ai_generate_short_text")
    def test_invalid_response(self, ai):
        for change in ({"best": -1}, {"scores": [21] * 5}, {"hooks": ["x"] * 3}, {}):
            ai.return_value = json.dumps({**self.response, **change})
            with self.assertRaises(ValueError):
                review_post("post", "", "ollama", None, None, ["bất ngờ"])
