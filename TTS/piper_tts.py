from __future__ import annotations

import shutil
import subprocess
from pathlib import Path
from typing import Dict, List, Optional

VOICE_SEARCH_DIRS = [
    Path("assets/voices"),
    Path.home() / "video_voiceover_maker" / "app" / "assets" / "voice",
]

PIPER_BIN_CANDIDATES = [
    Path.home() / "video_voiceover_maker" / ".venv" / "bin" / "piper",
]


def discover_piper_voices() -> Dict[str, Path]:
    """Return a sorted `{voice_name: onnx_path}` map of available local Piper ONNX models."""
    found: Dict[str, Path] = {}
    for folder in VOICE_SEARCH_DIRS:
        try:
            if not folder.is_dir():
                continue
            for onnx_file in sorted(folder.glob("*.onnx")):
                if onnx_file.is_file():
                    found.setdefault(onnx_file.stem, onnx_file.resolve())
        except OSError:
            continue
    return found


def resolve_piper_model(voice_or_path: str) -> Path:
    """Resolve a voice name (e.g. 'ngochuyen') or .onnx path to an existing ONNX model file."""
    candidate = Path(voice_or_path)
    if candidate.is_file() and candidate.suffix.lower() == ".onnx":
        return candidate.resolve()

    voices = discover_piper_voices()
    key_lower = voice_or_path.strip().lower().removesuffix(".onnx")
    for name, path in voices.items():
        if name.lower() == key_lower:
            return path
    for name, path in voices.items():
        if key_lower in name.lower():
            return path

    raise FileNotFoundError(
        f"Piper ONNX voice {voice_or_path!r} not found. Available: {', '.join(voices) or 'none'}"
    )


def _find_piper_bin() -> Optional[str]:
    which_piper = shutil.which("piper")
    if which_piper:
        return which_piper
    for cand in PIPER_BIN_CANDIDATES:
        try:
            if cand.is_file():
                return str(cand)
        except OSError:
            continue
    return None


class PiperTTS:
    """Offline Vietnamese neural TTS powered by Piper ONNX voice models."""

    def __init__(self, voice: str = "ngochuyen", speed: float = 1.0):
        self.max_chars = 5000
        self.voice = voice or "ngochuyen"
        clamped_speed = max(0.5, min(2.0, float(speed or 1.0)))
        self.length_scale = 1.0 / clamped_speed

    def run(self, text: str, filepath: str, random_voice: bool = False) -> None:
        model_path = resolve_piper_model(self.voice)
        out_path = Path(filepath)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        wav_path = out_path.with_suffix(".wav") if out_path.suffix.lower() != ".wav" else out_path

        used_python_api = False
        if abs(self.length_scale - 1.0) < 1e-3:
            try:
                import wave

                from piper import PiperVoice  # type: ignore

                pv = PiperVoice.load(str(model_path), config_path=f"{model_path}.json")
                with wave.open(str(wav_path), "wb") as wf:
                    pv.synthesize_wav(text, wf)
                used_python_api = True
            except ImportError:
                pass

        if not used_python_api:
            piper_bin = _find_piper_bin()
            if not piper_bin:
                raise RuntimeError(
                    "Neither 'piper-tts' Python package nor 'piper' binary was found."
                )
            cmd = [
                piper_bin,
                "--model",
                str(model_path),
                "--output_file",
                str(wav_path),
            ]
            if self.length_scale != 1.0:
                cmd.extend(["--length_scale", f"{self.length_scale:.2f}"])
            subprocess.run(cmd, input=text, text=True, capture_output=True, check=True)

        if wav_path != out_path:
            ffmpeg_bin = shutil.which("ffmpeg")
            if not ffmpeg_bin:
                raise RuntimeError("ffmpeg not found in PATH to encode Piper WAV to MP3.")
            subprocess.run(
                [
                    ffmpeg_bin,
                    "-y",
                    "-i",
                    str(wav_path),
                    "-c:a",
                    "libmp3lame",
                    "-b:a",
                    "192k",
                    str(out_path),
                ],
                capture_output=True,
                check=True,
            )
            wav_path.unlink(missing_ok=True)
