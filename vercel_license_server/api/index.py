from __future__ import annotations

import sys
import urllib.parse
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from license_server import LicenseServerHandler  # noqa: E402


class handler(LicenseServerHandler):
    """Vercel Python Serverless entrypoint preserving original request path."""

    def _restore_path(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        qs = urllib.parse.parse_qs(parsed.query or "", keep_blank_values=True)
        vpath_list = qs.pop("__vpath", None)
        if vpath_list:
            real_path = vpath_list[0] or "/"
            if not real_path.startswith("/"):
                real_path = "/" + real_path
            new_query = urllib.parse.urlencode(qs, doseq=True)
            self.path = f"{real_path}?{new_query}" if new_query else real_path

    def do_GET(self) -> None:
        self._restore_path()
        super().do_GET()

    def do_POST(self) -> None:
        self._restore_path()
        super().do_POST()
