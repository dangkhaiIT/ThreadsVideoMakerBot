"""Lightweight Vietnamese text humanizer inspired by blader/humanizer rules.

Strips stiff AI-sounding filler phrases from hooks, captions, pinned comments,
and sales posts so output reads like a real Vietnamese creator.
"""

from __future__ import annotations

import re
from typing import Tuple

_AI_CLICHE_REPLACEMENTS: Tuple[Tuple[str, str], ...] = (
    (r"\btrong thế giới (hiện đại|ngày nay|số hóa)\b[,\s]*", ""),
    (r"\bkhông thể phủ nhận rằng\b[,\s]*", "thật ra "),
    (r"\bđiều quan trọng cần lưu ý là\b[,\s]*", "lưu ý là "),
    (r"\bhãy cùng khám phá\b[,\s]*", "xem thử "),
    (r"\bhãy cùng tìm hiểu\b[,\s]*", "cùng xem "),
    (r"\bhãy cùng điểm qua\b[,\s]*", "điểm nhanh "),
    (r"\bđừng bỏ lỡ cơ hội\b[,\s]*", "tranh thủ "),
    (r"\bgiải pháp toàn diện\b", "cách làm trọn gói"),
    (r"\bquy trình khép kín từ A\s*[-–]\s*Z\b", "làm sẵn từ đầu tới cuối"),
    (r"\bnâng tầm trải nghiệm\b", "dùng sướng hơn hẳn"),
    (r"\btối ưu hóa hiệu suất\b", "làm nhanh và gọn hơn"),
    (r"\bmang lại giá trị thiết thực\b", "dùng được ngay"),
    (r"\bđột phá\b", "khác hẳn"),
    (r"\btóm lại[,\s]*", "nói gọn là "),
    (r"\bnhìn chung[,\s]*", "thấy rõ là "),
)


def humanize_vi(text: str) -> str:
    """Clean stiff AI clichés and over-formatted punctuation while keeping meaning intact."""
    out = (text or "").strip()
    if not out:
        return ""

    # Replace long em-dash overuse and triple punctuation
    out = out.replace(" — ", ", ")
    out = re.sub(r"[!]{2,}", "!", out)
    out = re.sub(r"[?]{2,}", "?", out)

    # Collapse redundant spaces per line while preserving paragraph breaks and sentence case
    lines = []
    orig_lines = out.splitlines()
    for line in orig_lines:
        had_upper = line.lstrip()[:1].isupper()
        for pattern, repl in _AI_CLICHE_REPLACEMENTS:
            line = re.sub(pattern, repl, line, flags=re.IGNORECASE)
        cleaned = re.sub(r"[ \t]{2,}", " ", line).strip()
        cleaned = re.sub(r"^\s*[,;:]\s*", "", cleaned)
        if cleaned and had_upper and cleaned[:1].islower():
            cleaned = cleaned[0].upper() + cleaned[1:]
        lines.append(cleaned)

    result = "\n".join(lines)
    result = re.sub(r"\n{3,}", "\n\n", result).strip()
    return result
