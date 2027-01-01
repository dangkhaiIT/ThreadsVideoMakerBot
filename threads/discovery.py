from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple
from urllib.parse import quote_plus

from threads.scraper import (
    _EXTRACT_CARDS_JS,
    _dismiss_popups,
    open_threads_page,
    parse_count,
)
from utils.console import print_step, print_substep
from utils.vi_text import is_vietnamese_text

DEFAULT_DONE_FILE = Path("video_creation/data/threads_done.json")
DEFAULT_KEYWORDS = ["tâm sự", "layoff", "đi làm", "người yêu"]


def load_done_threads(done_file: Path = DEFAULT_DONE_FILE) -> List[Dict[str, Any]]:
    """Load previously processed Threads entries from JSON."""
    if not done_file.exists():
        return []
    try:
        data = json.loads(done_file.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except Exception:
        return []


def get_done_thread_ids(done_file: Path = DEFAULT_DONE_FILE) -> Set[str]:
    """Return a set of post shortcodes that have already been rendered."""
    return {str(item.get("post_id")) for item in load_done_threads(done_file) if item.get("post_id")}


def mark_thread_done(
    done_file: Path,
    post_id: str,
    url: str,
    author: str,
    likes: int,
    output_path: str,
    title: str = "",
) -> None:
    """Append a processed Threads post to the history JSON file if not already recorded."""
    done_file.parent.mkdir(parents=True, exist_ok=True)
    records = load_done_threads(done_file)
    if any(r.get("post_id") == post_id for r in records):
        return
    records.append(
        {
            "post_id": post_id,
            "url": url,
            "author": author,
            "likes": likes,
            "title": title[:160],
            "output_path": output_path,
            "timestamp": int(time.time()),
        }
    )
    done_file.write_text(json.dumps(records, ensure_ascii=False, indent=2), encoding="utf-8")


def build_discovery_targets(
    keywords: Optional[List[str]] = None,
    users: Optional[List[str]] = None,
    use_feed: bool = False,
) -> List[Tuple[str, str, str]]:
    """Build `(source_type, label, url)` tuples for Threads auto-discovery."""
    targets: List[Tuple[str, str, str]] = []
    for kw in keywords or []:
        kw_clean = kw.strip()
        if kw_clean:
            targets.append(
                (
                    "keyword",
                    kw_clean,
                    f"https://www.threads.com/search?q={quote_plus(kw_clean)}&serp_type=default",
                )
            )
    for user in users or []:
        handle = user.strip().lstrip("@")
        if handle:
            targets.append(("user", f"@{handle}", f"https://www.threads.com/@{handle}"))
    if use_feed:
        targets.append(("feed", "home", "https://www.threads.com/"))
    return targets


def rank_and_filter_candidates(
    raw_cards: List[Dict[str, Any]],
    done_ids: Set[str],
    min_likes: int = 50,
    min_replies: int = 10,
    min_post_length: int = 20,
    max_post_length: int = 1000,
    blocked_words: Optional[List[str]] = None,
    vietnamese_only: bool = True,
) -> List[Dict[str, Any]]:
    """Filter raw extracted Threads cards and sort by engagement score descending."""
    blocked = [w.strip().lower() for w in (blocked_words or []) if w.strip()]
    seen: Dict[str, Dict[str, Any]] = {}

    for card in raw_cards:
        pid = (card.get("post_id") or "").strip()
        permalink = (card.get("permalink") or "").strip()
        text = (card.get("text") or "").strip()
        if not pid or not permalink or pid in done_ids or pid in seen:
            continue
        if len(text) < min_post_length or len(text) > max_post_length:
            continue
        if vietnamese_only and not is_vietnamese_text(text):
            continue
        if blocked and any(w in text.lower() for w in blocked):
            continue

        likes = (
            card.get("likes")
            if isinstance(card.get("likes"), int)
            else parse_count(card.get("likes_text", ""))
        )
        replies = (
            card.get("replies")
            if isinstance(card.get("replies"), int)
            else parse_count(card.get("replies_text", ""))
        )
        if likes < min_likes or replies < min_replies:
            continue

        score = likes + replies * 3
        full_url = (
            permalink if permalink.startswith("http") else f"https://www.threads.com{permalink}"
        )
        seen[pid] = {
            "post_id": pid,
            "url": full_url,
            "author": card.get("author", ""),
            "likes": likes,
            "replies": replies,
            "text": text,
            "source": card.get("source", ""),
            "score": score,
        }

    ranked = sorted(seen.values(), key=lambda c: (-c["score"], -c["likes"], -c["replies"]))
    return ranked


def discover_threads_posts(
    keywords: Optional[List[str]] = None,
    users: Optional[List[str]] = None,
    use_feed: bool = False,
    limit: int = 3,
    min_likes: int = 50,
    min_replies: int = 10,
    min_post_length: int = 20,
    max_post_length: int = 1000,
    blocked_words: Optional[List[str]] = None,
    vietnamese_only: bool = True,
    scroll_rounds: int = 4,
    done_file: Path = DEFAULT_DONE_FILE,
    headless: bool = True,
    cdp_url: Optional[str] = None,
    storage_state: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Crawl configured Threads sources and return top high-engagement posts not yet rendered."""
    if not keywords and not users and not use_feed:
        keywords = list(DEFAULT_KEYWORDS)

    targets = build_discovery_targets(keywords=keywords, users=users, use_feed=use_feed)
    if not targets:
        raise ValueError("No Threads discovery sources configured.")

    done_ids = get_done_thread_ids(done_file)
    print_step(f"Auto-discovering high-engagement Threads posts across {len(targets)} source(s)...")

    collected_raw: List[Dict[str, Any]] = []
    with open_threads_page(headless=headless, cdp_url=cdp_url, storage_state=storage_state) as page:
        for src_type, label, target_url in targets:
            print_substep(f"Scanning [{src_type}] {label}: {target_url}")
            try:
                page.goto(target_url, wait_until="domcontentloaded", timeout=30000)
                page.wait_for_selector('div[data-pressable-container="true"]', timeout=15000)
                page.wait_for_timeout(1200)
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
                    page.wait_for_timeout(1000)

    candidates = rank_and_filter_candidates(
        raw_cards=collected_raw,
        done_ids=done_ids,
        min_likes=min_likes,
        min_replies=min_replies,
        min_post_length=min_post_length,
        max_post_length=max_post_length,
        blocked_words=blocked_words,
        vietnamese_only=vietnamese_only,
    )

    selected = candidates[:limit]
    print_substep(
        f"Found {len(candidates)} qualifying new posts; selected top {len(selected)}.",
        style="bold green" if selected else "yellow",
    )
    for idx, item in enumerate(selected, 1):
        print_substep(
            f"  #{idx} @{item['author']} ({item['likes']} likes, {item['replies']} replies): {item['url']}"
        )
    return selected
