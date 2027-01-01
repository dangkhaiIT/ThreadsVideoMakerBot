from __future__ import annotations

import json
import math
import re
import time
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List, Optional

from threads.affiliate_agent import research_affiliate_products
from threads.discovery import (
    DEFAULT_DONE_FILE,
    build_discovery_targets,
    get_done_thread_ids,
    rank_and_filter_candidates,
)
from threads.scraper import (
    _EXTRACT_CARDS_JS,
    _dismiss_popups,
    _ensure_top_sort,
    is_junk_comment,
    open_threads_page,
    parse_count,
    score_comment_smart,
)
from utils.console import print_step, print_substep
from utils.vi_text import is_vietnamese_text

DEFAULT_TRENDS_FILE = Path("video_creation/data/threads_trends.json")

TREND_TOPICS: Dict[str, Dict[str, Any]] = {
    "all": {
        "label": "🔥 Tổng hợp đang Hot (Việt Nam)",
        "keywords": ["tâm sự", "first date", "đi làm", "thuê trọ", "góc nhìn", "xin vía"],
    },
    "tam_su": {
        "label": "🌙 Tâm sự & Chữa lành",
        "keywords": ["tâm sự", "chữa lành", "overthinking", "cô đơn", "đêm khuya", "áp lực"],
    },
    "tinh_yeu": {
        "label": "💔 Tình yêu & First Date",
        "keywords": ["first date", "người yêu cũ", "chia tay", "red flag", "mối quan hệ", "crush"],
    },
    "cong_so": {
        "label": "💼 Đi làm & Công sở",
        "keywords": ["đi làm", "layoff", "nhảy việc", "deal lương", "đồng nghiệp", "thử việc"],
    },
    "tai_chinh": {
        "label": "💸 Nhà trọ & Tài chính",
        "keywords": [
            "thuê trọ",
            "mua nhà",
            "tiết kiệm",
            "tài chính cá nhân",
            "lương tháng",
            "chi tiêu",
        ],
    },
    "gen_z": {
        "label": "⚡ Trend Gen Z & Hỏi đáp",
        "keywords": ["các bảnh", "xin vía", "cứu tui", "hỏi thật", "kinh nghiệm", "review"],
    },
    "goc_nhin": {
        "label": "🗣️ Góc nhìn & Tranh luận",
        "keywords": ["quan điểm", "theo mọi người", "có nên", "đúng hay sai", "góc nhìn"],
    },
    "affiliate": {
        "label": "🛒 Săn Đồ / Xin Link Affiliate",
        "keywords": ["mấy mom rcm", "xin link", "áo thun", "son dưỡng", "đồ gia dụng", "mua ở đâu"],
    },
    "tiem_nha_meo": {
        "label": "🐱 Đúng gu kênh @tiemnhameo (Phối đồ / Làm đẹp / Tình yêu)",
        "keywords": ["phối đồ", "xin link", "áo thun", "son dưỡng", "first date", "skincare"],
    },
}


def _auto_tag_for_channel(
    text: str,
    top_comments: List[Dict[str, Any]],
    aff: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Classify post into channel topic and suggest non-spammy TikTok hashtags."""
    combined = f"{text}\n" + "\n".join(c.get("text", "") for c in top_comments[:4])
    low = combined.lower()

    if any(
        w in low
        for w in (
            "áo",
            "quần",
            "váy",
            "phối đồ",
            "outfit",
            "giày",
            "túi",
            "mặc",
            "form",
            "local brand",
        )
    ):
        return {
            "category_label": "👗 Phối đồ / Thời trang",
            "recommended_tags": ["#phoido", "#thoitrang", "#outfit", "#xuhuong", "#tiemnhameo"],
            "affiliate_fit": "🛒 Hợp gắn giỏ (nhớ chèn ảnh/clip SP cuối video)",
        }
    if any(
        w in low
        for w in (
            "son",
            "kem",
            "dưỡng",
            "skincare",
            "makeup",
            "sữa rửa mặt",
            "da ",
            "tẩy tế bào",
            "mỹ phẩm",
            "spa",
        )
    ):
        return {
            "category_label": "💄 Làm đẹp / Skincare",
            "recommended_tags": ["#lamdep", "#skincare", "#review", "#tips", "#tiemnhameo"],
            "affiliate_fit": "🛒 Hợp gắn giỏ (nhớ chèn ảnh/clip SP cuối video)",
        }
    if any(
        w in low
        for w in (
            "người yêu",
            "first date",
            "chia tay",
            "crush",
            "con trai",
            "con gái",
            "tỏ tình",
            "red flag",
            "hẹn hò",
        )
    ):
        return {
            "category_label": "💔 Tình yêu / First Date",
            "recommended_tags": ["#tinhyeu", "#firstdate", "#henho", "#xuhuong", "#tiemnhameo"],
            "affiliate_fit": "🔥 Hợp kéo view / follow",
        }
    if aff and aff.get("has_product"):
        return {
            "category_label": "🛒 Săn đồ / Gia dụng",
            "recommended_tags": ["#gocsando", "#review", "#decor", "#xuhuong", "#tiemnhameo"],
            "affiliate_fit": "🛒 Hợp gắn giỏ (nhớ chèn ảnh/clip SP cuối video)",
        }
    return {
        "category_label": "💬 Tâm sự / Đời sống",
        "recommended_tags": ["#tamsu", "#doisong", "#threads", "#xuhuong", "#tiemnhameo"],
        "affiliate_fit": "🔥 Hợp kéo view / follow",
    }


_AFFILIATE_INTENT_RE = re.compile(
    r"(?i)(?:\b(?:rcm|recommend|xin link|gắn link|mua ở đâu|hãng nào|loại nào|son|kem|dưỡng|"
    r"áo|quần|váy|giày|túi|gia dụng|shopee|tiktok shop|order|dùng ổn|pass|review)\b|mấy mom|mấy bà)"
)

_STOPWORDS_VI = frozenset(
    {
        "của",
        "và",
        "là",
        "có",
        "không",
        "được",
        "cho",
        "với",
        "trong",
        "này",
        "đó",
        "những",
        "các",
        "một",
        "người",
        "mình",
        "bạn",
        "tôi",
        "anh",
        "em",
        "chị",
        "nó",
        "thì",
        "mà",
        "nhưng",
        "nên",
        "nếu",
        "khi",
        "vì",
        "để",
        "từ",
        "đến",
        "về",
        "lại",
        "cũng",
        "rất",
        "quá",
        "luôn",
        "thật",
        "vậy",
        "thế",
        "nào",
        "đây",
        "đấy",
        "nha",
        "nhé",
        "ơi",
        "rồi",
        "đang",
        "sẽ",
        "đã",
        "bị",
        "làm",
        "nói",
        "biết",
        "thấy",
        "hay",
        "còn",
        "như",
        "hơn",
        "nhiều",
        "ít",
        "chỉ",
        "hết",
        "cả",
        "mọi",
        "ai",
    }
)


def resolve_topic_keywords(
    topic: str,
    custom_keywords: Optional[List[str]] = None,
    exclusive_custom: bool = False,
) -> tuple[str, List[str]]:
    """Resolve topic ID and keyword list from user selection or custom keywords."""
    custom = [k.strip() for k in (custom_keywords or []) if k.strip()]
    topic_key = topic if topic in TREND_TOPICS else "all"
    if custom and exclusive_custom:
        return topic_key, custom[:6]
    base_kws = list(TREND_TOPICS[topic_key]["keywords"])
    if custom:
        merged: List[str] = []
        for kw in [*custom, *base_kws]:
            if kw.lower() not in {m.lower() for m in merged}:
                merged.append(kw)
        return topic_key, merged[:6]
    return topic_key, base_kws


def score_comment_for_video(comment: Dict[str, Any]) -> float:
    """Score a Vietnamese comment by engagement, wit, and storytelling/insight depth."""
    text = (comment.get("text") or "").strip()
    likes = int(comment.get("likes") or 0)
    return score_comment_smart(text, likes)


def _extract_hot_terms(posts: List[Dict[str, Any]], top_n: int = 8) -> List[str]:
    """Extract recurring Vietnamese hashtags and meaningful words/bigrams across scanned posts."""
    counts: Counter[str] = Counter()
    for p in posts:
        text = (p.get("text") or "").lower()
        for tag in re.findall(r"#([\wÀ-ỹ]{2,30})", text):
            counts[f"#{tag}"] += 2
        tokens = re.findall(r"[a-zA-ZÀ-ỹ]{2,}", text)
        filtered = [t for t in tokens if t not in _STOPWORDS_VI and len(t) >= 3]
        for i in range(len(filtered) - 1):
            counts[f"{filtered[i]} {filtered[i + 1]}"] += 1
    return [term for term, cnt in counts.most_common(top_n * 2) if cnt >= 2][:top_n]


TIKTOK_UNSAFE_WORDS = (
    "tự tử",
    "chết chết",
    "muốn chết",
    "tự hại",
    "quan hệ td",
    "quan hệ tình dục",
    "làm tình",
    "hiếp dâm",
    "18+",
    "khỏa thân",
)


def evaluate_post_with_comments(
    candidate: Dict[str, Any],
    raw_replies: List[Dict[str, Any]],
    blocked_words: Optional[List[str]] = None,
    vietnamese_only: bool = True,
    max_top_comments: int = 5,
    topic_key: str = "all",
) -> Dict[str, Any]:
    """Evaluate a candidate post alongside its replies and build a structured trend entry."""
    blocked = list(
        {w.strip().lower() for w in [*(blocked_words or []), *TIKTOK_UNSAFE_WORDS] if w.strip()}
    )
    main_text_lower = (candidate.get("text") or "").lower()
    if blocked and any(w in main_text_lower for w in blocked):
        return {
            **candidate,
            "trend_score": -9999.0,
            "reason": "Bị lọc do chứa từ khóa nhạy cảm",
            "top_comments": [],
        }
    main_id = candidate["post_id"]
    seen_ids = {main_id}
    scored_comments: List[Dict[str, Any]] = []

    for reply in raw_replies:
        pid = (reply.get("post_id") or "").strip()
        body = (reply.get("text") or "").strip()
        if not pid or pid in seen_ids or not body or reply.get("has_topic_tag"):
            continue
        seen_ids.add(pid)
        if len(body) > 800 or is_junk_comment(body):
            continue
        if blocked and any(w in body.lower() for w in blocked):
            continue
        if vietnamese_only and len(body) >= 20 and not is_vietnamese_text(body):
            continue

        c_likes = (
            reply["likes"]
            if isinstance(reply.get("likes"), int)
            else parse_count(reply.get("likes_text", ""))
        )
        c_score = score_comment_for_video({"text": body, "likes": c_likes})
        scored_comments.append(
            {
                "comment_id": pid,
                "author": reply.get("author", ""),
                "likes": c_likes,
                "text": body,
                "comment_score": c_score,
            }
        )

    scored_comments.sort(key=lambda c: (-c["comment_score"], -c["likes"]))
    top_comments = scored_comments[:max_top_comments]

    likes = int(candidate.get("likes") or 0)
    replies = int(candidate.get("replies") or 0)
    quality_count = sum(1 for c in scored_comments if len(c["text"]) >= 35)
    avg_len = (
        round(sum(len(c["text"]) for c in top_comments) / len(top_comments)) if top_comments else 0
    )
    comment_bonus = sum(c["comment_score"] for c in top_comments[:3]) * 0.6

    # Reward deeper storytelling posts (longer OP + >=4 deep replies) for 1.5-2.5m story topics
    has_affiliate_intent = bool(_AFFILIATE_INTENT_RE.search(candidate.get("text", "")))
    affiliate_bonus = 38.0 if (topic_key == "affiliate" and has_affiliate_intent) else 0.0
    story_topic = topic_key in ("tam_su", "tinh_yeu", "cong_so", "tai_chinh", "goc_nhin")
    op_len = len(candidate.get("text") or "")
    story_depth_bonus = 0.0
    if story_topic:
        if op_len >= 120:
            story_depth_bonus += 22.0
        if quality_count >= 4:
            story_depth_bonus += 28.0
    trend_score = round(
        math.log1p(likes) * 18.0
        + math.log1p(replies) * 26.0
        + quality_count * 12.0
        + min(comment_bonus, 300.0)
        + affiliate_bonus
        + story_depth_bonus,
        1,
    )

    reasons = [f"{likes:,} tim • {replies:,} cmt"]
    if has_affiliate_intent and (topic_key == "affiliate" or affiliate_bonus > 0):
        reasons.append("🛒 Hỏi mua / Xin link sản phẩm")
    if replies >= 30 and likes > 0 and (replies / max(likes, 1)) >= 0.04:
        reasons.append("Tỉ lệ thảo luận cao")
    if quality_count >= 3:
        reasons.append(f"{quality_count} cmt có chiều sâu (~{avg_len} ký tự)")
    elif top_comments:
        reasons.append(f"Đã lọc {len(top_comments)} cmt hay")
    else:
        reasons.append("Chưa nhiều cmt dài")

    aff = research_affiliate_products(candidate.get("text", ""), top_comments)
    channel_tags = _auto_tag_for_channel(candidate.get("text", ""), top_comments, aff)
    return {
        "post_id": main_id,
        "url": candidate["url"],
        "author": candidate.get("author", ""),
        "source": candidate.get("source", ""),
        "likes": likes,
        "replies": replies,
        "text": candidate["text"],
        "trend_score": trend_score,
        "quality_comment_count": quality_count,
        "reason": " • ".join(reasons),
        "top_comments": top_comments,
        "channel_tags": channel_tags,
        "affiliate_research": (
            aff if (aff.get("has_product") or topic_key in ("affiliate", "tiem_nha_meo")) else None
        ),
    }


def load_trends_report(trends_file: Path = DEFAULT_TRENDS_FILE) -> Dict[str, Any]:
    """Load saved trend research report from disk."""
    if not trends_file.exists():
        return {
            "topic": "all",
            "topic_label": TREND_TOPICS["all"]["label"],
            "updated_at": 0,
            "hot_terms": [],
            "items": [],
        }
    try:
        data = json.loads(trends_file.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return data
    except Exception:
        pass
    return {
        "topic": "all",
        "topic_label": TREND_TOPICS["all"]["label"],
        "updated_at": 0,
        "hot_terms": [],
        "items": [],
    }


def research_threads_trends(
    topic: str = "all",
    custom_keywords: Optional[List[str]] = None,
    exclusive_custom: bool = False,
    use_feed: bool = False,
    limit: int = 6,
    min_likes: int = 40,
    min_replies: int = 8,
    blocked_words: Optional[List[str]] = None,
    vietnamese_only: bool = True,
    scroll_rounds: int = 3,
    done_file: Path = DEFAULT_DONE_FILE,
    trends_file: Path = DEFAULT_TRENDS_FILE,
    headless: bool = True,
    cdp_url: Optional[str] = None,
    storage_state: Optional[str] = "threads_auth.json",
) -> Dict[str, Any]:
    """Scan Threads by topic, inspect comments on top posts, rank quality picks, and save report."""
    topic_key, keywords = resolve_topic_keywords(
        topic, custom_keywords, exclusive_custom=exclusive_custom
    )
    topic_label = (
        f"🔎 Từ khoá: {', '.join(keywords)}"
        if (custom_keywords and exclusive_custom)
        else TREND_TOPICS[topic_key]["label"]
    )
    targets = build_discovery_targets(keywords=keywords, users=[], use_feed=use_feed)
    done_ids = set(get_done_thread_ids(done_file))
    try:
        from threads.publish_tracker import list_tracked_videos, load_publish_status

        for v in list_tracked_videos():
            if v.get("post_id"):
                done_ids.add(str(v["post_id"]))
        pub_items = load_publish_status().get("items") or {}
        if isinstance(pub_items, dict):
            done_ids.update(str(k) for k in pub_items.keys())
    except Exception:
        pass
    suggested_ids: set[str] = set()
    try:
        pend_p = Path("video_creation/data/telegram_pending.json")
        if pend_p.is_file():
            pend_data = json.loads(pend_p.read_text(encoding="utf-8"))
            if isinstance(pend_data, dict):
                suggested_ids.update(str(k) for k in pend_data.keys())
    except Exception:
        pass
    done_ids.update(suggested_ids)

    print_step(f"Trend Agent researching [{topic_label}] across {len(targets)} source(s)...")

    collected_raw: List[Dict[str, Any]] = []
    researched_items: List[Dict[str, Any]] = []

    with open_threads_page(headless=headless, cdp_url=cdp_url, storage_state=storage_state) as page:
        for src_type, label, target_url in targets:
            print_substep(f"Scanning [{src_type}] {label}...")
            try:
                page.goto(target_url, wait_until="domcontentloaded", timeout=30000)
                page.wait_for_selector('div[data-pressable-container="true"]', timeout=15000)
                page.wait_for_timeout(1000)
            except Exception as exc:
                print_substep(f"  Skipped {label} ({exc})", style="yellow")
                continue

            for round_idx in range(max(1, scroll_rounds)):
                _dismiss_popups(page)
                try:
                    cards: List[Dict[str, Any]] = page.evaluate(_EXTRACT_CARDS_JS)
                except Exception:
                    cards = []
                for card in cards:
                    card["source"] = f"{src_type}:{label}"
                    collected_raw.append(card)
                if round_idx < scroll_rounds - 1:
                    page.mouse.wheel(0, 1400)
                    page.wait_for_timeout(900)

        candidates = rank_and_filter_candidates(
            raw_cards=collected_raw,
            done_ids=done_ids,
            min_likes=min_likes,
            min_replies=min_replies,
            min_post_length=25,
            max_post_length=1000,
            blocked_words=blocked_words,
            vietnamese_only=vietnamese_only,
        )

        inspect_pool = candidates[: max(limit + 3, 8)]
        print_substep(
            f"Found {len(candidates)} Vietnamese candidates; deep-inspecting comments for top {len(inspect_pool)}..."
        )

        for idx, cand in enumerate(inspect_pool, 1):
            print_substep(
                f"  Inspecting #{idx} @{cand['author']} ({cand['likes']} likes, {cand['replies']} replies)..."
            )
            replies_raw: List[Dict[str, Any]] = []
            try:
                page.goto(cand["url"], wait_until="domcontentloaded", timeout=25000)
                page.wait_for_selector(
                    '[role="region"] div[data-pressable-container="true"]', timeout=12000
                )
                page.wait_for_timeout(900)
                _dismiss_popups(page)
                _ensure_top_sort(page)
                for r_idx in range(2):
                    _dismiss_popups(page)
                    replies_raw.extend(page.evaluate(_EXTRACT_CARDS_JS))
                    if r_idx == 0:
                        page.mouse.wheel(0, 1200)
                        page.wait_for_timeout(800)
            except Exception as exc:
                print_substep(f"    Could not inspect comments ({exc})", style="yellow")

            item = evaluate_post_with_comments(
                candidate=cand,
                raw_replies=replies_raw,
                blocked_words=blocked_words,
                vietnamese_only=vietnamese_only,
                topic_key=topic_key,
            )
            researched_items.append(item)

    researched_items.sort(key=lambda it: (-it["trend_score"], -it["likes"]))
    selected = researched_items[:limit]
    hot_terms = _extract_hot_terms(candidates[:20], top_n=8)

    report = {
        "topic": topic_key,
        "topic_label": topic_label,
        "keywords": keywords,
        "updated_at": int(time.time()),
        "total_scanned": len(candidates),
        "hot_terms": hot_terms,
        "items": selected,
    }
    trends_file.parent.mkdir(parents=True, exist_ok=True)
    trends_file.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print_substep(
        f"Saved {len(selected)} researched trend picks to {trends_file}", style="bold green"
    )
    return report
