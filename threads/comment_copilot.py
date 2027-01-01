from __future__ import annotations

import base64
import html
import json
import os
import re
from typing import Any, Dict, List, Optional

import requests

from utils.vi_text import AI_SPELLCHECK_DEFAULTS, ai_generate_short_text

_INTENT_LABELS: Dict[str, str] = {
    "tranh_luan": "🗣️ Tranh luận / Góc nhìn",
    "hoi_mua": "🛒 Hỏi mua / Quan tâm đồ",
    "dong_cam": "💬 Đồng cảm / Chia sẻ",
    "spam": "⏭️ Tương tác chéo / Spam (nên tim nhẹ hoặc bỏ qua)",
}

_BUY_INTENT_RE = re.compile(
    r"(?i)(?:\bxin\s*link\b|\bmua\s*(?:ở\s*đâu|chỗ\s*nào|shop\s*nào)\b|\bgiá\s*(?:bao\s*nhiêu|nhiêu|bn|sao)\b|"
    r"\bbao\s*nhiêu\s*(?:tiền|k)\b|\bgiỏ\s*hàng\b|\btrưng\s*bày\b|\bcho\s*xin\s*tên\b|\bhãng\s*nào\b|\bloại\s*nào\b|"
    r"\bđịa\s*chỉ\b|\bship\b|\bcó\s*tốt\s*k|\bdùng\s*ổn\s*k)"
)

_SPAM_INTENT_RE = re.compile(
    r"(?i)(?:\bghé\s*(?:kênh|mk|mình|nhà)\b|\bchéo\b|\bfl\s*chéo\b|\btt\s*chéo\b|\btương\s*tác\s*nha\b|"
    r"\bnhắn\s*zalo\b|\btuyển\s*ctv\b|\bviệc\s*nhẹ\s*lương\s*cao\b)"
)

_DEBATE_INTENT_RE = re.compile(
    r"(?i)(?:\bk\s*phải\s*thế\b|\bkhông\s*phải\s*vậy\b|\bnhưng\s*mà\b|\bnma\b|\btại\s*(?:vì)?\b|"
    r"\bđụng\s*hàng\b|\bgiống\s*nhau\b|\bhối\s*hận\b|\bphí\s*tiền\b|\btốn\s*tiền\b|\bchê\b|\bphèn\b|\bảo\b)"
)

_FORBIDDEN_REPLY_WORDS = (
    "zalo",
    "inbox",
    "nhắn tin riêng",
    "link ngoài",
    "telegram",
    "shopee.vn",
    "http://",
    "https://",
)

_TEXT_SYSTEM_PROMPT = (
    "Bạn là trợ lý sáng tạo nội dung cho kênh TikTok & YouTube Shorts 'Tiệm Nhà Mèo 🐾' "
    "(tông giọng Gen Z gần gũi, thật tâm, xưng 'Mèo' hoặc 'tui' tự nhiên, hay kết bằng emoji nhẹ nhàng).\n"
    "Nhiệm vụ: đọc một bình luận của người xem và trả về ĐÚNG 1 JSON object theo cấu trúc:\n"
    "{\n"
    '  "intent": "tranh_luan" | "hoi_mua" | "dong_cam" | "spam",\n'
    '  "replies": [\n'
    '    {"style": "💬 Thân thiện / Kéo chuyện", "text": "..."},\n'
    '    {"style": "🔥 Bắt trend / Hài nhẹ", "text": "..."},\n'
    '    {"style": "🛒 Lái khéo sang trải nghiệm / giỏ đồ", "text": "..."}\n'
    "  ]\n"
    "}\n"
    "Quy tắc BẮT BUỘC:\n"
    "1. Trả lời ngắn gọn 1-2 câu (12-30 chữ) để người xem đọc mượt trên điện thoại, KHÔNG văn mẫu sượng trân.\n"
    "2. Nếu là bình luận tranh luận/trái chiều: công nhận khéo 1 phần rồi hỏi nối 1 câu nhẹ để kéo thêm bình luận.\n"
    "3. Nếu là hỏi mua/xin link: hướng khéo sang 'Phần trưng bày trên kênh' hoặc 'bình luận ghim' (TUYỆT ĐỐI không viết 'zalo', 'ib', 'inbox', 'link ngoài', URL).\n"
    "4. Nếu là tương tác chéo/spam (vd: 'ghé kênh mình nha'): để intent='spam' và chỉ gợi ý 1 câu ngắn lịch sự hoặc khuyên tim nhẹ bỏ qua.\n"
    "5. Chỉ trả về JSON hợp lệ, không giải thích thêm."
)

_VISION_SYSTEM_PROMPT = (
    "Bạn là trợ lý bình luận cho kênh TikTok & YouTube Shorts 'Tiệm Nhà Mèo 🐾' "
    "(phong cách Gen Z thân thiện, thật tâm, xưng 'Mèo').\n"
    "Hãy đọc tất cả bình luận của người xem xuất hiện trong ảnh chụp màn hình (bỏ qua các nút giao diện như 'Trả lời', 'Thích', số tim, giờ đăng).\n"
    "Trả về ĐÚNG 1 JSON array gồm tối đa 6 bình luận rõ chữ theo thứ tự từ trên xuống:\n"
    "[\n"
    "  {\n"
    '    "author": "tên hoặc @handle người bình luận (nếu thấy)",\n'
    '    "comment": "nội dung bình luận giữ nguyên ý chính",\n'
    '    "intent": "tranh_luan" | "hoi_mua" | "dong_cam" | "spam",\n'
    '    "replies": [\n'
    '      {"style": "💬 Thân thiện / Kéo chuyện", "text": "..."},\n'
    '      {"style": "🔥 Bắt trend / Hài nhẹ", "text": "..."}\n'
    "    ]\n"
    "  }\n"
    "]\n"
    "Quy tắc: câu trả lời dài 12-30 chữ, tự nhiên như người thật, không nhắc tới 'zalo/ib/inbox/link ngoài/URL'. "
    "Nếu comment là tương tác chéo/spam thì chọn intent='spam'. Chỉ trả về JSON array hợp lệ."
)


def _sanitize_reply_text(text: str) -> str:
    """Clean AI/fallback reply text and ensure no risky platform-restricted words slip in."""
    cleaned = re.sub(r"\s+", " ", (text or "").strip().strip('"').strip("'"))
    lowered = cleaned.lower()
    for bad in _FORBIDDEN_REPLY_WORDS:
        if bad in lowered:
            cleaned = re.sub(re.escape(bad), "", cleaned, flags=re.IGNORECASE)
    return re.sub(r"\s+", " ", cleaned).strip()


def _parse_json_payload(raw_text: str) -> Any:
    cleaned = (raw_text or "").strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", cleaned, flags=re.IGNORECASE).strip()
    return json.loads(cleaned)


def classify_comment_intent(comment_text: str) -> str:
    """Classify Vietnamese viewer comment into tranh_luan, hoi_mua, dong_cam, or spam."""
    txt = (comment_text or "").strip()
    if _SPAM_INTENT_RE.search(txt):
        return "spam"
    if _BUY_INTENT_RE.search(txt):
        return "hoi_mua"
    if _DEBATE_INTENT_RE.search(txt):
        return "tranh_luan"
    return "dong_cam"


def _rule_based_replies(comment_text: str, channel: str = "tiktok") -> Dict[str, Any]:
    """Deterministic fallback reply generator when AI is offline/unavailable."""
    intent = classify_comment_intent(comment_text)
    if intent == "spam":
        return {
            "intent": "spam",
            "intent_label": _INTENT_LABELS["spam"],
            "replies": [
                {
                    "style": "⏭️ Thả tim nhẹ / Lịch sự",
                    "text": "Cảm ơn bạn đã ghé xem nha, chúc bạn ngày mới nhiều năng lượng nè 🐾",
                }
            ],
        }
    if intent == "hoi_mua":
        shelf_hint = (
            "Phần trưng bày trên trang nhà Mèo" if channel == "tiktok" else "bình luận ghim bên dưới"
        )
        return {
            "intent": "hoi_mua",
            "intent_label": _INTENT_LABELS["hoi_mua"],
            "replies": [
                {
                    "style": "🛒 Chỉ đường khéo (an toàn 100%)",
                    "text": f"Mèo có ghim món tương tự bên {shelf_hint} để bạn tham khảo kỹ hơn rồi á, ghé xem thử nha ✨",
                },
                {
                    "style": "💬 Hỏi thêm nhu cầu (tăng tương tác)",
                    "text": "Bạn đang tìm tầm giá khoảng bao nhiêu để Mèo lọc đúng loại hợp nhu cầu nhất nè? 🐾",
                },
                {
                    "style": "🔥 Chia sẻ thật lòng",
                    "text": "Dùng hằng ngày thì ổn áp lắm nha, nhớ đọc thêm đánh giá chất liệu cho chắc trước khi chốt nhé!",
                },
            ],
        }
    if intent == "tranh_luan":
        return {
            "intent": "tranh_luan",
            "intent_label": _INTENT_LABELS["tranh_luan"],
            "replies": [
                {
                    "style": "💬 Thân thiện / Công nhận khéo",
                    "text": "Chuẩn luôn bạn ơi, góc nhìn này rất thực tế nha 😅 Theo bạn điểm nào dễ bị trùng/lộ nhất?",
                },
                {
                    "style": "🔥 Bắt trend / Hài nhẹ",
                    "text": "Nghe câu này thấy nhột nhẹ liền á =))) Nhưng biết cách chọn đồ tối giản chút là đỡ hẳn đúng hong bà?",
                },
                {
                    "style": "🗣️ Kéo thêm bình luận mới",
                    "text": "Mỗi người một trải nghiệm thật sự ha, mấy bà khác thấy ý kiến này sao vô bàn chung với tụi mình nha 👇",
                },
            ],
        }
    return {
        "intent": "dong_cam",
        "intent_label": _INTENT_LABELS["dong_cam"],
        "replies": [
            {
                "style": "💬 Thân thiện / Kéo chuyện",
                "text": "Nghe đồng cảm ghê luôn á 🥺 Bạn từng gặp tình huống y chang vậy luôn hả kể Mèo nghe với!",
            },
            {
                "style": "🔥 Bắt trend / Vui vẻ",
                "text": "Chuẩn không cần chỉnh luôn nè, đọc bình luận của bạn mà gật gù theo luôn á =))) 🐾",
            },
            {
                "style": "🛒 Giữ mạch thật tâm",
                "text": "Cảm ơn bạn đã chia sẻ thật lòng nha ✨ Có mẹo hay món nào tâm đắc nữa cứ rcm cho nhà Mèo hóng ké với!",
            },
        ],
    }


def _normalize_reply_entry(entry: Dict[str, Any], channel: str = "tiktok") -> Dict[str, Any]:
    raw_comment = str(entry.get("comment") or "").strip()
    intent = str(entry.get("intent") or "").strip().lower()
    if intent not in _INTENT_LABELS:
        intent = classify_comment_intent(raw_comment)

    replies: List[Dict[str, str]] = []
    for item in entry.get("replies") or []:
        if not isinstance(item, dict):
            continue
        style = str(item.get("style") or "💬 Gợi ý").strip()
        txt = _sanitize_reply_text(str(item.get("text") or ""))
        if txt:
            replies.append({"style": style, "text": txt})

    if not replies:
        fallback = _rule_based_replies(raw_comment, channel=channel)
        replies = fallback["replies"]
        intent = fallback["intent"]

    return {
        "author": str(entry.get("author") or "").strip(),
        "comment": raw_comment,
        "intent": intent,
        "intent_label": _INTENT_LABELS.get(intent, _INTENT_LABELS["dong_cam"]),
        "replies": replies[:3],
    }


def suggest_comment_replies(
    comment_text: str,
    video_context: str = "",
    channel: str = "tiktok",
    ai_provider: str = "none",
    ai_api_key: Optional[str] = None,
    ai_model: Optional[str] = None,
) -> Dict[str, Any]:
    """Analyze a single viewer comment and generate 3 Mèo-persona reply options."""
    clean_cmt = (comment_text or "").strip()
    if not clean_cmt:
        raise ValueError("Chưa có nội dung bình luận để gợi ý.")

    ctx_note = (video_context or "").strip()[:360] or "(không nêu thêm bối cảnh video)"
    user_msg = (
        f"Nền tảng: {channel}\n"
        f"Bối cảnh/nội dung video: {ctx_note}\n"
        f"Bình luận của người xem: {clean_cmt}"
    )
    ai_out = ai_generate_short_text(
        system_prompt=_TEXT_SYSTEM_PROMPT,
        user_content=user_msg,
        provider=ai_provider,
        api_key=ai_api_key,
        model=ai_model,
        timeout=15,
        temperature=0.55,
    )
    if ai_out:
        try:
            obj = _parse_json_payload(ai_out)
            if isinstance(obj, dict) and isinstance(obj.get("replies"), list):
                norm = _normalize_reply_entry(
                    {
                        "comment": clean_cmt,
                        "intent": obj.get("intent"),
                        "replies": obj.get("replies"),
                    },
                    channel=channel,
                )
                return norm
        except Exception:
            pass

    fallback = _rule_based_replies(clean_cmt, channel=channel)
    fallback["comment"] = clean_cmt
    fallback["author"] = ""
    return fallback


def suggest_replies_from_screenshot(
    image_bytes: bytes,
    mime_type: str = "image/jpeg",
    video_context: str = "",
    channel: str = "tiktok",
    ai_api_key: Optional[str] = None,
    ai_model: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Read viewer comments from a TikTok/YouTube screenshot using Gemini Vision and suggest replies."""
    if not image_bytes:
        raise ValueError("Ảnh gửi lên bị rỗng.")

    resolved_key = (ai_api_key or "").strip() or os.environ.get("GEMINI_API_KEY", "").strip()
    if not resolved_key:
        raise RuntimeError(
            "Chưa cấu hình Gemini API Key (`ai_spellcheck_api_key` trong threads_auto.json) nên chưa đọc được ảnh."
        )

    chosen_model = (ai_model or "").strip() or AI_SPELLCHECK_DEFAULTS["gemini"]
    ctx_note = (video_context or "").strip()[:360] or "(không nêu thêm bối cảnh)"
    prompt = (
        f"{_VISION_SYSTEM_PROMPT}\n\n"
        f"Nền tảng: {channel}\n"
        f"Bối cảnh video (nếu có): {ctx_note}"
    )

    url = f"https://generativelanguage.googleapis.com/v1beta/models/{chosen_model}:generateContent?key={resolved_key}"
    body = {
        "contents": [
            {
                "role": "user",
                "parts": [
                    {"text": prompt},
                    {
                        "inline_data": {
                            "mime_type": mime_type or "image/jpeg",
                            "data": base64.b64encode(image_bytes).decode("ascii"),
                        }
                    },
                ],
            }
        ],
        "generationConfig": {
            "temperature": 0.45,
            "responseMimeType": "application/json",
        },
    }
    resp = requests.post(url, json=body, timeout=30)
    resp.raise_for_status()
    data = resp.json()
    raw_out = str(data["candidates"][0]["content"]["parts"][0]["text"])
    parsed = _parse_json_payload(raw_out)
    if isinstance(parsed, dict) and isinstance(parsed.get("comments"), list):
        parsed = parsed["comments"]
    if not isinstance(parsed, list):
        raise ValueError("Gemini không trả về danh sách bình luận hợp lệ.")

    items: List[Dict[str, Any]] = []
    for entry in parsed[:6]:
        if isinstance(entry, dict) and (entry.get("comment") or "").strip():
            items.append(_normalize_reply_entry(entry, channel=channel))
    return items


def format_telegram_reply_suggestions(
    items: List[Dict[str, Any]],
    header_label: str = "",
) -> str:
    """Format comment reply suggestions in HTML with 1-tap copy <code> blocks for Telegram."""
    if not items:
        return "⚠️ Chưa nhìn rõ bình luận nào trong ảnh. Bạn thử cắt sát phần bình luận hoặc dùng <code>/reply nội dung</code> nhé!"

    lines: List[str] = [
        header_label or "🐾 <b>GỢI Ý TRẢ LỜI BÌNH LUẬN (Chạm câu trong khung để copy)</b>"
    ]
    for idx, item in enumerate(items, 1):
        author = str(item.get("author") or "").strip()
        cmt = str(item.get("comment") or "").strip()
        intent_label = str(item.get("intent_label") or _INTENT_LABELS["dong_cam"])
        who = f"<b>{html.escape(author)}</b>: " if author else ""
        lines.append("")
        lines.append(f"<b>#{idx}</b> {who}<i>“{html.escape(cmt[:220])}”</i>")
        lines.append(f"• Phân loại: {html.escape(intent_label)}")
        for rep in item.get("replies") or []:
            style = html.escape(str(rep.get("style") or "💬 Gợi ý"))
            txt = html.escape(str(rep.get("text") or ""))
            lines.append(f"{style}\n<code>{txt}</code>")

    out = "\n".join(lines)
    return out[:4050]
