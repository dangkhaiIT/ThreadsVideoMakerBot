import unittest
from unittest.mock import patch

from threads import code_agent as ca


class CodeAgentTests(unittest.TestCase):
    def test_readiness_reports_missing_env(self):
        with patch.dict("os.environ", {}, clear=True), patch("shutil.which", return_value=None):
            st = ca.check_codex_readiness()
            self.assertFalse(st["ok"])
            self.assertIn("OPENAI_API_KEY", st["missing_env"])
            self.assertIn("GITHUB_TOKEN", st["missing_env"])
            msg = ca.format_readiness_error(st)
            self.assertIn("OPENAI_API_KEY", msg)
            self.assertIn("GITHUB_TOKEN", msg)

    def test_slugify_sanitizes_branch_name(self):
        self.assertEqual(ca._slugify("Fix bug: filter > 60s!"), "fix-bug-filter-60s")
