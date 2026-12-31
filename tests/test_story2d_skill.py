import unittest
from unittest.mock import patch

from threads import story2d_skill as s2d


class Story2DSkillTests(unittest.TestCase):
    def test_parse_2d_command_variants(self):
        one = s2d.parse_2d_command("Phòng trọ năm trăm nghìn")
        self.assertEqual(one["script"], "Phòng trọ năm trăm nghìn")
        self.assertEqual(one["title"], "ĐÊM THỨ HAI.")

        three = s2d.parse_2d_command("ĐÊM 3 | TỦ GỖ | Ổ khóa tự mở.")
        self.assertEqual(three["title"], "ĐÊM 3")
        self.assertEqual(three["subtitle"], "TỦ GỖ")
        self.assertEqual(three["script"], "Ổ khóa tự mở.")

    def test_not_ready_message_when_missing(self):
        with patch.object(s2d, "locate_story2d_dir", return_value=None):
            st = s2d.check_story2d_readiness()
            self.assertFalse(st["ok"])
            msg = s2d.format_story2d_not_ready(st)
            self.assertIn("Story2DStudio", msg)
            self.assertIn("/2d", msg)
