"""Persistent long-term memory and feedback loop for the Telegram Agent."""

from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

_STOP_WORDS = {
    "la",
    "là",
    "va",
    "và",
    "cua",
    "của",
    "cho",
    "voi",
    "với",
    "nhu",
    "như",
    "nay",
    "này",
    "nhung",
    "những",
    "cac",
    "các",
    "mot",
    "một",
    "nguoi",
    "người",
    "khong",
    "không",
    "duoc",
    "được",
    "trong",
    "khi",
    "thi",
    "thì",
    "ma",
    "mà",
    "minh",
    "mình",
    "ban",
    "bạn",
    "anh",
    "em",
    "tao",
    "tôi",
    "toi",
    "cai",
    "cái",
    "co",
    "có",
    "da",
    "đã",
    "rat",
    "rất",
    "luon",
    "luôn",
    "roi",
    "rồi",
    "hay",
    "threads",
    "video",
    "short",
    "shorts",
    "tiktok",
    "reels",
    "mp4",
}


def default_memory_path() -> Path:
    data_dir = os.environ.get("THREADS_DATA_DIR", "").strip()
    base = Path(data_dir) if data_dir else Path(".")
    return base / "video_creation" / "data" / "agent_memory.json"


def _empty_memory() -> Dict[str, Any]:
    return {
        "lessons": [],
        "keyword_scores": {},
        "feedback_log": [],
        "likes_count": 0,
        "dislikes_count": 0,
        "updated_at": 0,
    }


def load_memory(path: Optional[Path] = None) -> Dict[str, Any]:
    mem_path = path or default_memory_path()
    if not mem_path.is_file():
        return _empty_memory()
    try:
        data = json.loads(mem_path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return _empty_memory()
        base = _empty_memory()
        base.update(data)
        return base
    except Exception:
        return _empty_memory()


def save_memory(data: Dict[str, Any], path: Optional[Path] = None) -> Path:
    mem_path = path or default_memory_path()
    mem_path.parent.mkdir(parents=True, exist_ok=True)
    data["updated_at"] = int(time.time())
    mem_path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return mem_path


def _extract_keywords(text: str, limit: int = 8) -> List[str]:
    tokens = re.findall(r"[0-9A-Za-zÀ-ỹ_]{3,}", (text or "").lower())
    seen: set[str] = set()
    out: List[str] = []
    for tok in tokens:
        if tok in _STOP_WORDS or tok.isdigit() or tok in seen:
            continue
        seen.add(tok)
        out.append(tok)
        if len(out) >= limit:
            break
    return out


def record_feedback(
    kind: str,
    label: str,
    topic: str = "",
    path: Optional[Path] = None,
) -> Dict[str, Any]:
    """Record a like/dislike vote and update keyword preference weights."""
    kind_norm = "like" if kind == "like" else "dislike"
    delta = 1 if kind_norm == "like" else -1
    mem = load_memory(path)
    if kind_norm == "like":
        mem["likes_count"] = int(mem.get("likes_count", 0)) + 1
    else:
        mem["dislikes_count"] = int(mem.get("dislikes_count", 0)) + 1

    scores: Dict[str, int] = dict(mem.get("keyword_scores") or {})
    for kw in _extract_keywords(f"{topic} {label}"):
        scores[kw] = max(-20, min(20, int(scores.get(kw, 0)) + delta))
    mem["keyword_scores"] = scores

    log: List[Dict[str, Any]] = list(mem.get("feedback_log") or [])
    log.append(
        {
            "kind": kind_norm,
            "label": (label or "")[:140],
            "topic": (topic or "")[:40],
            "ts": int(time.time()),
        }
    )
    mem["feedback_log"] = log[-100:]
    save_memory(mem, path)
    return mem


def add_lesson(note: str, path: Optional[Path] = None) -> Dict[str, Any]:
    """Save a persistent user preference/lesson learned via /teach."""
    clean = " ".join((note or "").split()).strip()[:280]
    if not clean:
        raise ValueError("Nội dung ghi chú trống.")
    mem = load_memory(path)
    lessons: List[str] = list(mem.get("lessons") or [])
    if not any(x.casefold() == clean.casefold() for x in lessons):
        lessons.append(clean)
    mem["lessons"] = lessons[-50:]
    save_memory(mem, path)
    return mem


def clear_lessons(path: Optional[Path] = None) -> Dict[str, Any]:
    mem = load_memory(path)
    mem["lessons"] = []
    save_memory(mem, path)
    return mem


def score_adjustment_for_text(text: str, path: Optional[Path] = None) -> int:
    """Return bounded score boost/penalty for a candidate post based on learned feedback."""
    mem = load_memory(path)
    scores: Dict[str, int] = dict(mem.get("keyword_scores") or {})
    if not scores:
        return 0
    kws = _extract_keywords(text, limit=16)
    total = sum(int(scores.get(kw, 0)) for kw in kws)
    return max(-15, min(15, total))


def format_memory_telegram(path: Optional[Path] = None) -> str:
    """Format a compact HTML summary of what the agent has learned."""
    mem = load_memory(path)
    likes = int(mem.get("likes_count", 0))
    dislikes = int(mem.get("dislikes_count", 0))
    lessons = list(mem.get("lessons") or [])
    scores: Dict[str, int] = dict(mem.get("keyword_scores") or {})
    top_good = [k for k, v in sorted(scores.items(), key=lambda x: -x[1]) if v > 0][:6]
    top_bad = [k for k, v in sorted(scores.items(), key=lambda x: x[1]) if v < 0][:6]

    lines = [
        "🧠 <b>Bộ nhớ Agent đã học</b>",
        f"• Phản hồi: <b>👍 {likes}</b> · <b>👎 {dislikes}</b>",
    ]
    if top_good:
        lines.append("• Ưu tiên: " + ", ".join(f"<code>{k}</code>" for k in top_good))
    if top_bad:
        lines.append("• Hạn chế: " + ", ".join(f"<code>{k}</code>" for k in top_bad))
    if lessons:
        lines.append("\n<b>Ghi chú / Gu của bạn:</b>")
        for i, item in enumerate(lessons[-10:], 1):
            lines.append(f"{i}. {item}")
    else:
        lines.append(
            "\n<i>Chưa có ghi chú riêng. Dùng /teach &lt;gu hoặc quy tắc&gt; để dạy Agent!</i>"
        )
    return "\n".join(lines)
