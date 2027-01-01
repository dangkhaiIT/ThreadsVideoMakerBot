from __future__ import annotations

import html
import json
import re
import shutil
import time
import unicodedata
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

DEFAULT_RESULTS_DIR = Path("results/threads")
DEFAULT_DONE_FILE = Path("video_creation/data/threads_done.json")
DEFAULT_YT_UPLOADS_FILE = Path("video_creation/data/youtube_uploads.json")
DEFAULT_PUBLISH_FILE = Path("video_creation/data/publish_status.json")

_TIKTOK_HINT_RE = re.compile(
    r"(?i)(?:\b(?:rcm|xin link|mua ở đâu|hối hận|fomo|tiktok\s*shop|phối đồ|ăn mặc|quần|áo|"
    r"váy|son|kem|skincare|matcha|rẻ hơn chợ|thuê trọ|tiêu hết)\b|mấy mom|mấy bà)"
)


def extract_post_id_from_stem(stem_or_name: str) -> str:
    """Extract canonical post_id from `<slug>__<post_id>` or legacy `<post_id>` filename."""
    s = Path(str(stem_or_name or "")).stem.strip()
    if "__" in s:
        return s.split("__")[-1].strip() or s
    return s


def build_readable_video_stem(title: str, post_id: str, max_slug_len: int = 34) -> str:
    """Build a readable filename stem `<ascii-slug>__<post_id>` while preserving post_id lookup."""
    pid = extract_post_id_from_stem(post_id) or "video"
    raw = (title or "").strip().replace("đ", "d").replace("Đ", "D")
    ascii_txt = unicodedata.normalize("NFKD", raw).encode("ascii", "ignore").decode("ascii").lower()
    slug = re.sub(r"[^a-z0-9]+", "-", ascii_txt).strip("-")
    if len(slug) > max_slug_len:
        cut = slug[:max_slug_len]
        if "-" in cut:
            cut = cut.rsplit("-", 1)[0]
        slug = cut.strip("-") or slug[:max_slug_len]
    return f"{slug}__{pid}" if slug else pid


def find_video_by_id_or_stem(
    id_or_stem: str,
    results_dir: Path = DEFAULT_RESULTS_DIR,
) -> Optional[Path]:
    """Find a rendered .mp4 in results/threads by exact filename, stem, or trailing `__<post_id>`."""
    if not results_dir.is_dir():
        return None
    raw = str(id_or_stem or "").strip()
    if not raw:
        return None
    stem = Path(raw).stem
    direct = results_dir / f"{stem}.mp4"
    if direct.is_file():
        return direct
    pid = extract_post_id_from_stem(stem)
    for cand in sorted(results_dir.glob("*.mp4"), key=lambda f: f.stat().st_mtime, reverse=True):
        if cand.name.startswith(".") or cand.stem.startswith("_"):
            continue
        if extract_post_id_from_stem(cand.stem) == pid:
            return cand
    return None


def _load_json_safe(path: Path, default: Any) -> Any:
    if not path.is_file():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


def _save_publish_store(data: Dict[str, Any], publish_file: Path = DEFAULT_PUBLISH_FILE) -> None:
    publish_file.parent.mkdir(parents=True, exist_ok=True)
    publish_file.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def _load_publish_store(publish_file: Path = DEFAULT_PUBLISH_FILE) -> Dict[str, Any]:
    raw = _load_json_safe(publish_file, {})
    if not isinstance(raw, dict):
        raw = {}
    items = raw.get("items")
    if not isinstance(items, dict):
        raw["items"] = {}
    return raw


def _infer_channel_hint(title: str, stored_hint: str = "") -> str:
    if stored_hint in ("tiktok", "youtube"):
        return stored_hint
    if _TIKTOK_HINT_RE.search(title or ""):
        return "tiktok"
    return "youtube"


def mark_video_published(
    stem: str,
    platform: str = "tiktok",
    posted: bool = True,
    post_url: str = "",
    channel_hint: str = "",
    publish_file: Path = DEFAULT_PUBLISH_FILE,
) -> Dict[str, Any]:
    """Set publish status ('tiktok' or 'youtube') keyed canonically by post_id."""
    clean_id = extract_post_id_from_stem(stem)
    plat = "youtube" if str(platform).strip().lower() in ("yt", "ytb", "youtube") else "tiktok"
    store = _load_publish_store(publish_file)
    entry = store["items"].get(clean_id)
    if not isinstance(entry, dict):
        entry = {}
    if channel_hint in ("tiktok", "youtube"):
        entry["channel_hint"] = channel_hint

    entry[plat] = {
        "posted": bool(posted),
        "posted_at": int(time.time()) if posted else 0,
        "post_url": str(post_url or "").strip(),
    }
    store["items"][clean_id] = entry
    _save_publish_store(store, publish_file=publish_file)
    return entry


def toggle_video_published(
    stem: str,
    platform: str = "tiktok",
    publish_file: Path = DEFAULT_PUBLISH_FILE,
    yt_uploads_file: Path = DEFAULT_YT_UPLOADS_FILE,
) -> Dict[str, Any]:
    """Toggle publish state for a video on 'tiktok' or 'youtube' and return updated flags."""
    clean_id = extract_post_id_from_stem(stem)
    plat = "youtube" if str(platform).strip().lower() in ("yt", "ytb", "youtube") else "tiktok"
    store = _load_publish_store(publish_file)
    entry = store["items"].get(clean_id)
    if not isinstance(entry, dict):
        entry = {}
    cur_state = bool((entry.get(plat) or {}).get("posted", False))
    if plat == "youtube" and not cur_state:
        yt_raw = _load_json_safe(yt_uploads_file, {})
        yt_items = yt_raw.get("items") if isinstance(yt_raw, dict) else {}
        if isinstance(yt_items, dict):
            yt_rec = yt_items.get(clean_id) or yt_items.get(Path(str(stem)).stem)
            if isinstance(yt_rec, dict) and yt_rec.get("video_id"):
                cur_state = True
    new_state = not cur_state
    updated = mark_video_published(
        clean_id,
        platform=plat,
        posted=new_state,
        publish_file=publish_file,
    )
    return {
        "stem": clean_id,
        "post_id": clean_id,
        "platform": plat,
        "posted": new_state,
        "entry": updated,
    }


def delete_rendered_video(
    id_or_stem: str,
    results_dir: Path = DEFAULT_RESULTS_DIR,
    publish_file: Path = DEFAULT_PUBLISH_FILE,
    temp_root: Path = Path("assets/temp"),
    delete_temp: bool = True,
) -> Dict[str, Any]:
    """Delete an edited .mp4 and its companion thumbnail/affiliate/cache files cleanly."""
    target_mp4 = find_video_by_id_or_stem(id_or_stem, results_dir=results_dir)
    if not target_mp4 or not target_mp4.is_file():
        raise FileNotFoundError(f"Không tìm thấy video: {id_or_stem}")

    resolved_dir = results_dir.resolve()
    if target_mp4.resolve().parent != resolved_dir:
        raise ValueError("Đường dẫn file video không hợp lệ.")

    stem = target_mp4.stem
    post_id = extract_post_id_from_stem(stem)
    removed: List[str] = []
    for cand in (
        target_mp4,
        target_mp4.with_name(f"{stem}_thumb.jpg"),
        target_mp4.with_name(f"{stem}_affiliate.json"),
    ):
        if cand.is_file():
            cand.unlink(missing_ok=True)
            removed.append(cand.name)

    if delete_temp and post_id:
        tdir = (temp_root / post_id).resolve()
        if tdir.is_dir() and tdir.parent == temp_root.resolve():
            shutil.rmtree(tdir, ignore_errors=True)
            removed.append(f"temp/{post_id}")

    store = _load_publish_store(publish_file)
    changed = False
    for key in (post_id, stem):
        if key in store["items"]:
            store["items"].pop(key, None)
            changed = True
    if changed:
        _save_publish_store(store, publish_file=publish_file)

    return {"deleted": True, "name": target_mp4.name, "post_id": post_id, "removed": removed}


def rename_legacy_videos_with_titles(
    results_dir: Path = DEFAULT_RESULTS_DIR,
    done_file: Path = DEFAULT_DONE_FILE,
) -> List[tuple[str, str]]:
    """Rename legacy `<post_id>.mp4` files (and sidecars) to `<slug>__<post_id>.mp4` so names show content."""
    if not results_dir.is_dir():
        return []
    done_raw = _load_json_safe(done_file, [])
    done_by_id: Dict[str, str] = {}
    if isinstance(done_raw, list):
        for row in done_raw:
            if isinstance(row, dict) and row.get("post_id") and row.get("title"):
                done_by_id[str(row["post_id"])] = str(row["title"])

    renamed: List[tuple[str, str]] = []
    for p in sorted(results_dir.glob("*.mp4")):
        if p.name.startswith(".") or p.stem.startswith("_") or "__" in p.stem:
            continue
        pid = extract_post_id_from_stem(p.stem)
        title = done_by_id.get(pid, "")
        if not title:
            tdata = _load_json_safe(Path("assets/temp") / pid / "threads_data.json", {})
            if isinstance(tdata, dict):
                title = str(tdata.get("thread_title") or "")
        if not title:
            continue
        new_stem = build_readable_video_stem(title, pid)
        if new_stem == p.stem:
            continue
        dest_mp4 = results_dir / f"{new_stem}.mp4"
        if dest_mp4.exists():
            continue
        p.rename(dest_mp4)
        for suffix in ("_thumb.jpg", "_affiliate.json"):
            old_side = results_dir / f"{p.stem}{suffix}"
            if old_side.is_file():
                old_side.rename(results_dir / f"{new_stem}{suffix}")
        renamed.append((p.name, dest_mp4.name))
    return renamed


def list_tracked_videos(
    results_dir: Path = DEFAULT_RESULTS_DIR,
    done_file: Path = DEFAULT_DONE_FILE,
    yt_uploads_file: Path = DEFAULT_YT_UPLOADS_FILE,
    publish_file: Path = DEFAULT_PUBLISH_FILE,
) -> List[Dict[str, Any]]:
    """List all rendered .mp4 videos in results/threads with publish state and metadata."""
    if not results_dir.is_dir():
        return []

    done_raw = _load_json_safe(done_file, [])
    done_by_id: Dict[str, Dict[str, Any]] = {}
    if isinstance(done_raw, list):
        for row in done_raw:
            if isinstance(row, dict) and row.get("post_id"):
                done_by_id[str(row["post_id"])] = row

    yt_raw = _load_json_safe(yt_uploads_file, {})
    yt_items = yt_raw.get("items") if isinstance(yt_raw, dict) else {}
    if not isinstance(yt_items, dict):
        yt_items = {}

    pub_store = _load_publish_store(publish_file)
    pub_items = pub_store.get("items", {})

    videos: List[Dict[str, Any]] = []
    for p in sorted(results_dir.glob("*.mp4"), key=lambda f: f.stat().st_mtime, reverse=True):
        if p.name.startswith(".") or p.stem.startswith("_"):
            continue
        stat = p.stat()
        stem = p.stem
        post_id = extract_post_id_from_stem(stem)
        done_meta = done_by_id.get(post_id) or done_by_id.get(stem) or {}
        title = str(done_meta.get("title") or "").strip()
        author = str(done_meta.get("author") or "").strip()

        if not title:
            tdata = _load_json_safe(Path("assets/temp") / post_id / "threads_data.json", {})
            if isinstance(tdata, dict):
                title = str(tdata.get("thread_title") or "").strip()
                author = author or str(tdata.get("thread_author") or "").strip()

        pub_entry = pub_items.get(post_id) or pub_items.get(stem) or {}
        if not isinstance(pub_entry, dict):
            pub_entry = {}
        tt_info = pub_entry.get("tiktok") if isinstance(pub_entry.get("tiktok"), dict) else {}
        yt_manual = pub_entry.get("youtube") if isinstance(pub_entry.get("youtube"), dict) else {}
        yt_auto = yt_items.get(post_id) or yt_items.get(stem)
        if not isinstance(yt_auto, dict):
            yt_auto = None

        tt_posted = bool(tt_info.get("posted", False))
        tt_posted_at = int(tt_info.get("posted_at") or 0)

        yt_posted = bool(yt_manual.get("posted", False)) or bool(yt_auto and yt_auto.get("video_id"))
        yt_posted_at = int(
            yt_manual.get("posted_at") or (yt_auto.get("uploaded_at") if yt_auto else 0) or 0
        )
        yt_studio_url = str((yt_auto or {}).get("studio_url") or yt_manual.get("post_url") or "")

        channel_hint = _infer_channel_hint(
            title, stored_hint=str(pub_entry.get("channel_hint") or "")
        )
        stem_low = stem.lower()
        is_ad_video = any(
            tok in stem_low
            for tok in ("affiliate_ad", "affiliate_reviews", "product_endcard", "_qc_", "qc_")
        ) or str(pub_entry.get("video_goal") or "").lower() in ("affiliate_ad", "affiliate_reviews")
        thumb_path = results_dir / f"{stem}_thumb.jpg"
        videos.append(
            {
                "stem": stem,
                "post_id": post_id,
                "name": p.name,
                "path": str(p),
                "thumb_path": str(thumb_path) if thumb_path.is_file() else "",
                "has_thumb": thumb_path.is_file(),
                "size_mb": round(stat.st_size / (1024 * 1024), 2),
                "mtime": int(stat.st_mtime),
                "title": title or stem,
                "author": author,
                "channel_hint": channel_hint,
                "is_ad_video": is_ad_video,
                "video_category_label": "📢 Video Q/C" if is_ad_video else "🔥 Kéo View",
                "tiktok_posted": tt_posted,
                "tiktok_posted_at": tt_posted_at,
                "youtube_posted": yt_posted,
                "youtube_posted_at": yt_posted_at,
                "youtube_studio_url": yt_studio_url,
                "any_posted": tt_posted or yt_posted,
            }
        )
    return videos


def build_publish_report_summary(videos: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
    """Group rendered videos into unposted TikTok/YouTube queues and already-posted items."""
    vlist = videos if videos is not None else list_tracked_videos()
    unposted_tiktok: List[Dict[str, Any]] = []
    unposted_youtube: List[Dict[str, Any]] = []
    posted_all: List[Dict[str, Any]] = []

    tt_count = 0
    yt_count = 0
    for v in vlist:
        if v.get("tiktok_posted"):
            tt_count += 1
        if v.get("youtube_posted"):
            yt_count += 1
        if v.get("any_posted"):
            posted_all.append(v)
        else:
            if v.get("channel_hint") == "tiktok":
                unposted_tiktok.append(v)
            else:
                unposted_youtube.append(v)

    return {
        "total": len(vlist),
        "unposted_total": len(unposted_tiktok) + len(unposted_youtube),
        "posted_total": len(posted_all),
        "tiktok_posted_count": tt_count,
        "youtube_posted_count": yt_count,
        "unposted_tiktok": unposted_tiktok,
        "unposted_youtube": unposted_youtube,
        "posted_all": posted_all,
    }


def _short_title(text: str, limit: int = 58) -> str:
    clean = re.sub(r"\s+", " ", (text or "").strip())
    return clean if len(clean) <= limit else (clean[: max(10, limit - 1)].rstrip() + "…")


def _fmt_ts(ts: int) -> str:
    if not ts:
        return ""
    return datetime.fromtimestamp(ts).strftime("%d/%m %H:%M")


def format_publish_report_telegram(
    report: Dict[str, Any],
    filter_mode: str = "all",
    limit_per_group: int = 7,
) -> str:
    """Format a clean HTML Telegram report separating unposted vs posted videos."""
    mode = (filter_mode or "all").strip().lower()
    lines: List[str] = [
        "📊 <b>BÁO CÁO KHO VIDEO (ĐÃ ĐĂNG &amp; CHƯA ĐĂNG)</b>",
        (
            f"• Tổng: <b>{report['total']}</b> video | "
            f"⏳ Chưa đăng: <b>{report['unposted_total']}</b> | "
            f"✅ Đã đăng TT: <b>{report['tiktok_posted_count']}</b> • YT: <b>{report['youtube_posted_count']}</b>"
        ),
    ]

    from threads.channel_config import get_channel_branding

    branding = get_channel_branding()
    tt_handle = branding["tiktok_handle"]
    yt_handle = branding["youtube_handle"]

    if mode in ("all", "unposted", "chuadang", "tiktok"):
        tt_queue = report.get("unposted_tiktok") or []
        lines.append("")
        lines.append(f"📱 <b>CHƯA ĐĂNG — TikTok {html.escape(tt_handle)} ({len(tt_queue)}):</b>")
        if not tt_queue:
            lines.append("<i>(Trống — đã đăng hết video gợi ý cho TikTok)</i>")
        else:
            for idx, v in enumerate(tt_queue[:limit_per_group], 1):
                dt = _fmt_ts(v["mtime"])
                lines.append(
                    f"{idx}. <code>{html.escape(v['name'])}</code> ({v['size_mb']}MB • {dt})\n"
                    f"   <i>{html.escape(_short_title(v['title']))}</i>"
                )
            if len(tt_queue) > limit_per_group:
                lines.append(
                    f"<i>...và {len(tt_queue) - limit_per_group} video nữa trong Web GUI.</i>"
                )

    if mode in ("all", "unposted", "chuadang", "youtube", "ytb"):
        yt_queue = report.get("unposted_youtube") or []
        lines.append("")
        lines.append(
            f"▶️ <b>CHƯA ĐĂNG — YouTube Shorts {html.escape(yt_handle)} ({len(yt_queue)}):</b>"
        )
        if not yt_queue:
            lines.append("<i>(Trống — đã đẩy hết video gợi ý cho YouTube)</i>")
        else:
            for idx, v in enumerate(yt_queue[:limit_per_group], 1):
                dt = _fmt_ts(v["mtime"])
                lines.append(
                    f"{idx}. <code>{html.escape(v['name'])}</code> ({v['size_mb']}MB • {dt})\n"
                    f"   <i>{html.escape(_short_title(v['title']))}</i>"
                )
            if len(yt_queue) > limit_per_group:
                lines.append(
                    f"<i>...và {len(yt_queue) - limit_per_group} video nữa trong Web GUI.</i>"
                )

    if mode in ("all", "posted", "dadang"):
        posted = report.get("posted_all") or []
        lines.append("")
        lines.append(f"✅ <b>ĐÃ ĐĂNG ({len(posted)}):</b>")
        if not posted:
            lines.append(
                "<i>(Chưa đánh dấu video nào — bấm nút bên dưới mỗi video sau khi đăng để lưu!)</i>"
            )
        else:
            for idx, v in enumerate(posted[:limit_per_group], 1):
                badges = []
                if v.get("tiktok_posted"):
                    badges.append(f"📱TT({_fmt_ts(v.get('tiktok_posted_at') or v['mtime'])})")
                if v.get("youtube_posted"):
                    badges.append(f"▶️YT({_fmt_ts(v.get('youtube_posted_at') or v['mtime'])})")
                lines.append(
                    f"{idx}. <code>{html.escape(v['name'])}</code> [{' • '.join(badges)}]\n"
                    f"   <i>{html.escape(_short_title(v['title'], 50))}</i>"
                )

    lines.append("")
    lines.append(
        "💡 <i>Mẹo: Bấm nút bên dưới để đánh dấu Đã đăng, gửi lại file, hoặc xoá video không dùng!</i>"
    )
    return "\n".join(lines)[:4050]


def build_publish_report_keyboard(
    report: Dict[str, Any], max_items: int = 4
) -> Optional[Dict[str, Any]]:
    """Build inline buttons for top unposted TikTok/YouTube videos so user can mark/resend/delete in 1 tap."""
    rows: List[List[Dict[str, str]]] = []
    tt_top = (report.get("unposted_tiktok") or [])[:2]
    yt_top = (report.get("unposted_youtube") or [])[:2]
    picks = [*tt_top, *yt_top][:max_items]
    for v in picks:
        pid = str(v.get("post_id") or extract_post_id_from_stem(v["stem"]))
        is_tt = v.get("channel_hint") == "tiktok"
        plat = "tiktok" if is_tt else "youtube"
        short_lbl = _short_title(str(v.get("title") or pid), 16)
        mark_label = f"✅ Đã đăng TT: {short_lbl}" if is_tt else f"▶️ Đã đăng YT: {short_lbl}"
        rows.append(
            [
                {"text": mark_label, "callback_data": f"pub:{plat}:{pid}"[:64]},
                {"text": "📤 Gửi", "callback_data": f"resend:{pid}"[:64]},
                {"text": "🗑️ Xoá", "callback_data": f"del:{pid}"[:64]},
            ]
        )
    return {"inline_keyboard": rows} if rows else None


def filter_tracked_videos(
    videos: List[Dict[str, Any]], filter_mode: str = "unposted"
) -> List[Dict[str, Any]]:
    """Filter tracked videos by publish state / recommended channel."""
    mode = (filter_mode or "unposted").strip().lower()
    if mode in ("unposted", "chuadang"):
        return [v for v in videos if not v.get("any_posted")]
    if mode in ("posted", "dadang"):
        return [v for v in videos if v.get("any_posted")]
    if mode in ("tiktok", "tt"):
        return [v for v in videos if not v.get("any_posted") and v.get("channel_hint") == "tiktok"]
    if mode in ("youtube", "ytb", "yt"):
        return [v for v in videos if not v.get("any_posted") and v.get("channel_hint") != "tiktok"]
    return list(videos)


def format_video_visual_card_caption(v: Dict[str, Any], index: int) -> str:
    """Format compact HTML caption for one video's thumbnail card in Telegram."""
    badges: List[str] = []
    if v.get("tiktok_posted"):
        badges.append(f"✅ ĐÃ ĐĂNG TT ({_fmt_ts(int(v.get('tiktok_posted_at') or v['mtime']))})")
    if v.get("youtube_posted"):
        badges.append(f"▶️ ĐÃ LÊN YT ({_fmt_ts(int(v.get('youtube_posted_at') or v['mtime']))})")

    from threads.channel_config import get_channel_branding

    branding = get_channel_branding()
    status_line = (
        " • ".join(badges)
        if badges
        else (
            f"⏳ <b>CHƯA ĐĂNG</b> — 📱 TikTok {html.escape(branding['tiktok_handle'])}"
            if v.get("channel_hint") == "tiktok"
            else f"⏳ <b>CHƯA ĐĂNG</b> — ▶️ YouTube Shorts {html.escape(branding['youtube_handle'])}"
        )
    )
    dt = _fmt_ts(int(v.get("mtime") or 0))
    title_clean = _short_title(str(v.get("title") or v.get("stem") or ""), 180)
    return (
        f"<b>#{index}</b> • {status_line}\n"
        f"📝 {html.escape(title_clean)}\n"
        f"📄 <code>{html.escape(str(v['name']))}</code> ({v['size_mb']} MB • {dt})"
    )[:1000]


def build_video_visual_card_keyboard(v: Dict[str, Any]) -> Dict[str, Any]:
    """Build 1-tap TikTok/YouTube mark, resend, and delete inline buttons for a thumbnail card."""
    pid = str(v.get("post_id") or extract_post_id_from_stem(str(v.get("stem") or "")))
    tt_lbl = "☑️ Đã đăng TT" if v.get("tiktok_posted") else "✅ Đánh dấu TT"
    yt_lbl = "☑️ Đã đăng YT" if v.get("youtube_posted") else "▶️ Đánh dấu YT"
    return {
        "inline_keyboard": [
            [
                {"text": tt_lbl, "callback_data": f"pub:tiktok:{pid}"[:64]},
                {"text": yt_lbl, "callback_data": f"pub:youtube:{pid}"[:64]},
            ],
            [
                {"text": "📤 Gửi file MP4", "callback_data": f"resend:{pid}"[:64]},
                {"text": "🗑️ Xoá", "callback_data": f"del:{pid}"[:64]},
            ],
        ]
    }
