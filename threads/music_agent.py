"""Music Curator & Audio Editor Agent for ThreadsVideoMakerBot.

Capabilities:
1. Analyze post mood / topic_hint / custom prompt -> pick MusicPlan
   (e.g. 'sad_piano', 'lofi_chill', 'dramatic_ambient', 'acoustic_warm').
2. Locate cached local audio or research & download clean instrumental tracks via yt-dlp.
3. Master background music with FFmpeg:
   - Skip quiet intro using silencedetect
   - Apply mood-tailored EQ (carving vocal clarity range)
   - EBU R128 loudness normalization (consistent level across tracks)
   - Sidechain auto-ducking synced to the narrator voice track
   - Smooth Fade In & Fade Out
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Union

from utils.vi_text import is_vietnamese_text

DEFAULT_BG_AUDIO_DIR = Path("assets/backgrounds/audio")

# Audio tracks/presets known to trigger YouTube Content ID blocks (still allowed on TikTok).
YOUTUBE_BLOCKED_AUDIO_KEYWORDS: Tuple[str, ...] = (
    "sad-piano",
    "sad_piano",
    "mattia cupelli",
    "mattia_cupelli",
    "story-chill",
    "story_chill",
    "khamphathreads",
)


def is_youtube_safe_audio(audio_or_preset: Union[str, Path, None]) -> bool:
    """Return False if the preset/path matches a known YouTube-copyright-blocked track."""
    if audio_or_preset is None:
        return True
    raw = str(audio_or_preset).strip().lower()
    if not raw:
        return True
    return not any(kw in raw for kw in YOUTUBE_BLOCKED_AUDIO_KEYWORDS)


def is_youtube_target(channel: str = "", cfg: Optional[Dict[str, Any]] = None) -> bool:
    """Return True when the rendered video may be uploaded to YouTube (TikTok stays unrestricted)."""
    ch = (channel or "").strip().lower()
    if ch == "tiktok":
        return False
    if ch == "youtube":
        return True
    if isinstance(cfg, dict) and bool(cfg.get("youtube_auto_upload", False)):
        return True
    return False


DEEP_TOPIC_WORDS_RE = re.compile(
    r"(?i)(?:\b(?:tâm sự|chữa lành|cô đơn|buồn|khóc|nước mắt|áp lực|mệt mỏi|tủi thân|"
    r"gia đình|bố mẹ|mẹ ơi|thuê trọ|tiền trọ|layoff|thất nghiệp|nhảy việc|deal lương|"
    r"tiết kiệm|chia tay|từng tiếc|kỷ niệm|hối hận|nhật ký|trầm cảm|đêm khuya|một mình|"
    r"chông chênh|bấp bênh|trưởng thành|tâm linh|ngưỡng cửa|công sở|công ty|đồng nghiệp|sếp|"
    r"tài chính|nợ nần|góc nhìn)\b|overthinking)"
)
LIGHT_TOPIC_WORDS_RE = re.compile(
    r"(?i)(?:\b(?:góc thắc mắc|hỏi thật|hỏi nhẹ|xin vía|cứu tui|các bảnh|hài|haha|"
    r"cute|đáng yêu|dễ thương|crush|first date|tỏ tình|người yêu|nữ chính|nam chính|"
    r"ngôn tình|troll|lầy|flex|kiếp nạn|cười xỉu|ảo thật|red flag|mắc ỉa|chúng mày|vãi|"
    r"rcm|recommend|xin link|gắn link|mua ở đâu|son dưỡng|áo thun|đồ gia dụng|review)\b|"
    r"mấy mom|mấy bà|=+\)+|:\)+|\b(?:ny|nữ9|nam9|vl|vkl|vchg)\b)"
)
COMMON_EN_TERMS_RE = re.compile(r"\b[a-zA-Z]{4,}\b")

_SKIP_AUDIO_TITLE_RE = re.compile(
    r"(?i)\b(?:lyrics|karaoke|tutorial|lesson|how to|react|review|podcast|1 hour|2 hours|3 hours|10 hours)\b"
)


@dataclass(frozen=True)
class MusicPlan:
    mood: str
    label: str
    preset_key: str
    reason: str
    eq_filter: str
    fade_in: float
    fade_out: float
    min_skip_sec: float
    duck_threshold: float
    duck_ratio: float
    search_queries: Tuple[str, ...]


MUSIC_PROFILES: Dict[str, MusicPlan] = {
    "sad_piano": MusicPlan(
        mood="sad_piano",
        label="🎹 Piano buồn sâu lắng",
        preset_key="sad-piano",
        reason="Chủ đề Tâm sự / Chữa lành / Đời sống -> chọn nhạc piano buồn",
        eq_filter="highpass=f=55,equalizer=f=1800:width_type=h:width=1600:g=-2.8,lowpass=f=7500,aecho=0.8:0.86:40:0.14",
        fade_in=1.4,
        fade_out=2.2,
        min_skip_sec=14.0,
        duck_threshold=0.045,
        duck_ratio=1.8,
        search_queries=(
            "sad emotional piano instrumental no copyright chill",
            "melancholic soft piano background music no talking",
        ),
    ),
    "lofi_chill": MusicPlan(
        mood="lofi_chill",
        label="🎧 Lofi chill nhẹ nhàng",
        preset_key="lofi",
        reason="Chủ đề Hài nhẹ / Tình yêu / Gen Z -> chọn nhạc lofi chill",
        eq_filter="highpass=f=45,equalizer=f=2200:width_type=h:width=1400:g=-2.5,lowpass=f=7800",
        fade_in=1.0,
        fade_out=1.8,
        min_skip_sec=10.0,
        duck_threshold=0.045,
        duck_ratio=1.8,
        search_queries=(
            "lofi chill beats no copyright background music",
            "aesthetic coffee lofi hip hop instrumental no talking",
        ),
    ),
    "story_chill": MusicPlan(
        mood="story_chill",
        label="🌿 Nhạc kể chuyện thư giãn",
        preset_key="story-chill",
        reason="Video kể chuyện dài -> chọn nhạc nền chill thư giãn, dễ nghe lâu",
        eq_filter="highpass=f=45,equalizer=f=2000:width_type=h:width=1500:g=-2.6,lowpass=f=7600",
        fade_in=1.2,
        fade_out=2.0,
        min_skip_sec=12.0,
        duck_threshold=0.042,
        duck_ratio=1.9,
        search_queries=(
            "mellow vibes chill ambient instrumental no copyright background music",
            "relaxing storytelling background music soft lofi acoustic no talking",
        ),
    ),
    "dramatic_ambient": MusicPlan(
        mood="dramatic_ambient",
        label="🎻 Nhạc nền drama / kịch tính",
        preset_key="dramatic-ambient",
        reason="Chủ đề Drama căng / Tâm linh / Bí ẩn -> chọn nhạc nền kịch tính",
        eq_filter="highpass=f=50,equalizer=f=1600:width_type=h:width=1500:g=-3.0,lowpass=f=8200",
        fade_in=1.2,
        fade_out=2.0,
        min_skip_sec=12.0,
        duck_threshold=0.045,
        duck_ratio=2.0,
        search_queries=(
            "dark suspense ambient piano background music no copyright",
            "dramatic emotional strings piano instrumental no copyright",
        ),
    ),
    "acoustic_warm": MusicPlan(
        mood="acoustic_warm",
        label="🎸 Acoustic / Guitar ấm áp",
        preset_key="acoustic-warm",
        reason="Chủ đề Chữa lành nhẹ / Kỷ niệm / Bình yên -> chọn nhạc acoustic ấm",
        eq_filter="highpass=f=60,equalizer=f=2000:width_type=h:width=1500:g=-2.5,lowpass=f=8000",
        fade_in=1.2,
        fade_out=2.0,
        min_skip_sec=10.0,
        duck_threshold=0.045,
        duck_ratio=1.8,
        search_queries=(
            "warm acoustic guitar fingerstyle background music no copyright",
            "peaceful guitar chill instrumental no talking",
        ),
    ),
}

_PROMPT_MOOD_RULES: Tuple[Tuple[str, re.Pattern[str]], ...] = (
    (
        "dramatic_ambient",
        re.compile(
            r"(?i)(?:drama|căng|kịch tính|hồi hộp|bóc phốt|kinh dị|tâm linh|ma quái|suspense|dark)"
        ),
    ),
    (
        "acoustic_warm",
        re.compile(r"(?i)(?:guitar|acoustic|mộc|du lịch|bình yên|sáng sớm|nhẹ nhàng ấm)"),
    ),
    (
        "sad_piano",
        re.compile(
            r"(?i)(?:piano|buồn|suy|tâm sự|chữa lành|cô đơn|khóc|thất tình|mưa đêm|deep|sad)"
        ),
    ),
    (
        "lofi_chill",
        re.compile(
            r"(?i)(?:lofi|chill|vui|hài|gen z|tình yêu|crush|ngôn tình|cafe|study|cute|affiliate|săn đồ|review|mua sắm|mỹ phẩm|thời trang|gia dụng|mấy mom|rcm|xin link)"
        ),
    ),
)


def classify_threads_mood(
    threads_obj: Dict[str, Any],
    topic_hint: str = "",
) -> Tuple[str, str]:
    """Classify post into `(mood_key, detail)` -> mood_key in {'non_vi', 'mixed_en', 'light', 'deep'}."""
    title = str(threads_obj.get("thread_title") or "")
    comments_txt = " ".join(
        str(c.get("comment_body") or "") for c in threads_obj.get("comments", [])
    )
    full_text = f"{title}\n{comments_txt}".strip()

    if full_text and not is_vietnamese_text(full_text):
        return "non_vi", "Ngôn ngữ bài viết không phải tiếng Việt"

    ascii_words = [w for w in COMMON_EN_TERMS_RE.findall(full_text) if w.isascii()]
    all_words = re.findall(r"[a-zA-ZÀ-ỹ0-9]+", full_text)
    if len(ascii_words) >= 5 and all_words and (len(ascii_words) / len(all_words)) >= 0.25:
        return "mixed_en", "Bài tiếng Việt xen nhiều tiếng Anh"

    hint = (topic_hint or str(threads_obj.get("topic") or "")).strip().lower()
    deep_score = len(DEEP_TOPIC_WORDS_RE.findall(title)) * 2 + len(
        DEEP_TOPIC_WORDS_RE.findall(comments_txt)
    )
    light_score = len(LIGHT_TOPIC_WORDS_RE.findall(title)) * 2 + len(
        LIGHT_TOPIC_WORDS_RE.findall(comments_txt)
    )

    if hint in ("tam_su", "cong_so", "tai_chinh", "goc_nhin"):
        deep_score += 2
    elif hint in ("tinh_yeu", "gen_z", "affiliate"):
        light_score += 2

    if light_score > deep_score:
        return "light", "Chủ đề Hài nhẹ / Tình yêu / Gen Z"
    if deep_score > 0:
        return "deep", "Chủ đề Tâm sự / Chữa lành / Đời sống"
    return "deep", "Bài tiếng Việt tổng hợp"


def analyze_music_brief(
    threads_obj: Optional[Dict[str, Any]] = None,
    topic_hint: str = "",
    music_prompt: str = "",
    youtube_safe: bool = False,
) -> MusicPlan:
    """Choose the best MusicPlan from an explicit user prompt or Threads post content."""
    prompt_clean = (music_prompt or "").strip()
    if prompt_clean:
        for mood_key, pat in _PROMPT_MOOD_RULES:
            if pat.search(prompt_clean):
                effective_mood = (
                    "lofi_chill" if (youtube_safe and mood_key == "sad_piano") else mood_key
                )
                base = MUSIC_PROFILES[effective_mood]
                return MusicPlan(
                    mood=base.mood,
                    label=base.label,
                    preset_key=base.preset_key,
                    reason=f"Theo yêu cầu '{prompt_clean}' -> {base.label}",
                    eq_filter=base.eq_filter,
                    fade_in=base.fade_in,
                    fade_out=base.fade_out,
                    min_skip_sec=base.min_skip_sec,
                    duck_threshold=base.duck_threshold,
                    duck_ratio=base.duck_ratio,
                    search_queries=(f"{prompt_clean} instrumental no copyright background music",)
                    + base.search_queries,
                )
        # Custom unknown prompt -> still build a custom lofi/ambient search plan
        base = MUSIC_PROFILES["lofi_chill"]
        return MusicPlan(
            mood="lofi_chill",
            label=f"🎵 Nhạc theo chủ đề: {prompt_clean}",
            preset_key="lofi",
            reason=f"Theo yêu cầu '{prompt_clean}' -> tự tìm nhạc nền khớp mood",
            eq_filter=base.eq_filter,
            fade_in=1.1,
            fade_out=2.0,
            min_skip_sec=10.0,
            duck_threshold=0.026,
            duck_ratio=4.2,
            search_queries=(f"{prompt_clean} instrumental background music no copyright",),
        )

    mood_key, detail = classify_threads_mood(threads_obj or {}, topic_hint=topic_hint)
    if mood_key == "deep" and not youtube_safe:
        base = MUSIC_PROFILES["sad_piano"]
        return MusicPlan(**{**base.__dict__, "reason": f"{detail} -> tự chọn nhạc piano buồn"})
    base = MUSIC_PROFILES["lofi_chill"]
    reason_suffix = (
        "tránh nhạc bản quyền YouTube -> chọn lofi"
        if (mood_key == "deep" and youtube_safe)
        else "tự chọn nhạc lofi chill"
    )
    return MusicPlan(**{**base.__dict__, "reason": f"{detail} -> {reason_suffix}"})


def _probe_audio_duration(audio_path: Path) -> float:
    ffprobe_bin = shutil.which("ffprobe")
    if not ffprobe_bin:
        return 0.0
    res = subprocess.run(
        [
            ffprobe_bin,
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            str(audio_path),
        ],
        capture_output=True,
        text=True,
    )
    try:
        return max(0.0, float((res.stdout or "0").strip()))
    except ValueError:
        return 0.0


def find_non_silent_offset(
    audio_path: Path,
    target_duration: float,
    min_skip_sec: float = 10.0,
) -> float:
    """Jump past quiet intro using FFmpeg silencedetect while leaving room for target_duration."""
    total_dur = _probe_audio_duration(audio_path)
    if total_dur <= target_duration + 3.0:
        return 0.0

    max_start = max(0.0, total_dur - target_duration - 2.0)
    desired = min(min_skip_sec, max_start)

    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin:
        return desired

    # Inspect the first 45s to find where initial silence ends
    res = subprocess.run(
        [
            ffmpeg_bin,
            "-hide_banner",
            "-t",
            "45",
            "-i",
            str(audio_path),
            "-af",
            "silencedetect=noise=-36dB:d=0.6",
            "-f",
            "null",
            "-",
        ],
        capture_output=True,
        text=True,
    )
    silence_ends = [
        float(m.group(1)) for m in re.finditer(r"silence_end:\s*([0-9.]+)", res.stderr or "")
    ]
    if silence_ends:
        for end_t in silence_ends:
            if end_t >= 2.0:
                desired = max(desired, min(end_t + 1.0, max_start))
                break
    return round(max(0.0, min(desired, max_start)), 2)


def research_track_for_plan(
    plan: MusicPlan,
    bg_dir: Path = DEFAULT_BG_AUDIO_DIR,
    allow_download: bool = False,
    youtube_safe: bool = False,
) -> Optional[Path]:
    """Find a local audio file matching plan, or optionally search & download via yt-dlp."""
    bg_dir.mkdir(parents=True, exist_ok=True)
    candidates = [
        p
        for p in sorted(bg_dir.iterdir())
        if p.is_file() and p.suffix.lower() in (".mp3", ".wav", ".m4a")
    ]
    if youtube_safe:
        candidates = [p for p in candidates if is_youtube_safe_audio(p)]

    if plan.mood == "sad_piano" and not youtube_safe:
        for p in candidates:
            if "piano" in p.name.lower() or "sad" in p.name.lower():
                return p
    elif plan.mood == "lofi_chill":
        for p in candidates:
            if "lofi" in p.name.lower():
                return p
    else:
        for p in candidates:
            if p.name.lower().startswith(f"agent_{plan.mood}_"):
                return p

    if allow_download:
        try:
            import yt_dlp

            with yt_dlp.YoutubeDL(
                {"quiet": True, "extract_flat": "in_playlist", "socket_timeout": 12}
            ) as ydl:
                for q in plan.search_queries:
                    info = ydl.extract_info(f"ytsearch6:{q}", download=False)
                    for entry in (info or {}).get("entries") or []:
                        if not isinstance(entry, dict):
                            continue
                        vid_id = str(entry.get("id") or "").strip()
                        title = str(entry.get("title") or "").strip()
                        dur = entry.get("duration")
                        if not vid_id or _SKIP_AUDIO_TITLE_RE.search(title):
                            continue
                        if dur is not None and not (60 <= float(dur) <= 900):
                            continue
                        out_stem = bg_dir / f"agent_{plan.mood}_{vid_id}"
                        out_mp3 = Path(f"{out_stem}.mp3")
                        if out_mp3.is_file() and out_mp3.stat().st_size > 10_000:
                            return out_mp3
                        dl_opts = {
                            "outtmpl": str(out_stem) + ".%(ext)s",
                            "format": "bestaudio/best",
                            "postprocessors": [
                                {
                                    "key": "FFmpegExtractAudio",
                                    "preferredcodec": "mp3",
                                    "preferredquality": "192",
                                }
                            ],
                            "noplaylist": True,
                            "quiet": True,
                        }
                        with yt_dlp.YoutubeDL(dl_opts) as dl_ydl:
                            dl_ydl.download([f"https://www.youtube.com/watch?v={vid_id}"])
                        if out_mp3.is_file() and out_mp3.stat().st_size > 10_000:
                            return out_mp3
        except Exception:
            pass

    return candidates[0] if candidates else None


def master_voice_for_storytelling(voice_path: Path, out_path: Path) -> Path:
    """Apply warm storytelling EQ and lock voice loudness at -19 LUFS for balanced BGM pairing."""
    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin or not voice_path.is_file():
        return voice_path

    out_path.parent.mkdir(parents=True, exist_ok=True)
    voice_fx = (
        "aformat=sample_rates=44100:channel_layouts=stereo,"
        "highpass=f=70,"
        "equalizer=f=180:width_type=h:width=160:g=2.2,"
        "equalizer=f=4500:width_type=h:width=2500:g=-3.2,"
        "lowpass=f=9200,"
        "loudnorm=I=-19:TP=-2:LRA=6"
    )
    cmd = [ffmpeg_bin, "-y", "-i", str(voice_path), "-af", voice_fx]
    if out_path.suffix.lower() == ".wav":
        cmd.extend(["-c:a", "pcm_s16le", str(out_path)])
    else:
        cmd.extend(["-c:a", "libmp3lame", "-q:a", "2", str(out_path)])

    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode == 0 and out_path.is_file():
        return out_path
    return voice_path


def edit_background_music(
    source_audio: Path,
    out_path: Path,
    total_duration: float,
    plan: MusicPlan,
    bg_volume: float = 0.28,
    voice_path: Optional[Path] = None,
) -> Path:
    """Master background music at -16 LUFS * bg_volume (~-27 LUFS at 0.28 -> ~8 dB under -19 LUFS voice)."""
    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin:
        raise RuntimeError("ffmpeg not found in PATH.")

    dur = max(1.0, float(total_duration))
    src_dur = _probe_audio_duration(source_audio)
    start_offset = find_non_silent_offset(source_audio, dur, min_skip_sec=plan.min_skip_sec)

    fade_in = min(plan.fade_in, dur * 0.25)
    fade_out = min(plan.fade_out, dur * 0.35)
    fade_out_start = max(0.0, dur - fade_out)

    cmd: List[str] = [ffmpeg_bin, "-y"]
    if src_dur > dur + 2.0:
        cmd.extend(["-ss", f"{start_offset:.2f}", "-t", f"{dur:.3f}", "-i", str(source_audio)])
    else:
        cmd.extend(["-stream_loop", "-1", "-t", f"{dur:.3f}", "-i", str(source_audio)])

    music_chain = (
        f"[0:a]aformat=sample_rates=44100:channel_layouts=stereo,"
        f"{plan.eq_filter},"
        f"loudnorm=I=-16:TP=-2:LRA=4,"
        f"volume={max(0.01, float(bg_volume)):.3f},"
        f"afade=t=in:st=0:d={fade_in:.2f},"
        f"afade=t=out:st={fade_out_start:.2f}:d={fade_out:.2f}[bgm_shaped]"
    )

    if voice_path and voice_path.is_file():
        cmd.extend(["-i", str(voice_path)])
        filter_complex = (
            f"{music_chain};"
            f"[1:a]aformat=sample_rates=44100:channel_layouts=stereo[voice_ref];"
            f"[bgm_shaped][voice_ref]sidechaincompress="
            f"threshold={plan.duck_threshold:.4f}:ratio={plan.duck_ratio:.2f}:attack=80:release=450:makeup=1[aout]"
        )
    else:
        filter_complex = f"{music_chain};[bgm_shaped]anull[aout]"

    out_path.parent.mkdir(parents=True, exist_ok=True)
    cmd.extend(["-filter_complex", filter_complex, "-map", "[aout]", "-t", f"{dur:.3f}"])
    if out_path.suffix.lower() == ".wav":
        cmd.extend(["-c:a", "pcm_s16le", str(out_path)])
    else:
        cmd.extend(["-c:a", "libmp3lame", "-q:a", "3", str(out_path)])

    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0 or not out_path.is_file():
        raise RuntimeError(f"Music agent FFmpeg mastering failed: {res.stderr[-500:]}")
    return out_path
