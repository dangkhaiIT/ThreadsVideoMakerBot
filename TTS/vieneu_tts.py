from __future__ import annotations

import shutil
import subprocess
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

CLONE_AUDIO_EXTS = {".wav", ".mp3", ".m4a", ".ogg", ".flac"}
CLONE_SEARCH_DIRS = [Path("assets/voice_clones")]

BUILTIN_VIENEU_VOICES: List[Tuple[str, str]] = [
    ("Mỹ Duyên", "Mỹ Duyên (Nữ Bắc đọc truyện)"),
    ("Trúc Ly", "Trúc Ly (Nữ Bắc tự nhiên)"),
    ("Xuân Tiên", "Xuân Tiên (Nữ Bắc tin tức)"),
    ("Mai Anh", "Mai Anh (Nữ Bắc rõ ràng)"),
    ("Ái Hân", "Ái Hân (Nữ Nam tin tức)"),
    ("Anh Khôi", "Anh Khôi (Nam Bắc kể chuyện)"),
    ("Minh Quân", "Minh Quân (Nam Bắc tự nhiên)"),
    ("Đức Trí", "Đức Trí (Nam Bắc đọc truyện)"),
    ("Hữu Quân", "Hữu Quân (Nam Bắc tin tức)"),
    ("Mạnh Dũng", "Mạnh Dũng (Nam Bắc tự nhiên)"),
    ("Adam", "Adam (Nam miền Nam)"),
]

_CLONE_FRIENDLY_LABELS: Dict[str, str] = {
    "nho-ngot-ngao": "Nhỏ Ngọt Ngào (Clone VieNeu)",
    "vitkechuyen": "Vịt Kể Chuyện (Clone giọng tâm sự TikTok)",
    "thanh-khue": "Thanh Khuê (Clone VieNeu - nhanh sắc nét)",
}

_ENGINE_LOCK = threading.Lock()
_CACHED_ENGINE: Any = None
_CACHED_MODE: Optional[str] = None


def _get_vieneu_engine(mode: str = "v3nano") -> Any:
    """Load and cache the torch-free ONNX VieNeu-TTS engine once per process."""
    global _CACHED_ENGINE, _CACHED_MODE
    with _ENGINE_LOCK:
        if _CACHED_ENGINE is not None and _CACHED_MODE == mode:
            return _CACHED_ENGINE
        from vieneu import Vieneu

        _CACHED_ENGINE = Vieneu(mode=mode)
        _CACHED_MODE = mode
        return _CACHED_ENGINE


def discover_clone_voices() -> Dict[str, Path]:
    """Discover custom reference audio files in assets/voice_clones/ for zero-shot voice cloning."""
    found: Dict[str, Path] = {}
    for folder in CLONE_SEARCH_DIRS:
        if not folder.is_dir():
            continue
        for audio_file in sorted(folder.iterdir()):
            if audio_file.is_file() and audio_file.suffix.lower() in CLONE_AUDIO_EXTS:
                found.setdefault(audio_file.stem, audio_file.resolve())
    return found


def list_vieneu_voices() -> List[Tuple[str, str]]:
    """Return `[(voice_id, label), ...]` combining auto topic routing, cloned voice samples, and presets."""
    options: List[Tuple[str, str]] = [
        ("auto", "✨ Tự động theo chủ đề & ngôn ngữ (Vịt Kể Chuyện / Nhỏ Ngọt Ngào / Hoài Mỹ)"),
    ]
    clones = discover_clone_voices()
    for stem in sorted(clones.keys()):
        label = _CLONE_FRIENDLY_LABELS.get(stem, f"{stem} (Clone giọng mẫu)")
        options.append((f"clone:{stem}", f"🎙️ {label}"))
    options.extend(BUILTIN_VIENEU_VOICES)
    return options


def _resolve_clone_reference(voice: str) -> Optional[Tuple[Path, Optional[str]]]:
    """Resolve `clone:<name>` or an explicit audio path into `(ref_audio_path, optional_ref_text)`."""
    raw = (voice or "").strip()
    if not raw:
        return None
    ref_path: Optional[Path] = None
    if raw.startswith("clone:"):
        stem = raw[6:].strip()
        clones = discover_clone_voices()
        if stem in clones:
            ref_path = clones[stem]
        else:
            for k, v in clones.items():
                if k.lower() == stem.lower():
                    ref_path = v
                    break
        if ref_path is None:
            raise FileNotFoundError(
                f"Không tìm thấy mẫu giọng clone '{stem}' trong assets/voice_clones/."
            )
    else:
        p = Path(raw)
        if p.is_file() and p.suffix.lower() in CLONE_AUDIO_EXTS:
            ref_path = p.resolve()

    if ref_path is None:
        return None

    txt_sidecar = ref_path.with_suffix(".txt")
    ref_text = txt_sidecar.read_text(encoding="utf-8").strip() if txt_sidecar.is_file() else None
    return ref_path, (ref_text or None)


def _atempo_filter(speed: float) -> Optional[str]:
    """Build an FFmpeg atempo filter chain supporting arbitrary speeds accurately."""
    spd = max(0.5, min(2.0, float(speed or 1.0)))
    if abs(spd - 1.0) < 0.01:
        return None
    return f"atempo={spd:.3f}"


class VieNeuTTS:
    """Offline Vietnamese neural TTS + Zero-Shot Voice Cloning powered by pnnbao97/VieNeu-TTS."""

    def __init__(
        self,
        voice: str = "clone:nho-ngot-ngao",
        speed: float = 1.0,
        mode: str = "v3nano",
    ) -> None:
        self.max_chars = 5000
        self.voice = (voice or "").strip() or "clone:nho-ngot-ngao"
        self.speed = float(speed or 1.0)
        self.mode = mode or "v3nano"

    def run(self, text: str, filepath: str, random_voice: bool = False) -> None:
        clean_text = (text or "").strip()
        if not clean_text:
            raise ValueError("Empty text passed to VieNeuTTS.")

        engine = _get_vieneu_engine(mode=self.mode)
        clone_ref = _resolve_clone_reference(self.voice)
        if clone_ref is not None:
            ref_audio, ref_text = clone_ref
            if ref_text:
                wav = engine.infer(text=clean_text, ref_audio=str(ref_audio), ref_text=ref_text)
            else:
                wav = engine.infer(text=clean_text, ref_audio=str(ref_audio))
        else:
            chosen = self.voice
            if chosen.startswith("clone:"):
                chosen = "Mỹ Duyên"
            wav = engine.infer(text=clean_text, voice=chosen)

        out_path = Path(filepath)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        raw_wav = out_path.with_suffix(".vieneu_raw.wav")
        engine.save(wav, str(raw_wav))

        ffmpeg_bin = shutil.which("ffmpeg")
        if not ffmpeg_bin:
            if out_path.suffix.lower() == ".wav":
                raw_wav.replace(out_path)
                return
            raise RuntimeError("ffmpeg not found in PATH.")

        try:
            cmd = [ffmpeg_bin, "-y", "-i", str(raw_wav)]
            atempo = _atempo_filter(self.speed)
            if atempo:
                cmd.extend(["-filter:a", atempo])
            if out_path.suffix.lower() == ".mp3":
                cmd.extend(["-c:a", "libmp3lame", "-b:a", "192k"])
            cmd.append(str(out_path))
            res = subprocess.run(cmd, capture_output=True, text=True)
            if res.returncode != 0:
                raise RuntimeError(f"FFmpeg audio encode failed: {res.stderr}")
        finally:
            raw_wav.unlink(missing_ok=True)
