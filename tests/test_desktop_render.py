import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

import threads_maker as maker
from threads_gui import _desktop_product_args
from video_creation import threads_video as video


class DesktopRenderTests(unittest.TestCase):
    def test_respects_max_comments_and_selected_ids(self):
        args = maker.build_arg_parser().parse_args(
            ["--max-comments", "12", "--hook-style", "off", "--min-viral-score", "0"]
        )
        post = {
            "thread_title": "Gốc",
            "comments": [{"comment_id": "c1", "comment_body": "Bình luận 1"}],
        }
        with patch.object(maker, "extract_threads_post", return_value=post) as fetch, patch.object(
            maker, "generate_threads_tts", side_effect=StopIteration
        ) as tts, self.assertRaises(StopIteration):
            maker._process_single_thread("https://www.threads.com/@demo/post/abc123", args, [])
        self.assertEqual(fetch.call_args.kwargs["max_comments"], 12)
        self.assertEqual(len(tts.call_args.kwargs["threads_obj"]["comments"]), 1)

    def test_no_stale_product(self):
        self.assertEqual(_desktop_product_args({"product_title": "old"}), ["--video-goal", "view"])
        with self.assertRaises(ValueError):
            _desktop_product_args({"video_goal": "affiliate_reviews"})

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg required")
    def test_product_card_with_and_without_photo(self):
        for with_photo in (False, True):
            with self.subTest(photo=with_photo), tempfile.TemporaryDirectory() as temp:
                folder = Path(temp)
                (folder / "png").mkdir()
                photo = folder / "png/title.png"
                Image.new("RGB", (380, 220), "white").save(photo)
                args = maker.build_arg_parser().parse_args(
                    _desktop_product_args(
                        {
                            "video_goal": "affiliate_reviews",
                            "product_title": "Bình giữ nhiệt",
                            "product_pitch": "Xem sản phẩm nhé.",
                            "product_image": str(photo) if with_photo else "",
                        }
                    )
                )
                self.assertEqual(args.video_goal, "affiliate_reviews")
                self.assertEqual(args.product_title, "Bình giữ nhiệt")
                self.assertEqual(args.product_image, str(photo) if with_photo else "")

                def synth(text, path, **kwargs):
                    video.create_silence_mp3(path, 0.6)

                with patch.object(video, "_synthesize_text", side_effect=synth) as tts:
                    audio, segments, duration = video.generate_threads_tts(
                        {"thread_title": "Gợi ý hôm nay.", "comments": []},
                        folder,
                        video_goal=args.video_goal,
                        product_title=args.product_title,
                        product_pitch=args.product_pitch,
                        product_image=args.product_image,
                    )
                self.assertTrue(audio.is_file())
                self.assertEqual(len(segments), 2)
                self.assertEqual(segments[-1][0].name, "product_showcase.png")
                self.assertTrue(segments[-1][0].is_file())
                self.assertIn("sản phẩm", tts.call_args.args[0])
                self.assertGreater(duration, 3.5)
