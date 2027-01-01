"""TikTok Studio Analytics Agent: inspects channel metrics via Chrome CDP and ranks videos/topics by audience fit."""

from __future__ import annotations

import json
import re
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from threads.publish_tracker import build_publish_report_summary

DEFAULT_INSIGHTS_PATH = Path("video_creation/data/tiktok_studio_insights.json")

REFERENCE_CHANNELS: Dict[str, Dict[str, Any]] = {
    "lamdepdi06": {
        "handle": "@lamdepdi06",
        "label": "Làm Đẹp Đi? (Nữ 18-34 • Thời trang basic, Skincare, Chăm sóc cơ thể)",
        "focus_topics": ("affiliate", "gen_z"),
        "winning_keywords": (
            "áo thun",
            "áo phông",
            "áo dài tay",
            "quần nỉ",
            "form rộng",
            "localbrand",
            "đồ lót",
            "nước giặt",
            "skincare",
            "niacinamide",
            "dưỡng da",
            "son",
            "dưỡng môi",
            "tẩy tế bào",
            "mùa đông",
            "phối đồ",
            "mặc gì",
            "tiktokshop",
        ),
    },
    "canbo8888": {
        "handle": "@canbo8888",
        "label": "Threads mỗi ngày (Tình yêu, Đi Date, Drama 2 chiều)",
        "focus_topics": ("tinh_yeu", "tam_su"),
        "winning_keywords": (
            "first date",
            "ny",
            "người yêu",
            "crush",
            "tỏ tình",
            "chia tay",
            "ra mắt",
            "bạn trai",
            "bạn gái",
            "vợ chồng",
        ),
    },
}

_TOPIC_KEYWORDS: Dict[str, Tuple[str, Tuple[str, ...]]] = {
    "tinh_yeu": (
        "Tình yêu / Hẹn hò / Cặp đôi",
        (
            "ny",
            "người yêu",
            "first date",
            "crush",
            "hẹn hò",
            "chia tay",
            "tỏ tình",
            "bạn trai",
            "bạn gái",
            "vợ chồng",
            "yêu xa",
            "ghen",
        ),
    ),
    "affiliate": (
        "Thời trang / Làm đẹp / Đồ dùng Nữ 18-34",
        (
            "áo",
            "quần",
            "váy",
            "giày",
            "túi",
            "đồ",
            "mặc",
            "phối đồ",
            "tiktokshop",
            "shopee",
            "localbrand",
            "rẻ",
            "đắt",
            "mua",
            "matcha",
            "dưỡng môi",
            "máy đọc sách",
            "săn đồ",
            "skincare",
            "dưỡng da",
            "son",
            "nước giặt",
            "đồ lót",
            "đồ ngủ",
            "sữa rửa mặt",
            "làm đẹp",
        ),
    ),
    "gen_z": (
        "Gen Z / Đời sống / Hài nhẹ",
        (
            "gen z",
            "sinh viên",
            "thuê trọ",
            "chat gpt",
            "chatgpt",
            "ai",
            "học",
            "thi",
            "bạn thân",
            "hài",
            "tò mò",
            "thắc mắc",
        ),
    ),
    "tam_su": (
        "Tâm sự / Chi tiêu / Chữa lành",
        (
            "tâm sự",
            "áp lực",
            "cô đơn",
            "mệt",
            "khóc",
            "buồn",
            "tiết kiệm",
            "chi tiêu",
            "lương",
            "chữa lành",
            "overthinking",
            "gia đình",
        ),
    ),
    "cong_so": (
        "Công sở / Việc làm",
        (
            "công ty",
            "sếp",
            "đồng nghiệp",
            "layoff",
            "sa thải",
            "phỏng vấn",
            "intern",
            "đi làm",
            "văn phòng",
            "nghỉ việc",
        ),
    ),
}


def classify_text_topic(text: str) -> str:
    low = (text or "").lower()
    best_topic = "tam_su"
    best_hits = 0
    for topic, (_, kws) in _TOPIC_KEYWORDS.items():
        hits = sum(1 for k in kws if k in low)
        if hits > best_hits:
            best_hits = hits
            best_topic = topic
    return best_topic


def _parse_compact_number(raw: str) -> int:
    s = (raw or "").strip().upper().replace(",", ".")
    m = re.search(r"(\d+(?:\.\d+)?)\s*([KMB])?", s)
    if not m:
        return 0
    val = float(m.group(1))
    unit = m.group(2) or ""
    if unit == "K":
        val *= 1_000
    elif unit == "M":
        val *= 1_000_000
    elif unit == "B":
        val *= 1_000_000_000
    return int(round(val))


def load_saved_insights(insights_file: Path = DEFAULT_INSIGHTS_PATH) -> Dict[str, Any]:
    if not insights_file.is_file():
        return {}
    try:
        data = json.loads(insights_file.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _save_insights(data: Dict[str, Any], insights_file: Path = DEFAULT_INSIGHTS_PATH) -> None:
    insights_file.parent.mkdir(parents=True, exist_ok=True)
    insights_file.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def _extract_studio_via_cdp(cdp_url: str) -> Dict[str, Any]:
    from playwright.sync_api import sync_playwright

    videos: List[Dict[str, Any]] = []
    audience_lines: List[str] = []
    overview_lines: List[str] = []
    status_note = ""

    with sync_playwright() as p:
        browser = p.chromium.connect_over_cdp(cdp_url)
        context = browser.contexts[0] if browser.contexts else browser.new_context()
        page = context.new_page()
        try:
            page.goto(
                "https://www.tiktok.com/tiktokstudio/content",
                wait_until="domcontentloaded",
                timeout=25000,
            )
            page.wait_for_timeout(3000)
            cur_url = page.url.lower()
            if "login" in cur_url:
                raise RuntimeError(
                    "Chrome chưa đăng nhập TikTok Studio. Hãy đăng nhập trên Chrome rồi thử lại."
                )

            content_text = page.evaluate("() => document.body ? document.body.innerText : ''") or ""
            # Parse rows containing post captions & metrics
            lines = [ln.strip() for ln in content_text.splitlines() if ln.strip()]
            for i, ln in enumerate(lines):
                if re.search(r"#\w+", ln) and len(ln) >= 12:
                    window = " | ".join(lines[i : min(len(lines), i + 8)])
                    nums = re.findall(r"\b(\d+(?:[.,]\d+)?[KMB]?)\b", window)
                    views = _parse_compact_number(nums[0]) if nums else 0
                    likes = _parse_compact_number(nums[1]) if len(nums) > 1 else 0
                    comments = _parse_compact_number(nums[2]) if len(nums) > 2 else 0
                    videos.append(
                        {
                            "caption": ln[:180],
                            "topic": classify_text_topic(ln),
                            "views": views,
                            "likes": likes,
                            "comments": comments,
                        }
                    )

            page.goto(
                "https://www.tiktok.com/tiktokstudio/analytics",
                wait_until="domcontentloaded",
                timeout=25000,
            )
            page.wait_for_timeout(3000)
            ov_text = page.evaluate("() => document.body ? document.body.innerText : ''") or ""
            if "Đang xử lý dữ liệu" in ov_text or "Processing data" in ov_text:
                status_note = "TikTok Studio đang xử lý dữ liệu tổng quan (kênh mới/mới nổ view)."
            for ln in ov_text.splitlines():
                s = ln.strip()
                if any(
                    k in s.lower()
                    for k in (
                        "lượt xem",
                        "người xem",
                        "follower",
                        "tỷ lệ",
                        "thời gian xem",
                        "nữ",
                        "nam",
                        "18-24",
                        "25-34",
                    )
                ):
                    overview_lines.append(s[:120])

            # Try Audience tab if present
            try:
                aud_tab = page.locator("text=/Người xem|Followers|Audience/i").first
                if aud_tab.count() > 0:
                    aud_tab.click()
                    page.wait_for_timeout(2000)
                    aud_text = (
                        page.evaluate("() => document.body ? document.body.innerText : ''") or ""
                    )
                    for ln in aud_text.splitlines():
                        s = ln.strip()
                        if re.search(r"%|Nam|Nữ|18|24|25|34|giờ|hôm", s, re.I):
                            audience_lines.append(s[:120])
            except Exception:
                pass
        finally:
            try:
                page.close()
            except Exception:
                pass

    return {
        "source": "tiktok_studio_cdp",
        "status_note": status_note,
        "videos": videos[:20],
        "overview_highlights": overview_lines[:12],
        "audience_highlights": audience_lines[:12],
    }


def _extract_public_fallback(handle: str) -> Dict[str, Any]:
    """Fallback using public profile page via Playwright when CDP is not attached."""
    from playwright.sync_api import sync_playwright

    clean_h = handle.strip().lstrip("@")
    videos: List[Dict[str, Any]] = []
    stats_line = ""
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page()
        try:
            page.goto(
                f"https://www.tiktok.com/@{clean_h}", wait_until="domcontentloaded", timeout=25000
            )
            page.wait_for_timeout(3500)
            body = page.evaluate("() => document.body ? document.body.innerText : ''") or ""
            lines = [ln.strip() for ln in body.splitlines() if ln.strip()]
            stats_line = " • ".join(lines[:10])
            items = page.evaluate("""() => {
                    const out = [];
                    for (const a of document.querySelectorAll('a[href*="/video/"]')) {
                        const txt = (a.innerText || '').trim();
                        const img = a.querySelector('img');
                        const alt = img ? (img.getAttribute('alt') || '') : '';
                        out.push({href: a.getAttribute('href') || '', views_raw: txt, caption: alt});
                    }
                    return out;
                }""")
            seen = set()
            for it in items or []:
                cap = str(it.get("caption") or "").strip()
                href = str(it.get("href") or "")
                if not href or href in seen:
                    continue
                seen.add(href)
                views = _parse_compact_number(str(it.get("views_raw") or ""))
                videos.append(
                    {
                        "caption": cap[:180],
                        "topic": classify_text_topic(cap),
                        "views": views,
                        "url": href,
                    }
                )
        finally:
            browser.close()
    return {
        "source": "public_profile_fallback",
        "status_note": f"Quét từ trang công khai @{clean_h} (chưa nối Chrome CDP TikTok Studio).",
        "profile_summary": stats_line[:240],
        "videos": videos[:15],
        "overview_highlights": [],
        "audience_highlights": [],
    }


def analyze_tiktok_channel(
    cdp_url: str = "http://127.0.0.1:9222",
    handle: str = "@tiemnhameo.rcm",
    insights_file: Path = DEFAULT_INSIGHTS_PATH,
) -> Dict[str, Any]:
    """Collect TikTok Studio / profile metrics, compute winning topics, and save insights."""
    raw: Dict[str, Any]
    cdp = (cdp_url or "").strip()
    if cdp:
        try:
            raw = _extract_studio_via_cdp(cdp)
        except Exception as cdp_err:
            raw = _extract_public_fallback(handle)
            raw["cdp_error"] = str(cdp_err)[:180]
    else:
        raw = _extract_public_fallback(handle)

    videos = raw.get("videos") or []
    topic_scores: Dict[str, Dict[str, Any]] = {}
    for v in videos:
        t = v.get("topic") or classify_text_topic(v.get("caption", ""))
        entry = topic_scores.setdefault(
            t,
            {
                "topic": t,
                "label": _TOPIC_KEYWORDS.get(t, (t, ()))[0],
                "videos": 0,
                "total_views": 0,
                "max_views": 0,
            },
        )
        vw = int(v.get("views") or 0)
        entry["videos"] += 1
        entry["total_views"] += vw
        entry["max_views"] = max(entry["max_views"], vw)

    ranked_topics = sorted(
        topic_scores.values(),
        key=lambda x: (-x["max_views"], -x["total_views"]),
    )
    for idx, t in enumerate(ranked_topics):
        t["weight"] = round(max(1.0, 2.2 - idx * 0.35), 2)

    result = {
        "updated_at": int(time.time()),
        "handle": handle,
        "source": raw.get("source"),
        "status_note": raw.get("status_note", ""),
        "cdp_error": raw.get("cdp_error", ""),
        "videos": videos,
        "ranked_topics": ranked_topics,
        "overview_highlights": raw.get("overview_highlights") or [],
        "audience_highlights": raw.get("audience_highlights") or [],
    }
    _save_insights(result, insights_file)
    return result


def recommend_next_videos(
    insights: Optional[Dict[str, Any]] = None,
    limit: int = 5,
) -> List[Dict[str, Any]]:
    """Rank unposted videos in results/threads/ by fit against the channel's winning topics."""
    data = insights if insights is not None else load_saved_insights()
    topic_weights = {
        t["topic"]: float(t.get("weight", 1.0)) for t in (data.get("ranked_topics") or [])
    }
    if not topic_weights:
        topic_weights = {
            "tinh_yeu": 2.0,
            "affiliate": 1.8,
            "gen_z": 1.5,
            "tam_su": 1.2,
            "cong_so": 0.9,
        }

    report = build_publish_report_summary()
    candidates = (report.get("unposted_tiktok") or []) + (report.get("unposted_youtube") or [])
    seen = set()
    scored: List[Dict[str, Any]] = []
    for v in candidates:
        name = str(v.get("name") or "")
        if not name or name in seen:
            continue
        seen.add(name)
        title = str(v.get("title") or "")
        topic = classify_text_topic(title)
        base_w = topic_weights.get(topic, 1.0)
        # Penalize off-niche sports/idol fandom noise slightly
        low = title.lower()
        if any(bad in low for bad in ("enhypen", "billboard", "đá thủng lưới", "queen", "cent")):
            base_w *= 0.35
        if 8.0 <= float(v.get("size_mb") or 0) <= 32.0:
            base_w += 0.15
        matched_refs = [
            ref["handle"]
            for ref in REFERENCE_CHANNELS.values()
            if any(kw in low for kw in ref["winning_keywords"])
        ]
        if matched_refs:
            base_w += 0.25 * len(matched_refs)
        scored.append(
            {
                "name": name,
                "title": title.replace("\n", " ")[:110],
                "topic": topic,
                "topic_label": _TOPIC_KEYWORDS.get(topic, (topic, ()))[0],
                "fit_score": round(base_w, 2),
                "size_mb": v.get("size_mb", 0),
                "ref_match": matched_refs,
            }
        )

    scored.sort(key=lambda x: (-x["fit_score"], x["name"]))
    return scored[:limit]


def format_tiktok_insights_telegram(insights: Dict[str, Any], recs: List[Dict[str, Any]]) -> str:
    lines = [
        f"📊 <b>PHÂN TÍCH KÊNH {insights.get('handle', '@tiemnhameo.rcm')}</b>",
        f"• Nguồn: <code>{insights.get('source', 'unknown')}</code>",
    ]
    if insights.get("status_note"):
        lines.append(f"• Ghi chú: <i>{insights['status_note']}</i>")
    if insights.get("cdp_error"):
        lines.append(f"⚠️ Chrome CDP: <i>{insights['cdp_error']}</i>")

    ranked = insights.get("ranked_topics") or []
    if ranked:
        lines.append("")
        lines.append("🔥 <b>Chủ đề hiệu quả nhất trên kênh:</b>")
        for idx, t in enumerate(ranked[:4], 1):
            lines.append(
                f"{idx}. <b>{t['label']}</b> — Max: {t['max_views']:,} view ({t['videos']} video)"
            )

    if insights.get("audience_highlights"):
        lines.append("")
        lines.append("👥 <b>Tín hiệu khán giả từ TikTok Studio:</b>")
        for a in insights["audience_highlights"][:5]:
            lines.append(f"• {a}")

    if recs:
        lines.append("")
        lines.append("🎯 <b>Top video chưa đăng hợp tệp nhất tiếp theo:</b>")
        for idx, r in enumerate(recs[:5], 1):
            lines.append(
                f"{idx}. <code>{r['name']}</code> (Điểm hợp: {r['fit_score']} • {r['topic_label']})\n   <i>{r['title']}</i>"
            )

    lines.append("")
    lines.append(
        "⏰ <b>Khung giờ vàng gợi ý:</b> Trưa <code>10:45–11:30</code> • Tối <code>19:30–20:30</code>"
    )
    return "\n".join(lines)
