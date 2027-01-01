import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from threads import agent_skills as skills
from threads import buffer_uploader as buf


class AgentSkillsTests(unittest.TestCase):
    def test_sales_unconfigured_message(self):
        with patch.dict("os.environ", {}, clear=True):
            res = skills.fetch_sales_summary({})
            self.assertFalse(res["ok"])
            self.assertFalse(res["configured"])
            msg = skills.format_sales_telegram({}, sales=res)
            self.assertIn("ADMIN_SECRET", msg)

    def test_daily_report_combines_sections(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "agent_memory.json"
            sales = {
                "ok": True,
                "configured": True,
                "total_keys": 5,
                "active_keys": 4,
                "total_orders": 3,
                "paid_orders": 2,
                "pending_orders": 1,
                "revenue_vnd": 548000,
                "recent_pending": [
                    {"payment_code": "TVM123", "plan_name": "30 ngày", "amount_vnd": 49000}
                ],
            }
            pub = {
                "unposted_total": 3,
                "posted_total": 10,
                "unposted_tiktok": [1, 2],
                "unposted_youtube": [1],
            }
            txt = skills.build_daily_hub_report({}, publish_report=pub, sales=sales, memory_path=p)
            self.assertIn("548.000đ", txt)
            self.assertIn("TVM123", txt)
            self.assertIn("Chưa đăng: <b>3</b>", txt)

    def test_buffer_unconfigured_and_url_validation(self):
        with patch.dict("os.environ", {}, clear=True):
            self.assertIn("BUFFER_API_KEY", buf.format_buffer_status_telegram({}))
        with self.assertRaises(ValueError):
            buf.create_buffer_video_post("fake-key", "ch1", "hello", "/local/file.mp4")
