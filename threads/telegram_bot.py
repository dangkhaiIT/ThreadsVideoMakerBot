from __future__ import annotations

import contextlib
import html
import json
import re
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

import requests

from threads.affiliate_agent import research_affiliate_products
from threads.discovery import DEFAULT_DONE_FILE, mark_thread_done
from threads.scraper import extract_threads_post, parse_threads_url
from threads.trend_agent import DEFAULT_TRENDS_FILE, TREND_TOPICS, research_threads_trends
from utils.console import print_step, print_substep
from video_creation.threads_video import (
    generate_threads_tts,
    render_threads_video,
    resolve_background_audio,
    resolve_background_video,
)

DEFAULT_AUTO_CONFIG_PATH = Path("threads_auto.json")
DEFAULT_PENDING_FILE = Path("video_creation/data/telegram_pending.json")
DEFAULT_STATE_FILE = Path("video_creation/data/telegram_state.json")
DEFAULT_TG_LOG_FILE = Path("video_creation/data/telegram_bot.log")

_ANSI_ESCAPE_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")


def _append_tg_log(line: str, log_file: Path = DEFAULT_TG_LOG_FILE) -> None:
    """Append a single cleaned log line to the shared Telegram bot log file."""
    cleaned = _ANSI_ESCAPE_RE.sub("", line).rstrip("\r\n")
    if "\r" in cleaned:
        cleaned = cleaned.split("\r")[-1]
    if not cleaned.strip():
        return
    try:
        log_file.parent.mkdir(parents=True, exist_ok=True)
        with log_file.open("a", encoding="utf-8") as fh:
            fh.write(cleaned + "\n")
        if log_file.stat().st_size > 48 * 1024:
            tail = log_file.read_text(encoding="utf-8", errors="ignore").splitlines()[-200:]
            log_file.write_text("\n".join(tail) + "\n", encoding="utf-8")
    except Exception:
        pass


class _TeeStream:
    """Mirror stdout writes to both the original terminal stream and a shared log file."""

    def __init__(self, orig: Any, log_file: Path) -> None:
        self._orig = orig
        self._log_file = log_file
        self._buf = ""

    def write(self, data: str) -> int:
        written = self._orig.write(data)
        if data:
            self._buf += data
            while "\n" in self._buf:
                line, self._buf = self._buf.split("\n", 1)
                _append_tg_log(line, log_file=self._log_file)
        return written

    def flush(self) -> None:
        self._orig.flush()

    def __getattr__(self, name: str) -> Any:
        return getattr(self._orig, name)


def read_telegram_gui_status(
    state_file: Path = DEFAULT_STATE_FILE,
    log_file: Path = DEFAULT_TG_LOG_FILE,
    max_lines: int = 120,
) -> Dict[str, Any]:
    """Read shared Telegram Bot status, active render job, and recent logs for the Web GUI."""
    state = _load_json_dict(state_file)
    now_ts = time.time()
    heartbeat = int(state.get("bot_heartbeat") or 0)
    tg_external_active = heartbeat > 0 and (now_ts - heartbeat) < 45

    active_job = state.get("active_job")
    if isinstance(active_job, dict):
        started_at = int(active_job.get("started_at") or 0)
        if not tg_external_active or (now_ts - started_at) > 1800:
            active_job = None
    else:
        active_job = None

    last_finished_at = int(state.get("last_finished_at") or 0)
    file_logs: List[str] = []
    if log_file.exists():
        try:
            file_logs = log_file.read_text(encoding="utf-8", errors="ignore").splitlines()[-max_lines:]
        except Exception:
            file_logs = []

    return {
        "tg_external_active": tg_external_active,
        "tg_active_job": active_job,
        "tg_last_finished_at": last_finished_at,
        "tg_file_logs": file_logs,
    }

_TOPIC_HASHTAGS: Dict[str, List[str]] = {
    "all": ["#threads", "#tamsu", "#xuhuong", "#tiktokvn"],
    "tam_su": ["#tamsu", "#chualanh", "#overthinking", "#threads", "#xuhuong"],
    "tinh_yeu": ["#tinhyeu", "#firstdate", "#redflag", "#tamsu", "#threads"],
    "cong_so": ["#dilam", "#congso", "#vanphong", "#tamsu", "#threads"],
    "tai_chinh": ["#taichinh", "#thuetro", "#tietkiem", "#nguoitre", "#threads"],
    "gen_z": ["#genz", "#threads", "#xuhuong", "#giaitri", "#tiktokvn"],
    "goc_nhin": ["#gocnhin", "#quandiem", "#tranhluan", "#threads", "#xuhuong"],
    "affiliate": ["#review", "#gocsando", "#threads", "#tiktokshop", "#xuhuong"],
}


def build_tiktok_caption(
    title: str,
    topic: str = "all",
    author: str = "",
    top_comments: Optional[List[Dict[str, Any]]] = None,
) -> str:
    """Generate a ready-to-post TikTok caption and Vietnamese hashtags from post content."""
    clean_title = re.sub(r"\s+", " ", (title or "").strip())
    if len(clean_title) > 130:
        clean_title = clean_title[:127].rstrip() + "..."

    tags = list(_TOPIC_HASHTAGS.get(topic, _TOPIC_HASHTAGS["all"]))
    lowered = f"{clean_title} {' '.join((c.get('text') or '') for c in (top_comments or []))}".lower()
    keyword_tag_map = [
        (("yêu", "chia tay", "crush", "hẹn hò", "người yêu"), "#chuyentinhyeu"),
        (("lương", "sếp", "công ty", "nghỉ việc", "phỏng vấn"), "#chuyendilam"),
        (("trọ", "tiền", "tiết kiệm", "mua nhà"), "#taichinhcanhan"),
        (("áp lực", "cô đơn", "buồn", "khóc", "mệt"), "#chualanhtamhon"),
    ]
    for words, tag in keyword_tag_map:
        if any(w in lowered for w in words) and tag not in tags:
            tags.append(tag)
    if "#fyp" not in tags:
        tags.append("#fyp")

    lines = [f"🛍️ {clean_title}" if topic == "affiliate" and clean_title else (f"🎙️ {clean_title}" if clean_title else "🎙️ Tâm sự trên Threads")]
    if author and topic != "affiliate":
        lines.append(f"Nguồn Threads: @{author}")
    if topic == "affiliate":
        lines.append("🛒 Mấy bà hay hỏi món này nè 👇 Ghé giỏ hàng góc trái xem chi tiết nha ✨")
    else:
        lines.append("💬 Bạn nghĩ sao về câu chuyện này? Để lại bình luận bên dưới nhé!")
    lines.append("")
    lines.append(" ".join(tags[:8]))
    aff = item.get("affiliate_research")
    if isinstance(aff, dict) and aff.get("primary_keyword"):
        kw_esc = html.escape(str(aff["primary_keyword"]))
        sum_esc = html.escape(str(aff.get("summary") or kw_esc))
        lines.append("")
        lines.append(f"🛒 <b>Gợi ý gắn Affiliate:</b> {sum_esc}")
        lines.append(f"• Từ khoá tìm giỏ TikTok Shop: <code>{kw_esc}</code>")
        if aff.get("shopee_url"):
            lines.append(f"• <a href=\"{html.escape(aff['shopee_url'])}\">Xem mẫu giá trên Shopee</a>")
    return "\n".join(lines)


class TelegramBotClient:
    """Minimal Telegram Bot API HTTP client built on requests."""

    def __init__(self, bot_token: str, timeout: int = 35):
        token = (bot_token or "").strip()
        if not token:
            raise ValueError("Chưa cấu hình Telegram Bot Token.")
        self.bot_token = token
        self.base_url = f"https://api.telegram.org/bot{token}"
        self.timeout = timeout

    def _post(self, method: str, data: Optional[Dict[str, Any]] = None, files: Any = None) -> Any:
        url = f"{self.base_url}/{method}"
        resp = requests.post(url, data=data, files=files, timeout=self.timeout)
        payload = resp.json()
        if not resp.ok or not payload.get("ok"):
            desc = payload.get("description") or resp.text[:200]
            raise RuntimeError(f"Telegram API {method} lỗi: {desc}")
        return payload.get("result")

    def get_me(self) -> Dict[str, Any]:
        return self._post("getMe")

    def get_updates(self, offset: Optional[int] = None, long_poll_timeout: int = 25) -> List[Dict[str, Any]]:
        params: Dict[str, Any] = {
            "timeout": long_poll_timeout,
            "allowed_updates": json.dumps(["message", "callback_query"]),
        }
        if offset is not None:
            params["offset"] = offset
        resp = requests.post(
            f"{self.base_url}/getUpdates",
            data=params,
            timeout=long_poll_timeout + 10,
        )
        payload = resp.json()
        if not resp.ok or not payload.get("ok"):
            desc = payload.get("description") or resp.text[:200]
            raise RuntimeError(f"Telegram getUpdates lỗi: {desc}")
        return payload.get("result") or []

    def send_message(
        self,
        chat_id: str | int,
        text: str,
        reply_markup: Optional[Dict[str, Any]] = None,
        parse_mode: Optional[str] = "HTML",
        disable_web_page_preview: bool = True,
    ) -> Dict[str, Any]:
        data: Dict[str, Any] = {
            "chat_id": str(chat_id),
            "text": text[:4096],
            "disable_web_page_preview": "true" if disable_web_page_preview else "false",
        }
        if parse_mode:
            data["parse_mode"] = parse_mode
        if reply_markup is not None:
            data["reply_markup"] = json.dumps(reply_markup, ensure_ascii=False)
        return self._post("sendMessage", data=data)

    def answer_callback_query(self, callback_query_id: str, text: str = "", show_alert: bool = False) -> Any:
        return self._post(
            "answerCallbackQuery",
            data={
                "callback_query_id": callback_query_id,
                "text": text[:190],
                "show_alert": "true" if show_alert else "false",
            },
        )

    def edit_reply_markup(
        self,
        chat_id: str | int,
        message_id: int,
        reply_markup: Optional[Dict[str, Any]] = None,
    ) -> Any:
        data: Dict[str, Any] = {
            "chat_id": str(chat_id),
            "message_id": str(message_id),
            "reply_markup": json.dumps(reply_markup or {"inline_keyboard": []}, ensure_ascii=False),
        }
        return self._post("editMessageReplyMarkup", data=data)

    def send_video(
        self,
        chat_id: str | int,
        video_path: Path,
        caption: str = "",
        supports_streaming: bool = True,
        width: int = 1080,
        height: int = 1920,
    ) -> Dict[str, Any]:
        size_mb = video_path.stat().st_size / (1024 * 1024)
        if size_mb > 49.5:
            raise RuntimeError(
                f"Video {video_path.name} nặng {size_mb:.1f} MB (vượt mức 50 MB của Telegram Bot). "
                f"Video vẫn được lưu tại {video_path}."
            )
        vid_w, vid_h, vid_dur = width, height, 0
        try:
            import shutil
            import subprocess

            ffprobe_bin = shutil.which("ffprobe")
            if ffprobe_bin:
                out = subprocess.check_output(
                    [
                        ffprobe_bin,
                        "-v",
                        "error",
                        "-select_streams",
                        "v:0",
                        "-show_entries",
                        "stream=width,height,duration",
                        "-of",
                        "default=noprint_wrappers=1:nokey=1",
                        str(video_path),
                    ],
                    text=True,
                ).strip()
                lines = [ln.strip() for ln in out.splitlines() if ln.strip()]
                if len(lines) >= 2:
                    vid_w = int(float(lines[0]))
                    vid_h = int(float(lines[1]))
                if len(lines) >= 3 and lines[2] not in ("N/A", ""):
                    vid_dur = max(1, int(round(float(lines[2]))))
        except Exception:
            pass

        payload: Dict[str, Any] = {
            "chat_id": str(chat_id),
            "caption": caption[:1024],
            "supports_streaming": "true" if supports_streaming else "false",
            "width": str(vid_w),
            "height": str(vid_h),
        }
        if vid_dur > 0:
            payload["duration"] = str(vid_dur)

        with video_path.open("rb") as fh:
            return self._post(
                "sendVideo",
                data=payload,
                files={"video": (video_path.name, fh, "video/mp4")},
            )

    def send_photo(self, chat_id: str | int, photo_path: Path, caption: str = "") -> Dict[str, Any]:
        with photo_path.open("rb") as fh:
            return self._post(
                "sendPhoto",
                data={"chat_id": str(chat_id), "caption": caption[:1024], "parse_mode": "HTML"},
                files={"photo": (photo_path.name, fh, "image/jpeg")},
            )


def _load_json_dict(path: Path) -> Dict[str, Any]:
    if not path.exists():
        return {}
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
        return obj if isinstance(obj, dict) else {}
    except Exception:
        return {}


def _save_json_dict(path: Path, data: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def format_trend_telegram_message(item: Dict[str, Any], index: int) -> str:
    """Format a researched Threads post and its top comments into Telegram HTML."""
    author = html.escape(str(item.get("author") or "threads"))
    reason = html.escape(str(item.get("reason") or ""))
    body = html.escape(str(item.get("text") or "").strip())
    if len(body) > 900:
        body = body[:897] + "..."

    lines = [
        f"🔥 <b>Gợi ý #{index} • @{author}</b> (Điểm: {item.get('trend_score', 0)})",
        f"<i>{reason}</i>",
        "",
        body,
    ]
    top_cmts = (item.get("top_comments") or [])[:3]
    if top_cmts:
        lines.append("")
        lines.append("💬 <b>Top comment hay:</b>")
        for c in top_cmts:
            c_author = html.escape(str(c.get("author") or "ẩn danh"))
            c_text = html.escape(str(c.get("text") or "").strip())
            if len(c_text) > 220:
                c_text = c_text[:217] + "..."
            lines.append(f"• <b>@{c_author}</b> ({c.get('likes', 0)} ♥): {c_text}")
    aff = item.get("affiliate_research")
    if isinstance(aff, dict) and aff.get("primary_keyword"):
        kw_esc = html.escape(str(aff["primary_keyword"]))
        sum_esc = html.escape(str(aff.get("summary") or kw_esc))
        lines.append("")
        lines.append(f"🛒 <b>Gợi ý gắn Affiliate:</b> {sum_esc}")
        lines.append(f"• Từ khoá tìm giỏ TikTok Shop: <code>{kw_esc}</code>")
        if aff.get("shopee_url"):
            lines.append(f"• <a href=\"{html.escape(aff['shopee_url'])}\">Xem mẫu giá trên Shopee</a>")
    return "\n".join(lines)


def send_report_to_telegram(
    bot_token: str,
    chat_id: str,
    report: Dict[str, Any],
    pending_file: Path = DEFAULT_PENDING_FILE,
    min_likes: int = 40,
    min_replies: int = 8,
) -> Dict[str, Any]:
    """Send a Trend Research report and inline action buttons to a Telegram chat."""
    client = TelegramBotClient(bot_token)
    items = report.get("items") or []
    topic = str(report.get("topic") or "all")
    topic_label = html.escape(str(report.get("topic_label") or topic))
    if not items:
        client.send_message(
            chat_id,
            f"🔎 <b>{topic_label}</b>: Hôm nay chưa có bài mới đạt ngưỡng ({min_likes} tim / {min_replies} cmt).",
        )
        return report

    hot_terms = report.get("hot_terms") or []
    summary_lines = [
        f"🤖 <b>Trend Agent • {topic_label}</b>",
        f"Đã quét {report.get('total_scanned', 0)} bài Việt Nam, chọn <b>{len(items)} bài hay nhất</b>:",
    ]
    if hot_terms:
        summary_lines.append("🏷️ Từ khoá nổi: " + ", ".join(html.escape(t) for t in hot_terms[:6]))
    summary_lines.append("👇 Bấm <b>🎬 Tạo Video</b> dưới bài bạn thích để dựng &amp; nhận file + caption TikTok:")
    client.send_message(chat_id, "\n".join(summary_lines))

    pending = _load_json_dict(pending_file)
    for idx, item in enumerate(items, 1):
        pid = str(item["post_id"])
        pending[pid] = {**item, "topic": topic}
        keyboard = {
            "inline_keyboard": [
                [
                    {"text": "🎬 Tạo Video & Gửi về đây", "callback_data": f"make:{pid}"[:64]},
                    {"text": "⏭️ Bỏ qua", "callback_data": f"skip:{pid}"[:64]},
                ],
                [{"text": "🔗 Mở bài trên Threads", "url": item["url"]}],
            ]
        }
        client.send_message(chat_id, format_trend_telegram_message(item, idx), reply_markup=keyboard)

    _save_json_dict(pending_file, pending)
    print_substep(f"Sent {len(items)} trend cards to Telegram chat {chat_id}.", style="bold green")
    return report


_TG_TOPIC_ALIASES: Dict[str, str] = {
    "all": "all",
    "hot": "all",
    "tonghop": "all",
    "tổnghợp": "all",
    "tamsu": "tam_su",
    "tam_su": "tam_su",
    "tâmsự": "tam_su",
    "chualanh": "tam_su",
    "chữalành": "tam_su",
    "overthinking": "tam_su",
    "tinhyeu": "tinh_yeu",
    "tinh_yeu": "tinh_yeu",
    "tìnhyêu": "tinh_yeu",
    "yeu": "tinh_yeu",
    "firstdate": "tinh_yeu",
    "redflag": "tinh_yeu",
    "henho": "tinh_yeu",
    "congso": "cong_so",
    "cong_so": "cong_so",
    "côngsở": "cong_so",
    "dilam": "cong_so",
    "đilàm": "cong_so",
    "vanphong": "cong_so",
    "taichinh": "tai_chinh",
    "tai_chinh": "tai_chinh",
    "tàichính": "tai_chinh",
    "thuetro": "tai_chinh",
    "thuêtrọ": "tai_chinh",
    "muanha": "tai_chinh",
    "genz": "gen_z",
    "gen_z": "gen_z",
    "hoidap": "gen_z",
    "review": "gen_z",
    "gocnhin": "goc_nhin",
    "goc_nhin": "goc_nhin",
    "gócnhìn": "goc_nhin",
    "tranhluan": "goc_nhin",
    "affiliate": "affiliate",
    "sando": "affiliate",
    "sănđồ": "affiliate",
    "xinlink": "affiliate",
    "muasam": "affiliate",
    "muasắm": "affiliate",
    "rcm": "affiliate",
    "shop": "affiliate",
    "thoitrang": "affiliate",
    "mypham": "affiliate",
    "giadung": "affiliate",
}


def parse_telegram_trend_query(
    raw_text: str,
    default_topic: str = "all",
) -> tuple[str, Optional[List[str]]]:
    """Parse '/trend <topic_or_keywords>' into `(topic_key, exclusive_custom_keywords)`."""
    arg = re.sub(r"^/(?:trend|quet)(?:@\S+)?", "", (raw_text or "").strip(), flags=re.IGNORECASE).strip()
    if not arg:
        return (default_topic if default_topic in TREND_TOPICS else "all"), None
    compact = re.sub(r"[\s_\-]+", "", arg.lower())
    if compact in _TG_TOPIC_ALIASES:
        return _TG_TOPIC_ALIASES[compact], None
    if arg.lower() in _TG_TOPIC_ALIASES:
        return _TG_TOPIC_ALIASES[arg.lower()], None
    kws = [part.strip() for part in arg.split(",") if part.strip()]
    return "all", (kws or [arg])


def push_trends_to_telegram(
    bot_token: str,
    chat_id: str,
    topic: str = "all",
    limit: int = 5,
    custom_keywords: Optional[List[str]] = None,
    exclusive_custom: bool = False,
    config_path: Path = DEFAULT_AUTO_CONFIG_PATH,
    pending_file: Path = DEFAULT_PENDING_FILE,
    trends_file: Path = DEFAULT_TRENDS_FILE,
    done_file: Path = DEFAULT_DONE_FILE,
    headless: bool = True,
) -> Dict[str, Any]:
    """Run Trend Research Agent and send each candidate card with inline actions to Telegram."""
    cfg = _load_json_dict(config_path)
    blocked_words = [str(w).strip() for w in cfg.get("blocked_words", []) if str(w).strip()]
    custom_kws = custom_keywords or ([str(k).strip() for k in cfg.get("telegram_keywords", []) if str(k).strip()] or None)
    min_likes = int(cfg.get("min_likes", 40))
    min_replies = int(cfg.get("min_replies", 8))
    use_feed = bool(cfg.get("feed", False))
    vietnamese_only = bool(cfg.get("vietnamese_only", True))

    report = research_threads_trends(
        topic=topic,
        custom_keywords=custom_kws,
        exclusive_custom=exclusive_custom,
        use_feed=use_feed,
        limit=max(1, limit),
        min_likes=min_likes,
        min_replies=min_replies,
        blocked_words=blocked_words,
        vietnamese_only=vietnamese_only,
        done_file=done_file,
        trends_file=trends_file,
        headless=headless,
        storage_state="threads_auth.json",
    )
    return send_report_to_telegram(
        bot_token=bot_token,
        chat_id=chat_id,
        report=report,
        pending_file=pending_file,
        min_likes=min_likes,
        min_replies=min_replies,
    )


def render_video_from_config(
    url: str,
    config_path: Path = DEFAULT_AUTO_CONFIG_PATH,
    done_file: Path = DEFAULT_DONE_FILE,
    headless: bool = True,
    topic: str = "",
) -> tuple[Dict[str, Any], Path]:
    """Render a Threads video using shared settings in threads_auto.json."""
    cfg = _load_json_dict(config_path)
    _, shortcode = parse_threads_url(url)
    temp_dir = Path("assets/temp") / shortcode
    blocked_words = [str(w).strip() for w in cfg.get("blocked_words", []) if str(w).strip()]
    vietnamese_only = bool(cfg.get("vietnamese_only", True))

    threads_obj = extract_threads_post(
        url=url,
        max_comments=int(cfg.get("max_comments", 8)),
        sort_mode=str(cfg.get("sort", "likes")),
        mask_author=bool(cfg.get("hide_author", False)),
        headless=headless,
        storage_state="threads_auth.json",
        blocked_words=blocked_words,
        vietnamese_only_comments=vietnamese_only,
        card_theme=str(cfg.get("card_theme", "light")),
        output_dir=temp_dir,
    )

    voice_path, segments, total_duration = generate_threads_tts(
        threads_obj=threads_obj,
        temp_dir=temp_dir,
        tts_provider=str(cfg.get("tts", "edgetts")),
        voice=str(cfg.get("voice", "auto")),
        comment_tts_provider=str(cfg.get("comment_tts", "") or "") or None,
        comment_voice=str(cfg.get("comment_voice", "") or "") or None,
        max_duration=float(cfg.get("max_duration", 60.0)),
        speed=float(cfg.get("speed", 1.15)),
        ai_spellcheck_provider=str(cfg.get("ai_spellcheck_provider", "none") or "none"),
        ai_spellcheck_api_key=str(cfg.get("ai_spellcheck_api_key", "")).strip() or None,
        ai_spellcheck_model=str(cfg.get("ai_spellcheck_model", "")).strip() or None,
        topic_hint=topic,
        director_prompt=str(cfg.get("director_prompt", "") or ""),
    )

    bg_video_path = resolve_background_video(
        cfg.get("bg_video") or None,
        preset=str(cfg.get("bg_video_preset", "")),
        threads_obj=threads_obj,
        topic_hint=topic,
        director_prompt=str(cfg.get("director_prompt", "") or ""),
    )
    bg_audio_preset = cfg["bg_audio_preset"] if "bg_audio_preset" in cfg else "auto"
    bg_audio_path = resolve_background_audio(
        cfg.get("bg_audio") or None,
        preset=str(bg_audio_preset),
        threads_obj=threads_obj,
        topic_hint=topic,
        director_prompt=str(cfg.get("director_prompt", "") or ""),
    )

    final_path = render_threads_video(
        threads_obj=threads_obj,
        segments=segments,
        voice_path=voice_path,
        total_duration=total_duration,
        temp_dir=temp_dir,
        bg_video_path=bg_video_path,
        bg_audio_path=bg_audio_path,
        bg_audio_volume=float(cfg.get("bg_volume", 0.28)),
        layout=str(cfg.get("layout", "overlay")),
        grid_bg=not bool(cfg.get("no_grid", False)),
        topic_hint=topic,
        director_prompt=str(cfg.get("director_prompt", "") or ""),
    )

    mark_thread_done(
        done_file=done_file,
        post_id=threads_obj["thread_id"],
        url=threads_obj["thread_url"],
        author=threads_obj["thread_author"],
        likes=threads_obj["thread_likes"],
        output_path=str(final_path),
        title=threads_obj["thread_title"],
    )
    return threads_obj, final_path


def detect_telegram_chat_id(bot_token: str) -> Optional[Dict[str, str]]:
    """Inspect recent Telegram updates and return the latest user/chat info if available."""
    client = TelegramBotClient(bot_token)
    me = client.get_me()
    updates = client.get_updates(long_poll_timeout=1)
    for upd in reversed(updates):
        msg = upd.get("message") or (upd.get("callback_query") or {}).get("message")
        if msg and msg.get("chat"):
            chat = msg["chat"]
            return {
                "chat_id": str(chat["id"]),
                "username": str(chat.get("username") or chat.get("first_name") or ""),
                "bot_username": str(me.get("username") or ""),
            }
    return {"chat_id": "", "username": "", "bot_username": str(me.get("username") or "")}


def get_allowed_telegram_chat_ids(cfg: Dict[str, Any]) -> set[str]:
    """Return the set of Telegram chat/user IDs permitted to control the bot."""
    allowed: set[str] = set()
    primary = str(cfg.get("telegram_chat_id", "")).strip()
    if primary:
        allowed.add(primary)
    extra = cfg.get("telegram_allowed_chat_ids")
    if isinstance(extra, list):
        for item in extra:
            val = str(item).strip()
            if val:
                allowed.add(val)
    elif isinstance(extra, str):
        for part in extra.split(","):
            val = part.strip()
            if val:
                allowed.add(val)
    return allowed


def is_telegram_user_allowed(
    chat_id: str,
    cfg: Dict[str, Any],
    actor_id: Optional[str] = None,
) -> bool:
    """Return True when public mode is enabled OR chat_id/actor_id is in the private allowlist."""
    if bool(cfg.get("telegram_public_mode", True)):
        return bool(str(chat_id).strip())
    allowed = get_allowed_telegram_chat_ids(cfg)
    if not allowed or str(chat_id).strip() not in allowed:
        return False
    if actor_id is not None and str(actor_id).strip() not in allowed:
        return False
    return True


def _should_run_daily_schedule(
    cfg: Dict[str, Any],
    state: Dict[str, Any],
    now: Optional[datetime] = None,
) -> bool:
    """Return True if daily Telegram schedule is enabled, past configured HH:MM, and not yet sent today."""
    if not cfg.get("telegram_auto_schedule"):
        return False
    sched_str = str(cfg.get("telegram_schedule_time", "20:00")).strip()
    try:
        hour_s, min_s = sched_str.split(":", 1)
        target_hm = (int(hour_s), int(min_s))
    except Exception:
        target_hm = (20, 0)

    dt = now or datetime.now()
    today = dt.strftime("%Y-%m-%d")
    if state.get("last_scheduled_date") == today:
        return False
    return (dt.hour, dt.minute) >= target_hm


def run_telegram_bot_loop(
    config_path: Path = DEFAULT_AUTO_CONFIG_PATH,
    pending_file: Path = DEFAULT_PENDING_FILE,
    state_file: Path = DEFAULT_STATE_FILE,
    stop_event: Optional[Any] = None,
    headless: bool = True,
    render_fn: Optional[Callable[[str], tuple[Dict[str, Any], Path]]] = None,
    log_file: Path = DEFAULT_TG_LOG_FILE,
) -> None:
    """Run Telegram Bot long-polling listener and daily Trend Research scheduler."""
    cfg = _load_json_dict(config_path)
    bot_token = str(cfg.get("telegram_bot_token", "")).strip()
    if not bot_token:
        raise ValueError("Chưa cấu hình telegram_bot_token trong threads_auto.json hoặc giao diện.")

    state = _load_json_dict(state_file)
    offset: Optional[int] = state.get("last_update_id")
    if isinstance(offset, int):
        offset += 1

    def _update_bot_state(**fields: Any) -> None:
        state["bot_heartbeat"] = int(time.time())
        state.update(fields)
        _save_json_dict(state_file, state)

    tee_stdout = _TeeStream(sys.stdout, log_file=log_file)
    with contextlib.redirect_stdout(tee_stdout):
        client = TelegramBotClient(bot_token)
        me = client.get_me()
        init_public = bool(cfg.get("telegram_public_mode", True))
        init_allowed = sorted(get_allowed_telegram_chat_ids(cfg))
        print_step(f"Telegram Bot @{me.get('username')} đang lắng nghe lệnh & lịch quét hằng ngày...")
        if init_public:
            print_substep("Chế độ công khai đang bật — bất kỳ ai nhắn cho Bot đều có thể sử dụng.", style="green")
        elif init_allowed:
            print_substep(f"Bảo mật whitelist đang bật — chỉ cho phép Chat ID: {', '.join(init_allowed)}", style="green")
        else:
            print_substep("Chưa có Chat ID whitelist — tin nhắn /start đầu tiên sẽ được gán làm chủ bot.", style="yellow")

        _update_bot_state(active_job=None)
        try:
            _run_telegram_poll_loop(
                client=client,
                config_path=config_path,
                pending_file=pending_file,
                state_file=state_file,
                state=state,
                offset=offset,
                stop_event=stop_event,
                headless=headless,
                render_fn=render_fn,
                update_state=_update_bot_state,
            )
        finally:
            _update_bot_state(active_job=None, bot_heartbeat=0)


def _run_telegram_poll_loop(
    client: TelegramBotClient,
    config_path: Path,
    pending_file: Path,
    state_file: Path,
    state: Dict[str, Any],
    offset: Optional[int],
    stop_event: Optional[Any],
    headless: bool,
    render_fn: Optional[Callable[[str], tuple[Dict[str, Any], Path]]],
    update_state: Callable[..., None],
) -> None:
    """Internal poll loop with shared stdout logging and active job tracking."""
    while not (stop_event and stop_event.is_set()):
        update_state()
        cfg = _load_json_dict(config_path)
        chat_id = str(cfg.get("telegram_chat_id", "")).strip()
        is_public = bool(cfg.get("telegram_public_mode", True))
        subs = [str(s).strip() for s in state.get("subscribers", []) if str(s).strip()]
        daily_recipients = sorted({*( [chat_id] if chat_id else [] ), *(subs if is_public else [])})

        # Check daily scheduled trend push
        if daily_recipients and _should_run_daily_schedule(cfg, state):
            print_substep(f"Đến giờ hẹn quét Trend hằng ngày → đang gửi tới {len(daily_recipients)} người...")
            update_state(active_job={"type": "daily", "label": "Quét Trend hằng ngày", "started_at": int(time.time())})
            try:
                topic = str(cfg.get("telegram_topic", "all"))
                limit = int(cfg.get("telegram_limit", 5))
                blocked_words = [str(w).strip() for w in cfg.get("blocked_words", []) if str(w).strip()]
                custom_kws = [str(k).strip() for k in cfg.get("telegram_keywords", []) if str(k).strip()] or None
                min_likes = int(cfg.get("min_likes", 40))
                min_replies = int(cfg.get("min_replies", 8))
                report = research_threads_trends(
                    topic=topic,
                    custom_keywords=custom_kws,
                    use_feed=bool(cfg.get("feed", False)),
                    limit=max(1, limit),
                    min_likes=min_likes,
                    min_replies=min_replies,
                    blocked_words=blocked_words,
                    vietnamese_only=bool(cfg.get("vietnamese_only", True)),
                    done_file=DEFAULT_DONE_FILE,
                    trends_file=DEFAULT_TRENDS_FILE,
                    headless=headless,
                    storage_state="threads_auth.json",
                )
                bot_token = str(cfg.get("telegram_bot_token", "")).strip()
                for target_cid in daily_recipients:
                    try:
                        send_report_to_telegram(
                            bot_token=bot_token,
                            chat_id=target_cid,
                            report=report,
                            pending_file=pending_file,
                            min_likes=min_likes,
                            min_replies=min_replies,
                        )
                    except Exception as sub_exc:
                        print_substep(f"Không gửi được cho {target_cid}: {sub_exc}", style="yellow")
            except Exception as exc:
                print_substep(f"Lỗi quét lịch hằng ngày: {exc}", style="red")
                if chat_id:
                    try:
                        client.send_message(chat_id, f"⚠️ Lỗi khi chạy Trend Agent hằng ngày: {exc}")
                    except Exception:
                        pass
            finally:
                update_state(
                    last_scheduled_date=datetime.now().strftime("%Y-%m-%d"),
                    active_job=None,
                    last_finished_at=int(time.time()),
                )

        try:
            updates = client.get_updates(offset=offset, long_poll_timeout=20)
        except Exception as exc:
            print_substep(f"Telegram poll error ({exc}); retrying in 5s...", style="yellow")
            time.sleep(5)
            continue

        for upd in updates:
            upd_id = upd.get("update_id")
            if isinstance(upd_id, int):
                offset = upd_id + 1
                state["last_update_id"] = upd_id
                _save_json_dict(state_file, state)

            # 1. Text commands (/start, /trend, /help)
            msg = upd.get("message")
            if msg and msg.get("chat"):
                sender_chat_id = str(msg["chat"]["id"])
                sender_user = (msg.get("from") or {}).get("username") or (msg.get("chat") or {}).get("username") or ""
                text = (msg.get("text") or "").strip()
                allowed_ids = get_allowed_telegram_chat_ids(cfg)

                # Only allow /start or /id to auto-bind if NO owner/allowlist exists yet
                if (text.startswith("/start") or text.startswith("/id")) and not allowed_ids:
                    cfg["telegram_chat_id"] = sender_chat_id
                    _save_json_dict(config_path, cfg)
                    client.send_message(
                        sender_chat_id,
                        "✅ Đã kết nối &amp; khoá quyền chủ Bot thành công!\n"
                        f"• Chat ID của bạn: <code>{sender_chat_id}</code>\n"
                        "• Lệnh nhanh:\n"
                        "  <code>/trend</code> — Quét &amp; gửi bài hot ngay\n"
                        "  Hoặc dán trực tiếp link Threads để dựng video + nhận caption TikTok!",
                    )
                    continue

                if not is_telegram_user_allowed(sender_chat_id, cfg):
                    print_substep(
                        f"[SECURITY] Chặn tin nhắn trái phép từ chat_id={sender_chat_id} (@{sender_user})",
                        style="yellow",
                    )
                    try:
                        client.send_message(
                            sender_chat_id,
                            "⛔ Bot này đang ở chế độ riêng tư. Bạn không có quyền điều khiển.",
                        )
                    except Exception:
                        pass
                    continue

                if text.startswith("/start") or text.startswith("/id") or text.startswith("/help"):
                    subs_list = [str(s).strip() for s in state.get("subscribers", []) if str(s).strip()]
                    if sender_chat_id not in subs_list:
                        subs_list.append(sender_chat_id)
                        state["subscribers"] = subs_list
                        _save_json_dict(state_file, state)
                    client.send_message(
                        sender_chat_id,
                        "✅ Đã đăng nhập &amp; kết nối Bot thành công!\n"
                        f"• Chat ID của bạn: <code>{sender_chat_id}</code>\n"
                        "• Lệnh nhanh theo chủ đề:\n"
                        "  <code>/trend</code> — Quét chủ đề mặc định\n"
                        "  <code>/trend tinhyeu</code> — Tình yêu &amp; First Date\n"
                        "  <code>/trend tamsu</code> — Tâm sự &amp; Chữa lành\n"
                        "  <code>/trend congso</code> — Đi làm &amp; Công sở\n"
                        "  <code>/trend taichinh</code> — Nhà trọ &amp; Tài chính\n"
                        "  <code>/trend genz</code> — Gen Z &amp; Hỏi đáp\n"
                        "  <code>/trend gocnhin</code> — Góc nhìn &amp; Tranh luận\n"
                        "  <code>/trend affiliate</code> — 🛒 Săn Đồ / Xin Link Affiliate\n"
                        "  <code>/trend từ khoá bất kỳ</code> — Tìm theo từ khoá riêng\n"
                        "• Hoặc dán trực tiếp link Threads để dựng video + nhận caption TikTok!",
                    )
                elif text.startswith("/trend") or text.startswith("/quet"):
                    req_topic, req_kws = parse_telegram_trend_query(
                        text,
                        default_topic=str(cfg.get("telegram_topic", "all")),
                    )
                    label_desc = (
                        f"từ khoá: {', '.join(req_kws)}"
                        if req_kws
                        else TREND_TOPICS.get(req_topic, TREND_TOPICS["all"])["label"]
                    )
                    client.send_message(
                        sender_chat_id,
                        f"🔎 Đang chạy Trend Agent quét [{html.escape(label_desc)}], đợi chút nhé...",
                    )
                    print_step(f"[Telegram] Đang quét Trend [{label_desc}] theo lệnh của {sender_chat_id}...")
                    update_state(active_job={"type": "research", "label": f"Quét Trend ({label_desc})", "started_at": int(time.time())})
                    try:
                        push_trends_to_telegram(
                            bot_token=str(cfg.get("telegram_bot_token", "")).strip(),
                            chat_id=sender_chat_id,
                            topic=req_topic,
                            limit=int(cfg.get("telegram_limit", 5)),
                            custom_keywords=req_kws,
                            exclusive_custom=bool(req_kws),
                            config_path=config_path,
                            pending_file=pending_file,
                            headless=headless,
                        )
                    except Exception as exc:
                        print_substep(f"❌ Quét trend lỗi: {exc}", style="red")
                        client.send_message(sender_chat_id, f"❌ Quét trend lỗi: {exc}")
                    finally:
                        update_state(active_job=None, last_finished_at=int(time.time()))
                elif "threads.com/" in text or "threads.net/" in text:
                    match = re.search(r"https?://\S+", text)
                    if match:
                        url = match.group(0)
                        client.send_message(sender_chat_id, f"🎬 Đang dựng video từ link:\n{url}")
                        print_step(f"[Telegram] Bắt đầu dựng video từ link: {url}")
                        update_state(active_job={"type": "render", "label": "Dựng video từ link Telegram", "url": url, "started_at": int(time.time())})
                        try:
                            threads_obj, mp4_path = (
                                render_fn(url)
                                if render_fn
                                else render_video_from_config(url, config_path=config_path, headless=headless)
                            )
                            caption = build_tiktok_caption(
                                threads_obj.get("thread_title", ""),
                                topic=str(cfg.get("telegram_topic", "all")),
                                author=threads_obj.get("thread_author", ""),
                                top_comments=[{"text": c.get("comment_body", "")} for c in threads_obj.get("comments", [])],
                            )
                            client.send_video(sender_chat_id, mp4_path, caption=caption)
                            thumb_path = mp4_path.with_name(f"{mp4_path.stem}_thumb.jpg")
                            if thumb_path.is_file():
                                aff_info = research_affiliate_products(
                                    threads_obj.get("thread_title", ""),
                                    threads_obj.get("comments", []),
                                )
                                thumb_cap = "🖼️ Ảnh bìa (Thumbnail 9:16) gợi ý khi đăng TikTok"
                                if aff_info.get("has_product"):
                                    thumb_cap += f"\n🛒 Từ khoá tìm giỏ TikTok Shop: <code>{html.escape(aff_info['primary_keyword'])}</code>"
                                client.send_photo(sender_chat_id, thumb_path, caption=thumb_cap)
                            print_substep(f"✅ Đã dựng & gửi video qua Telegram: {mp4_path.name}", style="bold green")
                        except Exception as exc:
                            print_substep(f"❌ Tạo video lỗi: {exc}", style="red")
                            client.send_message(sender_chat_id, f"❌ Tạo video lỗi: {exc}")
                        finally:
                            update_state(active_job=None, last_finished_at=int(time.time()))
                continue

            # 2. Inline button callbacks (make:<post_id>, skip:<post_id>)
            cb = upd.get("callback_query")
            if cb:
                cb_id = str(cb["id"])
                cb_data = str(cb.get("data") or "")
                cb_msg = cb.get("message") or {}
                cb_chat_id = str((cb_msg.get("chat") or {}).get("id") or "")
                cb_from_id = str((cb.get("from") or {}).get("id") or "")
                cb_msg_id = cb_msg.get("message_id")

                if not is_telegram_user_allowed(cb_chat_id, cfg, actor_id=cb_from_id or None):
                    print_substep(
                        f"[SECURITY] Chặn callback trái phép từ chat_id={cb_chat_id}, user_id={cb_from_id}",
                        style="yellow",
                    )
                    try:
                        client.answer_callback_query(
                            cb_id,
                            "⛔ Bạn không có quyền điều khiển bot này.",
                            show_alert=True,
                        )
                    except Exception:
                        pass
                    continue

                if cb_data.startswith("skip:"):
                    client.answer_callback_query(cb_id, "⏭️ Đã bỏ qua bài này.")
                    if cb_msg_id:
                        try:
                            client.edit_reply_markup(
                                cb_chat_id,
                                int(cb_msg_id),
                                {"inline_keyboard": [[{"text": "⏭️ Đã bỏ qua", "callback_data": "noop"}]]},
                            )
                        except Exception:
                            pass
                    continue

                if cb_data.startswith("make:"):
                    pid = cb_data.split(":", 1)[1].strip()
                    pending = _load_json_dict(pending_file)
                    item = pending.get(pid)
                    if not item or not item.get("url"):
                        client.answer_callback_query(cb_id, "Không tìm thấy dữ liệu bài viết (hãy /trend lại).", show_alert=True)
                        continue

                    client.answer_callback_query(cb_id, f"⏳ Đang dựng video bài của @{item.get('author', '')}...")
                    if cb_msg_id:
                        try:
                            client.edit_reply_markup(
                                cb_chat_id,
                                int(cb_msg_id),
                                {"inline_keyboard": [[{"text": "⏳ Đang dựng video...", "callback_data": "noop"}]]},
                            )
                        except Exception:
                            pass

                    author_tag = item.get("author") or pid
                    print_step(f"[Telegram] Đang dựng video bài @{author_tag}: {item['url']}")
                    update_state(
                        active_job={
                            "type": "render",
                            "label": f"Dựng video @{author_tag}",
                            "post_id": pid,
                            "url": item["url"],
                            "started_at": int(time.time()),
                        }
                    )
                    try:
                        threads_obj, mp4_path = (
                            render_fn(item["url"])
                            if render_fn
                            else render_video_from_config(
                                item["url"],
                                config_path=config_path,
                                headless=headless,
                                topic=str(item.get("topic") or cfg.get("telegram_topic") or ""),
                            )
                        )
                        caption = build_tiktok_caption(
                            title=threads_obj.get("thread_title") or item.get("text", ""),
                            topic=str(item.get("topic") or cfg.get("telegram_topic", "all")),
                            author=threads_obj.get("thread_author") or item.get("author", ""),
                            top_comments=item.get("top_comments"),
                        )
                        client.send_video(cb_chat_id, mp4_path, caption=caption)
                        thumb_path = mp4_path.with_name(f"{mp4_path.stem}_thumb.jpg")
                        if thumb_path.is_file():
                            aff_info = item.get("affiliate_research") or research_affiliate_products(
                                threads_obj.get("thread_title", ""),
                                threads_obj.get("comments", []),
                            )
                            thumb_cap = "🖼️ Ảnh bìa (Thumbnail 9:16) gợi ý khi đăng TikTok"
                            if isinstance(aff_info, dict) and aff_info.get("primary_keyword"):
                                thumb_cap += f"\n🛒 Từ khoá tìm giỏ TikTok Shop: <code>{html.escape(str(aff_info['primary_keyword']))}</code>"
                            client.send_photo(cb_chat_id, thumb_path, caption=thumb_cap)
                        print_substep(f"✅ Đã dựng & gửi video @{author_tag} qua Telegram: {mp4_path.name}", style="bold green")
                        if cb_msg_id:
                            try:
                                client.edit_reply_markup(
                                    cb_chat_id,
                                    int(cb_msg_id),
                                    {
                                        "inline_keyboard": [
                                            [{"text": "✅ Đã dựng & gửi video", "url": item["url"]}]
                                        ]
                                    },
                                )
                            except Exception:
                                pass
                    except Exception as exc:
                        print_substep(f"❌ Lỗi dựng video @{author_tag}: {exc}", style="red")
                        client.send_message(cb_chat_id, f"❌ Lỗi dựng video @{author_tag}: {exc}")
                        if cb_msg_id:
                            try:
                                client.edit_reply_markup(
                                    cb_chat_id,
                                    int(cb_msg_id),
                                    {
                                        "inline_keyboard": [
                                            [{"text": "🔁 Thử tạo lại", "callback_data": f"make:{pid}"[:64]}]
                                        ]
                                    },
                                )
                            except Exception:
                                pass
                    finally:
                        update_state(active_job=None, last_finished_at=int(time.time()))
