"""Buffer GraphQL API client for 1-click multi-platform scheduling (non-tech friendly)."""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from typing import Any, Dict, List, Optional

BUFFER_GRAPHQL_URL = "https://api.buffer.com/graphql"


def resolve_buffer_api_key(cfg: Optional[Dict[str, Any]] = None) -> str:
    env_key = os.environ.get("BUFFER_API_KEY", "").strip()
    if env_key:
        return env_key
    if cfg:
        return str(cfg.get("buffer_api_key") or "").strip()
    return ""


def _buffer_graphql(
    query: str,
    api_key: str,
    variables: Optional[Dict[str, Any]] = None,
    timeout: int = 20,
) -> Dict[str, Any]:
    if not api_key:
        raise ValueError(
            "Chưa cấu hình BUFFER_API_KEY (tạo tại https://publish.buffer.com/settings/api)."
        )
    payload = json.dumps({"query": query, "variables": variables or {}}).encode("utf-8")
    req = urllib.request.Request(
        BUFFER_GRAPHQL_URL,
        data=payload,
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": "Toolmmo-Hub-Agent/1.0",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="ignore")[:240]
        raise RuntimeError(f"Buffer API HTTP {exc.code}: {detail}") from exc
    if body.get("errors"):
        msg = "; ".join(str(e.get("message") or e) for e in body["errors"][:3])
        raise RuntimeError(f"Buffer API error: {msg}")
    return dict(body.get("data") or {})


def list_buffer_channels(api_key: str) -> List[Dict[str, Any]]:
    """Return connected Buffer channels (TikTok, YouTube, Facebook, Threads, etc.)."""
    query = """
    query GetChannels {
      account {
        organizations {
          id
          name
          channels {
            id
            name
            service
            displayName
          }
        }
      }
    }
    """
    data = _buffer_graphql(query, api_key=api_key)
    out: List[Dict[str, Any]] = []
    orgs = ((data.get("account") or {}).get("organizations")) or []
    for org in orgs:
        for ch in org.get("channels") or []:
            out.append(
                {
                    "id": ch.get("id", ""),
                    "name": ch.get("displayName") or ch.get("name") or "",
                    "service": str(ch.get("service") or "").lower(),
                    "organization_id": org.get("id", ""),
                }
            )
    return out


def create_buffer_video_post(
    api_key: str,
    channel_id: str,
    text: str,
    video_url: str,
    due_at_iso: Optional[str] = None,
    mode: str = "addToQueue",
) -> Dict[str, Any]:
    """Schedule or queue a video post on a Buffer channel using a public MP4 URL."""
    clean_url = (video_url or "").strip()
    if not clean_url.startswith(("http://", "https://")):
        raise ValueError("Buffer API yêu cầu video_url công khai (http/https).")
    mutation = """
    mutation CreatePost($input: CreatePostInput!) {
      createPost(input: $input) {
        __typename
        ... on PostActionSuccess {
          post {
            id
            status
            dueAt
          }
        }
        ... on MutationError {
          message
        }
      }
    }
    """
    post_input: Dict[str, Any] = {
        "channelId": channel_id,
        "text": (text or "").strip(),
        "schedulingType": "automatic",
        "mode": mode,
        "assets": {
            "videos": [{"url": clean_url}],
        },
    }
    if due_at_iso:
        post_input["mode"] = "customScheduled"
        post_input["dueAt"] = due_at_iso
    data = _buffer_graphql(mutation, api_key=api_key, variables={"input": post_input})
    res = dict(data.get("createPost") or {})
    if res.get("__typename") == "MutationError":
        raise RuntimeError(str(res.get("message") or "Buffer từ chối tạo bài."))
    return res.get("post") or res


def format_buffer_status_telegram(cfg: Optional[Dict[str, Any]] = None) -> str:
    """Check Buffer connection status and list connected channels."""
    key = resolve_buffer_api_key(cfg)
    if not key:
        return (
            "📤 <b>Buffer API (Đăng đa kênh 1 chạm)</b>\n"
            "• Trạng thái: ⏳ <b>Chưa cấu hình BUFFER_API_KEY</b>\n"
            "• Cách bật (2 phút):\n"
            "  1. Kết nối TikTok / YouTube / FB Page trên app <b>Buffer</b> (Free 3 kênh).\n"
            "  2. Copy API Key tại <code>https://publish.buffer.com/settings/api</code>.\n"
            "  3. Dán biến <code>BUFFER_API_KEY</code> vào Railway Variables.\n"
            "  4. Gửi lại <code>/buffer</code> để xem danh sách kênh!"
        )
    try:
        channels = list_buffer_channels(key)
    except Exception as exc:
        return f"📤 <b>Buffer API</b>\n• ❌ Lỗi kết nối: <code>{str(exc)[:180]}</code>"
    if not channels:
        return (
            "📤 <b>Buffer API</b>\n• Đã kết nối nhưng chưa thấy kênh mạng xã hội nào trong Buffer."
        )
    lines = ["📤 <b>Buffer API — Đã kết nối!</b>"]
    for ch in channels:
        lines.append(f"• <b>{ch['service'].upper()}</b>: {ch['name']} (<code>{ch['id']}</code>)")
    lines.append(
        "\n<i>Gửi <code>/bufferpost &lt;channel_id&gt; | &lt;link_mp4_cong_khai&gt; | &lt;caption&gt;</code> để đẩy bài ngay!</i>"
    )
    return "\n".join(lines)
