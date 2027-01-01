"""Affiliate Product Research Agent for ThreadsVideoMakerBot.

Given a Threads post asking for product recommendations or reviews + its comments,
this agent extracts:
1. Product name / category & key attributes (e.g. 'áo nỉ sweater không bo chun gấu').
2. Brands / shops / model codes mentioned in comments (e.g. 'Uniqlo', 'Coolmate', '361871').
3. Ready-to-copy keywords for TikTok Shop Creator Center & Shopee Affiliate search.
4. Direct lookup URLs (TikTok Shop / Shopee / Google) so the creator can attach their own affiliate link in seconds.
"""

from __future__ import annotations

import base64
import json
import re
import time
import urllib.parse
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

_PRODUCT_PATTERNS: Tuple[Tuple[str, re.Pattern[str]], ...] = (
    ("Áo nỉ / Sweater", re.compile(r"(?i)\b(?:áo nỉ|sweater|swt|hoodie|sweatshirt|smooth sweat)\b")),
    (
        "Áo thun tay dài",
        re.compile(r"(?i)\b(?:áo thun tay dài|áo phông dài tay|long sleeve|longtee)\b"),
    ),
    ("Áo thun / Áo phông", re.compile(r"(?i)\b(?:áo thun|áo phông|tee|baby tee|croptop)\b")),
    (
        "Áo khoác / Cardigan",
        re.compile(r"(?i)\b(?:áo khoác|áo gió|cardigan|blazer|jacket|bomber)\b"),
    ),
    (
        "Quần jean / Quần suông",
        re.compile(r"(?i)\b(?:quần jean|quần ống rộng|quần suông|quần kaki|quần tây)\b"),
    ),
    ("Váy / Đầm", re.compile(r"(?i)\b(?:chân váy|váy|đầm)\b")),
    ("Đồ lót / Bra", re.compile(r"(?i)\b(?:áo ngực|bra|quần lót|quần sịp|boxer)\b")),
    (
        "Son dưỡng / Son môi",
        re.compile(r"(?i)\b(?:son dưỡng|son tint|son kem|son lì|lip balm|son)\b"),
    ),
    (
        "Chăm sóc da / Skincare",
        re.compile(
            r"(?i)\b(?:sữa rửa mặt|kem chống nắng|serum|toner|kem dưỡng|tẩy trang|miếng dán mụn|dưỡng ẩm)\b"
        ),
    ),
    ("Dưỡng mi / Lens", re.compile(r"(?i)\b(?:dưỡng mi|kính áp tròng|lens|mascara)\b")),
    (
        "Giày / Dép / Túi xách",
        re.compile(r"(?i)\b(?:giày|sneaker|boots|dép|túi xách|túi tote|balo)\b"),
    ),
    (
        "Gia dụng / Nhà cửa",
        re.compile(
            r"(?i)\b(?:thoát nước|gia dụng|nồi chiên|máy sấy|bình giữ nhiệt|ga giường|chăn|đèn ngủ|kệ)\b"
        ),
    ),
    (
        "Phụ kiện công nghệ",
        re.compile(
            r"(?i)\b(?:tai nghe|sạc dự phòng|cáp sạc|ốp lưng|chuột|bàn phím|giá đỡ|quạt mini)\b"
        ),
    ),
)

_ATTR_PATTERNS: Tuple[Tuple[str, re.Pattern[str]], ...] = (
    (
        "không bo gấu",
        re.compile(
            r"(?i)\b(?:không bo|k bo|ko bo|chỉ bo tay|bó mỗi tay|không chun|thẳng|gấu thả|xẻ tà)\b"
        ),
    ),
    ("form rộng", re.compile(r"(?i)\b(?:form rộng|oversize|rộng rãi|boxy|dáng suông)\b")),
    ("form vừa", re.compile(r"(?i)\b(?:form vừa|không quá rộng|gọn|fit)\b")),
    ("cotton dày dặn", re.compile(r"(?i)\b(?:cotton|cvc|dày dặn|vải dày)\b")),
    ("dài tay", re.compile(r"(?i)\b(?:tay dài|dài tay|長袖)\b")),
    ("2 lớp chống gió", re.compile(r"(?i)\b(?:2 lớp|cản gió|chống nhăn)\b")),
    ("chống mùi / lọc", re.compile(r"(?i)\b(?:chống mùi|ngăn mùi|lọc)\b")),
    ("dưỡng ẩm dịu nhẹ", re.compile(r"(?i)\b(?:dịu nhẹ|vitamin e|không màu|dưỡng ẩm)\b")),
)

_KNOWN_BRANDS_RE = re.compile(
    r"(?i)\b(uniqlo|gu|tchi|teezin|egg|lumi\s*house|kyoto|levent|levents|coolmate|yody|canifa|"
    r"hades|dirtycoins|boohooman|dottie|libe|cocosin|shein|zara|muji|gap|hm|h&m|"
    r"bobui|badhabits|degrey|swe|clownz|5theway|davies|juno|vascara|pedro|curnon|"
    r"cocoon|romand|3ce|bbia|merzy|colorkey|focallure|lemonade|ofelia|"
    r"laroche|la\s*roche|cerave|cetaphil|simple|bioderma|vaseline|anessa|skin1004|klairs|"
    r"torriden|hada\s*labo|innisfree|laneige|dhc|cỏ\s*mềm|"
    r"anker|baseus|ugreen|xiaomi|sony|jbl|lock&lock|locknlock|elmich|sunhouse)\b"
)
_BRAND_DISPLAY_OVERRIDES = {
    "gu": "GU",
    "tchi": "TCHI",
    "teezin": "Teezin",
    "egg": "Egg",
    "hm": "H&M",
    "h&m": "H&M",
    "dhc": "DHC",
    "3ce": "3CE",
    "jbl": "JBL",
    "swe": "SWE",
}
_MODEL_CODE_RE = re.compile(r"\b\d{5,8}\b")
_AFFILIATE_URL_RE = re.compile(
    r"https?://(?:s\.shopee\.vn|shope\.ee|(?:www\.)?shopee\.vn|vt\.tiktok\.com|vm\.tiktok\.com|(?:www\.)?tiktok\.com|shop\.tiktok\.com)/[^\s<>\"'()]+",
    re.IGNORECASE,
)

_BUY_INTENT_RE = re.compile(
    r"(?i)(?:\b(?:rcm|recommend|xin link|gắn link|mua ở đâu|hãng nào|loại nào|shop nào|"
    r"dùng ổn|đáng mua|order|shopee|tiktok shop)\b|mấy mom|mấy bà)"
)


def _normalize_brand(raw: str) -> str:
    clean = re.sub(r"\s+", " ", (raw or "").strip())
    low = clean.lower()
    if low in _BRAND_DISPLAY_OVERRIDES:
        return _BRAND_DISPLAY_OVERRIDES[low]
    return clean.title() if clean.islower() else clean


def _tiktok_search_url(query: str) -> str:
    return f"https://www.tiktok.com/search?q={urllib.parse.quote_plus(query.strip())}"


def research_affiliate_products(
    post_text: str,
    comments: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Extract product intent, attributes, brands/codes, links, and affiliate search URLs from a Threads post + comments."""
    title = (post_text or "").strip()
    cmt_texts = [str(c.get("text") or c.get("comment_body") or "") for c in (comments or [])]
    combined = f"{title}\n" + "\n".join(cmt_texts)

    matched_categories: List[str] = []
    matched_phrases: List[str] = []
    for cat_name, pat in _PRODUCT_PATTERNS:
        m = pat.search(title) or pat.search(combined)
        if m:
            if cat_name not in matched_categories:
                matched_categories.append(cat_name)
            phrase = re.sub(r"(?i)\b(?:swt)\b", "sweater", m.group(0).strip())
            if phrase.lower() not in {p.lower() for p in matched_phrases}:
                matched_phrases.append(phrase)

    matched_category = matched_categories[0] if matched_categories else ""
    raw_product_phrase = matched_phrases[0] if matched_phrases else ""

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
        norm = _normalize_brand(b)
        if norm.lower() not in {x.lower() for x in brands}:
            brands.append(norm)
    codes: List[str] = []
    for c in _MODEL_CODE_RE.findall(combined):
        if not c.startswith(("202", "199")) and c not in codes:
            codes.append(c)

    # Extract direct Shopee / TikTok URLs pasted in post/comments
    source_links: List[str] = []
    for url in _AFFILIATE_URL_RE.findall(combined):
        cleaned_url = url.rstrip(".,;:!?")
        if cleaned_url not in source_links:
            source_links.append(cleaned_url)

    # Build clean search keywords for TikTok Shop / Shopee
    base_name = raw_product_phrase or matched_category or " ".join(title.split()[:6])
    base_name = re.sub(r"(?i)\b(?:swt)\b", "sweater", base_name).strip()

    keywords: List[str] = []

    def _add_kw(candidate: str) -> None:
        kw = re.sub(r"\s+", " ", candidate).strip()
        if kw and kw.lower() not in {k.lower() for k in keywords}:
            keywords.append(kw)

    if attrs:
        _add_kw(f"{base_name} {attrs[0]}")
        if len(attrs) > 1:
            _add_kw(f"{base_name} {' '.join(attrs[:2])}")
    for sec_phrase in matched_phrases[1:3]:
        if attrs:
            _add_kw(f"{sec_phrase} {attrs[0]}")
        else:
            _add_kw(sec_phrase)
    for b in brands[:3]:
        _add_kw(f"{base_name} {b}")
    for code in codes[:2]:
        _add_kw(f"{base_name} {code}")
    if base_name:
        _add_kw(base_name)

    primary_query = keywords[0] if keywords else base_name
    q_enc = urllib.parse.quote_plus(primary_query)

    summary_parts: List[str] = []
    if matched_categories:
        summary_parts.append(" + ".join(matched_categories[:2]))
    if attrs:
        summary_parts.append(", ".join(attrs[:2]))
    if brands:
        summary_parts.append("Shop/Brand: " + ", ".join(brands[:4]))
    if codes:
        summary_parts.append("Mã SP: " + ", ".join(codes[:2]))

    tiktok_search_urls = [{"keyword": kw, "url": _tiktok_search_url(kw)} for kw in keywords[:5]]

    return {
        "has_product": bool(matched_category or _BUY_INTENT_RE.search(combined)),
        "category": matched_category or "Sản phẩm gợi ý",
        "categories": matched_categories[:3],
        "attributes": attrs[:4],
        "primary_keyword": primary_query,
        "keywords": keywords[:6],
        "brands": brands[:6],
        "codes": codes[:4],
        "source_links": source_links[:5],
        "summary": " • ".join(summary_parts) if summary_parts else primary_query,
        "tiktok_shop_tip": f'Vào TikTok Shop → Sàn sản phẩm → tìm: "{primary_query}"',
        "tiktok_search_urls": tiktok_search_urls,
        "shopee_url": f"https://shopee.vn/search?keyword={q_enc}",
        "tiktok_search_url": _tiktok_search_url(primary_query),
        "google_url": f"https://www.google.com/search?tbm=shop&q={q_enc}",
    }


def search_tiktok_videos_for_keywords(
    keywords: List[str],
    limit: int = 5,
    cdp_url: str = "",
) -> Tuple[List[Dict[str, str]], str]:
    """Best-effort live TikTok search (prefers user's Chrome CDP if available) to gather video links."""
    clean_queries = [k.strip() for k in keywords if k and k.strip()][:2]
    if not clean_queries:
        return [], ""
    try:
        from playwright.sync_api import sync_playwright
    except Exception:
        return [], "Chưa cài Playwright."

    found: List[Dict[str, str]] = []
    seen_urls: set[str] = set()
    note = ""
    try:
        with sync_playwright() as p:
            browser = None
            own_browser = False
            cdp = (cdp_url or "").strip()
            if cdp:
                try:
                    browser = p.chromium.connect_over_cdp(cdp)
                except Exception:
                    browser = None
            if browser is None:
                browser = p.chromium.launch(headless=True)
                own_browser = True

            context = (
                browser.contexts[0]
                if (not own_browser and browser.contexts)
                else browser.new_context(
                    viewport={"width": 1280, "height": 900},
                    locale="vi-VN",
                    user_agent=(
                        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
                    ),
                )
            )
            page = context.new_page()
            try:
                for q in clean_queries:
                    if len(found) >= limit:
                        break
                    search_url = _tiktok_search_url(q)
                    try:
                        page.goto(search_url, wait_until="domcontentloaded", timeout=15000)
                        page.wait_for_timeout(3500)
                        title_str = (page.title() or "").lower()
                        if "đăng nhập" in title_str or "log in" in title_str or "login" in title_str:
                            note = "TikTok yêu cầu đăng nhập trên trình duyệt ẩn danh; hãy bấm trực tiếp link 🎵 Tìm TikTok bên trên hoặc bật Chrome CDP."
                            break
                        items = page.evaluate("""() => {
                                const out = [];
                                const links = document.querySelectorAll('a[href*="/video/"]');
                                for (const a of links) {
                                    const href = a.href || '';
                                    if (!href.includes('/video/')) continue;
                                    const card = a.closest('[data-e2e="search_top-item"], [data-e2e="search-card-desc"], div') || a.parentElement;
                                    const text = (card && card.innerText ? card.innerText : a.innerText || '').replace(/\\s+/g, ' ').trim();
                                    out.push({ url: href.split('?')[0], title: text.slice(0, 140) });
                                }
                                return out;
                            }""")
                        for item in items or []:
                            u = str(item.get("url") or "").strip()
                            if not u or u in seen_urls or "/video/" not in u:
                                continue
                            seen_urls.add(u)
                            m_handle = re.search(r"tiktok\.com/(@[^/]+)/video/", u)
                            found.append(
                                {
                                    "url": u,
                                    "handle": m_handle.group(1) if m_handle else "",
                                    "title": str(item.get("title") or "").strip() or q,
                                    "query": q,
                                }
                            )
                            if len(found) >= limit:
                                break
                    except Exception:
                        continue
            finally:
                try:
                    page.close()
                except Exception:
                    pass
                if own_browser:
                    browser.close()
    except Exception as exc:
        return found, str(exc)
    if not found and not note:
        note = "Chưa lấy được danh sách video tự động từ TikTok; hãy bấm trực tiếp các nút 🎵 Tìm kiếm ở trên."
    return found, note


def affiliate_report_path_for_video(video_path: Path) -> Path:
    return video_path.with_name(f"{video_path.stem}_affiliate.json")


def load_affiliate_report_for_video(video_path: Path) -> Optional[Dict[str, Any]]:
    report_path = affiliate_report_path_for_video(video_path)
    if not report_path.is_file():
        return None
    try:
        data = json.loads(report_path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def _extract_product_from_images_with_gemini(
    image_paths: List[Path],
    post_text: str = "",
) -> Optional[Dict[str, str]]:
    """Use Gemini Vision (from threads_auto.json or env) to read exact product name/brand from Threads card images."""
    valid_imgs = [p for p in image_paths if p.is_file()][:2]
    if not valid_imgs:
        return None
    try:
        import os

        import requests

        from threads.channel_config import load_runtime_config
        from utils.vi_text import AI_SPELLCHECK_DEFAULTS

        cfg = load_runtime_config()
        api_key = (
            str(cfg.get("ai_spellcheck_api_key") or "").strip()
            or os.environ.get("GEMINI_API_KEY", "").strip()
        )
        if not api_key:
            return None
        model = str(cfg.get("ai_spellcheck_model") or "").strip() or AI_SPELLCHECK_DEFAULTS["gemini"]
        parts: List[Dict[str, Any]] = [
            {
                "text": (
                    "Bạn là trợ lý nhận diện sản phẩm thương mại điện tử Việt Nam.\n"
                    "Hãy nhìn vào ảnh chụp bài Threads đính kèm (nếu có ảnh sản phẩm thật ở trong thẻ). "
                    "Trích xuất chính xác tên sản phẩm, thương hiệu, dòng/màu/dung tích để tìm trên TikTok Shop.\n"
                    "Trả về JSON đúng schema:\n"
                    '{"product_name": "tên đầy đủ sản phẩm nếu thấy rõ hoặc rỗng", '
                    '"brand": "thương hiệu hoặc rỗng", '
                    '"search_keyword": "từ khoá ngắn 3-7 từ chuẩn nhất để tìm trên TikTok Shop hoặc rỗng"}\n'
                    f"Ngữ cảnh bài viết: {(post_text or '')[:300]}"
                )
            }
        ]
        for img_p in valid_imgs:
            raw_b = img_p.read_bytes()
            if len(raw_b) > 4_000_000:
                continue
            mime = "image/png" if img_p.suffix.lower() == ".png" else "image/jpeg"
            parts.append(
                {"inline_data": {"mime_type": mime, "data": base64.b64encode(raw_b).decode("ascii")}}
            )

        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
        resp = requests.post(
            url,
            json={
                "contents": [{"role": "user", "parts": parts}],
                "generationConfig": {
                    "temperature": 0.2,
                    "maxOutputTokens": 220,
                    "responseMimeType": "application/json",
                },
            },
            timeout=20,
        )
        if resp.status_code != 200:
            return None
        data = resp.json()
        txt = (
            data.get("candidates", [{}])[0]
            .get("content", {})
            .get("parts", [{}])[0]
            .get("text", "")
            .strip()
        )
        if not txt or "{" not in txt:
            return None
        parsed, _ = json.JSONDecoder().raw_decode(txt[txt.find("{") :])
        return parsed if isinstance(parsed, dict) else None
    except Exception:
        return None


def create_affiliate_report_for_video(
    video_path: Path,
    threads_obj: Optional[Dict[str, Any]] = None,
    fetch_tiktok_links: bool = False,
    cdp_url: str = "",
) -> Dict[str, Any]:
    """Generate and persist `<stem>_affiliate.json` beside a rendered MP4 video."""
    if not video_path.is_file():
        raise FileNotFoundError(f"Không tìm thấy video: {video_path}")

    from threads.publish_tracker import extract_post_id_from_stem

    post_id = extract_post_id_from_stem(video_path.stem)
    temp_dir = Path("assets/temp") / post_id
    data_file = temp_dir / "threads_data.json"
    if threads_obj is None:
        if data_file.is_file():
            try:
                threads_obj = json.loads(data_file.read_text(encoding="utf-8"))
            except Exception:
                threads_obj = None
        if threads_obj is None:
            threads_obj = {"thread_id": post_id, "thread_title": "", "comments": []}

    raw_title = str(threads_obj.get("thread_title") or "")
    comments = threads_obj.get("comments") if isinstance(threads_obj.get("comments"), list) else []
    res = research_affiliate_products(raw_title, comments)

    # Use Gemini Vision on attached Threads card PNGs to read exact product names/brands on packaging
    png_dir = temp_dir / "png"
    candidate_imgs: List[Path] = []
    if (png_dir / "title.png").is_file():
        candidate_imgs.append(png_dir / "title.png")
    for idx in range(min(4, len(comments))):
        cp = png_dir / f"comment_{idx}.png"
        if cp.is_file() and (comments[idx].get("has_media") or len(candidate_imgs) < 2):
            candidate_imgs.append(cp)
        if len(candidate_imgs) >= 2:
            break
    vision_info = _extract_product_from_images_with_gemini(candidate_imgs, raw_title)
    if vision_info and vision_info.get("search_keyword"):
        v_kw = str(vision_info["search_keyword"]).strip()
        v_name = str(vision_info.get("product_name") or v_kw).strip()
        v_brand = str(vision_info.get("brand") or "").strip()
        kws = [v_kw] + [k for k in (res.get("keywords") or []) if k.lower() != v_kw.lower()]
        res["keywords"] = kws[:4]
        res["primary_keyword"] = v_kw
        res["vision_product_name"] = v_name
        if v_brand and v_brand.lower() not in {b.lower() for b in (res.get("brands") or [])}:
            res["brands"] = [v_brand] + list(res.get("brands") or [])
        res["summary"] = f"👁️ AI đọc ảnh: {v_name}"
        res["tiktok_shop_tip"] = f'Vào TikTok Shop → Sàn sản phẩm → tìm: "{v_kw}"'
        res["tiktok_search_url"] = _tiktok_search_url(v_kw)
        res["tiktok_search_urls"] = [
            {"keyword": k, "url": _tiktok_search_url(k)} for k in res["keywords"][:3]
        ]
        res["shopee_url"] = f"https://shopee.vn/search?keyword={urllib.parse.quote(v_kw)}"
        res["google_url"] = f"https://www.google.com/search?tbm=shop&q={urllib.parse.quote(v_kw)}"
        res["has_product"] = True

    existing = load_affiliate_report_for_video(video_path) or {}
    tiktok_videos = (
        existing.get("tiktok_videos") if isinstance(existing.get("tiktok_videos"), list) else []
    )
    scan_note = str(existing.get("tiktok_scan_note") or "")
    if fetch_tiktok_links:
        search_terms = list(res.get("keywords") or [])
        if search_terms:
            live_videos, scan_note = search_tiktok_videos_for_keywords(
                search_terms,
                limit=5,
                cdp_url=cdp_url,
            )
            if live_videos:
                tiktok_videos = live_videos
                scan_note = ""

    report: Dict[str, Any] = {
        **res,
        "video_name": video_path.name,
        "thread_id": str(threads_obj.get("thread_id") or video_path.stem),
        "thread_url": str(threads_obj.get("thread_url") or ""),
        "tiktok_videos": tiktok_videos,
        "tiktok_scan_note": scan_note,
        "updated_at": int(time.time()),
    }
    out_path = affiliate_report_path_for_video(video_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report
