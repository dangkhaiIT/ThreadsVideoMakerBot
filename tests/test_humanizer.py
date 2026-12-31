import unittest

from threads.humanizer import humanize_vi


class HumanizerTests(unittest.TestCase):
    def test_removes_stiff_ai_cliches(self):
        raw = "Trong thế giới hiện đại, không thể phủ nhận rằng tool này là giải pháp toàn diện!!!"
        cleaned = humanize_vi(raw)
        self.assertNotIn("trong thế giới hiện đại", cleaned.lower())
        self.assertNotIn("không thể phủ nhận rằng", cleaned.lower())
        self.assertNotIn("giải pháp toàn diện", cleaned.lower())
        self.assertIn("cách làm trọn gói", cleaned.lower())
        self.assertNotIn("!!!", cleaned)

    def test_preserves_multiline_structure(self):
        raw = "Dòng một.\n\nTóm lại, rất ổn."
        cleaned = humanize_vi(raw)
        self.assertIn("\n\n", cleaned)
        self.assertIn("Nói gọn là rất ổn.", cleaned)
