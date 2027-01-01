from __future__ import annotations

import hashlib
import html
import json
import math
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlparse

import requests

from threads.discovery import get_done_thread_ids
from threads.scraper import _render_fallback_card, extract_threads_post, is_junk_comment
from utils.vi_text import _call_ai_chat, is_vietnamese_text

REDDIT_STORY_PRESETS: Dict[str, Dict[str, Any]] = {
    "vietnam": {
        "label": "🇻🇳 Reddit Việt Nam (r/vozforums)",
        "subs": ("vozforums",),
        "vi": True,
    },
    "confession": {
        "label": "🌙 Tâm sự ẩn danh (r/confessions, r/TrueOffMyChest)",
        "subs": ("confessions", "TrueOffMyChest", "tifu"),
        "vi": False,
    },
    "relationship": {
        "label": "💔 Tình yêu & Drama (r/relationship_advice, r/AmItheAsshole)",
        "subs": ("relationship_advice", "AmItheAsshole", "BreakUps"),
        "vi": False,
    },
    "work": {
        "label": "💼 Công sở & Đi làm (r/jobs, r/careeradvice, r/antiwork)",
        "subs": ("jobs", "careeradvice", "antiwork"),
        "vi": False,
    },
    "money": {
        "label": "💸 Tài chính & Chi tiêu (r/personalfinance, r/povertyfinance)",
        "subs": ("personalfinance", "povertyfinance"),
        "vi": False,
    },
}

_REDDIT_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
}

_STORY_TRANSLATE_PROMPT = (
    "Bạn là biên tập viên kể chuyện cho kênh TikTok & YouTube Shorts tiếng Việt 'Tiệm Nhà Mèo'.\n"
    "Nhiệm vụ: nhận tiêu đề, nội dung bài viết và danh sách bình luận nổi bật (có thể bằng tiếng Anh hoặc tiếng Việt thô) "
    "và trả về ĐÚNG 1 JSON object theo cấu trúc:\n"
    "{\n"
    '  "hook_title": "1-2 câu mở đầu cuốn hút bằng tiếng Việt tự nhiên (18-35 chữ)",\n'
    '  "story_parts": ["đoạn 1 (30-55 chữ)", "đoạn 2 (30-55 chữ)", ...],\n'
    '  "comments": ["bình luận 1 đã dịch/chuẩn hoá tự nhiên", ...]\n'
    "}\n"
    "Quy tắc BẮT BUỘC:\n"
    "1. Nếu bài gốc là tiếng Anh: dịch & biên tập sang văn phong kể chuyện tiếng Việt tự nhiên ngôi thứ nhất ('mình'/'tôi' hoặc 'tao' nếu đúng sắc thái), KHÔNG dịch thô kiểu Google Translate, giữ nguyên 100% cốt truyện và tình tiết thật, TUYỆT ĐỐI không bịa thêm sự kiện.\n"
    "2. Nếu bài gốc đã là tiếng Việt: giữ nguyên giọng văn thật của người viết, chỉ dọn rác/ký tự lỗi và chia đều thành hook_title + 2-6 đoạn story_parts mượt mà.\n"
    "3. Không nhắc tên trang nguồn kiểu 'trên Reddit viết là', kể tự nhiên như người trong cuộc chia sẻ.\n"
    "4. Chỉ trả về JSON object hợp lệ."
)


def detect_story_source_kind(source_input: str) -> str:
    """Detect whether input is 'reddit_url', 'threads_url', 'facebook_url', or 'pasted_text'."""
    raw = (source_input or "").strip()
    low = raw.lower()
    if re.search(r"https?://(?:www\.|old\.|np\.)?reddit\.com/", low) or re.search(
        r"https?://redd\.it/", low
    ):
        return "reddit_url"
    if re.search(r"https?://(?:www\.)?threads\.(?:com|net)/", low):
        return "threads_url"
    if re.search(r"https?://(?:www\.|m\.|mbasic\.)?(?:facebook\.com|fb\.watch|fb\.com)/", low):
        return "facebook_url"
    return "pasted_text"


def _extract_reddit_id(url: str) -> str:
    m = re.search(r"/comments/([a-z0-9]+)", url, flags=re.IGNORECASE)
    if m:
        return m.group(1)
    m2 = re.search(r"redd\.it/([a-z0-9]+)", url, flags=re.IGNORECASE)
    if m2:
        return m2.group(1)
    digest = hashlib.md5(url.encode("utf-8")).hexdigest()[:8]
    return digest


def _clean_reddit_markdown(text: str) -> str:
    cleaned = html.unescape(text or "")
    cleaned = re.sub(r"\[([^\]]+)\]\((https?://[^)]+)\)", r"\1", cleaned)
    cleaned = re.sub(r"https?://\S+", "", cleaned)
    cleaned = re.sub(r"(?m)^[>#*]+\s*", "", cleaned)
    cleaned = re.sub(r"[*_~`]+", "", cleaned)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    return cleaned.strip()


def split_story_chunks(text: str, max_chars: int = 230, max_chunks: int = 7) -> List[str]:
    """Split a long story body cleanly at sentence boundaries for readable cards or subtitles."""
    cleaned = re.sub(r"\s+", " ", (text or "").strip())
    if not cleaned:
        return []
    sentences = [s.strip() for s in re.split(r"(?<=[.?!…])\s+|\n+", cleaned) if s.strip()]
    chunks: List[str] = []
    cur = ""
    for sent in sentences:
        if len(sent) > max_chars + 60 and not cur:
            # Split an overly long run-on sentence on commas if needed
            sub_parts = [p.strip() for p in re.split(r"(?<=,)\s+", sent) if p.strip()]
            for sp in sub_parts:
                if cur and len(cur) + 1 + len(sp) > max_chars:
                    chunks.append(cur)
                    cur = sp
                else:
                    cur = f"{cur} {sp}".strip()
            continue
        if cur and len(cur) + 1 + len(sent) > max_chars:
            chunks.append(cur)
            cur = sent
        else:
            cur = f"{cur} {sent}".strip()
    if cur:
        chunks.append(cur)
    return chunks[:max_chunks]


def _reddit_get_json(path_and_query: str) -> Any:
    """Fetch JSON from Reddit, preferring official OAuth API if client_id/secret are configured."""
    from threads.channel_config import load_runtime_config

    cfg = load_runtime_config()
    cid = str(cfg.get("reddit_client_id") or "").strip()
    csec = str(cfg.get("reddit_client_secret") or "").strip()
    ua = str(cfg.get("reddit_user_agent") or "ThreadsVideoMakerBot/1.0").strip()

    if cid and csec:
        tok_resp = requests.post(
            "https://www.reddit.com/api/v1/access_token",
            auth=(cid, csec),
            data={"grant_type": "client_credentials"},
            headers={"User-Agent": ua},
            timeout=12,
        )
        if tok_resp.ok:
            token = str((tok_resp.json() or {}).get("access_token") or "").strip()
            if token:
                oauth_url = f"https://oauth.reddit.com{path_and_query}"
                resp = requests.get(
                    oauth_url,
                    headers={"Authorization": f"Bearer {token}", "User-Agent": ua},
                    timeout=15,
                )
                resp.raise_for_status()
                return resp.json()

    public_url = f"https://www.reddit.com{path_and_query}"
    resp = requests.get(public_url, headers=_REDDIT_HEADERS, timeout=15)
    if resp.status_code == 403:
        raise RuntimeError(
            "Reddit trả về HTTP 403 (chặn truy cập tự động). "
            "Hãy cấu hình reddit_client_id & reddit_client_secret để dùng API chính thức."
        )
    resp.raise_for_status()
    return resp.json()


def research_reddit_stories(
    preset_or_sub: str = "confession",
    limit: int = 6,
    min_score: int = 40,
    timeframe: str = "week",
    done_file: Path = Path("video_creation/data/threads_done.json"),
) -> Dict[str, Any]:
    """Fetch top viral discussion/story posts from Reddit public JSON without needing API keys."""
    key = (preset_or_sub or "confession").strip()
    key_l = key.lower().lstrip("r/")
    if key_l in REDDIT_STORY_PRESETS:
        spec = REDDIT_STORY_PRESETS[key_l]
        subs = list(spec["subs"])
        label = spec["label"]
    else:
        custom_subs = [s.strip().lstrip("r/") for s in re.split(r"[,\s+]+", key) if s.strip()]
        subs = custom_subs[:4] or ["confessions"]
        label = f"🔴 Reddit ({', '.join('r/' + s for s in subs)})"

    done_ids = get_done_thread_ids(done_file) if done_file.exists() else set()
    candidates: List[Dict[str, Any]] = []
    seen_ids = set()
    last_err: str = ""

    for sub in subs:
        try:
            payload = _reddit_get_json(f"/r/{sub}/top.json?t={timeframe}&limit=20&raw_json=1")
            children = ((payload or {}).get("data") or {}).get("children") or []
        except Exception as exc:
            last_err = str(exc)
            continue

        for ch in children:
            post = ch.get("data") or {}
            pid_raw = str(post.get("id") or "").strip()
            pid = f"rd_{pid_raw}"
            if not pid_raw or pid in seen_ids or pid in done_ids or pid_raw in done_ids:
                continue
            if post.get("over_18") or post.get("stickied"):
                continue
            title = _clean_reddit_markdown(str(post.get("title") or ""))
            body = _clean_reddit_markdown(str(post.get("selftext") or ""))
            if body.lower() in ("[removed]", "[deleted]"):
                body = ""
            ups = int(post.get("ups") or 0)
            num_cmts = int(post.get("num_comments") or 0)
            if ups < min_score:
                continue
            # Prefer story posts with body text OR very active AskReddit-style debates
            if not body and num_cmts < 25:
                continue
            if len(body) > 4500:
                continue
            seen_ids.add(pid)
            permalink = str(post.get("permalink") or "")
            full_url = (
                f"https://www.reddit.com{permalink}"
                if permalink.startswith("/")
                else str(post.get("url") or "")
            )
            score = round(
                math.log1p(ups) * 18.0
                + math.log1p(num_cmts) * 24.0
                + (25.0 if len(body) >= 150 else 0.0),
                1,
            )
            candidates.append(
                {
                    "post_id": pid,
                    "raw_id": pid_raw,
                    "url": full_url,
                    "subreddit": f"r/{sub}",
                    "author": str(post.get("author") or "reddit_user"),
                    "likes": ups,
                    "replies": num_cmts,
                    "title": title,
                    "text": f"{title}\n{body}".strip() if body else title,
                    "body": body,
                    "trend_score": score,
                    "reason": f"r/{sub} • {ups:,} upvote • {num_cmts:,} cmt",
                }
            )

    candidates.sort(key=lambda x: (-x["trend_score"], -x["likes"]))
    if not candidates and last_err:
        raise RuntimeError(
            f"Không kết nối được Reddit ({last_err[:120]}). "
            "Ở Việt Nam thường bị nhà mạng chặn reddit.com — bạn có thể copy bài tâm sự/Reddit rồi dán thẳng vào `/story <nội dung>` hoặc ô Kể chuyện trên Web GUI!"
        )
    return {
        "source": "reddit",
        "preset": key_l,
        "label": label,
        "items": candidates[:limit],
    }


def extract_reddit_story_post(url: str, max_comments: int = 6) -> Dict[str, Any]:
    """Fetch a single Reddit post and its top comments via public Reddit JSON."""
    clean_url = (url or "").strip().split("?")[0].rstrip("/")
    if not clean_url:
        raise ValueError("URL Reddit trống.")
    if "redd.it/" in clean_url.lower():
        resp_r = requests.get(clean_url, headers=_REDDIT_HEADERS, timeout=12, allow_redirects=True)
        clean_url = str(resp_r.url).split("?")[0].rstrip("/")

    parsed_u = urllib.parse.urlparse(clean_url)
    path_part = parsed_u.path.rstrip("/")
    try:
        payload = _reddit_get_json(f"{path_part}.json?limit=25&sort=top&raw_json=1")
    except Exception as exc:
        raise RuntimeError(
            f"Không tải được bài Reddit ({str(exc)[:110]}). "
            "Nếu nhà mạng đang chặn reddit.com, bạn hãy cấu hình reddit_client_id/secret hoặc dán nội dung vào `/story` nhé!"
        ) from exc
    if not isinstance(payload, list) or len(payload) < 1:
        raise RuntimeError("Không đọc được JSON bài Reddit này.")

    post_data = payload[0]["data"]["children"][0]["data"]
    if post_data.get("over_18"):
        raise RuntimeError(
            "Bài Reddit này được gắn nhãn 18+ (NSFW), tool tự bỏ qua để an toàn kênh."
        )

    pid_raw = str(post_data.get("id") or _extract_reddit_id(clean_url))
    title = _clean_reddit_markdown(str(post_data.get("title") or ""))
    body = _clean_reddit_markdown(str(post_data.get("selftext") or ""))
    if body.lower() in ("[removed]", "[deleted]"):
        body = ""
    author = str(post_data.get("author") or "reddit_user")
    ups = int(post_data.get("ups") or 0)
    subreddit = str(post_data.get("subreddit") or "reddit")

    comments_out: List[Dict[str, Any]] = []
    if len(payload) > 1:
        raw_cmts = ((payload[1] or {}).get("data") or {}).get("children") or []
        for ch in raw_cmts:
            if ch.get("kind") != "t1":
                continue
            cd = ch.get("data") or {}
            c_author = str(cd.get("author") or "")
            c_body = _clean_reddit_markdown(str(cd.get("body") or ""))
            if (
                not c_body
                or c_author.lower() in ("automoderator", "[deleted]")
                or c_body.lower() in ("[removed]", "[deleted]")
                or len(c_body) > 750
                or is_junk_comment(c_body)
            ):
                continue
            comments_out.append(
                {
                    "comment_id": str(cd.get("id") or f"c{len(comments_out)}"),
                    "comment_author": c_author or "redditor",
                    "comment_likes": int(cd.get("ups") or 0),
                    "comment_body": c_body,
                }
            )
            if len(comments_out) >= max_comments:
                break

    return {
        "source": "reddit",
        "post_id": f"rd_{pid_raw}",
        "url": clean_url,
        "subreddit": f"r/{subreddit}",
        "author": author,
        "likes": ups,
        "title": title,
        "body": body,
        "comments": comments_out,
    }


def extract_facebook_public_post(url: str, headless: bool = True) -> Dict[str, Any]:
    """Attempt read-only extraction of a public Facebook post without bypassing login or CAPTCHA walls."""
    from playwright.sync_api import sync_playwright

    clean_url = (url or "").strip()
    if not clean_url:
        raise ValueError("URL Facebook trống.")

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=headless)
        ctx = browser.new_context(
            viewport={"width": 1280, "height": 900},
            locale="vi-VN",
        )
        page = ctx.new_page()
        try:
            page.goto(clean_url, wait_until="domcontentloaded", timeout=25000)
            page.wait_for_timeout(2000)
            cur_url = page.url.lower()
            page_text = page.evaluate("() => (document.body ? document.body.innerText : '')") or ""
            if "/login" in cur_url or "checkpoint" in cur_url or "captcha" in cur_url:
                raise RuntimeError(
                    "Facebook yêu cầu đăng nhập hoặc xác minh cho link này (nhóm riêng tư/bị giới hạn). "
                    "Bạn hãy copy nội dung bài tâm sự rồi dán trực tiếp vào ô văn bản hoặc lệnh `/story <nội dung>` nhé!"
                )
            article_texts: List[str] = page.evaluate("""() => {
                    const out = [];
                    const nodes = document.querySelectorAll('[role="article"], [data-ad-comet-preview="message"], div[dir="auto"]');
                    for (const el of nodes) {
                        const t = (el.innerText || '').trim();
                        if (t.length >= 40 && !out.includes(t)) out.push(t);
                        if (out.length >= 12) break;
                    }
                    return out;
                }""") or []
        finally:
            browser.close()

    # Heuristic check for login wall rendered inline without redirect
    low_body = page_text.lower()
    if (
        "đăng nhập hoặc đăng ký" in low_body or "log in to facebook" in low_body
    ) and not article_texts:
        raise RuntimeError(
            "Bài viết Facebook này bị khoá yêu cầu đăng nhập khi đọc tự động. "
            "Bạn copy đoạn text bài viết rồi gửi trực tiếp qua `/story <nội dung>` là bot dựng được ngay!"
        )

    best_main = max(article_texts, key=len) if article_texts else ""
    if len(best_main) < 40:
        raise RuntimeError(
            "Không đọc được nội dung chữ từ link Facebook này (Facebook thường ẩn nội dung nhóm khi chưa đăng nhập). "
            "Bạn hãy copy nội dung bài viết và dán trực tiếp nhé!"
        )
    digest = hashlib.md5(clean_url.encode("utf-8")).hexdigest()[:8]
    lines = [ln.strip() for ln in best_main.splitlines() if ln.strip()]
    hook = lines[0] if lines else best_main[:160]
    rest = "\n".join(lines[1:]) if len(lines) > 1 else ""
    return {
        "source": "facebook",
        "post_id": f"fb_{digest}",
        "url": clean_url,
        "author": "Confession / Facebook",
        "likes": 0,
        "title": hook,
        "body": rest,
        "comments": [],
    }


def parse_pasted_story_input(raw_text: str, author_label: str = "Tâm sự ẩn danh") -> Dict[str, Any]:
    """Parse pasted confession/Facebook group text (optionally with `---` or `[CMT]` comment blocks)."""
    txt = (raw_text or "").strip()
    if len(txt) < 25:
        raise ValueError("Nội dung kể chuyện quá ngắn (cần ít nhất ~25 ký tự).")

    blocks = [
        b.strip()
        for b in re.split(
            r"\n\s*(?:---+|\[\s*cmt\s*\]|bình\s*luận\s*:)\s*\n", txt, flags=re.IGNORECASE
        )
        if b.strip()
    ]
    main_block = blocks[0]
    cmt_blocks = blocks[1:8]

    lines = [ln.strip() for ln in main_block.splitlines() if ln.strip()]
    if len(lines) >= 2 and len(lines[0]) <= 180:
        title = lines[0]
        body = " ".join(lines[1:])
    else:
        chunks = split_story_chunks(main_block, max_chars=210, max_chunks=8)
        title = chunks[0] if chunks else main_block
        body = " ".join(chunks[1:]) if len(chunks) > 1 else ""

    digest = hashlib.md5(main_block.encode("utf-8")).hexdigest()[:8]
    comments_out = [
        {
            "comment_id": f"c{idx}",
            "comment_author": f"Bình luận #{idx + 1}",
            "comment_likes": 0,
            "comment_body": cb,
        }
        for idx, cb in enumerate(cmt_blocks)
    ]
    return {
        "source": "text",
        "post_id": f"st_{digest}",
        "url": f"story://{digest}",
        "author": author_label,
        "likes": 0,
        "title": title,
        "body": body,
        "comments": comments_out,
    }


def adapt_story_to_vietnamese(
    title: str,
    body: str,
    comments: List[Dict[str, Any]],
    ai_provider: str = "none",
    ai_api_key: Optional[str] = None,
    ai_model: Optional[str] = None,
    max_story_parts: int = 5,
    max_comments: int = 4,
) -> Tuple[str, List[str], List[Dict[str, Any]]]:
    """Adapt English/raw story posts into natural Vietnamese storytelling segments + comments."""
    raw_title = (title or "").strip()
    raw_body = (body or "").strip()
    combined = f"{raw_title} {raw_body[:300]}".strip()
    needs_translation = bool(combined) and not is_vietnamese_text(combined)

    use_cmts = [c for c in comments[:max_comments] if (c.get("comment_body") or "").strip()]
    cmt_texts = [str(c["comment_body"]).strip() for c in use_cmts]

    if (needs_translation or len(raw_body) > 220) and (
        ai_provider or "none"
    ).strip().lower() not in ("", "none", "off", "false", "0"):
        user_payload = json.dumps(
            {
                "title": raw_title,
                "body": raw_body[:3200],
                "comments": cmt_texts,
                "needs_translation": needs_translation,
            },
            ensure_ascii=False,
        )
        try:
            ai_raw = _call_ai_chat(
                system_prompt=_STORY_TRANSLATE_PROMPT,
                user_content=user_payload,
                provider=ai_provider,
                api_key=ai_api_key,
                model=ai_model,
                timeout=25,
                temperature=0.35,
                json_mode=(str(ai_provider).strip().lower() == "gemini"),
            )
            if ai_raw:
                cleaned_ai = re.sub(
                    r"^```(?:json)?\s*|\s*```$", "", ai_raw.strip(), flags=re.IGNORECASE
                ).strip()
                obj = json.loads(cleaned_ai)
                if isinstance(obj, dict) and obj.get("hook_title"):
                    hook_vi = str(obj["hook_title"]).strip()
                    parts_vi = [
                        str(p).strip() for p in (obj.get("story_parts") or []) if str(p).strip()
                    ][:max_story_parts]
                    cmts_vi_list = [
                        str(c).strip() for c in (obj.get("comments") or []) if str(c).strip()
                    ]
                    adapted_cmts: List[Dict[str, Any]] = []
                    for idx, orig_c in enumerate(use_cmts):
                        adapted_cmts.append(
                            {
                                **orig_c,
                                "comment_body": (
                                    cmts_vi_list[idx]
                                    if idx < len(cmts_vi_list)
                                    else orig_c["comment_body"]
                                ),
                            }
                        )
                    return hook_vi, parts_vi, adapted_cmts
        except Exception:
            pass

    if needs_translation:
        raise RuntimeError(
            "Bài Reddit này viết bằng tiếng Anh nhưng chưa kết nối được AI (Gemini) để dịch mượt sang tiếng Việt. "
            "Hãy kiểm tra key Gemini hoặc chọn nguồn tiếng Việt (r/vozforums, Threads, hoặc dán text)."
        )

    # Already Vietnamese -> split body into readable segments cleanly
    if raw_body:
        parts = split_story_chunks(raw_body, max_chars=230, max_chunks=max_story_parts)
        return raw_title, parts, use_cmts

    # Short single block or discussion title with comments
    chunks = split_story_chunks(raw_title, max_chars=210, max_chunks=max_story_parts + 1)
    if len(chunks) > 1:
        return chunks[0], chunks[1:], use_cmts
    return raw_title, [], use_cmts


def build_story_threads_obj(
    source_input: str,
    temp_dir: Optional[Path] = None,
    style: str = "cards",
    card_theme: str = "light",
    mask_author: bool = True,
    max_comments: int = 5,
    sort_mode: str = "auto",
    ai_provider: str = "none",
    ai_api_key: Optional[str] = None,
    ai_model: Optional[str] = None,
    headless: bool = True,
) -> Dict[str, Any]:
    """Build a render-ready threads_obj + PNG cards/subtitles from Reddit, Threads, Facebook, or pasted text."""
    kind = detect_story_source_kind(source_input)
    use_subtitle = (style or "").strip().lower() in ("subtitle", "sub", "asmr")

    if kind == "threads_url":
        raw_threads = extract_threads_post(
            url=source_input.strip(),
            max_comments=max_comments,
            sort_mode=sort_mode,
            mask_author=mask_author,
            headless=headless,
            storage_state="threads_auth.json",
            card_theme=card_theme,
            output_dir=temp_dir,
        )
        # If user requested ASMR subtitle style for a Threads post, re-render PNGs cleanly as bottom subtitles
        if use_subtitle and temp_dir:
            _rebuild_story_pngs(
                raw_threads,
                temp_dir=temp_dir,
                style="subtitle",
                card_theme=card_theme,
                mask_author=mask_author,
            )
        return raw_threads

    if kind == "reddit_url":
        raw_story = extract_reddit_story_post(source_input.strip(), max_comments=max_comments)
    elif kind == "facebook_url":
        raw_story = extract_facebook_public_post(source_input.strip(), headless=headless)
    else:
        raw_story = parse_pasted_story_input(source_input)

    hook_vi, story_parts, adapted_cmts = adapt_story_to_vietnamese(
        title=raw_story["title"],
        body=raw_story.get("body", ""),
        comments=raw_story.get("comments", []),
        ai_provider=ai_provider,
        ai_api_key=ai_api_key,
        ai_model=ai_model,
        max_story_parts=5,
        max_comments=max_comments,
    )

    pid = str(raw_story["post_id"])
    target_temp = temp_dir or (Path("assets/temp") / pid)
    png_dir = target_temp / "png"
    png_dir.mkdir(parents=True, exist_ok=True)

    # Combine continuation story parts first, then top discussion comments so narrative flows naturally
    segment_entries: List[Dict[str, Any]] = []
    author_base = str(raw_story.get("author") or "Ẩn danh")
    for p_idx, part_txt in enumerate(story_parts):
        segment_entries.append(
            {
                "comment_body": part_txt,
                "comment_url": raw_story["url"],
                "comment_id": f"{pid}_p{p_idx}",
                "comment_author": f"{author_base} (tiếp)" if not mask_author else "tiếp theo...",
                "comment_likes": int(raw_story.get("likes") or 0),
                "screenshot_path": str(png_dir / f"comment_{len(segment_entries)}.png"),
            }
        )
    for c in adapted_cmts:
        if len(segment_entries) >= max(6, max_comments + len(story_parts)):
            break
        segment_entries.append(
            {
                "comment_body": str(c.get("comment_body") or ""),
                "comment_url": raw_story["url"],
                "comment_id": str(c.get("comment_id") or f"{pid}_c{len(segment_entries)}"),
                "comment_author": str(c.get("comment_author") or "Bình luận"),
                "comment_likes": int(c.get("comment_likes") or 0),
                "screenshot_path": str(png_dir / f"comment_{len(segment_entries)}.png"),
            }
        )

    threads_obj: Dict[str, Any] = {
        "platform": raw_story["source"],
        "thread_url": raw_story["url"],
        "thread_title": hook_vi,
        "thread_id": pid,
        "thread_author": author_base,
        "thread_likes": int(raw_story.get("likes") or 0),
        "is_nsfw": False,
        "comments": segment_entries,
    }
    _rebuild_story_pngs(
        threads_obj,
        temp_dir=target_temp,
        style="subtitle" if use_subtitle else "cards",
        card_theme=card_theme,
        mask_author=mask_author,
    )
    (target_temp / "threads_data.json").write_text(
        json.dumps(threads_obj, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return threads_obj


def _rebuild_story_pngs(
    threads_obj: Dict[str, Any],
    temp_dir: Path,
    style: str = "cards",
    card_theme: str = "light",
    mask_author: bool = True,
) -> None:
    """Render all title + segment PNGs either as cards or transparent lower-third ASMR subtitles."""
    from video_creation.threads_video import create_subtitle_card_image

    png_dir = temp_dir / "png"
    png_dir.mkdir(parents=True, exist_ok=True)
    use_sub = (style or "").strip().lower() in ("subtitle", "sub", "asmr")

    title_png = png_dir / "title.png"
    if use_sub:
        create_subtitle_card_image(title_png, str(threads_obj.get("thread_title") or ""))
    else:
        _render_fallback_card(
            str(threads_obj.get("thread_title") or ""),
            int(threads_obj.get("thread_likes") or 0),
            title_png,
            is_main=True,
            author=str(threads_obj.get("thread_author") or ""),
            mask_author=mask_author,
            card_theme=card_theme,
        )

    for idx, c in enumerate(threads_obj.get("comments") or []):
        c_png = Path(c.get("screenshot_path") or (png_dir / f"comment_{idx}.png"))
        c["screenshot_path"] = str(c_png)
        if use_sub:
            create_subtitle_card_image(c_png, str(c.get("comment_body") or ""))
        else:
            _render_fallback_card(
                str(c.get("comment_body") or ""),
                int(c.get("comment_likes") or 0),
                c_png,
                is_main=False,
                author=str(c.get("comment_author") or ""),
                mask_author=mask_author,
                card_theme=card_theme,
            )
