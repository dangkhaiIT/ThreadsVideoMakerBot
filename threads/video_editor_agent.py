"""Video & Audio Director Agent for ThreadsVideoMakerBot.

Given a Threads post, topic_hint, or natural-language user prompt (director_prompt),
the Director Agent produces an end-to-end editing plan covering:
1. Voice casting + pacing speed (e.g. Vịt Kể Chuyện / Nhỏ Ngọt Ngào / EdgeTTS Hoài Mỹ)
2. Background music selection + FFmpeg audio mastering (EQ, loudnorm, intro-skip, auto-ducking, fades)
3. Visual style (color grading filter, vignette, video fade-in/out, card theme suggestion, background queries)
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any, Dict, Optional, Tuple

from threads.music_agent import (
    MusicPlan,
    analyze_music_brief,
    classify_threads_mood,
)


@dataclass(frozen=True)
class VideoVisualStyle:
    style_key: str
    style_label: str
    bg_video_filter: str
    fade_video_in: float
    fade_video_out: float
    suggested_bg_preset: str
    bg_video_queries: Tuple[str, ...]
    suggested_card_theme: str


_VISUAL_STYLES: Dict[str, VideoVisualStyle] = {
    "sad_piano": VideoVisualStyle(
        style_key="sad_piano",
        style_label="🌧️ Tông trầm ấm / Tâm sự sâu (làm dịu nền + viền tối nhẹ)",
        bg_video_filter="eq=brightness=-0.06:contrast=1.04:saturation=0.80,vignette=angle=PI/4",
        fade_video_in=0.45,
        fade_video_out=0.65,
        suggested_bg_preset="auto-cafe",
        bg_video_queries=(
            "rainy window night cafe aesthetic no talking #shorts",
            "cozy rainy street night city aesthetic #shorts",
            "aesthetic cooking slow warm cozy #shorts",
        ),
        suggested_card_theme="light",
    ),
    "lofi_chill": VideoVisualStyle(
        style_key="lofi_chill",
        style_label="✨ Tông sáng tươi chill / Gen Z (màu trong, nhịp bắt tai)",
        bg_video_filter="eq=saturation=1.06:contrast=1.03",
        fade_video_in=0.35,
        fade_video_out=0.50,
        suggested_bg_preset="auto-cooking",
        bg_video_queries=(
            "aesthetic cooking ASMR satisfying #shorts",
            "matcha latte ice pouring cafe aesthetic #shorts",
        ),
        suggested_card_theme="light",
    ),
    "dramatic_ambient": VideoVisualStyle(
        style_key="dramatic_ambient",
        style_label="🖤 Tông tương phản cao / Drama căng",
        bg_video_filter="eq=brightness=-0.08:contrast=1.12:saturation=0.72,vignette=angle=PI/3.5",
        fade_video_in=0.40,
        fade_video_out=0.70,
        suggested_bg_preset="auto-cafe",
        bg_video_queries=(
            "dark moody rain storm night street aesthetic #shorts",
            "dark night city clouds moody aesthetic #shorts",
        ),
        suggested_card_theme="dark",
    ),
    "acoustic_warm": VideoVisualStyle(
        style_key="acoustic_warm",
        style_label="☀️ Tông nắng ấm / Chữa lành nhẹ nhàng",
        bg_video_filter="eq=brightness=0.02:saturation=1.05",
        fade_video_in=0.40,
        fade_video_out=0.55,
        suggested_bg_preset="auto-cafe",
        bg_video_queries=(
            "morning sunlight cozy coffee kitchen aesthetic #shorts",
            "peaceful nature morning sunlight aesthetic #shorts",
        ),
        suggested_card_theme="light",
    ),
}


@dataclass(frozen=True)
class VideoEditPlan:
    mood_key: str
    voice_provider: str
    voice_name: str
    voice_reason: str
    speed: float
    music_plan: MusicPlan
    visual_style: VideoVisualStyle

    def to_dict(self) -> Dict[str, Any]:
        return {
            "mood_key": self.mood_key,
            "voice_provider": self.voice_provider,
            "voice_name": self.voice_name,
            "voice_reason": self.voice_reason,
            "speed": self.speed,
            "music": {
                "mood": self.music_plan.mood,
                "label": self.music_plan.label,
                "preset_key": self.music_plan.preset_key,
                "reason": self.music_plan.reason,
                "eq_filter": self.music_plan.eq_filter,
                "fade_in": self.music_plan.fade_in,
                "fade_out": self.music_plan.fade_out,
                "duck_ratio": self.music_plan.duck_ratio,
            },
            "visual": asdict(self.visual_style),
        }


def _pick_voice_from_brief(
    threads_obj: Dict[str, Any],
    topic_hint: str,
    director_prompt: str,
    music_mood: str,
) -> Tuple[str, str, str]:
    lang_mood, lang_label = classify_threads_mood(threads_obj, topic_hint=topic_hint)
    if lang_mood == "non_vi":
        return (
            "edgetts",
            "en-US-JennyNeural",
            f"{lang_label} -> tự chọn EdgeTTS English (en-US-JennyNeural)",
        )
    if lang_mood == "mixed_en":
        return (
            "edgetts",
            "vi-VN-HoaiMyNeural",
            f"{lang_label} -> tự chọn EdgeTTS Hoài Mỹ đọc chuẩn Anh-Việt",
        )

    if "vịt" in (director_prompt or "").lower() or "vitkechuyen" in (director_prompt or "").lower():
        why = f"Theo yêu cầu '{director_prompt}'"
        return ("vieneu", "clone:vitkechuyen", f"{why} -> tự chọn 🎙️ Vịt Kể Chuyện")
    why = f"Theo yêu cầu '{director_prompt}'" if director_prompt.strip() else lang_label
    return ("vieneu", "clone:nho-ngot-ngao", f"{why} -> tự chọn 🎙️ Nhỏ Ngọt Ngào")


def build_video_edit_plan(
    threads_obj: Optional[Dict[str, Any]] = None,
    topic_hint: str = "",
    director_prompt: str = "",
    speed: float = 1.15,
) -> VideoEditPlan:
    """Create a complete VideoEditPlan (voice, mastered music, and FFmpeg color/fade styling)."""
    obj = threads_obj or {}
    music_plan = analyze_music_brief(
        threads_obj=obj,
        topic_hint=topic_hint,
        music_prompt=director_prompt,
    )
    v_prov, v_name, v_reason = _pick_voice_from_brief(
        threads_obj=obj,
        topic_hint=topic_hint,
        director_prompt=director_prompt,
        music_mood=music_plan.mood,
    )
    visual_style = _VISUAL_STYLES.get(music_plan.mood, _VISUAL_STYLES["sad_piano"])
    return VideoEditPlan(
        mood_key=music_plan.mood,
        voice_provider=v_prov,
        voice_name=v_name,
        voice_reason=v_reason,
        speed=float(speed),
        music_plan=music_plan,
        visual_style=visual_style,
    )
