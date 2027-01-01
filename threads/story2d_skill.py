"""Telegram skill connecting Toolmmo Hub Agent to the separate Story2DStudio repo."""

from __future__ import annotations

import os
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any, Dict, Optional

STORY2D_REPO_URL = "https://github.com/dangkhaiIT/Story2DStudio"


def locate_story2d_dir(explicit: Optional[str] = None) -> Optional[Path]:
    """Find Story2DStudio directory on local Mac or cloud container."""
    candidates = []
    if explicit:
        candidates.append(Path(explicit))
    env_dir = os.environ.get("STORY2D_STUDIO_DIR", "").strip()
    if env_dir:
        candidates.append(Path(env_dir))
    data_dir = os.environ.get("THREADS_DATA_DIR", "").strip()
    if data_dir:
        candidates.append(Path(data_dir) / "Story2DStudio")
        candidates.append(Path(data_dir) / "codex_workspace" / "Story2DStudio")
    candidates.extend(
        [
            Path("../Story2DStudio"),
            Path("/app/Story2DStudio"),
            Path.home() / "Desktop" / "Story2DStudio",
        ]
    )
    for cand in candidates:
        if (cand / "orchestrator.py").is_file():
            return cand.resolve()
    return None


def parse_2d_command(raw_arg: str) -> Dict[str, str]:
    """Parse `/2d [title |] [subtitle |] script` into structured fields."""
    text = (raw_arg or "").strip()
    if not text:
        return {"title": "", "subtitle": "", "script": ""}
    parts = [p.strip() for p in text.split("|") if p.strip()]
    if len(parts) >= 3:
        return {"title": parts[0][:40], "subtitle": parts[1][:50], "script": " ".join(parts[2:])}
    if len(parts) == 2:
        return {"title": parts[0][:40], "subtitle": "HỒ SƠ · 03:00", "script": parts[1]}
    return {"title": "ĐÊM THỨ HAI.", "subtitle": "HỒ SƠ · 03:00", "script": parts[0]}


def check_story2d_readiness(explicit_dir: Optional[str] = None) -> Dict[str, Any]:
    s_dir = locate_story2d_dir(explicit_dir)
    node_ok = bool(shutil.which("npx") or shutil.which("node"))
    nm_ok = bool(s_dir and (s_dir / "node_modules").is_dir())
    return {
        "ok": bool(s_dir and node_ok and nm_ok),
        "dir": str(s_dir) if s_dir else "",
        "node_ok": node_ok,
        "node_modules_ok": nm_ok,
    }


def format_story2d_not_ready(status: Dict[str, Any]) -> str:
    lines = [
        "👻 <b>Story2D Studio (/2d) đã nối vào Hub Agent!</b>",
        f"• Repo: {STORY2D_REPO_URL}",
    ]
    if not status.get("dir"):
        lines.append(
            "• Trạng thái trên server hiện tại: ⏳ Chưa clone repo <code>Story2DStudio</code>."
        )
        lines.append(
            "• Cách bật nhanh: đặt biến <code>STORY2D_STUDIO_DIR</code> hoặc clone repo vào <code>/data/Story2DStudio</code> và chạy <code>npm install</code>."
        )
    else:
        lines.append(f"• Thư mục: <code>{status['dir']}</code>")
        if not status.get("node_ok"):
            lines.append("• Thiếu <code>node / npx</code> trong container.")
        if not status.get("node_modules_ok"):
            lines.append(
                "• Chưa chạy <code>npm install</code> trong thư mục <code>Story2DStudio</code>."
            )
    lines.append(
        "\n<i>Cú pháp khi sẵn sàng:</i>\n<code>/2d ĐÊM THỨ HAI. | BÓNG ĐÈN | Phòng trọ năm trăm nghìn một tháng...</code>"
    )
    return "\n".join(lines)


def render_story2d_video(
    title: str,
    subtitle: str,
    script: str,
    explicit_dir: Optional[str] = None,
    timeout_sec: int = 240,
) -> Dict[str, Any]:
    """Invoke Story2DStudio/orchestrator.py to render a vertical 2D MP4."""
    status = check_story2d_readiness(explicit_dir)
    if not status["ok"]:
        return {"ok": False, "error": format_story2d_not_ready(status), "html": True}
    s_dir = Path(status["dir"])
    out_rel = f"out/tg_{int(time.time())}.mp4"
    cmd = [
        "python3",
        "orchestrator.py",
        "--title",
        title or "ĐÊM THỨ HAI.",
        "--subtitle",
        subtitle or "HỒ SƠ · 03:00",
        "--text",
        script,
        "--out",
        out_rel,
    ]
    try:
        res = subprocess.run(
            cmd, cwd=str(s_dir), capture_output=True, text=True, timeout=timeout_sec
        )
        out_path = s_dir / out_rel
        if res.returncode != 0 or not out_path.is_file():
            tail = ((res.stderr or "") + "\n" + (res.stdout or ""))[-300:].strip()
            return {"ok": False, "error": f"Render Story2D lỗi (exit={res.returncode}): {tail}"}
        return {"ok": True, "path": str(out_path)}
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": "Render Story2D vượt quá thời gian giới hạn (timeout)."}
    except Exception as exc:
        return {"ok": False, "error": str(exc)[:220]}
