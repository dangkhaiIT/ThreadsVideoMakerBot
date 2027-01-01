from __future__ import annotations

import json
import os
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional

import requests

from threads.publish_tracker import extract_post_id_from_stem
from utils.console import print_step, print_substep

DEFAULT_FB_UPLOADS_FILE = Path("video_creation/data/facebook_uploads.json")
_GRAPH_API_VERSION = "v21.0"


def _graph_base() -> str:
    return f"https://graph.facebook.com/{_GRAPH_API_VERSION}"


def load_facebook_uploads_map(
    uploads_file: Path = DEFAULT_FB_UPLOADS_FILE,
) -> Dict[str, Dict[str, Any]]:
    if not uploads_file.is_file():
        return {}
    try:
        data = json.loads(uploads_file.read_text(encoding="utf-8"))
        if isinstance(data, dict) and isinstance(data.get("items"), dict):
            return data["items"]
    except Exception:
        pass
    return {}


def record_facebook_upload(
    video_path: Path,
    result: Dict[str, Any],
    uploads_file: Path = DEFAULT_FB_UPLOADS_FILE,
) -> None:
    uploads_file.parent.mkdir(parents=True, exist_ok=True)
    items = load_facebook_uploads_map(uploads_file)
    post_id = extract_post_id_from_stem(video_path.stem)
    entry = {
        **result,
        "video_name": video_path.name,
        "stem": video_path.stem,
        "post_id": post_id,
        "uploaded_at": int(time.time()),
    }
    items[post_id] = entry
    items[video_path.stem] = entry
    uploads_file.write_text(
        json.dumps({"items": items}, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def resolve_facebook_credentials(cfg: Optional[Dict[str, Any]] = None) -> tuple[str, str]:
    c = cfg or {}
    page_id = str(c.get("fb_page_id") or os.getenv("FB_PAGE_ID") or "").strip()
    token = str(c.get("fb_page_access_token") or os.getenv("FB_PAGE_ACCESS_TOKEN") or "").strip()
    return page_id, token


def has_facebook_auth(cfg: Optional[Dict[str, Any]] = None) -> bool:
    page_id, token = resolve_facebook_credentials(cfg)
    return bool(page_id and token)


def verify_facebook_page_token(page_id: str, access_token: str) -> Dict[str, Any]:
    """Verify Page ID + Page Access Token via Meta Graph API."""
    pid = str(page_id or "").strip()
    tok = str(access_token or "").strip()
    if not pid or not tok:
        raise RuntimeError("Thiếu Facebook Page ID hoặc Page Access Token.")
    resp = requests.get(
        f"{_graph_base()}/{pid}",
        params={"fields": "id,name", "access_token": tok},
        timeout=20,
    )
    data = resp.json() if resp.content else {}
    if not resp.ok or "error" in data:
        err = data.get("error", {}) if isinstance(data, dict) else {}
        msg = err.get("message") or resp.text or f"HTTP {resp.status_code}"
        raise RuntimeError(f"Lỗi kết nối Meta Graph API: {msg}")
    return {"id": str(data.get("id") or pid), "name": str(data.get("name") or pid)}


def exchange_to_permanent_page_token(
    app_id: str,
    app_secret: str,
    short_token: str,
    page_id: str = "",
) -> Dict[str, str]:
    """Exchange a short-lived User/Page token + App Secret into a never-expiring Page Access Token."""
    aid = str(app_id or "").strip()
    sec = str(app_secret or "").strip()
    tok = str(short_token or "").strip()
    if not aid or not sec or not tok:
        raise RuntimeError(
            "Cần nhập đủ Meta App ID, App Secret và Token mới lấy từ Graph API Explorer."
        )

    # Step 1: Exchange short-lived token -> 60-day long-lived user token
    ex_resp = requests.get(
        f"{_graph_base()}/oauth/access_token",
        params={
            "grant_type": "fb_exchange_token",
            "client_id": aid,
            "client_secret": sec,
            "fb_exchange_token": tok,
        },
        timeout=20,
    )
    ex_data = ex_resp.json() if ex_resp.content else {}
    if not ex_resp.ok or "error" in ex_data or not ex_data.get("access_token"):
        err = ex_data.get("error", {}) if isinstance(ex_data, dict) else {}
        raise RuntimeError(f"Đổi Long-Lived Token thất bại: {err.get('message') or ex_resp.text}")
    long_user_token = str(ex_data["access_token"])

    # Step 2: Fetch Page access_token using the long-lived user token -> Meta returns a never-expiring Page token
    acc_resp = requests.get(
        f"{_graph_base()}/me/accounts",
        params={"fields": "id,name,access_token", "access_token": long_user_token},
        timeout=20,
    )
    acc_data = acc_resp.json() if acc_resp.content else {}
    pages = acc_data.get("data") if isinstance(acc_data, dict) else None
    if not acc_resp.ok or not isinstance(pages, list) or not pages:
        # Fallback if the input token was already a Page token
        info = verify_facebook_page_token(page_id or "me", long_user_token)
        return {"page_id": info["id"], "page_name": info["name"], "access_token": long_user_token}

    chosen = None
    target_pid = str(page_id or "").strip()
    for p in pages:
        if target_pid and str(p.get("id") or "") == target_pid:
            chosen = p
            break
    if chosen is None:
        chosen = pages[0]
    perm_tok = str(chosen.get("access_token") or "").strip()
    if not perm_tok:
        raise RuntimeError(
            "Meta không trả về Page Access Token. Hãy chắc chắn bạn đã lấy User Access Token có quyền pages_show_list & pages_manage_posts."
        )
    return {
        "page_id": str(chosen.get("id") or target_pid),
        "page_name": str(chosen.get("name") or ""),
        "access_token": perm_tok,
    }


def _compute_next_fb_schedule_ts(
    schedule_hhmm: str = "11:00,20:00",
    uploads_file: Path = DEFAULT_FB_UPLOADS_FILE,
) -> int:
    """Compute next free schedule timestamp across daily slots (e.g. 11:00, 20:00; +1 day)."""
    from threads.youtube_uploader import compute_next_free_schedule_dt

    target = compute_next_free_schedule_dt(
        schedule_hhmm=schedule_hhmm,
        uploads_file=uploads_file,
    )
    return int(target.timestamp())


def upload_facebook_reel(
    video_path: Path,
    caption: str = "",
    tags: Optional[List[str]] = None,
    privacy_mode: str = "schedule",
    schedule_hhmm: str = "11:00,20:00",
    page_id: Optional[str] = None,
    access_token: Optional[str] = None,
    cfg: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Upload a vertical MP4 Reel to a Facebook Page via official Meta Graph API."""
    if not video_path.is_file():
        raise FileNotFoundError(f"Không tìm thấy file video: {video_path}")

    cfg_pid, cfg_tok = resolve_facebook_credentials(cfg)
    pid = str(page_id or cfg_pid).strip()
    tok = str(access_token or cfg_tok).strip()
    if not pid or not tok:
        raise RuntimeError(
            "Chưa cấu hình Facebook Page ID hoặc Page Access Token. Hãy nhập trong phần cài đặt Web UI (📘 Facebook Reels)."
        )

    full_caption = (caption or "").strip()
    if tags:
        clean_tags = " ".join(
            t if str(t).startswith("#") else f"#{str(t).strip()}" for t in tags if str(t).strip()
        )
        if clean_tags and clean_tags not in full_caption:
            full_caption = f"{full_caption}\n\n{clean_tags}".strip()
    full_caption = full_caption[:2200]

    mode_norm = (privacy_mode or "schedule").strip().lower()
    if mode_norm not in ("draft", "public", "schedule"):
        mode_norm = "schedule"

    print_step(f"Đang upload {video_path.name} lên Facebook Reels ({mode_norm})...")

    # Step 1: Initialize upload session
    start_resp = requests.post(
        f"{_graph_base()}/{pid}/video_reels",
        data={"upload_phase": "start", "access_token": tok},
        timeout=30,
    )
    start_data = start_resp.json() if start_resp.content else {}
    if (
        not start_resp.ok
        or "error" in start_data
        or not start_data.get("video_id")
        or not start_data.get("upload_url")
    ):
        err = start_data.get("error", {}) if isinstance(start_data, dict) else {}
        msg = str(err.get("message") or start_resp.text)
        if "expired" in msg.lower():
            raise RuntimeError(
                f"Token Facebook đã hết hạn ({msg}). Hãy lấy lại Token mới trên Graph API Explorer rồi bấm '♾️ Đổi sang Token Vĩnh Viễn' trên Web UI để không bị hết hạn nữa!"
            )
        raise RuntimeError(f"FB Reels START lỗi: {msg}")

    fb_video_id = str(start_data["video_id"])
    upload_url = str(start_data["upload_url"])
    file_size = video_path.stat().st_size
    print_substep(
        f"📤 Đã khởi tạo phiên upload FB Reels (video_id={fb_video_id}, {round(file_size / (1024*1024), 2)} MB)..."
    )

    # Step 2: Upload MP4 binary to rupload.facebook.com
    with video_path.open("rb") as fh:
        up_resp = requests.post(
            upload_url,
            headers={
                "Authorization": f"OAuth {tok}",
                "offset": "0",
                "file_size": str(file_size),
            },
            data=fh,
            timeout=300,
        )
    up_data = up_resp.json() if up_resp.content else {}
    if (
        not up_resp.ok
        or (isinstance(up_data, dict) and up_data.get("success") is False)
        or "error" in up_data
    ):
        err = up_data.get("error", {}) if isinstance(up_data, dict) else {}
        raise RuntimeError(f"FB Reels UPLOAD lỗi: {err.get('message') or up_resp.text}")

    # Step 3: Finish upload (DRAFT / PUBLISHED / SCHEDULED)
    finish_payload: Dict[str, Any] = {
        "access_token": tok,
        "video_id": fb_video_id,
        "upload_phase": "finish",
        "description": full_caption,
    }
    sched_str = ""
    publish_note = ""
    if mode_norm == "draft":
        finish_payload["video_state"] = "DRAFT"
        publish_note = "Đã lưu vào Bản nháp Reels trên Meta Business Suite."
    elif mode_norm == "schedule":
        sched_ts = _compute_next_fb_schedule_ts(schedule_hhmm)
        finish_payload["video_state"] = "SCHEDULED"
        finish_payload["scheduled_publish_time"] = str(sched_ts)
        sched_str = datetime.fromtimestamp(sched_ts).strftime("%Y-%m-%d %H:%M")
        publish_note = f"Đã hẹn giờ đăng lúc {sched_str}."
    else:
        finish_payload["video_state"] = "PUBLISHED"
        publish_note = "Đã đăng công khai lên Facebook Reels."

    fin_resp = requests.post(
        f"{_graph_base()}/{pid}/video_reels",
        data=finish_payload,
        timeout=60,
    )
    fin_data = fin_resp.json() if fin_resp.content else {}
    if (
        not fin_resp.ok
        or "error" in fin_data
        or (isinstance(fin_data, dict) and fin_data.get("success") is False)
    ):
        err = fin_data.get("error", {}) if isinstance(fin_data, dict) else {}
        raise RuntimeError(f"FB Reels FINISH lỗi: {err.get('message') or fin_resp.text}")

    studio_url = f"https://business.facebook.com/latest/reels_composer?asset_id={pid}"
    if mode_norm == "schedule":
        studio_url = f"https://business.facebook.com/latest/content_calendar?asset_id={pid}"
    elif mode_norm == "public":
        studio_url = f"https://www.facebook.com/reel/{fb_video_id}"

    result = {
        "ok": True,
        "video_id": fb_video_id,
        "page_id": pid,
        "privacy_mode": mode_norm,
        "publish_at": sched_str,
        "caption": full_caption,
        "studio_url": studio_url,
        "note": publish_note,
    }
    record_facebook_upload(video_path, result)
    print_substep(
        f"✅ Đã đẩy {video_path.name} lên Facebook Reels ({mode_norm})!", style="bold green"
    )
    return result
