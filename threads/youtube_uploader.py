"""YouTube Data API v3 OAuth2 & Resumable Upload helper (zero extra dependencies)."""

from __future__ import annotations

import html
import json
import os
import re
import threading
import time
import urllib.parse
import webbrowser
from datetime import datetime, timedelta
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import requests
from cryptography.fernet import Fernet

DEFAULT_YT_CLIENT_FILE = Path("video_creation/data/youtube_client_secret.json")
DEFAULT_YT_TOKEN_FILE = Path("video_creation/data/youtube_token.json")
DEFAULT_YT_UPLOADS_FILE = Path("video_creation/data/youtube_uploads.json")

_ENCRYPTED_FIELD = "encrypted"

_GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
_GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
_YT_CHANNELS_URL = "https://www.googleapis.com/youtube/v3/channels"
_YT_VIDEOS_URL = "https://www.googleapis.com/youtube/v3/videos"
_YT_UPLOAD_URL = "https://www.googleapis.com/upload/youtube/v3/videos"
_YT_THUMBNAIL_URL = "https://www.googleapis.com/upload/youtube/v3/thumbnails/set"

_YT_SCOPES = " ".join(
    [
        "https://www.googleapis.com/auth/youtube.upload",
        "https://www.googleapis.com/auth/youtube.readonly",
        "https://www.googleapis.com/auth/youtube.force-ssl",
    ]
)

_UPLOAD_CHUNK_BYTES = (
    8 * 1024 * 1024
)  # 8 MiB (multiple of 256 KiB required by Google resumable upload)


def _fernet(path: Path) -> Fernet:
    """Cipher for the saved OAuth files: YOUTUBE_TOKEN_KEY, else a key file beside `path`."""
    env_value = os.environ.get("YOUTUBE_TOKEN_KEY", "").strip()
    if env_value:
        return Fernet(env_value.encode("ascii"))
    key_file = path.with_name("youtube.key")
    try:
        fd = os.open(key_file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        pass
    else:
        with os.fdopen(fd, "wb") as handle:
            handle.write(Fernet.generate_key())
    return Fernet(key_file.read_bytes().strip())


def _load_json(path: Path) -> Dict[str, Any]:
    env_map = {
        DEFAULT_YT_CLIENT_FILE: "YOUTUBE_CLIENT_SECRET_JSON",
        DEFAULT_YT_TOKEN_FILE: "YOUTUBE_TOKEN_JSON",
    }
    env_key = env_map.get(path)
    if env_key and os.environ.get(env_key, "").strip():
        try:
            obj = json.loads(os.environ[env_key])
            if isinstance(obj, dict):
                return obj
        except Exception:
            pass
    if not path.is_file():
        return {}
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
        # Files written by hand or seeded from env are plain JSON and still load.
        if isinstance(obj, dict) and _ENCRYPTED_FIELD in obj:
            token = str(obj[_ENCRYPTED_FIELD]).encode("ascii")
            obj = json.loads(_fernet(path).decrypt(token))
        return obj if isinstance(obj, dict) else {}
    except Exception:
        return {}


def _save_json(path: Path, data: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    # These files hold OAuth secrets and tokens: readable by the owner only.
    path.touch(mode=0o600, exist_ok=True)
    path.chmod(0o600)
    plain = json.dumps(data, ensure_ascii=False).encode("utf-8")
    sealed = _fernet(path).encrypt(plain).decode("ascii")
    path.write_text(json.dumps({_ENCRYPTED_FIELD: sealed}), encoding="utf-8")


def parse_youtube_client_config(raw: str | Dict[str, Any]) -> Tuple[str, str, List[str]]:
    """Extract `(client_id, client_secret, redirect_uris)` from Google Cloud OAuth JSON."""
    obj = json.loads(raw) if isinstance(raw, str) else raw
    if not isinstance(obj, dict):
        raise ValueError("Dữ liệu Google OAuth JSON không hợp lệ.")
    inner = obj.get("installed") or obj.get("web") or obj
    if not isinstance(inner, dict):
        raise ValueError("Thiếu trường 'installed' hoặc 'web' trong client_secret JSON.")
    client_id = str(inner.get("client_id") or "").strip()
    client_secret = str(inner.get("client_secret") or "").strip()
    redirect_uris = [str(u).strip() for u in (inner.get("redirect_uris") or []) if str(u).strip()]
    if not client_id or not client_secret:
        raise ValueError("Thiếu client_id hoặc client_secret trong cấu hình Google OAuth.")
    return client_id, client_secret, redirect_uris


def save_youtube_client_secret(
    raw_json_or_id: str,
    client_secret: str = "",
    client_file: Path = DEFAULT_YT_CLIENT_FILE,
) -> Dict[str, Any]:
    """Persist Google OAuth Desktop client credentials from either raw JSON or client_id + secret."""
    text = (raw_json_or_id or "").strip()
    if text.startswith("{"):
        cid, csec, ruris = parse_youtube_client_config(text)
    else:
        cid = text
        csec = (client_secret or "").strip()
        ruris = ["http://127.0.0.1"]
        if not cid or not csec:
            raise ValueError(
                "Vui lòng dán file JSON từ Google Cloud hoặc nhập đủ Client ID và Client Secret."
            )
    payload = {
        "installed": {
            "client_id": cid,
            "client_secret": csec,
            "auth_uri": _GOOGLE_AUTH_URL,
            "token_uri": _GOOGLE_TOKEN_URL,
            "redirect_uris": ruris or ["http://127.0.0.1"],
        }
    }
    _save_json(client_file, payload)
    return {"client_id": cid, "saved_to": str(client_file)}


def load_youtube_client_config(
    client_file: Path = DEFAULT_YT_CLIENT_FILE,
    cfg: Optional[Dict[str, Any]] = None,
) -> Tuple[str, str]:
    """Resolve `(client_id, client_secret)` from client_file or config fallback."""
    if client_file.is_file():
        cid, csec, _ = parse_youtube_client_config(client_file.read_text(encoding="utf-8"))
        return cid, csec
    if isinstance(cfg, dict):
        cid = str(cfg.get("youtube_client_id") or "").strip()
        csec = str(cfg.get("youtube_client_secret") or "").strip()
        if cid and csec:
            return cid, csec
    raise FileNotFoundError(
        "Chưa cấu hình Google OAuth Client Secret (video_creation/data/youtube_client_secret.json)."
    )


def has_youtube_client_secret(
    client_file: Path = DEFAULT_YT_CLIENT_FILE,
    cfg: Optional[Dict[str, Any]] = None,
) -> bool:
    try:
        cid, csec = load_youtube_client_config(client_file=client_file, cfg=cfg)
        return bool(cid and csec)
    except Exception:
        return False


def has_youtube_auth(token_file: Path = DEFAULT_YT_TOKEN_FILE) -> bool:
    tok = _load_json(token_file)
    return bool(tok.get("refresh_token") or tok.get("access_token"))


def get_youtube_auth_status(
    client_file: Path = DEFAULT_YT_CLIENT_FILE,
    token_file: Path = DEFAULT_YT_TOKEN_FILE,
    cfg: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    tok = _load_json(token_file)
    return {
        "has_client_secret": has_youtube_client_secret(client_file=client_file, cfg=cfg),
        "authenticated": bool(tok.get("refresh_token") or tok.get("access_token")),
        "channel_title": str(tok.get("channel_title") or ""),
        "channel_id": str(tok.get("channel_id") or ""),
        "channel_handle": str(tok.get("channel_handle") or ""),
    }


def _fetch_channel_info(access_token: str) -> Dict[str, str]:
    resp = requests.get(
        _YT_CHANNELS_URL,
        params={"part": "snippet", "mine": "true"},
        headers={"Authorization": f"Bearer {access_token}"},
        timeout=20,
    )
    if not resp.ok:
        return {}
    items = (resp.json() or {}).get("items") or []
    if not items:
        return {}
    first = items[0]
    snip = first.get("snippet") or {}
    return {
        "channel_id": str(first.get("id") or ""),
        "channel_title": str(snip.get("title") or ""),
        "channel_handle": str(snip.get("customUrl") or ""),
    }


def _refresh_access_token(
    tok: Dict[str, Any],
    client_file: Path = DEFAULT_YT_CLIENT_FILE,
    token_file: Path = DEFAULT_YT_TOKEN_FILE,
    cfg: Optional[Dict[str, Any]] = None,
) -> str:
    access_token = str(tok.get("access_token") or "")
    expires_at = float(tok.get("expires_at") or 0)
    if access_token and expires_at - 90 > time.time():
        return access_token

    refresh_token = str(tok.get("refresh_token") or "").strip()
    if not refresh_token:
        raise RuntimeError(
            "Token YouTube đã hết hạn và không có refresh_token; vui lòng kết nối lại Google."
        )

    cid = str(tok.get("client_id") or "").strip()
    csec = str(tok.get("client_secret") or "").strip()
    if not cid or not csec:
        cid, csec = load_youtube_client_config(client_file=client_file, cfg=cfg)

    resp = requests.post(
        _GOOGLE_TOKEN_URL,
        data={
            "client_id": cid,
            "client_secret": csec,
            "refresh_token": refresh_token,
            "grant_type": "refresh_token",
        },
        timeout=25,
    )
    data = resp.json() if resp.content else {}
    if not resp.ok or not data.get("access_token"):
        err = data.get("error_description") or data.get("error") or resp.text[:200]
        raise RuntimeError(f"Làm mới token YouTube thất bại: {err}")

    tok["access_token"] = data["access_token"]
    tok["expires_at"] = time.time() + int(data.get("expires_in") or 3600)
    if not tok.get("channel_title"):
        tok.update(_fetch_channel_info(tok["access_token"]))
    _save_json(token_file, tok)
    return str(tok["access_token"])


def get_valid_access_token(
    client_file: Path = DEFAULT_YT_CLIENT_FILE,
    token_file: Path = DEFAULT_YT_TOKEN_FILE,
    cfg: Optional[Dict[str, Any]] = None,
) -> str:
    tok = _load_json(token_file)
    if not tok:
        raise RuntimeError("Chưa đăng nhập YouTube OAuth. Hãy kết nối tài khoản Google trước.")
    return _refresh_access_token(tok, client_file=client_file, token_file=token_file, cfg=cfg)


def authenticate_youtube_oauth(
    client_file: Path = DEFAULT_YT_CLIENT_FILE,
    token_file: Path = DEFAULT_YT_TOKEN_FILE,
    cfg: Optional[Dict[str, Any]] = None,
    timeout_seconds: int = 180,
    open_browser: bool = True,
) -> Dict[str, Any]:
    """Run local Desktop OAuth2 consent flow in browser and store refresh_token + channel info."""
    cid, csec = load_youtube_client_config(client_file=client_file, cfg=cfg)
    auth_result: Dict[str, str] = {"code": "", "error": ""}
    done_evt = threading.Event()

    class _CallbackHandler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            return

        def do_GET(self) -> None:
            parsed = urllib.parse.urlparse(self.path)
            qs = urllib.parse.parse_qs(parsed.query)
            if not qs.get("code") and not qs.get("error"):
                # Ignore browser background requests such as /favicon.ico.
                self.send_response(HTTPStatus.NO_CONTENT)
                self.end_headers()
                return
            if qs.get("code"):
                auth_result["code"] = qs["code"][0]
                msg = (
                    "<h2>✅ Kết nối YouTube thành công!</h2>"
                    "<p>Bạn có thể đóng tab trình duyệt này và quay lại tool.</p>"
                )
            else:
                auth_result["error"] = (qs.get("error") or ["cancelled"])[0]
                msg = f"<h2>❌ Không kết nối được YouTube</h2><p>{html.escape(auth_result['error'])}</p>"
            body = f"<html><meta charset='utf-8'><body style='font-family:sans-serif;padding:32px'>{msg}</body></html>".encode(
                "utf-8"
            )
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            done_evt.set()

    server = HTTPServer(("127.0.0.1", 0), _CallbackHandler)
    port = server.server_address[1]
    redirect_uri = f"http://127.0.0.1:{port}/"

    auth_url = f"{_GOOGLE_AUTH_URL}?" + urllib.parse.urlencode(
        {
            "client_id": cid,
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "scope": _YT_SCOPES,
            "access_type": "offline",
            "prompt": "consent select_account",
        }
    )

    srv_thread = threading.Thread(target=server.serve_forever, daemon=True)
    srv_thread.start()
    try:
        if open_browser:
            webbrowser.open(auth_url)
        if not done_evt.wait(timeout=timeout_seconds):
            raise TimeoutError("Hết thời gian chờ đăng nhập Google OAuth (180s).")
    finally:
        server.shutdown()
        server.server_close()

    if auth_result["error"] or not auth_result["code"]:
        raise RuntimeError(f"Google OAuth bị huỷ hoặc lỗi: {auth_result['error'] or 'no code'}")

    resp = requests.post(
        _GOOGLE_TOKEN_URL,
        data={
            "code": auth_result["code"],
            "client_id": cid,
            "client_secret": csec,
            "redirect_uri": redirect_uri,
            "grant_type": "authorization_code",
        },
        timeout=25,
    )
    tok_data = resp.json() if resp.content else {}
    if not resp.ok or not tok_data.get("access_token"):
        err = tok_data.get("error_description") or tok_data.get("error") or resp.text[:200]
        raise RuntimeError(f"Đổi OAuth code lấy token thất bại: {err}")

    access_token = str(tok_data["access_token"])
    saved_tok: Dict[str, Any] = {
        "client_id": cid,
        "client_secret": csec,
        "access_token": access_token,
        "refresh_token": str(tok_data.get("refresh_token") or ""),
        "expires_at": time.time() + int(tok_data.get("expires_in") or 3600),
        "scope": str(tok_data.get("scope") or _YT_SCOPES),
    }
    saved_tok.update(_fetch_channel_info(access_token))
    _save_json(token_file, saved_tok)
    return {
        "authenticated": True,
        "channel_title": saved_tok.get("channel_title", ""),
        "channel_id": saved_tok.get("channel_id", ""),
        "channel_handle": saved_tok.get("channel_handle", ""),
    }


def build_youtube_auth_url(
    redirect_uri: str = "http://localhost",
    client_file: Path = DEFAULT_YT_CLIENT_FILE,
) -> Dict[str, str]:
    """Build a Google OAuth2 authorization URL for headless/remote VPS users."""
    cid, _ = load_youtube_client_config(client_file)
    auth_url = f"{_GOOGLE_AUTH_URL}?" + urllib.parse.urlencode(
        {
            "client_id": cid,
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "scope": _YT_SCOPES,
            "access_type": "offline",
            "prompt": "consent select_account",
        }
    )
    return {"auth_url": auth_url, "redirect_uri": redirect_uri}


def exchange_youtube_auth_code(
    code_or_url: str,
    redirect_uri: str = "http://localhost",
    client_file: Path = DEFAULT_YT_CLIENT_FILE,
    token_file: Path = DEFAULT_YT_TOKEN_FILE,
) -> Dict[str, Any]:
    """Exchange a pasted OAuth code or full redirect URL for a persisted YouTube token."""
    raw = str(code_or_url or "").strip()
    if not raw:
        raise ValueError("Thiếu mã OAuth code hoặc URL redirect.")
    code = raw
    if raw.startswith("http://") or raw.startswith("https://") or "code=" in raw:
        parsed = urllib.parse.urlparse(raw if "://" in raw else f"http://localhost/?{raw}")
        qs = urllib.parse.parse_qs(parsed.query)
        code = str((qs.get("code") or [""])[0]).strip()
    if not code:
        raise ValueError("Không tìm thấy tham số ?code= trong URL bạn dán.")

    cid, csec = load_youtube_client_config(client_file)
    resp = requests.post(
        _GOOGLE_TOKEN_URL,
        data={
            "code": code,
            "client_id": cid,
            "client_secret": csec,
            "redirect_uri": redirect_uri,
            "grant_type": "authorization_code",
        },
        timeout=25,
    )
    tok_data = resp.json() if resp.content else {}
    if not resp.ok or not tok_data.get("access_token"):
        err = tok_data.get("error_description") or tok_data.get("error") or resp.text[:200]
        raise RuntimeError(f"Đổi OAuth code lấy token thất bại: {err}")

    access_token = str(tok_data["access_token"])
    saved_tok: Dict[str, Any] = {
        "client_id": cid,
        "client_secret": csec,
        "access_token": access_token,
        "refresh_token": str(tok_data.get("refresh_token") or ""),
        "expires_at": time.time() + int(tok_data.get("expires_in") or 3600),
        "scope": str(tok_data.get("scope") or _YT_SCOPES),
    }
    saved_tok.update(_fetch_channel_info(access_token))
    _save_json(token_file, saved_tok)
    return {
        "authenticated": True,
        "channel_title": saved_tok.get("channel_title", ""),
        "channel_id": saved_tok.get("channel_id", ""),
        "channel_handle": saved_tok.get("channel_handle", ""),
    }


def _parse_schedule_slots(schedule_hhmm: str = "11:00,20:00") -> List[tuple[int, int]]:
    slots: List[tuple[int, int]] = []
    for part in str(schedule_hhmm or "11:00,20:00").split(","):
        p = part.strip()
        if not p or ":" not in p:
            continue
        try:
            hh_s, mm_s = p.split(":", 1)
            hh = max(0, min(23, int(hh_s)))
            mm = max(0, min(59, int(mm_s)))
            if (hh, mm) not in slots:
                slots.append((hh, mm))
        except Exception:
            continue
    if not slots:
        slots = [(11, 0), (20, 0)]
    return sorted(slots)


def compute_next_free_schedule_dt(
    schedule_hhmm: str = "11:00,20:00",
    uploads_file: Path = DEFAULT_YT_UPLOADS_FILE,
    now: Optional[datetime] = None,
) -> datetime:
    """Pick the next free schedule slot (e.g. 11:00, 20:00; +1 day when full) not yet taken."""
    slots = _parse_schedule_slots(schedule_hhmm)
    local_now = now or datetime.now().astimezone()
    tz = local_now.tzinfo

    uploads_data = _load_json(uploads_file)
    taken_slots: set[str] = set()
    for rec in (uploads_data.get("items") or {}).values():
        if not isinstance(rec, dict):
            continue
        pub_at = str(rec.get("publish_at") or "").strip()
        if len(pub_at) >= 16:
            # Normalize "YYYY-MM-DDTHH:MM..." or "YYYY-MM-DD HH:MM" -> "YYYY-MM-DD HH:MM"
            taken_slots.add(f"{pub_at[:10]} {pub_at[11:16]}")

    base_today = local_now.replace(hour=0, minute=0, second=0, microsecond=0)
    chosen = None
    for day_offset in range(90):
        day_dt = base_today + timedelta(days=day_offset)
        for hour, minute in slots:
            candidate = day_dt.replace(hour=hour, minute=minute, second=0, microsecond=0)
            if candidate <= local_now + timedelta(minutes=15):
                continue
            slot_key = candidate.strftime("%Y-%m-%d %H:%M")
            if slot_key not in taken_slots:
                chosen = candidate
                break
        if chosen is not None:
            break

    if chosen is None:
        chosen = base_today + timedelta(days=1, hours=slots[0][0], minutes=slots[0][1])
    if tz is None:
        chosen = chosen.astimezone()
    return chosen


def compute_next_schedule_iso(
    schedule_hhmm: str = "11:00,20:00",
    uploads_file: Path = DEFAULT_YT_UPLOADS_FILE,
    now: Optional[datetime] = None,
) -> str:
    """Compute the next free schedule slot ISO-8601 timestamp (local tz) not yet scheduled."""
    return compute_next_free_schedule_dt(
        schedule_hhmm=schedule_hhmm,
        uploads_file=uploads_file,
        now=now,
    ).isoformat(timespec="seconds")


def _clean_youtube_tags(raw_tags: Optional[List[str]]) -> List[str]:
    cleaned: List[str] = []
    seen: set[str] = set()
    for tag in raw_tags or ["shorts", "threads", "tamsu"]:
        t = re.sub(r"^#+", "", str(tag or "").strip())
        if not t or len(t) > 35:
            continue
        key = t.lower()
        if key not in seen:
            seen.add(key)
            cleaned.append(t)
    if "shorts" not in seen:
        cleaned.insert(0, "shorts")
    return cleaned[:12]


def _perform_resumable_upload(
    mp4_path: Path,
    access_token: str,
    metadata: Dict[str, Any],
) -> Dict[str, Any]:
    """Execute YouTube Data API v3 resumable video upload."""
    file_size = mp4_path.stat().st_size
    if file_size <= 0:
        raise RuntimeError("File video rỗng (0 bytes), không thể upload lên YouTube.")
    init_resp = requests.post(
        _YT_UPLOAD_URL,
        params={"uploadType": "resumable", "part": "snippet,status"},
        headers={
            "Authorization": f"Bearer {access_token}",
            "Content-Type": "application/json; charset=UTF-8",
            "X-Upload-Content-Length": str(file_size),
            "X-Upload-Content-Type": "video/mp4",
        },
        data=json.dumps(metadata, ensure_ascii=False).encode("utf-8"),
        timeout=30,
    )
    if not init_resp.ok:
        raise RuntimeError(
            f"YouTube init upload HTTP {init_resp.status_code}: {init_resp.text[:350]}"
        )

    upload_url = init_resp.headers.get("Location")
    if not upload_url:
        raise RuntimeError("YouTube API không trả về Location upload URL.")

    # Single-shot PUT (no Content-Range header) for Shorts/files <= 64 MiB avoids Google 400 parse errors.
    if file_size <= 64 * 1024 * 1024:
        with mp4_path.open("rb") as fh:
            final_resp = requests.put(
                upload_url,
                headers={
                    "Content-Length": str(file_size),
                    "Content-Type": "video/mp4",
                },
                data=fh,
                timeout=300,
            )
        if final_resp.status_code in (200, 201):
            return final_resp.json()
        raise RuntimeError(f"YouTube upload HTTP {final_resp.status_code}: {final_resp.text[:300]}")

    with mp4_path.open("rb") as fh:
        offset = 0
        final_resp: Optional[requests.Response] = None
        while offset < file_size:
            fh.seek(offset)
            chunk = fh.read(_UPLOAD_CHUNK_BYTES)
            if not chunk:
                break
            end = offset + len(chunk) - 1
            put_resp = requests.put(
                upload_url,
                headers={
                    "Content-Length": str(len(chunk)),
                    "Content-Range": f"bytes {offset}-{end}/{file_size}",
                    "Content-Type": "video/mp4",
                },
                data=chunk,
                timeout=120,
            )
            if put_resp.status_code in (200, 201):
                final_resp = put_resp
                break
            if put_resp.status_code == 308:
                range_hdr = put_resp.headers.get("Range", "")
                m = re.search(r"bytes=\d+-(\d+)", range_hdr)
                offset = int(m.group(1)) + 1 if m else end + 1
                continue
            raise RuntimeError(
                f"YouTube upload chunk HTTP {put_resp.status_code}: {put_resp.text[:300]}"
            )

    if final_resp is None or not final_resp.ok:
        raise RuntimeError("Upload video lên YouTube không hoàn tất.")
    return final_resp.json()


def resolve_video_thumbnail(
    mp4_path: Path,
    thumb_path: Optional[Path] = None,
) -> Optional[Path]:
    """Locate the matching thumbnail image (`*_thumb.jpg/png`) for a rendered video."""
    if thumb_path is not None:
        candidate = Path(thumb_path)
        if candidate.is_file():
            return candidate
    mp4 = Path(mp4_path)
    for ext in (".jpg", ".jpeg", ".png"):
        cand = mp4.with_name(f"{mp4.stem}_thumb{ext}")
        if cand.is_file():
            return cand
    return None


def _wait_for_video_processing(
    video_id: str,
    access_token: str,
    max_wait_seconds: float = 90.0,
    poll_interval: float = 4.0,
) -> str:
    """Poll YouTube Data API until `processingDetails.processingStatus` reaches `succeeded`."""
    deadline = time.monotonic() + max(0.0, float(max_wait_seconds))
    last_status = "processing"
    while True:
        try:
            resp = requests.get(
                _YT_VIDEOS_URL,
                params={"part": "processingDetails", "id": video_id},
                headers={"Authorization": f"Bearer {access_token}"},
                timeout=15,
            )
            if resp.ok:
                items = (resp.json() or {}).get("items") or []
                if items:
                    proc = items[0].get("processingDetails") or {}
                    status = str(proc.get("processingStatus") or "").strip().lower()
                    if status:
                        last_status = status
                    if status in ("succeeded", "failed", "terminated"):
                        return status
        except Exception:
            pass
        if time.monotonic() >= deadline:
            return "timeout" if last_status == "processing" else last_status
        time.sleep(min(poll_interval, max(0.5, deadline - time.monotonic())))


def _prepare_thumbnail_payload(
    thumb_path: Path, max_bytes: int = 2 * 1024 * 1024
) -> Tuple[bytes, str]:
    """Read thumbnail bytes and compress JPEG via Pillow only if exceeding YouTube's 2 MiB limit."""
    suffix = thumb_path.suffix.lower()
    mime_type = "image/png" if suffix == ".png" else "image/jpeg"
    data = thumb_path.read_bytes()
    if len(data) <= max_bytes:
        return data, mime_type
    try:
        from io import BytesIO

        from PIL import Image

        with Image.open(thumb_path) as im:
            rgb = im.convert("RGB")
            for quality in (88, 78, 68, 55):
                buf = BytesIO()
                rgb.save(buf, format="JPEG", quality=quality, optimize=True)
                raw = buf.getvalue()
                if len(raw) <= max_bytes:
                    return raw, "image/jpeg"
    except Exception:
        pass
    raise ValueError(
        f"Ảnh thumbnail vượt quá giới hạn 2MB của YouTube ({len(data) / (1024 * 1024):.2f}MB)."
    )


def upload_youtube_thumbnail(
    video_id: str,
    thumb_path: Path,
    access_token: Optional[str] = None,
    wait_processing: bool = True,
    max_wait_seconds: float = 90.0,
    client_file: Path = DEFAULT_YT_CLIENT_FILE,
    token_file: Path = DEFAULT_YT_TOKEN_FILE,
    cfg: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Upload a custom thumbnail image via `thumbnails.set` after video processing completes."""
    vid = str(video_id or "").strip()
    thumb = Path(thumb_path)
    if not vid:
        return {"ok": False, "note": "Thiếu video_id để gắn thumbnail."}
    if not thumb.is_file():
        return {"ok": False, "note": f"Không tìm thấy ảnh thumbnail: {thumb.name}"}

    token = access_token or get_valid_access_token(
        client_file=client_file, token_file=token_file, cfg=cfg
    )
    proc_status = "skipped"
    if wait_processing:
        proc_status = _wait_for_video_processing(vid, token, max_wait_seconds=max_wait_seconds)
        if proc_status in ("failed", "terminated"):
            return {
                "ok": False,
                "processing_status": proc_status,
                "note": f"YouTube xử lý video chưa thành công ({proc_status}), bỏ qua gắn thumbnail.",
            }

    payload, mime_type = _prepare_thumbnail_payload(thumb)
    resp = requests.post(
        _YT_THUMBNAIL_URL,
        params={"videoId": vid, "uploadType": "media"},
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": mime_type,
            "Content-Length": str(len(payload)),
        },
        data=payload,
        timeout=45,
    )
    if resp.ok:
        body = resp.json() if resp.content else {}
        return {
            "ok": True,
            "processing_status": proc_status,
            "thumb_file": thumb.name,
            "items": body.get("items") or [],
        }

    err_msg = ""
    try:
        err_json = resp.json() or {}
        err_obj = err_json.get("error") or {}
        err_msg = str(err_obj.get("message") or resp.text[:220])
    except Exception:
        err_msg = resp.text[:220]

    low = err_msg.lower()
    if resp.status_code == 403 and (
        "thumbnail" in low or "forbidden" in low or "permission" in low or "verify" in low
    ):
        note = (
            "Video đã lên thành công nhưng API chưa gắn được thumbnail "
            "(kênh YouTube cần xác minh SĐT 'Tính năng trung cấp' trong Studio)."
        )
    else:
        note = (
            f"Video đã lên thành công nhưng gắn thumbnail lỗi (HTTP {resp.status_code}): {err_msg}"
        )
    return {
        "ok": False,
        "status_code": resp.status_code,
        "processing_status": proc_status,
        "note": note,
    }


def upload_video_to_youtube(
    mp4_path: Path,
    title: str,
    description: str = "",
    tags: Optional[List[str]] = None,
    privacy_mode: str = "schedule",
    schedule_hhmm: str = "20:00",
    thumb_path: Optional[Path] = None,
    upload_thumbnail: bool = True,
    wait_thumbnail_processing: bool = True,
    client_file: Path = DEFAULT_YT_CLIENT_FILE,
    token_file: Path = DEFAULT_YT_TOKEN_FILE,
    uploads_file: Path = DEFAULT_YT_UPLOADS_FILE,
    cfg: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Upload an MP4 file to the authenticated YouTube channel with title/description, optional publishAt & thumbnail."""
    mp4 = Path(mp4_path)
    if not mp4.is_file():
        raise FileNotFoundError(f"Không tìm thấy file video để upload: {mp4}")

    access_token = get_valid_access_token(client_file=client_file, token_file=token_file, cfg=cfg)
    safe_title = re.sub(r"\s+", " ", (title or mp4.stem).strip())[:98] or mp4.stem
    if "#shorts" not in safe_title.lower() and len(safe_title) <= 90:
        safe_title = f"{safe_title} #shorts"

    clean_tags = _clean_youtube_tags(tags)
    want_schedule = (privacy_mode or "schedule").strip().lower() == "schedule"
    target_publish_at = (
        compute_next_schedule_iso(schedule_hhmm=schedule_hhmm, uploads_file=uploads_file)
        if want_schedule
        else ""
    )

    status_block: Dict[str, Any] = {
        "privacyStatus": "private",
        "selfDeclaredMadeForKids": False,
    }
    if target_publish_at:
        status_block["publishAt"] = target_publish_at

    metadata: Dict[str, Any] = {
        "snippet": {
            "title": safe_title,
            "description": (description or safe_title)[:4800],
            "tags": clean_tags,
            "categoryId": "22",
            "defaultLanguage": "vi",
            "defaultAudioLanguage": "vi",
        },
        "status": status_block,
    }

    fallback_reason = ""
    try:
        yt_res = _perform_resumable_upload(mp4, access_token=access_token, metadata=metadata)
    except RuntimeError as exc:
        err_lower = str(exc).lower()
        if target_publish_at and (
            "publishat" in err_lower
            or "forbidden" in err_lower
            or "403" in err_lower
            or "invalid" in err_lower
            or "private" in err_lower
        ):
            # Fallback cleanly to plain private when unverified Google API project rejects publishAt
            fallback_reason = "App Google Cloud chưa kiểm duyệt nên API lưu ở Riêng tư chờ bạn bấm Lên lịch trong Studio."
            metadata["status"] = {
                "privacyStatus": "private",
                "selfDeclaredMadeForKids": False,
            }
            target_publish_at = ""
            yt_res = _perform_resumable_upload(mp4, access_token=access_token, metadata=metadata)
        else:
            raise

    video_id = str(yt_res.get("id") or "")
    res_status = yt_res.get("status") or {}
    actual_privacy = str(res_status.get("privacyStatus") or "private")
    actual_publish_at = str(res_status.get("publishAt") or target_publish_at or "")

    thumb_uploaded = False
    thumb_file_name = ""
    thumb_note = ""
    if upload_thumbnail and video_id:
        resolved_thumb = resolve_video_thumbnail(mp4, thumb_path=thumb_path)
        if resolved_thumb:
            try:
                t_res = upload_youtube_thumbnail(
                    video_id=video_id,
                    thumb_path=resolved_thumb,
                    access_token=access_token,
                    wait_processing=wait_thumbnail_processing,
                    client_file=client_file,
                    token_file=token_file,
                    cfg=cfg,
                )
                thumb_uploaded = bool(t_res.get("ok"))
                thumb_file_name = resolved_thumb.name if thumb_uploaded else ""
                thumb_note = str(t_res.get("note") or "")
            except Exception as exc:
                thumb_note = f"Video đã lên nhưng gắn thumbnail lỗi: {exc}"

    combined_note = " ".join(p for p in (fallback_reason, thumb_note) if p).strip()

    uploads_data = _load_json(uploads_file)
    items_map = uploads_data.setdefault("items", {})
    record = {
        "video_id": video_id,
        "file_name": mp4.name,
        "title": safe_title,
        "privacy_status": actual_privacy,
        "publish_at": actual_publish_at,
        "thumbnail_uploaded": thumb_uploaded,
        "thumbnail_file": thumb_file_name,
        "studio_url": f"https://studio.youtube.com/video/{video_id}/edit" if video_id else "",
        "watch_url": f"https://www.youtube.com/shorts/{video_id}" if video_id else "",
        "uploaded_at": int(time.time()),
        "note": combined_note,
    }
    from threads.publish_tracker import extract_post_id_from_stem

    post_id = extract_post_id_from_stem(mp4.stem)
    items_map[post_id] = record
    _save_json(uploads_file, uploads_data)
    return record
