#!/usr/bin/env python3
from __future__ import annotations

import argparse
import base64
import hmac
import json
import mimetypes
import os
import subprocess
import sys
import threading
import time
import urllib.parse
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, List, Optional

from threads.affiliate_agent import (
    create_affiliate_report_for_video,
    load_affiliate_report_for_video,
    research_affiliate_products,
)
from threads.bg_video_agent import hunt_background_videos
from threads.channel_config import load_runtime_config, mask_secret
from threads.licensing import PLANS as LICENSE_PLANS
from threads.licensing import (
    activate_license_key,
    confirm_payment_order,
    create_payment_order,
    generate_keys,
    get_license_status,
    get_order_status,
    handle_payment_webhook,
    list_all_keys,
    list_recent_orders,
    start_free_trial,
)
from threads.music_agent import edit_background_music, research_track_for_plan
from threads.publish_tracker import (
    build_publish_report_keyboard,
    build_publish_report_summary,
    delete_rendered_video,
    extract_post_id_from_stem,
    format_publish_report_telegram,
    list_tracked_videos,
    toggle_video_published,
)
from threads.scraper import (
    extract_threads_post,
    has_valid_threads_session,
    import_threads_cookies,
)
from threads.story_sources import REDDIT_STORY_PRESETS, research_reddit_stories
from threads.telegram_bot import (
    TelegramBotClient,
    _deliver_rendered_video_to_telegram,
    build_social_post_kit,
    detect_telegram_chat_id,
    read_telegram_gui_status,
    send_visual_publish_report,
)
from threads.trend_agent import TREND_TOPICS, load_trends_report
from threads.video_editor_agent import build_video_edit_plan
from threads.webapp_ui import WEBAPP_HTML
from threads.youtube_uploader import (
    DEFAULT_YT_UPLOADS_FILE,
    authenticate_youtube_oauth,
    get_youtube_auth_status,
    save_youtube_client_secret,
    upload_video_to_youtube,
)
from TTS.piper_tts import discover_piper_voices
from TTS.vieneu_tts import list_vieneu_voices
from video_creation.threads_video import (
    AUDIO_EXTS,
    VIDEO_EXTS,
    _synthesize_text,
    auto_fetch_background_video,
    batch_research_background_videos,
    create_preview_thread_card,
    create_thumbnail_for_existing_video,
    download_video_from_url,
    probe_duration,
    remix_rendered_video,
    render_threads_video,
    resolve_background_audio,
    resolve_background_video,
)

ROOT_DIR = (
    Path(os.environ["THREADS_DATA_DIR"])
    if os.environ.get("THREADS_DATA_DIR")
    else (
        Path(sys.executable).resolve().parent
        if getattr(sys, "frozen", False)
        else Path(__file__).resolve().parent
    )
)
AUTO_CONFIG_PATH = ROOT_DIR / "threads_auto.json"
RESULTS_DIR = ROOT_DIR / "results" / "threads"
AUTH_FILE_PATH = ROOT_DIR / "threads_auth.json"
TG_STATE_PATH = ROOT_DIR / "video_creation" / "data" / "telegram_state.json"
TG_LOG_PATH = ROOT_DIR / "video_creation" / "data" / "telegram_bot.log"
BG_AUDIO_DIR = ROOT_DIR / "assets" / "backgrounds" / "audio"
BG_VIDEO_DIR = ROOT_DIR / "assets" / "backgrounds" / "video"
PREVIEW_AUDIO_PATH = ROOT_DIR / "assets" / "temp" / "_preview_voice.mp3"
DIRECTOR_PREVIEW_AUDIO_PATH = ROOT_DIR / "assets" / "temp" / "_director_preview.mp3"
DIRECTOR_PREVIEW_VIDEO_PATH = ROOT_DIR / "assets" / "temp" / "_director_preview.mp4"

HOST = os.environ.get("THREADS_GUI_HOST", "127.0.0.1")
PORT = int(os.environ.get("THREADS_GUI_PORT") or os.environ.get("PORT") or 4500)
_SECRET_CONFIG_KEYS = (
    "telegram_bot_token",
    "ai_spellcheck_api_key",
    "reddit_client_secret",
    "gui_password",
)


class JobManager:
    """Manage a single background threads_maker.py process and stream its logs."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.process: Optional[subprocess.Popen[str]] = None
        self.running: bool = False
        self.logs: List[str] = []
        self.last_exit_code: Optional[int] = None
        self.mode: str = ""

    def start(self, args: List[str], mode: str) -> bool:
        with self._lock:
            if self.running:
                return False
            self.running = True
            self.logs = [f"$ {sys.executable} threads_maker.py {' '.join(args)}"]
            self.last_exit_code = None
            self.mode = mode

        def _worker() -> None:
            watch_modes = {"single", "story", "auto"}
            start_ts = time.time()
            before_mp4s: set[str] = set()
            code = -1
            try:
                if mode in watch_modes and RESULTS_DIR.is_dir():
                    before_mp4s = {p.name for p in RESULTS_DIR.glob("*.mp4")}
                if getattr(sys, "frozen", False):
                    cmd = [sys.executable, "--worker-threads-maker", *args]
                else:
                    cmd = [sys.executable, "-u", str(ROOT_DIR / "threads_maker.py"), *args]
                proc = subprocess.Popen(
                    cmd,
                    cwd=str(ROOT_DIR),
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    env={**os.environ, "PYTHONIOENCODING": "utf-8"},
                    bufsize=1,
                )
                with self._lock:
                    self.process = proc

                assert proc.stdout is not None
                for line in proc.stdout:
                    with self._lock:
                        self.logs.append(line.rstrip("\n"))
                        if len(self.logs) > 400:
                            self.logs = self.logs[-400:]

                code = proc.wait()
            except Exception as exc:
                with self._lock:
                    self.logs.append(f"[❌ Lỗi khởi chạy tiến trình: {exc}]")
            finally:
                with self._lock:
                    self.last_exit_code = code
                    self.running = False
                    self.process = None
                    self.logs.append(f"[Hoàn tất với mã thoát: {code}]")

            if code == 0 and mode in watch_modes and RESULTS_DIR.is_dir():
                new_mp4s = [
                    p
                    for p in sorted(RESULTS_DIR.glob("*.mp4"), key=lambda f: f.stat().st_mtime)
                    if not p.name.startswith(".")
                    and not p.stem.startswith("_")
                    and (p.name not in before_mp4s or p.stat().st_mtime >= start_ts - 1)
                ]
                if new_mp4s:
                    cfg_now = _read_auto_config()
                    if (
                        str(cfg_now.get("telegram_bot_token") or "").strip()
                        and str(cfg_now.get("telegram_chat_id") or "").strip()
                    ):

                        def _bg_sync() -> None:
                            for mp4_p in new_mp4s:
                                try:
                                    _sync_video_to_telegram(mp4_p, cfg=cfg_now)
                                    with self._lock:
                                        self.logs.append(
                                            f"[📲 Đã đồng bộ video sang Telegram: {mp4_p.name}]"
                                        )
                                except Exception as exc:
                                    with self._lock:
                                        self.logs.append(
                                            f"[⚠️ Lỗi đồng bộ Telegram ({mp4_p.name}): {exc}]"
                                        )

                        threading.Thread(target=_bg_sync, daemon=True).start()

        threading.Thread(target=_worker, daemon=True).start()
        return True

    def send_input(self, text: str) -> bool:
        with self._lock:
            if self.process and self.running and self.process.stdin:
                try:
                    self.process.stdin.write(text)
                    self.process.stdin.flush()
                    return True
                except Exception:
                    return False
            return False

    def stop(self) -> bool:
        with self._lock:
            if self.process and self.running:
                self.process.terminate()
                self.logs.append("[Đã gửi lệnh dừng tiến trình...]")
                return True
            return False

    def status(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "running": self.running,
                "mode": self.mode,
                "last_exit_code": self.last_exit_code,
                "logged_in": has_valid_threads_session(AUTH_FILE_PATH),
                "logs": list(self.logs),
            }


JOBS = JobManager()


class TelegramBotRunner:
    """Manage the standalone Telegram Bot listener daemon separately from one-off render jobs."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.process: Optional[subprocess.Popen[str]] = None
        self.logs: List[str] = []

    def is_running(self) -> bool:
        with self._lock:
            return self.process is not None and self.process.poll() is None

    def start(self) -> bool:
        with self._lock:
            if self.process is not None and self.process.poll() is None:
                return False
            cmd = [sys.executable, "-u", str(ROOT_DIR / "threads_maker.py"), "--telegram-bot"]
            proc = subprocess.Popen(
                cmd,
                cwd=str(ROOT_DIR),
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1,
            )
            self.process = proc
            self.logs = ["[Telegram Bot đã khởi động...]"]

        def _drain() -> None:
            assert proc.stdout is not None
            for line in proc.stdout:
                with self._lock:
                    self.logs.append(line.rstrip("\n"))
                    if len(self.logs) > 80:
                        self.logs = self.logs[-80:]
            code = proc.wait()
            with self._lock:
                self.logs.append(f"[Telegram Bot đã dừng (code={code})]")

        threading.Thread(target=_drain, daemon=True).start()
        return True

    def stop(self) -> bool:
        with self._lock:
            if self.process is not None and self.process.poll() is None:
                self.process.terminate()
                self.logs.append("[Đã tắt Telegram Bot]")
                return True
            return False

    def recent_logs(self) -> List[str]:
        with self._lock:
            return list(self.logs[-15:])


TG_BOT = TelegramBotRunner()


def _read_auto_config() -> Dict[str, Any]:
    defaults: Dict[str, Any] = {
        "keywords": ["tâm sự", "layoff", "đi làm", "người yêu"],
        "users": [],
        "feed": False,
        "vietnamese_only": True,
        "count": 2,
        "min_likes": 50,
        "min_replies": 10,
        "max_comments": 8,
        "max_duration": 55,
        "tts": "vieneu",
        "voice": "auto",
        "comment_tts": "",
        "comment_voice": "",
        "alternate_voices": False,
        "ai_spellcheck_provider": "none",
        "ai_spellcheck_api_key": "",
        "ai_spellcheck_model": "",
        "speed": 1.15,
        "layout": "overlay",
        "card_theme": "light",
        "sort": "likes",
        "hide_author": False,
        "no_grid": False,
        "bg_video": "",
        "bg_video_preset": "",
        "bg_audio": "",
        "bg_audio_preset": "auto",
        "bg_volume": 0.28,
        "director_prompt": "",
        "outro_text": "auto",
        "pexels_api_key": "",
        "pixabay_api_key": "",
        "bg_hunt_portrait_only": False,
        "blocked_words": [
            "ib",
            "zalo",
            "tuyển ctv",
            "việc nhẹ lương cao",
            "chết chết",
            "tự tử",
            "quan hệ td",
            "18+",
        ],
        "cdp_url": "",
        "telegram_bot_token": "",
        "telegram_chat_id": "",
        "telegram_allowed_chat_ids": [],
        "telegram_public_mode": True,
        "telegram_auto_schedule": False,
        "telegram_schedule_time": "20:00",
        "telegram_schedule_mode": "auto_render",
        "telegram_daily_per_channel": 1,
        "telegram_topic": "all",
        "telegram_limit": 5,
        "youtube_auto_upload": False,
        "youtube_privacy_mode": "schedule",
        "youtube_schedule_time": "11:00,20:00",
        "tiktok_auto_upload": False,
        "tiktok_privacy_mode": "draft",
        "tiktok_schedule_time": "20:00",
        "fb_page_id": "",
        "fb_page_access_token": "",
        "fb_app_id": "1084619297370640",
        "fb_app_secret": "",
        "fb_privacy_mode": "schedule",
        "fb_schedule_time": "11:00,20:00",
    }
    if not AUTO_CONFIG_PATH.exists():
        return defaults
    loaded = json.loads(AUTO_CONFIG_PATH.read_text(encoding="utf-8"))
    if isinstance(loaded, dict):
        defaults.update(loaded)
    return defaults


def _write_auto_config(data: Dict[str, Any]) -> None:
    """Persist GUI runtime configuration to AUTO_CONFIG_PATH."""
    AUTO_CONFIG_PATH.write_text(
        json.dumps(data, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def _build_post_kit_for_video(
    video_path: Path,
    aff_report: Optional[Dict[str, Any]],
    is_ad_video: bool = False,
) -> Optional[Dict[str, Any]]:
    post_id = extract_post_id_from_stem(video_path.stem)
    data_file = video_path.with_suffix(".source.json")
    if not data_file.is_file():
        data_file = ROOT_DIR / "assets" / "temp" / post_id / "threads_data.json"
    if not data_file.is_file():
        return None
    try:
        tdata = json.loads(data_file.read_text(encoding="utf-8"))
        if not isinstance(tdata, dict):
            return None
        title = str(tdata.get("thread_title") or "").strip()
        if not title:
            return None
        raw_cmts = tdata.get("comments") if isinstance(tdata.get("comments"), list) else []
        top_cmts = [
            {"text": str(c.get("comment_body") or "")} for c in raw_cmts[:5] if isinstance(c, dict)
        ]
        kit = build_social_post_kit(
            title=title,
            topic="all",
            author=str(tdata.get("thread_author") or ""),
            top_comments=top_cmts,
            affiliate_research=aff_report if is_ad_video else None,
            is_ad_video=bool(is_ad_video),
        )
        return {
            "recommended_channel": kit["recommended_channel"],
            "recommended_label": kit["recommended_label"],
            "recommended_reason": kit["recommended_reason"],
            "youtube_title": kit["youtube_title"],
            "youtube_description": kit["youtube_description"],
            "tiktok_caption": kit["tiktok_caption"],
            "tiktok_hashtags": kit["tiktok_hashtags"],
            "facebook_caption": kit["facebook_caption"],
            "facebook_hashtags": kit["facebook_hashtags"],
            "youtube_hashtags": kit["youtube_hashtags"],
            "youtube_tags_csv": kit["youtube_tags_csv"],
            "pinned_comment": kit["pinned_comment"],
            "hashtags": kit["hashtags"],
        }
    except Exception:
        return None


def _load_youtube_uploads_map() -> Dict[str, Any]:
    if not DEFAULT_YT_UPLOADS_FILE.is_file():
        return {}
    try:
        obj = json.loads(DEFAULT_YT_UPLOADS_FILE.read_text(encoding="utf-8"))
        items = obj.get("items") if isinstance(obj, dict) else {}
        return items if isinstance(items, dict) else {}
    except Exception:
        return {}


def _sync_video_to_telegram(mp4_path: Path, cfg: Optional[Dict[str, Any]] = None) -> None:
    """Send a rendered video alongside its Post Kit and thumbnail to the configured Telegram chat."""
    cfg_now = cfg if isinstance(cfg, dict) else _read_auto_config()
    token = str(cfg_now.get("telegram_bot_token") or "").strip()
    chat_id = str(cfg_now.get("telegram_chat_id") or "").strip()
    if not token or not chat_id:
        raise ValueError("Chưa cấu hình Telegram Bot Token / Chat ID.")

    pid = extract_post_id_from_stem(mp4_path.stem)
    title = mp4_path.stem
    author = "threads"
    topic = str(cfg_now.get("telegram_topic") or "all")
    top_comments: List[Dict[str, Any]] = []
    thread_url = ""

    tdata_path = ROOT_DIR / "assets" / "temp" / pid / "threads_data.json"
    if tdata_path.is_file():
        try:
            td = json.loads(tdata_path.read_text(encoding="utf-8"))
            if isinstance(td, dict):
                title = str(td.get("post_text") or td.get("title") or title)
                author = str(td.get("post_author") or td.get("author") or author)
                topic = str(td.get("topic") or topic)
                thread_url = str(td.get("thread_url") or "")
                raw_cmts = td.get("comments") or []
                if isinstance(raw_cmts, list):
                    top_comments = [c for c in raw_cmts if isinstance(c, dict)]
        except Exception:
            pass

    pending_path = ROOT_DIR / "video_creation" / "data" / "telegram_pending.json"
    if pending_path.is_file():
        try:
            pend = json.loads(pending_path.read_text(encoding="utf-8"))
            p_item = pend.get(pid) if isinstance(pend, dict) else None
            if isinstance(p_item, dict):
                if title == mp4_path.stem and p_item.get("text"):
                    title = str(p_item["text"])
                if author == "threads" and p_item.get("author"):
                    author = str(p_item["author"])
                if p_item.get("topic"):
                    topic = str(p_item["topic"])
                if not thread_url and p_item.get("url"):
                    thread_url = str(p_item["url"])
                if not top_comments and isinstance(p_item.get("top_comments"), list):
                    top_comments = p_item["top_comments"]
        except Exception:
            pass

    aff_report = load_affiliate_report_for_video(mp4_path)
    yt_map = _load_youtube_uploads_map()
    yt_res = yt_map.get(pid) or yt_map.get(mp4_path.stem)

    _deliver_rendered_video_to_telegram(
        TelegramBotClient(token),
        chat_id,
        mp4_path,
        title=title,
        topic=topic,
        author=author,
        top_comments=top_comments,
        threads_comments=top_comments,
        affiliate_research=aff_report,
        yt_upload_result=yt_res,
        thread_url=thread_url,
    )


def _list_videos() -> List[Dict[str, Any]]:
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    yt_map = _load_youtube_uploads_map()
    tracked_map = {t["name"]: t for t in list_tracked_videos(results_dir=RESULTS_DIR)}
    videos: List[Dict[str, Any]] = []
    from threads.facebook_uploader import load_facebook_uploads_map
    from threads.tiktok_uploader import load_tiktok_uploads_map

    tt_map = load_tiktok_uploads_map()
    fb_map = load_facebook_uploads_map()
    for p in sorted(RESULTS_DIR.glob("*.mp4"), key=lambda f: f.stat().st_mtime, reverse=True):
        if p.name.startswith(".") or p.stem.startswith("_"):
            continue
        stat = p.stat()
        thumb_path = RESULTS_DIR / f"{p.stem}_thumb.jpg"
        aff_report = load_affiliate_report_for_video(p)
        tr = tracked_map.get(p.name, {})
        post_id = extract_post_id_from_stem(p.stem)
        yt_up = yt_map.get(post_id) or yt_map.get(p.stem)
        tt_up = tt_map.get(post_id) or tt_map.get(p.stem)
        fb_up = fb_map.get(post_id) or fb_map.get(p.stem)
        videos.append(
            {
                "name": p.name,
                "post_id": post_id,
                "size_mb": round(stat.st_size / (1024 * 1024), 2),
                "mtime": int(stat.st_mtime),
                "url": f"/videos/{urllib.parse.quote(p.name)}",
                "has_remix": (ROOT_DIR / "assets" / "temp" / post_id / "voice_all.mp3").is_file(),
                "has_thread_data": (
                    ROOT_DIR / "assets" / "temp" / post_id / "threads_data.json"
                ).is_file(),
                "has_thumb": thumb_path.is_file(),
                "thumb_url": f"/thumbs/{urllib.parse.quote(thumb_path.name)}",
                "affiliate": aff_report,
                "post_kit": _build_post_kit_for_video(
                    p, aff_report, is_ad_video=bool(tr.get("is_ad_video", False))
                ),
                "yt_upload": yt_up,
                "tt_upload": tt_up,
                "fb_upload": fb_up,
                "is_ad_video": bool(tr.get("is_ad_video", False)),
                "title": tr.get("title") or p.stem,
                "channel_hint": tr.get("channel_hint") or "youtube",
                "tiktok_posted": bool(tr.get("tiktok_posted", False)),
                "youtube_posted": bool(tr.get("youtube_posted", False)),
                "any_posted": bool(
                    tr.get("any_posted", False)
                    or (isinstance(yt_up, dict) and yt_up.get("video_id"))
                    or (isinstance(tt_up, dict) and tt_up.get("ok"))
                    or (isinstance(fb_up, dict) and fb_up.get("ok"))
                ),
            }
        )
    return videos


def _list_local_media() -> Dict[str, Any]:
    audio_files: List[Dict[str, str]] = []
    if BG_AUDIO_DIR.is_dir():
        for p in sorted(BG_AUDIO_DIR.iterdir()):
            if p.is_file() and p.suffix.lower() in AUDIO_EXTS:
                audio_files.append(
                    {
                        "name": p.name,
                        "path": str(p),
                        "url": f"/media/audio/{urllib.parse.quote(p.name)}",
                    }
                )

    video_files: List[Dict[str, str]] = []
    if BG_VIDEO_DIR.is_dir():
        for p in sorted(BG_VIDEO_DIR.iterdir()):
            if p.is_file() and p.suffix.lower() in VIDEO_EXTS:
                video_files.append(
                    {
                        "name": p.name,
                        "path": str(p),
                        "url": f"/media/video/{urllib.parse.quote(p.name)}",
                    }
                )

    def _load_preset_keys(json_rel: str) -> List[str]:
        jp = ROOT_DIR / json_rel
        if not jp.exists():
            return []
        try:
            obj = json.loads(jp.read_text(encoding="utf-8"))
            obj.pop("__comment", None)
            return list(obj.keys())
        except Exception:
            return []

    return {
        "audio_files": audio_files,
        "video_files": video_files,
        "audio_presets": _load_preset_keys("utils/background_audios.json"),
        "video_presets": _load_preset_keys("utils/background_videos.json"),
    }


def _browse_macos_path(kind: str, pick: str) -> Optional[str]:
    if sys.platform != "darwin":
        return None
    if pick == "folder":
        script = 'POSIX path of (choose folder with prompt "Chọn thư mục chứa file")'
    elif kind == "audio":
        script = 'POSIX path of (choose file of type {"mp3","wav","m4a","aac","ogg"} with prompt "Chọn file nhạc nền")'
    else:
        script = 'POSIX path of (choose file of type {"mp4","mov","mkv","webm"} with prompt "Chọn file video nền")'
    res = subprocess.run(["osascript", "-e", script], capture_output=True, text=True)
    if res.returncode != 0:
        return None
    return res.stdout.strip() or None


HTML_PAGE = r"""<!DOCTYPE html>
<html lang="vi">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Threads Video Maker - Giao Diện Điều Khiển</title>
  <style>
    :root {
      --bg: #0d0f14;
      --card: #161922;
      --border: #272c3a;
      --text: #f3f5f7;
      --muted: #98a2b3;
      --accent: #3b82f6;
      --accent-hover: #2563eb;
      --success: #22c55e;
      --danger: #ef4444;
    }
    * { box-sizing: border-box; }
    body {
      margin: 0;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      background: var(--bg);
      color: var(--text);
      line-height: 1.5;
    }
    .container { max-width: 1320px; margin: 0 auto; padding: 20px 18px 56px; }
    header {
      display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between;
      gap: 12px; margin-bottom: 20px; padding-bottom: 16px; border-bottom: 1px solid var(--border);
    }
    h1 { margin: 0; font-size: 22px; font-weight: 700; }
    .subtitle { color: var(--muted); font-size: 13px; margin-top: 2px; overflow-wrap: anywhere; }
    .grid {
      display: grid;
      grid-template-columns: minmax(0, 1.15fr) minmax(0, 0.95fr);
      gap: 18px;
      align-items: start;
    }
    .card {
      background: var(--card); border: 1px solid var(--border);
      border-radius: 14px; padding: 18px;
      min-width: 0;
      overflow-wrap: anywhere;
    }
    @media (min-width: 981px) {
      .panel-right { position: sticky; top: 18px; }
    }
    .tabs { display: flex; flex-wrap: wrap; gap: 8px; margin-bottom: 16px; }
    .tab-btn {
      flex: 1 1 150px; padding: 10px 12px; border-radius: 10px; border: 1px solid var(--border);
      background: #10131a; color: var(--muted); font-weight: 600; font-size: 13.5px; cursor: pointer;
      text-align: center;
    }
    .tab-btn.active { background: var(--accent); color: #fff; border-color: var(--accent); }
    .tab-pane { display: none; }
    .tab-pane.active { display: block; }
    label { display: block; font-size: 13px; color: var(--muted); margin: 12px 0 5px; font-weight: 500; }
    input[type="text"], input[type="number"], select, textarea {
      width: 100%; max-width: 100%; min-width: 0;
      padding: 10px 12px; border-radius: 9px; border: 1px solid var(--border);
      background: #0e1117; color: var(--text); font-size: 14px;
    }
    select { text-overflow: ellipsis; overflow: hidden; }
    textarea { min-height: 68px; resize: vertical; }
    .row { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); gap: 12px; }
    .row > div { min-width: 0; }
    .row > div > div[style*="display:flex"] { min-width: 0; }
    .row > div > div[style*="display:flex"] > input,
    .row > div > div[style*="display:flex"] > select { flex: 1 1 0%; min-width: 0; }
    .row > div > div[style*="display:flex"] > button { flex: 0 0 auto; }
    .chips { display: flex; flex-wrap: wrap; gap: 7px; margin-top: 8px; }
    .chip {
      padding: 5px 10px; border-radius: 999px; border: 1px solid var(--border);
      background: #10131a; color: #d0d7e2; font-size: 12px; cursor: pointer;
    }
    .chip:hover { border-color: var(--accent); color: #fff; }
    .checks { display: flex; flex-wrap: wrap; gap: 12px 16px; margin-top: 12px; font-size: 13px; }
    .checks label { display: flex; align-items: center; gap: 6px; margin: 0; color: var(--text); cursor: pointer; }
    .actions { display: flex; flex-wrap: wrap; gap: 10px; margin-top: 18px; }
    .btn {
      padding: 10px 15px; border-radius: 10px; border: none; font-weight: 600;
      font-size: 13.5px; cursor: pointer; max-width: 100%;
    }
    .btn-primary { background: var(--accent); color: #fff; }
    .btn-primary:hover { background: var(--accent-hover); }
    .btn-secondary { background: #232836; color: var(--text); border: 1px solid var(--border); }
    .btn-danger { background: var(--danger); color: #fff; }
    .btn:disabled { opacity: 0.5; cursor: not-allowed; }
    .status-pill {
      display: inline-flex; align-items: center; gap: 7px; padding: 6px 12px;
      border-radius: 999px; font-size: 12px; font-weight: 600; background: #1e2430;
      max-width: 100%;
    }
    .dot { width: 8px; height: 8px; border-radius: 50%; background: var(--muted); flex-shrink: 0; }
    .dot.running { background: var(--success); box-shadow: 0 0 8px var(--success); }
    .console {
      margin-top: 12px; background: #0a0c10; border: 1px solid var(--border);
      border-radius: 10px; padding: 12px; height: 290px; overflow: auto;
      font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 12px;
      white-space: pre-wrap; word-break: break-word; color: #d1d5db;
    }
    .video-list { margin-top: 14px; display: flex; flex-direction: column; gap: 12px; max-height: 460px; overflow-y: auto; }
    .video-item {
      border: 1px solid var(--border); border-radius: 10px; padding: 10px; background: #10131a;
    }
    .video-meta { display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 6px; font-size: 13px; margin-bottom: 8px; }
    .video-meta strong { word-break: break-all; }
    video { width: 100%; max-height: 320px; border-radius: 8px; background: #000; display: block; }
    a.dl { color: #60a5fa; text-decoration: none; font-size: 12px; font-weight: 600; white-space: nowrap; }
    .trend-list { margin-top: 14px; display: flex; flex-direction: column; gap: 12px; max-height: 540px; overflow-y: auto; }
    .trend-card {
      border: 1px solid var(--border); border-radius: 12px; padding: 12px 14px; background: #10131a;
    }
    .trend-head { display: flex; justify-content: space-between; align-items: center; gap: 8px; flex-wrap: wrap; font-size: 13px; }
    .trend-score { background: rgba(59,130,246,.18); color: #93c5fd; padding: 3px 9px; border-radius: 999px; font-size: 12px; font-weight: 700; }
    .trend-reason { color: #86efac; font-size: 12px; margin-top: 5px; }
    .trend-body { margin-top: 8px; font-size: 14px; white-space: pre-wrap; word-break: break-word; }
    .trend-cmts { margin-top: 9px; border-top: 1px dashed var(--border); padding-top: 8px; display: flex; flex-direction: column; gap: 6px; }
    .trend-cmt { font-size: 12.5px; color: #d1d5db; background: #0b0e14; padding: 7px 9px; border-radius: 8px; word-break: break-word; }
    .trend-cmt strong { color: #93c5fd; }
    @media (max-width: 980px) {
      .grid { grid-template-columns: 1fr; }
    }
    @media (max-width: 680px) {
      .container { padding: 14px 12px 42px; }
      .card { padding: 14px; }
      h1 { font-size: 19px; }
      .row { grid-template-columns: 1fr; gap: 0; }
      .row > div > div[style*="display:flex"] { flex-wrap: wrap; }
      .tab-btn { flex: 1 1 100%; }
      .console { height: 240px; }
    }
  </style>
</head>
<body>
<div class="container">
  <header>
    <div>
      <h1>🎬 Threads Video Maker</h1>
      <div class="subtitle">Tự động lấy bài gốc trên Threads → Giọng đọc tiếng Việt + Nhạc nền + Video 9:16 (0 token AI)</div>
    </div>
    <div style="display:flex; gap:10px; align-items:center; flex-wrap:wrap;">
      <span class="status-pill"><span id="statusDot" class="dot"></span><span id="statusText">Sẵn sàng</span></span>
      <span id="authBadge" class="status-pill" style="color:var(--muted);">⚪ Chưa đăng nhập</span>
      <button id="btnConfirmLogin" class="btn btn-primary" style="display:none; background:var(--success);" onclick="confirmLogin()">✅ Lưu phiên đăng nhập</button>
      <button id="btnHeaderStop" class="btn btn-danger" style="display:none;" onclick="stopJob()">⏹ Dừng</button>
      <button class="btn btn-secondary" onclick="startLogin()">🔑 Đăng nhập Threads (1 lần)</button>
      <button class="btn btn-secondary" onclick="toggleCookiePanel()">🍪 Nhập Cookie sẵn</button>
      <span id="licBadge" class="status-pill" style="cursor:pointer;" onclick="openLicenseModal()">🔐 Kiểm tra bản quyền...</span>
      <button class="btn btn-primary" style="background:linear-gradient(135deg,#2563eb,#7c3aed);" onclick="openLicenseModal()">💎 Mua Key / Dùng thử</button>
    </div>
  </header>

  <div id="cookieImportPanel" class="card" style="display:none; margin-bottom:18px;">
    <div style="display:flex; justify-content:space-between; align-items:center; gap:8px;">
      <strong>🍪 Nhập Cookie Threads có sẵn từ trình duyệt Chrome (khỏi bị reCAPTCHA)</strong>
      <button type="button" class="btn btn-secondary" style="padding:5px 10px; font-size:12px;" onclick="toggleCookiePanel()">Đóng</button>
    </div>
    <div class="subtitle" style="margin-top:6px;">
      1. Trên Chrome đang đăng nhập sẵn <code>threads.com</code>, bấm <code>Option + Cmd + I</code> → tab <b>Application</b> → <b>Cookies</b> → <code>https://www.threads.com</code> → copy giá trị dòng <b><code>sessionid</code></b> (hoặc dùng extension <b>Cookie-Editor</b> bấm Export JSON).<br/>
      2. Dán JSON / chuỗi <code>sessionid=...</code> / hoặc chỉ riêng giá trị <code>sessionid</code> vào ô dưới đây rồi bấm <b>Lưu Cookie</b>:
    </div>
    <textarea id="rawCookieInput" placeholder='Dán JSON Cookie-Editor, hoặc "sessionid=...", hoặc chỉ dán giá trị sessionid...' style="margin-top:10px; min-height:78px; font-family:ui-monospace,monospace; font-size:12px;"></textarea>
    <div class="actions" style="margin-top:10px;">
      <button type="button" class="btn btn-primary" onclick="importCookies()">💾 Lưu Cookie vào threads_auth.json</button>
    </div>
  </div>

  <div class="grid">
    <div class="card">
      <div class="tabs">
        <button class="tab-btn active" onclick="switchTab('single', this)">🔗 Tạo từ 1 Link</button>
        <button class="tab-btn" onclick="switchTab('auto', this)">🤖 Auto Bot (Tự tìm bài hot)</button>
        <button class="tab-btn" onclick="switchTab('trends', this)">🔥 Nghiên cứu Trend</button>
        <button class="tab-btn" onclick="switchTab('story', this)">📖 Kể chuyện (Reddit • FB • Text)</button>
      </div>

      <!-- TAB 1: SINGLE LINK -->
      <div id="tab-single" class="tab-pane active">
        <label>Link bài viết Threads</label>
        <input id="s_url" type="text" placeholder="https://www.threads.com/@user/post/..." />
        <label for="s_hook">Câu mở đầu AI · Hook</label>
          <select id="s_hook">
            <option value="off">Giữ nguyên bài gốc</option>
            <option value="auto">AI chọn 1 trong 3 câu</option>
            <option value="drama">Kịch tính</option>
            <option value="curiosity">Gợi tò mò</option>
            <option value="debate">Gợi tranh luận</option>
          </select>
        <div class="subtitle">Bật AI sửa chính tả để tạo hook. Xem 3 câu và điểm trong nhật ký khi chạy.</div>
        <div class="actions" style="margin-top:12px;">
          <button id="btnRunSingle" class="btn btn-primary" onclick="runSingle()">▶ Tạo Video từ Link</button>
          <button class="btn btn-danger" onclick="stopJob()">⏹ Dừng</button>
        </div>
      </div>

      <!-- TAB 4: MULTI-SOURCE STORYTELLING -->
      <div id="tab-story" class="tab-pane">
        <div class="subtitle" style="margin-top:0;">
          Dán link <strong>Reddit</strong> (AI tự dịch mượt sang tiếng Việt), link <strong>Threads / Facebook công khai</strong>, hoặc <strong>copy thẳng đoạn tâm sự từ nhóm Facebook / Confession</strong> (ngăn comment bằng <code>---</code> nếu muốn đọc kèm bình luận).
        </div>
        <label>Nội dung hoặc Link bài viết (Reddit / Facebook / Threads / Text tự dán)</label>
        <textarea id="story_input" rows="5" style="width:100%; background:#0b0e14; color:var(--text); border:1px solid var(--border); border-radius:8px; padding:10px; font-size:13px;" placeholder="Dán link https://www.reddit.com/r/... hoặc copy thẳng bài tâm sự hội nhóm Facebook vào đây..."></textarea>

        <div class="row">
          <div>
            <label>Kiểu hiển thị kể chuyện</label>
            <select id="story_style">
              <option value="cards">📖 Thẻ bài viết / Confession rõ chữ</option>
              <option value="subtitle">🎬 Phụ đề dưới ASMR (giống @pumi4934 • nổi clip nền)</option>
            </select>
          </div>
          <div>
            <label>Kênh đăng mục tiêu</label>
            <select id="story_channel">
              <option value="youtube">▶️ YouTube Shorts (@nhameochill • tâm sự tới 2:45)</option>
              <option value="tiktok">📱 TikTok (@tiemnhameo.rcm • tự cân theo chủ đề)</option>
            </select>
          </div>
        </div>

        <div class="actions" style="margin-top:10px;">
          <button type="button" class="btn btn-primary" onclick="runStory()">🎬 Dựng Video Kể Chuyện</button>
          <button type="button" class="btn btn-danger" onclick="stopJob()">⏹ Dừng</button>
        </div>

        <hr style="border:none; border-top:1px solid var(--border); margin:16px 0 10px;" />
        <label>🔴 Hoặc quét nhanh bài thảo luận / tâm sự đang Hot trên Reddit</label>
        <div style="display:flex; gap:8px; flex-wrap:wrap;">
          <select id="story_reddit_preset" style="flex:1; min-width:200px;">
            <option value="confession">🌙 Tâm sự ẩn danh (r/confessions, r/TrueOffMyChest, r/tifu)</option>
            <option value="relationship">💔 Tình yêu &amp; Drama (r/relationship_advice, r/AmItheAsshole)</option>
            <option value="work">💼 Công sở &amp; Đi làm (r/jobs, r/careeradvice, r/antiwork)</option>
            <option value="money">💸 Tài chính &amp; Chi tiêu (r/personalfinance, r/povertyfinance)</option>
            <option value="vietnam">🇻🇳 Reddit Việt Nam (r/vozforums)</option>
          </select>
          <button id="btnRedditScan" type="button" class="btn btn-secondary" onclick="scanRedditStories()">🔴 Quét Reddit Hot</button>
        </div>
        <div id="redditList" class="trend-list"></div>
      </div>

      <!-- TAB 2: AUTO BOT -->
      <div id="tab-auto" class="tab-pane">
        <label>Từ khoá chủ đề Threads (cách nhau bằng dấu phẩy)</label>
        <input id="a_keywords" type="text" />
        <div class="chips">
          <button class="chip" onclick="applyPreset('tâm sự,chữa lành,overthinking,cô đơn')">+ Tâm sự Gen Z</button>
          <button class="chip" onclick="applyPreset('first date,người yêu cũ,chia tay,red flag')">+ Tình yêu &amp; First Date</button>
          <button class="chip" onclick="applyPreset('đi làm,layoff,nhảy việc,deal lương,sếp')">+ Đi làm &amp; Công sở</button>
          <button class="chip" onclick="applyPreset('thuê trọ,mua nhà,tiết kiệm,tài chính cá nhân')">+ Nhà trọ &amp; Tài chính</button>
          <button class="chip" onclick="applyPreset('các bảnh,xin vía,kinh nghiệm,review')">+ Hỏi đáp &amp; Review</button>
          <button class="chip" onclick="applyPreset('mấy mom rcm,xin link,áo thun,son dưỡng,đồ gia dụng,mua ở đâu')">+ 🛒 Săn Đồ / Xin Link Affiliate</button>
        </div>

        <label>Danh sách @username muốn theo dõi (tuỳ chọn, cách nhau bằng dấu phẩy)</label>
        <input id="a_users" type="text" placeholder="vd: yensaocaocapthanhnhi, thuankl" />

        <div class="row">
          <div>
            <label>Số video muốn tạo mỗi lượt</label>
            <input id="a_count" type="number" min="1" max="20" value="2" />
          </div>
          <div>
            <label>Ngưỡng tối thiểu (Likes / Replies)</label>
            <div style="display:flex; gap:8px;">
              <input id="a_min_likes" type="number" min="0" value="50" title="Min Likes" />
              <input id="a_min_replies" type="number" min="0" value="10" title="Min Replies" />
            </div>
          </div>
        </div>

        <div class="row">
          <div><label for="a_hook">Câu mở đầu AI · Hook</label>
          <select id="a_hook">
            <option value="off">Giữ nguyên bài gốc</option>
            <option value="auto">AI chọn 1 trong 3 câu</option>
            <option value="drama">Kịch tính</option>
            <option value="curiosity">Gợi tò mò</option>
            <option value="debate">Gợi tranh luận</option>
          </select></div>
          <div>
            <label for="a_score">Viral Score tối thiểu · 0 để tắt lọc</label>
            <input type="number" id="a_score" min="0" max="100" value="0" required />
          </div>
        </div>
        <div class="subtitle">Dùng AI sửa chính tả để đánh giá trước khi đọc. Điểm chỉ để tham khảo. Khi bật lọc, bài thiếu điểm sẽ bị bỏ qua.</div>

        <label>Từ khoá chặn (bỏ qua bài/comment rác)</label>
        <input id="a_blocked" type="text" />

        <div class="checks">
          <label><input id="a_vi_only" type="checkbox" checked /> Chỉ lấy bài viết Việt Nam (tiếng Việt)</label>
          <label><input id="a_feed" type="checkbox" /> Quét thêm Feed trang chủ (nên đăng nhập trước)</label>
        </div>

        <div class="actions" style="margin-top:12px;">
          <button id="btnRunAuto" class="btn btn-primary" onclick="runAuto()">🤖 Chạy Auto Bot Ngay</button>
          <button class="btn btn-danger" onclick="stopJob()">⏹ Dừng</button>
        </div>
      </div>

      <!-- TAB 3: TREND RESEARCH AGENT -->
      <div id="tab-trends" class="tab-pane">
        <div class="row">
          <div>
            <label>Chủ đề nghiên cứu</label>
            <select id="t_topic">
              <option value="all">🔥 Tổng hợp đang Hot (Việt Nam)</option>
              <option value="tam_su">🌙 Tâm sự &amp; Chữa lành</option>
              <option value="tinh_yeu">💔 Tình yêu &amp; First Date</option>
              <option value="cong_so">💼 Đi làm &amp; Công sở</option>
              <option value="tai_chinh">💸 Nhà trọ &amp; Tài chính</option>
              <option value="gen_z">⚡ Trend Gen Z &amp; Hỏi đáp</option>
              <option value="goc_nhin">🗣️ Góc nhìn &amp; Tranh luận</option>
              <option value="affiliate">🛒 Săn Đồ / Xin Link Affiliate</option>
              <option value="tiem_nha_meo">🐱 Đúng gu kênh @tiemnhameo (Phối đồ / Làm đẹp / Tình yêu)</option>
            </select>
          </div>
          <div>
            <label>Số bài Agent lọc ra</label>
            <input id="t_limit" type="number" min="1" max="15" value="6" />
          </div>
        </div>

        <label>Từ khoá bổ sung (tuỳ chọn, cách nhau bằng dấu phẩy)</label>
        <input id="t_keywords" type="text" placeholder="vd: tiền lương, sếp khó tính, tình yêu tuổi 25..." />

        <div class="checks">
          <label><input id="t_feed" type="checkbox" /> Quét thêm Feed trang chủ (ưu tiên bài VN)</label>
        </div>

        <div class="actions" style="margin-top:12px;">
          <button id="btnRunResearch" class="btn btn-primary" onclick="runResearch()">🔎 Agent Nghiên Cứu Trend Ngay</button>
          <button class="btn btn-danger" onclick="stopJob()">⏹ Dừng</button>
        </div>

        <div id="trendMeta" style="margin-top:14px; font-size:13px; color:var(--muted);"></div>
        <div id="trendHotTerms" class="chips"></div>
        <div id="trendList" class="trend-list"></div>

        <div style="margin-top:16px; border:1px solid var(--border); border-radius:12px; padding:12px 14px; background:#10131a;">
          <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:8px;">
            <strong>🤖 Telegram Bot (Duyệt trên ĐT &amp; Nhận Video + Caption TikTok)</strong>
            <span id="tgStatusPill" class="status-pill" style="font-size:11.5px;">⚪ Bot đang tắt</span>
          </div>
          <div class="subtitle" style="margin-top:4px;">Tạo bot qua <code>@BotFather</code> trên Telegram → dán Token → nhắn <code>/start</code> cho bot → bấm Tự dò Chat ID.</div>

          <div class="row">
            <div>
              <label>Telegram Bot Token</label>
              <input id="tg_token" type="text" placeholder="123456789:AAH..." />
            </div>
            <div>
              <label>Chat ID nhận tin</label>
              <div style="display:flex; gap:6px;">
                <input id="tg_chat_id" type="text" placeholder="vd: 987654321" />
                <button type="button" class="btn btn-secondary" style="padding:8px 10px;white-space:nowrap;" onclick="detectTelegramChat()">🔍 Tự dò</button>
              </div>
            </div>
          </div>

          <label>Chat ID được phép thêm (chỉ áp dụng khi bỏ tick Mở công khai)</label>
          <input id="tg_allowed_ids" type="text" placeholder="vd: 111222333, 444555666" />

          <div class="row">
            <div>
              <label>Giờ tự chạy mỗi ngày (HH:MM)</label>
              <input id="tg_schedule_time" type="text" value="20:00" placeholder="20:00" />
            </div>
            <div>
              <label>Chế độ tự động hằng ngày</label>
              <select id="tg_schedule_mode">
                <option value="auto_render">⚡ Tự dựng sẵn video TikTok + YouTube Shorts (Khuyên dùng)</option>
                <option value="cards_only">🔎 Chỉ gửi danh sách bài để bấm chọn tay</option>
              </select>
            </div>
          </div>

          <div class="row">
            <div>
              <label>Số video mỗi kênh / lượt tự dựng (1–3)</label>
              <input id="tg_daily_per_channel" type="number" min="1" max="3" value="1" />
            </div>
            <div>
              <label>Số bài gửi khi quét tay (/trend)</label>
              <input id="tg_limit" type="number" min="1" max="10" value="5" />
            </div>
          </div>

          <div class="checks">
            <label><input id="tg_public_mode" type="checkbox" checked /> 🌐 Mở công khai (ai nhắn /start cũng dùng được Bot)</label>
            <label><input id="tg_auto_schedule" type="checkbox" /> ⏰ Tự chạy hằng ngày (gửi video + Bộ Copy về Telegram)</label>
          </div>
          <div class="subtitle" style="margin-top:6px;">💡 <strong>Cách A (An toàn 0% rủi ro):</strong> Tool tự dựng sẵn video gửi về Telegram (gõ <code>/auto</code> hoặc bấm nút dưới). Video YouTube bạn gom 3–7 file thả vào YouTube Studio → chọn <strong>Lên lịch 20:00 mỗi ngày</strong>; video TikTok copy caption + gắn giỏ hàng đăng tay.</div>

          <div class="actions" style="margin-top:12px;">
            <button id="btnTgToggle" type="button" class="btn btn-primary" onclick="toggleTelegramBot()">▶ Bật Bot Lắng Nghe</button>
            <button id="btnAutoChannels" type="button" class="btn btn-primary" onclick="runAutoChannelsNow()">⚡ Tự Dựng Sẵn 2 Kênh Ngay</button>
            <button id="btnTgPush" type="button" class="btn btn-secondary" onclick="pushTelegramNow()">📤 Chỉ Quét Bài Gửi Telegram</button>
          </div>
          <div id="tgLogBox" style="margin-top:8px; font-size:11.5px; color:var(--muted); white-space:pre-wrap;"></div>
        </div>

        <div style="margin-top:14px; border:1px solid var(--border); border-radius:12px; padding:12px 14px; background:#10131a;">
          <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:8px;">
            <strong>▶️ Tự động Upload YouTube (Data API v3 chính chủ)</strong>
            <span id="ytStatusPill" class="status-pill" style="font-size:11.5px;">⚪ Chưa kết nối Google</span>
          </div>
          <div class="subtitle" style="margin-top:4px;">
            Bật <strong>YouTube Data API v3</strong> trên Google Cloud Console → tạo <strong>OAuth Client ID (Desktop app)</strong> → dán JSON vào đây và bấm Kết nối 1 lần.
          </div>

          <label>Dán Google OAuth <code>client_secret.json</code> (hoặc nhập Client ID + Secret)</label>
          <textarea id="yt_client_json" rows="2" style="width:100%; background:#0b0e14; color:var(--text); border:1px solid var(--border); border-radius:8px; padding:8px; font-size:12px;" placeholder='{"installed":{"client_id":"...","client_secret":"..."}}'></textarea>

          <div class="row">
            <div>
              <label>Chế độ khi upload YouTube</label>
              <select id="yt_privacy_mode">
                <option value="schedule">⏰ Tự hẹn giờ Lên lịch (fallback Riêng tư nếu app chưa Audit)</option>
                <option value="private">🔒 Luôn đẩy lên Riêng tư (chờ duyệt tay)</option>
              </select>
            </div>
            <div>
              <label>Các khung giờ hẹn đăng YouTube mỗi ngày (cách nhau dấu phẩy)</label>
              <input id="yt_schedule_time" type="text" value="11:00,20:00" placeholder="11:00,20:00" />
            </div>
          </div>

          <div class="checks">
            <label><input id="yt_auto_upload" type="checkbox" /> 📤 Tự động upload video YouTube lên YouTube Studio sau khi dựng xong</label>
          </div>

          <div class="actions" style="margin-top:10px;">
            <button type="button" class="btn btn-secondary" onclick="saveYouTubeClientSecret()">💾 Lưu Client Secret</button>
            <button id="btnYtConnect" type="button" class="btn btn-primary" onclick="connectYouTubeOAuth()">🔑 Kết nối Google / YouTube</button>
          </div>

          <div style="margin-top:14px; padding-top:12px; border-top:1px dashed var(--border);">
            <div style="font-size:13px; font-weight:600; margin-bottom:6px;">🎵 Tự động Upload lên TikTok Studio (Playwright • An toàn qua phiên đăng nhập)</div>
            <div class="row">
              <div>
                <label>Chế độ khi đẩy lên TikTok Studio</label>
                <select id="tt_privacy_mode">
                  <option value="draft">📝 Lưu Bản nháp (Draft — khuyên dùng, tự kiểm tra &amp; gắn nhạc/giỏ)</option>
                  <option value="self_only">🔒 Chỉ mình tôi / Only me</option>
                  <option value="schedule">📅 Tự động lên lịch giờ vàng</option>
                  <option value="public">🌍 Đăng Công khai ngay</option>
                </select>
              </div>
              <div>
                <label>Giờ hẹn đăng TikTok mỗi ngày (HH:MM)</label>
                <input id="tt_schedule_time" type="text" value="20:00" placeholder="20:00" />
              </div>
            </div>
            <div class="checks">
              <label><input id="tt_auto_upload" type="checkbox" /> 📱 Tự động upload video TikTok lên TikTok Studio sau khi dựng xong</label>
            </div>
            <div class="actions" style="margin-top:8px;">
              <button id="btnTtConnect" type="button" class="btn btn-primary" onclick="connectTikTokStudio()">📱 Kết nối TikTok (Quét QR)</button>
            </div>
          </div>

          <div style="margin-top:14px; padding-top:12px; border-top:1px dashed var(--border);">
            <div style="font-size:13px; font-weight:600; margin-bottom:6px;">📘 Tự động Upload lên Facebook Reels (Meta Graph API chính thức • Fanpage)</div>
            <div class="row">
              <div>
                <label>Facebook Page ID</label>
                <input id="fb_page_id" type="text" placeholder="Ví dụ: 1501306853071558" />
              </div>
              <div>
                <label>Page Access Token (Meta Graph API)</label>
                <input id="fb_page_access_token" type="password" placeholder="Dán Token từ Graph API Explorer..." />
              </div>
            </div>
            <div class="row">
              <div>
                <label>Meta App ID (để đổi Token vĩnh viễn)</label>
                <input id="fb_app_id" type="text" placeholder="1084619297370640" />
              </div>
              <div>
                <label>Meta App Secret (Cài đặt ứng dụng → Thông tin cơ bản)</label>
                <input id="fb_app_secret" type="password" placeholder="Dán App Secret để đổi Token không hết hạn..." />
              </div>
            </div>
            <div class="row">
              <div>
                <label>Chế độ khi đẩy lên Facebook Reels</label>
                <select id="fb_privacy_mode">
                  <option value="schedule">📅 Hẹn giờ đăng tự động (khuyên dùng — giống YouTube)</option>
                  <option value="draft">📝 Lưu Bản nháp (Draft)</option>
                  <option value="public">🌍 Đăng Công khai ngay</option>
                </select>
              </div>
              <div>
                <label>Các khung giờ hẹn đăng FB Reels mỗi ngày (cách nhau dấu phẩy)</label>
                <input id="fb_schedule_time" type="text" value="11:00,20:00" placeholder="11:00,20:00" />
              </div>
            </div>
            <div class="actions" style="margin-top:8px;">
              <button id="btnFbTest" type="button" class="btn btn-secondary" onclick="testFacebookConnection()">🔌 Kiểm tra kết nối FB Page</button>
              <button id="btnFbPerm" type="button" class="btn btn-primary" onclick="exchangeFacebookPermanentToken()">♾️ Đổi sang Token Vĩnh Viễn</button>
            </div>
          </div>
        </div>
      </div>

      <!-- SHARED VIDEO SETTINGS (USED BY BOTH TABS) -->
      <hr style="border:none; border-top:1px solid var(--border); margin:20px 0 14px;" />
      <div style="display:flex; justify-content:space-between; align-items:center; gap:8px; flex-wrap:wrap; margin-bottom:4px;">
        <strong>⚙️ Cài đặt Video chung (dùng cho cả 2 chế độ)</strong>
        <div style="display:flex; gap:6px; flex-wrap:wrap;">
          <button type="button" class="btn btn-secondary" style="padding:6px 10px; font-size:12px;" onclick="applyChannelPreset('tiktok')">🎵 Chuẩn TikTok (@tiemnhameo.rcm)</button>
          <button type="button" class="btn btn-secondary" style="padding:6px 10px; font-size:12px;" onclick="applyChannelPreset('youtube')">▶️ Chuẩn YouTube Shorts (@nhameochill)</button>
          <button class="btn btn-secondary" style="padding:6px 12px; font-size:12px;" onclick="saveAutoConfig()">💾 Lưu mặc định</button>
        </div>
      </div>

      <div class="row">
        <div>
          <label>Bố cục Video</label>
          <select id="v_layout">
            <option value="overlay">Toàn màn hình 9:16 + Card giữa (kiểu TikTok)</option>
            <option value="subtitle">Phụ đề dưới ASMR (chữ ở dưới, nổi clip nền như @pumi4934)</option>
            <option value="split">Chia đôi kiểu Reel (Top card + Clip 16:9)</option>
          </select>
        </div>
        <div>
          <label>Màu thẻ Threads</label>
          <select id="v_card_theme">
            <option value="light">⬜ Sáng - Nền trắng chữ đen</option>
            <option value="dark">⬛ Tối - Nền đen chữ trắng</option>
          </select>
        </div>
      </div>

      <div hidden>
      <select id="v_sort">
        <option value="auto">🤖 Tự động (Bài lớn theo Tim / Bài nhỏ theo Hàng đầu)</option>
        <option value="likes">Nhiều tim nhất lên trước</option>
        <option value="top">Theo thứ tự "Hàng đầu" của Threads</option>
      </select></div>

      <div class="row">
        <div>
          <label>Video nền (file, thư mục, hoặc dán link TikTok/YouTube)</label>
          <div style="display:flex; gap:6px;">
            <input id="v_bg_video" type="text" placeholder="/Users/.../video.mp4 hoặc https://www.tiktok.com/..." />
            <button type="button" class="btn btn-secondary" style="padding:8px 10px;white-space:nowrap;" onclick="browseMedia('v_bg_video','video','file')">📂 File</button>
            <button type="button" class="btn btn-secondary" style="padding:8px 10px;white-space:nowrap;" onclick="browseMedia('v_bg_video','video','folder')">📁</button>
          </div>
        </div>
        <div>
          <label>Hoặc Preset Video (tự tìm theo chủ đề)</label>
          <div style="display:flex; gap:6px;">
            <select id="v_bg_video_preset">
              <option value="">-- Tự chọn file có sẵn / không preset --</option>
              <option value="auto-rotate">🎲 Tự xoay vòng đa kiểu nền (Chống lặp chán)</option>
              <option value="auto-rotate-tiktok">🎲 Xoay vòng chuẩn TikTok (Cafe/Tô màu/Trái cây/Nấu ăn/Anime)</option>
              <option value="auto-rotate-youtube">🎲 Xoay vòng chuẩn YouTube (Anime đa cảnh/Cafe/Tô màu)</option>
              <option value="auto-director">🎬 Tự tìm video theo chủ đề Agent</option>
              <option value="auto-black-gloves">🧤 Nấu ăn găng đen / Thớt gỗ (@tp.ho.kem.keng)</option>
              <option value="auto-douyin-cooking">🥢 Ẩm thực POV kiểu Douyin / Trung</option>
              <option value="auto-fruit">🍓 Cắt / Hái trái cây POV</option>
              <option value="auto-cooking">🍳 Nấu ăn ASMR (tự tìm nhiều clip)</option>
              <option value="auto-cafe">☕ Pha chế / Cafe chill (tự tìm)</option>
              <option value="auto-satisfying">🧼 Cắt ghép / ASMR (tự tìm)</option>
              <option value="auto-anime">🌸 Anime Chill / Lofi Aesthetic (tự tìm)</option>
              <option value="auto-nature">🌿 Thiên nhiên / Hoa lá / Mây trời chill (@matvu.threads)</option>
              <option value="auto-coloring">🎨 POV Tô màu / Vẽ tranh (kiểu @zkaoakhhee)</option>
              <option value="minecraft">Minecraft Parkour</option>
              <option value="gta">GTA Stunt</option>
              <option value="csgo-surf">CSGO Surf</option>
              <option value="cluster-truck">Cluster Truck</option>
            </select>
            <button id="btnFetchBgVid" type="button" class="btn btn-secondary" style="padding:8px 10px;white-space:nowrap;" onclick="fetchBgVideoNow()">🔍 Săn 3 clip</button>
          </div>
        </div>
      </div>

      <label>🕵️ Hoặc gõ mô tả cho Agent Săn Video Nền tự tìm &amp; lọc clip sạch (không viền đen / không đứng hình)</label>
      <div style="display:flex; gap:6px; align-items:center;">
        <input id="v_bg_hunt_prompt" type="text" placeholder="vd: nấu ăn găng tay đen thớt gỗ, hái trái cây, tô màu, pha matcha..." />
        <select id="v_bg_hunt_count" style="width:95px; flex:0 0 auto;">
          <option value="3" selected>3 clip</option>
          <option value="5">5 clip</option>
          <option value="10">10 clip</option>
        </select>
        <button id="btnHuntBgAgent" type="button" class="btn btn-secondary" style="padding:8px 10px;white-space:nowrap;" onclick="fetchBgVideoNow(true)">🕵️ Agent tự săn</button>
      </div>
      <div class="row" style="margin-top:6px; align-items:center;">
        <div>
          <label>🔑 Pixabay API Key (miễn phí tại pixabay.com/api/docs — video sạch 0 chữ/0 watermark)</label>
          <input id="v_pixabay_api_key" type="password" placeholder="Dán Pixabay API Key (bỏ trống = dùng YouTube Shorts)" />
        </div>
        <div class="inline-check" style="margin-top:18px;">
          <input id="v_bg_portrait_only" type="checkbox" />
          <label for="v_bg_portrait_only" style="margin:0;">Chỉ lấy video dọc 9:16 (lọc bỏ clip ngang)</label>
        </div>
      </div>

      <div class="row">
        <div>
          <label>Chọn nhạc nền (File sẵn / Preset)</label>
          <select id="v_bg_audio_choice" onchange="onAudioChoiceChange()"></select>
        </div>
        <div>
          <label>Âm lượng nhạc nền (0.0 – 1.0)</label>
          <input id="v_bg_volume" type="number" step="0.02" min="0" max="1" value="0.28" />
        </div>
      </div>

      <div id="v_custom_audio_wrap" style="display:none;">
        <label>Đường dẫn file hoặc thư mục nhạc riêng</label>
        <div style="display:flex; gap:6px;">
          <input id="v_bg_audio" type="text" placeholder="/Users/.../nhac_nen.mp3" />
          <button type="button" class="btn btn-secondary" style="padding:8px 10px;white-space:nowrap;" onclick="browseMedia('v_bg_audio','audio','file')">📂 File</button>
          <button type="button" class="btn btn-secondary" style="padding:8px 10px;white-space:nowrap;" onclick="browseMedia('v_bg_audio','audio','folder')">📁</button>
        </div>
      </div>

      <div id="v_audio_preview_wrap" style="display:none; margin-top:8px;">
        <audio id="v_audio_player" controls style="width:100%; height:34px;"></audio>
      </div>

      <label>🎬 Agent Đạo Diễn & Edit Video / Nhạc theo chủ đề (tuỳ chọn)</label>
      <div style="display:flex; gap:6px;">
        <input id="v_director_prompt" type="text" placeholder="Để trống = Agent tự đọc nội dung bài; hoặc gõ: tâm sự piano buồn / gen z lofi / drama..." />
        <button id="btnDirectorPreview" type="button" class="btn btn-secondary" style="padding:8px 10px;white-space:nowrap;" onclick="runDirectorPreview()">🎬 Agent edit thử</button>
      </div>
      <div id="v_director_result" style="display:none; margin-top:8px; padding:10px; border-radius:8px; background:#0b1220; border:1px solid var(--border); font-size:12px;">
        <div id="v_director_summary" style="line-height:1.5; margin-bottom:8px;"></div>
        <video id="v_director_player" controls playsinline style="width:100%; max-height:360px; border-radius:8px; background:#000;"></video>
      </div>

      <label>💬 Câu kết thảo luận cuối video (gõ <code>auto</code> = tự viết sát nội dung từng bài • bỏ trống = tắt)</label>
      <input id="v_outro_text" type="text" placeholder="auto (tự viết câu kết theo từng bài, hoặc tự gõ câu cố định)" />

      <label>🎯 Chọn luồng tạo video (2 mục riêng biệt)</label>
      <div style="display:flex; gap:8px; flex-wrap:wrap; margin-bottom:8px;">
        <button id="btnGoalView" type="button" class="btn btn-primary" style="flex:1; min-width:210px;" onclick="selectVideoGoal('view')">🔥 Mục 1: Làm Video Viral (Flow cũ)</button>
        <button id="btnGoalQc" type="button" class="btn btn-secondary" style="flex:1; min-width:210px; border-color:#ea580c; color:#fdba74;" onclick="selectVideoGoal('affiliate_reviews')">📢 Mục 2: Làm Video Q/C (Bán hàng)</button>
      </div>
      <select id="v_video_goal" onchange="toggleAffiliateFields()">
        <option value="view">1) 🔥 Kéo View &amp; Tương tác (thuần nội dung, không gắn giỏ)</option>
        <option value="affiliate_reviews">2) ⭐ Review Tích Cực Threads + Đánh giá 5 Sao TikTok/Shopee + Quảng cáo SP</option>
      </select>

      <div id="v_affiliate_box" style="display:none; margin-top:10px; padding:12px; border-radius:10px; border:1px solid #2b3a4f; background:#0f1724;">
        <div class="row">
          <div>
            <label>🔗 Link sản phẩm TikTok Shop (để đối chiếu giỏ hàng)</label>
            <input id="v_product_url" type="text" placeholder="Dán link sản phẩm TikTok Shop / Shopee..." />
          </div>
          <div>
            <label>🖼️ Link ảnh sản phẩm (khớp đúng ảnh trong giỏ hàng)</label>
            <input id="v_product_image" type="text" placeholder="Dán link ảnh https://... (để hiện rõ SP cuối video)" />
          </div>
        </div>
        <div class="row">
          <div>
            <label>🏷️ Tên ngắn sản phẩm</label>
            <input id="v_product_title" type="text" placeholder="VD: Áo sơ mi KATHOLIC form rộng" />
          </div>
          <div>
            <label>🎙️ Đoạn văn quảng cáo SP cuối video (bỏ trống = AI tự viết đoạn PR 2 câu)</label>
            <input id="v_product_pitch" type="text" placeholder="Bỏ trống để AI tự viết đoạn quảng cáo theo tên SP..." />
          </div>
        </div>
        <div id="v_reviews_box" style="display:none; margin-top:10px; padding-top:10px; border-top:1px dashed #2b3a4f;">
          <label>⭐ 4 thẻ đánh giá 5 sao thực tế từ TikTok / Shopee (ưu tiên đánh giá có ảnh — tự bỏ qua mọi comment nhắc Shopee/link trên Threads)</label>
          <div class="row">
            <div><input id="v_rev1_text" type="text" placeholder="Đánh giá 5 sao #1 (VD: Vừa vặn như mong đợi, thấm nhanh...)" /></div>
            <div><input id="v_rev1_img" type="text" placeholder="Link ảnh feedback 5 sao #1 (ưu tiên có ảnh)" /></div>
          </div>
          <div class="row" style="margin-top:6px;">
            <div><input id="v_rev2_text" type="text" placeholder="Đánh giá 5 sao #2 (tuỳ chọn)" /></div>
            <div><input id="v_rev2_img" type="text" placeholder="Link ảnh feedback 5 sao #2 (tuỳ chọn)" /></div>
          </div>
          <div class="row" style="margin-top:6px;">
            <div><input id="v_rev3_text" type="text" placeholder="Đánh giá 5 sao #3 (tuỳ chọn)" /></div>
            <div><input id="v_rev3_img" type="text" placeholder="Link ảnh feedback 5 sao #3 (tuỳ chọn)" /></div>
          </div>
          <div class="row" style="margin-top:6px;">
            <div><input id="v_rev4_text" type="text" placeholder="Đánh giá 5 sao #4 (tuỳ chọn)" /></div>
            <div><input id="v_rev4_img" type="text" placeholder="Link ảnh feedback 5 sao #4 (tuỳ chọn)" /></div>
          </div>
        </div>
      </div>

      <div class="row">
        <div>
          <label>Giọng 1 - Bài chính (TTS)</label>
          <select id="v_tts" onchange="syncVoiceOptions()">
            <option value="vieneu">VieNeu-TTS (Offline 0đ • Clone Nhỏ Ngọt Ngào)</option>
            <option value="edgetts">EdgeTTS (Hoài Mỹ / Nam Minh)</option>
            <option value="piper">Piper ONNX (Offline trên máy)</option>
          </select>
        </div>
        <div>
          <label>Chọn giọng 1 (Người đăng bài)</label>
          <div style="display:flex; gap:6px;">
            <select id="v_voice"></select>
            <button type="button" class="btn btn-secondary" style="padding:8px 10px;white-space:nowrap;" onclick="previewVoice('primary')">🔊 Nghe thử</button>
          </div>
        </div>
      </div>
      <div id="v_voice_preview_wrap" style="display:none; margin-top:8px;">
        <audio id="v_voice_player" controls style="width:100%; height:34px;"></audio>
      </div>

      <div class="row">
        <div>
          <label>Giọng 2 · Kể chuyện</label>
          <select id="v_comment_tts" onchange="syncVoiceOptions()">
            <option value="">Giống giọng 1 (1 giọng cả video)</option>
            <option value="vieneu">VieNeu-TTS (Offline 0đ • Clone / Preset)</option>
            <option value="edgetts">EdgeTTS (Hoài Mỹ / Nam Minh)</option>
            <option value="piper">Piper ONNX (Offline trên máy)</option>
          </select>
        </div>
        <div>
          <label>Chọn giọng 2 (Kể chuyện)</label>
          <div style="display:flex; gap:6px;">
            <select id="v_comment_voice"></select>
            <button type="button" class="btn btn-secondary" style="padding:8px 10px;white-space:nowrap;" onclick="previewVoice('comment')">🔊 Nghe thử</button>
          </div>
        </div>
      </div>
      <div id="v_comment_voice_preview_wrap" style="display:none; margin-top:8px;">
        <audio id="v_comment_voice_player" controls style="width:100%; height:34px;"></audio>
      </div>
      <div class="checkbox-row" style="margin-top:8px;">
        <input id="v_alternate_voices" type="checkbox" />
        <label for="v_alternate_voices" style="margin:0; font-size:13px;">🎙️ Luân phiên 2 giọng kể qua kể về (Nam ↔ Nữ từng thẻ, kiểu @taphoathreads)</label>
      </div>

      <div class="row">
        <div hidden>
          <label>Số Top Comment tối đa</label>
          <input id="v_max_comments" type="number" min="1" max="20" value="8" />
        </div>
        <div>
          <label>Thời lượng tối đa (giây)</label>
          <input id="v_max_duration" type="number" min="10" max="240" value="55" />
        </div>
      </div>

      <div class="row">
        <div>
          <label>Tốc độ đọc (0.8 – 1.6x)</label>
          <input id="v_speed" type="number" step="0.02" min="0.8" max="1.6" value="1.15" />
        </div>
        <div id="v_vieneu_hint" style="display:none; font-size:12px; color:var(--muted); align-self:end; padding-bottom:6px;">
          💡 VieNeu chạy offline miễn phí 100%. Thả thêm file <code>.wav</code>/<code>.mp3</code> (3–10s) vào <code>assets/voice_clones/</code> để clone giọng riêng.
        </div>
      </div>

      <div class="row">
        <div>
          <label>🤖 AI sửa chính tả trước khi gen voice</label>
          <select id="v_ai_provider" onchange="syncAiSpellcheckUi()">
            <option value="none">Tắt (Chỉ dùng bộ quy tắc sẵn - 0 token)</option>
            <option value="gemini">Google Gemini Flash (Miễn phí Free Tier)</option>
            <option value="groq">Groq Llama 3.3 (Miễn phí nhanh)</option>
            <option value="ollama">Ollama (Offline trên máy)</option>
            <option value="openai">OpenAI (GPT-4o-mini)</option>
          </select>
        </div>
        <div id="v_ai_key_wrap" style="display:none;">
          <label id="v_ai_key_label">AI API Key (<a href="https://aistudio.google.com/apikey" target="_blank" style="color:#60a5fa;">lấy miễn phí Gemini</a>)</label>
          <input id="v_ai_key" type="text" placeholder="Dán API Key..." />
        </div>
      </div>
      <div id="v_ai_model_wrap" style="display:none;">
        <label>Tên Model AI (để trống = tự chọn model mặc định tốt nhất)</label>
        <input id="v_ai_model" type="text" placeholder="vd: gemini-2.5-flash-lite hoặc qwen2.5:3b" />
      </div>

      <div class="checks">
        <label><input id="v_hide_author" type="checkbox" /> Ẩn tên tác giả trên card</label>
        <label><input id="v_no_grid" type="checkbox" /> Tắt lưới nền</label>
      </div>
      <label>Chrome CDP URL (tuỳ chọn nếu dùng Chrome đang đăng nhập sẵn, vd: http://127.0.0.1:9222)</label>
      <input id="v_cdp_url" type="text" placeholder="Để trống nếu dùng mặc định, hoặc http://127.0.0.1:9222" />
    </div>

    <!-- RIGHT PANEL: LOGS + OUTPUT VIDEOS -->
    <div class="card panel-right">
      <div style="display:flex; justify-content:space-between; align-items:center; gap:8px; flex-wrap:wrap;">
        <strong>📟 Nhật ký chạy (Logs)</strong>
        <div style="display:flex; align-items:center; gap:6px; flex-wrap:wrap;">
          <button id="btnLogAuto" type="button" class="btn btn-primary" style="padding:4px 9px; font-size:12px;" onclick="setLogMode('auto')">⚡ Tự động</button>
          <button id="btnLogWeb" type="button" class="btn btn-secondary" style="padding:4px 9px; font-size:12px;" onclick="setLogMode('web')">🌐 Web</button>
          <button id="btnLogTg" type="button" class="btn btn-secondary" style="padding:4px 9px; font-size:12px;" onclick="setLogMode('tg')">🤖 Telegram</button>
          <button class="btn btn-secondary" style="padding:4px 9px; font-size:12px;" onclick="refreshAll()">🔄 Làm mới</button>
        </div>
      </div>
      <div id="logSourceHint" style="font-size:12px; color:var(--muted); margin-top:6px;">Đang xem log tự động (Web &amp; Telegram).</div>
      <div id="consoleBox" class="console">Chưa có tiến trình nào đang chạy.</div>

      <div style="margin-top:18px; display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:8px;">
        <strong>🎥 Video đã tạo (<span id="vidCount">0</span>)</strong>
        <div style="display:flex; gap:6px;">
          <button id="btnSyncYtFb" type="button" class="btn btn-primary" style="padding:5px 10px; font-size:12px;" onclick="syncYtToFb(this)">🔄 Đồng bộ YT → FB</button>
          <button type="button" class="btn btn-secondary" style="padding:5px 10px; font-size:12px;" onclick="sendPublishReportTelegram()">📊 Báo cáo Telegram</button>
          <button class="btn btn-secondary" style="padding:5px 10px; font-size:12px;" onclick="openFolder()">📂 Mở thư mục</button>
        </div>
      </div>
      <div class="chips" style="margin-top:8px;">
        <button id="vf_unposted" type="button" class="chip" onclick="setVideoFilter('unposted')">⏳ Chưa đăng (<span id="cntUnposted">0</span>)</button>
        <button id="vf_qc" type="button" class="chip" onclick="setVideoFilter('qc')">📢 Video Q/C (<span id="cntQC">0</span>)</button>
        <button id="vf_posted" type="button" class="chip" onclick="setVideoFilter('posted')">✅ Đã đăng (<span id="cntPosted">0</span>)</button>
        <button id="vf_all" type="button" class="chip" onclick="setVideoFilter('all')">📋 Tất cả (<span id="cntAll">0</span>)</button>
      </div>
      <div id="videoList" class="video-list"></div>
    </div>
  </div>
</div>

<script>
  function switchTab(name, btn) {
    document.querySelectorAll('.tab-btn').forEach(b => b.classList.remove('active'));
    document.querySelectorAll('.tab-pane').forEach(p => p.classList.remove('active'));
    btn.classList.add('active');
    document.getElementById('tab-' + name).classList.add('active');
  }

  function applyPreset(csv) {
    document.getElementById('a_keywords').value = csv;
  }

  async function applyChannelPreset(channel) {
    const presets = {
      tiktok: {
        keywords: 'mấy mom rcm,xin link,áo thun,son dưỡng,đồ gia dụng,mua ở đâu',
        topic: 'affiliate',
        bg_video_preset: 'auto-rotate-tiktok',
        audio_preset: 'lofi',
        card_theme: 'light',
        sort: 'auto',
        director_prompt: '',
        outro_text: 'auto',
        max_duration: 75,
        max_comments: 6,
        alertMsg: '✅ Đã bật & lưu Chuẩn TikTok (@tiemnhameo.rcm): Trần 75s (vùng 35s-70s triệu view)!',
      },
      youtube: {
        keywords: 'tâm sự,đi làm,sa thải,lương tháng,chi tiêu,tình yêu',
        topic: 'tam_su',
        bg_video_preset: 'auto-rotate-youtube',
        audio_preset: 'auto',
        card_theme: 'dark',
        sort: 'auto',
        director_prompt: '',
        outro_text: 'auto',
        max_duration: 165,
        max_comments: 10,
        alertMsg: '✅ Đã bật & lưu Chuẩn YouTube Shorts (@nhameochill): Thẻ Tối dễ đọc + Xoay vòng Anime/Thiên nhiên/Cafe + Thời lượng tới 2:45!',
      },
    };
    const p = presets[channel] || presets.tiktok;
    document.getElementById('a_keywords').value = p.keywords;
    document.getElementById('t_topic').value = p.topic;
    document.getElementById('v_layout').value = 'overlay';
    document.getElementById('v_card_theme').value = p.card_theme || 'light';
    document.getElementById('v_sort').value = p.sort || 'auto';
    document.getElementById('v_hide_author').checked = true;
    document.getElementById('v_bg_video').value = '';
    document.getElementById('v_bg_video_preset').value = p.bg_video_preset;
    document.getElementById('v_tts').value = 'vieneu';
    syncVoiceOptions('clone:nho-ngot-ngao', '');
    syncAudioChoiceOptions('', p.audio_preset);
    document.getElementById('v_speed').value = 1.15;
    document.getElementById('v_bg_volume').value = 0.28;
    document.getElementById('v_director_prompt').value = p.director_prompt;
    document.getElementById('v_outro_text').value = p.outro_text;
    document.getElementById('v_max_duration').value = p.max_duration;
    document.getElementById('v_max_comments').value = p.max_comments || 10;
    await api('/api/config', 'POST', collectSharedConfig());
    alert(p.alertMsg);
  }

  async function applyAffiliateMode() {
    return applyChannelPreset('tiktok');
  }

  function getDesktopDeviceId() {
    const qs = new URLSearchParams(window.location.search);
    const hw = (qs.get('hw_id') || '').trim();
    if (hw) {
      localStorage.setItem('tvm_device_id', hw);
      return hw;
    }
    let id = localStorage.getItem('tvm_device_id');
    if (!id) {
      id = 'dev_' + Math.random().toString(36).slice(2, 10) + Date.now().toString(36);
      localStorage.setItem('tvm_device_id', id);
    }
    return id;
  }

  async function api(path, method='GET', body=null) {
    const opts = {
      method,
      headers: {
        'Content-Type': 'application/json',
        'X-Device-Id': getDesktopDeviceId(),
      },
    };
    if (body) opts.body = JSON.stringify(body);
    const res = await fetch(path, opts);
    const data = await res.json().catch(() => ({}));
    if (res.status === 402) {
      openLicenseModal(data.error || 'Tài khoản đã hết hạn dùng thử 3 ngày. Vui lòng mua gói 30 ngày (49k) hoặc Key Vĩnh viễn (499k).');
    }
    return data;
  }

  let piperVoices = [];
  let vieneuVoices = [];
  let localMedia = { audio_files: [], video_files: [], audio_presets: [], video_presets: [] };
  const edgeVoices = [
    { value: 'vi-VN-HoaiMyNeural', label: 'Nữ Hoài Mỹ (vi-VN-HoaiMyNeural)' },
    { value: 'vi-VN-NamMinhNeural', label: 'Nam Minh (vi-VN-NamMinhNeural)' },
  ];
  const preferredLabels = {
    ngochuyen: 'ngochuyen (Nữ tâm sự ấm - khuyên dùng)',
    ngochuyen1: 'ngochuyen1 (Nữ tâm sự)',
    ngochuyen2: 'ngochuyen2 (Nữ tâm sự)',
    banmai: 'banmai (Nữ Bắc chuẩn)',
    maiphuong: 'maiphuong (Nữ mượt)',
    manhdung: 'manhdung (Nam trầm ấm)',
    minhquang: 'minhquang (Nam)',
    minhkhang: 'minhkhang (Nam)',
    chieuthanh: 'chieuthanh',
  };

  function _buildVoiceOptions(mode) {
    if (mode === 'piper') {
      return (piperVoices.length ? piperVoices : ['ngochuyen']).map(v => ({
        value: v,
        label: preferredLabels[v] || (v + '.onnx'),
      }));
    }
    if (mode === 'vieneu') {
      return vieneuVoices.map(item => ({ value: item[0], label: item[1] }));
    }
    if (mode === 'edgetts') {
      return edgeVoices;
    }
    if (mode === 'gtts') {
      return [{ value: 'vi', label: 'Google Tiếng Việt (vi)' }];
    }
    return [{ value: '', label: '-- Dùng chung giọng 1 --' }];
  }

  function _populateVoiceSelect(selectEl, mode, preferredVoice=null) {
    const opts = _buildVoiceOptions(mode);
    selectEl.disabled = !mode;
    selectEl.innerHTML = opts.map(o => `<option value="${o.value}">${o.label}</option>`).join('');
    if (preferredVoice && opts.some(o => o.value === preferredVoice)) {
      selectEl.value = preferredVoice;
    } else if (mode === 'piper' && opts.some(o => o.value === 'ngochuyen')) {
      selectEl.value = 'ngochuyen';
    } else if (mode === 'vieneu' && opts.some(o => o.value === 'auto')) {
      selectEl.value = 'auto';
    } else if (mode === 'vieneu' && opts.some(o => o.value === 'clone:vitkechuyen')) {
      selectEl.value = 'clone:vitkechuyen';
    } else if (mode === 'vieneu' && opts.some(o => o.value === 'clone:nho-ngot-ngao')) {
      selectEl.value = 'clone:nho-ngot-ngao';
    }
  }

  function syncVoiceOptions(selectedVoice=null, selectedCommentVoice=null) {
    const ttsEl = document.getElementById('v_tts');
    const voiceEl = document.getElementById('v_voice');
    const cTtsEl = document.getElementById('v_comment_tts');
    const cVoiceEl = document.getElementById('v_comment_voice');
    const vnHint = document.getElementById('v_vieneu_hint');
    const mode1 = ttsEl.value;
    const mode2 = cTtsEl.value;
    if (vnHint) vnHint.style.display = (mode1 === 'vieneu' || mode2 === 'vieneu') ? 'block' : 'none';
    _populateVoiceSelect(voiceEl, mode1, selectedVoice ?? voiceEl.value);
    _populateVoiceSelect(cVoiceEl, mode2, selectedCommentVoice ?? cVoiceEl.value);
  }

  function syncAiSpellcheckUi() {
    const prov = document.getElementById('v_ai_provider').value;
    const keyWrap = document.getElementById('v_ai_key_wrap');
    const modelWrap = document.getElementById('v_ai_model_wrap');
    const lbl = document.getElementById('v_ai_key_label');
    if (keyWrap) keyWrap.style.display = (prov !== 'none' && prov !== 'ollama') ? 'block' : 'none';
    if (modelWrap) modelWrap.style.display = (prov !== 'none') ? 'block' : 'none';
    if (lbl) {
      if (prov === 'gemini') {
        lbl.innerHTML = 'Gemini API Key (<a href="https://aistudio.google.com/apikey" target="_blank" style="color:#60a5fa;">lấy miễn phí tại Google AI Studio</a>)';
      } else if (prov === 'groq') {
        lbl.innerHTML = 'Groq API Key (<a href="https://console.groq.com/keys" target="_blank" style="color:#60a5fa;">lấy miễn phí tại Groq</a>)';
      } else {
        lbl.textContent = 'OpenAI API Key';
      }
    }
  }

  function syncAudioChoiceOptions(bgAudio='', bgPreset='auto') {
    const sel = document.getElementById('v_bg_audio_choice');
    const opts = [
      { value: 'preset:auto', label: '✨ Tự động theo chủ đề (Piano buồn / Lofi chill)' },
    ];
    for (const af of (localMedia.audio_files || [])) {
      opts.push({ value: 'file:' + af.path, label: '🎵 Có sẵn: ' + af.name });
    }
    for (const p of (localMedia.audio_presets || ['lofi', 'sad-piano', 'lofi-2', 'chill-summer'])) {
      opts.push({ value: 'preset:' + p, label: '☁️ Preset nhạc: ' + p });
    }
    opts.push({ value: 'custom', label: '📂 Chọn file / thư mục nhạc riêng...' });
    opts.push({ value: 'none', label: '🔇 Không nhạc nền' });
    sel.innerHTML = opts.map(o => `<option value="${o.value}">${o.label}</option>`).join('');

    if (bgAudio) {
      const matched = (localMedia.audio_files || []).find(f => f.path === bgAudio);
      if (matched) {
        sel.value = 'file:' + matched.path;
      } else {
        sel.value = 'custom';
        document.getElementById('v_bg_audio').value = bgAudio;
      }
    } else if (bgPreset) {
      sel.value = 'preset:' + bgPreset;
    } else {
      sel.value = 'none';
    }
    onAudioChoiceChange();
  }

  function onAudioChoiceChange() {
    const val = document.getElementById('v_bg_audio_choice').value;
    const customWrap = document.getElementById('v_custom_audio_wrap');
    const prevWrap = document.getElementById('v_audio_preview_wrap');
    const player = document.getElementById('v_audio_player');
    customWrap.style.display = (val === 'custom') ? 'block' : 'none';
    if (val.startsWith('file:')) {
      const path = val.slice(5);
      const found = (localMedia.audio_files || []).find(f => f.path === path);
      if (found) {
        player.src = found.url;
        prevWrap.style.display = 'block';
        return;
      }
    }
    player.pause();
    prevWrap.style.display = 'none';
  }

  function resolveAudioSelection() {
    const val = document.getElementById('v_bg_audio_choice').value;
    if (val.startsWith('file:')) return { bg_audio: val.slice(5), bg_audio_preset: '' };
    if (val.startsWith('preset:')) return { bg_audio: '', bg_audio_preset: val.slice(7) };
    if (val === 'custom') return { bg_audio: document.getElementById('v_bg_audio').value.trim(), bg_audio_preset: '' };
    return { bg_audio: '', bg_audio_preset: '' };
  }

  async function browseMedia(inputId, kind, pick) {
    const res = await api('/api/browse', 'POST', { kind, pick });
    if (res.ok && res.path) {
      document.getElementById(inputId).value = res.path;
    }
  }

  async function fetchBgVideoNow(fromHunt=false) {
    const btn = document.getElementById(fromHunt ? 'btnHuntBgAgent' : 'btnFetchBgVid');
    const bgVideo = document.getElementById('v_bg_video').value.trim();
    const huntPrompt = (document.getElementById('v_bg_hunt_prompt')?.value || '').trim();
    const preset = document.getElementById('v_bg_video_preset').value || 'auto-black-gloves';
    const huntCount = Number(document.getElementById('v_bg_hunt_count')?.value || 3);
    const portraitOnly = Boolean(document.getElementById('v_bg_portrait_only')?.checked);
    const pixabayKey = (document.getElementById('v_pixabay_api_key')?.value || '').trim();
    btn.disabled = true;
    btn.textContent = '⏳ Agent đang săn & lọc...';
    try {
      const res = await api('/api/backgrounds/fetch-video', 'POST', {
        bg_video: fromHunt ? '' : bgVideo,
        preset,
        hunt_prompt: fromHunt ? (huntPrompt || preset) : '',
        count: huntCount,
        portrait_only: portraitOnly,
        pixabay_api_key: pixabayKey,
      });
      if (!res.ok) {
        alert(res.error || 'Không tìm/tải được video nền.');
        return;
      }
      if (!fromHunt && (bgVideo.startsWith('http://') || bgVideo.startsWith('https://'))) {
        document.getElementById('v_bg_video').value = res.path;
      }
      const extra = (res.rejected && res.rejected.length) ? ` (đã lọc bỏ ${res.rejected.length} clip lỗi/viền đen)` : '';
      alert(`✅ Agent đã săn ${res.count || 1} clip sạch${extra}:\n` + (res.names || [res.name]).join('\n'));
    } finally {
      btn.disabled = false;
      btn.textContent = fromHunt ? '🕵️ Agent tự săn' : '🔍 Săn 3 clip';
    }
  }

  async function previewVoice(which='primary') {
    const isComment = (which === 'comment' && document.getElementById('v_comment_tts').value);
    const payload = {
      tts: isComment ? document.getElementById('v_comment_tts').value : document.getElementById('v_tts').value,
      voice: isComment ? document.getElementById('v_comment_voice').value : document.getElementById('v_voice').value,
      speed: Number(document.getElementById('v_speed').value || 1.15),
    };
    const wrap = document.getElementById(isComment ? 'v_comment_voice_preview_wrap' : 'v_voice_preview_wrap');
    const player = document.getElementById(isComment ? 'v_comment_voice_player' : 'v_voice_player');
    const res = await api('/api/preview-voice', 'POST', payload);
    if (!res.ok) {
      alert(res.error || 'Không thể tạo giọng nghe thử');
      return;
    }
    player.src = res.url;
    wrap.style.display = 'block';
    player.play().catch(() => {});
  }

  async function runDirectorPreview() {
    const btn = document.getElementById('btnDirectorPreview');
    const box = document.getElementById('v_director_result');
    const summaryEl = document.getElementById('v_director_summary');
    const player = document.getElementById('v_director_player');
    btn.disabled = true;
    btn.textContent = '⏳ Agent đang phân tích & edit...';
    try {
      const payload = {
        director_prompt: document.getElementById('v_director_prompt').value.trim(),
        speed: Number(document.getElementById('v_speed').value || 1.15),
        bg_volume: Number(document.getElementById('v_bg_volume').value || 0.28),
        bg_video: document.getElementById('v_bg_video').value.trim(),
        bg_video_preset: document.getElementById('v_bg_video_preset').value,
      };
      const res = await api('/api/director-preview', 'POST', payload);
      if (!res.ok) {
        alert(res.error || 'Agent edit thử thất bại');
        return;
      }
      const p = res.plan;
      summaryEl.innerHTML =
        `<div>🎙️ <strong>Giọng:</strong> ${escHtml(p.voice_name)} (${escHtml(p.voice_reason)})</div>` +
        `<div>🎬 <strong>Video nền:</strong> <code>${escHtml(res.video_name || 'Canvas')}</code> • ${escHtml(p.visual.style_label)}</div>` +
        `<div>🎶 <strong>Nhạc + Master:</strong> ${escHtml(p.music.label)} — <code>${escHtml(res.track_name || '')}</code> (Auto-Ducking x${p.music.duck_ratio}, Fade ${p.music.fade_in}s/${p.music.fade_out}s)</div>`;
      player.src = res.preview_url;
      box.style.display = 'block';
      player.play().catch(() => {});
    } finally {
      btn.disabled = false;
      btn.textContent = '🎬 Agent edit thử';
    }
  }

  function collectSharedConfig() {
    const splitCsv = v => v.split(',').map(s => s.trim()).filter(Boolean);
    const aud = resolveAudioSelection();
    return {
      keywords: splitCsv(document.getElementById('a_keywords').value),
      users: splitCsv(document.getElementById('a_users').value),
      feed: document.getElementById('a_feed').checked,
      vietnamese_only: document.getElementById('a_vi_only').checked,
      count: Number(document.getElementById('a_count').value || 2),
      auto_hook_style: document.getElementById('a_hook').value,
      min_viral_score: Number(document.getElementById('a_score').value),
      min_likes: Number(document.getElementById('a_min_likes').value || 50),
      min_replies: Number(document.getElementById('a_min_replies').value || 10),
      blocked_words: splitCsv(document.getElementById('a_blocked').value),
      layout: document.getElementById('v_layout').value,
      card_theme: document.getElementById('v_card_theme').value,
      sort: document.getElementById('v_sort').value,
      max_comments: Number(document.getElementById('v_max_comments').value || 8),
      max_duration: Number(document.getElementById('v_max_duration').value || 55),
      tts: document.getElementById('v_tts').value,
      voice: document.getElementById('v_voice').value,
      comment_tts: document.getElementById('v_comment_tts').value,
      comment_voice: document.getElementById('v_comment_voice').value,
      alternate_voices: document.getElementById('v_alternate_voices').checked,
      ai_spellcheck_provider: document.getElementById('v_ai_provider').value,
      ai_spellcheck_api_key: document.getElementById('v_ai_key').value.trim(),
      ai_spellcheck_model: document.getElementById('v_ai_model').value.trim(),
      speed: Number(document.getElementById('v_speed').value || 1.15),
      bg_video: document.getElementById('v_bg_video').value.trim(),
      bg_video_preset: document.getElementById('v_bg_video_preset').value,
      bg_audio: aud.bg_audio,
      bg_audio_preset: aud.bg_audio_preset,
      bg_volume: Number(document.getElementById('v_bg_volume').value || 0.28),
      director_prompt: document.getElementById('v_director_prompt').value.trim(),
      outro_text: document.getElementById('v_outro_text').value.trim(),
      video_goal: document.getElementById('v_video_goal')?.value || 'view',
      product_image: (document.getElementById('v_video_goal')?.value || 'view') !== 'view' ? (document.getElementById('v_product_image')?.value || '').trim() : '',
      product_title: (document.getElementById('v_video_goal')?.value || 'view') !== 'view' ? (document.getElementById('v_product_title')?.value || '').trim() : '',
      product_pitch: (document.getElementById('v_video_goal')?.value || 'view') !== 'view' ? (document.getElementById('v_product_pitch')?.value || '').trim() : '',
      product_url: (document.getElementById('v_video_goal')?.value || 'view') !== 'view' ? (document.getElementById('v_product_url')?.value || '').trim() : '',
      extra_reviews: (document.getElementById('v_video_goal')?.value || 'view') === 'affiliate_reviews' ? [
        { text: (document.getElementById('v_rev1_text')?.value || '').trim(), image: (document.getElementById('v_rev1_img')?.value || '').trim() },
        { text: (document.getElementById('v_rev2_text')?.value || '').trim(), image: (document.getElementById('v_rev2_img')?.value || '').trim() },
        { text: (document.getElementById('v_rev3_text')?.value || '').trim(), image: (document.getElementById('v_rev3_img')?.value || '').trim() },
        { text: (document.getElementById('v_rev4_text')?.value || '').trim(), image: (document.getElementById('v_rev4_img')?.value || '').trim() }
      ].filter(r => r.text || r.image) : [],
      pixabay_api_key: (document.getElementById('v_pixabay_api_key')?.value || '').trim(),
      bg_hunt_portrait_only: Boolean(document.getElementById('v_bg_portrait_only')?.checked),
      hide_author: document.getElementById('v_hide_author').checked,
      no_grid: document.getElementById('v_no_grid').checked,
      cdp_url: document.getElementById('v_cdp_url').value.trim(),
      telegram_bot_token: document.getElementById('tg_token').value.trim(),
      telegram_chat_id: document.getElementById('tg_chat_id').value.trim(),
      telegram_allowed_chat_ids: splitCsv(document.getElementById('tg_allowed_ids').value),
      telegram_public_mode: document.getElementById('tg_public_mode').checked,
      telegram_auto_schedule: document.getElementById('tg_auto_schedule').checked,
      telegram_schedule_time: document.getElementById('tg_schedule_time').value.trim() || '20:00',
      telegram_schedule_mode: document.getElementById('tg_schedule_mode').value || 'auto_render',
      telegram_daily_per_channel: Number(document.getElementById('tg_daily_per_channel').value || 1),
      telegram_topic: document.getElementById('t_topic').value,
      telegram_limit: Number(document.getElementById('tg_limit').value || 5),
      youtube_auto_upload: Boolean(document.getElementById('yt_auto_upload')?.checked),
      youtube_privacy_mode: document.getElementById('yt_privacy_mode')?.value || 'schedule',
      youtube_schedule_time: (document.getElementById('yt_schedule_time')?.value || '20:00').trim(),
      tiktok_auto_upload: Boolean(document.getElementById('tt_auto_upload')?.checked),
      tiktok_privacy_mode: document.getElementById('tt_privacy_mode')?.value || 'draft',
      tiktok_schedule_time: (document.getElementById('tt_schedule_time')?.value || '20:00').trim(),
      fb_page_id: (document.getElementById('fb_page_id')?.value || '').trim(),
      fb_page_access_token: (document.getElementById('fb_page_access_token')?.value || '').trim(),
      fb_app_id: (document.getElementById('fb_app_id')?.value || '').trim(),
      fb_app_secret: (document.getElementById('fb_app_secret')?.value || '').trim(),
      fb_privacy_mode: document.getElementById('fb_privacy_mode')?.value || 'schedule',
      fb_schedule_time: (document.getElementById('fb_schedule_time')?.value || '20:00').trim(),
    };
  }

  async function loadConfig() {
    const [vres, mres, cfg] = await Promise.all([
      api('/api/voices'),
      api('/api/media'),
      api('/api/config'),
    ]);
    piperVoices = vres.piper || [];
    vieneuVoices = vres.vieneu || [];
    localMedia = mres || localMedia;
    document.getElementById('a_keywords').value = (cfg.keywords || []).join(', ');
    document.getElementById('a_users').value = (cfg.users || []).join(', ');
    document.getElementById('a_hook').value = cfg.auto_hook_style || 'off';
    document.getElementById('a_score').value = cfg.min_viral_score ?? 0;
    document.getElementById('a_count').value = cfg.count ?? 2;
    document.getElementById('a_min_likes').value = cfg.min_likes ?? 50;
    document.getElementById('a_min_replies').value = cfg.min_replies ?? 10;
    document.getElementById('a_blocked').value = (cfg.blocked_words || []).join(', ');
    document.getElementById('a_vi_only').checked = cfg.vietnamese_only !== false;
    document.getElementById('a_feed').checked = Boolean(cfg.feed);

    document.getElementById('v_layout').value = cfg.layout || 'overlay';
    document.getElementById('v_card_theme').value = cfg.card_theme || 'light';
    document.getElementById('v_sort').value = cfg.sort || 'likes';
    document.getElementById('v_bg_video').value = cfg.bg_video || '';
    document.getElementById('v_bg_video_preset').value = cfg.bg_video_preset || '';
    document.getElementById('v_max_comments').value = cfg.max_comments ?? 8;
    document.getElementById('v_max_duration').value = cfg.max_duration ?? 55;
    document.getElementById('v_bg_volume').value = cfg.bg_volume ?? 0.28;
    document.getElementById('v_tts').value = cfg.tts || 'vieneu';
    document.getElementById('v_comment_tts').value = cfg.comment_tts ?? '';
    document.getElementById('v_ai_provider').value = cfg.ai_spellcheck_provider || 'none';
    document.getElementById('v_ai_key').value = cfg.ai_spellcheck_api_key || '';
    document.getElementById('v_ai_model').value = cfg.ai_spellcheck_model || '';
    document.getElementById('v_speed').value = cfg.speed ?? 1.15;
    document.getElementById('v_director_prompt').value = cfg.director_prompt || '';
    document.getElementById('v_outro_text').value = cfg.outro_text || '';
    if (document.getElementById('v_pixabay_api_key')) {
      document.getElementById('v_pixabay_api_key').value = cfg.pixabay_api_key || '';
    }
    if (document.getElementById('v_bg_portrait_only')) {
      document.getElementById('v_bg_portrait_only').checked = Boolean(cfg.bg_hunt_portrait_only);
    }
    document.getElementById('v_hide_author').checked = Boolean(cfg.hide_author);
    document.getElementById('v_no_grid').checked = Boolean(cfg.no_grid);
    document.getElementById('v_cdp_url').value = cfg.cdp_url || '';
    document.getElementById('tg_token').value = cfg.telegram_bot_token || '';
    document.getElementById('tg_chat_id').value = cfg.telegram_chat_id || '';
    document.getElementById('tg_allowed_ids').value = (cfg.telegram_allowed_chat_ids || []).join(', ');
    document.getElementById('tg_public_mode').checked = cfg.telegram_public_mode !== false;
    document.getElementById('tg_auto_schedule').checked = Boolean(cfg.telegram_auto_schedule);
    document.getElementById('tg_schedule_time').value = cfg.telegram_schedule_time || '20:00';
    document.getElementById('tg_schedule_mode').value = cfg.telegram_schedule_mode || 'auto_render';
    document.getElementById('tg_daily_per_channel').value = cfg.telegram_daily_per_channel ?? 1;
    document.getElementById('tg_limit').value = cfg.telegram_limit ?? 5;
    if (document.getElementById('yt_auto_upload')) {
      document.getElementById('yt_auto_upload').checked = Boolean(cfg.youtube_auto_upload);
      document.getElementById('yt_privacy_mode').value = cfg.youtube_privacy_mode || 'schedule';
      document.getElementById('yt_schedule_time').value = cfg.youtube_schedule_time || '20:00';
    }
    if (document.getElementById('tt_auto_upload')) {
      document.getElementById('tt_auto_upload').checked = Boolean(cfg.tiktok_auto_upload);
      document.getElementById('tt_privacy_mode').value = cfg.tiktok_privacy_mode || 'draft';
      document.getElementById('tt_schedule_time').value = cfg.tiktok_schedule_time || '20:00';
    }
    if (document.getElementById('fb_page_id')) {
      document.getElementById('fb_page_id').value = cfg.fb_page_id || '';
      document.getElementById('fb_page_access_token').value = cfg.fb_page_access_token || '';
      if (document.getElementById('fb_app_id')) document.getElementById('fb_app_id').value = cfg.fb_app_id || '1084619297370640';
      if (document.getElementById('fb_app_secret')) document.getElementById('fb_app_secret').value = cfg.fb_app_secret || '';
      document.getElementById('fb_privacy_mode').value = cfg.fb_privacy_mode || 'schedule';
      document.getElementById('fb_schedule_time').value = cfg.fb_schedule_time || '11:00,20:00';
    }
    if (cfg.telegram_topic) document.getElementById('t_topic').value = cfg.telegram_topic;
    if (document.getElementById('v_alternate_voices')) {
      document.getElementById('v_alternate_voices').checked = Boolean(cfg.alternate_voices);
    }
    syncVoiceOptions(cfg.voice || null, cfg.comment_voice || null);
    syncAiSpellcheckUi();
    syncAudioChoiceOptions(cfg.bg_audio || '', cfg.bg_audio_preset ?? 'auto');
  }

  function selectVideoGoal(goal) {
    const sel = document.getElementById('v_video_goal');
    if (sel) sel.value = goal;
    toggleAffiliateFields();
  }

  function toggleAffiliateFields() {
    const goal = document.getElementById('v_video_goal')?.value || 'view';
    const box = document.getElementById('v_affiliate_box');
    const revBox = document.getElementById('v_reviews_box');
    const bView = document.getElementById('btnGoalView');
    const bQc = document.getElementById('btnGoalQc');
    if (box) box.style.display = (goal !== 'view') ? 'block' : 'none';
    if (revBox) revBox.style.display = (goal === 'affiliate_reviews') ? 'block' : 'none';
    if (bView && bQc) {
      bView.className = (goal === 'view') ? 'btn btn-primary' : 'btn btn-secondary';
      bQc.className = (goal !== 'view') ? 'btn btn-primary' : 'btn btn-secondary';
    }
  }

  async function saveAutoConfig() {
    await api('/api/config', 'POST', collectSharedConfig());
    alert('Đã lưu cài đặt mặc định vào threads_auto.json!');
  }

  async function runSingle() {
    const url = document.getElementById('s_url').value.trim();
    if (!url) { alert('Bạn chưa dán link Threads!'); return; }
    const hook_style = document.getElementById('s_hook').value;
    if (hook_style !== 'off' && document.getElementById('v_ai_provider').value === 'none')
      return alert('Chọn nhà cung cấp AI ở mục sửa chính tả trước khi tạo hook.');
    const shared = collectSharedConfig();
    await api('/api/config', 'POST', shared);
    const res = await api('/api/run', 'POST', { mode: 'single', url, hook_style, ...shared });
    if (!res.ok) alert(res.error || 'Không thể chạy');
    refreshStatus();
  }

  async function runStory(customInput = '', customStyle = '') {
    const raw = (customInput || document.getElementById('story_input').value).trim();
    if (!raw) { alert('Bạn chưa dán link hoặc nội dung bài tâm sự!'); return; }
    const style = customStyle || document.getElementById('story_style').value || 'cards';
    const storyChannel = document.getElementById('story_channel').value || 'youtube';
    const shared = collectSharedConfig();
    await api('/api/config', 'POST', shared);
    const res = await api('/api/run', 'POST', {
      mode: 'story',
      story_input: raw,
      story_style: style,
      story_channel: storyChannel,
      ...shared,
    });
    if (!res.ok) alert(res.error || 'Không thể chạy');
    refreshStatus();
  }

  async function scanRedditStories() {
    const preset = document.getElementById('story_reddit_preset').value || 'confession';
    const btn = document.getElementById('btnRedditScan');
    const listEl = document.getElementById('redditList');
    btn.disabled = true;
    btn.textContent = '⏳ Đang quét...';
    listEl.innerHTML = '<div class="subtitle">Đang lấy bài thảo luận nổi bật từ Reddit...</div>';
    try {
      const res = await api('/api/reddit/scan', 'POST', { preset, limit: 6 });
      if (!res.ok) {
        listEl.innerHTML = `<div class="subtitle" style="color:#f87171;">❌ ${escHtml(res.error || 'Lỗi quét Reddit')}</div>`;
        return;
      }
      const items = res.items || [];
      if (!items.length) {
        listEl.innerHTML = '<div class="subtitle">Không tìm thấy bài phù hợp trong tuần này.</div>';
        return;
      }
      listEl.innerHTML = items.map((it, idx) => `
        <div class="trend-card">
          <div class="trend-head">
            <span><strong>#${idx + 1} ${escHtml(it.subreddit || 'reddit')} • u/${escHtml(it.author || '')}</strong></span>
            <span class="trend-score">Điểm: ${it.trend_score}</span>
          </div>
          <div class="trend-reason">📊 ${escHtml(it.reason || '')}</div>
          <div class="trend-body">${escHtml((it.title || '') + (it.body ? '\n' + it.body.slice(0, 220) + '...' : ''))}</div>
          <div class="actions" style="margin-top:8px;">
            <button type="button" class="btn btn-primary" style="padding:7px 11px;font-size:12.5px;" onclick='runStory(${JSON.stringify(it.url)}, "cards")'>📖 Dựng Thẻ</button>
            <button type="button" class="btn btn-secondary" style="padding:7px 11px;font-size:12.5px;" onclick='runStory(${JSON.stringify(it.url)}, "subtitle")'>🎬 Phụ Đề ASMR</button>
            <a class="btn btn-secondary" style="padding:7px 11px;font-size:12.5px;text-decoration:none;" href="${escHtml(it.url)}" target="_blank">🔗 Mở Reddit</a>
          </div>
        </div>
      `).join('');
    } finally {
      btn.disabled = false;
      btn.textContent = '🔴 Quét Reddit Hot';
    }
  }

  async function runAuto() {
    const score = document.getElementById('a_score');
    if (!score.reportValidity()) return;
    if ((Number(score.value) || document.getElementById('a_hook').value !== 'off')
        && document.getElementById('v_ai_provider').value === 'none')
      return alert('Chọn nhà cung cấp AI ở mục sửa chính tả để tạo hook hoặc chấm điểm.');
    await api('/api/config', 'POST', collectSharedConfig());
    const res = await api('/api/run', 'POST', { mode: 'auto' });
    if (!res.ok) alert(res.error || 'Không thể chạy');
    refreshStatus();
  }

  function escHtml(str) {
    return String(str || '')
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;');
  }

  async function runResearch() {
    const shared = collectSharedConfig();
    await api('/api/config', 'POST', shared);
    const customKws = document.getElementById('t_keywords').value.trim();
    const res = await api('/api/run', 'POST', {
      mode: 'research',
      topic: document.getElementById('t_topic').value,
      keywords: customKws,
      limit: Number(document.getElementById('t_limit').value || 6),
      feed: document.getElementById('t_feed').checked,
      min_likes: shared.min_likes,
      min_replies: shared.min_replies,
      vietnamese_only: shared.vietnamese_only,
    });
    if (!res.ok) alert(res.error || 'Không thể chạy Agent');
    refreshStatus();
  }

  async function saveYouTubeClientSecret() {
    const raw = (document.getElementById('yt_client_json')?.value || '').trim();
    if (!raw) { alert('Hãy dán nội dung file client_secret.json từ Google Cloud trước!'); return; }
    const res = await api('/api/youtube/save-secret', 'POST', { raw });
    if (!res.ok) { alert(res.error || 'Không thể lưu OAuth secret'); return; }
    document.getElementById('yt_client_json').value = '';
    alert('✅ Đã lưu Google OAuth Client Secret! Bây giờ bấm "🔑 Kết nối Google / YouTube".');
    refreshStatus();
  }

  async function connectYouTubeOAuth() {
    const btn = document.getElementById('btnYtConnect');
    btn.disabled = true;
    btn.textContent = '⏳ Đang mở Google đăng nhập...';
    try {
      await api('/api/config', 'POST', collectSharedConfig());
      const res = await api('/api/youtube/auth', 'POST', {});
      if (!res.ok) {
        alert(res.error || 'Kết nối YouTube thất bại');
        return;
      }
      alert('✅ Đã kết nối kênh YouTube: ' + (res.channel_title || res.channel_handle || res.channel_id));
      refreshStatus();
    } finally {
      btn.disabled = false;
      btn.textContent = '🔑 Kết nối Google / YouTube';
    }
  }

  async function connectTikTokStudio() {
    const btn = document.getElementById('btnTtConnect');
    btn.disabled = true;
    btn.textContent = '⏳ Đang mở trình duyệt quét QR TikTok...';
    try {
      await api('/api/config', 'POST', collectSharedConfig());
      const res = await api('/api/tiktok/auth', 'POST', {});
      if (!res.ok) {
        alert(res.error || 'Kết nối TikTok Studio thất bại');
        return;
      }
      alert('✅ Đã lưu phiên đăng nhập TikTok Studio thành công!');
      refreshStatus();
    } finally {
      btn.disabled = false;
      btn.textContent = '📱 Kết nối TikTok (Quét QR)';
    }
  }

  async function testFacebookConnection() {
    const btn = document.getElementById('btnFbTest');
    const old = btn.textContent;
    btn.disabled = true;
    btn.textContent = '⏳ Đang kiểm tra FB Page...';
    try {
      await api('/api/config', 'POST', collectSharedConfig());
      const res = await api('/api/facebook/test', 'POST', {});
      if (!res.ok) {
        alert('❌ ' + (res.error || 'Không kết nối được Facebook Page'));
        return;
      }
      alert(`✅ Kết nối thành công!\nFanpage: ${res.name} (ID: ${res.id})`);
    } finally {
      btn.disabled = false;
      btn.textContent = old;
    }
  }

  async function exchangeFacebookPermanentToken() {
    const btn = document.getElementById('btnFbPerm');
    const old = btn.textContent;
    btn.disabled = true;
    btn.textContent = '⏳ Đang đổi sang Token Vĩnh Viễn...';
    try {
      await api('/api/config', 'POST', collectSharedConfig());
      const res = await api('/api/facebook/exchange-token', 'POST', {});
      if (!res.ok) {
        alert('❌ ' + (res.error || 'Không đổi được token'));
        return;
      }
      if (res.page_id) document.getElementById('fb_page_id').value = res.page_id;
      if (res.access_token) document.getElementById('fb_page_access_token').value = res.access_token;
      alert(`✅ Đã đổi & lưu Page Token VĨNH VIỄN thành công!\nFanpage: ${res.page_name} (ID: ${res.page_id})\nTừ giờ không bị hết hạn nữa nhé!`);
    } finally {
      btn.disabled = false;
      btn.textContent = old;
    }
  }

  async function syncYtToFb(btnEl) {
    if (!confirm('Tự động tìm các video sạch đã lên YouTube nhưng chưa có trên Facebook Reels để hẹn giờ đăng dần (11:00 & 20:00)?')) return;
    const old = btnEl.textContent;
    btnEl.disabled = true;
    btnEl.textContent = '⏳ Đang đồng bộ YT → FB...';
    try {
      const res = await api('/api/videos/sync-yt-to-fb', 'POST', { limit: 10 });
      if (!res.ok) {
        alert('❌ ' + (res.error || 'Đồng bộ YT → FB thất bại'));
        return;
      }
      const lines = (res.scheduled || []).map(x => `• ${x.name} → ${x.publish_at}`);
      alert(`✅ Đã hẹn giờ ${res.count || 0} video từ YouTube sang Facebook Reels!\n` + (lines.join('\n') || 'Tất cả video sạch trên YouTube đều đã có trên Facebook.'));
      await loadVideos();
    } finally {
      btnEl.disabled = false;
      btnEl.textContent = old;
    }
  }

  async function uploadVideoYtAndFb(videoName, btnEl) {
    const old = btnEl.textContent;
    btnEl.disabled = true;
    btnEl.textContent = '⏳ Đang up YT + FB...';
    try {
      await api('/api/config', 'POST', collectSharedConfig());
      const [ytRes, fbRes] = await Promise.all([
        api('/api/videos/youtube-upload', 'POST', { name: videoName }).catch(e => ({ ok: false, error: String(e) })),
        api('/api/videos/facebook-upload', 'POST', { name: videoName }).catch(e => ({ ok: false, error: String(e) })),
      ]);
      const ytMsg = ytRes && ytRes.ok
        ? `✅ YouTube: ${(ytRes.upload?.publish_at || ytRes.upload?.privacy_status || 'Đã đẩy')}`
        : `❌ YouTube: ${ytRes?.error || 'Lỗi'}`;
      const fbMsg = fbRes && fbRes.ok
        ? `✅ Facebook: ${(fbRes.upload?.publish_at || fbRes.upload?.privacy_mode || 'Đã đẩy')}`
        : `❌ Facebook: ${fbRes?.error || 'Lỗi'}`;
      alert(`${ytMsg}\n${fbMsg}`);
      await loadVideos();
    } finally {
      btnEl.disabled = false;
      btnEl.textContent = old;
    }
  }

  async function uploadVideoFacebook(videoName, btnEl) {
    const old = btnEl.textContent;
    btnEl.disabled = true;
    btnEl.textContent = '⏳ Đang up FB Reels...';
    try {
      await api('/api/config', 'POST', collectSharedConfig());
      const res = await api('/api/videos/facebook-upload', 'POST', { name: videoName });
      if (!res.ok) {
        alert('❌ ' + (res.error || 'Upload Facebook Reels thất bại'));
        return;
      }
      const r = res.upload || {};
      alert('✅ Đã đẩy lên Facebook Reels!\nChế độ: ' + (r.privacy_mode || 'schedule') + (r.note ? ('\n' + r.note) : ''));
      await loadVideos();
    } finally {
      btnEl.disabled = false;
      btnEl.textContent = old;
    }
  }

  async function uploadVideoTikTok(videoName, btnEl) {
    const old = btnEl.textContent;
    btnEl.disabled = true;
    btnEl.textContent = '⏳ Đang up TikTok...';
    try {
      await api('/api/config', 'POST', collectSharedConfig());
      const res = await api('/api/videos/tiktok-upload', 'POST', { name: videoName });
      if (!res.ok) {
        alert(res.error || 'Upload TikTok Studio thất bại');
        return;
      }
      const r = res.upload || {};
      alert('✅ Đã đẩy lên TikTok Studio!\nChế độ: ' + (r.privacy_mode || 'draft') + (r.note ? ('\n' + r.note) : ''));
      await loadVideos();
    } finally {
      btnEl.disabled = false;
      btnEl.textContent = old;
    }
  }

  async function uploadVideoYouTube(videoName, btnEl) {
    const old = btnEl.textContent;
    btnEl.disabled = true;
    btnEl.textContent = '⏳ Đang up YTB...';
    try {
      await api('/api/config', 'POST', collectSharedConfig());
      const res = await api('/api/videos/youtube-upload', 'POST', { name: videoName });
      if (!res.ok) {
        alert(res.error || 'Upload YouTube thất bại');
        return;
      }
      const r = res.upload || {};
      alert('✅ Đã upload lên YouTube Studio!\nTrạng thái/Lịch: ' + (r.publish_at || r.privacy_status || 'private') + (r.thumbnail_uploaded ? '\n🖼️ Đã tự gắn ảnh bìa Thumbnail!' : '') + (r.note ? ('\n' + r.note) : ''));
      await loadVideos();
    } finally {
      btnEl.disabled = false;
      btnEl.textContent = old;
    }
  }

  async function detectTelegramChat() {
    const token = document.getElementById('tg_token').value.trim();
    if (!token) { alert('Hãy dán Telegram Bot Token trước!'); return; }
    const res = await api('/api/telegram/detect', 'POST', { token });
    if (!res.ok) { alert(res.error || 'Không thể kết nối Telegram Bot'); return; }
    if (!res.chat_id) {
      alert('Đã kết nối bot @' + (res.bot_username || '') + '! Bạn hãy mở Telegram nhắn /start cho bot đó rồi bấm Tự dò lại.');
      return;
    }
    document.getElementById('tg_chat_id').value = res.chat_id;
    await api('/api/config', 'POST', collectSharedConfig());
    alert('Đã nhận Chat ID: ' + res.chat_id + ' (@' + (res.username || '') + ') và lưu vào cấu hình!');
  }

  let tgRunningState = false;
  async function toggleTelegramBot() {
    await api('/api/config', 'POST', collectSharedConfig());
    const endpoint = tgRunningState ? '/api/telegram/stop' : '/api/telegram/start';
    const res = await api(endpoint, 'POST', {});
    if (!res.ok) alert(res.error || 'Không thể đổi trạng thái Bot');
    refreshStatus();
  }

  async function pushTelegramNow() {
    const shared = collectSharedConfig();
    if (!shared.telegram_bot_token || !shared.telegram_chat_id) {
      alert('Vui lòng nhập Bot Token và Chat ID trước khi gửi qua Telegram!');
      return;
    }
    await api('/api/config', 'POST', shared);
    const res = await api('/api/run', 'POST', {
      mode: 'push_telegram',
      topic: shared.telegram_topic,
      limit: shared.telegram_limit,
    });
    if (!res.ok) alert(res.error || 'Không thể chạy');
    refreshStatus();
  }

  async function runAutoChannelsNow() {
    const shared = collectSharedConfig();
    if (!shared.telegram_bot_token || !shared.telegram_chat_id) {
      alert('Vui lòng nhập Bot Token và Chat ID trước khi tự dựng 2 kênh gửi Telegram!');
      return;
    }
    await api('/api/config', 'POST', shared);
    const res = await api('/api/run', 'POST', {
      mode: 'auto_channels',
      per_channel: shared.telegram_daily_per_channel || 1,
    });
    if (!res.ok) alert(res.error || 'Không thể chạy');
    refreshStatus();
  }

  async function createVideoFromTrend(url) {
    const shared = collectSharedConfig();
    shared.video_goal = 'view';
    shared.product_image = '';
    shared.product_title = '';
    shared.product_pitch = '';
    shared.product_url = '';
    shared.extra_reviews = [];
    await api('/api/config', 'POST', shared);
    const res = await api('/api/run', 'POST', { mode: 'single', url, ...shared });
    if (!res.ok) {
      alert(res.error || 'Không thể tạo video');
      return;
    }
    document.getElementById('s_url').value = url;
    refreshStatus();
  }

  function prepareQcFromTrend(url, productHint) {
    if (document.getElementById('s_url')) document.getElementById('s_url').value = url;
    if (document.getElementById('v_product_title') && productHint) {
      document.getElementById('v_product_title').value = productHint;
    }
    selectVideoGoal('affiliate_reviews');
    const box = document.getElementById('v_affiliate_box');
    if (box) box.scrollIntoView({ behavior: 'smooth', block: 'center' });
    const pUrl = document.getElementById('v_product_url');
    if (pUrl) setTimeout(() => pUrl.focus(), 350);
  }

  async function loadTrends() {
    const data = await api('/api/trends');
    const report = data.report || {};
    const items = report.items || [];
    const metaEl = document.getElementById('trendMeta');
    const termsEl = document.getElementById('trendHotTerms');
    const listEl = document.getElementById('trendList');

    if (!report.updated_at) {
      metaEl.textContent = 'Chưa có dữ liệu nghiên cứu. Chọn chủ đề rồi bấm "Agent Nghiên Cứu Trend Ngay" (0 tốn token AI).';
      termsEl.innerHTML = '';
      listEl.innerHTML = '';
      return;
    }

    const dt = new Date(report.updated_at * 1000).toLocaleString('vi-VN');
    metaEl.innerHTML = `<strong>${escHtml(report.topic_label || '')}</strong> • Cập nhật: ${escHtml(dt)} • Đã quét ${report.total_scanned || 0} bài VN, lọc top ${items.length} bài hay nhất:`;

    const terms = report.hot_terms || [];
    termsEl.innerHTML = terms.length
      ? '<span style="font-size:12px;color:var(--muted);align-self:center;">Cụm từ hot:</span>' +
        terms.map(t => `<button type="button" class="chip" data-term="${escHtml(t)}" onclick="document.getElementById('t_keywords').value=this.dataset.term">${escHtml(t)}</button>`).join('')
      : '';

    if (!items.length) {
      listEl.innerHTML = '<div style="color:var(--muted);font-size:13px;">Chưa tìm thấy bài phù hợp ngưỡng hiện tại (thử giảm Min Likes/Replies hoặc đổi chủ đề).</div>';
      return;
    }

    listEl.innerHTML = items.map((item, idx) => {
      const cmts = (item.top_comments || []).slice(0, 4).map(c => `
        <div class="trend-cmt">
          <strong>@${escHtml(c.author || 'ẩn danh')}</strong> (${c.likes || 0} ♥): ${escHtml(c.text)}
        </div>
      `).join('');
      const aff = item.affiliate_research;
      const affBox = (aff && aff.primary_keyword) ? `
        <div style="margin-top:8px; padding:8px 10px; border-radius:8px; background:#0d1a26; border:1px solid #1e3a5f; font-size:12px;">
          <div><strong>🛒 Gợi ý gắn Affiliate:</strong> ${escHtml(aff.summary || aff.primary_keyword)}</div>
          <div style="margin-top:4px; display:flex; gap:8px; flex-wrap:wrap; align-items:center;">
            <span>Từ khoá tìm giỏ: <code>${escHtml(aff.primary_keyword)}</code></span>
            <button type="button" class="btn btn-secondary" style="padding:2px 8px; font-size:11px;" onclick='navigator.clipboard.writeText(${JSON.stringify(aff.primary_keyword)}); this.textContent="✅ Đã copy";'>📋 Copy</button>
            ${aff.shopee_url ? `<a class="dl" href="${escHtml(aff.shopee_url)}" target="_blank">🛍️ Tìm Shopee</a>` : ''}
            ${aff.tiktok_search_url ? `<a class="dl" href="${escHtml(aff.tiktok_search_url)}" target="_blank">🎵 Tìm TikTok</a>` : ''}
          </div>
        </div>` : '';
      const cTags = item.channel_tags;
      const cTagBox = (cTags && cTags.category_label) ? `
        <div style="margin-top:6px; display:flex; gap:6px; flex-wrap:wrap; align-items:center; font-size:12px;">
          <span style="padding:2px 8px; border-radius:6px; background:#1c2536; color:#93c5fd;">${escHtml(cTags.category_label)}</span>
          <span style="padding:2px 8px; border-radius:6px; background:#1f2937; color:#fcd34d;">${escHtml(cTags.affiliate_fit || '')}</span>
          ${(cTags.recommended_tags || []).length ? `<code style="font-size:11px;">${escHtml(cTags.recommended_tags.join(' '))}</code>` : ''}
        </div>` : '';
      return `
        <div class="trend-card">
          <div class="trend-head">
            <span><strong>#${idx + 1} @${escHtml(item.author || 'threads')}</strong></span>
            <span class="trend-score">Điểm Trend: ${item.trend_score}</span>
          </div>
          <div class="trend-reason">✨ ${escHtml(item.reason)}</div>
          ${cTagBox}
          <div class="trend-body">${escHtml(item.text)}</div>
          ${cmts ? `<div class="trend-cmts">${cmts}</div>` : ''}
          ${affBox}
          <div class="actions" style="margin-top:10px;">
            <button type="button" class="btn btn-primary" style="padding:8px 13px;font-size:13px;" onclick='createVideoFromTrend(${JSON.stringify(item.url)})'>🎬 Tạo Video Viral (Flow cũ)</button>
            <button type="button" class="btn btn-secondary" style="padding:8px 13px;font-size:13px; border-color:#ea580c; color:#fdba74;" onclick='prepareQcFromTrend(${JSON.stringify(item.url)}, ${JSON.stringify((aff && (aff.vision_product_name || aff.primary_keyword)) || "")})'>📢 Làm Video Q/C (Bán hàng)</button>
            <a class="btn btn-secondary" style="padding:8px 13px;font-size:13px;text-decoration:none;" href="${escHtml(item.url)}" target="_blank">🔗 Mở trên Threads</a>
          </div>
        </div>
      `;
    }).join('');
  }

  function toggleCookiePanel() {
    const el = document.getElementById('cookieImportPanel');
    el.style.display = (el.style.display === 'none') ? 'block' : 'none';
  }

  async function importCookies() {
    const raw = document.getElementById('rawCookieInput').value.trim();
    if (!raw) { alert('Bạn chưa dán cookie hoặc sessionid!'); return; }
    const res = await api('/api/threads/import-cookies', 'POST', { raw });
    if (!res.ok) {
      alert(res.error || 'Không thể lưu cookie');
      return;
    }
    document.getElementById('rawCookieInput').value = '';
    document.getElementById('cookieImportPanel').style.display = 'none';
    alert('✅ Đã lưu cookie đăng nhập Threads thành công!');
    refreshStatus();
  }

  async function startLogin() {
    const shared = collectSharedConfig();
    await api('/api/config', 'POST', shared);
    const res = await api('/api/run', 'POST', { mode: 'login', cdp_url: shared.cdp_url });
    if (!res.ok) alert(res.error || 'Đang có tiến trình khác chạy');
    refreshStatus();
  }

  async function confirmLogin() {
    await api('/api/confirm-login', 'POST');
    refreshStatus();
  }

  async function stopJob() {
    await api('/api/stop', 'POST');
    refreshStatus();
  }

  async function openFolder() {
    await api('/api/open-results', 'POST');
  }

  let prevRunning = false;
  let prevTgActive = false;
  let prevTgFinishedAt = null;
  let prevVideoCount = null;
  let logViewMode = 'auto';
  let autoPreferSource = 'web';
  let lastStatusPayload = null;

  function setLogMode(mode) {
    logViewMode = mode;
    const map = { auto: 'btnLogAuto', web: 'btnLogWeb', tg: 'btnLogTg' };
    Object.entries(map).forEach(([k, id]) => {
      const btn = document.getElementById(id);
      if (btn) btn.className = 'btn ' + (k === mode ? 'btn-primary' : 'btn-secondary');
    });
    if (lastStatusPayload) renderConsole(lastStatusPayload);
  }

  function renderConsole(st) {
    const box = document.getElementById('consoleBox');
    const hint = document.getElementById('logSourceHint');
    const webLogs = st.logs || [];
    const tgLogs = st.tg_logs || [];
    let src = logViewMode;
    if (src === 'auto') {
      if (st.running) {
        src = 'web';
      } else if (st.tg_active_job) {
        src = 'tg';
      } else if (autoPreferSource === 'tg' && tgLogs.length) {
        src = 'tg';
      } else if (!webLogs.length && tgLogs.length) {
        src = 'tg';
      } else {
        src = 'web';
      }
    }
    const lines = (src === 'tg') ? tgLogs : webLogs;
    if (hint) {
      if (src === 'tg') {
        hint.textContent = st.tg_active_job
          ? ('🤖 Telegram đang chạy: ' + (st.tg_active_job.label || 'Xử lý'))
          : '🤖 Đang hiển thị nhật ký Telegram Bot (kể cả khi chạy từ Run_Telegram_Bot.command).';
      } else {
        hint.textContent = st.running
          ? ('🌐 Web đang chạy: ' + st.mode)
          : '🌐 Đang hiển thị nhật ký từ nút bấm trên Web.';
      }
    }
    if (lines.length) {
      box.textContent = lines.join('\n');
      box.scrollTop = box.scrollHeight;
    } else {
      box.textContent = (src === 'tg')
        ? 'Chưa có nhật ký Telegram Bot (hãy bật Bot hoặc mở Run_Telegram_Bot.command).'
        : 'Chưa có tiến trình Web nào đang chạy.';
    }
  }

  async function refreshStatus() {
    const st = await api('/api/status');
    lastStatusPayload = st;
    const dot = document.getElementById('statusDot');
    const txt = document.getElementById('statusText');
    const authBadge = document.getElementById('authBadge');
    const btnConfirm = document.getElementById('btnConfirmLogin');
    const btnHeaderStop = document.getElementById('btnHeaderStop');
    const tgActive = Boolean(st.tg_active_job);
    dot.className = 'dot' + ((st.running || tgActive) ? ' running' : '');
    if (st.running) {
      txt.textContent = 'Đang chạy: ' + st.mode;
    } else if (tgActive) {
      txt.textContent = 'Telegram: ' + (st.tg_active_job.label || 'Đang tạo video');
    } else if (st.tg_running) {
      txt.textContent = 'Sẵn sàng • Bot Telegram bật';
    } else {
      txt.textContent = 'Sẵn sàng';
    }
    authBadge.textContent = st.logged_in ? '🟢 Đã lưu phiên Threads' : '⚪ Chưa đăng nhập';
    authBadge.style.color = st.logged_in ? '#4ade80' : 'var(--muted)';
    btnConfirm.style.display = (st.running && st.mode === 'login') ? 'inline-block' : 'none';
    btnHeaderStop.style.display = st.running ? 'inline-block' : 'none';
    document.getElementById('btnRunSingle').disabled = st.running;
    document.getElementById('btnRunAuto').disabled = st.running;
    const btnRes = document.getElementById('btnRunResearch');
    if (btnRes) btnRes.disabled = st.running;
    const btnPush = document.getElementById('btnTgPush');
    if (btnPush) btnPush.disabled = st.running;
    const btnAutoCh = document.getElementById('btnAutoChannels');
    if (btnAutoCh) btnAutoCh.disabled = st.running;

    tgRunningState = Boolean(st.tg_running);
    const tgPill = document.getElementById('tgStatusPill');
    const btnTg = document.getElementById('btnTgToggle');
    const tgLogBox = document.getElementById('tgLogBox');
    if (tgPill && btnTg) {
      tgPill.textContent = tgRunningState ? '🟢 Bot đang lắng nghe' : '⚪ Bot đang tắt';
      tgPill.style.color = tgRunningState ? '#4ade80' : 'var(--muted)';
      btnTg.textContent = tgRunningState ? '⏹ Tắt Bot Lắng Nghe' : '▶ Bật Bot Lắng Nghe';
      btnTg.className = 'btn ' + (tgRunningState ? 'btn-danger' : 'btn-primary');
    }
    if (tgLogBox && st.tg_logs) {
      tgLogBox.textContent = st.tg_logs.slice(-6).join('\n');
    }
    const ytPill = document.getElementById('ytStatusPill');
    if (ytPill && st.yt_auth) {
      if (st.yt_auth.authenticated) {
        ytPill.textContent = '🟢 Đã kết nối: ' + (st.yt_auth.channel_title || st.yt_auth.channel_handle || 'YouTube');
        ytPill.style.color = '#4ade80';
      } else if (st.yt_auth.has_client_secret) {
        ytPill.textContent = '🟡 Đã có OAuth Secret — Bấm Kết nối';
        ytPill.style.color = '#facc15';
      } else {
        ytPill.textContent = '⚪ Chưa có OAuth Secret';
        ytPill.style.color = 'var(--muted)';
      }
    }

    if (st.running && !prevRunning) {
      autoPreferSource = 'web';
    } else if (tgActive || (prevTgFinishedAt !== null && st.tg_last_finished_at > prevTgFinishedAt)) {
      autoPreferSource = 'tg';
    } else if (prevTgFinishedAt === null && st.tg_last_finished_at > 0 && !(st.logs || []).length) {
      autoPreferSource = 'tg';
    }
    renderConsole(st);

    const tgDone = (prevTgActive && !tgActive) || (prevTgFinishedAt !== null && st.tg_last_finished_at > prevTgFinishedAt);
    const vidChanged = (prevVideoCount !== null && st.video_count !== prevVideoCount);
    if ((prevRunning && !st.running) || tgDone || vidChanged) {
      loadVideos();
      loadTrends();
    }
    prevRunning = st.running;
    prevTgActive = tgActive;
    prevTgFinishedAt = st.tg_last_finished_at || 0;
    prevVideoCount = (typeof st.video_count === 'number') ? st.video_count : prevVideoCount;
  }

  function _remixAudioOptsHtml() {
    const opts = [
      { value: 'keep', label: '-- Giữ nguyên nhạc hiện tại --' },
      { value: 'preset:auto', label: '✨ Tự động theo chủ đề (Piano buồn / Lofi chill)' },
      { value: 'none', label: '🔇 Tắt nhạc nền (chỉ giữ giọng)' },
    ];
    for (const af of (localMedia.audio_files || [])) {
      opts.push({ value: 'file:' + af.path, label: '🎵 ' + af.name });
    }
    for (const p of (localMedia.audio_presets || ['sad-piano', 'lofi'])) {
      opts.push({ value: 'preset:' + p, label: '☁️ Preset: ' + p });
    }
    return opts.map(o => `<option value="${escHtml(o.value)}">${escHtml(o.label)}</option>`).join('');
  }

  function _remixVideoOptsHtml() {
    const opts = [
      { value: 'keep', label: '-- Giữ nguyên video nền hiện tại (~1 giây) --' },
      { value: 'preset:auto-director', label: '🎬 Tự tìm clip nền mới theo chủ đề Agent' },
      { value: 'preset:auto-black-gloves', label: '🧤 Nấu ăn găng đen / Thớt gỗ' },
      { value: 'preset:auto-douyin-cooking', label: '🥢 Ẩm thực POV kiểu Douyin / Trung' },
      { value: 'preset:auto-fruit', label: '🍓 Cắt / Hái trái cây POV' },
      { value: 'preset:auto-cooking', label: '🍳 Nấu ăn ASMR' },
      { value: 'preset:auto-cafe', label: '☕ Pha chế / Cafe chill' },
      { value: 'preset:auto-anime', label: '🌸 Anime Chill / Lofi Aesthetic' },
      { value: 'preset:auto-nature', label: '🌿 Thiên nhiên / Hoa lá / Mây trời chill' },
      { value: 'preset:auto-coloring', label: '🎨 POV Tô màu / Vẽ tranh (Affiliate)' },
    ];
    for (const vf of (localMedia.video_files || [])) {
      opts.push({ value: 'file:' + vf.path, label: '🎬 ' + vf.name });
    }
    return opts.map(o => `<option value="${escHtml(o.value)}">${escHtml(o.label)}</option>`).join('');
  }

  function toggleRemixBox(safeId) {
    const box = document.getElementById('remix_' + safeId);
    if (!box) return;
    box.style.display = (box.style.display === 'none' || !box.style.display) ? 'block' : 'none';
  }

  async function applyRemix(videoName, safeId) {
    const btn = document.getElementById('remix_btn_' + safeId);
    const audVal = document.getElementById('remix_aud_' + safeId).value;
    const vidVal = document.getElementById('remix_vid_' + safeId).value;
    const promptVal = document.getElementById('remix_prompt_' + safeId).value.trim();
    const volVal = Number(document.getElementById('remix_vol_' + safeId).value || 0.28);
    if (audVal === 'keep' && vidVal === 'keep') {
      alert('Bạn hãy chọn ít nhất 1 thứ muốn đổi (Nhạc nền hoặc Video nền).');
      return;
    }
    btn.disabled = true;
    btn.textContent = (vidVal === 'keep') ? '⚡ Đang thay nhạc (~1s)...' : '⏳ Đang ghép nền mới (~5s)...';
    try {
      const res = await api('/api/videos/remix', 'POST', {
        name: videoName,
        audio_choice: audVal,
        video_choice: vidVal,
        director_prompt: promptVal,
        bg_volume: volVal,
        layout: document.getElementById('v_layout').value || 'overlay',
      });
      if (!res.ok) {
        alert(res.error || 'Đổi nền/nhạc thất bại');
        return;
      }
      await loadVideos();
    } finally {
      btn.disabled = false;
      btn.textContent = '⚡ Áp dụng đổi ngay';
    }
  }

  async function makeThumb(videoName, btnEl) {
    btnEl.disabled = true;
    btnEl.textContent = '⏳...';
    try {
      const res = await api('/api/videos/thumbnail', 'POST', { name: videoName });
      if (!res.ok) {
        alert(res.error || 'Tạo thumbnail thất bại');
        return;
      }
      await loadVideos();
    } finally {
      btnEl.disabled = false;
    }
  }

  async function researchVideoAffiliate(videoName, btnEl, fetchTikTok) {
    const oldText = btnEl.textContent;
    btnEl.disabled = true;
    btnEl.textContent = fetchTikTok ? '⏳ Đang quét TikTok...' : '⏳ Đang phân tích...';
    try {
      const res = await api('/api/videos/affiliate', 'POST', {
        name: videoName,
        fetch_tiktok_links: Boolean(fetchTikTok),
      });
      if (!res.ok) {
        alert(res.error || 'Research sản phẩm thất bại');
        return;
      }
      await loadVideos();
    } finally {
      btnEl.disabled = false;
      btnEl.textContent = oldText;
    }
  }

  function togglePostKitBox(safeId) {
    const box = document.getElementById('postkit_' + safeId);
    if (!box) return;
    box.style.display = (box.style.display === 'none' || !box.style.display) ? 'block' : 'none';
  }

  function copyPostKitField(btnEl, text) {
    navigator.clipboard.writeText(text || '');
    const old = btnEl.textContent;
    btnEl.textContent = '✅ Đã copy';
    setTimeout(() => { btnEl.textContent = old; }, 1600);
  }

  function renderVideoPostKitBox(v, sid) {
    const kit = v.post_kit;
    if (!kit) return '';
    return `
      <div id="postkit_${sid}" style="display:none; padding:9px 10px; margin-bottom:8px; border-radius:8px; background:#0f172a; border:1px solid #334155; font-size:12px;">
        <div style="margin-bottom:6px;">
          <strong>🎯 Kênh khuyên đăng:</strong> ${escHtml(kit.recommended_label || '')}
          <div style="color:var(--muted); font-size:11px; margin-top:2px;">${escHtml(kit.recommended_reason || '')}</div>
        </div>
        <div style="margin-top:6px;">
          <div style="display:flex; justify-content:space-between; align-items:center; gap:6px; flex-wrap:wrap;">
            <strong>▶️ Tiêu đề YouTube Shorts (đã kèm Hashtag)</strong>
            <div style="display:flex; gap:6px;">
              <button type="button" class="btn btn-secondary" style="padding:2px 8px; font-size:11px;" onclick='copyPostKitField(this, ${JSON.stringify(kit.youtube_title)})'>📋 Copy Tiêu đề YT</button>
              <button type="button" class="btn btn-secondary" style="padding:2px 8px; font-size:11px;" onclick='copyPostKitField(this, ${JSON.stringify(kit.youtube_hashtags || "")})'>🏷️ Copy Hashtag YT</button>
            </div>
          </div>
          <div style="margin-top:3px; color:#e2e8f0; background:#090d16; padding:5px 7px; border-radius:5px;">${escHtml(kit.youtube_title)}</div>
        </div>
        <div style="margin-top:6px;">
          <div style="display:flex; justify-content:space-between; align-items:center; gap:6px; flex-wrap:wrap;">
            <strong>📝 Mô tả YouTube Shorts</strong>
            <div style="display:flex; gap:6px;">
              <button type="button" class="btn btn-secondary" style="padding:2px 8px; font-size:11px;" onclick='copyPostKitField(this, ${JSON.stringify(kit.youtube_description)})'>📋 Copy Mô tả YT</button>
              ${kit.youtube_tags_csv ? `<button type="button" class="btn btn-secondary" style="padding:2px 8px; font-size:11px;" onclick='copyPostKitField(this, ${JSON.stringify(kit.youtube_tags_csv)})'>🔖 Copy Tag Studio</button>` : ''}
            </div>
          </div>
          <div style="margin-top:3px; color:#cbd5e1; background:#090d16; padding:5px 7px; border-radius:5px; white-space:pre-wrap;">${escHtml(kit.youtube_description)}</div>
        </div>
        <div style="margin-top:6px;">
          <div style="display:flex; justify-content:space-between; align-items:center; gap:6px; flex-wrap:wrap;">
            <strong>🎵 Caption TikTok</strong>
            <div style="display:flex; gap:6px;">
              <button type="button" class="btn btn-secondary" style="padding:2px 8px; font-size:11px;" onclick='copyPostKitField(this, ${JSON.stringify(kit.tiktok_caption)})'>📋 Copy Caption TikTok</button>
              <button type="button" class="btn btn-secondary" style="padding:2px 8px; font-size:11px;" onclick='copyPostKitField(this, ${JSON.stringify(kit.tiktok_hashtags || "")})'>🏷️ Copy Hashtag TikTok</button>
            </div>
          </div>
          <div style="margin-top:3px; color:#cbd5e1; background:#090d16; padding:5px 7px; border-radius:5px; white-space:pre-wrap;">${escHtml(kit.tiktok_caption)}</div>
        </div>
        <div style="margin-top:6px;">
          <div style="display:flex; justify-content:space-between; align-items:center; gap:6px;">
            <strong>📌 Bình luận Ghim (YouTube &amp; TikTok)</strong>
            <button type="button" class="btn btn-secondary" style="padding:2px 8px; font-size:11px;" onclick='copyPostKitField(this, ${JSON.stringify(kit.pinned_comment)})'>📌 Copy Bình luận Ghim</button>
          </div>
          <div style="margin-top:3px; color:#fde68a; background:#090d16; padding:5px 7px; border-radius:5px; white-space:pre-wrap;">${escHtml(kit.pinned_comment)}</div>
        </div>
      </div>`;
  }

  function renderVideoAffiliateBox(v) {
    const aff = v.affiliate;
    if (!aff) return '';
    const kws = Array.isArray(aff.tiktok_search_urls) && aff.tiktok_search_urls.length
      ? aff.tiktok_search_urls
      : (aff.keywords || []).map(k => ({ keyword: k, url: 'https://www.tiktok.com/search?q=' + encodeURIComponent(k) }));
    const kwHtml = kws.map(k => `
      <span style="display:inline-flex; gap:4px; align-items:center; background:#111c2d; border:1px solid #243b55; border-radius:6px; padding:2px 6px;">
        <a class="dl" href="${escHtml(k.url)}" target="_blank" title="Tìm trên TikTok">🎵 ${escHtml(k.keyword)}</a>
        <button type="button" style="background:none;border:none;color:var(--muted);cursor:pointer;font-size:11px;padding:0 2px;" onclick='navigator.clipboard.writeText(${JSON.stringify(k.keyword)}); this.textContent="✅";' title="Copy từ khóa">📋</button>
      </span>
    `).join('');
    const srcLinks = (aff.source_links || []).map((u, i) =>
      `<a class="dl" href="${escHtml(u)}" target="_blank">🔗 Link gốc #${i + 1}</a>`
    ).join('');
    const ttVids = (aff.tiktok_videos || []).map(tv => `
      <div style="margin-top:4px; font-size:11px; white-space:nowrap; overflow:hidden; text-overflow:ellipsis;">
        • <a class="dl" href="${escHtml(tv.url)}" target="_blank">${escHtml(tv.handle || 'TikTok')}</a>: ${escHtml(tv.title || tv.query || '')}
      </div>
    `).join('');
    return `
      <div style="padding:8px 10px; margin-bottom:8px; border-radius:8px; background:#0d1a26; border:1px solid #1e3a5f; font-size:12px;">
        <div style="display:flex; justify-content:space-between; gap:8px; align-items:center; flex-wrap:wrap;">
          <div><strong>🛒 Gợi ý TikTok Shop:</strong> ${escHtml(aff.summary || aff.primary_keyword || 'Chưa rõ sản phẩm')}</div>
          <button type="button" class="btn btn-secondary" style="padding:2px 8px; font-size:11px;" onclick="researchVideoAffiliate('${escHtml(v.name)}', this, true)">🎵 Quét link video TikTok</button>
        </div>
        ${kws.length ? `<div style="margin-top:6px; display:flex; gap:6px; flex-wrap:wrap; align-items:center;">${kwHtml}</div>` : ''}
        <div style="margin-top:6px; display:flex; gap:10px; flex-wrap:wrap; align-items:center;">
          ${aff.shopee_url ? `<a class="dl" href="${escHtml(aff.shopee_url)}" target="_blank">🛍️ Tìm Shopee</a>` : ''}
          ${aff.google_url ? `<a class="dl" href="${escHtml(aff.google_url)}" target="_blank">🔎 Google Shopping</a>` : ''}
          ${srcLinks}
        </div>
        ${ttVids ? `<div style="margin-top:6px; padding-top:6px; border-top:1px dashed #243b55;"><strong>🎬 Video TikTok liên quan (mở app xem giỏ hàng):</strong>${ttVids}</div>` : (aff.tiktok_scan_note ? `<div style="margin-top:6px; color:var(--muted); font-size:11px;">ℹ️ ${escHtml(aff.tiktok_scan_note)}</div>` : '')}
      </div>`;
  }

  let currentVideoFilter = 'unposted';
  function setVideoFilter(mode) {
    currentVideoFilter = mode || 'unposted';
    loadVideos();
  }

  async function toggleVideoPublished(videoName, platform) {
    const res = await api('/api/videos/mark-published', 'POST', { name: videoName, platform });
    if (!res.ok) {
      alert(res.error || 'Không thể cập nhật trạng thái');
      return;
    }
    await loadVideos();
  }

  async function deleteVideoItem(videoName) {
    if (!confirm(`Xoá vĩnh viễn video "${videoName}" (kèm ảnh thumbnail & cache)?`)) return;
    const res = await api('/api/videos/delete', 'POST', { name: videoName });
    if (!res.ok) {
      alert('❌ ' + (res.error || 'Không thể xoá video'));
      return;
    }
    await loadVideos();
  }

  async function sendPublishReportTelegram() {
    const res = await api('/api/videos/report-telegram', 'POST', { filter: currentVideoFilter });
    if (!res.ok) {
      alert('❌ ' + (res.error || 'Không gửi được báo cáo Telegram'));
      return;
    }
    alert('✅ Đã gửi danh sách video Chưa đăng / Đã đăng sang Telegram!');
  }

  async function sendVideoTelegram(videoName, btnEl) {
    const orig = btnEl ? btnEl.textContent : '';
    if (btnEl) {
      btnEl.disabled = true;
      btnEl.textContent = '⏳ Đang gửi...';
    }
    try {
      const res = await api('/api/videos/send-telegram', 'POST', { name: videoName });
      if (!res.ok) {
        alert('❌ ' + (res.error || 'Không gửi được video sang Telegram'));
        return;
      }
      if (btnEl) btnEl.textContent = '✅ Đã gửi TG';
    } finally {
      if (btnEl) {
        setTimeout(() => {
          btnEl.disabled = false;
          if (btnEl.textContent === '⏳ Đang gửi...') btnEl.textContent = orig;
        }, 1200);
      }
    }
  }

  async function loadVideos() {
    const data = await api('/api/videos');
    const allVideos = data.videos || [];
    const list = document.getElementById('videoList');
    document.getElementById('vidCount').textContent = allVideos.length;
    document.getElementById('cntAll').textContent = allVideos.length;
    document.getElementById('cntUnposted').textContent = allVideos.filter(v => !v.any_posted).length;
    document.getElementById('cntQC').textContent = allVideos.filter(v => Boolean(v.is_ad_video)).length;
    document.getElementById('cntPosted').textContent = allVideos.filter(v => v.any_posted).length;

    ['unposted', 'qc', 'posted', 'all'].forEach(k => {
      const btn = document.getElementById('vf_' + k);
      if (btn) {
        btn.style.borderColor = (k === currentVideoFilter) ? '#60a5fa' : '';
        btn.style.background = (k === currentVideoFilter) ? '#1e3a8a' : '';
        btn.style.color = (k === currentVideoFilter) ? '#fff' : '';
      }
    });

    const filtered = allVideos.filter(v => {
      if (currentVideoFilter === 'unposted') return !v.any_posted;
      if (currentVideoFilter === 'qc') return Boolean(v.is_ad_video);
      if (currentVideoFilter === 'posted') return v.any_posted;
      return true;
    });
    if (!filtered.length) {
      list.innerHTML = '<div style="color:var(--muted);font-size:13px;">Không có video nào trong mục đang chọn.</div>';
      return;
    }
    const bust = Date.now();
    list.innerHTML = filtered.map((v, idx) => {
      const sid = 'v_' + idx;
      const qcBadge = v.is_ad_video
        ? '<span style="display:inline-block; padding:1px 7px; border-radius:6px; background:#7c2d12; color:#fdba74; font-size:11px; font-weight:700; margin-right:6px;">📢 Video Quảng cáo</span>'
        : '<span style="display:inline-block; padding:1px 7px; border-radius:6px; background:#1e3a8a; color:#93c5fd; font-size:11px; font-weight:700; margin-right:6px;">🔥 Video Viral</span>';
      const hasYt = Boolean((v.yt_upload && v.yt_upload.studio_url) || v.youtube_posted);
      const hasTt = Boolean((v.tt_upload && v.tt_upload.studio_url) || v.tiktok_posted);
      const hasFb = Boolean(v.fb_upload && v.fb_upload.studio_url);
      const pillDark = 'display:inline-block; padding:1px 6px; border-radius:5px; background:#090d16; border:1px solid #334155; color:#64748b; font-size:10.5px; font-weight:600; margin-left:4px;';
      const pillYt = hasYt ? 'display:inline-block; padding:1px 6px; border-radius:5px; background:#7f1d1d; border:1px solid #ef4444; color:#fecaca; font-size:10.5px; font-weight:700; margin-left:4px;' : pillDark;
      const pillTt = hasTt ? 'display:inline-block; padding:1px 6px; border-radius:5px; background:#134e4a; border:1px solid #2dd4bf; color:#ccfbf1; font-size:10.5px; font-weight:700; margin-left:4px;' : pillDark;
      const pillFb = hasFb ? 'display:inline-block; padding:1px 6px; border-radius:5px; background:#1e3a8a; border:1px solid #3b82f6; color:#dbeafe; font-size:10.5px; font-weight:700; margin-left:4px;' : pillDark;
      const platPills = `<span style="${pillYt}">YT</span><span style="${pillTt}">TT</span><span style="${pillFb}">FB</span>`;
      const statusHtml = (v.any_posted || hasYt || hasTt || hasFb)
        ? `<span style="color:#4ade80;font-weight:600;">✅ Đã đẩy</span> ${platPills}`
        : `<span style="color:#fbbf24;">⏳ Chưa đăng</span> ${platPills}`;
      const pubBadges = qcBadge + statusHtml;
      const cardBorder = (v.any_posted || hasYt || hasTt || hasFb) ? 'border-color:#16a34a;' : '';
      const btnOffStyle = 'padding:3px 8px; font-size:11px; background:#090d16; border:1px solid #334155; color:#94a3b8;';
      const thumbImg = v.has_thumb
        ? `<img src="${v.thumb_url}?t=${bust}" alt="thumb" style="width:68px; height:120px; object-fit:cover; border-radius:8px; border:1px solid var(--border); flex:0 0 auto;" />`
        : '';
      return `
      <div class="video-item" style="${cardBorder}">
        <div style="display:flex; gap:12px; align-items:flex-start;">
          ${thumbImg}
          <div style="flex:1; min-width:0;">
            <div style="margin-bottom:6px;">
              <div style="font-size:13px;font-weight:600;color:var(--text);margin-bottom:2px;">📝 ${escHtml((v.title || v.name).slice(0, 110))}</div>
              <span style="font-size:11.5px;color:var(--muted);"><code>${escHtml(v.name)}</code> (${v.size_mb} MB) — ${pubBadges}</span>
            </div>
            <div style="display:flex; gap:6px; align-items:center; flex-wrap:wrap;">
            ${v.post_kit ? `<button type="button" class="btn btn-secondary" style="padding:3px 8px; font-size:11px;" onclick="togglePostKitBox('${sid}')">📋 Bộ Copy &amp; BL Ghim</button>` : ''}
            ${hasTt ? `<button type="button" class="btn btn-secondary" style="padding:3px 8px; font-size:11px; background:#134e4a; border:1px solid #2dd4bf; color:#ccfbf1; font-weight:600;" onclick="toggleVideoPublished('${escHtml(v.name)}', 'tiktok')">☑️ Đã đăng TT</button>` : `<button type="button" class="btn btn-secondary" style="${btnOffStyle}" onclick="toggleVideoPublished('${escHtml(v.name)}', 'tiktok')">📱 Đánh dấu TT</button>`}
            ${v.yt_upload && v.yt_upload.studio_url ? `<a class="dl" style="padding:3px 8px; font-size:11px; border-radius:6px; background:#7f1d1d; border:1px solid #ef4444; color:#fecaca; font-weight:600; text-decoration:none;" href="${escHtml(v.yt_upload.studio_url)}" target="_blank">✅ Studio YTB</a>` : ''}
            ${v.fb_upload && v.fb_upload.studio_url ? `<a class="dl" style="padding:3px 8px; font-size:11px; border-radius:6px; background:#1e3a8a; border:1px solid #3b82f6; color:#dbeafe; font-weight:600; text-decoration:none;" href="${escHtml(v.fb_upload.studio_url)}" target="_blank">${v.fb_upload.privacy_mode === 'draft' ? '📘 Nháp FB' : (v.fb_upload.privacy_mode === 'schedule' ? '📅 Hẹn FB' : '✅ FB Reels')}</a>` : ''}
            <button type="button" class="btn btn-primary" style="padding:3px 9px; font-size:11px;" onclick="uploadVideoYtAndFb('${escHtml(v.name)}', this)">${(hasYt && hasFb) ? '🔄 Up lại YT + FB' : '🚀 Up YT + FB'}</button>
            <button type="button" class="btn btn-secondary" style="padding:3px 8px; font-size:11px;" onclick="sendVideoTelegram('${escHtml(v.name)}', this)">📲 Gửi Telegram</button>
            <button type="button" class="btn btn-secondary" style="padding:3px 8px; font-size:11px;" onclick="researchVideoAffiliate('${escHtml(v.name)}', this, false)">🔍 Research SP</button>
            ${v.has_thumb ? `<a class="dl" href="${v.thumb_url}?t=${bust}" download="${escHtml(v.name.replace('.mp4', '_thumb.jpg'))}">🖼️ Tải Thumb</a>` : ''}
            <button type="button" class="btn btn-secondary" style="padding:3px 8px; font-size:11px;" onclick="makeThumb('${escHtml(v.name)}', this)">${v.has_thumb ? '🔄 Tạo lại Thumb' : '🖼️ Tạo Thumb'}</button>
            ${v.has_remix ? `<button type="button" class="btn btn-secondary" style="padding:3px 8px; font-size:11px;" onclick="toggleRemixBox('${sid}')">🎨 Đổi nền / Nhạc</button>` : ''}
            <a class="dl" href="${v.url}" download="${escHtml(v.name)}">⬇ Tải về</a>
            <button type="button" class="btn btn-danger" style="padding:3px 8px; font-size:11px;" onclick="deleteVideoItem('${escHtml(v.name)}')">🗑️ Xoá</button>
            </div>
          </div>
        </div>
        ${renderVideoPostKitBox(v, sid)}
        ${renderVideoAffiliateBox(v)}
        ${v.has_remix ? `
        <div id="remix_${sid}" style="display:none; padding:8px; margin-bottom:8px; border-radius:6px; background:#0b1220; border:1px solid var(--border); font-size:12px;">
          <div class="row" style="margin-top:0;">
            <div>
              <label style="margin-top:0;">Đổi nhạc nền</label>
              <select id="remix_aud_${sid}">${_remixAudioOptsHtml()}</select>
            </div>
            <div>
              <label style="margin-top:0;">Đổi video nền</label>
              <select id="remix_vid_${sid}">${_remixVideoOptsHtml()}</select>
            </div>
          </div>
          <div class="row" style="margin-top:6px;">
            <div>
              <label style="margin-top:0;">Chủ đề Agent (tuỳ chọn)</label>
              <input id="remix_prompt_${sid}" type="text" placeholder="vd: tâm sự piano buồn / gen z lofi" />
            </div>
            <div>
              <label style="margin-top:0;">Âm lượng nhạc</label>
              <input id="remix_vol_${sid}" type="number" step="0.02" min="0" max="1" value="0.28" />
            </div>
          </div>
          <button id="remix_btn_${sid}" type="button" class="btn btn-primary" style="margin-top:8px; padding:6px 10px; font-size:12px;" onclick="applyRemix('${escHtml(v.name)}', '${sid}')">⚡ Áp dụng đổi ngay</button>
        </div>` : ''}
        <video controls preload="metadata" src="${v.url}?t=${bust}"></video>
      </div>`;
    }).join('');
  }

  function refreshAll() {
    refreshStatus();
    loadVideos();
    loadTrends();
    refreshLicenseBadge();
  }

  let _licOrderId = '';
  let _licPayTimer = null;

  async function refreshLicenseBadge() {
    const devId = getDesktopDeviceId();
    const el = document.getElementById('licBadge');
    const devLbl = document.getElementById('licModalDevId');
    if (devLbl) devLbl.textContent = devId;
    try {
      const st = await api('/api/license/status?device_id=' + encodeURIComponent(devId));
      const detail = document.getElementById('licModalStatus');
      const trialBtn = document.getElementById('btnModalTrial');
      if (st.active) {
        const left = st.is_lifetime ? 'Vĩnh viễn' : `còn ${st.days_left} ngày ${st.hours_left}h`;
        el.textContent = `✅ ${st.plan_label} (${left})`;
        el.style.color = '#4ade80';
        if (detail) detail.innerHTML = `Gói hiện tại: <b>${st.plan_label}</b> · Key: <code>${st.key}</code> · Hạn: <b>${st.expires_at_text}</b>`;
        if (trialBtn) { trialBtn.disabled = true; trialBtn.textContent = 'Đã kích hoạt'; }
      } else {
        el.textContent = st.trial_eligible ? '🎁 Chưa kích hoạt (Free 3 ngày)' : '🔒 Hết hạn — Mua Key';
        el.style.color = st.trial_eligible ? '#fbbf24' : '#f87171';
        if (detail) detail.textContent = st.locked_reason || 'Chưa kích hoạt bản quyền.';
        if (trialBtn) {
          trialBtn.disabled = !st.trial_eligible;
          trialBtn.textContent = st.trial_eligible ? '🎁 Kích hoạt Dùng thử 3 ngày (0đ)' : 'Đã hết lượt Free 3 ngày';
        }
      }
    } catch {}
  }

  function openLicenseModal(alertMsg = '') {
    const modal = document.getElementById('licenseModalBackdrop');
    const warn = document.getElementById('licModalWarn');
    if (warn) {
      warn.style.display = alertMsg ? 'block' : 'none';
      warn.textContent = alertMsg;
    }
    modal.style.display = 'flex';
    refreshLicenseBadge();
  }

  function closeLicenseModal() {
    document.getElementById('licenseModalBackdrop').style.display = 'none';
  }

  async function startFreeTrialModal() {
    const res = await api('/api/license/start-trial', 'POST', { device_id: getDesktopDeviceId() });
    if (!res.ok) return alert(res.error || 'Không thể kích hoạt dùng thử');
    await refreshLicenseBadge();
    alert('Kích hoạt thành công gói Dùng thử 3 ngày miễn phí!');
  }

  async function activateKeyModal() {
    const key = (document.getElementById('licModalKeyInput').value || '').trim();
    if (!key) return alert('Vui lòng nhập mã Key!');
    const res = await api('/api/license/activate', 'POST', { device_id: getDesktopDeviceId(), key });
    if (!res.ok) return alert(res.error || 'Key không hợp lệ');
    document.getElementById('licModalKeyInput').value = '';
    await refreshLicenseBadge();
    alert('Kích hoạt License Key thành công!');
  }

  async function createOrderModal(plan) {
    const ord = await api('/api/payment/create-order', 'POST', { device_id: getDesktopDeviceId(), plan });
    if (!ord.ok) return alert(ord.error || 'Không tạo được đơn hàng');
    _licOrderId = ord.order_id;
    document.getElementById('licPaymentBox').style.display = 'block';
    document.getElementById('licQrImg').src = ord.bank.qr_url;
    document.getElementById('licOrdPlan').textContent = ord.plan_name;
    document.getElementById('licOrdAmt').textContent = Number(ord.amount_vnd).toLocaleString('vi-VN') + 'đ';
    document.getElementById('licOrdBank').textContent = `${ord.bank.bank_id} · ${ord.bank.account_no} (${ord.bank.account_name})`;
    document.getElementById('licOrdCode').textContent = ord.payment_code;
    document.getElementById('licOrdStatus').textContent = 'Chờ thanh toán (tự động kiểm tra mỗi 3 giây...)';
    if (_licPayTimer) clearInterval(_licPayTimer);
    _licPayTimer = setInterval(() => checkOrderModal(true), 3000);
  }

  async function checkOrderModal(silent = false) {
    if (!_licOrderId) return;
    const ord = await api('/api/payment/order-status?order_id=' + encodeURIComponent(_licOrderId));
    if (ord.status === 'paid') {
      if (_licPayTimer) { clearInterval(_licPayTimer); _licPayTimer = null; }
      document.getElementById('licOrdStatus').textContent = '✅ Đã thanh toán · Key: ' + (ord.issued_key || '');
      if (ord.issued_key) {
        await api('/api/license/activate', 'POST', { device_id: getDesktopDeviceId(), key: ord.issued_key }).catch(() => {});
      }
      await refreshLicenseBadge();
      alert('Thanh toán thành công! Key ' + (ord.issued_key || '') + ' đã được tự động kích hoạt.');
    } else if (!silent) {
      document.getElementById('licOrdStatus').textContent = '⏳ Chưa nhận được chuyển khoản, vui lòng thử lại sau vài giây.';
    }
  }

  loadConfig();
  refreshAll();
  setInterval(refreshStatus, 1800);
</script>

<!-- Modal Bản quyền & Thanh toán -->
<div id="licenseModalBackdrop" style="display:none;position:fixed;inset:0;background:rgba(0,0,0,0.72);z-index:9999;align-items:center;justify-content:center;padding:16px;">
  <div style="background:#131b2e;border:1px solid #2a3958;border-radius:16px;max-width:760px;width:100%;max-height:90vh;overflow-y:auto;padding:22px;color:#e2e8f0;box-shadow:0 20px 60px rgba(0,0,0,0.5);">
    <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:12px;">
      <h2 style="margin:0;font-size:18px;">💎 Bản quyền &amp; Gia hạn Threads Video Maker</h2>
      <button class="btn btn-secondary" style="padding:5px 12px;" onclick="closeLicenseModal()">Đóng ✕</button>
    </div>
    <div id="licModalWarn" style="display:none;background:rgba(239,68,68,0.16);border:1px solid rgba(239,68,68,0.45);color:#fca5a5;padding:10px 12px;border-radius:10px;font-size:13px;margin-bottom:12px;"></div>
    <div style="background:#0f172a;border:1px solid #24324d;border-radius:12px;padding:12px 14px;margin-bottom:14px;font-size:13px;line-height:1.6;">
      <div>ID thiết bị: <code id="licModalDevId"></code></div>
      <div id="licModalStatus" style="color:#94a3b8;">Đang kiểm tra...</div>
      <div style="display:flex;gap:8px;margin-top:10px;flex-wrap:wrap;">
        <input id="licModalKeyInput" placeholder="Nhập License Key (TVM...)" style="flex:1;min-width:200px;padding:8px 10px;border-radius:8px;border:1px solid #334155;background:#1e293b;color:#fff;" />
        <button class="btn btn-primary" onclick="activateKeyModal()">Kích hoạt Key</button>
      </div>
    </div>

    <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:12px;margin-bottom:14px;">
      <div style="background:#0f172a;border:1px solid #24324d;border-radius:12px;padding:14px;display:flex;flex-direction:column;gap:8px;">
        <div style="font-weight:700;">🎁 Dùng thử 3 ngày</div>
        <div style="font-size:20px;font-weight:800;">0đ</div>
        <div style="font-size:12px;color:#94a3b8;flex:1;">Mỗi máy được dùng thử miễn phí 3 ngày. Hết 3 ngày cần mua key.</div>
        <button id="btnModalTrial" class="btn btn-secondary" onclick="startFreeTrialModal()">🎁 Kích hoạt Dùng thử 3 ngày (0đ)</button>
      </div>
      <div style="background:#0f172a;border:1px solid #2563eb;border-radius:12px;padding:14px;display:flex;flex-direction:column;gap:8px;">
        <div style="font-weight:700;">⚡ Thuê App 30 ngày</div>
        <div style="font-size:20px;font-weight:800;color:#60a5fa;">49.000đ</div>
        <div style="font-size:12px;color:#94a3b8;flex:1;">Sử dụng toàn bộ tính năng trong 30 ngày. Tự mở khóa ngay sau khi chuyển khoản.</div>
        <button class="btn btn-primary" onclick="createOrderModal('rent_30d')">Thanh toán 49.000đ</button>
      </div>
      <div style="background:#0f172a;border:1px solid #16a34a;border-radius:12px;padding:14px;display:flex;flex-direction:column;gap:8px;">
        <div style="font-weight:700;">👑 Key Vĩnh viễn</div>
        <div style="font-size:20px;font-weight:800;color:#4ade80;">499.000đ</div>
        <div style="font-size:12px;color:#94a3b8;flex:1;">Mua 1 lần dùng trọn đời, không cần gia hạn hàng tháng.</div>
        <button class="btn btn-primary" style="background:#16a34a;" onclick="createOrderModal('lifetime')">Mua Vĩnh viễn 499k</button>
      </div>
    </div>

    <div id="licPaymentBox" style="display:none;background:#0f172a;border:1px solid #24324d;border-radius:12px;padding:14px;">
      <div style="font-weight:700;margin-bottom:10px;">Chuyển khoản VietQR (Tự động cấp Key khi tiền vào)</div>
      <div style="display:flex;gap:16px;flex-wrap:wrap;align-items:center;">
        <img id="licQrImg" src="" alt="VietQR" style="width:185px;height:185px;border-radius:10px;background:#fff;" />
        <div style="flex:1;min-width:220px;font-size:13px;line-height:1.7;">
          <div>Gói: <b id="licOrdPlan"></b></div>
          <div>Số tiền: <b id="licOrdAmt" style="color:#f87171;font-size:15px;"></b></div>
          <div>Ngân hàng: <b id="licOrdBank"></b></div>
          <div>Nội dung CK: <code id="licOrdCode" style="background:#1e293b;padding:2px 7px;border-radius:6px;color:#fde047;"></code></div>
          <div id="licOrdStatus" style="color:#93c5fd;margin-top:4px;"></div>
          <button class="btn btn-secondary" style="margin-top:8px;" onclick="checkOrderModal(false)">🔄 Kiểm tra thanh toán</button>
        </div>
      </div>
    </div>
  </div>
</div>
</body>
</html>
"""


DEFAULT_LICENSE_SERVER_URL = "https://threads-video-maker-bot.vercel.app"


def _get_remote_license_server_url() -> str:
    cfg = _read_auto_config()
    raw = (
        str(
            os.environ.get("LICENSE_SERVER_URL")
            or cfg.get("license_server_url")
            or DEFAULT_LICENSE_SERVER_URL
        )
        .strip()
        .rstrip("/")
    )
    if raw.lower() == "local":
        return ""
    return raw


def _call_license_backend(
    method: str, path: str, body: Optional[Dict[str, Any]] = None
) -> tuple[int, Dict[str, Any]]:
    remote = _get_remote_license_server_url()
    if not remote:
        return 0, {}
    url = f"{remote}{path}"
    raw = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
    req = urllib.request.Request(
        url,
        data=raw,
        headers={"Content-Type": "application/json"},
        method=method.upper(),
    )
    try:
        with urllib.request.urlopen(req, timeout=25) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as he:
        try:
            payload = json.loads(he.read().decode("utf-8"))
        except Exception:
            payload = {"ok": False, "error": str(he)}
        return he.code, payload
    except Exception:
        return 503, {
            "ok": False,
            "error": "Không thể kết nối máy chủ bản quyền. Vui lòng kiểm tra kết nối Internet và thử lại.",
        }


_TIKTOK_UPLOAD_JOBS: Dict[str, Dict[str, Any]] = {}
_TIKTOK_UPLOAD_LOCK = threading.Lock()


def _desktop_product_args(data: Dict[str, Any]) -> List[str]:
    goal = str(data.get("video_goal") or "view")
    if goal == "view":
        return ["--video-goal", "view"]
    if goal not in ("affiliate_ad", "affiliate_reviews"):
        raise ValueError("Chế độ video không hợp lệ.")
    args = ["--video-goal", goal]
    for key in ("product_title", "product_image", "product_pitch"):
        value = str(data.get(key) or "").strip()
        if value:
            args.append(f"--{key.replace('_', '-')}={value}")
    if len(args) == 2:
        raise ValueError("Nhập tên, ảnh hoặc lời giới thiệu sản phẩm trước khi tạo video.")
    return args


class ThreadsGUIHandler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args: Any) -> None:
        return

    def _send_json(self, data: Any, status: int = 200) -> None:
        raw = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _read_json_body(self) -> Dict[str, Any]:
        length = int(self.headers.get("Content-Length", "0"))
        if length <= 0:
            return {}
        return json.loads(self.rfile.read(length).decode("utf-8"))

    def _serve_file_with_range(self, file_path: Path, default_mime: str) -> None:
        mime, _ = mimetypes.guess_type(str(file_path))
        file_size = file_path.stat().st_size
        range_hdr = self.headers.get("Range")
        if range_hdr and range_hdr.startswith("bytes="):
            spec = range_hdr.replace("bytes=", "").split(",")[0].strip()
            start_s, _, end_s = spec.partition("-")
            start = int(start_s) if start_s else 0
            end = int(end_s) if end_s else file_size - 1
            end = min(end, file_size - 1)
            length = max(0, end - start + 1)
            with file_path.open("rb") as f:
                f.seek(start)
                chunk = f.read(length)
            self.send_response(HTTPStatus.PARTIAL_CONTENT)
            self.send_header("Content-Type", mime or default_mime)
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Range", f"bytes {start}-{end}/{file_size}")
            self.send_header("Content-Length", str(length))
            self.end_headers()
            self.wfile.write(chunk)
            return

        data = file_path.read_bytes()
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", mime or default_mime)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _require_auth(self) -> bool:
        """Enforce optional HTTP Basic Auth / X-API-Key when gui_password is set."""
        cfg = load_runtime_config(AUTO_CONFIG_PATH)
        expected = str(cfg.get("gui_password") or "").strip()
        if not expected:
            return True

        api_key = str(self.headers.get("X-API-Key") or "").strip()
        if api_key and hmac.compare_digest(api_key, expected):
            return True

        auth_hdr = str(self.headers.get("Authorization") or "").strip()
        if auth_hdr.lower().startswith("basic "):
            try:
                decoded = base64.b64decode(auth_hdr.split(" ", 1)[1]).decode("utf-8")
                _, _, provided = decoded.partition(":")
                if hmac.compare_digest(provided, expected):
                    return True
            except Exception:
                pass

        body = b"Authentication required"
        self.send_response(HTTPStatus.UNAUTHORIZED)
        self.send_header("WWW-Authenticate", 'Basic realm="ThreadsVideoMakerBot"')
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
        return False

    def do_GET(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path == "/health":
            self._send_json({"ok": True, "busy": JOBS.running})
            return
        if not self._require_auth():
            return
        if parsed.path == "/api/app-update":
            from threads.app_update import check_update

            self._send_json(check_update())
            return
        if parsed.path == "/":
            body = HTML_PAGE.encode("utf-8")
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if parsed.path == "/studio-logo.png":
            body = (Path(__file__).resolve().parent / "threads" / "studio-logo.png").read_bytes()
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "image/png")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "private, max-age=86400")
            self.end_headers()
            self.wfile.write(body)
            return
        if parsed.path == "/app":
            body = WEBAPP_HTML.encode("utf-8")
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if parsed.path == "/api/license/status":
            qs = urllib.parse.parse_qs(parsed.query or "")
            dev_id = (qs.get("device_id") or ["default-browser"])[0]
            if _get_remote_license_server_url():
                code, res = _call_license_backend(
                    "GET", f"/api/license/status?device_id={urllib.parse.quote(dev_id)}"
                )
                self._send_json(res, status=code or 200)
                return
            self._send_json(get_license_status(dev_id))
            return
        if parsed.path == "/api/payment/plans":
            if _get_remote_license_server_url():
                code, res = _call_license_backend("GET", "/api/payment/plans")
                self._send_json(res, status=code or 200)
                return
            self._send_json({"ok": True, "plans": LICENSE_PLANS})
            return
        if parsed.path == "/api/videos/tiktok-upload-status":
            qs = urllib.parse.parse_qs(parsed.query or "")
            vname = Path(str((qs.get("name") or [""])[0])).name
            with _TIKTOK_UPLOAD_LOCK:
                job = dict(_TIKTOK_UPLOAD_JOBS.get(vname) or {"status": "idle"})
            self._send_json({"ok": True, "name": vname, **job})
            return
        if parsed.path == "/api/payment/order-status":
            qs = urllib.parse.parse_qs(parsed.query or "")
            order_id = (qs.get("order_id") or [""])[0]
            if _get_remote_license_server_url():
                code, res = _call_license_backend(
                    "GET", f"/api/payment/order-status?order_id={urllib.parse.quote(order_id)}"
                )
                self._send_json(res, status=code or 200)
                return
            try:
                self._send_json(get_order_status(order_id, bank_cfg=_read_auto_config()))
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)}, status=404)
            return
        if parsed.path == "/api/admin/keys":
            cfg_now = _read_auto_config()
            admin_sec = str(
                cfg_now.get("admin_secret") or os.environ.get("ADMIN_SECRET") or ""
            ).strip()
            if admin_sec and (self.headers.get("X-Admin-Secret") or "").strip() != admin_sec:
                self._send_json({"ok": False, "error": "Sai Admin Secret."}, status=403)
                return
            self._send_json(
                {
                    "ok": True,
                    "keys": list_all_keys(limit=80),
                    "orders": list_recent_orders(limit=40, bank_cfg=cfg_now),
                }
            )
            return
        if parsed.path == "/api/config":
            cfg = load_runtime_config(AUTO_CONFIG_PATH)
            if (
                str(cfg.get("gui_password") or "").strip()
                or os.environ.get("THREADS_MASK_SECRETS") == "1"
            ):
                cfg = dict(cfg)
                for sk in _SECRET_CONFIG_KEYS:
                    if cfg.get(sk):
                        cfg[sk] = mask_secret(cfg[sk])
            self._send_json(cfg)
            return
        if parsed.path == "/api/youtube/auth_url":
            try:
                from threads.youtube_uploader import build_youtube_auth_url

                self._send_json({"ok": True, **build_youtube_auth_url()})
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)}, status=400)
            return
        if parsed.path == "/api/tiktok/insights":
            from threads.tiktok_analytics_agent import (
                load_saved_insights,
                recommend_next_videos,
            )

            insights = load_saved_insights()
            recs = recommend_next_videos(insights=insights, limit=5)
            self._send_json({"ok": True, "insights": insights, "recommendations": recs})
            return
        if parsed.path == "/api/voices":
            self._send_json(
                {
                    "piper": list(discover_piper_voices().keys()),
                    "vieneu": list_vieneu_voices(),
                }
            )
            return
        if parsed.path == "/api/media":
            self._send_json(_list_local_media())
            return
        if parsed.path == "/api/status":
            st_payload = JOBS.status()
            tg_shared = read_telegram_gui_status(state_file=TG_STATE_PATH, log_file=TG_LOG_PATH)
            st_payload["tg_running"] = TG_BOT.is_running() or tg_shared["tg_external_active"]
            st_payload["tg_active_job"] = tg_shared["tg_active_job"]
            st_payload["tg_last_finished_at"] = tg_shared["tg_last_finished_at"]
            st_payload["tg_logs"] = tg_shared["tg_file_logs"] or TG_BOT.recent_logs()
            st_payload["video_count"] = (
                len(list(RESULTS_DIR.glob("*.mp4"))) if RESULTS_DIR.exists() else 0
            )
            st_payload["yt_auth"] = get_youtube_auth_status(cfg=_read_auto_config())
            self._send_json(st_payload)
            return
        if parsed.path == "/api/videos":
            self._send_json({"videos": _list_videos()})
            return
        if parsed.path == "/api/trends":
            topics = [
                {"id": k, "label": v["label"], "keywords": v["keywords"]}
                for k, v in TREND_TOPICS.items()
            ]
            self._send_json({"topics": topics, "report": load_trends_report()})
            return
        if parsed.path == "/preview-voice.mp3":
            if not PREVIEW_AUDIO_PATH.is_file():
                self.send_error(HTTPStatus.NOT_FOUND)
                return
            self._serve_file_with_range(PREVIEW_AUDIO_PATH, "audio/mpeg")
            return
        if parsed.path == "/director-preview.mp3":
            if not DIRECTOR_PREVIEW_AUDIO_PATH.is_file():
                self.send_error(HTTPStatus.NOT_FOUND)
                return
            self._serve_file_with_range(DIRECTOR_PREVIEW_AUDIO_PATH, "audio/mpeg")
            return
        if parsed.path == "/director-preview.mp4":
            if not DIRECTOR_PREVIEW_VIDEO_PATH.is_file():
                self.send_error(HTTPStatus.NOT_FOUND)
                return
            self._serve_file_with_range(DIRECTOR_PREVIEW_VIDEO_PATH, "video/mp4")
            return
        if parsed.path.startswith("/media/audio/"):
            filename = Path(urllib.parse.unquote(parsed.path[len("/media/audio/") :])).name
            file_path = (BG_AUDIO_DIR / filename).resolve()
            if not file_path.is_file() or file_path.parent != BG_AUDIO_DIR.resolve():
                self.send_error(HTTPStatus.NOT_FOUND)
                return
            self._serve_file_with_range(file_path, "audio/mpeg")
            return
        if parsed.path.startswith("/videos/"):
            filename = Path(urllib.parse.unquote(parsed.path[len("/videos/") :])).name
            file_path = (RESULTS_DIR / filename).resolve()
            if not file_path.is_file() or file_path.parent != RESULTS_DIR.resolve():
                self.send_error(HTTPStatus.NOT_FOUND)
                return
            self._serve_file_with_range(file_path, "video/mp4")
            return
        if parsed.path.startswith("/thumbs/"):
            filename = Path(urllib.parse.unquote(parsed.path[len("/thumbs/") :])).name
            file_path = (RESULTS_DIR / filename).resolve()
            if not file_path.is_file() or file_path.parent != RESULTS_DIR.resolve():
                self.send_error(HTTPStatus.NOT_FOUND)
                return
            self._serve_file_with_range(file_path, "image/jpeg")
            return
        self.send_error(HTTPStatus.NOT_FOUND)

    def do_POST(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path == "/api/payment/webhook":
            cfg_now = _read_auto_config()
            wh_sec = str(
                cfg_now.get("payment_webhook_secret")
                or os.environ.get("PAYMENT_WEBHOOK_SECRET")
                or ""
            ).strip()
            if wh_sec:
                incoming_sec = (
                    (self.headers.get("Authorization") or self.headers.get("X-Webhook-Secret") or "")
                    .replace("Apikey ", "")
                    .replace("Bearer ", "")
                    .strip()
                )
                if incoming_sec != wh_sec:
                    self._send_json({"ok": False, "error": "Invalid webhook secret"}, status=403)
                    return
            data = self._read_json_body()
            try:
                res = handle_payment_webhook(data, bank_cfg=cfg_now)
                self._send_json(res)
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)}, status=400)
            return

        if not self._require_auth():
            return
        if parsed.path == "/api/license/start-trial":
            data = self._read_json_body()
            if _get_remote_license_server_url():
                code, res = _call_license_backend("POST", "/api/license/start-trial", data)
                self._send_json(res, status=code or 200)
                return
            try:
                res = start_free_trial(str(data.get("device_id") or ""))
                self._send_json(res)
            except PermissionError as exc:
                self._send_json({"ok": False, "error": str(exc)}, status=403)
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)}, status=400)
            return
        if parsed.path == "/api/license/activate":
            data = self._read_json_body()
            if _get_remote_license_server_url():
                code, res = _call_license_backend("POST", "/api/license/activate", data)
                self._send_json(res, status=code or 200)
                return
            try:
                res = activate_license_key(
                    str(data.get("device_id") or ""), str(data.get("key") or "")
                )
                self._send_json(res)
            except PermissionError as exc:
                self._send_json({"ok": False, "error": str(exc)}, status=403)
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)}, status=400)
            return
        if parsed.path == "/api/payment/create-order":
            data = self._read_json_body()
            if _get_remote_license_server_url():
                code, res = _call_license_backend("POST", "/api/payment/create-order", data)
                self._send_json(res, status=code or 200)
                return
            try:
                res = create_payment_order(
                    device_id=str(data.get("device_id") or ""),
                    plan=str(data.get("plan") or ""),
                    bank_cfg=_read_auto_config(),
                    buyer_name=str(data.get("buyer_name") or ""),
                    buyer_contact=str(data.get("buyer_contact") or ""),
                )
                self._send_json(res)
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)}, status=400)
            return
        if parsed.path == "/api/admin/keys/generate":
            cfg_now = _read_auto_config()
            admin_sec = str(
                cfg_now.get("admin_secret") or os.environ.get("ADMIN_SECRET") or ""
            ).strip()
            if admin_sec and (self.headers.get("X-Admin-Secret") or "").strip() != admin_sec:
                self._send_json({"ok": False, "error": "Sai Admin Secret."}, status=403)
                return
            data = self._read_json_body()
            try:
                created = generate_keys(
                    plan=str(data.get("plan") or "rent_30d"),
                    count=int(data.get("count") or 1),
                    note=str(data.get("note") or ""),
                )
                self._send_json({"ok": True, "keys": created})
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)}, status=400)
            return
        if parsed.path == "/api/admin/orders/confirm":
            cfg_now = _read_auto_config()
            admin_sec = str(
                cfg_now.get("admin_secret") or os.environ.get("ADMIN_SECRET") or ""
            ).strip()
            if admin_sec and (self.headers.get("X-Admin-Secret") or "").strip() != admin_sec:
                self._send_json({"ok": False, "error": "Sai Admin Secret."}, status=403)
                return
            data = self._read_json_body()
            try:
                res = confirm_payment_order(
                    str(data.get("order_id") or ""),
                    tx_ref=str(data.get("tx_ref") or "admin-confirm"),
                    bank_cfg=cfg_now,
                )
                self._send_json(res)
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)}, status=400)
            return
        if parsed.path == "/api/webapp/fetch-thread":
            data = self._read_json_body()
            dev_id = str(data.get("device_id") or "default-browser")
            if _get_remote_license_server_url():
                _, lic = _call_license_backend(
                    "GET", f"/api/license/status?device_id={urllib.parse.quote(dev_id)}"
                )
            else:
                lic = get_license_status(dev_id)
            if not lic.get("active"):
                self._send_json(
                    {"ok": False, "error": lic.get("locked_reason") or "Chưa kích hoạt bản quyền."},
                    status=402,
                )
                return
            url = str(data.get("url") or "").strip()
            if not url:
                self._send_json({"ok": False, "error": "Thiếu link Threads."}, status=400)
                return
            try:
                post = extract_threads_post(
                    url=url,
                    max_comments=30,
                    scroll_rounds=5,
                    mask_author=bool(data.get("hide_author", True)),
                    headless=True,
                    storage_state="threads_auth.json",
                    card_theme=str(data.get("card_theme") or "light"),
                )
                self._send_json({"ok": True, "post": post})
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)}, status=400)
            return
        if parsed.path == "/api/webapp/render":
            data = self._read_json_body()
            dev_id = str(data.get("device_id") or "default-browser")
            if _get_remote_license_server_url():
                _, lic = _call_license_backend(
                    "GET", f"/api/license/status?device_id={urllib.parse.quote(dev_id)}"
                )
            else:
                lic = get_license_status(dev_id)
            if not lic.get("active"):
                self._send_json(
                    {"ok": False, "error": lic.get("locked_reason") or "Chưa kích hoạt bản quyền."},
                    status=402,
                )
                return
            url = str(data.get("url") or "").strip()
            if not url:
                self._send_json({"ok": False, "error": "Thiếu link Threads."}, status=400)
                return
            cfg_now = _read_auto_config()
            sel_ids = data.get("selected_comment_ids")
            max_cmts_val = int(data.get("max_comments") or cfg_now.get("max_comments") or 12)
            args = [
                url,
                "--tts",
                str(data.get("tts") or "vieneu"),
                "--voice",
                str(data.get("voice") or "clone:nho-ngot-ngao"),
                "--speed",
                str(data.get("speed") or 1.15),
                "--layout",
                "overlay" if data.get("layout") == "center" else "top",
                "--card-theme",
                str(data.get("card_theme") or "light"),
                "--bg-audio-preset",
                str(data.get("bg_audio_preset") or "lofi"),
                "--bg-volume",
                str(data.get("bg_volume") if data.get("bg_volume") is not None else 0.28),
                "--max-comments",
                str(
                    max(30, max_cmts_val) if isinstance(sel_ids, list) and sel_ids else max_cmts_val
                ),
                "--max-duration",
                str(data.get("max_duration", 95)),
                "--hook-style",
                str(data.get("hook_style", "off")),
                "--sort",
                str(data.get("sort") or "top"),
                "--outro-text",
                "none",
            ]
            if isinstance(sel_ids, list) and sel_ids:
                args.extend(["--selected-comment-ids", ",".join(str(x) for x in sel_ids)])
            try:
                args.extend(_desktop_product_args(data))
            except ValueError as exc:
                self._send_json({"ok": False, "error": str(exc)}, status=400)
                return
            ai_p = str(data.get("ai_spellcheck_provider") or "gemini")
            args.extend(["--ai-spellcheck", ai_p])
            if ai_p != "none":
                if cfg_now.get("ai_spellcheck_api_key"):
                    args.extend(["--ai-api-key", str(cfg_now["ai_spellcheck_api_key"])])
            if data.get("bg_video_preset"):
                args.extend(["--bg-video-preset", str(data["bg_video_preset"])])
            if data.get("bg_video"):
                args.extend(["--bg-video", str(data["bg_video"])])
            if data.get("hide_author"):
                args.append("--hide-author")
            started = JOBS.start(args, mode="single")
            if not started:
                self._send_json(
                    {"ok": False, "error": "Đang có video khác đang render. Vui lòng đợi."},
                    status=409,
                )
                return
            self._send_json({"ok": True})
            return
        if parsed.path == "/api/config":
            data = self._read_json_body()
            existing = _read_auto_config()
            for sk in _SECRET_CONFIG_KEYS:
                incoming = str(data.get(sk) or "").strip()
                if incoming and "***" in incoming and existing.get(sk):
                    data[sk] = existing[sk]
            AUTO_CONFIG_PATH.write_text(
                json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            self._send_json({"ok": True})
            return

        if parsed.path == "/api/tiktok/analyze":
            data = self._read_json_body()
            try:
                from threads.channel_config import get_channel_branding
                from threads.tiktok_analytics_agent import (
                    analyze_tiktok_channel,
                    recommend_next_videos,
                )

                cfg = load_runtime_config(AUTO_CONFIG_PATH)
                cdp_url = str(
                    data.get("cdp_url") or cfg.get("cdp_url") or "http://127.0.0.1:9222"
                ).strip()
                handle = str(
                    data.get("handle") or get_channel_branding(cfg)["tiktok_handle"]
                ).strip()
                insights = analyze_tiktok_channel(cdp_url=cdp_url, handle=handle)
                recs = recommend_next_videos(insights=insights, limit=5)
                self._send_json({"ok": True, "insights": insights, "recommendations": recs})
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)}, status=400)
            return
        if parsed.path == "/api/youtube/exchange_code":
            data = self._read_json_body()
            try:
                from threads.youtube_uploader import exchange_youtube_auth_code

                res = exchange_youtube_auth_code(
                    str(data.get("code_or_url") or ""),
                    redirect_uri=str(data.get("redirect_uri") or "http://localhost"),
                )
                self._send_json({"ok": True, **res})
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)}, status=400)
            return

        if parsed.path == "/api/run":
            data = self._read_json_body()
            mode = data.get("mode", "single")
            if mode != "login" and (
                os.environ.get("THREADS_ENFORCE_LICENSE") == "1" or self.headers.get("X-Device-Id")
            ):
                dev_id = str(
                    data.get("device_id") or self.headers.get("X-Device-Id") or "default-browser"
                )
                if _get_remote_license_server_url():
                    _, lic = _call_license_backend(
                        "GET", f"/api/license/status?device_id={urllib.parse.quote(dev_id)}"
                    )
                else:
                    lic = get_license_status(dev_id)
                if not lic.get("active"):
                    self._send_json(
                        {
                            "ok": False,
                            "error": lic.get("locked_reason") or "Chưa kích hoạt bản quyền.",
                        },
                        status=402,
                    )
                    return
            args: List[str] = []

            if mode == "login":
                args = ["--login"]
                if data.get("cdp_url"):
                    args.extend(["--cdp", str(data["cdp_url"])])
            elif mode == "auto":
                args = ["--auto"]
            elif mode == "research":
                args = [
                    "--research",
                    "--topic",
                    str(data.get("topic", "all")),
                    "--research-limit",
                    str(data.get("limit", 6)),
                    "--min-likes",
                    str(data.get("min_likes", 40)),
                    "--min-replies",
                    str(data.get("min_replies", 8)),
                ]
                if data.get("keywords"):
                    args.extend(["--keywords", str(data["keywords"])])
                if data.get("feed"):
                    args.append("--feed")
                if data.get("vietnamese_only") is False:
                    args.append("--all-languages")
            elif mode == "push_telegram":
                args = [
                    "--push-telegram",
                    "--topic",
                    str(data.get("telegram_topic") or data.get("topic") or "all"),
                    "--research-limit",
                    str(data.get("telegram_limit") or data.get("limit") or 5),
                ]
            elif mode == "auto_channels":
                args = [
                    "--auto-channels",
                    str(max(1, min(3, int(data.get("per_channel") or 1)))),
                ]
            elif mode == "story":
                story_input = str(data.get("story_input") or "").strip()
                if not story_input:
                    self._send_json(
                        {"ok": False, "error": "Thiếu link hoặc nội dung bài kể chuyện."}, status=400
                    )
                    return
                tmp_story = ROOT_DIR / "assets" / "temp" / "_gui_story_input.txt"
                tmp_story.parent.mkdir(parents=True, exist_ok=True)
                tmp_story.write_text(story_input, encoding="utf-8")
                st_style = (
                    "subtitle"
                    if str(data.get("story_style") or "").strip().lower() == "subtitle"
                    else "overlay"
                )
                st_channel = (
                    "tiktok"
                    if str(data.get("story_channel") or "").strip().lower() == "tiktok"
                    else "youtube"
                )
                args = [
                    "--story",
                    str(tmp_story),
                    "--story-channel",
                    st_channel,
                    "--layout",
                    st_style,
                    "--topic",
                    "tam_su",
                ]
                if data.get("bg_video_preset"):
                    args.extend(["--bg-video-preset", str(data["bg_video_preset"])])
                if data.get("bg_audio_preset"):
                    args.extend(["--bg-audio-preset", str(data["bg_audio_preset"])])
            else:
                url = str(data.get("url", "")).strip()
                if not url:
                    self._send_json({"ok": False, "error": "Thiếu link Threads."}, status=400)
                    return
                args = [
                    url,
                    "--tts",
                    str(data.get("tts", "vieneu")),
                    "--voice",
                    str(data.get("voice", "auto")),
                    "--speed",
                    str(data.get("speed", 1.15)),
                    "--layout",
                    str(data.get("layout", "overlay")),
                    "--card-theme",
                    str(data.get("card_theme", "light")),
                    "--bg-audio-preset",
                    str(data.get("bg_audio_preset", "auto")),
                    "--bg-volume",
                    str(data.get("bg_volume", 0.28)),
                    "--max-comments",
                    str(data.get("max_comments", 12)),
                    "--max-duration",
                    str(data.get("max_duration", 120)),
                    "--sort",
                    str(data.get("sort", "likes")),
                ]
                if data.get("hook_style"):
                    args.extend(["--hook-style", str(data["hook_style"])])
                if data.get("director_prompt"):
                    args.extend(["--director-prompt", str(data["director_prompt"])])
                outro_val = str(data.get("outro_text") or "").strip()
                args.extend(["--outro-text", outro_val if outro_val else "none"])
                if data.get("video_goal"):
                    args.extend(["--video-goal", str(data["video_goal"])])
                if data.get("product_image"):
                    args.extend(["--product-image", str(data["product_image"])])
                if data.get("product_title"):
                    args.extend(["--product-title", str(data["product_title"])])
                if data.get("product_pitch"):
                    args.extend(["--product-pitch", str(data["product_pitch"])])
                if data.get("product_url"):
                    args.extend(["--product-url", str(data["product_url"])])
                if data.get("extra_reviews"):
                    args.extend(
                        [
                            "--extra-reviews-json",
                            json.dumps(data["extra_reviews"], ensure_ascii=False),
                        ]
                    )
                if data.get("comment_tts"):
                    args.extend(["--comment-tts", str(data["comment_tts"])])
                if data.get("comment_voice"):
                    args.extend(["--comment-voice", str(data["comment_voice"])])
                if data.get("alternate_voices"):
                    args.append("--alternate-voices")
                if (
                    data.get("ai_spellcheck_provider")
                    and data.get("ai_spellcheck_provider") != "none"
                ):
                    args.extend(["--ai-spellcheck", str(data["ai_spellcheck_provider"])])
                if data.get("ai_spellcheck_api_key") and "***" not in str(
                    data["ai_spellcheck_api_key"]
                ):
                    args.extend(["--ai-api-key", str(data["ai_spellcheck_api_key"])])
                if data.get("ai_spellcheck_model"):
                    args.extend(["--ai-model", str(data["ai_spellcheck_model"])])
                if data.get("bg_audio"):
                    args.extend(["--bg-audio", str(data["bg_audio"])])
                if data.get("bg_video"):
                    args.extend(["--bg-video", str(data["bg_video"])])
                if data.get("bg_video_preset"):
                    args.extend(["--bg-video-preset", str(data["bg_video_preset"])])
                if data.get("hide_author"):
                    args.append("--hide-author")
                if data.get("no_grid"):
                    args.append("--no-grid")
                if data.get("cdp_url"):
                    args.extend(["--cdp", str(data["cdp_url"])])

            started = JOBS.start(args, mode=mode)
            if not started:
                self._send_json(
                    {
                        "ok": False,
                        "error": "Đang có tiến trình khác chạy. Vui lòng đợi hoặc bấm Dừng.",
                    },
                    status=409,
                )
                return
            self._send_json({"ok": True})
            return

        if parsed.path == "/api/tiktok/analyze":
            data = self._read_json_body()
            try:
                from threads.channel_config import get_channel_branding
                from threads.tiktok_analytics_agent import (
                    analyze_tiktok_channel,
                    recommend_next_videos,
                )

                cfg = load_runtime_config(AUTO_CONFIG_PATH)
                cdp_url = str(
                    data.get("cdp_url") or cfg.get("cdp_url") or "http://127.0.0.1:9222"
                ).strip()
                handle = str(
                    data.get("handle") or get_channel_branding(cfg)["tiktok_handle"]
                ).strip()
                insights = analyze_tiktok_channel(cdp_url=cdp_url, handle=handle)
                recs = recommend_next_videos(insights=insights, limit=5)
                self._send_json({"ok": True, "insights": insights, "recommendations": recs})
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)}, status=400)
            return
        if parsed.path == "/api/youtube/exchange_code":
            data = self._read_json_body()
            try:
                from threads.youtube_uploader import exchange_youtube_auth_code

                res = exchange_youtube_auth_code(
                    str(data.get("code_or_url") or ""),
                    redirect_uri=str(data.get("redirect_uri") or "http://localhost"),
                )
                self._send_json({"ok": True, **res})
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)}, status=400)
            return

        if parsed.path == "/api/reddit/scan":
            data = self._read_json_body()
            preset = str(data.get("preset") or "confession").strip()
            limit = max(1, min(10, int(data.get("limit") or 6)))
            try:
                report = research_reddit_stories(preset_or_sub=preset, limit=limit)
                self._send_json({"ok": True, **report})
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)}, status=500)
            return

        if parsed.path == "/api/browse":
            data = self._read_json_body()
            picked = _browse_macos_path(
                kind=str(data.get("kind", "video")),
                pick=str(data.get("pick", "file")),
            )
            self._send_json({"ok": bool(picked), "path": picked or ""})
            return

        if parsed.path == "/api/preview-voice":
            data = self._read_json_body()
            PREVIEW_AUDIO_PATH.parent.mkdir(parents=True, exist_ok=True)
            try:
                _synthesize_text(
                    text="Xin chào, đây là giọng đọc thử cho video Threads của bạn.",
                    filepath=PREVIEW_AUDIO_PATH,
                    tts_provider=str(data.get("tts", "vieneu")),
                    voice=str(data.get("voice", "auto")),
                    speed=float(data.get("speed", 1.15)),
                )

                self._send_json(
                    {"ok": True, "url": f"/preview-voice.mp3?t={int(time.time() * 1000)}"}
                )
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)}, status=400)
            return

        if parsed.path == "/api/director-preview":
            data = self._read_json_body()
            prompt = str(data.get("director_prompt", "")).strip() or "tâm sự chữa lành piano buồn"
            speed = float(data.get("speed", 1.15))
            bg_vol = float(data.get("bg_volume", 0.28))
            try:

                plan = build_video_edit_plan(
                    threads_obj={"thread_title": prompt},
                    director_prompt=prompt,
                    speed=speed,
                )
                prev_dir = ROOT_DIR / "assets" / "temp" / "_director_preview"
                prev_dir.mkdir(parents=True, exist_ok=True)
                sample_voice = prev_dir / "voice_sample.mp3"
                sample_card = prev_dir / "card_sample.png"

                sample_text = (
                    "Đôi khi giữa bộn bề công việc, thứ ta cần chỉ là một khoảng lặng nhẹ nhàng để thở và tiếp tục."
                    if plan.mood_key != "lofi_chill"
                    else "Ê mấy bảnh ơi, nghe thử bản phối mới cực cuốn hợp với vibe Gen Z hôm nay nè!"
                )
                _synthesize_text(
                    text=sample_text,
                    filepath=sample_voice,
                    tts_provider=plan.voice_provider,
                    voice=plan.voice_name,
                    speed=speed,
                )
                dur = max(4.5, probe_duration(sample_voice) + 0.5)
                create_preview_thread_card(
                    sample_card,
                    title_text=f"[{prompt}] — {sample_text}",
                    author="threads.director",
                    theme=plan.visual_style.suggested_card_theme,
                )
                track = research_track_for_plan(
                    plan.music_plan, bg_dir=BG_AUDIO_DIR, allow_download=True
                ) or resolve_background_audio(
                    None, preset=plan.music_plan.preset_key, director_prompt=prompt
                )
                bg_vid = resolve_background_video(
                    str(data.get("bg_video", "")).strip() or None,
                    preset=str(data.get("bg_video_preset", "")).strip() or "auto-director",
                    threads_obj={"thread_title": prompt},
                    director_prompt=prompt,
                )
                render_threads_video(
                    threads_obj={"thread_id": "_director_preview", "thread_title": prompt},
                    segments=[(sample_card, 0.0, dur)],
                    voice_path=sample_voice,
                    total_duration=dur,
                    temp_dir=prev_dir,
                    output_path=DIRECTOR_PREVIEW_VIDEO_PATH,
                    bg_video_path=bg_vid,
                    bg_audio_path=track,
                    bg_audio_volume=bg_vol,
                    width=720,
                    height=1280,
                    layout="overlay",
                    director_prompt=prompt,
                )
                self._send_json(
                    {
                        "ok": True,
                        "plan": plan.to_dict(),
                        "track_name": track.name if track else "",
                        "video_name": bg_vid.name if bg_vid else "Canvas",
                        "preview_url": f"/director-preview.mp4?t={int(time.time() * 1000)}",
                    }
                )
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)}, status=400)
            return

        if parsed.path == "/api/videos/remix":
            data = self._read_json_body()
            video_name = Path(str(data.get("name", ""))).name
            target_mp4 = (RESULTS_DIR / video_name).resolve()
            if (
                not video_name
                or target_mp4.parent != RESULTS_DIR.resolve()
                or not target_mp4.is_file()
            ):
                self._send_json(
                    {"ok": False, "error": "Không tìm thấy file video cần chỉnh."}, status=404
                )
                return
            aud_choice = str(data.get("audio_choice", "keep")).strip()
            vid_choice = str(data.get("video_choice", "keep")).strip()
            prompt = str(data.get("director_prompt", "")).strip()
            bg_vol = float(data.get("bg_volume", 0.28))
            layout = str(data.get("layout", "overlay") or "overlay")

            change_audio = aud_choice != "keep"
            bg_audio = aud_choice[5:] if aud_choice.startswith("file:") else None
            bg_audio_preset = (
                aud_choice[7:]
                if aud_choice.startswith("preset:")
                else ("" if aud_choice == "none" else "auto")
            )
            if aud_choice == "none":
                bg_vol = 0.0

            change_video = vid_choice != "keep"
            bg_video = vid_choice[5:] if vid_choice.startswith("file:") else None
            bg_video_preset = vid_choice[7:] if vid_choice.startswith("preset:") else ""

            try:
                remix_rendered_video(
                    video_path=target_mp4,
                    bg_video=bg_video,
                    bg_video_preset=bg_video_preset,
                    bg_audio=bg_audio,
                    bg_audio_preset=bg_audio_preset,
                    bg_volume=bg_vol,
                    director_prompt=prompt,
                    layout=layout,
                    change_video=change_video,
                    change_audio=change_audio,
                )
                self._send_json({"ok": True, "name": video_name})
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)}, status=400)
            return

        if parsed.path == "/api/videos/thumbnail":
            data = self._read_json_body()
            video_name = Path(str(data.get("name", ""))).name
            target_mp4 = (RESULTS_DIR / video_name).resolve()
            if (
                not video_name
                or target_mp4.parent != RESULTS_DIR.resolve()
                or not target_mp4.is_file()
            ):
                self._send_json({"ok": False, "error": "Không tìm thấy file video."}, status=404)
                return
            try:
                thumb_p = create_thumbnail_for_existing_video(target_mp4)
                self._send_json(
                    {"ok": True, "thumb_url": f"/thumbs/{urllib.parse.quote(thumb_p.name)}"}
                )
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)}, status=400)
            return

        if parsed.path == "/api/videos/affiliate":
            data = self._read_json_body()
            video_name = Path(str(data.get("name", ""))).name
            target_mp4 = (RESULTS_DIR / video_name).resolve()
            if (
                not video_name
                or target_mp4.parent != RESULTS_DIR.resolve()
                or not target_mp4.is_file()
            ):
                self._send_json({"ok": False, "error": "Không tìm thấy file video."}, status=404)
                return
            try:
                cfg = _read_auto_config()
                report = create_affiliate_report_for_video(
                    target_mp4,
                    fetch_tiktok_links=bool(data.get("fetch_tiktok_links")),
                    cdp_url=str(data.get("cdp_url") or cfg.get("cdp_url") or ""),
                )
                self._send_json({"ok": True, "affiliate": report})
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)}, status=400)
            return

        if parsed.path == "/api/affiliate/research":
            data = self._read_json_body()
            res = research_affiliate_products(
                str(data.get("text", "")),
                data.get("comments") if isinstance(data.get("comments"), list) else None,
            )
            self._send_json({"ok": True, **res})
            return

        if parsed.path == "/api/confirm-login":
            self._send_json({"ok": JOBS.send_input("\n")})
            return

        if parsed.path == "/api/threads/import-cookies":
            data = self._read_json_body()
            try:
                import_threads_cookies(str(data.get("raw", "")), AUTH_FILE_PATH)
                self._send_json({"ok": True, "logged_in": has_valid_threads_session(AUTH_FILE_PATH)})
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)}, status=400)
            return

        if parsed.path == "/api/stop":
            self._send_json({"ok": JOBS.stop()})
            return

        if parsed.path == "/api/open-results":
            data = self._read_json_body()
            RESULTS_DIR.mkdir(parents=True, exist_ok=True)
            vname = Path(str(data.get("name") or "")).name
            target = (RESULTS_DIR / vname).resolve() if vname else RESULTS_DIR.resolve()
            if vname and target.is_file() and target.parent == RESULTS_DIR.resolve():
                if sys.platform == "darwin":
                    subprocess.Popen(["open", "-R", str(target)])
                elif sys.platform.startswith("win"):
                    subprocess.Popen(["explorer", "/select,", str(target)])
            else:
                if sys.platform == "darwin":
                    subprocess.Popen(["open", str(RESULTS_DIR)])
                elif sys.platform.startswith("win"):
                    os.startfile(str(RESULTS_DIR))  # type: ignore[attr-defined]
            self._send_json({"ok": True, "path": str(target)})
            return

        if parsed.path == "/api/tiktok/analyze":
            data = self._read_json_body()
            try:
                from threads.channel_config import get_channel_branding
                from threads.tiktok_analytics_agent import (
                    analyze_tiktok_channel,
                    recommend_next_videos,
                )

                cfg = load_runtime_config(AUTO_CONFIG_PATH)
                cdp_url = str(
                    data.get("cdp_url") or cfg.get("cdp_url") or "http://127.0.0.1:9222"
                ).strip()
                handle = str(
                    data.get("handle") or get_channel_branding(cfg)["tiktok_handle"]
                ).strip()
                insights = analyze_tiktok_channel(cdp_url=cdp_url, handle=handle)
                recs = recommend_next_videos(insights=insights, limit=5)
                self._send_json({"ok": True, "insights": insights, "recommendations": recs})
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)}, status=400)
            return
        if parsed.path == "/api/youtube/exchange_code":
            data = self._read_json_body()
            try:
                from threads.youtube_uploader import exchange_youtube_auth_code

                res = exchange_youtube_auth_code(
                    str(data.get("code_or_url") or ""),
                    redirect_uri=str(data.get("redirect_uri") or "http://localhost"),
                )
                self._send_json({"ok": True, **res})
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)}, status=400)
            return

        if parsed.path == "/api/youtube/save-secret":
            data = self._read_json_body()
            try:
                res = save_youtube_client_secret(
                    str(data.get("raw") or ""), str(data.get("secret") or "")
                )
                self._send_json({"ok": True, **res})
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)}, status=400)
            return

        if parsed.path == "/api/tiktok/auth":
            try:
                from threads.tiktok_uploader import save_tiktok_login_state

                cfg_now = _read_auto_config()
                info = save_tiktok_login_state(
                    cdp_url=str(cfg_now.get("cdp_url") or "").strip() or None
                )
                self._send_json({"ok": True, **info})
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)}, status=400)
            return

        if parsed.path == "/api/videos/tiktok-upload":
            data = self._read_json_body()
            video_name = Path(str(data.get("name", ""))).name
            target_mp4 = (RESULTS_DIR / video_name).resolve()
            if (
                not video_name
                or target_mp4.parent != RESULTS_DIR.resolve()
                or not target_mp4.is_file()
            ):
                self._send_json({"ok": False, "error": "Không tìm thấy file video."}, status=404)
                return
            with _TIKTOK_UPLOAD_LOCK:
                cur = _TIKTOK_UPLOAD_JOBS.get(video_name)
                if cur and cur.get("status") == "running":
                    self._send_json(
                        {
                            "ok": True,
                            "async": True,
                            "status": "running",
                            "percent": cur.get("percent", 10),
                            "name": video_name,
                        }
                    )
                    return
                _TIKTOK_UPLOAD_JOBS[video_name] = {
                    "status": "running",
                    "percent": 15,
                    "message": "Đang mở TikTok Studio và tải video lên...",
                    "started_at": time.time(),
                }

            def _bg_tiktok_upload() -> None:
                try:
                    from threads.tiktok_uploader import upload_tiktok_video

                    cfg_now = _read_auto_config()
                    is_ad = any(
                        bool(t.get("is_ad_video"))
                        for t in list_tracked_videos(results_dir=RESULTS_DIR)
                        if t.get("name") == target_mp4.name
                    )
                    kit = _build_post_kit_for_video(
                        target_mp4, load_affiliate_report_for_video(target_mp4), is_ad_video=is_ad
                    ) or {
                        "tiktok_caption": f"{target_mp4.stem}",
                        "hashtags": ["threads", "xuhuong"],
                    }
                    with _TIKTOK_UPLOAD_LOCK:
                        _TIKTOK_UPLOAD_JOBS[video_name]["percent"] = 35
                        _TIKTOK_UPLOAD_JOBS[video_name][
                            "message"
                        ] = "Đang nạp file MP4 vào TikTok Studio..."
                    rec = upload_tiktok_video(
                        video_path=target_mp4,
                        caption=kit["tiktok_caption"],
                        tags=kit.get("hashtags"),
                        privacy_mode=str(cfg_now.get("tiktok_privacy_mode", "draft") or "draft"),
                        schedule_hhmm=str(cfg_now.get("tiktok_schedule_time", "20:00") or "20:00"),
                        headless=True,
                        cfg=cfg_now,
                    )
                    with _TIKTOK_UPLOAD_LOCK:
                        _TIKTOK_UPLOAD_JOBS[video_name] = {
                            "status": "done",
                            "percent": 100,
                            "message": f"Đã đẩy {video_name} lên TikTok Studio (Bản nháp)!",
                            "upload": rec,
                        }
                except Exception as exc:
                    with _TIKTOK_UPLOAD_LOCK:
                        _TIKTOK_UPLOAD_JOBS[video_name] = {
                            "status": "error",
                            "percent": 0,
                            "error": str(exc),
                        }

            threading.Thread(target=_bg_tiktok_upload, daemon=True).start()
            self._send_json({"ok": True, "async": True, "status": "running", "name": video_name})
            return

        if parsed.path == "/api/facebook/test":
            try:
                from threads.facebook_uploader import (
                    resolve_facebook_credentials,
                    verify_facebook_page_token,
                )

                cfg_now = _read_auto_config()
                pid, tok = resolve_facebook_credentials(cfg_now)
                info = verify_facebook_page_token(pid, tok)
                self._send_json({"ok": True, **info})
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)}, status=400)
            return

        if parsed.path == "/api/facebook/exchange-token":
            try:
                from threads.facebook_uploader import exchange_to_permanent_page_token

                cfg_now = _read_auto_config()
                res = exchange_to_permanent_page_token(
                    app_id=str(cfg_now.get("fb_app_id") or ""),
                    app_secret=str(cfg_now.get("fb_app_secret") or ""),
                    short_token=str(cfg_now.get("fb_page_access_token") or ""),
                    page_id=str(cfg_now.get("fb_page_id") or ""),
                )
                cfg_now["fb_page_id"] = res["page_id"]
                cfg_now["fb_page_access_token"] = res["access_token"]
                _write_auto_config(cfg_now)
                self._send_json({"ok": True, **res})
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)}, status=400)
            return

        if parsed.path == "/api/videos/facebook-upload":
            data = self._read_json_body()
            video_name = Path(str(data.get("name", ""))).name
            target_mp4 = (RESULTS_DIR / video_name).resolve()
            if (
                not video_name
                or target_mp4.parent != RESULTS_DIR.resolve()
                or not target_mp4.is_file()
            ):
                self._send_json({"ok": False, "error": "Không tìm thấy file video."}, status=404)
                return
            try:
                from threads.facebook_uploader import upload_facebook_reel

                cfg_now = _read_auto_config()
                is_ad = any(
                    bool(t.get("is_ad_video"))
                    for t in list_tracked_videos(results_dir=RESULTS_DIR)
                    if t.get("name") == target_mp4.name
                )
                kit = _build_post_kit_for_video(
                    target_mp4, load_affiliate_report_for_video(target_mp4), is_ad_video=is_ad
                ) or {
                    "facebook_caption": f"{target_mp4.stem}",
                    "facebook_hashtags": ["reelsfb", "tiemnhameo", "tamsu"],
                }
                rec = upload_facebook_reel(
                    video_path=target_mp4,
                    caption=kit.get("facebook_caption")
                    or kit.get("tiktok_caption")
                    or f"{target_mp4.stem}",
                    tags=kit.get("facebook_hashtags") or ["#reelsfb", "#tiemnhameo"],
                    privacy_mode=str(cfg_now.get("fb_privacy_mode", "schedule") or "schedule"),
                    schedule_hhmm=str(cfg_now.get("fb_schedule_time", "20:00") or "20:00"),
                    cfg=cfg_now,
                )
                self._send_json({"ok": True, "upload": rec})
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)}, status=400)
            return

        if parsed.path == "/api/videos/sync-yt-to-fb":
            data = self._read_json_body()
            max_batch = max(1, min(20, int(data.get("limit", 10) or 10)))
            try:
                from threads.facebook_uploader import (
                    load_facebook_uploads_map,
                    upload_facebook_reel,
                )

                cfg_now = _read_auto_config()
                yt_map = _load_youtube_uploads_map()
                fb_map = load_facebook_uploads_map()
                tracked_map = {t["name"]: t for t in list_tracked_videos(results_dir=RESULTS_DIR)}
                scheduled: List[Dict[str, Any]] = []
                for p in sorted(
                    RESULTS_DIR.glob("*.mp4"), key=lambda f: f.stat().st_mtime, reverse=True
                ):
                    if len(scheduled) >= max_batch:
                        break
                    if p.name.startswith(".") or p.stem.startswith("_"):
                        continue
                    pid = extract_post_id_from_stem(p.stem)
                    if not (yt_map.get(pid) or yt_map.get(p.stem)):
                        continue
                    if fb_map.get(pid) or fb_map.get(p.stem):
                        continue
                    tr = tracked_map.get(p.name, {})
                    title_low = str(tr.get("title") or p.stem).lower()
                    if any(
                        bad in title_low
                        for bad in ("quan hệ td", "quan he td", "đút hẳn", "🔞", "🤰")
                    ):
                        continue
                    is_ad = bool(tr.get("is_ad_video", False))
                    kit = _build_post_kit_for_video(
                        p, load_affiliate_report_for_video(p), is_ad_video=is_ad
                    ) or {
                        "facebook_caption": f"{p.stem}",
                        "facebook_hashtags": ["reelsfb", "tiemnhameo", "tamsu"],
                    }
                    rec = upload_facebook_reel(
                        video_path=p,
                        caption=kit.get("facebook_caption")
                        or kit.get("tiktok_caption")
                        or f"{p.stem}",
                        tags=kit.get("facebook_hashtags") or ["#reelsfb", "#tiemnhameo"],
                        privacy_mode="schedule",
                        schedule_hhmm=str(
                            cfg_now.get("fb_schedule_time", "11:00,20:00") or "11:00,20:00"
                        ),
                        cfg=cfg_now,
                    )
                    scheduled.append(
                        {
                            "name": p.name,
                            "publish_at": rec.get("publish_at") or "",
                            "video_id": rec.get("video_id") or "",
                        }
                    )
                self._send_json({"ok": True, "count": len(scheduled), "scheduled": scheduled})
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)}, status=400)
            return

        if parsed.path == "/api/youtube/auth":
            try:
                info = authenticate_youtube_oauth(cfg=_read_auto_config(), open_browser=True)
                self._send_json({"ok": True, **info})
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)}, status=400)
            return

        if parsed.path == "/api/videos/youtube-upload":
            data = self._read_json_body()
            video_name = Path(str(data.get("name", ""))).name
            target_mp4 = (RESULTS_DIR / video_name).resolve()
            if (
                not video_name
                or target_mp4.parent != RESULTS_DIR.resolve()
                or not target_mp4.is_file()
            ):
                self._send_json({"ok": False, "error": "Không tìm thấy file video."}, status=404)
                return
            try:
                cfg_now = _read_auto_config()
                is_ad = any(
                    bool(t.get("is_ad_video"))
                    for t in list_tracked_videos(results_dir=RESULTS_DIR)
                    if t.get("name") == target_mp4.name
                )
                kit = _build_post_kit_for_video(
                    target_mp4, load_affiliate_report_for_video(target_mp4), is_ad_video=is_ad
                ) or {
                    "youtube_title": f"{target_mp4.stem} #shorts",
                    "youtube_description": "Video chia sẻ trên Threads #shorts",
                    "hashtags": ["shorts", "threads"],
                }
                rec = upload_video_to_youtube(
                    mp4_path=target_mp4,
                    title=kit["youtube_title"],
                    description=kit["youtube_description"],
                    tags=kit.get("hashtags"),
                    privacy_mode=str(cfg_now.get("youtube_privacy_mode", "schedule") or "schedule"),
                    schedule_hhmm=str(cfg_now.get("youtube_schedule_time", "20:00") or "20:00"),
                    cfg=cfg_now,
                )
                self._send_json({"ok": True, "upload": rec})
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)}, status=400)
            return

        if parsed.path == "/api/facebook/test":
            try:
                from threads.facebook_uploader import (
                    resolve_facebook_credentials,
                    verify_facebook_page_token,
                )

                cfg_now = _read_auto_config()
                pid, tok = resolve_facebook_credentials(cfg_now)
                info = verify_facebook_page_token(pid, tok)
                self._send_json({"ok": True, **info})
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)}, status=400)
            return

        if parsed.path == "/api/facebook/exchange-token":
            try:
                from threads.facebook_uploader import exchange_to_permanent_page_token

                cfg_now = _read_auto_config()
                res = exchange_to_permanent_page_token(
                    app_id=str(cfg_now.get("fb_app_id") or ""),
                    app_secret=str(cfg_now.get("fb_app_secret") or ""),
                    short_token=str(cfg_now.get("fb_page_access_token") or ""),
                    page_id=str(cfg_now.get("fb_page_id") or ""),
                )
                cfg_now["fb_page_id"] = res["page_id"]
                cfg_now["fb_page_access_token"] = res["access_token"]
                _write_auto_config(cfg_now)
                self._send_json({"ok": True, **res})
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)}, status=400)
            return

        if parsed.path == "/api/videos/facebook-upload":
            data = self._read_json_body()
            video_name = Path(str(data.get("name", ""))).name
            target_mp4 = (RESULTS_DIR / video_name).resolve()
            if (
                not video_name
                or target_mp4.parent != RESULTS_DIR.resolve()
                or not target_mp4.is_file()
            ):
                self._send_json({"ok": False, "error": "Không tìm thấy file video."}, status=404)
                return
            try:
                from threads.facebook_uploader import upload_facebook_reel

                cfg_now = _read_auto_config()
                is_ad = any(
                    bool(t.get("is_ad_video"))
                    for t in list_tracked_videos(results_dir=RESULTS_DIR)
                    if t.get("name") == target_mp4.name
                )
                kit = _build_post_kit_for_video(
                    target_mp4, load_affiliate_report_for_video(target_mp4), is_ad_video=is_ad
                ) or {
                    "facebook_caption": f"{target_mp4.stem}",
                    "facebook_hashtags": ["reelsfb", "tiemnhameo", "tamsu"],
                }
                rec = upload_facebook_reel(
                    video_path=target_mp4,
                    caption=kit.get("facebook_caption")
                    or kit.get("tiktok_caption")
                    or f"{target_mp4.stem}",
                    tags=kit.get("facebook_hashtags") or ["#reelsfb", "#tiemnhameo"],
                    privacy_mode=str(cfg_now.get("fb_privacy_mode", "schedule") or "schedule"),
                    schedule_hhmm=str(cfg_now.get("fb_schedule_time", "20:00") or "20:00"),
                    cfg=cfg_now,
                )
                self._send_json({"ok": True, "upload": rec})
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)}, status=400)
            return

        if parsed.path == "/api/videos/sync-yt-to-fb":
            data = self._read_json_body()
            max_batch = max(1, min(20, int(data.get("limit", 10) or 10)))
            try:
                from threads.facebook_uploader import (
                    load_facebook_uploads_map,
                    upload_facebook_reel,
                )

                cfg_now = _read_auto_config()
                yt_map = _load_youtube_uploads_map()
                fb_map = load_facebook_uploads_map()
                tracked_map = {t["name"]: t for t in list_tracked_videos(results_dir=RESULTS_DIR)}
                scheduled: List[Dict[str, Any]] = []
                for p in sorted(
                    RESULTS_DIR.glob("*.mp4"), key=lambda f: f.stat().st_mtime, reverse=True
                ):
                    if len(scheduled) >= max_batch:
                        break
                    if p.name.startswith(".") or p.stem.startswith("_"):
                        continue
                    pid = extract_post_id_from_stem(p.stem)
                    if not (yt_map.get(pid) or yt_map.get(p.stem)):
                        continue
                    if fb_map.get(pid) or fb_map.get(p.stem):
                        continue
                    tr = tracked_map.get(p.name, {})
                    title_low = str(tr.get("title") or p.stem).lower()
                    if any(
                        bad in title_low
                        for bad in ("quan hệ td", "quan he td", "đút hẳn", "🔞", "🤰")
                    ):
                        continue
                    is_ad = bool(tr.get("is_ad_video", False))
                    kit = _build_post_kit_for_video(
                        p, load_affiliate_report_for_video(p), is_ad_video=is_ad
                    ) or {
                        "facebook_caption": f"{p.stem}",
                        "facebook_hashtags": ["reelsfb", "tiemnhameo", "tamsu"],
                    }
                    rec = upload_facebook_reel(
                        video_path=p,
                        caption=kit.get("facebook_caption")
                        or kit.get("tiktok_caption")
                        or f"{p.stem}",
                        tags=kit.get("facebook_hashtags") or ["#reelsfb", "#tiemnhameo"],
                        privacy_mode="schedule",
                        schedule_hhmm=str(
                            cfg_now.get("fb_schedule_time", "11:00,20:00") or "11:00,20:00"
                        ),
                        cfg=cfg_now,
                    )
                    scheduled.append(
                        {
                            "name": p.name,
                            "publish_at": rec.get("publish_at") or "",
                            "video_id": rec.get("video_id") or "",
                        }
                    )
                self._send_json({"ok": True, "count": len(scheduled), "scheduled": scheduled})
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)}, status=400)
            return

        if parsed.path == "/api/videos/mark-published":
            data = self._read_json_body()
            video_name = Path(str(data.get("name", ""))).name
            platform = str(data.get("platform", "tiktok"))
            if not video_name:
                self._send_json({"ok": False, "error": "Thiếu tên video."}, status=400)
                return
            res = toggle_video_published(Path(video_name).stem, platform=platform)
            self._send_json({"ok": True, **res})
            return

        if parsed.path == "/api/videos/delete":
            data = self._read_json_body()
            video_name = Path(str(data.get("name", ""))).name
            if not video_name:
                self._send_json({"ok": False, "error": "Thiếu tên video."}, status=400)
                return
            try:
                res = delete_rendered_video(video_name, results_dir=RESULTS_DIR, delete_temp=True)
                self._send_json({"ok": True, **res})
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)}, status=400)
            return

        if parsed.path == "/api/videos/send-telegram":
            data = self._read_json_body()
            fname = Path(str(data.get("name") or "")).name
            mp4_path = RESULTS_DIR / fname
            if not fname or not mp4_path.is_file():
                self._send_json({"ok": False, "error": f"Không tìm thấy video: {fname}"}, status=404)
                return
            try:
                _sync_video_to_telegram(mp4_path)
                self._send_json({"ok": True, "name": fname})
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)}, status=500)
            return

        if parsed.path == "/api/videos/report-telegram":
            data = self._read_json_body()
            fmode = str(data.get("filter") or "unposted")
            cfg_now = _read_auto_config()
            token = str(cfg_now.get("telegram_bot_token") or "").strip()
            cid = str(cfg_now.get("telegram_chat_id") or "").strip()
            if not token or not cid:
                self._send_json(
                    {"ok": False, "error": "Chưa cấu hình Telegram Bot Token / Chat ID."}, status=400
                )
                return
            try:
                rep = send_visual_publish_report(
                    TelegramBotClient(token),
                    cid,
                    filter_mode=fmode,
                    page=0,
                    per_page=6,
                )
                self._send_json({"ok": True, "summary": rep})
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)}, status=500)
            return

        if parsed.path == "/api/telegram/detect":
            data = self._read_json_body()
            token = str(data.get("token", "")).strip()
            try:
                info = detect_telegram_chat_id(token) or {}
                self._send_json({"ok": True, **info})
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)}, status=400)
            return

        if parsed.path == "/api/telegram/start":
            cfg = _read_auto_config()
            if not str(cfg.get("telegram_bot_token", "")).strip():
                self._send_json({"ok": False, "error": "Chưa nhập Telegram Bot Token."}, status=400)
                return
            TG_BOT.start()
            self._send_json({"ok": True, "tg_running": TG_BOT.is_running()})
            return

        if parsed.path == "/api/telegram/stop":
            self._send_json({"ok": TG_BOT.stop(), "tg_running": TG_BOT.is_running()})
            return

        if parsed.path == "/api/backgrounds/fetch-video":
            data = self._read_json_body()
            bg_video = str(data.get("bg_video", "")).strip()
            preset = str(data.get("preset", "")).strip() or "auto-black-gloves"
            hunt_prompt = str(data.get("hunt_prompt", "")).strip()
            count = max(1, min(10, int(data.get("count", 3) or 3)))
            portrait_only = bool(data.get("portrait_only", False))
            cfg_now = _read_auto_config()
            pexels_key = str(
                data.get("pexels_api_key") or cfg_now.get("pexels_api_key") or ""
            ).strip()
            pixabay_key = str(
                data.get("pixabay_api_key") or cfg_now.get("pixabay_api_key") or ""
            ).strip()
            try:
                rejected_list: List[str] = []
                if bg_video.startswith(("http://", "https://")):
                    saved = download_video_from_url(bg_video, bg_dir=BG_VIDEO_DIR)
                    saved_list = [saved] if saved and saved.is_file() else []
                elif hunt_prompt or preset.startswith("auto-") or preset.startswith("auto:"):
                    hunt_res = hunt_background_videos(
                        hunt_prompt or preset,
                        count=count,
                        bg_dir=BG_VIDEO_DIR,
                        pexels_api_key=pexels_key,
                        pixabay_api_key=pixabay_key,
                        portrait_only=portrait_only,
                    )
                    saved_list = [Path(p) for p in hunt_res.get("clips", []) if Path(p).is_file()]
                    rejected_list = list(hunt_res.get("rejected") or [])
                else:
                    saved = resolve_background_video(bg_video, preset=preset)
                    saved_list = [saved] if saved and saved.is_file() else []
                if not saved_list:
                    self._send_json(
                        {
                            "ok": False,
                            "error": "Không tìm thấy clip sạch phù hợp. Hãy thử mô tả khác hoặc dán link trực tiếp.",
                        },
                        status=400,
                    )
                    return
                self._send_json(
                    {
                        "ok": True,
                        "path": str(saved_list[0]),
                        "name": saved_list[0].name,
                        "names": [p.name for p in saved_list],
                        "count": len(saved_list),
                        "rejected": rejected_list,
                    }
                )
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)}, status=400)
            return

        self.send_error(HTTPStatus.NOT_FOUND)


def main() -> None:
    parser = argparse.ArgumentParser(description="Threads Video Maker Web GUI")
    parser.add_argument(
        "--host", default=HOST, help="Bind host (default: 127.0.0.1 or THREADS_GUI_HOST)"
    )
    parser.add_argument(
        "--port", type=int, default=PORT, help="Bind port (default: 4500 or THREADS_GUI_PORT)"
    )
    parser.add_argument(
        "--no-browser", action="store_true", help="Do not auto-open browser on startup"
    )
    cli_args, _ = parser.parse_known_args()

    cfg = load_runtime_config(AUTO_CONFIG_PATH)
    if (
        str(cfg.get("telegram_bot_token", "")).strip()
        and str(cfg.get("telegram_chat_id", "")).strip()
        and cfg.get("telegram_auto_schedule")
    ):
        TG_BOT.start()
    server = ThreadingHTTPServer((cli_args.host, cli_args.port), ThreadsGUIHandler)
    url = f"http://{cli_args.host}:{cli_args.port}"
    print(f"Threads Video Maker GUI đang chạy tại: {url}")
    if str(cfg.get("gui_password") or "").strip():
        print("🔒 Đã bật xác thực Basic Auth (gui_password).")
    print("Nhấn Ctrl+C để tắt.")
    if (
        cli_args.host in ("127.0.0.1", "localhost")
        and not cli_args.no_browser
        and os.environ.get("THREADS_NO_BROWSER", "").strip() != "1"
    ):
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nĐang tắt GUI...")
        server.shutdown()


if __name__ == "__main__":
    main()
