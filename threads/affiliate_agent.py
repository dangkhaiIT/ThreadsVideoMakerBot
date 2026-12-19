"""Affiliate Product Research Agent for ThreadsVideoMakerBot.

Given a Threads post asking for product recommendations or reviews + its comments,
this agent extracts:
1. Product name / category & key attributes (e.g. 'áo nỉ sweater không bo chun gấu').
2. Brands / shops / model codes mentioned in comments (e.g. 'Uniqlo', 'Coolmate', '361871').
3. Ready-to-copy keywords for TikTok Shop Creator Center & Shopee Affiliate search.
4. Direct lookup URLs (TikTok Shop / Shopee / Google) so the creator can attach their own affiliate link in seconds.
"""

from __future__ import annotations

import re
import urllib.parse
from typing import Any, Dict, List, Optional, Tuple

_PRODUCT_PATTERNS: Tuple[Tuple[str, re.Pattern[str]], ...] = (
    ("Áo nỉ / Sweater", re.compile(r"(?i)\b(?:áo nỉ|sweater|swt|hoodie|sweatshirt)\b")),
    ("Áo thun tay dài", re.compile(r"(?i)\b(?:áo thun tay dài|áo phông dài tay|long sleeve)\b")),
    ("Áo thun / Áo phông", re.compile(r"(?i)\b(?:áo thun|áo phông|tee|baby tee|croptop)\b")),
    ("Áo khoác / Cardigan", re.compile(r"(?i)\b(?:áo khoác|cardigan|blazer|jacket|bomber)\b")),
    ("Quần jean / Quần suông", re.compile(r"(?i)\b(?:quần jean|quần ống rộng|quần suông|quần kaki|quần tây)\b")),
    ("Váy / Đầm", re.compile(r"(?i)\b(?:chân váy|váy|đầm)\b")),
    ("Đồ lót / Bra", re.compile(r"(?i)\b(?:áo ngực|bra|quần lót|quần sịp|boxer)\b")),
    ("Son dưỡng / Son môi", re.compile(r"(?i)\b(?:son dưỡng|son tint|son kem|son lì|lip balm|son)\b")),
    ("Chăm sóc da / Skincare", re.compile(r"(?i)\b(?:sữa rửa mặt|kem chống nắng|serum|toner|kem dưỡng|tẩy trang|miếng dán mụn|dưỡng ẩm)\b")),
    ("Dưỡng mi / Lens", re.compile(r"(?i)\b(?:dưỡng mi|kính áp tròng|lens|mascara)\b")),
    ("Giày / Dép / Túi xách", re.compile(r"(?i)\b(?:giày|sneaker|boots|dép|túi xách|túi tote|balo)\b")),
    ("Gia dụng / Nhà cửa", re.compile(r"(?i)\b(?:thoát nước|gia dụng|nồi chiên|máy sấy|bình giữ nhiệt|ga giường|chăn|đèn ngủ|kệ)\b")),
    ("Phụ kiện công nghệ", re.compile(r"(?i)\b(?:tai nghe|sạc dự phòng|cáp sạc|ốp lưng|chuột|bàn phím|giá đỡ|quạt mini)\b")),
)

_ATTR_PATTERNS: Tuple[Tuple[str, re.Pattern[str]], ...] = (
    ("không bo chun", re.compile(r"(?i)\b(?:không bo|k bo|ko bo|chỉ bo tay|không chun|thẳng)\b")),
    ("form rộng", re.compile(r"(?i)\b(?:form rộng|oversize|rộng rãi)\b")),
    ("form vừa", re.compile(r"(?i)\b(?:form vừa|không quá rộng|gọn|fit)\b")),
    ("cotton dày dặn", re.compile(r"(?i)\b(?:cotton|dày dặn|vải dày)\b")),
    ("dài tay", re.compile(r"(?i)\b(?:tay dài|dài tay)\b")),
    ("chống mùi / lọc", re.compile(r"(?i)\b(?:chống mùi|ngăn mùi|lọc)\b")),
    ("dưỡng ẩm dịu nhẹ", re.compile(r"(?i)\b(?:dịu nhẹ|vitamin e|không màu|dưỡng ẩm)\b")),
)

_KNOWN_BRANDS_RE = re.compile(
    r"(?i)\b(uniqlo|coolmate|yody|canifa|levents|hades|dirtycoins|boohooman|zara|hm|h&m|"
    r"cocoon|romand|3ce|bbia|merzy|laroche|la roche|cerave|cetaphil|simple|bioderma|vaseline|"
    r"anker|baseus|ugreen|xiaomi|sony|jbl|lock&lock|locknlock|elmich|sunhouse)\b"
)
_MODEL_CODE_RE = re.compile(r"\b\d{5,8}\b")

_BUY_INTENT_RE = re.compile(
    r"(?i)(?:\b(?:rcm|recommend|xin link|gắn link|mua ở đâu|hãng nào|loại nào|shop nào|"
    r"dùng ổn|đáng mua|order|shopee|tiktok shop)\b|mấy mom|mấy bà)"
)


def research_affiliate_products(
    post_text: str,
    comments: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Extract product intent, attributes, brands/codes, and affiliate search links from a Threads post + comments."""
    title = (post_text or "").strip()
    cmt_texts = [str(c.get("text") or c.get("comment_body") or "") for c in (comments or [])]
    combined = f"{title}\n" + "\n".join(cmt_texts)

    matched_category = ""
    raw_product_phrase = ""
    for cat_name, pat in _PRODUCT_PATTERNS:
        m = pat.search(title) or pat.search(combined)
        if m:
            matched_category = cat_name
            raw_product_phrase = m.group(0).strip()
            break

    has_intent = bool(_BUY_INTENT_RE.search(combined)) or bool(matched_category)
    if not has_intent and not title:
        return {"has_product": False}

    # Extract concise product attributes from post & comments
    attrs: List[str] = []
    for attr_label, pat in _ATTR_PATTERNS:
        if pat.search(combined) and attr_label not in attrs:
            attrs.append(attr_label)

    # Extract brands or model numbers mentioned in comments / post
    brands: List[str] = []
    for b in _KNOWN_BRANDS_RE.findall(combined):
        norm = b.strip()
        if norm.lower() not in {x.lower() for x in brands}:
            brands.append(norm)
    codes = [c for c in _MODEL_CODE_RE.findall(combined) if not c.startswith(("202", "199"))]

    # Build clean search keywords for TikTok Shop / Shopee
    base_name = raw_product_phrase or matched_category or " ".join(title.split()[:6])
    base_name = re.sub(r"(?i)\b(?:swt)\b", "sweater", base_name).strip()

    keywords: List[str] = []
    if attrs:
        keywords.append(f"{base_name} {' '.join(attrs[:2])}".strip())
    if base_name and base_name not in keywords:
        keywords.append(base_name)
    for b in brands[:2]:
        kw = f"{base_name} {b}".strip()
        if kw not in keywords:
            keywords.append(kw)
    for code in codes[:1]:
        kw = f"{base_name} {code}".strip()
        if kw not in keywords:
            keywords.append(kw)

    primary_query = keywords[0] if keywords else base_name
    q_enc = urllib.parse.quote_plus(primary_query)

    summary_parts: List[str] = []
    if matched_category:
        summary_parts.append(matched_category)
    if attrs:
        summary_parts.append(", ".join(attrs[:2]))
    if brands:
        summary_parts.append("Brand gợi ý: " + ", ".join(brands[:3]))
    if codes:
        summary_parts.append("Mã SP: " + ", ".join(codes[:2]))

    return {
        "has_product": bool(matched_category or _BUY_INTENT_RE.search(combined)),
        "category": matched_category or "Sản phẩm gợi ý",
        "primary_keyword": primary_query,
        "keywords": keywords[:4],
        "brands": brands[:4],
        "codes": codes[:3],
        "summary": " • ".join(summary_parts) if summary_parts else primary_query,
        "tiktok_shop_tip": f"Vào TikTok Shop → Sàn sản phẩm → tìm: \"{primary_query}\"",
        "shopee_url": f"https://shopee.vn/search?keyword={q_enc}",
        "tiktok_search_url": f"https://www.tiktok.com/search?q={q_enc}",
        "google_url": f"https://www.google.com/search?tbm=shop&q={q_enc}",
    }
