"""Public release discovery. Download and installation remain user initiated."""

import json
import platform
import re
import urllib.request

APP_VERSION = "1.0.1"
RELEASES_URL = "https://github.com/dangkhaiIT/ThreadsVideoMakerBot/releases"
API_URL = "https://api.github.com/repos/dangkhaiIT/ThreadsVideoMakerBot/releases/latest"


def version_tuple(value):
    match = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)", str(value))
    if not match:
        raise ValueError("Phiên bản phát hành cần có dạng 1.0.2.")
    return tuple(map(int, match.groups()))


def check_update():
    result = {
        "current": APP_VERSION,
        "url": RELEASES_URL,
        "available": False,
        "platform": platform.system(),
        "architecture": platform.machine(),
    }
    try:
        req = urllib.request.Request(
            API_URL,
            headers={"Accept": "application/vnd.github+json", "User-Agent": "ToolMMO-Studio"},
        )
        with urllib.request.urlopen(req, timeout=8) as response:
            release = json.load(response)
        if release.get("draft") or release.get("prerelease"):
            return result
        latest = str(release.get("tag_name") or "")
        result.update(
            latest=latest,
            available=version_tuple(latest) > version_tuple(APP_VERSION),
            notes=str(release.get("body") or "")[:4000],
        )
    except Exception:
        result["error"] = (
            "Chưa kiểm tra được bản mới. Có thể chưa có bản phát hành công khai hoặc kết nối đang lỗi."
        )
    return result
