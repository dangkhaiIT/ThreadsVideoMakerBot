from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Optional

import requests

FPT_TTS_ENDPOINT = "https://api.fpt.ai/hmi/tts/v5"

FPT_VOICES = [
    ("banmai", "Ban Mai (Nữ Miền Bắc - khuyên dùng)"),
    ("thuminh", "Thu Minh (Nữ Miền Bắc)"),
    ("leminh", "Lê Minh (Nam Miền Bắc)"),
    ("lannhi", "Lan Nhi (Nữ Miền Nam)"),
    ("linhsan", "Linh San (Nữ Miền Nam)"),
    ("myan", "Mỹ An (Nữ Miền Trung)"),
    ("giahuy", "Gia Huy (Nam Miền Trung)"),
]


def _resolve_fpt_api_key(explicit_key: Optional[str] = None) -> str:
    if explicit_key and explicit_key.strip():
        return explicit_key.strip()
    env_key = os.environ.get("FPT_API_KEY", "").strip()
    if env_key:
        return env_key
    auto_cfg = Path("threads_auto.json")
    if auto_cfg.exists():
        try:
            data = json.loads(auto_cfg.read_text(encoding="utf-8"))
            cfg_key = str(data.get("fpt_api_key", "")).strip()
            if cfg_key:
                return cfg_key
        except Exception:
            pass
    try:
        from utils import settings

        if isinstance(settings.config, dict):
            toml_key = str(
                settings.config.get("settings", {}).get("tts", {}).get("fpt_api_key", "")
            ).strip()
            if toml_key:
                return toml_key
    except Exception:
        pass
    raise ValueError(
        "Chưa có FPT.AI API Key! Hãy lấy key miễn phí tại https://console.fpt.ai/ rồi dán vào giao diện hoặc truyền --fpt-api-key."
    )


def _speed_to_fpt_header(speed: float) -> str:
    """Convert multiplier (e.g. 1.0, 1.08) or direct [-3..3] into FPT speed header string."""
    if speed <= 0:
        # Already in negative [-3..0] FPT range
        return str(max(-3, int(round(speed))))
    if speed < 0.75:
        return "-2"
    if speed < 0.92:
        return "-1"
    if speed <= 1.12:
        return "0"
    if speed <= 1.28:
        return "1"
    return "2"


class FPTTTS:
    """Vietnamese Neural TTS provider using FPT.AI v5 API (100k free chars/month)."""

    def __init__(
        self,
        voice: str = "banmai",
        api_key: Optional[str] = None,
        speed: float = 1.0,
    ):
        self.max_chars = 5000
        self.voice = (voice or "banmai").strip().lower()
        self.api_key = api_key
        self.speed_header = _speed_to_fpt_header(speed)

    def run(self, text: str, filepath: str, random_voice: bool = False) -> None:
        key = _resolve_fpt_api_key(self.api_key)
        clean_text = text.strip()
        if len(clean_text) < 3:
            clean_text = f"{clean_text}..."

        headers = {
            "api_key": key,
            "voice": self.voice,
            "speed": self.speed_header,
            "format": "mp3",
            "Cache-Control": "no-cache",
        }
        resp = requests.post(
            FPT_TTS_ENDPOINT,
            headers=headers,
            data=clean_text.encode("utf-8"),
            timeout=30,
        )
        if resp.status_code != 200:
            raise RuntimeError(f"FPT.AI HTTP {resp.status_code}: {resp.text[:200]}")

        payload = resp.json()
        if payload.get("error") not in (0, "0", None) and payload.get("success") != "true":
            raise RuntimeError(f"FPT.AI API error: {payload}")

        async_url = payload.get("async") or payload.get("message")
        if not isinstance(async_url, str) or not async_url.startswith("http"):
            raise RuntimeError(f"FPT.AI did not return audio URL: {payload}")

        out_path = Path(filepath)
        out_path.parent.mkdir(parents=True, exist_ok=True)

        # FPT.AI renders asynchronously; poll the returned URL until MP3 is ready
        for _ in range(30):
            time.sleep(1.5)
            audio_resp = requests.get(async_url, timeout=30)
            if audio_resp.status_code == 200 and len(audio_resp.content) > 512:
                out_path.write_bytes(audio_resp.content)
                return

        raise RuntimeError(f"Timed out waiting for FPT.AI audio at: {async_url}")
