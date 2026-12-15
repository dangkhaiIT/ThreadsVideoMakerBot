from __future__ import annotations

import asyncio
import os
import random
import socket
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

VIETNAMESE_VOICES = [
    "vi-VN-HoaiMyNeural",
    "vi-VN-NamMinhNeural",
]


def _get_configured_edge_voice() -> str | None:
    try:
        from utils import settings

        if isinstance(settings.config, dict):
            return settings.config.get("settings", {}).get("tts", {}).get("edge_tts_voice")
    except Exception:
        pass
    return None


class EdgeTTS:
    """Text-to-speech provider powered by Microsoft Edge Neural Voices (supports Vietnamese)."""

    def __init__(self, voice: str | None = None, speed: float = 1.0):
        self.max_chars = 5000
        self.voices = list(VIETNAMESE_VOICES)
        self.default_voice = voice or _get_configured_edge_voice() or "vi-VN-HoaiMyNeural"
        pct = max(-50, min(100, int(round((float(speed) - 1.0) * 100))))
        self.rate = f"{pct:+d}%"

    def randomvoice(self) -> str:
        """Select a random voice from the Vietnamese Edge TTS voice list."""
        return random.choice(self.voices)

    def run(self, text: str, filepath: str, random_voice: bool = False) -> None:
        """Synthesize `text` into an MP3 file at `filepath`."""
        try:
            import aiohttp
            import edge_tts
        except ImportError as exc:
            raise ImportError(
                "edge-tts is not installed. Run: pip install edge-tts"
            ) from exc

        voice = self.randomvoice() if random_voice else self.default_voice
        out_path = Path(filepath)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = out_path.with_suffix(".tmp.mp3")

        async def _synthesize() -> None:
            # Force IPv4 on macOS to avoid 15-60s IPv6 DNS/TCP hangs to speech.platform.bing.com.
            connector = aiohttp.TCPConnector(family=socket.AF_INET)
            try:
                communicate = edge_tts.Communicate(
                    text=text,
                    voice=voice,
                    rate=self.rate,
                    connector=connector,
                    connect_timeout=8,
                    receive_timeout=25,
                )
                await communicate.save(str(tmp_path))
            finally:
                await connector.close()

        last_exc: Exception | None = None
        for attempt in range(5):
            try:
                tmp_path.unlink(missing_ok=True)
                try:
                    asyncio.get_running_loop()
                    with ThreadPoolExecutor(max_workers=1) as pool:
                        pool.submit(lambda: asyncio.run(_synthesize())).result()
                except RuntimeError:
                    asyncio.run(_synthesize())
                if not tmp_path.is_file() or tmp_path.stat().st_size == 0:
                    raise RuntimeError("EdgeTTS produced empty audio output")
                os.replace(tmp_path, out_path)
                return
            except Exception as exc:
                last_exc = exc
                tmp_path.unlink(missing_ok=True)
                if attempt < 4:
                    time.sleep(0.6 * (attempt + 1))

        if last_exc is not None:
            raise last_exc
