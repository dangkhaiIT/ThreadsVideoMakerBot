from __future__ import annotations

import contextlib
import html
import json
import os
import re
import sys
import tempfile
import time
import urllib.parse
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

import requests

from threads.affiliate_agent import research_affiliate_products
from threads.bg_video_agent import hunt_background_videos
from threads.comment_copilot import (
    format_telegram_reply_suggestions,
    suggest_comment_replies,
    suggest_replies_from_screenshot,
)
from threads.discovery import DEFAULT_DONE_FILE, mark_thread_done
from threads.music_agent import classify_threads_mood, is_youtube_target
from threads.publish_tracker import (
    build_publish_report_keyboard,
    build_publish_report_summary,
    build_video_visual_card_keyboard,
    delete_rendered_video,
    extract_post_id_from_stem,
    filter_tracked_videos,
    find_video_by_id_or_stem,
    format_publish_report_telegram,
    format_video_visual_card_caption,
    list_tracked_videos,
    toggle_video_published,
)
from threads.scraper import extract_threads_post, parse_threads_url
from threads.story_sources import (
    REDDIT_STORY_PRESETS,
    build_story_threads_obj,
    detect_story_source_kind,
    research_reddit_stories,
)
from threads.trend_agent import (
    DEFAULT_TRENDS_FILE,
    TREND_TOPICS,
    research_threads_trends,
)
from threads.youtube_uploader import has_youtube_auth, upload_video_to_youtube
from utils.console import print_step, print_substep
from video_creation.threads_video import (
    generate_threads_tts,
    pick_rotating_bg_preset,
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
            file_logs = log_file.read_text(encoding="utf-8", errors="ignore").splitlines()[
                -max_lines:
            ]
        except Exception:
            file_logs = []

    return {
        "tg_external_active": tg_external_active,
        "tg_active_job": active_job,
        "tg_last_finished_at": last_finished_at,
        "tg_file_logs": file_logs,
    }


_GENERIC_BLOATED_HASHTAGS = frozenset(
    {
        "#xuhuong",
        "#viral",
        "#tiktok",
        "#tiktokvn",
        "#fyp",
        "#trending",
        "#foryou",
        "#foryoupage",
    }
)

_TOPIC_HASHTAGS: Dict[str, List[str]] = {
    "all": ["#threads", "#tamsu", "#chuyendoisong", "#nguoitre"],
    "tam_su": ["#tamsu", "#chualanh", "#overthinking", "#threads"],
    "tinh_yeu": ["#tinhyeu", "#firstdate", "#redflag", "#chuyentinhyeu", "#threads"],
    "cong_so": ["#dilam", "#congso", "#vanphong", "#chuyendilam", "#threads"],
    "tai_chinh": ["#taichinhcanhan", "#thuetro", "#tietkiem", "#nguoitre", "#threads"],
    "gen_z": ["#genz", "#sinhvien", "#doisonggenz", "#threads"],
    "goc_nhin": ["#gocnhin", "#quandiem", "#tranhluan", "#threads"],
    "affiliate": ["#review", "#gocsando", "#reviewdothat", "#threads", "#tiktokshop"],
}

CHANNEL_PRESETS: Dict[str, Dict[str, Any]] = {
    "tiktok": {
        "label": "📱 TikTok (@tiemnhameo.rcm)",
        "bg_video_preset": "auto-coloring",
        "bg_presets_pool": (
            "auto-cafe",
            "auto-coloring",
            "auto-nature",
            "auto-fruit",
            "auto-cooking",
            "auto-anime",
        ),
        "topics": ("affiliate", "gen_z", "goc_nhin"),
    },
    "youtube": {
        "label": "▶️ YouTube Shorts (@nhameochill)",
        "bg_video_preset": "auto-anime",
        "bg_presets_pool": ("auto-anime", "auto-nature", "auto-cafe"),
        "topics": ("tam_su", "tinh_yeu", "cong_so", "tai_chinh"),
    },
}


_SHOP_INTENT_RE = re.compile(
    r"(?i)\b(?:son\s+dưỡng|son\s+môi|skincare|serum|kem\s+dưỡng|kem\s+chống|phối\s+đồ|mặc\s+đồ|"
    r"ăn\s+mặc|tối\s+giản|outfit|áo\s+thun|áo\s+khoác|váy|xin\s+link|mua\s+ở\s+đâu|shopee|tiktok\s*shop|"
    r"rcm|recommend|máy\s+đọc\s+sách|kindle|tai\s+nghe|bàn\s+phím|đồ\s+gia\s+dụng)\b"
)


def infer_recommended_channel(
    topic: str = "all",
    title: str = "",
    top_comments: Optional[List[Dict[str, Any]]] = None,
    affiliate_research: Optional[Dict[str, Any]] = None,
    explicit_channel: str = "",
) -> tuple[str, str, str]:
    """Recommend whether a post best fits TikTok, YouTube Shorts, or both."""
    if explicit_channel in CHANNEL_PRESETS:
        label = CHANNEL_PRESETS[explicit_channel]["label"]
        reason = (
            "Đang tạo theo chế độ kênh TikTok (ưu tiên thảo luận / gắn giỏ Affiliate)."
            if explicit_channel == "tiktok"
            else "Đang tạo theo chế độ YouTube Shorts (tâm sự / kể chuyện kéo sub)."
        )
        return explicit_channel, label, reason

    title_lower = (title or "").lower()
    combined = (
        f"{title_lower} {' '.join((c.get('text') or '') for c in (top_comments or []))}".lower()
    )
    has_aff = bool(
        isinstance(affiliate_research, dict) and affiliate_research.get("primary_keyword")
    )
    if topic == "affiliate" or has_aff or _SHOP_INTENT_RE.search(title_lower):
        return (
            "tiktok",
            CHANNEL_PRESETS["tiktok"]["label"],
            "Có yếu tố sản phẩm/ăn mặc — hợp gắn giỏ Affiliate & kéo bình luận trên TikTok.",
        )

    yt_keywords = (
        "sa thải",
        "layoff",
        "thất nghiệp",
        "nhảy việc",
        "lương ",
        "chi tiêu",
        "tiết kiệm",
        "tiết",
        "thuê trọ",
        "tâm sự",
        "overthinking",
        "chia tay",
        "người yêu",
        "first date",
        "ở chung",
        "áp lực",
        "mệt mỏi",
        "toxic",
    )
    if (
        topic in ("tam_su", "tinh_yeu", "cong_so", "tai_chinh")
        or any(w in title_lower for w in yt_keywords)
        or any(
            w in combined
            for w in ("sa thải", "layoff", "overthinking", "tâm sự", "tiết kiệm", "chi tiêu")
        )
    ):
        return (
            "youtube",
            CHANNEL_PRESETS["youtube"]["label"],
            "Nội dung tâm sự/đời sống sâu — hợp kéo view giữ chân & tăng Sub trên YouTube Shorts (có thể đăng chéo TikTok bằng file sạch).",
        )

    return (
        "both",
        "📱▶️ Cả TikTok (@tiemnhameo.rcm) & YouTube Shorts (@nhameochill)",
        "Chủ đề đời sống trung tính — đăng chéo được cả 2 nền tảng (nhớ up file gốc sạch không dính logo).",
    )


def _trim_at_word_boundary(text: str, limit: int) -> str:
    clean = re.sub(r"\s+", " ", (text or "").strip())
    if len(clean) <= limit:
        return clean
    cut = clean[: max(10, limit - 1)]
    if " " in cut:
        cut = cut.rsplit(" ", 1)[0]
    return cut.rstrip(" ,.;:-") + "…"


def _build_youtube_shorts_title(
    clean_title: str,
    topic: str = "all",
    yt_tags: Optional[List[str]] = None,
) -> str:
    """Create a punchy YouTube Shorts title (<= 98 chars) including #shorts + 2 niche hashtags."""
    tag_list = [t for t in (yt_tags or ["#shorts"]) if t.startswith("#")][:3]
    if "#shorts" not in tag_list:
        tag_list.insert(0, "#shorts")
    suffix = " " + " ".join(tag_list[:3])
    max_body = max(30, 96 - len(suffix))
    if not clean_title:
        fallback_titles = {
            "tam_su": "Tâm sự đêm muộn: Đôi khi chỉ cần nhẹ lòng hơn",
            "tinh_yeu": "Chuyện tình cảm khi người lớn đối mặt với lựa chọn",
            "cong_so": "Chuyện đi làm: Chọn áp lực lương cao hay bình yên?",
            "tai_chinh": "Bài toán chi tiêu & tiết kiệm của người trẻ hiện nay",
            "affiliate": "Món đồ được hỏi nhiều nhất dạo gần đây",
        }
        return (
            _trim_at_word_boundary(
                fallback_titles.get(topic, "Câu chuyện khiến nhiều người suy ngẫm"), max_body
            )
            + suffix
        )

    # Prefer the first sentence if it is meaningful and hooks well
    first_clause = re.split(r"(?<=[.?!…])\s+|\n+", clean_title, maxsplit=1)[0].strip()
    candidate = first_clause if len(first_clause) >= 18 else clean_title
    short_body = _trim_at_word_boundary(candidate, max_body)
    return f"{short_body}{suffix}"


def _match_theme_for_pinned_comment(
    text: str,
    topic: str,
    kw: str,
) -> Optional[str]:
    if any(w in text for w in ("phối đồ", "ăn mặc", "tối giản", "mặc đồ", "outfit")):
        return (
            "Mấy bà thuộc team mặc tối giản mỗi ngày hay thích phối nhiều lớp cầu kỳ? "
            "Comment gu của mấy bà bên dưới cho mình biết nha 🐾👇"
        )
    if kw or topic == "affiliate" or _SHOP_INTENT_RE.search(text):
        if kw:
            return (
                f"Món {kw} này nhiều bà hỏi lắm nè ✨ Ai dùng qua rồi cho mình xin thêm "
                "cảm nhận thật bên dưới để mọi người cùng tham khảo nha 👇"
            )
        return (
            "Mấy bà đang ưng loại nào nhất hoặc từng mua món này rồi có thấy đáng tiền không? "
            "Comment chia sẻ bên dưới cho mình với nha 🐾👇"
        )
    if any(
        w in text
        for w in ("sa thải", "layoff", "thất nghiệp", "chuyển nghề", "đầu bếp", "nghỉ việc")
    ):
        return (
            "Đôi khi thu nhập ít hơn chút mà tinh thần thoải mái, tối về ngủ ngon còn quý hơn nhiều mọi người nhỉ 🥺 "
            "Nếu ở trong hoàn cảnh này, bạn chọn tiếp tục gồng hay dám bắt đầu lại? 👇"
        )
    if topic == "tai_chinh" or any(
        w in text
        for w in ("chi tiêu", "tiết kiệm", "tài chính", "thuê trọ", "mua nhà", "15tr", "ko tiết")
    ):
        return (
            "Tầm thu nhập này chia khoản sao cho vừa đủ sống vừa có dư đúng là bài toán khó thật 💸 "
            "Mọi người mỗi tháng để dành được tầm bao nhiêu % lương? Chia sẻ bí quyết bên dưới với 👇"
        )
    if topic == "tinh_yeu" or any(
        w in text for w in ("ở chung", "first date", "chia tay", "crush", "người yêu", "hẹn hò")
    ):
        return (
            "Trong chuyện tình cảm đúng là lúc sống chung hay va chạm thực tế mới hiểu nhau rõ nhất mọi người nhỉ 💔 "
            "Bạn nào từng trải qua cảm giác giống vậy chưa, kể mình nghe với 👇"
        )
    if topic == "tam_su" or any(
        w in text
        for w in ("áp lực", "mệt mỏi", "toxic", "overthinking", "ovtk", "khóc", "cô đơn", "tâm sự")
    ):
        return (
            "Ai đang trải qua giai đoạn nặng lòng như vậy thì cho phép bản thân thở một nhịp nhé 🌙 "
            "Nếu bạn cũng đang hơi quá tải, để lại bình luận tâm sự cho nhẹ lòng hơn nha 👇"
        )
    if topic == "cong_so" or any(
        w in text for w in ("đi làm", "sếp", "đồng nghiệp", "công ty", "văn phòng", "lương")
    ):
        return (
            "Đi làm gặp tình huống này chắc nhiều người đồng cảm lắm... "
            "Mọi người thường chọn nhịn cho êm chuyện hay nói thẳng một lần luôn? 👇"
        )
    return None


def build_pinned_comment(
    title: str,
    topic: str = "all",
    top_comments: Optional[List[Dict[str, Any]]] = None,
    affiliate_research: Optional[Dict[str, Any]] = None,
) -> str:
    """Generate an engaging discussion-starter pinned comment for YouTube Shorts & TikTok."""
    title_lower = (title or "").lower()
    combined = (
        f"{title_lower} {' '.join((c.get('text') or '') for c in (top_comments or []))}".lower()
    )
    kw = (
        str(affiliate_research.get("primary_keyword") or "").strip()
        if isinstance(affiliate_research, dict)
        else ""
    )

    matched = _match_theme_for_pinned_comment(title_lower, topic=topic, kw=kw)
    if not matched:
        matched = _match_theme_for_pinned_comment(combined, topic=topic, kw=kw)
    if matched:
        return matched
    return (
        "Đọc xong câu chuyện này mỗi người một góc nhìn khác nhau thật 👀 "
        "Còn bạn thì sao, bạn thấy hướng xử lý thế nào là ổn nhất? Comment cho mình biết nha 🐾👇"
    )


def infer_post_topic(
    title: str,
    top_comments: Optional[List[Dict[str, Any]]] = None,
    affiliate_research: Optional[Dict[str, Any]] = None,
    fallback_topic: str = "all",
    allow_affiliate: bool = False,
) -> str:
    """Infer specific Vietnamese niche topic when caller passed 'all' or empty."""
    if fallback_topic and fallback_topic != "all" and fallback_topic in TREND_TOPICS:
        if fallback_topic != "affiliate" or allow_affiliate:
            return fallback_topic
    title_l = (title or "").lower()
    combined = f"{title_l} {' '.join((c.get('text') or '') for c in (top_comments or []))}".lower()
    if allow_affiliate and (
        (isinstance(affiliate_research, dict) and affiliate_research.get("primary_keyword"))
        or _SHOP_INTENT_RE.search(title_l)
    ):
        return "affiliate"
    if any(
        w in title_l
        for w in ("chi tiêu", "tiết kiệm", "tài chính", "thuê trọ", "mua nhà", "15tr", "ko tiết")
    ):
        return "tai_chinh"
    if any(
        w in title_l
        for w in (
            "sa thải",
            "layoff",
            "thất nghiệp",
            "chuyển nghề",
            "đầu bếp",
            "nghỉ việc",
            "đi làm",
            "sếp",
            "đồng nghiệp",
            "công ty",
        )
    ):
        return "cong_so"
    if any(
        w in title_l
        for w in (
            "ở chung",
            "first date",
            "chia tay",
            "crush",
            "người yêu",
            "hẹn hò",
            "red flag",
            "bồ ",
            "bạn trai",
            "bạn gái",
            "vợ ",
            "chồng ",
        )
    ):
        return "tinh_yeu"
    if any(
        w in title_l
        for w in (
            "áp lực",
            "mệt mỏi",
            "toxic",
            "overthinking",
            "ovtk",
            "khóc",
            "cô đơn",
            "tâm sự",
            "bệnh viện",
            "sức khỏe",
            "gia đình",
        )
    ):
        return "tam_su"
    if any(w in combined for w in ("chi tiêu", "tiết kiệm", "thuê trọ")):
        return "tai_chinh"
    if any(w in combined for w in ("sa thải", "layoff", "công ty")):
        return "cong_so"
    if any(w in combined for w in ("chia tay", "first date", "người yêu")):
        return "tinh_yeu"
    if any(w in combined for w in ("overthinking", "tâm sự", "áp lực")):
        return "tam_su"
    return fallback_topic if fallback_topic in TREND_TOPICS else "all"


def _build_niche_hashtags(
    effective_topic: str,
    title_lower: str,
    combined_lower: str,
    aff: Optional[Dict[str, Any]] = None,
) -> Tuple[List[str], List[str], str]:
    """Return `(tiktok_hashtags, youtube_hashtags, youtube_tags_csv)` tuned for discovery/virality."""
    base_tt: List[str] = []
    base_yt: List[str] = ["#shorts"]
    kw_tags: List[str] = []

    def _add(tt: str = "", yt: str = "", kw: str = "") -> None:
        if tt and tt not in base_tt:
            base_tt.append(tt)
        if yt and yt not in base_yt:
            base_yt.append(yt)
        if kw and kw not in kw_tags:
            kw_tags.append(kw)

    # Fine-grained sub-niche viral tags first (specific financial/layoff rules before generic 'đi làm')
    sub_rules = [
        (
            ("sa thải", "layoff", "thất nghiệp", "chuyển nghề", "đầu bếp"),
            ("#chuyennghe", "#chuyendilam", "#sathai"),
            ("chuyện đi làm", "chuyển nghề", "sa thải"),
        ),
        (
            ("chi tiêu", "tiết kiệm", "tài chính", "15tr", "ko tiết"),
            ("#taichinhcanhan", "#quanlychitieu", "#tietkiem"),
            ("tài chính cá nhân", "quản lý chi tiêu", "tiết kiệm"),
        ),
        (
            ("thuê trọ", "mua nhà", "ở ghép"),
            ("#thuetro", "#sinhvien", "#songmotminh"),
            ("thuê trọ", "tài chính người trẻ"),
        ),
        (
            ("đi làm", "sếp", "đồng nghiệp", "công ty", "văn phòng", "nhảy việc", "lương"),
            ("#dilam", "#congso", "#vanphong"),
            ("công sở", "đi làm", "nhảy việc"),
        ),
        (
            ("ở chung", "chia tay", "hết hợp đồng"),
            ("#chuyentinhyeu", "#tinhyeu", "#yeu"),
            ("chuyện tình yêu", "chia tay"),
        ),
        (
            ("first date", "crush", "hẹn hò", "red flag", "người yêu"),
            ("#tinhyeu", "#firstdate", "#henho"),
            ("tình yêu", "hẹn hò", "first date"),
        ),
        (
            ("áp lực", "overthinking", "ovtk", "mệt mỏi", "khóc", "chữa lành", "toxic"),
            ("#chualanh", "#overthinking", "#tamsu"),
            ("tâm sự", "chữa lành", "overthinking"),
        ),
        (
            ("phối đồ", "ăn mặc", "tối giản", "mặc đồ", "outfit", "áo ", "váy "),
            ("#phoido", "#thoitrang", "#macdep"),
            ("phối đồ", "thời trang", "mặc đẹp"),
        ),
        (
            ("son ", "dưỡng", "skincare", "serum", "kem "),
            ("#skincare", "#lamdep", "#reviewmypham"),
            ("skincare", "review mỹ phẩm", "làm đẹp"),
        ),
        (
            ("máy đọc sách", "kindle", "tai nghe", "bàn phím", "gia dụng"),
            ("#reviewcongnghe", "#maydocsach", "#gocsando"),
            ("review sản phẩm", "đồ hay ho"),
        ),
        (
            ("matcha", "cà phê", "cafe", "trà sữa", "bình giữ nhiệt"),
            ("#matcha", "#phache", "#tiemnhameo", "#gocsando"),
            ("matcha tại nhà", "pha chế", "đồ uống"),
        ),
    ]
    for words, tags_tuple, kws_tuple in sub_rules:
        if any(w in title_lower for w in words):
            for tg in tags_tuple:
                _add(tt=tg, yt=tg)
            for k in kws_tuple:
                _add(kw=k)

    # Fallback / topic-level niche tags (never generic #xuhuong/#viral/#tiktok/#fyp)
    for tg in _TOPIC_HASHTAGS.get(effective_topic, _TOPIC_HASHTAGS["all"]):
        if tg.lower() not in _GENERIC_BLOATED_HASHTAGS:
            _add(tt=tg, yt=tg if tg not in ("#tiktokshop",) else "")

    # Product keyword tag if detected
    if isinstance(aff, dict) and aff.get("primary_keyword"):
        raw_kw = str(aff["primary_keyword"]).strip()
        _add(kw=raw_kw)

    # Always append niche community anchor without polluting reach tags
    _add(tt="#threads", yt="#threads", kw="threads việt nam")
    if effective_topic == "affiliate":
        _add(tt="#gocsando", kw="góc săn đồ")
        _add(tt="#tiktokshop")
    else:
        _add(tt="#chuyendoisong", yt="#tamsuthreads", kw="tâm sự threads")

    # Add sub-niche secondary check from comments if still sparse
    if len(base_tt) < 5:
        for words, tags_tuple, kws_tuple in sub_rules:
            if any(w in combined_lower for w in words):
                for tg in tags_tuple:
                    _add(tt=tg, yt=tg)
                for k in kws_tuple:
                    _add(kw=k)
                break

    final_tt = [
        t
        for t in base_tt
        if t.lower() not in _GENERIC_BLOATED_HASHTAGS
        and "__" not in t
        and "--" not in t
        and len(t) <= 28
    ][:5]
    clean_yt = [t for t in base_yt if "__" not in t and "--" not in t and len(t) <= 28][:5]
    return final_tt, clean_yt, ", ".join(kw_tags[:8])


def build_social_post_kit(
    title: str,
    topic: str = "all",
    author: str = "",
    top_comments: Optional[List[Dict[str, Any]]] = None,
    affiliate_research: Optional[Dict[str, Any]] = None,
    explicit_channel: str = "",
    is_ad_video: bool = False,
) -> Dict[str, Any]:
    """Build channel routing, TikTok/FB captions, YouTube Shorts title/description, niche hashtags, and pinned comment."""
    raw_title = re.sub(r"\s+", " ", (title or "").strip())
    if "__" in raw_title or ("-" in raw_title and " " not in raw_title):
        raw_title = "Tâm sự trên Threads"
    clean_title = raw_title
    title_lower = clean_title.lower()
    combined = (
        f"{title_lower} {' '.join((c.get('text') or '') for c in (top_comments or []))}".lower()
    )
    short_hook = _trim_at_word_boundary(clean_title, 130)

    aff = (
        affiliate_research
        if is_ad_video and isinstance(affiliate_research, dict)
        else (research_affiliate_products(clean_title, top_comments or []) if is_ad_video else None)
    )
    if isinstance(aff, dict) and not aff.get("has_product") and topic != "affiliate":
        aff = None

    effective_topic = infer_post_topic(
        clean_title,
        top_comments=top_comments,
        affiliate_research=aff,
        fallback_topic=topic,
        allow_affiliate=bool(is_ad_video),
    )

    channel, channel_label, channel_reason = infer_recommended_channel(
        topic=effective_topic,
        title=clean_title,
        top_comments=top_comments,
        affiliate_research=aff,
        explicit_channel=explicit_channel,
    )

    tt_tags, yt_tags, yt_tags_csv = _build_niche_hashtags(
        effective_topic=effective_topic,
        title_lower=title_lower,
        combined_lower=combined,
        aff=aff,
    )

    cta_by_topic = {
        "affiliate": "🛒 Mấy bà hay hỏi món này nè 👇 Ghé giỏ hàng góc trái xem chi tiết nha ✨",
        "cong_so": "💼 Chọn áp lực lương cao hay bình yên sống khoẻ? Chia sẻ góc nhìn của bạn bên dưới nhé!",
        "tai_chinh": "💸 Chia khoản kiểu này mọi người thấy ổn không? Để lại kinh nghiệm chi tiêu bên dưới nhé!",
        "tinh_yeu": "💔 Gặp chuyện này bạn xử lý thế nào? Comment tâm sự cùng mình bên dưới nhé!",
        "tam_su": "🌙 Ai đang trải qua cảm giác tương tự cứ bình luận cho nhẹ lòng nhé!",
    }
    tt_cta = cta_by_topic.get(
        effective_topic, "💬 Bạn nghĩ sao về câu chuyện này? Để lại bình luận bên dưới nhé!"
    )

    tt_lines = [
        (
            f"🛍️ {short_hook}"
            if effective_topic == "affiliate" and short_hook
            else (f"🎙️ {short_hook}" if short_hook else "🎙️ Tâm sự trên Threads")
        ),
    ]
    if author and effective_topic != "affiliate":
        tt_lines.append("Nguồn: Tổng hợp tâm sự trên Threads")
    tt_lines.append(tt_cta)
    tt_lines.append("")
    tt_lines.append(" ".join(tt_tags))

    fb_tags: List[str] = [
        t for t in tt_tags if not t.lower().startswith("#tiktok") and t.lower() not in ("#fyp",)
    ]
    for fb_default in ("#reelsfb", "#tiemnhameo"):
        if fb_default not in [x.lower() for x in fb_tags] and len(fb_tags) < 5:
            fb_tags.append(fb_default)
    fb_cta = (
        "🛒 Link sản phẩm mình để dưới bình luận ghim nha 👇✨"
        if effective_topic == "affiliate"
        else tt_cta
    )
    fb_lines = [
        (
            f"🛍️ {short_hook}"
            if effective_topic == "affiliate" and short_hook
            else (f"🎙️ {short_hook}" if short_hook else "🎙️ Tâm sự trên Threads")
        ),
    ]
    if author and effective_topic != "affiliate":
        fb_lines.append("Nguồn: Tổng hợp tâm sự trên Threads")
    fb_lines.append(fb_cta)
    fb_lines.append("")
    fb_lines.append(" ".join(fb_tags))

    yt_title = _build_youtube_shorts_title(clean_title, topic=effective_topic, yt_tags=yt_tags)
    yt_hook = (
        _trim_at_word_boundary(clean_title, 180) or "Câu chuyện thực tế được chia sẻ trên Threads."
    )
    yt_description = f"{yt_hook}\n\n" f"{tt_cta}\n\n" + " ".join(yt_tags)
    pinned_comment = build_pinned_comment(
        title=clean_title,
        topic=effective_topic,
        top_comments=top_comments,
        affiliate_research=aff,
    )

    return {
        "topic": effective_topic,
        "recommended_channel": channel,
        "recommended_label": channel_label,
        "recommended_reason": channel_reason,
        "tiktok_caption": "\n".join(tt_lines),
        "tiktok_hashtags": " ".join(tt_tags),
        "facebook_caption": "\n".join(fb_lines),
        "facebook_hashtags": fb_tags,
        "youtube_title": yt_title,
        "youtube_description": yt_description,
        "youtube_hashtags": " ".join(yt_tags),
        "youtube_tags_csv": yt_tags_csv,
        "pinned_comment": pinned_comment,
        "hashtags": tt_tags,
        "affiliate": aff,
    }


def build_tiktok_caption(
    title: str,
    topic: str = "all",
    author: str = "",
    top_comments: Optional[List[Dict[str, Any]]] = None,
    affiliate_research: Optional[Dict[str, Any]] = None,
    explicit_channel: str = "",
) -> str:
    """Generate a concise Telegram video caption (<=1024 chars) with channel & copy cues."""
    kit = build_social_post_kit(
        title=title,
        topic=topic,
        author=author,
        top_comments=top_comments,
        affiliate_research=affiliate_research,
        explicit_channel=explicit_channel,
    )
    lines = [
        f"🎯 <b>Kênh hợp nhất:</b> {html.escape(kit['recommended_label'])}",
        f"<i>{html.escape(kit['recommended_reason'])}</i>",
        "",
        html.escape(kit["tiktok_caption"]),
    ]
    aff = kit.get("affiliate")
    if isinstance(aff, dict) and aff.get("primary_keyword"):
        kw_esc = html.escape(str(aff["primary_keyword"]))
        sum_esc = html.escape(str(aff.get("summary") or kw_esc))
        lines.append("")
        lines.append(f"🛒 <b>Gợi ý gắn Affiliate:</b> {sum_esc}")
        lines.append(f"• Từ khoá tìm giỏ TikTok Shop: <code>{kw_esc}</code>")
        if aff.get("shopee_url"):
            lines.append(
                f"• <a href=\"{html.escape(aff['shopee_url'])}\">Xem mẫu giá trên Shopee</a>"
            )
    return "\n".join(lines)


def build_telegram_post_kit_message(
    title: str,
    topic: str = "all",
    author: str = "",
    top_comments: Optional[List[Dict[str, Any]]] = None,
    affiliate_research: Optional[Dict[str, Any]] = None,
    explicit_channel: str = "",
    yt_upload_result: Optional[Dict[str, Any]] = None,
    thread_url: str = "",
) -> str:
    """Format a tap-to-copy Telegram HTML message with YouTube title/desc, TikTok caption, and pinned comment."""
    kit = build_social_post_kit(
        title=title,
        topic=topic,
        author=author,
        top_comments=top_comments,
        affiliate_research=affiliate_research,
        explicit_channel=explicit_channel,
    )
    lines = [
        f"📋 <b>BỘ COPY ĐĂNG BÀI</b> • {html.escape(kit['recommended_label'])}",
    ]
    clean_url = (thread_url or "").strip()
    if clean_url:
        lines.append(
            f'🔗 <b>Link Threads gốc:</b> <a href="{html.escape(clean_url)}">{html.escape(clean_url)}</a>'
        )
    lines.extend(
        [
            "",
            "▶️ <b>Tiêu đề YouTube Shorts:</b>",
            f"<blockquote>{html.escape(kit['youtube_title'])}</blockquote>",
            "",
            "📝 <b>Mô tả YouTube Shorts:</b>",
            f"<blockquote>{html.escape(kit['youtube_description'])}</blockquote>",
            "",
            "🏷️ <b>Hashtag YouTube:</b>",
            f"<code>{html.escape(kit['youtube_hashtags'])}</code>",
            "",
            "🎵 <b>Caption TikTok:</b>",
            f"<blockquote>{html.escape(kit['tiktok_caption'])}</blockquote>",
            "",
            "🏷️ <b>Hashtag TikTok:</b>",
            f"<code>{html.escape(kit['tiktok_hashtags'])}</code>",
            "",
            "📌 <b>Bình luận ghim (dùng cho cả YouTube &amp; TikTok):</b>",
            f"<blockquote>{html.escape(kit['pinned_comment'])}</blockquote>",
        ]
    )
    if isinstance(yt_upload_result, dict):
        if yt_upload_result.get("video_id"):
            pub_info = (
                yt_upload_result.get("publish_at")
                or yt_upload_result.get("privacy_status")
                or "private"
            )
            lines.append("")
            lines.append(
                f"▶️ <b>Đã tự đẩy lên YouTube Studio</b> (<code>{html.escape(str(pub_info))}</code>)"
            )
            if yt_upload_result.get("thumbnail_uploaded"):
                lines.append("• 🖼️ Đã tự gắn ảnh bìa Thumbnail")
            if yt_upload_result.get("studio_url"):
                lines.append(
                    f"• <a href=\"{html.escape(str(yt_upload_result['studio_url']))}\">Mở chỉnh sửa / Lên lịch trong Studio</a>"
                )
            if yt_upload_result.get("note"):
                lines.append(f"<i>{html.escape(str(yt_upload_result['note']))}</i>")
        elif yt_upload_result.get("error"):
            lines.append("")
            lines.append(
                f"⚠️ <b>Tự upload YouTube lỗi:</b> {html.escape(str(yt_upload_result['error']))}"
            )
    try:
        from utils.vi_text import consume_last_ai_error

        ai_err = consume_last_ai_error()
        if ai_err:
            lines.append("")
            if "429" in ai_err or "quota" in ai_err.lower():
                lines.append(
                    "⚠️ <b>Cảnh báo Gemini AI:</b> Chạm giới hạn lượt gọi (<code>429</code>), video này tạm dùng từ điển dự phòng để đọc."
                )
            else:
                lines.append(
                    f"⚠️ <b>Cảnh báo Gemini AI:</b> <code>{html.escape(ai_err[:120])}</code>"
                )
    except Exception:
        pass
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

    def download_file_bytes(self, file_id: str) -> tuple[bytes, str]:
        """Download a Telegram file by file_id and return `(bytes, mime_type)`."""
        info = self._post("getFile", data={"file_id": str(file_id)})
        file_path = str((info or {}).get("file_path") or "").strip()
        if not file_path:
            raise RuntimeError("Telegram không trả về file_path cho ảnh này.")
        dl_url = f"https://api.telegram.org/file/bot{self.bot_token}/{file_path}"
        resp = requests.get(dl_url, timeout=self.timeout)
        resp.raise_for_status()
        ext = Path(file_path).suffix.lower()
        mime = "image/png" if ext == ".png" else ("image/webp" if ext == ".webp" else "image/jpeg")
        return resp.content, mime

    def get_updates(
        self, offset: Optional[int] = None, long_poll_timeout: int = 25
    ) -> List[Dict[str, Any]]:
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

    def answer_callback_query(
        self, callback_query_id: str, text: str = "", show_alert: bool = False
    ) -> Any:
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
        parse_mode: Optional[str] = "HTML",
    ) -> Dict[str, Any]:
        send_path = video_path
        tmp_compressed: Optional[Path] = None
        size_mb = video_path.stat().st_size / (1024 * 1024)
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

            if size_mb > 48.5:
                ffmpeg_bin = shutil.which("ffmpeg")
                if not ffmpeg_bin:
                    raise RuntimeError(
                        f"Video {video_path.name} nặng {size_mb:.1f} MB (>50 MB Telegram) và thiếu ffmpeg."
                    )
                dur_sec = max(10.0, float(vid_dur or 90))
                target_v_kbps = max(1200, int((43.0 * 8192.0) / dur_sec) - 128)
                fd, tmp_name = tempfile.mkstemp(prefix=".tg_", suffix=".mp4")
                os.close(fd)
                tmp_compressed = Path(tmp_name)
                print_substep(
                    f"📦 Video {video_path.name} nặng {size_mb:.1f} MB -> đang nén gọn <45 MB gửi Telegram...",
                    style="yellow",
                )
                comp_res = subprocess.run(
                    [
                        ffmpeg_bin,
                        "-y",
                        "-i",
                        str(video_path),
                        "-c:v",
                        "libx264",
                        "-preset",
                        "fast",
                        "-crf",
                        "24",
                        "-maxrate",
                        f"{target_v_kbps}k",
                        "-bufsize",
                        f"{target_v_kbps * 2}k",
                        "-pix_fmt",
                        "yuv420p",
                        "-c:a",
                        "aac",
                        "-b:a",
                        "128k",
                        "-movflags",
                        "+faststart",
                        str(tmp_compressed),
                    ],
                    capture_output=True,
                    text=True,
                )
                if (
                    comp_res.returncode == 0
                    and tmp_compressed.is_file()
                    and (tmp_compressed.stat().st_size / (1024 * 1024)) <= 49.5
                ):
                    send_path = tmp_compressed
                else:
                    raise RuntimeError(
                        f"Video {video_path.name} nặng {size_mb:.1f} MB (vượt mức 50 MB Telegram)."
                    )
        except Exception as exc:
            if tmp_compressed:
                tmp_compressed.unlink(missing_ok=True)
            if size_mb > 48.5:
                raise RuntimeError(str(exc)) from exc

        payload: Dict[str, Any] = {
            "chat_id": str(chat_id),
            "caption": caption[:1024],
            "supports_streaming": "true" if supports_streaming else "false",
            "width": str(vid_w),
            "height": str(vid_h),
        }
        if parse_mode:
            payload["parse_mode"] = parse_mode
        if vid_dur > 0:
            payload["duration"] = str(vid_dur)

        try:
            try:
                with send_path.open("rb") as fh:
                    return self._post(
                        "sendVideo",
                        data=payload,
                        files={"video": (video_path.name, fh, "video/mp4")},
                    )
            except Exception:
                if not parse_mode:
                    raise
                payload.pop("parse_mode", None)
                payload["caption"] = re.sub(r"<[^>]+>", "", caption)[:1024]
                with send_path.open("rb") as fh:
                    return self._post(
                        "sendVideo",
                        data=payload,
                        files={"video": (video_path.name, fh, "video/mp4")},
                    )
        finally:
            if tmp_compressed is not None:
                tmp_compressed.unlink(missing_ok=True)

    def send_photo(
        self,
        chat_id: str | int,
        photo_path: Path,
        caption: str = "",
        reply_markup: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        data: Dict[str, Any] = {
            "chat_id": str(chat_id),
            "caption": caption[:1024],
            "parse_mode": "HTML",
        }
        if reply_markup is not None:
            data["reply_markup"] = json.dumps(reply_markup, ensure_ascii=False)
        with photo_path.open("rb") as fh:
            return self._post(
                "sendPhoto",
                data=data,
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
    ]
    item_url = str(item.get("url") or "").strip()
    if item_url:
        lines.append(
            f'🔗 <b>Link Threads:</b> <a href="{html.escape(item_url)}">{html.escape(item_url)}</a>'
        )
    c_tags = item.get("channel_tags")
    if isinstance(c_tags, dict) and c_tags.get("category_label"):
        cat_lbl = html.escape(str(c_tags["category_label"]))
        fit_lbl = html.escape(str(c_tags.get("affiliate_fit") or ""))
        tags_str = " ".join(str(t) for t in (c_tags.get("recommended_tags") or []))
        lines.append(f"🏷️ <b>Phân loại:</b> {cat_lbl}" + (f" • {fit_lbl}" if fit_lbl else ""))
        if tags_str:
            lines.append(f"<code>{html.escape(tags_str)}</code>")
    lines.extend(
        [
            "",
            body,
        ]
    )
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
            lines.append(
                f"• <a href=\"{html.escape(aff['shopee_url'])}\">Xem mẫu giá trên Shopee</a>"
            )
    return "\n".join(lines)


def send_report_to_telegram(
    bot_token: str,
    chat_id: str,
    report: Dict[str, Any],
    pending_file: Path = DEFAULT_PENDING_FILE,
    min_likes: int = 40,
    min_replies: int = 8,
    channel_target: str = "",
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
    ch_info = CHANNEL_PRESETS.get(channel_target)
    header = (
        f"🤖 <b>Trend Agent • {html.escape(ch_info['label'])} • {topic_label}</b>"
        if ch_info
        else f"🤖 <b>Trend Agent • {topic_label}</b>"
    )
    summary_lines = [
        header,
        f"Đã quét {report.get('total_scanned', 0)} bài Việt Nam, chọn <b>{len(items)} bài hay nhất</b>:",
    ]
    if hot_terms:
        summary_lines.append("🏷️ Từ khoá nổi: " + ", ".join(html.escape(t) for t in hot_terms[:6]))
    summary_lines.append(
        "👇 Bấm <b>🎬 Tạo Video</b> dưới bài bạn thích để dựng &amp; nhận video + bộ copy TikTok / YouTube + Bình luận ghim:"
    )
    client.send_message(chat_id, "\n".join(summary_lines))

    pending = _load_json_dict(pending_file)
    for idx, item in enumerate(items, 1):
        pid = str(item["post_id"])
        pending[pid] = {**item, "topic": topic, "channel_target": channel_target}
        keyboard = {
            "inline_keyboard": [
                [
                    {"text": "🎬 Tạo Video & Gửi về đây", "callback_data": f"make:{pid}"[:64]},
                    {"text": "📢 Làm Video Q/C", "callback_data": f"qc:{pid}"[:64]},
                ],
                [
                    {"text": "🔗 Mở bài trên Threads", "url": item["url"]},
                    {"text": "⏭️ Bỏ qua", "callback_data": f"skip:{pid}"[:64]},
                ],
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
    arg = re.sub(
        r"^/(?:trend|quet|tiktok|tt|ytb|youtube|shorts)(?:@\S+)?",
        "",
        (raw_text or "").strip(),
        flags=re.IGNORECASE,
    ).strip()
    if not arg:
        return (default_topic if default_topic in TREND_TOPICS else "all"), None
    compact = re.sub(r"[\s_\-]+", "", arg.lower())
    if compact in _TG_TOPIC_ALIASES:
        return _TG_TOPIC_ALIASES[compact], None
    if arg.lower() in _TG_TOPIC_ALIASES:
        return _TG_TOPIC_ALIASES[arg.lower()], None
    kws = [part.strip() for part in arg.split(",") if part.strip()]
    return (default_topic if default_topic in TREND_TOPICS else "all"), (kws or [arg])


def parse_channel_command(raw_text: str) -> tuple[str, str, Optional[List[str]]]:
    """Parse `/tiktok [topic_or_kw]` or `/ytb [topic_or_kw]` into `(channel_target, topic, custom_kws)`."""
    stripped = (raw_text or "").strip()
    cmd = stripped.split(maxsplit=1)[0].split("@", 1)[0].lower()
    if cmd in ("/tiktok", "/tt"):
        topic, kws = parse_telegram_trend_query(stripped, default_topic="affiliate")
        return "tiktok", topic, kws
    if cmd in ("/ytb", "/youtube", "/shorts"):
        topic, kws = parse_telegram_trend_query(stripped, default_topic="tam_su")
        return "youtube", topic, kws
    return "", *parse_telegram_trend_query(stripped, default_topic="all")


def run_daily_channel_autobuild(
    bot_token: str,
    chat_ids: List[str] | str,
    per_channel: int = 1,
    config_path: Path = DEFAULT_AUTO_CONFIG_PATH,
    pending_file: Path = DEFAULT_PENDING_FILE,
    trends_file: Path = DEFAULT_TRENDS_FILE,
    done_file: Path = DEFAULT_DONE_FILE,
    headless: bool = True,
    send_backup_cards: bool = True,
) -> Dict[str, Any]:
    """Scan top Trends for TikTok & YouTube Shorts, auto-render videos, and send with copy kits."""
    targets = (
        [chat_ids]
        if isinstance(chat_ids, str)
        else [str(c).strip() for c in chat_ids if str(c).strip()]
    )
    if not targets:
        raise ValueError("Chưa có Chat ID Telegram để gửi video.")

    client = TelegramBotClient(bot_token)
    cfg = _load_json_dict(config_path)
    blocked_words = [str(w).strip() for w in cfg.get("blocked_words", []) if str(w).strip()]
    min_likes = int(cfg.get("min_likes", 40))
    min_replies = int(cfg.get("min_replies", 8))
    use_feed = bool(cfg.get("feed", False))
    vietnamese_only = bool(cfg.get("vietnamese_only", True))
    per_ch = max(1, min(3, int(per_channel or 1)))

    # Rotate YouTube topic daily so each day gets a fresh theme automatically
    yt_rotation = ("tam_su", "cong_so", "tai_chinh", "tinh_yeu")
    day_idx = datetime.now().timetuple().tm_yday
    yt_ordered = [yt_rotation[(day_idx + i) % len(yt_rotation)] for i in range(len(yt_rotation))]
    channel_plans = [
        {
            "channel": "tiktok",
            "topics": ["affiliate", "gen_z"],
            "bg_pool": CHANNEL_PRESETS["tiktok"]["bg_presets_pool"],
        },
        {
            "channel": "youtube",
            "topics": yt_ordered,
            "bg_pool": CHANNEL_PRESETS["youtube"]["bg_presets_pool"],
        },
    ]

    for cid in targets:
        try:
            client.send_message(
                cid,
                f"⚡ <b>Bắt đầu Tự Dựng Sẵn 2 Kênh</b> ({per_ch} TikTok + {per_ch} YouTube Shorts)…\n"
                "• 📱 TikTok: quét Săn đồ / Gen Z (xoay vòng đa nền: Cafe, Tô màu, Trái cây, Nấu ăn, Anime)\n"
                f"• ▶️ YouTube Shorts: quét <code>{yt_ordered[0]}</code> (xoay vòng Anime đa cảnh / Cafe chill)\n"
                "⏳ Xong video nào Bot gửi ngay video + Bộ Copy + Bình luận ghim về đây!",
            )
        except Exception:
            pass

    seen_ids: set[str] = set()
    built_summary: List[Dict[str, Any]] = []
    backup_cards: List[tuple[str, str, Dict[str, Any]]] = []
    pending = _load_json_dict(pending_file)

    for plan in channel_plans:
        ch = plan["channel"]
        bg_pool = plan["bg_pool"]
        chosen: List[tuple[str, Dict[str, Any]]] = []

        for topic_try in plan["topics"]:
            if len(chosen) >= per_ch + (2 if send_backup_cards else 0):
                break
            try:
                report = research_threads_trends(
                    topic=topic_try,
                    use_feed=use_feed,
                    limit=max(4, per_ch + 3),
                    min_likes=min_likes,
                    min_replies=min_replies,
                    blocked_words=blocked_words,
                    vietnamese_only=vietnamese_only,
                    done_file=done_file,
                    trends_file=trends_file,
                    headless=headless,
                    storage_state="threads_auth.json",
                )
            except Exception as exc:
                print_substep(f"⚠️ Lỗi quét {ch}/{topic_try}: {exc}", style="yellow")
                continue

            for item in report.get("items") or []:
                pid = str(item.get("post_id") or "")
                if not pid or pid in seen_ids:
                    continue
                seen_ids.add(pid)
                chosen.append((topic_try, item))

        to_render = chosen[:per_ch]
        extras = chosen[per_ch : per_ch + 2] if send_backup_cards else []
        for ex_topic, ex_item in extras:
            backup_cards.append((ch, ex_topic, ex_item))

        if not to_render:
            for cid in targets:
                try:
                    client.send_message(
                        cid,
                        f"⚠️ Kênh <b>{html.escape(CHANNEL_PRESETS[ch]['label'])}</b> chưa tìm thấy bài mới đạt ngưỡng ({min_likes} tim / {min_replies} cmt).",
                    )
                except Exception:
                    pass
            continue

        for item_topic, item in to_render:
            author_tag = item.get("author") or item.get("post_id") or "threads"
            bg_preset = pick_rotating_bg_preset(ch, pool=bg_pool)
            print_step(
                f"[Auto-Channels • {ch.upper()} • {bg_preset}] Dựng video @{author_tag}: {item['url']}"
            )
            try:
                threads_obj, mp4_path = render_video_from_config(
                    item["url"],
                    config_path=config_path,
                    done_file=done_file,
                    headless=headless,
                    topic=item_topic,
                    bg_video_preset_override=bg_preset,
                    explicit_channel=ch,
                )
                yt_res = _maybe_upload_video_to_youtube(
                    mp4_path=mp4_path,
                    title=threads_obj.get("thread_title") or item.get("text", ""),
                    topic=item_topic,
                    author=threads_obj.get("thread_author") or author_tag,
                    top_comments=item.get("top_comments"),
                    affiliate_research=item.get("affiliate_research"),
                    explicit_channel=ch,
                    cfg=cfg,
                )
                for cid in targets:
                    _deliver_rendered_video_to_telegram(
                        client=client,
                        chat_id=cid,
                        mp4_path=mp4_path,
                        title=threads_obj.get("thread_title") or item.get("text", ""),
                        topic=item_topic,
                        author=threads_obj.get("thread_author") or author_tag,
                        top_comments=item.get("top_comments"),
                        threads_comments=threads_obj.get("comments", []),
                        affiliate_research=item.get("affiliate_research"),
                        explicit_channel=ch,
                        yt_upload_result=yt_res,
                    )
                built_summary.append({"channel": ch, "topic": item_topic, "file": mp4_path.name})
            except Exception as exc:
                print_substep(f"❌ Lỗi auto-render @{author_tag} ({ch}): {exc}", style="red")
                for cid in targets:
                    try:
                        client.send_message(
                            cid,
                            f"❌ Lỗi dựng video {ch.upper()} @{html.escape(str(author_tag))}: {exc}",
                        )
                    except Exception:
                        pass

    # Send backup text cards with inline Make Video buttons in case user wants extras
    if backup_cards:
        for cid in targets:
            try:
                client.send_message(
                    cid,
                    "📌 <b>Bài dự phòng tìm thêm được</b> (nếu muốn dựng thêm bài nào thì bấm 🎬 bên dưới):",
                )
            except Exception:
                pass
        for idx, (ch, ex_topic, ex_item) in enumerate(backup_cards, 1):
            pid = str(ex_item["post_id"])
            pending[pid] = {**ex_item, "topic": ex_topic, "channel_target": ch}
            kb = {
                "inline_keyboard": [
                    [
                        {
                            "text": f"🎬 Tạo cho {CHANNEL_PRESETS[ch]['label'].split()[1]}",
                            "callback_data": f"make:{pid}"[:64],
                        },
                        {"text": "⏭️ Bỏ qua", "callback_data": f"skip:{pid}"[:64]},
                    ],
                    [{"text": "🔗 Mở bài trên Threads", "url": ex_item["url"]}],
                ]
            }
            for cid in targets:
                try:
                    client.send_message(
                        cid, format_trend_telegram_message(ex_item, idx), reply_markup=kb
                    )
                except Exception:
                    pass
        _save_json_dict(pending_file, pending)

    for cid in targets:
        try:
            yt_built = [b for b in built_summary if b["channel"] == "youtube"]
            tt_built = [b for b in built_summary if b["channel"] == "tiktok"]
            summary_msg = (
                f"✅ <b>Hoàn tất Tự Dựng 2 Kênh!</b>\n"
                f"• 📱 TikTok: <b>{len(tt_built)}</b> video\n"
                f"• ▶️ YouTube Shorts: <b>{len(yt_built)}</b> video\n\n"
                "💡 <b>Nhắc Cách A:</b> File YouTube bạn gom 3–7 ngày up 1 lần vào YouTube Studio rồi chọn <b>Lên lịch 20:00 mỗi ngày</b> (an toàn 0% rủi ro); "
                "file TikTok copy caption &amp; gắn giỏ hàng đăng trực tiếp trên điện thoại!"
            )
            client.send_message(cid, summary_msg)
            rep_summary = build_publish_report_summary()
            send_visual_publish_report(client, cid, filter_mode="unposted", page=0, per_page=5)
        except Exception:
            pass

    return {"built": built_summary, "backup_count": len(backup_cards)}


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
    channel_target: str = "",
) -> Dict[str, Any]:
    """Run Trend Research Agent and send each candidate card with inline actions to Telegram."""
    cfg = _load_json_dict(config_path)
    blocked_words = [str(w).strip() for w in cfg.get("blocked_words", []) if str(w).strip()]
    custom_kws = custom_keywords or (
        [str(k).strip() for k in cfg.get("telegram_keywords", []) if str(k).strip()] or None
    )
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
        channel_target=channel_target,
    )


def resolve_smart_channel_duration(
    topic: str = "",
    explicit_channel: str = "",
    cfg: Optional[Dict[str, Any]] = None,
) -> Tuple[float, int, str]:
    """Return `(max_duration, max_comments, sort_mode)` tuned by content topic (same across TikTok & YouTube)."""
    cfg_dict = cfg if isinstance(cfg, dict) else {}
    base_cmts = int(cfg_dict.get("max_comments", 10) or 10)
    t_key = (topic or "").strip().lower()
    if t_key in ("affiliate", "gen_z"):
        return 75.0, 6, "auto"
    if t_key in ("tam_su", "tinh_yeu", "cong_so", "tai_chinh", "goc_nhin"):
        return 165.0, max(10, base_cmts), "auto"
    if explicit_channel == "tiktok":
        return 75.0, 6, "auto"
    if explicit_channel == "youtube":
        return 165.0, max(10, base_cmts), "auto"
    raw_dur = float(cfg_dict.get("max_duration", 165.0) or 165.0)
    return (
        min(165.0, max(45.0, raw_dur)),
        max(8, base_cmts),
        str(cfg_dict.get("sort", "auto") or "auto"),
    )


def render_video_from_config(
    url: str,
    config_path: Path = DEFAULT_AUTO_CONFIG_PATH,
    done_file: Path = DEFAULT_DONE_FILE,
    headless: bool = True,
    topic: str = "",
    bg_video_preset_override: str = "",
    explicit_channel: str = "",
    video_goal: str = "view",
    product_url: str = "",
    product_image: str = "",
    product_title: str = "",
    product_pitch: str = "",
    extra_reviews_json: str = "",
) -> tuple[Dict[str, Any], Path]:
    """Render a Threads video using shared settings in threads_auto.json."""
    cfg = _load_json_dict(config_path)
    _, shortcode = parse_threads_url(url)
    temp_dir = Path("assets/temp") / shortcode
    blocked_words = [str(w).strip() for w in cfg.get("blocked_words", []) if str(w).strip()]
    vietnamese_only = bool(cfg.get("vietnamese_only", True))
    smart_dur, smart_cmts, smart_sort = resolve_smart_channel_duration(
        topic=topic,
        explicit_channel=explicit_channel,
        cfg=cfg,
    )
    use_sort = smart_sort if explicit_channel else str(cfg.get("sort", smart_sort) or smart_sort)
    use_max_cmts = smart_cmts if explicit_channel else int(cfg.get("max_comments", smart_cmts))
    use_max_dur = smart_dur if explicit_channel else float(cfg.get("max_duration", smart_dur))

    threads_obj = extract_threads_post(
        url=url,
        max_comments=use_max_cmts,
        sort_mode=use_sort,
        mask_author=bool(cfg.get("hide_author", False)),
        headless=headless,
        storage_state="threads_auth.json",
        blocked_words=blocked_words,
        vietnamese_only_comments=vietnamese_only,
        card_theme=str(cfg.get("card_theme", "light")),
        output_dir=temp_dir,
    )

    raw_layout = str(cfg.get("layout", "overlay") or "overlay").strip().lower()
    use_layout = (
        "overlay"
        if (explicit_channel in ("tiktok", "youtube") and raw_layout == "split")
        else raw_layout
    )

    voice_path, segments, total_duration = generate_threads_tts(
        threads_obj=threads_obj,
        temp_dir=temp_dir,
        tts_provider=str(cfg.get("tts", "edgetts")),
        voice=str(cfg.get("voice", "auto")),
        comment_tts_provider=str(cfg.get("comment_tts", "") or "") or None,
        comment_voice=str(cfg.get("comment_voice", "") or "") or None,
        max_duration=use_max_dur,
        speed=float(cfg.get("speed", 1.15)),
        ai_spellcheck_provider=str(cfg.get("ai_spellcheck_provider", "none") or "none"),
        ai_spellcheck_api_key=str(cfg.get("ai_spellcheck_api_key", "")).strip() or None,
        ai_spellcheck_model=str(cfg.get("ai_spellcheck_model", "")).strip() or None,
        topic_hint=topic,
        director_prompt=str(cfg.get("director_prompt", "") or ""),
        outro_text=str(cfg.get("outro_text", "auto") or ""),
        card_theme=str(cfg.get("card_theme", "light")),
        layout=use_layout,
        video_goal=video_goal,
        product_url=product_url,
        product_image=product_image,
        product_title=product_title,
        product_pitch=product_pitch,
        extra_reviews_json=extra_reviews_json,
    )

    bg_preset = bg_video_preset_override or str(cfg.get("bg_video_preset", ""))
    bg_video_override = None if bg_video_preset_override else (cfg.get("bg_video") or None)
    bg_director_prompt = (
        "" if bg_video_preset_override else str(cfg.get("director_prompt", "") or "")
    )
    bg_video_path = resolve_background_video(
        bg_video_override,
        preset=bg_preset,
        threads_obj=threads_obj,
        topic_hint=topic,
        director_prompt=bg_director_prompt,
    )
    yt_safe = is_youtube_target(explicit_channel, cfg)
    bg_audio_preset = cfg["bg_audio_preset"] if "bg_audio_preset" in cfg else "auto"
    bg_audio_path = resolve_background_audio(
        cfg.get("bg_audio") or None,
        preset=str(bg_audio_preset),
        threads_obj=threads_obj,
        topic_hint=topic,
        director_prompt=str(cfg.get("director_prompt", "") or ""),
        youtube_safe=yt_safe,
    )

    out_override: Optional[Path] = None
    if video_goal in ("affiliate_ad", "affiliate_reviews"):
        out_override = Path("results/threads") / f"qc_{video_goal}__{shortcode}.mp4"
    final_path = render_threads_video(
        threads_obj=threads_obj,
        segments=segments,
        voice_path=voice_path,
        total_duration=total_duration,
        temp_dir=temp_dir,
        output_path=out_override,
        bg_video_path=bg_video_path,
        bg_audio_path=bg_audio_path,
        bg_audio_volume=float(cfg.get("bg_volume", 0.28)),
        layout=use_layout,
        grid_bg=not bool(cfg.get("no_grid", False)),
        topic_hint=topic,
        director_prompt=str(cfg.get("director_prompt", "") or ""),
        youtube_safe=yt_safe,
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


DEFAULT_QC_STATE_FILE = Path("video_creation/data/telegram_qc_state.json")


def _load_qc_sessions() -> Dict[str, Dict[str, Any]]:
    data = _load_json_dict(DEFAULT_QC_STATE_FILE)
    return data if isinstance(data, dict) else {}


def _save_qc_sessions(sessions: Dict[str, Dict[str, Any]]) -> None:
    DEFAULT_QC_STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    DEFAULT_QC_STATE_FILE.write_text(
        json.dumps(sessions, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def _start_qc_session_for_thread(
    client: TelegramBotClient,
    chat_id: str,
    thread_url: str,
    cfg: Dict[str, Any],
    headless: bool = True,
    fallback_keyword: str = "",
) -> None:
    """Extract product keyword/name (using Gemini Vision if image exists) and open a Telegram Q/C session."""
    client.send_message(
        chat_id, f"🔍 Đang đọc bài Threads & dùng AI nhận diện sản phẩm...\n{thread_url}"
    )
    try:
        _, sc = parse_threads_url(thread_url)
        t_dir = Path("assets/temp") / sc
        t_obj = extract_threads_post(
            url=thread_url,
            max_comments=6,
            sort_mode="likes",
            mask_author=bool(cfg.get("hide_author", False)),
            headless=headless,
            storage_state="threads_auth.json",
            output_dir=t_dir,
        )
        aff = research_affiliate_products(t_obj.get("thread_title", ""), t_obj.get("comments", []))
        kw = str(aff.get("primary_keyword") or fallback_keyword or "").strip()
        v_name = ""
        from threads.affiliate_agent import _extract_product_from_images_with_gemini

        cand_imgs = [t_dir / "png/title.png"] if (t_dir / "png/title.png").is_file() else []
        v_info = _extract_product_from_images_with_gemini(
            cand_imgs, str(t_obj.get("thread_title") or "")
        )
        if v_info and v_info.get("search_keyword"):
            kw = str(v_info["search_keyword"]).strip()
            v_name = str(v_info.get("product_name") or kw).strip()

        qc_sessions = _load_qc_sessions()
        qc_sessions[chat_id] = {
            "thread_url": thread_url,
            "product_keyword": kw,
            "product_name": v_name or kw,
            "reviews": [],
        }
        _save_qc_sessions(qc_sessions)
        client.send_message(
            chat_id,
            "\n".join(
                [
                    "📢 <b>SẴN SÀNG LÀM VIDEO Q/C!</b>",
                    f'🔗 Threads: <a href="{html.escape(thread_url)}">{html.escape(thread_url)}</a>',
                    "",
                    "🔎 <b>Từ khoá tìm trên TikTok Shop</b> <i>(chạm để copy)</i>:",
                    f"<code>{html.escape(kw or '(xem trong bài)')}</code>",
                    "",
                    "<b>Bước tiếp theo:</b>",
                    "1️⃣ <i>(Tuỳ chọn)</i> Gửi 1–4 <b>ảnh chụp đánh giá 5 sao</b> kèm caption review.",
                    "2️⃣ Gửi <b>link sản phẩm TikTok Shop</b> (<code>vt.tiktok.com/...</code>) vào đây — bot tự lấy ảnh chính hãng 800×800 và dựng <b>📢 Video Q/C</b> gửi lại ngay!",
                    "",
                    "<i>(Gõ /huyqc để huỷ nếu đổi bài khác)</i>",
                ]
            ),
        )
    except Exception as exc:
        client.send_message(chat_id, f"❌ Lỗi phân tích bài Q/C: {exc}")


def _resolve_tiktok_product_og_info(product_url: str) -> Dict[str, str]:
    """Resolve TikTok Shop short/full URL and return {'title': ..., 'image': ...} from og_info."""
    import urllib.parse
    import urllib.request

    url = (product_url or "").strip()
    if not url.lower().startswith(("http://", "https://")):
        return {"title": "", "image": ""}
    try:
        req = urllib.request.Request(
            url,
            headers={
                "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36"
            },
        )
        with urllib.request.urlopen(req, timeout=15) as resp:
            final_url = resp.geturl()
        qs = urllib.parse.parse_qs(urllib.parse.urlparse(final_url).query)
        og_raw = (qs.get("og_info") or [""])[0]
        if og_raw:
            og = json.loads(og_raw)
            img = (
                str(og.get("image") or "")
                .strip()
                .replace("resize-webp:260:260.webp", "resize-webp:800:800.webp")
            )
            return {"title": str(og.get("title") or "").strip(), "image": img}
    except Exception:
        pass
    return {"title": "", "image": ""}


def render_story_from_config(
    source_input: str,
    config_path: Path = DEFAULT_AUTO_CONFIG_PATH,
    done_file: Path = DEFAULT_DONE_FILE,
    headless: bool = True,
    style: str = "cards",
    topic: str = "tam_su",
    explicit_channel: str = "",
    bg_video_preset_override: str = "",
    bg_audio_preset_override: str = "",
) -> tuple[Dict[str, Any], Path]:
    """Render a storytelling/discussion video from Reddit, Facebook, Threads, or pasted confession text."""
    cfg = _load_json_dict(config_path)
    use_style = (
        "subtitle" if (style or "").strip().lower() in ("subtitle", "sub", "asmr") else "cards"
    )
    use_layout = (
        "subtitle" if use_style == "subtitle" else str(cfg.get("layout", "overlay") or "overlay")
    )

    smart_dur, smart_cmts, smart_sort = resolve_smart_channel_duration(
        topic=topic,
        explicit_channel=explicit_channel,
        cfg=cfg,
    )
    use_max_cmts = min(smart_cmts, 6)
    use_max_dur = (
        smart_dur if explicit_channel else max(95.0, float(cfg.get("max_duration", 120.0) or 120.0))
    )
    use_max_dur = min(165.0, use_max_dur)

    threads_obj = build_story_threads_obj(
        source_input=source_input,
        style=use_style,
        card_theme=str(cfg.get("card_theme", "light")),
        mask_author=bool(cfg.get("hide_author", True)),
        max_comments=use_max_cmts,
        sort_mode=smart_sort,
        ai_provider=str(cfg.get("ai_spellcheck_provider", "none") or "none"),
        ai_api_key=str(cfg.get("ai_spellcheck_api_key", "")).strip() or None,
        ai_model=str(cfg.get("ai_spellcheck_model", "")).strip() or None,
        headless=headless,
    )
    temp_dir = Path("assets/temp") / str(threads_obj["thread_id"])

    voice_path, segments, total_duration = generate_threads_tts(
        threads_obj=threads_obj,
        temp_dir=temp_dir,
        tts_provider=str(cfg.get("tts", "vieneu")),
        voice=str(cfg.get("voice", "auto")),
        comment_tts_provider=str(cfg.get("comment_tts", "") or "") or None,
        comment_voice=str(cfg.get("comment_voice", "") or "") or None,
        max_duration=use_max_dur,
        speed=float(cfg.get("speed", 1.15)),
        ai_spellcheck_provider=str(cfg.get("ai_spellcheck_provider", "none") or "none"),
        ai_spellcheck_api_key=str(cfg.get("ai_spellcheck_api_key", "")).strip() or None,
        ai_spellcheck_model=str(cfg.get("ai_spellcheck_model", "")).strip() or None,
        topic_hint=topic,
        director_prompt=str(cfg.get("director_prompt", "") or ""),
        outro_text=str(cfg.get("outro_text", "auto") or "auto"),
        card_theme=str(cfg.get("card_theme", "light")),
        layout=use_layout,
        video_goal=video_goal,
        product_url=product_url,
        product_image=product_image,
        product_title=product_title,
        product_pitch=product_pitch,
        extra_reviews_json=extra_reviews_json,
    )

    bg_preset = bg_video_preset_override or str(
        cfg.get("bg_video_preset", "") or "auto-rotate-youtube"
    )
    bg_video_path = resolve_background_video(
        None if bg_video_preset_override else (cfg.get("bg_video") or None),
        preset=bg_preset,
        threads_obj=threads_obj,
        topic_hint=topic,
        director_prompt=str(cfg.get("director_prompt", "") or ""),
    )
    yt_safe = is_youtube_target(explicit_channel, cfg)
    default_story_preset = "lofi" if yt_safe else "sad-piano"
    bg_audio_preset = bg_audio_preset_override or (
        default_story_preset
        if topic in ("tam_su", "tinh_yeu")
        else str(cfg.get("bg_audio_preset", "auto"))
    )
    bg_audio_path = resolve_background_audio(
        cfg.get("bg_audio") or None,
        preset=str(bg_audio_preset),
        threads_obj=threads_obj,
        topic_hint=topic,
        director_prompt=str(cfg.get("director_prompt", "") or ""),
        youtube_safe=yt_safe,
    )

    final_path = render_threads_video(
        threads_obj=threads_obj,
        segments=segments,
        voice_path=voice_path,
        total_duration=total_duration,
        temp_dir=temp_dir,
        bg_video_path=bg_video_path,
        bg_audio_path=bg_audio_path,
        bg_audio_volume=float(cfg.get("bg_volume", 0.22)),
        layout=use_layout,
        grid_bg=not bool(cfg.get("no_grid", False)),
        topic_hint=topic,
        director_prompt=str(cfg.get("director_prompt", "") or ""),
        youtube_safe=yt_safe,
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


def push_reddit_stories_to_telegram(
    bot_token: str,
    chat_id: str,
    preset_or_sub: str = "confession",
    limit: int = 5,
    pending_file: Path = DEFAULT_PENDING_FILE,
) -> Dict[str, Any]:
    """Scan Reddit discussion/story posts and push 1-tap render choices to Telegram."""
    report = research_reddit_stories(preset_or_sub=preset_or_sub, limit=limit)
    client = TelegramBotClient(bot_token)
    items = report.get("items") or []
    if not items:
        client.send_message(
            chat_id,
            f"😴 Không tìm thấy bài mới phù hợp ở <b>{html.escape(str(report.get('label', preset_or_sub)))}</b>. "
            "Thử <code>/reddit confession</code>, <code>/reddit relationship</code>, hoặc <code>/reddit vietnam</code> nhé!",
        )
        return report

    pending = _load_json_dict(pending_file)
    client.send_message(
        chat_id,
        f"🔴 <b>REDDIT STORY AGENT — {html.escape(str(report['label']))}</b>\n"
        f"Tìm thấy <b>{len(items)} bài hay</b> — chọn kiểu dựng video (AI tự Việt hoá mượt nếu bài tiếng Anh):",
    )
    for idx, item in enumerate(items, 1):
        pid = str(item["post_id"])
        pending[pid] = {
            "post_id": pid,
            "url": item["url"],
            "author": item.get("author", ""),
            "title": item.get("title", ""),
            "topic": (
                "tinh_yeu"
                if preset_or_sub in ("relationship",)
                else ("cong_so" if preset_or_sub in ("work",) else "tam_su")
            ),
            "saved_at": int(time.time()),
        }
        snippet = html.escape((item.get("title") or "")[:240])
        body_prev = html.escape((item.get("body") or "")[:140].replace("\n", " "))
        body_line = f"\n<i>{body_prev}...</i>" if body_prev else ""
        card_txt = (
            f"<b>#{idx} • {html.escape(str(item.get('subreddit', 'reddit')))}</b>\n"
            f"📊 {html.escape(str(item.get('reason', '')))}\n"
            f"📝 {snippet}{body_line}"
        )
        markup = {
            "inline_keyboard": [
                [
                    {"text": "📖 Dựng Thẻ", "callback_data": f"rstory:{pid}:cards"},
                    {"text": "🎬 Phụ Đề ASMR", "callback_data": f"rstory:{pid}:subtitle"},
                ],
                [{"text": "⏭️ Bỏ qua", "callback_data": f"skip:{pid}"}],
            ]
        }
        client.send_message(chat_id, card_txt, reply_markup=markup)
    _save_json_dict(pending_file, pending)
    return report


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
        print_step(
            f"Telegram Bot @{me.get('username')} đang lắng nghe lệnh & lịch quét hằng ngày..."
        )
        if init_public:
            print_substep(
                "Chế độ công khai đang bật — bất kỳ ai nhắn cho Bot đều có thể sử dụng.",
                style="green",
            )
        elif init_allowed:
            print_substep(
                f"Bảo mật whitelist đang bật — chỉ cho phép Chat ID: {', '.join(init_allowed)}",
                style="green",
            )
        else:
            print_substep(
                "Chưa có Chat ID whitelist — tin nhắn /start đầu tiên sẽ được gán làm chủ bot.",
                style="yellow",
            )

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


def _maybe_upload_video_to_youtube(
    mp4_path: Path,
    title: str,
    topic: str,
    author: str,
    top_comments: Optional[List[Dict[str, Any]]],
    affiliate_research: Optional[Dict[str, Any]],
    explicit_channel: str,
    cfg: Dict[str, Any],
) -> Optional[Dict[str, Any]]:
    """Auto-upload rendered YouTube Shorts video via YouTube Data API v3 when enabled."""
    if explicit_channel == "tiktok" or not bool(cfg.get("youtube_auto_upload", False)):
        return None
    if not has_youtube_auth():
        return {"error": "Chưa kết nối Google OAuth (vào Web GUI → Kết nối YouTube)."}
    kit = build_social_post_kit(
        title=title,
        topic=topic,
        author=author,
        top_comments=top_comments,
        affiliate_research=affiliate_research,
        explicit_channel=explicit_channel,
    )
    try:
        return upload_video_to_youtube(
            mp4_path=mp4_path,
            title=kit["youtube_title"],
            description=kit["youtube_description"],
            tags=kit["hashtags"],
            privacy_mode=str(cfg.get("youtube_privacy_mode", "schedule") or "schedule"),
            schedule_hhmm=str(cfg.get("youtube_schedule_time", "20:00") or "20:00"),
            cfg=cfg,
        )
    except Exception as exc:
        return {"error": str(exc)}


def _deliver_rendered_video_to_telegram(
    client: TelegramBotClient,
    chat_id: str,
    mp4_path: Path,
    title: str,
    topic: str,
    author: str,
    top_comments: Optional[List[Dict[str, Any]]],
    threads_comments: Optional[List[Dict[str, Any]]] = None,
    affiliate_research: Optional[Dict[str, Any]] = None,
    explicit_channel: str = "",
    yt_upload_result: Optional[Dict[str, Any]] = None,
    thread_url: str = "",
) -> None:
    """Send rendered video, 1-tap copy social post kit (YT/TikTok + pinned comment), and thumbnail."""
    pid_key = extract_post_id_from_stem(mp4_path.stem)
    resolved_url = (thread_url or "").strip()
    if not resolved_url and pid_key:
        temp_root = os.path.realpath("assets/temp")
        tdata_path = os.path.realpath(os.path.join(temp_root, pid_key, "threads_data.json"))
        if tdata_path.startswith(temp_root + os.sep) and os.path.isfile(tdata_path):
            tdata_p = Path(tdata_path)
            try:
                resolved_url = str(
                    json.loads(tdata_p.read_text(encoding="utf-8")).get("thread_url") or ""
                ).strip()
            except Exception:
                resolved_url = ""
    caption = build_tiktok_caption(
        title=title,
        topic=topic,
        author=author,
        top_comments=top_comments,
        affiliate_research=affiliate_research,
        explicit_channel=explicit_channel,
    )
    client.send_video(chat_id, mp4_path, caption=caption)

    kit_msg = build_telegram_post_kit_message(
        title=title,
        topic=topic,
        author=author,
        top_comments=top_comments,
        affiliate_research=affiliate_research,
        explicit_channel=explicit_channel,
        yt_upload_result=yt_upload_result,
        thread_url=resolved_url,
    )
    kb_rows: List[List[Dict[str, str]]] = []
    up_row: List[Dict[str, str]] = []
    if (
        not (isinstance(yt_upload_result, dict) and yt_upload_result.get("video_id"))
        and len(f"ytup:{pid_key}") <= 64
    ):
        up_row.append({"text": "📤 Đẩy lên YouTube Studio", "callback_data": f"ytup:{pid_key}"})
    if len(f"ttup:{pid_key}") <= 64:
        up_row.append({"text": "📱 Đẩy lên TikTok Studio", "callback_data": f"ttup:{pid_key}"})
    if len(f"fbup:{pid_key}") <= 64:
        up_row.append({"text": "📘 Đẩy lên FB Reels", "callback_data": f"fbup:{pid_key}"})
    if up_row:
        kb_rows.append(up_row)
    if len(f"pub:youtube:{pid_key}") <= 64:
        kb_rows.append(
            [
                {"text": "✅ Đánh dấu đã đăng TikTok", "callback_data": f"pub:tiktok:{pid_key}"},
                {"text": "▶️ Đã đăng YouTube", "callback_data": f"pub:youtube:{pid_key}"},
                {"text": "🗑️ Xoá", "callback_data": f"del:{pid_key}"},
            ]
        )
    if len(f"mem:dislike:{pid_key}") <= 64:
        kb_rows.append(
            [
                {"text": "👍 Gu này ngon", "callback_data": f"mem:like:{pid_key}"},
                {"text": "👎 Né dạng này", "callback_data": f"mem:dislike:{pid_key}"},
            ]
        )
    kit_markup = {"inline_keyboard": kb_rows} if kb_rows else None
    client.send_message(chat_id, kit_msg, reply_markup=kit_markup)

    thumb_path = mp4_path.with_name(f"{mp4_path.stem}_thumb.jpg")
    if thumb_path.is_file():
        aff_info = affiliate_research or research_affiliate_products(
            title,
            threads_comments or [],
        )
        thumb_cap = "🖼️ Ảnh bìa (Thumbnail 9:16) đã nhúng sẵn 0.1s đầu của video"
        if isinstance(aff_info, dict) and aff_info.get("primary_keyword"):
            thumb_cap += f"\n🛒 Từ khoá tìm giỏ TikTok Shop: <code>{html.escape(str(aff_info['primary_keyword']))}</code>"
        client.send_photo(chat_id, thumb_path, caption=thumb_cap)


def send_visual_publish_report(
    client: TelegramBotClient,
    chat_id: str,
    filter_mode: str = "unposted",
    page: int = 0,
    per_page: int = 6,
) -> Dict[str, Any]:
    """Send visual thumbnail-backed video report to Telegram with per-video mark/resend/delete buttons."""
    all_vids = list_tracked_videos()
    rep = build_publish_report_summary(all_vids)
    mode = (filter_mode or "unposted").strip().lower()
    if mode not in ("unposted", "posted", "tiktok", "youtube", "all"):
        mode = "unposted"
    filtered = filter_tracked_videos(all_vids, filter_mode=mode)

    mode_titles = {
        "unposted": f"⏳ CHƯA ĐĂNG ({len(filtered)})",
        "posted": f"✅ ĐÃ ĐĂNG ({len(filtered)})",
        "tiktok": f"📱 CHƯA ĐĂNG TIKTOK ({len(filtered)})",
        "youtube": f"▶️ CHƯA ĐĂNG YOUTUBE ({len(filtered)})",
        "all": f"📋 TẤT CẢ VIDEO ({len(filtered)})",
    }
    header_txt = (
        f"📊 <b>BÁO CÁO KHO VIDEO — {mode_titles.get(mode, '')}</b>\n"
        f"• Tổng: <b>{rep['total']}</b> | "
        f"⏳ Chưa đăng: <b>{rep['unposted_total']}</b> | "
        f"✅ Đã đăng TT: <b>{rep['tiktok_posted_count']}</b> • YT: <b>{rep['youtube_posted_count']}</b>"
    )
    nav_kb = {
        "inline_keyboard": [
            [
                {
                    "text": f"⏳ Chưa đăng ({rep['unposted_total']})",
                    "callback_data": "plist:unposted:0",
                },
                {"text": f"✅ Đã đăng ({rep['posted_total']})", "callback_data": "plist:posted:0"},
            ],
            [
                {
                    "text": f"📱 TT chờ ({len(rep['unposted_tiktok'])})",
                    "callback_data": "plist:tiktok:0",
                },
                {
                    "text": f"▶️ YT chờ ({len(rep['unposted_youtube'])})",
                    "callback_data": "plist:youtube:0",
                },
            ],
        ]
    }
    client.send_message(chat_id, header_txt, reply_markup=nav_kb)

    start = max(0, page) * per_page
    chunk = filtered[start : start + per_page]
    if not chunk:
        client.send_message(chat_id, "📭 Không có video nào trong mục đang lọc này.")
        return rep

    for offset_idx, v in enumerate(chunk):
        num = start + offset_idx + 1
        cap = format_video_visual_card_caption(v, num)
        kb = build_video_visual_card_keyboard(v)
        thumb_str = str(v.get("thumb_path") or "")
        thumb_p = Path(thumb_str) if thumb_str else None
        if thumb_p and thumb_p.is_file():
            try:
                client.send_photo(chat_id, thumb_p, caption=cap, reply_markup=kb)
                continue
            except Exception:
                pass
        client.send_message(chat_id, cap, reply_markup=kb)

    remaining = len(filtered) - (start + len(chunk))
    if remaining > 0:
        client.send_message(
            chat_id,
            f"Còn <b>{remaining}</b> video nữa trong mục này 👇",
            reply_markup={
                "inline_keyboard": [
                    [
                        {
                            "text": f"➡️ Xem tiếp {min(per_page, remaining)} video",
                            "callback_data": f"plist:{mode}:{page + 1}",
                        }
                    ]
                ]
            },
        )
    return rep


THREADS_HOSTS = ("threads.com", "threads.net")


def _find_link(text: str, hosts: Tuple[str, ...], path_prefix: str = "/") -> str:
    """Return the first http(s) link in `text` on one of `hosts` or a subdomain, else ""."""
    for link in re.findall(r"https?://\S+", text):
        try:
            parsed = urllib.parse.urlparse(link)
            host = parsed.hostname or ""
        except ValueError:
            continue
        if any(host == h or host.endswith(f".{h}") for h in hosts):
            if parsed.path.startswith(path_prefix):
                return link
    return ""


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
        daily_recipients = sorted({*([chat_id] if chat_id else []), *(subs if is_public else [])})

        # Auto Hub Report at 08:30 and 21:00 (Vietnam time UTC+7)
        if chat_id:
            try:
                from datetime import timedelta, timezone

                vn_now = datetime.now(timezone(timedelta(hours=7)))
                slot = ""
                if (vn_now.hour, vn_now.minute) >= (8, 30) and (vn_now.hour, vn_now.minute) < (
                    8,
                    35,
                ):
                    slot = f"{vn_now.strftime('%Y-%m-%d')}-0830"
                elif (vn_now.hour, vn_now.minute) >= (21, 0) and (vn_now.hour, vn_now.minute) < (
                    21,
                    5,
                ):
                    slot = f"{vn_now.strftime('%Y-%m-%d')}-2100"
                if slot and state.get("last_hub_report_slot") != slot:
                    from threads.agent_skills import build_daily_hub_report

                    client.send_message(
                        chat_id,
                        build_daily_hub_report(cfg, publish_report=build_publish_report_summary()),
                    )
                    state["last_hub_report_slot"] = slot
                    _save_json_dict(state_file, state)
            except Exception:
                pass

        # Check daily scheduled push / auto-build
        if daily_recipients and _should_run_daily_schedule(cfg, state):
            sched_mode = str(cfg.get("telegram_schedule_mode", "auto_render") or "auto_render")
            bot_token = str(cfg.get("telegram_bot_token", "")).strip()
            # Claim today's slot before running: if the process is killed mid-render
            # (e.g. out of memory), the restart must not start the same job again.
            update_state(last_scheduled_date=datetime.now().strftime("%Y-%m-%d"))
            if sched_mode == "auto_render":
                per_ch = max(1, min(3, int(cfg.get("telegram_daily_per_channel", 1) or 1)))
                print_substep(
                    f"Đến giờ hẹn → Tự dựng sẵn {per_ch} TikTok + {per_ch} YouTube cho {len(daily_recipients)} người..."
                )
                update_state(
                    active_job={
                        "type": "daily_auto",
                        "label": f"Tự dựng {per_ch} TT + {per_ch} YTB",
                        "started_at": int(time.time()),
                    }
                )
                try:
                    run_daily_channel_autobuild(
                        bot_token=bot_token,
                        chat_ids=daily_recipients,
                        per_channel=per_ch,
                        config_path=config_path,
                        pending_file=pending_file,
                        headless=headless,
                    )
                except Exception as exc:
                    print_substep(f"Lỗi tự dựng hằng ngày: {exc}", style="red")
                    if chat_id:
                        try:
                            client.send_message(chat_id, f"⚠️ Lỗi tự dựng hằng ngày: {exc}")
                        except Exception:
                            pass
                finally:
                    update_state(active_job=None, last_finished_at=int(time.time()))
            else:
                print_substep(
                    f"Đến giờ hẹn quét Trend hằng ngày → đang gửi tới {len(daily_recipients)} người..."
                )
                update_state(
                    active_job={
                        "type": "daily",
                        "label": "Quét Trend hằng ngày",
                        "started_at": int(time.time()),
                    }
                )
                try:
                    topic = str(cfg.get("telegram_topic", "all"))
                    limit = int(cfg.get("telegram_limit", 5))
                    blocked_words = [
                        str(w).strip() for w in cfg.get("blocked_words", []) if str(w).strip()
                    ]
                    custom_kws = [
                        str(k).strip() for k in cfg.get("telegram_keywords", []) if str(k).strip()
                    ] or None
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
                            print_substep(
                                f"Không gửi được cho {target_cid}: {sub_exc}", style="yellow"
                            )
                except Exception as exc:
                    print_substep(f"Lỗi quét lịch hằng ngày: {exc}", style="red")
                    if chat_id:
                        try:
                            client.send_message(
                                chat_id, f"⚠️ Lỗi khi chạy Trend Agent hằng ngày: {exc}"
                            )
                        except Exception:
                            pass
                finally:
                    update_state(active_job=None, last_finished_at=int(time.time()))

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
                sender_user = (
                    (msg.get("from") or {}).get("username")
                    or (msg.get("chat") or {}).get("username")
                    or ""
                )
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
                    subs_list = [
                        str(s).strip() for s in state.get("subscribers", []) if str(s).strip()
                    ]
                    if sender_chat_id not in subs_list:
                        subs_list.append(sender_chat_id)
                        state["subscribers"] = subs_list
                        _save_json_dict(state_file, state)
                    client.send_message(
                        sender_chat_id,
                        "✅ Đã đăng nhập &amp; kết nối Bot thành công!\n"
                        f"• Chat ID của bạn: <code>{sender_chat_id}</code>\n"
                        "• Tự động dựng sẵn cả 2 kênh:\n"
                        "  <code>/auto</code> — Tự quét &amp; dựng sẵn 1 TikTok + 1 YouTube Shorts gửi về đây\n"
                        "  <code>/auto 2</code> — Dựng sẵn 2 TikTok + 2 YouTube Shorts\n"
                        "• Chia theo kênh riêng (duyệt bài):\n"
                        "  <code>/tiktok</code> — Quét chủ đề chuẩn TikTok (@tiemnhameo.rcm)\n"
                        "  <code>/ytb</code> — Quét tâm sự/công sở/tài chính chuẩn YouTube Shorts (@nhameochill)\n"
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
                        "• <b>Kể chuyện &amp; Thảo luận Đa nguồn (Reddit • Facebook • Confession):</b>\n"
                        "  <code>/reddit [confession|relationship|work|money|vietnam]</code> — Quét truyện/thảo luận Reddit hot\n"
                        "  <code>/story [sub] &lt;link hoặc đoạn text tâm sự&gt;</code> — Dựng từ Reddit, Facebook hoặc text copy từ hội nhóm (thêm <code>sub</code> để làm kiểu phụ đề ASMR!)\n"
                        "  Hoặc dán thẳng <b>link Reddit / Facebook / Threads</b> vào đây!\n"
                        "• <b>Quản lý kho video:</b>\n"
                        "  <code>/list</code> (hoặc <code>/kho</code>) — Báo cáo video <b>chưa đăng / đã đăng</b> (có <code>/list chuadang</code>, <code>/list dadang</code>)\n"
                        "  <code>/phantichtiktok</code> — Phân tích TikTok Studio &amp; gợi ý video hợp tệp nhất\n"
                        "• <code>/sanbg mô tả [số clip]</code> — Săn thêm video nền sạch (vd: <code>/sanbg pha matcha 5</code>)\n"
                        "• <b>Trợ lý trả lời comment (an toàn 100%):</b>\n"
                        "  <code>/reply nội dung bình luận</code> — Gợi ý 3 kiểu trả lời giọng Mèo bấm-là-copy\n"
                        "  Hoặc <b>gửi thẳng ảnh chụp bình luận TikTok/YouTube</b> vào đây để AI đọc &amp; soạn sẵn!\n"
                        "• <b>Dạy &amp; nuôi bộ nhớ Agent:</b>\n"
                        "  <code>/teach &lt;ghi chú gu/quy tắc&gt;</code> — Lưu quy tắc dài hạn cho Agent\n"
                        "  <code>/memory</code> (hoặc <code>/nho</code>) — Xem những gì Agent đã học từ 👍/👎\n"
                        "• <b>Báo cáo &amp; Bán hàng (Toolmmo Studio):</b>\n"
                        "  <code>/baocao</code> — Báo cáo kho video + doanh thu + bộ nhớ Agent (tự gửi 08:30 &amp; 21:00)\n"
                        "  <code>/doanhthu</code> — Kiểm tra đơn hàng &amp; doanh thu Key Toolmmo Studio\n"
                        "• <b>Đăng đa kênh qua Buffer API (non-tech):</b>\n"
                        "  <code>/buffer</code> — Kiểm tra kết nối &amp; danh sách kênh Buffer\n"
                        "  <code>/bufferpost &lt;channel_id&gt; | &lt;link_mp4&gt; | &lt;caption&gt;</code> — Đẩy video vào Buffer\n"
                        "• <b>Khử mùi AI &amp; Radar xu hướng:</b>\n"
                        "  <code>/humanize &lt;đoạn text&gt;</code> — Viết lại tự nhiên như người (lọc văn AI)\n"
                        "  <code>/radar</code> — Top chủ đề hot đang hợp gu từ Bộ nhớ Agent\n"
                        "• <b>Sửa code từ xa (Codex CLI — chỉ chủ sở hữu):</b>\n"
                        "  <code>/code &lt;yêu cầu sửa code&gt;</code> — Tạo branch riêng, chạy test &amp; đẩy lên GitHub\n"
                        "• <b>Story2D Studio (hoạt hình 2D kiểu Hồ Sơ Ma):</b>\n"
                        "  <code>/2d &lt;tiêu đề&gt; | &lt;phụ đề&gt; | &lt;kịch bản&gt;</code> — Render video 2D dọc gửi thẳng về đây\n"
                        "• Hoặc dán trực tiếp link Threads để dựng video + nhận bộ copy TikTok/YouTube + Bình luận ghim!",
                    )
                elif text.startswith("/phantichtiktok") or text.startswith("/phantich"):
                    from threads.channel_config import get_channel_branding
                    from threads.tiktok_analytics_agent import (
                        analyze_tiktok_channel,
                        format_tiktok_insights_telegram,
                        recommend_next_videos,
                    )

                    client.send_message(
                        sender_chat_id,
                        "📊 Đang kết nối TikTok Studio / kênh để phân tích chỉ số và lọc video hợp tệp nhất...",
                    )
                    cdp_url = str(cfg.get("cdp_url") or "http://127.0.0.1:9222").strip()
                    tt_handle = get_channel_branding(cfg)["tiktok_handle"]
                    try:
                        insights = analyze_tiktok_channel(cdp_url=cdp_url, handle=tt_handle)
                        recs = recommend_next_videos(insights=insights, limit=5)
                        client.send_message(
                            sender_chat_id, format_tiktok_insights_telegram(insights, recs)
                        )
                    except Exception as exc:
                        client.send_message(
                            sender_chat_id,
                            f"❌ Lỗi phân tích TikTok: <code>{html.escape(str(exc)[:220])}</code>",
                        )
                elif text.startswith("/auto"):
                    parts = text.split(maxsplit=1)
                    per_ch = int(cfg.get("telegram_daily_per_channel", 1) or 1)
                    if len(parts) > 1 and parts[1].strip().isdigit():
                        per_ch = max(1, min(3, int(parts[1].strip())))
                    print_step(
                        f"[Telegram] Chạy /auto dựng sẵn {per_ch} TikTok + {per_ch} YouTube cho {sender_chat_id}..."
                    )
                    update_state(
                        active_job={
                            "type": "auto_channels",
                            "label": f"Tự dựng {per_ch} TT + {per_ch} YTB",
                            "started_at": int(time.time()),
                        }
                    )
                    try:
                        run_daily_channel_autobuild(
                            bot_token=str(cfg.get("telegram_bot_token", "")).strip(),
                            chat_ids=[sender_chat_id],
                            per_channel=per_ch,
                            config_path=config_path,
                            pending_file=pending_file,
                            headless=headless,
                        )
                    except Exception as exc:
                        print_substep(f"❌ Lỗi /auto: {exc}", style="red")
                        client.send_message(sender_chat_id, f"❌ Lỗi tự dựng video: {exc}")
                    finally:
                        update_state(active_job=None, last_finished_at=int(time.time()))
                elif text.startswith(
                    ("/trend", "/quet", "/tiktok", "/tt", "/ytb", "/youtube", "/shorts")
                ):
                    ch_target, req_topic, req_kws = parse_channel_command(text)
                    if not ch_target:
                        req_topic, req_kws = parse_telegram_trend_query(
                            text,
                            default_topic=str(cfg.get("telegram_topic", "all")),
                        )
                    label_desc = (
                        f"từ khoá: {', '.join(req_kws)}"
                        if req_kws
                        else TREND_TOPICS.get(req_topic, TREND_TOPICS["all"])["label"]
                    )
                    ch_prefix = (
                        f"[{CHANNEL_PRESETS[ch_target]['label']}] "
                        if ch_target in CHANNEL_PRESETS
                        else ""
                    )
                    client.send_message(
                        sender_chat_id,
                        f"🔎 Đang chạy Trend Agent {html.escape(ch_prefix)}quét [{html.escape(label_desc)}], đợi chút nhé...",
                    )
                    print_step(
                        f"[Telegram] Đang quét Trend {ch_prefix}[{label_desc}] theo lệnh của {sender_chat_id}..."
                    )
                    update_state(
                        active_job={
                            "type": "research",
                            "label": f"Quét Trend ({label_desc})",
                            "started_at": int(time.time()),
                        }
                    )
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
                            channel_target=ch_target,
                        )
                    except Exception as exc:
                        print_substep(f"❌ Quét trend lỗi: {exc}", style="red")
                        client.send_message(sender_chat_id, f"❌ Quét trend lỗi: {exc}")
                    finally:
                        update_state(active_job=None, last_finished_at=int(time.time()))
                elif text.startswith(("/list", "/kho", "/videos", "/report")):
                    parts = text.split(maxsplit=1)
                    arg = parts[1].strip().lower() if len(parts) > 1 else "unposted"
                    mode_map = {
                        "chuadang": "unposted",
                        "unposted": "unposted",
                        "dadang": "posted",
                        "posted": "posted",
                        "tiktok": "tiktok",
                        "tt": "tiktok",
                        "ytb": "youtube",
                        "youtube": "youtube",
                        "all": "all",
                    }
                    fmode = mode_map.get(arg, "unposted")
                    send_visual_publish_report(
                        client, sender_chat_id, filter_mode=fmode, page=0, per_page=6
                    )
                elif text.startswith("/del"):
                    parts = text.split(maxsplit=1)
                    target_key = parts[1].strip() if len(parts) > 1 else ""
                    if not target_key:
                        client.send_message(
                            sender_chat_id,
                            "Gõ <code>/del mã_hoặc_tên_file</code> để xoá video trong kho.",
                        )
                    else:
                        try:
                            dres = delete_rendered_video(target_key, delete_temp=True)
                            client.send_message(
                                sender_chat_id,
                                f"🗑️ Đã xoá <code>{html.escape(dres['name'])}</code> khỏi kho!",
                            )
                        except Exception as exc:
                            client.send_message(sender_chat_id, f"❌ Không xoá được: {exc}")
                elif text.startswith("/sanbg"):
                    raw_parts = text.split(maxsplit=1)
                    arg_str = raw_parts[1].strip() if len(raw_parts) > 1 else ""
                    hunt_count = 3
                    hunt_query = str(cfg.get("bg_video_preset", "") or "auto-cafe")
                    if arg_str:
                        tokens = arg_str.split()
                        if tokens and tokens[-1].isdigit():
                            hunt_count = max(1, min(10, int(tokens[-1])))
                            rest = " ".join(tokens[:-1]).strip()
                            if rest:
                                hunt_query = rest
                        else:
                            hunt_query = arg_str
                    client.send_message(
                        sender_chat_id,
                        f"🕵️ Đang cho Agent săn {hunt_count} clip nền sạch cho: <code>{html.escape(hunt_query)}</code>...",
                    )
                    print_step(f"[Telegram] Săn {hunt_count} clip nền ({hunt_query})...")
                    try:
                        hunt_res = hunt_background_videos(
                            style_or_prompt=hunt_query,
                            count=hunt_count,
                            pexels_api_key=str(cfg.get("pexels_api_key", "") or "").strip(),
                            pixabay_api_key=str(cfg.get("pixabay_api_key", "") or "").strip(),
                            portrait_only=bool(cfg.get("bg_hunt_portrait_only", False)),
                        )
                        names = hunt_res.get("names") or []
                        if names:
                            lines_msg = [
                                f"✅ Đã săn thêm <b>{len(names)}</b> clip sạch vào <code>assets/backgrounds/video/</code>:",
                                *[f"• <code>{html.escape(n)}</code>" for n in names],
                            ]
                            if hunt_res.get("rejected"):
                                lines_msg.append(
                                    f"⚠️ Đã lọc bỏ {len(hunt_res['rejected'])} clip lỗi/viền đen."
                                )
                            client.send_message(sender_chat_id, "\n".join(lines_msg))
                        else:
                            client.send_message(
                                sender_chat_id,
                                "❌ Không tìm thấy clip sạch phù hợp. Thử đổi mô tả khác (vd: <code>/sanbg pha matcha 5</code>) nhé!",
                            )
                    except Exception as exc:
                        client.send_message(sender_chat_id, f"❌ Săn clip nền lỗi: {exc}")
                elif text.startswith("/reddit") or re.match(r"^r/[A-Za-z0-9_]+$", text.strip()):
                    if text.startswith("/reddit"):
                        parts = text.split(maxsplit=1)
                        sub_arg = parts[1].strip() if len(parts) > 1 else "confession"
                    else:
                        sub_arg = text.strip()
                    client.send_message(
                        sender_chat_id,
                        f"🔴 Đang quét các bài kể chuyện &amp; thảo luận hay từ Reddit (<code>{html.escape(sub_arg)}</code>)...",
                    )
                    update_state(
                        active_job={
                            "type": "reddit_scan",
                            "label": f"Quét Reddit ({sub_arg})",
                            "started_at": int(time.time()),
                        }
                    )
                    try:
                        push_reddit_stories_to_telegram(
                            bot_token=str(cfg.get("telegram_bot_token", "")).strip(),
                            chat_id=sender_chat_id,
                            preset_or_sub=sub_arg,
                            limit=int(cfg.get("telegram_limit", 5)),
                            pending_file=pending_file,
                        )
                    except Exception as exc:
                        client.send_message(sender_chat_id, f"❌ Quét Reddit lỗi: {exc}")
                    finally:
                        update_state(active_job=None, last_finished_at=int(time.time()))
                elif text.startswith(("/story", "/kchuyen")):
                    raw_parts = text.split(maxsplit=1)
                    story_raw = raw_parts[1].strip() if len(raw_parts) > 1 else ""
                    story_style = "cards"
                    if story_raw.lower().startswith(("sub ", "subtitle ", "asmr ")):
                        story_style = "subtitle"
                        story_raw = (
                            story_raw.split(maxsplit=1)[1].strip()
                            if len(story_raw.split(maxsplit=1)) > 1
                            else ""
                        )
                    elif story_raw.lower() in ("sub", "subtitle", "asmr"):
                        story_style = "subtitle"
                        story_raw = ""
                    if not story_raw:
                        replied_msg = msg.get("reply_to_message") or {}
                        story_raw = str(
                            replied_msg.get("text") or replied_msg.get("caption") or ""
                        ).strip()
                    if not story_raw:
                        client.send_message(
                            sender_chat_id,
                            "📖 <b>Cách dựng video Kể chuyện Đa nguồn (Reddit • Facebook • Confession):</b>\n"
                            "• Dán link Reddit/Facebook/Threads: <code>/story https://...</code>\n"
                            "• Copy bài tâm sự nhóm Facebook dán thẳng: <code>/story Nội dung bài tâm sự...</code>\n"
                            "• Kiểu phụ đề ASMR (chữ ở dưới, nổi clip nền): thêm chữ <code>sub</code> ở đầu → <code>/story sub Nội dung hoặc link...</code>",
                        )
                    else:
                        client.send_message(
                            sender_chat_id,
                            f"📖 Đang xử lý nội dung ({'Phụ đề ASMR' if story_style == 'subtitle' else 'Thẻ chữ'}) &amp; dựng video...",
                        )
                        update_state(
                            active_job={
                                "type": "story_render",
                                "label": "Dựng video Kể chuyện Đa nguồn",
                                "started_at": int(time.time()),
                            }
                        )
                        try:
                            st_topic = "tam_su"
                            threads_obj, mp4_path = render_story_from_config(
                                source_input=story_raw,
                                config_path=config_path,
                                headless=headless,
                                style=story_style,
                                topic=st_topic,
                                explicit_channel="youtube" if story_style == "cards" else "tiktok",
                            )
                            top_cmts = [
                                {
                                    "author": c.get("comment_author", ""),
                                    "likes": c.get("comment_likes", 0),
                                    "text": c.get("comment_body", ""),
                                }
                                for c in threads_obj.get("comments", [])
                            ]
                            yt_res = _maybe_upload_video_to_youtube(
                                mp4_path=mp4_path,
                                title=threads_obj.get("thread_title", ""),
                                topic=st_topic,
                                author=threads_obj.get("thread_author", ""),
                                top_comments=top_cmts,
                                affiliate_research=None,
                                explicit_channel="youtube" if story_style == "cards" else "",
                                cfg=cfg,
                            )
                            _deliver_rendered_video_to_telegram(
                                client=client,
                                chat_id=sender_chat_id,
                                mp4_path=mp4_path,
                                title=threads_obj.get("thread_title", ""),
                                topic=st_topic,
                                author=threads_obj.get("thread_author", ""),
                                top_comments=top_cmts,
                                threads_comments=threads_obj.get("comments", []),
                                explicit_channel="youtube" if story_style == "cards" else "tiktok",
                                yt_upload_result=yt_res,
                            )
                        except Exception as exc:
                            client.send_message(
                                sender_chat_id, f"❌ Lỗi dựng video kể chuyện: {exc}"
                            )
                        finally:
                            update_state(active_job=None, last_finished_at=int(time.time()))
                elif re.search(
                    r"https?://(?:www\.|old\.|np\.)?reddit\.com/|https?://redd\.it/|https?://(?:www\.|m\.|mbasic\.)?(?:facebook\.com|fb\.watch|fb\.com)/",
                    text,
                    re.IGNORECASE,
                ):
                    match = re.search(r"https?://\S+", text)
                    if match:
                        src_url = match.group(0)
                        client.send_message(
                            sender_chat_id,
                            f"📖 Đang lấy bài viết &amp; dựng video kể chuyện từ link:\n{src_url}",
                        )
                        update_state(
                            active_job={
                                "type": "story_render",
                                "label": "Dựng video từ Reddit/Facebook",
                                "url": src_url,
                                "started_at": int(time.time()),
                            }
                        )
                        try:
                            threads_obj, mp4_path = render_story_from_config(
                                source_input=src_url,
                                config_path=config_path,
                                headless=headless,
                                style="cards",
                                topic="tam_su",
                                explicit_channel="youtube",
                            )
                            top_cmts = [
                                {
                                    "author": c.get("comment_author", ""),
                                    "likes": c.get("comment_likes", 0),
                                    "text": c.get("comment_body", ""),
                                }
                                for c in threads_obj.get("comments", [])
                            ]
                            yt_res = _maybe_upload_video_to_youtube(
                                mp4_path=mp4_path,
                                title=threads_obj.get("thread_title", ""),
                                topic="tam_su",
                                author=threads_obj.get("thread_author", ""),
                                top_comments=top_cmts,
                                affiliate_research=None,
                                explicit_channel="youtube",
                                cfg=cfg,
                            )
                            _deliver_rendered_video_to_telegram(
                                client=client,
                                chat_id=sender_chat_id,
                                mp4_path=mp4_path,
                                title=threads_obj.get("thread_title", ""),
                                topic="tam_su",
                                author=threads_obj.get("thread_author", ""),
                                top_comments=top_cmts,
                                threads_comments=threads_obj.get("comments", []),
                                explicit_channel="youtube",
                                yt_upload_result=yt_res,
                            )
                        except Exception as exc:
                            client.send_message(
                                sender_chat_id, f"❌ Không lấy/dựng được bài từ link: {exc}"
                            )
                        finally:
                            update_state(active_job=None, last_finished_at=int(time.time()))
                elif text.startswith(("/teach", "/day")):
                    from threads.agent_memory import add_lesson, format_memory_telegram

                    parts = text.split(maxsplit=1)
                    note = parts[1].strip() if len(parts) > 1 else ""
                    if not note:
                        client.send_message(
                            sender_chat_id,
                            "ℹ️ Cách dùng: <code>/teach ưu tiên bài tâm sự công sở dưới 90s, né chủ đề chính trị</code>",
                        )
                    else:
                        add_lesson(note)
                        client.send_message(
                            sender_chat_id,
                            f"🧠 Đã ghi nhớ: <i>{html.escape(note)}</i>\n\n{format_memory_telegram()}",
                        )
                elif text.startswith(("/memory", "/nho")):
                    from threads.agent_memory import format_memory_telegram

                    client.send_message(sender_chat_id, format_memory_telegram())
                elif text.startswith(("/baocao", "/hub")):
                    from threads.agent_skills import build_daily_hub_report

                    pub_rep = build_publish_report_summary()
                    client.send_message(
                        sender_chat_id, build_daily_hub_report(cfg, publish_report=pub_rep)
                    )
                elif text.startswith(("/doanhthu", "/sales")):
                    from threads.agent_skills import format_sales_telegram

                    client.send_message(sender_chat_id, format_sales_telegram(cfg))
                elif text.startswith("/bufferpost"):
                    from threads.buffer_uploader import (
                        create_buffer_video_post,
                        resolve_buffer_api_key,
                    )

                    raw_arg = text.split(maxsplit=1)[1] if len(text.split(maxsplit=1)) > 1 else ""
                    parts_bp = [p.strip() for p in raw_arg.split("|", 2)]
                    if len(parts_bp) < 3 or not all(parts_bp):
                        client.send_message(
                            sender_chat_id,
                            "ℹ️ Cú pháp: <code>/bufferpost &lt;channel_id&gt; | &lt;link_mp4_cong_khai&gt; | &lt;caption&gt;</code>",
                        )
                    else:
                        try:
                            post = create_buffer_video_post(
                                api_key=resolve_buffer_api_key(cfg),
                                channel_id=parts_bp[0],
                                video_url=parts_bp[1],
                                text=parts_bp[2],
                            )
                            client.send_message(
                                sender_chat_id,
                                f"✅ Đã đẩy video vào Buffer!\n• Post ID: <code>{html.escape(str(post.get('id') or ''))}</code>\n• Trạng thái: <code>{html.escape(str(post.get('status') or 'queued'))}</code>",
                            )
                        except Exception as exc:
                            client.send_message(
                                sender_chat_id,
                                f"❌ Lỗi Buffer: <code>{html.escape(str(exc)[:220])}</code>",
                            )
                elif text.startswith("/buffer"):
                    from threads.buffer_uploader import format_buffer_status_telegram

                    client.send_message(sender_chat_id, format_buffer_status_telegram(cfg))
                elif text.startswith(("/humanize", "/muot")):
                    from threads.humanizer import humanize_vi

                    raw_txt = text.split(maxsplit=1)[1] if len(text.split(maxsplit=1)) > 1 else ""
                    if not raw_txt.strip():
                        client.send_message(
                            sender_chat_id,
                            "ℹ️ Cách dùng: <code>/humanize &lt;đoạn caption hoặc hook&gt;</code>",
                        )
                    else:
                        client.send_message(
                            sender_chat_id,
                            f"✍️ <b>Bản tự nhiên hơn:</b>\n\n{html.escape(humanize_vi(raw_txt))}",
                        )
                elif text.startswith("/radar"):
                    from threads.agent_skills import build_trend_radar_telegram

                    client.send_message(sender_chat_id, build_trend_radar_telegram())
                elif text.startswith(("/2d", "/story2d")):
                    from threads.story2d_skill import (
                        check_story2d_readiness,
                        format_story2d_not_ready,
                        parse_2d_command,
                        render_story2d_video,
                    )

                    raw_2d = text.split(maxsplit=1)[1] if len(text.split(maxsplit=1)) > 1 else ""
                    parsed_2d = parse_2d_command(raw_2d)
                    if not parsed_2d["script"]:
                        st_2d = check_story2d_readiness()
                        client.send_message(
                            sender_chat_id,
                            (
                                "👻 <b>Story2D Studio sẵn sàng!</b>\nCú pháp: <code>/2d ĐÊM THỨ HAI. | BÓNG ĐÈN | Kịch bản...</code>"
                                if st_2d["ok"]
                                else format_story2d_not_ready(st_2d)
                            ),
                        )
                    else:
                        client.send_message(
                            sender_chat_id,
                            f"👻 Đang render video 2D <b>{html.escape(parsed_2d['title'])}</b>...",
                        )
                        res_2d = render_story2d_video(
                            title=parsed_2d["title"],
                            subtitle=parsed_2d["subtitle"],
                            script=parsed_2d["script"],
                        )
                        if not res_2d.get("ok"):
                            err = str(res_2d.get("error") or "Lỗi không rõ.")
                            client.send_message(
                                sender_chat_id,
                                err if res_2d.get("html") else f"❌ {html.escape(err)}",
                            )
                        else:
                            client.send_video(
                                sender_chat_id,
                                Path(res_2d["path"]),
                                caption=f"👻 <b>{html.escape(parsed_2d['title'])}</b>\n<i>{html.escape(parsed_2d['subtitle'])}</i>",
                            )
                elif text.startswith("/code"):
                    from threads.code_agent import (
                        check_codex_readiness,
                        format_readiness_error,
                        run_codex_task,
                    )

                    if bool(cfg.get("telegram_public_mode", True)):
                        client.send_message(
                            sender_chat_id,
                            "⛔ Chặn lệnh <code>/code</code> khi chế độ công khai đang bật.",
                        )
                    else:
                        task_prompt = (
                            text.split(maxsplit=1)[1].strip()
                            if len(text.split(maxsplit=1)) > 1
                            else ""
                        )
                        if not task_prompt:
                            st = check_codex_readiness()
                            client.send_message(
                                sender_chat_id,
                                (
                                    "🧑‍💻 <b>Codex Agent sẵn sàng!</b>\nCú pháp: <code>/code &lt;yêu cầu sửa code&gt;</code>"
                                    if st["ok"]
                                    else format_readiness_error(st)
                                ),
                            )
                        else:
                            client.send_message(
                                sender_chat_id,
                                f"🧑‍💻 Đang giao Codex sửa trên nhánh mới:\n<i>{html.escape(task_prompt[:240])}</i>\n(Sẽ báo diff + kết quả test khi xong...)",
                            )
                            res = run_codex_task(task_prompt)
                            if not res.get("ok"):
                                err = str(res.get("error") or "Lỗi không rõ.")
                                client.send_message(
                                    sender_chat_id,
                                    err if res.get("html") else f"❌ {html.escape(err)}",
                                )
                            else:
                                test_badge = (
                                    "✅ PASS" if res.get("tests_passed") else "⚠️ CÓ LỖI TEST"
                                )
                                push_badge = (
                                    f"✅ Đã push nhánh <code>{html.escape(res['branch'])}</code>"
                                    if res.get("pushed")
                                    else "⚠️ Chưa push được nhánh"
                                )
                                client.send_message(
                                    sender_chat_id,
                                    f"🧑‍💻 <b>Codex hoàn tất!</b>\n"
                                    f"• Repo: <code>{html.escape(res['repo'])}</code>\n"
                                    f"• Nhánh: {push_badge}\n"
                                    f"• Test: {test_badge}\n"
                                    f"<pre>{html.escape(res.get('diff_stat') or '')}</pre>",
                                )
                elif text.startswith(("/reply", "/rep")):
                    raw_parts = text.split(maxsplit=1)
                    body_txt = raw_parts[1].strip() if len(raw_parts) > 1 else ""
                    replied_msg = msg.get("reply_to_message") or {}
                    reply_ctx = str(
                        replied_msg.get("text") or replied_msg.get("caption") or ""
                    ).strip()
                    if not body_txt:
                        client.send_message(
                            sender_chat_id,
                            "🐾 <b>Cách dùng trợ lý trả lời comment:</b>\n"
                            "• Gõ: <code>/reply nội dung bình luận</code>\n"
                            "• Kèm chủ đề video: <code>/reply máy đọc sách | bình luận...</code>\n"
                            "• Nhanh nhất: <b>gửi thẳng ảnh chụp màn hình bình luận TikTok/YouTube</b> vào đây để Mèo tự đọc và soạn sẵn hết cho bạn!",
                        )
                    else:
                        video_ctx = reply_ctx
                        cmt_input = body_txt
                        if "|" in body_txt:
                            left_ctx, right_cmt = body_txt.split("|", 1)
                            if right_cmt.strip():
                                video_ctx = f"{left_ctx.strip()}\n{reply_ctx}".strip()
                                cmt_input = right_cmt.strip()
                        try:
                            res_entry = suggest_comment_replies(
                                comment_text=cmt_input,
                                video_context=video_ctx,
                                channel="tiktok",
                                ai_provider=str(cfg.get("ai_spellcheck_provider", "none") or "none"),
                                ai_api_key=str(cfg.get("ai_spellcheck_api_key", "") or "").strip()
                                or None,
                                ai_model=str(cfg.get("ai_spellcheck_model", "") or "").strip()
                                or None,
                            )
                            client.send_message(
                                sender_chat_id,
                                format_telegram_reply_suggestions([res_entry]),
                            )
                        except Exception as exc:
                            client.send_message(sender_chat_id, f"❌ Lỗi gợi ý bình luận: {exc}")
                elif msg.get("photo") or (
                    isinstance(msg.get("document"), dict)
                    and str((msg.get("document") or {}).get("mime_type") or "").startswith("image/")
                ):
                    photos = msg.get("photo") or []
                    doc = msg.get("document") or {}
                    target_fid = (
                        str(photos[-1]["file_id"]) if photos else str(doc.get("file_id") or "")
                    )
                    if target_fid:
                        replied_msg = msg.get("reply_to_message") or {}
                        reply_ctx = str(
                            replied_msg.get("text") or replied_msg.get("caption") or ""
                        ).strip()
                        img_cap = (msg.get("caption") or "").strip()
                        qc_sessions = _load_qc_sessions()
                        qc_sess = qc_sessions.get(sender_chat_id)
                        if qc_sess and not img_cap.startswith(("/reply", "/rep")):
                            try:
                                img_bytes, _ = client.download_file_bytes(target_fid)
                                rev_dir = Path("assets/temp/tg_qc_reviews")
                                rev_dir.mkdir(parents=True, exist_ok=True)
                                rev_path = rev_dir / f"rev_{int(time.time()*1000)}.jpg"
                                rev_path.write_bytes(img_bytes)
                                qc_sess.setdefault("reviews", []).append(
                                    {
                                        "image": str(rev_path),
                                        "text": img_cap or "Đánh giá 5 sao từ khách đã mua hàng.",
                                    }
                                )
                                qc_sessions[sender_chat_id] = qc_sess
                                _save_qc_sessions(qc_sessions)
                                n_rev = len(qc_sess["reviews"])
                                client.send_message(
                                    sender_chat_id,
                                    f"✅ Đã lưu ảnh đánh giá 5 sao <b>#{n_rev}</b> cho video Q/C!\n"
                                    "Gửi thêm ảnh feedback (tối đa 4 ảnh) hoặc gửi <b>link sản phẩm TikTok Shop (<code>vt.tiktok.com/...</code>)</b> để bot bắt đầu dựng <b>📢 Video Q/C</b> nhé!",
                                )
                            except Exception as exc:
                                client.send_message(
                                    sender_chat_id, f"❌ Lỗi lưu ảnh feedback: {exc}"
                                )
                            continue
                        if img_cap.startswith(("/reply", "/rep")):
                            img_cap = (
                                img_cap.split(maxsplit=1)[1].strip()
                                if len(img_cap.split(maxsplit=1)) > 1
                                else ""
                            )
                        combined_ctx = "\n".join(p for p in (img_cap, reply_ctx) if p).strip()
                        client.send_message(
                            sender_chat_id,
                            "👀 Mèo đang đọc các bình luận trong ảnh và soạn sẵn câu trả lời...",
                        )
                        try:
                            img_bytes, img_mime = client.download_file_bytes(target_fid)
                            items = suggest_replies_from_screenshot(
                                image_bytes=img_bytes,
                                mime_type=img_mime,
                                video_context=combined_ctx,
                                channel="tiktok",
                                ai_api_key=str(cfg.get("ai_spellcheck_api_key", "") or "").strip()
                                or None,
                                ai_model=str(cfg.get("ai_spellcheck_model", "") or "").strip()
                                or None,
                            )
                            client.send_message(
                                sender_chat_id,
                                format_telegram_reply_suggestions(
                                    items,
                                    header_label="📸 <b>ĐỌC ẢNH BÌNH LUẬN — CHẠM KHUNG ĐỂ COPY</b>",
                                ),
                            )
                        except Exception as exc:
                            client.send_message(
                                sender_chat_id, f"❌ Chưa đọc được ảnh bình luận: {exc}"
                            )
                elif text.lower().startswith("/huyqc"):
                    qc_sessions = _load_qc_sessions()
                    qc_sessions.pop(sender_chat_id, None)
                    _save_qc_sessions(qc_sessions)
                    client.send_message(sender_chat_id, "🗑️ Đã huỷ phiên làm Video Q/C đang chờ.")
                elif text.lower().startswith("/qc") and _find_link(text, THREADS_HOSTS):
                    thread_link = _find_link(text, THREADS_HOSTS)
                    if thread_link:
                        _start_qc_session_for_thread(
                            client=client,
                            chat_id=sender_chat_id,
                            thread_url=thread_link,
                            cfg=cfg,
                            headless=headless,
                        )
                elif _find_link(text, ("vt.tiktok.com",)) or _find_link(
                    text, ("tiktok.com",), "/view/product/"
                ):
                    product_link = _find_link(text, ("vt.tiktok.com",)) or _find_link(
                        text, ("tiktok.com",), "/view/product/"
                    )
                    qc_sessions = _load_qc_sessions()
                    qc_sess = qc_sessions.get(sender_chat_id)
                    if product_link and qc_sess and qc_sess.get("thread_url"):
                        prod_url = product_link
                        client.send_message(
                            sender_chat_id,
                            "🛒 Đã nhận link sản phẩm TikTok Shop! Đang tự lấy ảnh 800×800 và dựng <b>📢 Video Q/C</b>...",
                        )
                        try:
                            og = _resolve_tiktok_product_og_info(prod_url)
                            p_title = og.get("title") or qc_sess.get("product_name") or ""
                            p_img = og.get("image") or ""
                            revs_json = json.dumps(qc_sess.get("reviews") or [], ensure_ascii=False)
                            threads_obj, mp4_path = render_video_from_config(
                                qc_sess["thread_url"],
                                config_path=config_path,
                                headless=headless,
                                explicit_channel="tiktok",
                                video_goal="affiliate_reviews",
                                product_url=prod_url,
                                product_image=p_img,
                                product_title=p_title,
                                extra_reviews_json=revs_json,
                            )
                            _deliver_rendered_video_to_telegram(
                                client=client,
                                chat_id=sender_chat_id,
                                mp4_path=mp4_path,
                                title=threads_obj.get("thread_title", ""),
                                topic="affiliate",
                                author=threads_obj.get("thread_author", ""),
                                top_comments=[
                                    {"text": c.get("comment_body", "")}
                                    for c in threads_obj.get("comments", [])
                                ],
                                threads_comments=threads_obj.get("comments", []),
                                explicit_channel="tiktok",
                                thread_url=qc_sess["thread_url"],
                            )
                            qc_sessions.pop(sender_chat_id, None)
                            _save_qc_sessions(qc_sessions)
                        except Exception as exc:
                            client.send_message(sender_chat_id, f"❌ Lỗi dựng Video Q/C: {exc}")
                    elif product_link:
                        client.send_message(
                            sender_chat_id,
                            "ℹ️ Để làm <b>📢 Video Q/C</b>, bạn gửi trước lệnh:\n<code>/qc https://www.threads.com/...</code>\nBot sẽ đọc tên SP gợi ý từ khoá, rồi bạn gửi lại link TikTok Shop này nhé!",
                        )
                elif _find_link(text, THREADS_HOSTS):
                    url = _find_link(text, THREADS_HOSTS)
                    if url:
                        client.send_message(sender_chat_id, f"🎬 Đang dựng video từ link:\n{url}")
                        print_step(f"[Telegram] Bắt đầu dựng video từ link: {url}")
                        update_state(
                            active_job={
                                "type": "render",
                                "label": "Dựng video từ link Telegram",
                                "url": url,
                                "started_at": int(time.time()),
                            }
                        )
                        try:
                            threads_obj, mp4_path = (
                                render_fn(url)
                                if render_fn
                                else render_video_from_config(
                                    url, config_path=config_path, headless=headless
                                )
                            )
                            yt_res = _maybe_upload_video_to_youtube(
                                mp4_path=mp4_path,
                                title=threads_obj.get("thread_title", ""),
                                topic=str(cfg.get("telegram_topic", "all")),
                                author=threads_obj.get("thread_author", ""),
                                top_comments=[
                                    {"text": c.get("comment_body", "")}
                                    for c in threads_obj.get("comments", [])
                                ],
                                affiliate_research=None,
                                explicit_channel="",
                                cfg=cfg,
                            )
                            _deliver_rendered_video_to_telegram(
                                client=client,
                                chat_id=sender_chat_id,
                                mp4_path=mp4_path,
                                title=threads_obj.get("thread_title", ""),
                                topic=str(cfg.get("telegram_topic", "all")),
                                author=threads_obj.get("thread_author", ""),
                                top_comments=[
                                    {"text": c.get("comment_body", "")}
                                    for c in threads_obj.get("comments", [])
                                ],
                                threads_comments=threads_obj.get("comments", []),
                                yt_upload_result=yt_res,
                            )
                            print_substep(
                                f"✅ Đã dựng & gửi video qua Telegram: {mp4_path.name}",
                                style="bold green",
                            )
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

                if cb_data.startswith("mem:"):
                    from threads.agent_memory import record_feedback

                    parts = cb_data.split(":", 2)
                    kind = parts[1] if len(parts) > 1 else "like"
                    pid_val = parts[2] if len(parts) > 2 else ""
                    mp4_path = find_video_by_id_or_stem(pid_val) if pid_val else None
                    label = mp4_path.stem.replace("_", " ") if mp4_path else pid_val
                    if mp4_path:
                        src_json = mp4_path.with_suffix(".source.json")
                        if src_json.is_file():
                            try:
                                meta = json.loads(src_json.read_text(encoding="utf-8"))
                                label = str(meta.get("thread_title") or label)
                            except Exception:
                                pass
                    record_feedback(kind=kind, label=label)
                    toast = (
                        "👍 Đã lưu gu ngon vào bộ nhớ Agent!"
                        if kind == "like"
                        else "👎 Đã ghi nhớ để né dạng bài này!"
                    )
                    client.answer_callback_query(cb_id, toast)
                    continue

                if cb_data.startswith("skip:"):
                    client.answer_callback_query(cb_id, "⏭️ Đã bỏ qua bài này.")
                    if cb_msg_id:
                        try:
                            client.edit_reply_markup(
                                cb_chat_id,
                                int(cb_msg_id),
                                {
                                    "inline_keyboard": [
                                        [{"text": "⏭️ Đã bỏ qua", "callback_data": "noop"}]
                                    ]
                                },
                            )
                        except Exception:
                            pass
                    continue

                if cb_data.startswith("fbup:"):
                    stem_or_id = cb_data.split(":", 1)[1].strip()
                    mp4_path = find_video_by_id_or_stem(stem_or_id)
                    if not mp4_path or not mp4_path.is_file():
                        client.answer_callback_query(
                            cb_id, "Không tìm thấy file video để upload.", show_alert=True
                        )
                        continue
                    from threads.facebook_uploader import (
                        has_facebook_auth,
                        upload_facebook_reel,
                    )

                    if not has_facebook_auth(cfg):
                        client.answer_callback_query(
                            cb_id,
                            "Chưa cấu hình Facebook Page ID / Token! Vào Web GUI → Facebook Reels để nhập trước nhé.",
                            show_alert=True,
                        )
                        continue
                    client.answer_callback_query(
                        cb_id, f"⏳ Đang đẩy {mp4_path.name} lên Facebook Reels..."
                    )
                    post_id = extract_post_id_from_stem(mp4_path.stem)
                    tdata = _load_json_dict(Path("assets/temp") / post_id / "threads_data.json")
                    title_raw = str(tdata.get("thread_title") or mp4_path.stem)
                    cmts_raw = [
                        {"text": str(c.get("comment_body") or "")}
                        for c in (tdata.get("comments") or [])
                        if isinstance(c, dict)
                    ]
                    kit = build_social_post_kit(
                        title=title_raw, top_comments=cmts_raw, explicit_channel="tiktok"
                    )
                    try:
                        fb_res = upload_facebook_reel(
                            video_path=mp4_path,
                            caption=kit.get("facebook_caption") or kit["tiktok_caption"],
                            tags=kit.get("facebook_hashtags") or ["#reelsfb", "#tiemnhameo"],
                            privacy_mode=str(cfg.get("fb_privacy_mode", "schedule") or "schedule"),
                            schedule_hhmm=str(cfg.get("fb_schedule_time", "20:00") or "20:00"),
                            cfg=cfg,
                        )
                        msg_lines = [
                            f"✅ <b>Đã đẩy {html.escape(mp4_path.name)} lên Facebook Reels!</b>",
                            f"• Chế độ: <code>{html.escape(str(fb_res.get('privacy_mode') or 'schedule'))}</code>",
                            f"• <a href=\"{html.escape(str(fb_res.get('studio_url') or 'https://business.facebook.com'))}\">Mở Facebook Reels</a>",
                        ]
                        if fb_res.get("note"):
                            msg_lines.append(f"<i>{html.escape(str(fb_res['note']))}</i>")
                        client.send_message(cb_chat_id, "\n".join(msg_lines))
                    except Exception as exc:
                        client.send_message(
                            cb_chat_id, f"❌ Upload Facebook Reels lỗi: {html.escape(str(exc))}"
                        )
                    continue

                if cb_data.startswith("ttup:"):
                    stem_or_id = cb_data.split(":", 1)[1].strip()
                    mp4_path = find_video_by_id_or_stem(stem_or_id)
                    if not mp4_path or not mp4_path.is_file():
                        client.answer_callback_query(
                            cb_id, "Không tìm thấy file video để upload.", show_alert=True
                        )
                        continue
                    from threads.tiktok_uploader import (
                        has_valid_tiktok_session,
                        upload_tiktok_video,
                    )

                    if not has_valid_tiktok_session() and not str(cfg.get("cdp_url") or "").strip():
                        client.answer_callback_query(
                            cb_id,
                            "Chưa kết nối TikTok Studio! Vào Web GUI → Kết nối TikTok (quét QR 1 lần) trước nhé.",
                            show_alert=True,
                        )
                        continue
                    client.answer_callback_query(
                        cb_id, f"⏳ Đang đẩy {mp4_path.name} lên TikTok Studio..."
                    )
                    post_id = extract_post_id_from_stem(mp4_path.stem)
                    tdata = _load_json_dict(Path("assets/temp") / post_id / "threads_data.json")
                    title_raw = str(tdata.get("thread_title") or mp4_path.stem)
                    cmts_raw = [
                        {"text": str(c.get("comment_body") or "")}
                        for c in (tdata.get("comments") or [])
                        if isinstance(c, dict)
                    ]
                    kit = build_social_post_kit(
                        title=title_raw, top_comments=cmts_raw, explicit_channel="tiktok"
                    )
                    try:
                        tt_res = upload_tiktok_video(
                            video_path=mp4_path,
                            caption=kit["tiktok_caption"],
                            tags=kit["hashtags"],
                            privacy_mode=str(cfg.get("tiktok_privacy_mode", "draft") or "draft"),
                            schedule_hhmm=str(cfg.get("tiktok_schedule_time", "20:00") or "20:00"),
                            headless=headless,
                            cfg=cfg,
                        )
                        msg_lines = [
                            f"✅ <b>Đã đẩy {html.escape(mp4_path.name)} lên TikTok Studio!</b>",
                            f"• Chế độ: <code>{html.escape(str(tt_res.get('privacy_mode') or 'draft'))}</code>",
                            f"• <a href=\"{html.escape(str(tt_res.get('studio_url') or 'https://www.tiktok.com/tiktokstudio/content'))}\">Mở TikTok Studio</a>",
                        ]
                        if tt_res.get("note"):
                            msg_lines.append(f"<i>{html.escape(str(tt_res['note']))}</i>")
                        client.send_message(cb_chat_id, "\n".join(msg_lines))
                    except Exception as exc:
                        client.send_message(
                            cb_chat_id, f"❌ Upload TikTok Studio lỗi: {html.escape(str(exc))}"
                        )
                    continue

                if cb_data.startswith("ytup:"):
                    stem_or_id = cb_data.split(":", 1)[1].strip()
                    mp4_path = find_video_by_id_or_stem(stem_or_id)
                    if not mp4_path or not mp4_path.is_file():
                        client.answer_callback_query(
                            cb_id, "Không tìm thấy file video để upload.", show_alert=True
                        )
                        continue
                    if not has_youtube_auth():
                        client.answer_callback_query(
                            cb_id,
                            "Chưa kết nối Google OAuth! Vào Web GUI → Kết nối YouTube trước nhé.",
                            show_alert=True,
                        )
                        continue
                    client.answer_callback_query(
                        cb_id, f"⏳ Đang upload {mp4_path.name} lên YouTube Studio..."
                    )
                    post_id = extract_post_id_from_stem(mp4_path.stem)
                    data_file = Path("assets/temp") / post_id / "threads_data.json"
                    tdata = _load_json_dict(data_file)
                    title_raw = str(tdata.get("thread_title") or mp4_path.stem)
                    cmts_raw = [
                        {"text": str(c.get("comment_body") or "")}
                        for c in (tdata.get("comments") or [])
                        if isinstance(c, dict)
                    ]
                    kit = build_social_post_kit(title=title_raw, top_comments=cmts_raw)
                    try:
                        yt_res = upload_video_to_youtube(
                            mp4_path=mp4_path,
                            title=kit["youtube_title"],
                            description=kit["youtube_description"],
                            tags=kit["hashtags"],
                            privacy_mode=str(
                                cfg.get("youtube_privacy_mode", "schedule") or "schedule"
                            ),
                            schedule_hhmm=str(cfg.get("youtube_schedule_time", "20:00") or "20:00"),
                            cfg=cfg,
                        )
                        pub_info = (
                            yt_res.get("publish_at") or yt_res.get("privacy_status") or "private"
                        )
                        msg_lines = [
                            f"✅ <b>Đã upload {html.escape(mp4_path.name)} lên YouTube Studio!</b>",
                            f"• Trạng thái / Lịch: <code>{html.escape(str(pub_info))}</code>",
                        ]
                        if yt_res.get("thumbnail_uploaded"):
                            msg_lines.append("• 🖼️ Đã tự gắn ảnh bìa Thumbnail")
                        if yt_res.get("studio_url"):
                            msg_lines.append(
                                f"• <a href=\"{html.escape(str(yt_res['studio_url']))}\">Mở ngay trong YouTube Studio</a>"
                            )
                        if yt_res.get("note"):
                            msg_lines.append(f"<i>{html.escape(str(yt_res['note']))}</i>")
                        client.send_message(cb_chat_id, "\n".join(msg_lines))
                        if cb_msg_id and yt_res.get("studio_url"):
                            try:
                                client.edit_reply_markup(
                                    cb_chat_id,
                                    int(cb_msg_id),
                                    {
                                        "inline_keyboard": [
                                            [
                                                {
                                                    "text": "✅ Đã đẩy lên YouTube Studio",
                                                    "url": str(yt_res["studio_url"]),
                                                }
                                            ]
                                        ]
                                    },
                                )
                            except Exception:
                                pass
                    except Exception as exc:
                        client.send_message(
                            cb_chat_id, f"❌ Upload YouTube lỗi: {html.escape(str(exc))}"
                        )
                    continue

                if cb_data.startswith("plist:"):
                    parts_cb = cb_data.split(":")
                    fmode = parts_cb[1].strip() if len(parts_cb) > 1 else "unposted"
                    pg = int(parts_cb[2]) if len(parts_cb) > 2 and parts_cb[2].isdigit() else 0
                    client.answer_callback_query(cb_id, "📊 Đang gửi danh sách kèm ảnh bìa...")
                    send_visual_publish_report(
                        client, cb_chat_id, filter_mode=fmode, page=pg, per_page=6
                    )
                    continue

                if cb_data.startswith("pub:"):
                    parts_cb = cb_data.split(":")
                    plat = parts_cb[1].strip() if len(parts_cb) > 1 else "tiktok"
                    stem = parts_cb[2].strip() if len(parts_cb) > 2 else ""
                    if not stem:
                        client.answer_callback_query(cb_id, "Thiếu mã video.", show_alert=True)
                        continue
                    res_pub = toggle_video_published(stem, platform=plat)
                    plat_name = "YouTube" if res_pub["platform"] == "youtube" else "TikTok"
                    status_lbl = (
                        f"ĐÃ ĐĂNG {plat_name}" if res_pub["posted"] else f"CHƯA ĐĂNG {plat_name}"
                    )
                    client.answer_callback_query(
                        cb_id, f"{'✅' if res_pub['posted'] else '⏳'} {stem}: {status_lbl}"
                    )
                    if cb_msg_id:
                        try:
                            old_kb = (
                                (cb_msg.get("reply_markup") or {}).get("inline_keyboard")
                            ) or []
                            new_kb: List[List[Dict[str, str]]] = []
                            for row in old_kb:
                                new_row: List[Dict[str, str]] = []
                                for btn in row:
                                    bdata = str(btn.get("callback_data") or "")
                                    if bdata == cb_data:
                                        lbl = (
                                            f"☑️ Đã đăng {plat_name} ({stem[:8]})"
                                            if res_pub["posted"]
                                            else f"✅ Đánh dấu đã đăng {plat_name}"
                                        )
                                        new_row.append({"text": lbl, "callback_data": bdata})
                                    else:
                                        new_row.append(btn)
                                new_kb.append(new_row)
                            if new_kb:
                                client.edit_reply_markup(
                                    cb_chat_id, int(cb_msg_id), {"inline_keyboard": new_kb}
                                )
                        except Exception:
                            pass
                    continue

                if cb_data.startswith("del:"):
                    stem_or_id = cb_data.split(":", 1)[1].strip()
                    try:
                        dres = delete_rendered_video(stem_or_id, delete_temp=True)
                        client.answer_callback_query(cb_id, f"🗑️ Đã xoá {dres['name']}!")
                        if cb_msg_id:
                            try:
                                client.edit_reply_markup(
                                    cb_chat_id,
                                    int(cb_msg_id),
                                    {
                                        "inline_keyboard": [
                                            [
                                                {
                                                    "text": f"🗑️ Đã xoá ({dres['post_id']})",
                                                    "callback_data": "noop",
                                                }
                                            ]
                                        ]
                                    },
                                )
                            except Exception:
                                pass
                    except Exception as exc:
                        client.answer_callback_query(cb_id, f"Lỗi xoá: {exc}", show_alert=True)
                    continue

                if cb_data.startswith("resend:"):
                    stem_or_id = cb_data.split(":", 1)[1].strip()
                    mp4_path = find_video_by_id_or_stem(stem_or_id)
                    if not mp4_path or not mp4_path.is_file():
                        client.answer_callback_query(
                            cb_id, f"Không thấy file {stem_or_id}.", show_alert=True
                        )
                        continue
                    client.answer_callback_query(
                        cb_id, f"📤 Đang gửi lại {mp4_path.name} qua Telegram..."
                    )
                    post_id = extract_post_id_from_stem(mp4_path.stem)
                    matched = next(
                        (
                            v
                            for v in list_tracked_videos()
                            if v["post_id"] == post_id or v["stem"] == mp4_path.stem
                        ),
                        {},
                    )
                    tdata = _load_json_dict(Path("assets/temp") / post_id / "threads_data.json")
                    top_cmts = [
                        {
                            "author": c.get("comment_author", ""),
                            "likes": c.get("comment_likes", 0),
                            "text": c.get("comment_body", ""),
                        }
                        for c in (tdata.get("comments") or [])
                        if isinstance(c, dict)
                    ]
                    try:
                        _deliver_rendered_video_to_telegram(
                            client=client,
                            chat_id=cb_chat_id,
                            mp4_path=mp4_path,
                            title=str(
                                matched.get("title") or tdata.get("thread_title") or mp4_path.stem
                            ),
                            topic=(
                                "tam_su" if matched.get("channel_hint") == "youtube" else "affiliate"
                            ),
                            author=str(matched.get("author") or tdata.get("thread_author") or ""),
                            top_comments=top_cmts,
                            threads_comments=tdata.get("comments") or [],
                            explicit_channel=str(matched.get("channel_hint") or ""),
                        )
                    except Exception as exc:
                        client.send_message(cb_chat_id, f"❌ Gửi lại video lỗi: {exc}")
                    continue

                if cb_data.startswith("rstory:"):
                    parts_cb = cb_data.split(":")
                    pid = parts_cb[1].strip() if len(parts_cb) > 1 else ""
                    st_style = parts_cb[2].strip() if len(parts_cb) > 2 else "cards"
                    pending = _load_json_dict(pending_file)
                    item = pending.get(pid)
                    if not item or not item.get("url"):
                        client.answer_callback_query(
                            cb_id,
                            "Không tìm thấy bài Reddit này (hãy /reddit lại).",
                            show_alert=True,
                        )
                        continue
                    client.answer_callback_query(
                        cb_id, f"⏳ Đang Việt hoá & dựng video ({st_style})..."
                    )
                    if cb_msg_id:
                        try:
                            client.edit_reply_markup(
                                cb_chat_id,
                                int(cb_msg_id),
                                {
                                    "inline_keyboard": [
                                        [
                                            {
                                                "text": f"⏳ Đang dựng ({st_style})...",
                                                "callback_data": "noop",
                                            }
                                        ]
                                    ]
                                },
                            )
                        except Exception:
                            pass
                    update_state(
                        active_job={
                            "type": "story_render",
                            "label": f"Dựng Reddit {pid}",
                            "started_at": int(time.time()),
                        }
                    )
                    try:
                        st_topic = str(item.get("topic") or "tam_su")
                        threads_obj, mp4_path = render_story_from_config(
                            source_input=str(item["url"]),
                            config_path=config_path,
                            headless=headless,
                            style=st_style,
                            topic=st_topic,
                            explicit_channel="youtube" if st_style == "cards" else "tiktok",
                        )
                        top_cmts = [
                            {
                                "author": c.get("comment_author", ""),
                                "likes": c.get("comment_likes", 0),
                                "text": c.get("comment_body", ""),
                            }
                            for c in threads_obj.get("comments", [])
                        ]
                        yt_res = _maybe_upload_video_to_youtube(
                            mp4_path=mp4_path,
                            title=threads_obj.get("thread_title", ""),
                            topic=st_topic,
                            author=threads_obj.get("thread_author", ""),
                            top_comments=top_cmts,
                            affiliate_research=None,
                            explicit_channel="youtube" if st_style == "cards" else "",
                            cfg=cfg,
                        )
                        _deliver_rendered_video_to_telegram(
                            client=client,
                            chat_id=cb_chat_id,
                            mp4_path=mp4_path,
                            title=threads_obj.get("thread_title", ""),
                            topic=st_topic,
                            author=threads_obj.get("thread_author", ""),
                            top_comments=top_cmts,
                            threads_comments=threads_obj.get("comments", []),
                            explicit_channel="youtube" if st_style == "cards" else "tiktok",
                            yt_upload_result=yt_res,
                        )
                        if cb_msg_id:
                            try:
                                client.edit_reply_markup(
                                    cb_chat_id,
                                    int(cb_msg_id),
                                    {
                                        "inline_keyboard": [
                                            [
                                                {
                                                    "text": f"✅ Đã dựng ({mp4_path.name})",
                                                    "callback_data": "noop",
                                                }
                                            ]
                                        ]
                                    },
                                )
                            except Exception:
                                pass
                    except Exception as exc:
                        client.send_message(cb_chat_id, f"❌ Dựng video Reddit lỗi: {exc}")
                    finally:
                        update_state(active_job=None, last_finished_at=int(time.time()))
                    continue

                if cb_data.startswith("qc:"):
                    pid = cb_data.split(":", 1)[1].strip()
                    pending = _load_json_dict(pending_file)
                    item = pending.get(pid)
                    if not item or not item.get("url"):
                        client.answer_callback_query(
                            cb_id,
                            "Không tìm thấy dữ liệu bài viết (hãy /trend lại).",
                            show_alert=True,
                        )
                        continue
                    client.answer_callback_query(
                        cb_id, "🔍 Đang tách tên sản phẩm cho bạn tìm trên TikTok Shop..."
                    )
                    aff = item.get("affiliate_research") or {}
                    _start_qc_session_for_thread(
                        client=client,
                        chat_id=cb_chat_id,
                        thread_url=str(item["url"]),
                        cfg=cfg,
                        headless=headless,
                        fallback_keyword=str(aff.get("primary_keyword") or ""),
                    )
                    continue

                if cb_data.startswith("make:"):
                    pid = cb_data.split(":", 1)[1].strip()
                    pending = _load_json_dict(pending_file)
                    item = pending.get(pid)
                    if not item or not item.get("url"):
                        client.answer_callback_query(
                            cb_id,
                            "Không tìm thấy dữ liệu bài viết (hãy /trend lại).",
                            show_alert=True,
                        )
                        continue

                    client.answer_callback_query(
                        cb_id, f"⏳ Đang dựng video bài của @{item.get('author', '')}..."
                    )
                    if cb_msg_id:
                        try:
                            client.edit_reply_markup(
                                cb_chat_id,
                                int(cb_msg_id),
                                {
                                    "inline_keyboard": [
                                        [{"text": "⏳ Đang dựng video...", "callback_data": "noop"}]
                                    ]
                                },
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
                        item_ch = str(item.get("channel_target") or "")
                        bg_override = (
                            pick_rotating_bg_preset(
                                item_ch, pool=CHANNEL_PRESETS[item_ch]["bg_presets_pool"]
                            )
                            if item_ch in CHANNEL_PRESETS
                            else ""
                        )
                        threads_obj, mp4_path = (
                            render_fn(item["url"])
                            if render_fn
                            else render_video_from_config(
                                item["url"],
                                config_path=config_path,
                                headless=headless,
                                topic=str(item.get("topic") or cfg.get("telegram_topic") or ""),
                                bg_video_preset_override=bg_override,
                                explicit_channel=item_ch,
                            )
                        )
                        yt_res = _maybe_upload_video_to_youtube(
                            mp4_path=mp4_path,
                            title=threads_obj.get("thread_title") or item.get("text", ""),
                            topic=str(item.get("topic") or cfg.get("telegram_topic", "all")),
                            author=threads_obj.get("thread_author") or item.get("author", ""),
                            top_comments=item.get("top_comments"),
                            affiliate_research=item.get("affiliate_research"),
                            explicit_channel=item_ch,
                            cfg=cfg,
                        )
                        _deliver_rendered_video_to_telegram(
                            client=client,
                            chat_id=cb_chat_id,
                            mp4_path=mp4_path,
                            title=threads_obj.get("thread_title") or item.get("text", ""),
                            topic=str(item.get("topic") or cfg.get("telegram_topic", "all")),
                            author=threads_obj.get("thread_author") or item.get("author", ""),
                            top_comments=item.get("top_comments"),
                            threads_comments=threads_obj.get("comments", []),
                            affiliate_research=item.get("affiliate_research"),
                            explicit_channel=item_ch,
                            yt_upload_result=yt_res,
                        )
                        print_substep(
                            f"✅ Đã dựng & gửi video @{author_tag} qua Telegram: {mp4_path.name}",
                            style="bold green",
                        )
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
                                            [
                                                {
                                                    "text": "🔁 Thử tạo lại",
                                                    "callback_data": f"make:{pid}"[:64],
                                                }
                                            ]
                                        ]
                                    },
                                )
                            except Exception:
                                pass
                    finally:
                        update_state(active_job=None, last_finished_at=int(time.time()))
