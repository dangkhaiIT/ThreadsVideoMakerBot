from __future__ import annotations

import json
import os
import re
import unicodedata
from functools import lru_cache
from pathlib import Path
from typing import Dict, List, Optional

import requests

SLANG_FILE = Path(__file__).resolve().parent / "vi_slang.json"

# Characters uniquely/distinctively Vietnamese (never appear in English, French, Spanish, German, Indonesian)
_VI_UNIQUE_CHARS_RE = re.compile(
    r"[ăđơưĂĐƠƯảạằắẳẵặầấẩẫậềếểễệỉĩịỏọồốổỗộờớởỡợủũụừứửữựỳỷỹỵ"
    r"ẢẠẰẮẲẴẶẦẤẨẪẬỀẾỂỄỆỈĨỊỎỌỒỐỔỖỘỜỚỞỠỢỦŨỤỪỨỬỮỰỲỶỸỴ]"
)
_VI_ACCENT_CHARS_RE = re.compile(
    r"[àáâãèéêìíòóôõùúýăđơưÀÁÂÃÈÉÊÌÍÒÓÔÕÙÚÝĂĐƠƯ"
    r"ảạằắẳẵặầấẩẫậềếểễệỉĩịỏọồốổỗộờớởỡợủũụừứửữựỳỷỹỵ"
    r"ẢẠẰẮẲẴẶẦẤẨẪẬỀẾỂỄỆỈĨỊỎỌỒỐỔỖỘỜỚỞỠỢỦŨỤỪỨỬỮỰỲỶỸỴ]"
)
_NON_VI_SCRIPT_RE = re.compile(
    r"[\u0400-\u04FF\u0E00-\u0E7F\u3040-\u30FF\u4E00-\u9FFF\uAC00-\uD7AF\u0600-\u06FF]"
)
_VI_PLAIN_WORDS = frozenset(
    {
        "khong",
        "nguoi",
        "nhung",
        "duoc",
        "chuyen",
        "nhieu",
        "minh",
        "biet",
        "thay",
        "phai",
        "luon",
        "thiet",
        "cung",
        "vay",
        "chac",
        "nhe",
        "nha",
        "roi",
        "tam",
        "su",
        "thue",
        "tro",
        "mua",
        "nha",
        "tien",
        "viec",
        "lam",
        "yeu",
        "thuong",
        "buon",
        "vui",
        "chua",
        "lanh",
        "co",
        "don",
        "tui",
        "mn",
    }
)


def is_vietnamese_text(text: str) -> bool:
    """Return True when text is plausibly Vietnamese (rejects foreign/English posts)."""
    cleaned = (text or "").strip()
    if not cleaned:
        return False
    # Reject posts written predominantly in Cyrillic, Thai, Japanese, Chinese, Korean, or Arabic
    if len(_NON_VI_SCRIPT_RE.findall(cleaned)) >= 2:
        return False
    if _VI_UNIQUE_CHARS_RE.search(cleaned):
        return True
    accented = _VI_ACCENT_CHARS_RE.findall(cleaned)
    words = re.findall(r"[a-zA-ZÀ-ỹ]+", cleaned.lower())
    if len(accented) >= 2 and any(w in _VI_PLAIN_WORDS for w in words):
        return True
    plain_hits = sum(1 for w in words if w in _VI_PLAIN_WORDS)
    return plain_hits >= 3


# Single-letter Vietnamese abbreviations that should NOT expand right after numbers or hyphens
_SINGLE_CHAR_MAP = {
    "b": "bạn",
    "m": "mình",
    "t": "tôi",
    "k": "không",
    "r": "rồi",
    "v": "vậy",
    "j": "gì",
}


@lru_cache(maxsize=1)
def _load_slang_dict() -> Dict[str, str]:
    if not SLANG_FILE.exists():
        return {}
    try:
        data = json.loads(SLANG_FILE.read_text(encoding="utf-8"))
        return {str(k).strip().lower(): str(v).strip() for k, v in data.items() if k and v}
    except Exception:
        return {}


# Common English/loanword tokens whose legitimate double letters must NOT be collapsed
_KEEP_DOUBLE_LETTER_WORDS = frozenset(
    {
        "chill",
        "stress",
        "free",
        "good",
        "pass",
        "cool",
        "book",
        "boss",
        "miss",
        "sorry",
        "feel",
        "deep",
        "sleep",
        "still",
        "full",
        "call",
        "bill",
        "will",
        "all",
        "off",
        "app",
        "green",
        "screen",
        "feed",
        "need",
        "week",
        "keep",
        "coffee",
        "too",
        "look",
        "mood",
        "teen",
        "sweet",
        "beef",
        "happy",
        "pretty",
        "little",
        "hello",
        "staff",
        "press",
        "dress",
        "class",
        "glass",
        "follow",
        "comment",
        "support",
        "account",
        "apply",
        "issue",
        "summer",
        "letter",
        "better",
        "matter",
        "session",
        "mission",
        "success",
        "process",
        "channel",
        "tiktok",
        "google",
        "reddit",
        "apple",
        "shopee",
        "lazada",
    }
)


_VI_TONE_MARKS = frozenset({"\u0300", "\u0301", "\u0309", "\u0303", "\u0323"})


def _strip_tone_only(ch: str) -> str:
    """Remove only the 5 Vietnamese tone marks while keeping vowel base (ă, â, ê, ô, ơ, ư)."""
    decomposed = unicodedata.normalize("NFD", ch)
    no_tone = "".join(c for c in decomposed if c not in _VI_TONE_MARKS)
    return unicodedata.normalize("NFC", no_tone).lower()


def _collapse_stretched_letters(text: str) -> str:
    """Collapse expressive stretched letters (e.g. 'quáaaaa' -> 'quá', 'vãiii' -> 'vãi')."""

    def _fix_token(match: re.Match[str]) -> str:
        tok = match.group(0)
        low = tok.lower()
        if low in _KEEP_DOUBLE_LETTER_WORDS:
            return tok
        collapsed = re.sub(r"([a-zA-ZÀ-ỹ])\1{2,}", r"\1", tok)
        if _VI_ACCENT_CHARS_RE.search(collapsed) or re.search(
            r"(aa|ii|uu|yy)$", collapsed, re.IGNORECASE
        ):
            collapsed = re.sub(r"([a-zA-ZÀ-ỹ])\1+$", r"\1", collapsed)
        # Collapse accented Vietnamese vowel followed by trailing unaccented copy (e.g. "quáa" -> "quá", preserving "hữu")
        while (
            len(collapsed) >= 2
            and _VI_ACCENT_CHARS_RE.match(collapsed[-2])
            and _strip_tone_only(collapsed[-2]) == collapsed[-1].lower()
        ):
            collapsed = collapsed[:-1]
        return collapsed

    return re.sub(r"[a-zA-ZÀ-ỹ]{2,}", _fix_token, text)


def correct_vietnamese_spelling(text: str) -> str:
    """Normalize Vietnamese orthography, spacing, punctuation, and sentence capitalization for TTS."""
    result = (text or "").strip()
    if not result:
        return ""

    # Unambiguous Vietnamese spelling & typo fixes
    typo_fixes = (
        (r"\bnghành\b", "ngành"),
        (r"\btham\s+quan\b", "tham quan"),
        (r"\bthăm\s+quan\b", "tham quan"),
        (r"\bsát\s+nhập\b", "sáp nhập"),
        (r"\bsáng\s+lạng\b", "xán lạn"),
        (r"\bgiành\s+dụm\b", "dành dụm"),
        (r"\bdành\s+giật\b", "giành giật"),
        (r"\bchỉn\s+chu\b", "chỉnh chu"),
        (r"\bvô\s+hình\s+chung\b", "vô hình trung"),
        (r"\bsuất\s+xắc\b", "xuất sắc"),
        (r"\bxuất\s+sắc\b", "xuất sắc"),
        (r"\btrỉn\s+chu\b", "chỉnh chu"),
    )
    for pat, repl in typo_fixes:
        result = re.sub(pat, repl, result, flags=re.IGNORECASE)

    # Fix spacing before and after punctuation without breaking decimals like 9.5 or 15,4K
    result = re.sub(r"\s+([,.!?;:])", r"\1", result)
    result = re.sub(r"([,;:])([^\s\d])", r"\1 \2", result)
    result = re.sub(r"([.!?])([A-Za-zÀ-ỹ])", r"\1 \2", result)
    result = re.sub(r"\?{2,}", "?", result)
    result = re.sub(r"!{2,}", "!", result)
    result = re.sub(r"\.{4,}", "...", result)
    result = re.sub(r"\s+", " ", result).strip()

    # Capitalize start of string and start of each sentence after . ! ?
    result = re.sub(
        r"(^|[.!?]\s+)([a-zà-ỹ])",
        lambda m: m.group(1) + m.group(2).upper(),
        result,
    )
    return result


def normalize_vietnamese_for_tts(text: str) -> str:
    """Expand Vietnamese abbreviations/slang and fix spelling/punctuation for natural TTS reading."""
    result = text

    # 0. Strip text emoticons (=))), :))), :(, :v, T_T, ^^, -_-) so TTS never reads symbol names
    result = re.sub(r"[:;=]-?[)(DPpVv3]+|\^\^|T_T|-_-|<3", " ", result)

    # 1. Collapse stretched characters ("trờiiii" -> "trời", "buồnnn" -> "buồn")
    result = _collapse_stretched_letters(result)

    # 2. Strip leading/trailing Threads multi-part badge (e.g. "1/7", "1 / 2", "(2/7)", "1\n/\n2")
    def _strip_part_badge(m: re.Match[str], full_txt: str) -> str:
        cur_n, tot_n = int(m.group(1)), int(m.group(2))
        if not (1 <= cur_n <= tot_n <= 20 and tot_n >= 2):
            return m.group(0)
        if re.search(
            r"(?i)\b(?:ngày|hôm|mùng|mồng|tỉ lệ|tỷ lệ|chấm|điểm|đạt|được|mất|giảm|tăng|còn|khoảng|tầm)\s*$",
            full_txt[: m.start()],
        ):
            return m.group(0)
        return ""

    result = re.sub(
        r"(?:\s+|(?<=[.!?…]))\(?\s*(\d{1,2})\s*/\s*(\d{1,2})\s*\)?\s*$",
        lambda m: _strip_part_badge(m, result),
        result,
    ).strip()
    result = re.sub(
        r"^\s*\(?\s*(\d{1,2})\s*/\s*(\d{1,2})\s*\)?\s+",
        lambda m: _strip_part_badge(m, result),
        result,
    ).strip()

    # Full DD/MM/YYYY dates (e.g. 06/12/2026 -> ngày 6 tháng 12 năm 2026, without 'ngày ngày')
    result = re.sub(
        r"\b0?(\d{1,2})/0?(\d{1,2})/(\d{4})\b",
        lambda m: (
            (
                f"{int(m.group(1))} tháng {int(m.group(2))} năm {m.group(3)}"
                if re.search(r"(?i)\b(?:ngày|hôm|mùng|mồng)\s*$", result[: m.start()])
                else f"ngày {int(m.group(1))} tháng {int(m.group(2))} năm {m.group(3)}"
            )
            if 1 <= int(m.group(1)) <= 31 and 1 <= int(m.group(2)) <= 12
            else m.group(0)
        ),
        result,
    )

    # Short DD/MM vs fractions/ratings (e.g. 1/2 -> 1 phần 2, while 20/11 or 01/02 or 'ngày 1/2' -> ngày ... tháng ...)
    _DATE_CUE_RE = re.compile(
        r"(?i)(?:\b(?:ngày|hôm|mùng|mồng|vào|từ|đến|tới|hạn|trước|sau|sáng|trưa|chiều|tối|đêm|lịch|sinh|tết|lễ|đợt|mùa|kỳ)\s*)$"
    )
    _NO_REPEAT_DAY_RE = re.compile(r"(?i)\b(?:ngày|hôm|mùng|mồng)\s*$")

    def _replace_slash_pair(match: re.Match[str]) -> str:
        raw_a, raw_b = match.group(1), match.group(2)
        a, b = int(raw_a), int(raw_b)
        prefix = result[: match.start()]
        suffix = result[match.end() :]
        has_leading_zero = (len(raw_a) == 2 and raw_a.startswith("0")) or (
            len(raw_b) == 2 and raw_b.startswith("0")
        )
        has_date_cue = bool(_DATE_CUE_RE.search(prefix)) or bool(
            re.match(r"(?i)^\s*(?:-|đến|tới)\s*\d{1,2}/\d{1,2}\b", suffix)
        )
        is_date = 1 <= a <= 31 and 1 <= b <= 12 and (a > 12 or has_leading_zero or has_date_cue)
        if is_date:
            if _NO_REPEAT_DAY_RE.search(prefix):
                return f"{a} tháng {b}"
            return f"ngày {a} tháng {b}"
        if 1 <= a and 2 <= b <= 100:
            return f"{a} phần {b}"
        return match.group(0)

    result = re.sub(r"\b(\d{1,2})/(\d{1,2})\b", _replace_slash_pair, result)

    # 3. Time & units: 11h30 -> 11 giờ 30, 11h -> 11 giờ, 30p -> 30 phút, 20k -> 20 nghìn, 15tr -> 15 triệu
    result = re.sub(r"\b(\d{1,2})h(\d{1,2})\b", r"\1 giờ \2", result, flags=re.IGNORECASE)
    result = re.sub(r"\b(\d{1,2})h\b", r"\1 giờ", result, flags=re.IGNORECASE)
    result = re.sub(r"\b(\d+(?:[.,]\d+)?)\s*p\b", r"\1 phút", result, flags=re.IGNORECASE)
    result = re.sub(r"(\d+(?:[.,]\d+)?)\s*k\b", r"\1 nghìn", result, flags=re.IGNORECASE)
    result = re.sub(r"(\d+(?:[.,]\d+)?)\s*tr\b", r"\1 triệu", result, flags=re.IGNORECASE)
    result = re.sub(r"(\d+(?:[.,]\d+)?)\s*m\b", r"\1 mét", result, flags=re.IGNORECASE)
    result = re.sub(r"(?i)/(tháng|ngày|năm|tuần|giờ|lần|người|cái|bộ)\b", r" một \1", result)

    # 4. Birth years & grades: sn 2k3 -> sinh năm 2003, C1/C2/C3 -> cấp 1/2/3, nv1/2/3 -> nguyện vọng 1/2/3
    result = re.sub(r"(?i)\bsn\b(?=\s+(?:19\d{2}|20\d{2}|2k\d?))", "sinh năm", result)
    result = re.sub(r"(?i)\b2k(\d)\b", r"200\1", result)
    result = re.sub(r"(?i)\b2k\b", "2000", result)
    result = re.sub(r"(?i)\bc([123])\b", r"cấp \1", result)
    result = re.sub(r"(?i)\bnv([123])\b", r"nguyện vọng \1", result)

    # Context-aware "nv": "nguyện vọng" in school/exam context, otherwise "nhân viên"
    is_exam_ctx = bool(
        re.search(
            r"(?i)\b(thi|điền|trượt|đỗ|trường|điểm|gdtx|cấp\s*[123]|đại học|nguyện vọng)\b", result
        )
    )
    result = re.sub(r"(?i)\bnv\b", "nguyện vọng" if is_exam_ctx else "nhân viên", result)

    # 5. Approx & score/currency suffix: ~14đ -> khoảng 14 điểm, 9-10đ -> 9 đến 10 điểm
    result = re.sub(r"~\s*(\d)", r"khoảng \1", result)
    result = re.sub(
        r"(\d+(?:[.,]\d+)?)\s*-\s*(\d+(?:[.,]\d+)?)\s*đ\b",
        r"\1 đến \2 điểm",
        result,
        flags=re.IGNORECASE,
    )
    result = re.sub(
        r"\b(\d+(?:[.,]\d+)?)\s*đ\b",
        lambda m: f"{m.group(1)} {'đồng' if float(m.group(1).replace(',', '.')) >= 100 else 'điểm'}",
        result,
        flags=re.IGNORECASE,
    )

    # 6. Context-aware "tr" = "trời" and standalone "S" = "Sao"
    result = re.sub(r"(?i)\b(quá)\s+tr(?=\s|$|[.,!?])", r"\1 trời", result)
    result = re.sub(r"(?i)(?<!\w)tr(?=\s+(?:ơi|ạ|đất)\b)", "trời", result)
    result = re.sub(
        r"(?i)(?<![\wÀ-ỹ])s(?=\s+(?:để|vậy|lại|mà|không|ko|k|nó|bạn|mình|em|anh)\b)", "Sao", result
    )

    # 7. Well-known uppercase place abbreviations
    result = re.sub(r"\b(?:TP\.?\s*)?HCM\b", "Thành phố Hồ Chí Minh", result)
    result = re.sub(r"\bHN\b", "Hà Nội", result)

    # 8. Multi-character slang dictionary from utils/vi_slang.json (case-insensitive, word boundaries)
    slang_map = _load_slang_dict()
    if slang_map:
        keys_sorted = sorted(slang_map.keys(), key=len, reverse=True)
        pattern = re.compile(
            r"(?<!\w)(" + "|".join(re.escape(k) for k in keys_sorted) + r")(?!\w)",
            flags=re.IGNORECASE,
        )
        result = pattern.sub(lambda m: slang_map[m.group(1).lower()], result)

    # 9. Single-letter pronouns/particles (skip lowercase 'a' if next word looks English; handle 'e' safely)
    result = re.sub(r"(?<!\w)[Ee](?=\s+[a-zà-ỹ0-9]{2,})", "em", result)
    for ch, full in _SINGLE_CHAR_MAP.items():
        ch_pat = re.compile(
            rf"(?<![\w\d/.-])({re.escape(ch)})(?![\w/.-])",
            flags=re.IGNORECASE,
        )
        result = ch_pat.sub(full, result)

    return correct_vietnamese_spelling(result)


AI_SPELLCHECK_DEFAULTS: Dict[str, str] = {
    "gemini": "gemini-3.5-flash-lite",
    "groq": "llama-3.3-70b-versatile",
    "openai": "gpt-4o-mini",
    "ollama": "qwen2.5:3b",
}

_AI_ENV_KEYS: Dict[str, str] = {
    "gemini": "GEMINI_API_KEY",
    "groq": "GROQ_API_KEY",
    "openai": "OPENAI_API_KEY",
}

_AI_SPELL_PROMPT = (
    "Bạn là biên tập viên tiếng Việt chuẩn bị kịch bản đọc giọng nói (TTS). "
    'Nhiệm vụ: nhận một JSON object gồm các câu tiếng Việt {"0": "...", "1": "..."} '
    "và trả về ĐÚNG một JSON object cùng các key đó với nội dung đã được chỉnh lại để đọc thành tiếng:\n"
    "1. Sửa mọi lỗi sai chính tả, sai dấu thanh theo đúng ngữ cảnh câu (ví dụ: 'em móng mình' -> 'em mong mình', 'bài to6' -> 'bài tố', 'nghành' -> 'ngành').\n"
    "2. Chuyển tự nhiên toàn bộ viết tắt/teencode/số đo sang tiếng Việt đầy đủ (ví dụ: 'đc' -> 'được', 'C3' -> 'cấp 3', 'nv1' -> 'nguyện vọng 1', '11h' -> '11 giờ', 'sn 2k3' -> 'sinh năm 2003').\n"
    "3. Chuẩn hoá dấu chấm, dấu phẩy, viết hoa đầu câu cho giọng đọc ngắt nghỉ tự nhiên.\n"
    "4. Không đổi ký hiệu số phần bài viết Threads (vd: 1/2, 2/3 ở cuối câu) hoặc phân số/điểm số (1/2, 3/4, 9/10) thành 'ngày ... tháng ...'; nếu cuối câu có badge số phần 1/2, 2/2 thì bỏ qua.\n"
    "5. TUYỆT ĐỐI giữ nguyên ý nghĩa, ngôi kể và nội dung gốc; KHÔNG thêm bớt câu mới, KHÔNG giải thích."
)


def _is_plausible_correction(src: str, candidate: str) -> bool:
    if not candidate or not candidate.strip():
        return False
    s_len = len(src.strip())
    c_len = len(candidate.strip())
    return c_len >= max(1, int(s_len * 0.35)) and c_len <= int(s_len * 2.8) + 50


def _extract_json_object(raw_text: str) -> Dict[str, str]:
    cleaned = raw_text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", cleaned, flags=re.IGNORECASE).strip()
    match = re.search(r"\{[\s\S]*\}", cleaned)
    if not match:
        raise ValueError("AI response did not contain a JSON object.")
    obj = json.loads(match.group(0))
    if not isinstance(obj, dict):
        raise ValueError("AI response JSON was not an object.")
    return {str(k): str(v) for k, v in obj.items() if v is not None}


def _call_ai_chat(
    system_prompt: str,
    user_content: str,
    provider: str = "none",
    api_key: Optional[str] = None,
    model: Optional[str] = None,
    timeout: int = 18,
    temperature: float = 0.1,
    json_mode: bool = False,
) -> Optional[str]:
    """Send a prompt to the configured AI provider and return raw text, or None if disabled."""
    prov = (provider or "none").strip().lower()
    if prov in ("", "none", "off", "false", "0"):
        return None

    resolved_key = (api_key or "").strip() or os.environ.get(_AI_ENV_KEYS.get(prov, ""), "").strip()
    if prov in ("gemini", "groq", "openai") and not resolved_key:
        return None

    chosen_model = (model or "").strip() or AI_SPELLCHECK_DEFAULTS.get(prov, "")
    if prov == "gemini":
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{chosen_model}:generateContent?key={resolved_key}"
        gen_cfg: Dict[str, Any] = {"temperature": temperature, "maxOutputTokens": 1024}
        if json_mode:
            gen_cfg["responseMimeType"] = "application/json"
        body = {
            "contents": [
                {
                    "role": "user",
                    "parts": [{"text": f"{system_prompt}\n\n{user_content}"}],
                }
            ],
            "generationConfig": gen_cfg,
        }
        resp = requests.post(url, json=body, timeout=timeout)
        resp.raise_for_status()
        data = resp.json()
        parts = data["candidates"][0]["content"].get("parts") or []
        return "".join(str(p.get("text") or "") for p in parts if not p.get("thought")).strip()

    if prov in ("groq", "openai"):
        url = (
            "https://api.groq.com/openai/v1/chat/completions"
            if prov == "groq"
            else "https://api.openai.com/v1/chat/completions"
        )
        body = {
            "model": chosen_model,
            "temperature": temperature,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_content},
            ],
        }
        resp = requests.post(
            url,
            headers={"Authorization": f"Bearer {resolved_key}"},
            json=body,
            timeout=timeout,
        )
        resp.raise_for_status()
        return str(resp.json()["choices"][0]["message"]["content"])

    if prov == "ollama":
        url = "http://127.0.0.1:11434/api/chat"
        body = {
            "model": chosen_model,
            "stream": False,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_content},
            ],
        }
        if json_mode:
            body["format"] = "json"
        resp = requests.post(url, json=body, timeout=timeout)
        resp.raise_for_status()
        return str(resp.json()["message"]["content"])

    return None


def ai_generate_short_text(
    system_prompt: str,
    user_content: str,
    provider: str = "none",
    api_key: Optional[str] = None,
    model: Optional[str] = None,
    timeout: int = 12,
    temperature: float = 0.45,
) -> Optional[str]:
    """Generate a short piece of text via configured AI provider; returns None on error/disabled."""
    try:
        out = _call_ai_chat(
            system_prompt=system_prompt,
            user_content=user_content,
            provider=provider,
            api_key=api_key,
            model=model,
            timeout=timeout,
            temperature=temperature,
            json_mode=False,
        )
        return out.strip() if out else None
    except Exception:
        return None


_LAST_AI_ERROR: str = ""


def consume_last_ai_error() -> str:
    """Return and clear the most recent AI spellcheck error (e.g. 429 quota/rate limit)."""
    global _LAST_AI_ERROR
    err = _LAST_AI_ERROR
    _LAST_AI_ERROR = ""
    return err


def ai_correct_batch_for_tts(
    texts: List[str],
    provider: str = "none",
    api_key: Optional[str] = None,
    model: Optional[str] = None,
    timeout: int = 18,
) -> List[str]:
    """Use an optional AI model to contextually fix Vietnamese spelling before TTS, with safe fallback."""
    if not texts:
        return []

    fallback_results = [normalize_vietnamese_for_tts(t) for t in texts]
    payload_obj = {str(i): t for i, t in enumerate(texts)}
    user_content = f"Input JSON:\n{json.dumps(payload_obj, ensure_ascii=False)}"

    try:
        raw_out = _call_ai_chat(
            system_prompt=_AI_SPELL_PROMPT,
            user_content=user_content,
            provider=provider,
            api_key=api_key,
            model=model,
            timeout=timeout,
            temperature=0.1,
            json_mode=True,
        )
        if not raw_out:
            return fallback_results

        parsed = _extract_json_object(raw_out)
        final_list: List[str] = []
        for idx, orig in enumerate(texts):
            ai_text = (parsed.get(str(idx)) or "").strip()
            if _is_plausible_correction(orig, ai_text):
                # Still apply light punctuation/acronym cleanup on top of AI output
                final_list.append(normalize_vietnamese_for_tts(ai_text))
            else:
                final_list.append(fallback_results[idx])
        return final_list
    except Exception as exc:
        global _LAST_AI_ERROR
        err_str = str(exc)
        if "429" in err_str or "quota" in err_str.lower() or "403" in err_str or "401" in err_str:
            _LAST_AI_ERROR = err_str[:160]
        print(f"[AI Spellcheck] Bỏ qua AI, dùng bộ quy tắc sẵn có ({exc}).")
        return fallback_results


def ai_correct_vietnamese_for_tts(
    text: str,
    provider: str = "none",
    api_key: Optional[str] = None,
    model: Optional[str] = None,
) -> str:
    """Fix Vietnamese spelling & slang contextually for a single string before TTS."""
    return ai_correct_batch_for_tts([text], provider=provider, api_key=api_key, model=model)[0]
