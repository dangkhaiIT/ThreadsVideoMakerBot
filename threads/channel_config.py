"""Centralized runtime configuration and channel branding helpers for multi-user / server deployments."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Dict, Optional

ROOT_DIR = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG_PATH = Path(os.environ.get("THREADS_CONFIG_PATH", str(ROOT_DIR / "threads_auto.json")))

_ENV_OVERRIDES = {
    "telegram_bot_token": "TELEGRAM_BOT_TOKEN",
    "telegram_chat_id": "TELEGRAM_CHAT_ID",
    "ai_spellcheck_api_key": "GEMINI_API_KEY",
    "reddit_client_id": "REDDIT_CLIENT_ID",
    "reddit_client_secret": "REDDIT_CLIENT_SECRET",
    "reddit_user_agent": "REDDIT_USER_AGENT",
    "tiktok_handle": "THREADS_TIKTOK_HANDLE",
    "youtube_handle": "THREADS_YOUTUBE_HANDLE",
    "brand_name": "THREADS_BRAND_NAME",
    "outro_signature": "THREADS_OUTRO_SIGNATURE",
    "gui_password": "THREADS_GUI_PASSWORD",
}


def load_runtime_config(config_path: Optional[Path] = None) -> Dict[str, Any]:
    """Load config from threads_auto.json and apply environment variable overrides."""
    path = config_path or DEFAULT_CONFIG_PATH
    data: Dict[str, Any] = {}
    if path.exists():
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                data = loaded
        except Exception:
            data = {}

    for cfg_key, env_key in _ENV_OVERRIDES.items():
        val = os.environ.get(env_key, "").strip()
        if val:
            data[cfg_key] = val

    return data


def get_channel_branding(cfg: Optional[Dict[str, Any]] = None) -> Dict[str, str]:
    """Return customizable channel handles, brand name, and outro signature."""
    resolved = cfg if cfg is not None else load_runtime_config()
    tiktok_handle = str(resolved.get("tiktok_handle") or "@tiemnhameo.rcm").strip()
    if tiktok_handle and not tiktok_handle.startswith("@"):
        tiktok_handle = f"@{tiktok_handle}"
    youtube_handle = str(resolved.get("youtube_handle") or "@nhameochill").strip()
    if youtube_handle and not youtube_handle.startswith("@"):
        youtube_handle = f"@{youtube_handle}"
    brand_name = str(resolved.get("brand_name") or "Mèo").strip()
    outro_signature = str(
        resolved.get("outro_signature") or f"Comment chia sẻ cùng {brand_name} nha 🐾"
    ).strip()
    tiktok_tag = "#" + tiktok_handle.lstrip("@").split(".")[0] if tiktok_handle else "#chiasethat"
    return {
        "tiktok_handle": tiktok_handle,
        "youtube_handle": youtube_handle,
        "brand_name": brand_name,
        "outro_signature": outro_signature,
        "tiktok_tag": tiktok_tag,
    }


def mask_secret(value: Any) -> str:
    """Mask sensitive tokens while keeping last 4 characters for verification."""
    text = str(value or "").strip()
    if not text:
        return ""
    if len(text) <= 8:
        return "*" * len(text)
    return f"{text[:3]}***{text[-4:]}"
