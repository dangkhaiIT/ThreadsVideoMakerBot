import tempfile
import unittest
from pathlib import Path

from threads import agent_memory as mem


class AgentMemoryTests(unittest.TestCase):
    def test_feedback_and_score_adjustment(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "agent_memory.json"
            mem.record_feedback("like", "Tâm sự công sở lương thấp", topic="congso", path=p)
            mem.record_feedback("dislike", "Tin tức chính trị xa lạ", topic="tintuc", path=p)
            self.assertGreater(mem.score_adjustment_for_text("Chuyện công sở đi làm", path=p), 0)
            self.assertLess(mem.score_adjustment_for_text("Tin tức chính trị hôm nay", path=p), 0)
            summary = mem.format_memory_telegram(path=p)
            self.assertIn("👍 1", summary)
            self.assertIn("👎 1", summary)

    def test_add_lesson_deduplicates(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "agent_memory.json"
            mem.add_lesson("Ưu tiên video dưới 90 giây", path=p)
            mem.add_lesson("ưu tiên video dưới 90 giây", path=p)
            loaded = mem.load_memory(path=p)
            self.assertEqual(len(loaded["lessons"]), 1)
