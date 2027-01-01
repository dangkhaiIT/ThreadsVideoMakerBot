from __future__ import annotations

import hashlib
import json
import random
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from PIL import Image, ImageDraw

from threads.bg_video_agent import _SKIP_TITLE_RE as _BG_SKIP_TITLE_RE
from threads.bg_video_agent import (
    BG_STYLE_SPECS,
    hunt_background_videos,
    inspect_clip_quality,
)
from threads.music_agent import (
    analyze_music_brief,
    classify_threads_mood,
    edit_background_music,
    is_youtube_safe_audio,
    master_voice_for_storytelling,
    research_track_for_plan,
)
from threads.publish_tracker import build_readable_video_stem, extract_post_id_from_stem
from threads.video_editor_agent import _VISUAL_STYLES, build_video_edit_plan
from TTS.edge_tts import EdgeTTS
from TTS.piper_tts import PiperTTS
from TTS.vieneu_tts import VieNeuTTS
from utils.console import print_step, print_substep
from utils.ffmpeg_utils import detect_h264_encoder
from utils.vi_text import (
    ai_correct_batch_for_tts,
    ai_correct_vietnamese_for_tts,
    ai_generate_short_text,
)

VIDEO_EXTS = {".mp4", ".mov", ".mkv", ".webm"}
AUDIO_EXTS = {".mp3", ".wav", ".m4a", ".aac", ".ogg"}


def _even(value: int) -> int:
    return value if value % 2 == 0 else value - 1


def _clean_raw_threads_text(text: str, remove_emojis: bool = True) -> str:
    """Strip Threads metadata headers, carousel counters, links, mentions, and emojis before TTS."""
    cleaned = re.sub(
        r"^(?:(?:khoảng\s+)?\d+\s*(?:giây|phút|giờ|ngày|tuần|tháng|năm)(?:\s+trước)?|\d{1,2}/\d{1,2}/\d{2,4})\s*\n+",
        "",
        text.strip(),
        flags=re.IGNORECASE,
    )
    cleaned = re.sub(r"\n+(?:Dịch|Translate)\s*$", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"(?:\s*\n+\s*\d+\s*\n*\s*/\s*\n*\s*\d+|\s+\d+/\d+)\s*$", "", cleaned)
    cleaned = re.sub(r"https?://\S+|www\.\S+", " ", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(
        r"\b(?:[a-z0-9-]+\.)*(?:shopee\.vn|tiktok\.com|lazada\.vn|tiki\.vn|threads\.com|threads\.net|instagram\.com|facebook\.com|fb\.com|youtube\.com|youtu\.be|bit\.ly|tinyurl\.com|shp\.ee)(?:/\S*|\?\S*)?",
        " ",
        cleaned,
        flags=re.IGNORECASE,
    )
    cleaned = re.sub(
        r"\b[a-z0-9-]+\.(?:vn|com|net|org|io|co|ly|me)/\S+", " ", cleaned, flags=re.IGNORECASE
    )
    cleaned = re.sub(r"@[A-Za-z0-9_.]+", " ", cleaned)
    cleaned = re.sub(r"\n+", ". ", cleaned)
    if remove_emojis:
        # Remove Unicode emojis, ZWJ (\u200d), variation selectors, and pictographs while preserving Vietnamese text
        cleaned = re.sub(
            r"[\u200b-\u200f\u202a-\u202e\uFE00-\uFE0F\U0001F000-\U0001FAFF\U00002600-\U000027BF]",
            " ",
            cleaned,
        )
    return re.sub(r"\s+", " ", cleaned).strip()


def _finalize_spoken_punctuation(text: str) -> str:
    cleaned = (text or "").strip()
    if cleaned.endswith(":"):
        cleaned = cleaned[:-1].rstrip()
    if cleaned and cleaned[-1] not in ".!?…":
        cleaned += "."
    return cleaned


def prepare_tts_text(
    text: str,
    remove_emojis: bool = True,
    ai_provider: str = "none",
    ai_api_key: Optional[str] = None,
    ai_model: Optional[str] = None,
) -> str:
    """Clean Threads text and fix Vietnamese spelling/slang before TTS without stripping accents."""
    cleaned = _clean_raw_threads_text(text, remove_emojis=remove_emojis)
    if not cleaned:
        return ""
    corrected = ai_correct_vietnamese_for_tts(
        cleaned,
        provider=ai_provider,
        api_key=ai_api_key,
        model=ai_model,
    )
    return _finalize_spoken_punctuation(corrected)


def probe_duration(media_path: Path) -> float:
    """Return exact duration in seconds of a media file using ffprobe."""
    ffprobe_bin = shutil.which("ffprobe")
    if not ffprobe_bin:
        raise RuntimeError("ffprobe not found in PATH. Please install ffmpeg.")
    res = subprocess.run(
        [
            ffprobe_bin,
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            str(media_path),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    return float(res.stdout.strip())


def create_silence_mp3(output_path: Path, duration: float) -> None:
    """Generate a short silent MP3 clip using ffmpeg."""
    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin:
        raise RuntimeError("ffmpeg not found in PATH.")
    subprocess.run(
        [
            ffmpeg_bin,
            "-y",
            "-f",
            "lavfi",
            "-i",
            "anullsrc=r=44100:cl=stereo",
            "-t",
            f"{duration:.3f}",
            "-q:a",
            "9",
            str(output_path),
        ],
        capture_output=True,
        check=True,
    )


def create_canvas_image(output_path: Path, width: int, height: int, grid_bg: bool = True) -> None:
    """Create a 9:16 black canvas with an optional subtle retro perspective wireframe grid."""
    img = Image.new("RGB", (width, height), color=(0, 0, 0))
    if grid_bg:
        draw = ImageDraw.Draw(img)
        cx, cy = width // 2, int(height * 0.48)
        line_color = (42, 42, 46)
        # Radial perspective rays from center vanishing point
        num_rays = 20
        for i in range(num_rays):
            x_edge = int(i * width / (num_rays - 1))
            draw.line([(cx, cy), (x_edge, 0)], fill=line_color, width=1)
            draw.line([(cx, cy), (x_edge, height)], fill=line_color, width=1)
        for j in range(1, 10):
            y_edge = int(j * height / 10)
            draw.line([(cx, cy), (0, y_edge)], fill=line_color, width=1)
            draw.line([(cx, cy), (width, y_edge)], fill=line_color, width=1)
        # Concentric perspective rectangles
        for scale in (0.12, 0.2, 0.3, 0.42, 0.56, 0.72, 0.88, 1.05):
            rw = int(width * scale * 0.52)
            rh = int(height * scale * 0.52)
            draw.rectangle(
                [(cx - rw, cy - rh), (cx + rw, cy + rh)],
                outline=line_color,
                width=1,
            )
    img.save(output_path)


def _synthesize_text(
    text: str,
    filepath: Path,
    tts_provider: str = "edgetts",
    voice: str = "vi-VN-HoaiMyNeural",
    lang: str = "vi",
    speed: float = 1.0,
) -> None:
    """Synthesize a single text string into an MP3 file."""
    provider = tts_provider.casefold()
    if provider in ("vieneu", "vieneu_tts", "clone"):
        resolved_voice = (
            "clone:nho-ngot-ngao" if (voice or "").strip().lower() in ("", "auto") else voice
        )
        VieNeuTTS(voice=resolved_voice, speed=speed).run(text, str(filepath))
        return

    if provider in ("piper", "onnx", "piper_tts"):
        PiperTTS(voice=voice or "ngochuyen", speed=speed).run(text, str(filepath))
        return

    if provider in ("edgetts", "edge", "edge_tts"):
        EdgeTTS(voice=voice, speed=speed).run(text, str(filepath))
        return

    if provider in ("gtts", "googletranslate"):
        from gtts import gTTS

        gTTS(text=text, lang=lang or "vi", slow=False).save(str(filepath))
        return

    raise ValueError(f"Unsupported Threads TTS provider: {tts_provider!r}")


def select_auto_voice_for_threads(
    threads_obj: Dict[str, Any],
    topic_hint: str = "",
    director_prompt: str = "",
) -> Tuple[str, str, str]:
    """Choose the best `(tts_provider, voice, reason)` from post language, topic, and director prompt."""
    plan = build_video_edit_plan(
        threads_obj=threads_obj,
        topic_hint=topic_hint,
        director_prompt=director_prompt,
    )
    return (plan.voice_provider, plan.voice_name, plan.voice_reason)


def select_auto_music_preset_for_threads(
    threads_obj: Dict[str, Any],
    topic_hint: str = "",
    director_prompt: str = "",
) -> Tuple[str, str]:
    """Choose `(preset_key, reason)` pairing deep posts with sad piano and light posts with lofi chill."""
    plan = analyze_music_brief(
        threads_obj=threads_obj,
        topic_hint=topic_hint,
        music_prompt=director_prompt,
    )
    return (plan.preset_key, plan.reason)


def _card_has_attached_image(png_path: Path) -> bool:
    """Heuristic: Threads cards with attached photos are tall (height/width >= 0.42)."""
    if not png_path.is_file():
        return False
    try:
        with Image.open(png_path) as im:
            w, h = im.size
        return w > 0 and h >= 520 and (h / w) >= 0.42
    except Exception:
        return False


def _concat_mp3_list(concat_files: List[Path], list_file: Path, out_mp3: Path) -> float:
    """Concatenate MP3 clips cleanly with FFmpeg and return resulting duration."""
    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin:
        raise RuntimeError("ffmpeg not found in PATH.")
    list_file.write_text(
        "\n".join(f"file '{p.resolve()}'" for p in concat_files),
        encoding="utf-8",
    )
    subprocess.run(
        [
            ffmpeg_bin,
            "-y",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            str(list_file),
            "-c:a",
            "libmp3lame",
            "-b:a",
            "192k",
            str(out_mp3),
        ],
        capture_output=True,
        check=True,
    )
    return probe_duration(out_mp3)


def generate_threads_tts(
    threads_obj: Dict[str, Any],
    temp_dir: Path,
    tts_provider: str = "edgetts",
    voice: str = "vi-VN-HoaiMyNeural",
    comment_tts_provider: Optional[str] = None,
    comment_voice: Optional[str] = None,
    lang: str = "vi",
    max_duration: float = 60.0,
    silence_duration: float = 0.32,
    min_image_card_duration: float = 4.8,
    speed: float = 1.0,
    ai_spellcheck_provider: str = "none",
    ai_spellcheck_api_key: Optional[str] = None,
    ai_spellcheck_model: Optional[str] = None,
    topic_hint: str = "",
    director_prompt: str = "",
    outro_text: str = "",
    card_theme: str = "light",
    layout: str = "overlay",
    alternate_voices: bool = False,
    product_image: str = "",
    product_title: str = "",
    product_pitch: str = "",
    product_url: str = "",
    product_duration: float = 3.5,
    video_goal: str = "view",
    extra_reviews_json: str = "",
) -> Tuple[Path, List[Tuple[Path, float, float]], float]:
    """Generate TTS MP3 files for the main Threads post + top comments and concatenate them."""
    print_step("Generating Vietnamese voiceover (TTS)...")
    mp3_dir = temp_dir / "mp3"
    png_dir = temp_dir / "png"
    mp3_dir.mkdir(parents=True, exist_ok=True)

    silence_path = mp3_dir / "silence.mp3"
    if silence_duration > 0:
        create_silence_mp3(silence_path, silence_duration)

    items: List[Tuple[str, str, Path]] = [
        ("title", threads_obj["thread_title"], png_dir / "title.png")
    ]
    raw_comments = list(enumerate(threads_obj.get("comments", [])))
    goal_norm = (video_goal or "view").strip().lower()
    if goal_norm in ("affiliate_ad", "affiliate_reviews") and raw_comments:
        _comp_link_re = re.compile(
            r"(?i)(?:shopee|shoppe|shoppee|sọp\s*pe|s\.shopee\.vn|shp\.ee|lazada|tiki|sendo|"
            r"https?://|www\.|vt\.tiktok\.com|bit\.ly|tinyurl\.com|"
            r"lượt bình chọn|cuộc thăm dò|đắt hơn chai kia|đừng kêu ship)"
        )
        raw_comments = [
            (orig_i, c)
            for orig_i, c in raw_comments
            if not _comp_link_re.search(str(c.get("comment_body") or ""))
        ]
    if goal_norm == "affiliate_reviews" and raw_comments:
        _pos_re = re.compile(
            r"(?i)(?:đẹp|xịn|tốt|ổn|mềm|mát|thích|ưng|ngon|chuẩn|đỉnh|trắng|sáng|mịn|nhả nắng|lên tone|lên tông|nên mua|must try|recommend|rcm|okla|5 sao|5\*|rẻ|thấm|mùi)"
        )
        _neg_re = re.compile(
            r"(?i)(?:chả ra gì|rác|lừa đảo|dị ứng|nổi mụn|tệ|bỏ đi|xấu vãi|phí tiền)"
        )
        pos_filtered = [
            (orig_i, c)
            for orig_i, c in raw_comments
            if not _neg_re.search(str(c.get("comment_body") or ""))
            and (_pos_re.search(str(c.get("comment_body") or "")) or int(c.get("likes") or 0) >= 5)
        ]
        if pos_filtered:
            raw_comments = pos_filtered
    for orig_idx, c in raw_comments:
        c_png = Path(c.get("screenshot_path") or (png_dir / f"comment_{orig_idx}.png"))
        items.append((f"comment_{orig_idx}", c["comment_body"], c_png))

    cleaned_items: List[Tuple[str, str, Path]] = []
    for clip_name, raw_text, png_path in items:
        raw_clean = _clean_raw_threads_text(raw_text)
        if raw_clean:
            cleaned_items.append((clip_name, raw_clean, png_path))

    if not cleaned_items:
        raise RuntimeError("No TTS text available after cleaning.")

    if (ai_spellcheck_provider or "none").strip().lower() not in ("", "none", "off", "false", "0"):
        print_substep(
            f"Đang chỉnh chính tả tiếng Việt bằng AI ({ai_spellcheck_provider}) trước khi gen voice..."
        )
    corrected_texts = ai_correct_batch_for_tts(
        [txt for _, txt, _ in cleaned_items],
        provider=ai_spellcheck_provider,
        api_key=ai_spellcheck_api_key,
        model=ai_spellcheck_model,
    )

    # Keep the screenshot and original post intact. Add narration after spellchecking.
    if threads_obj.get("opening_hook"):
        corrected_texts = [
            (
                f"{_finalize_spoken_punctuation(threads_obj['opening_hook'])} {text}"
                if name == "title"
                else text
            )
            for (name, _, _), text in zip(cleaned_items, corrected_texts)
        ]

    concat_files: List[Path] = []
    segments: List[Tuple[Path, float, float]] = []
    current_t = 0.0
    secondary_provider = (comment_tts_provider or "").strip()
    secondary_voice = (comment_voice or "").strip()
    if secondary_voice and not secondary_provider:
        secondary_provider = tts_provider

    resolved_primary_provider = tts_provider
    resolved_primary_voice = voice
    if (voice or "").strip().lower() == "auto" or director_prompt.strip():
        auto_prov, auto_voice, auto_reason = select_auto_voice_for_threads(
            threads_obj,
            topic_hint=topic_hint,
            director_prompt=director_prompt,
        )
        resolved_primary_provider = auto_prov
        resolved_primary_voice = auto_voice
        print_substep(f"✨ {auto_reason} ({auto_prov}:{auto_voice})", style="cyan")

    story_part_by_clip = {
        f"comment_{idx}": bool(c.get("is_story_part"))
        for idx, c in enumerate(threads_obj.get("comments", []))
    }
    has_story_chain = any(story_part_by_clip.values())
    community_budget_end: Optional[float] = None

    for item_idx, ((clip_name, _, png_path), corrected) in enumerate(
        zip(cleaned_items, corrected_texts)
    ):
        spoken = _finalize_spoken_punctuation(corrected)
        if not spoken:
            continue
        is_story_item = story_part_by_clip.get(clip_name, False)
        clip_path = mp3_dir / f"{clip_name}.mp3"
        use_primary_voice = (
            (item_idx % 2 == 0) if (alternate_voices and secondary_provider) else (item_idx == 0)
        )
        if use_primary_voice or not secondary_provider:
            active_provider = resolved_primary_provider
            active_voice = resolved_primary_voice
        else:
            active_provider = secondary_provider
            if (secondary_voice or "").strip().lower() == "auto":
                _, auto_v2, _ = select_auto_voice_for_threads(threads_obj, topic_hint=topic_hint)
                active_voice = auto_v2
            else:
                active_voice = secondary_voice or (
                    resolved_primary_voice if active_provider == resolved_primary_provider else ""
                )

        _synthesize_text(
            spoken,
            clip_path,
            tts_provider=active_provider,
            voice=active_voice,
            lang=lang,
            speed=speed,
        )
        dur = probe_duration(clip_path)
        has_img = _card_has_attached_image(png_path)
        hold_dur = max(1.6, min_image_card_duration - dur) if has_img else 0.0
        effective_dur = dur + hold_dur

        # Never truncate author's chained story parts (1/N..N/N); for chained stories, allow 60s+ for community replies after the story
        if not is_story_item:
            if has_story_chain:
                if community_budget_end is None and item_idx >= 1:
                    community_budget_end = max(max_duration, current_t + 65.0)
                limit_dur = (
                    community_budget_end if community_budget_end is not None else max_duration
                )
            else:
                limit_dur = (
                    max(max_duration, 110.0) if goal_norm == "affiliate_reviews" else max_duration
                )
            if item_idx >= 2 and (current_t + effective_dur) > limit_dur:
                clip_path.unlink(missing_ok=True)
                if current_t < limit_dur * 0.72:
                    continue
                break

        if item_idx > 0 and silence_duration > 0:
            concat_files.append(silence_path)
            current_t += silence_duration

        start_t = current_t
        end_t = current_t + effective_dur
        concat_files.append(clip_path)
        if hold_dur >= 0.2:
            hold_path = mp3_dir / f"hold_{clip_name}.mp3"
            create_silence_mp3(hold_path, hold_dur)
            concat_files.append(hold_path)
        segments.append((png_path, start_t, end_t))
        current_t = end_t
        hold_note = f" + giữ ảnh +{hold_dur:.2f}s" if hold_dur >= 0.2 else ""
        print_substep(
            f"  {clip_name}: {dur:.2f}s{hold_note} ({active_provider}:{active_voice or 'default'}) -> {spoken}"
        )

    if not concat_files:
        raise RuntimeError("No TTS audio clips were generated.")

    # Option 3 (affiliate_reviews): append user-supplied 5-star TikTok Shop / Shopee buyer reviews
    if goal_norm == "affiliate_reviews" and (extra_reviews_json or "").strip():
        try:
            extra_list = json.loads(extra_reviews_json)
            if isinstance(extra_list, list):
                # Prioritize reviews that include buyer photos
                sorted_extra = sorted(
                    [r for r in extra_list if isinstance(r, dict)],
                    key=lambda r: (0 if str(r.get("image") or "").strip() else 1),
                )
                for r_idx, rev in enumerate(sorted_extra[:5]):
                    r_text = str(rev.get("text") or "").strip()
                    r_img = str(rev.get("image") or "").strip()
                    r_var = str(rev.get("variant") or "").strip()
                    r_name = str(rev.get("author") or "Khách đã mua").strip()
                    if not r_text and not r_img:
                        continue
                    rev_png = png_dir / f"buyer_review_{r_idx}.png"
                    if rev.get("raw_card") and r_img and Path(r_img).is_file():
                        import shutil

                        shutil.copyfile(r_img, rev_png)
                    else:
                        create_five_star_review_card(
                            rev_png,
                            review_text=r_text or "Đánh giá 5 sao từ người mua thực tế!",
                            review_image=r_img,
                            reviewer_name=r_name,
                            variant=r_var,
                            theme=card_theme,
                        )
                    rev_spoken = prepare_tts_text(
                        r_text or "Đánh giá 5 sao cực kỳ ưng ý từ khách đã mua hàng.",
                        remove_emojis=True,
                        ai_provider=ai_spellcheck_provider,
                        ai_api_key=ai_spellcheck_api_key,
                        ai_model=ai_spellcheck_model,
                    )
                    if rev_spoken and rev_png.is_file():
                        rev_mp3 = mp3_dir / f"buyer_review_{r_idx}.mp3"
                        _synthesize_text(
                            rev_spoken,
                            rev_mp3,
                            tts_provider=resolved_primary_provider,
                            voice=resolved_primary_voice,
                            lang=lang,
                            speed=speed,
                        )
                        rev_dur = probe_duration(rev_mp3)
                        hold_r = max(1.6, min_image_card_duration - rev_dur) if r_img else 0.0
                        if silence_duration > 0:
                            concat_files.append(silence_path)
                            current_t += silence_duration
                        st_r = current_t
                        concat_files.append(rev_mp3)
                        if hold_r >= 0.2:
                            hm_r = mp3_dir / f"hold_buyer_{r_idx}.mp3"
                            create_silence_mp3(hm_r, hold_r)
                            concat_files.append(hm_r)
                        end_r = st_r + rev_dur + (hold_r if hold_r >= 0.2 else 0.0)
                        segments.append((rev_png, st_r, end_r))
                        current_t = end_r
                        print_substep(
                            f"  ⭐ buyer_review_{r_idx}: {rev_dur:.2f}s -> {rev_spoken[:80]}",
                            style="cyan",
                        )
        except Exception:
            pass

    has_product_ad = bool(
        goal_norm in ("affiliate_ad", "affiliate_reviews")
        and (
            (product_image or "").strip()
            or (product_url or "").strip()
            or (product_title or "").strip()
            or (product_pitch or "").strip()
        )
    )
    clean_outro = (
        ""
        if has_product_ad
        else resolve_outro_text_for_threads(
            threads_obj=threads_obj,
            outro_text=outro_text,
            topic_hint=topic_hint,
            ai_provider=ai_spellcheck_provider,
            ai_api_key=ai_spellcheck_api_key,
            ai_model=ai_spellcheck_model,
        )
    )
    if clean_outro:
        outro_spoken = prepare_tts_text(
            clean_outro,
            remove_emojis=True,
            ai_provider=ai_spellcheck_provider,
            ai_api_key=ai_spellcheck_api_key,
            ai_model=ai_spellcheck_model,
        )
        if outro_spoken:
            outro_png = png_dir / "outro.png"
            if (layout or "").strip().lower() in ("subtitle", "sub", "asmr"):
                create_subtitle_card_image(outro_png, clean_outro, badge_text="BÀN LUẬN CHÚT NHA")
            else:
                create_outro_card_image(outro_png, clean_outro, theme=card_theme)
            outro_mp3 = mp3_dir / "outro.mp3"
            _synthesize_text(
                outro_spoken,
                outro_mp3,
                tts_provider=resolved_primary_provider,
                voice=resolved_primary_voice,
                lang=lang,
                speed=speed,
            )
            outro_dur = probe_duration(outro_mp3)
            if silence_duration > 0:
                concat_files.append(silence_path)
                current_t += silence_duration
            start_t = current_t
            end_t = current_t + outro_dur
            concat_files.append(outro_mp3)
            segments.append((outro_png, start_t, end_t))
            current_t = end_t
            print_substep(
                f"  outro: {outro_dur:.2f}s ({resolved_primary_provider}:{resolved_primary_voice or 'default'}) -> {outro_spoken}"
            )

    clean_prod_img = (product_image or "").strip()
    clean_prod_url = (product_url or "").strip()
    if not clean_prod_img and clean_prod_url:
        clean_prod_img = _resolve_og_image_from_url(clean_prod_url)
    clean_prod_title = (product_title or "").strip()
    clean_prod_pitch = (product_pitch or "").strip()

    if clean_prod_img or has_product_ad:
        prod_png = png_dir / "product_showcase.png"
        created_prod = create_product_showcase_card(
            prod_png,
            product_image=clean_prod_img,
            product_title=clean_prod_title,
            theme=card_theme,
        )
        if not created_prod and has_product_ad:
            caption = clean_prod_title or clean_prod_pitch
            if not caption:
                raise ValueError(
                    "Không tải được ảnh sản phẩm. Hãy kiểm tra ảnh hoặc nhập tên sản phẩm."
                )
            created_prod = create_subtitle_card_image(prod_png, caption, badge_text="SẢN PHẨM")
        if created_prod and created_prod.is_file():
            pitch_raw = clean_prod_pitch
            if not pitch_raw:
                pitch_raw = _generate_ad_pitch_with_gemini(
                    product_title=clean_prod_title,
                    post_title=str(threads_obj.get("thread_title") or ""),
                    api_key=ai_spellcheck_api_key or "",
                    model=ai_spellcheck_model or "",
                )
            pitch_spoken = prepare_tts_text(
                pitch_raw,
                remove_emojis=True,
                ai_provider=ai_spellcheck_provider,
                ai_api_key=ai_spellcheck_api_key,
                ai_model=ai_spellcheck_model,
            )
            prod_mp3 = mp3_dir / "product_intro.mp3"
            prod_dur = 0.0
            if pitch_spoken:
                _synthesize_text(
                    pitch_spoken,
                    prod_mp3,
                    tts_provider=resolved_primary_provider,
                    voice=resolved_primary_voice,
                    lang=lang,
                    speed=speed,
                )
                prod_dur = probe_duration(prod_mp3)
            min_hold = max(2.5, min(12.0, float(product_duration or 3.5)))
            if silence_duration > 0:
                concat_files.append(silence_path)
                current_t += silence_duration
            start_t = current_t
            if prod_dur > 0 and prod_mp3.is_file():
                concat_files.append(prod_mp3)
                extra_hold = max(0.0, min_hold - prod_dur)
                if extra_hold >= 0.25:
                    hold_mp3 = mp3_dir / "product_hold.mp3"
                    create_silence_mp3(hold_mp3, extra_hold)
                    concat_files.append(hold_mp3)
                end_t = current_t + prod_dur + (extra_hold if extra_hold >= 0.25 else 0.0)
            else:
                prod_hold_mp3 = mp3_dir / "product_hold.mp3"
                create_silence_mp3(prod_hold_mp3, min_hold)
                concat_files.append(prod_hold_mp3)
                end_t = current_t + min_hold
            segments.append((created_prod, start_t, end_t))
            current_t = end_t
            print_substep(
                f"  🛒 product ad end-card: {end_t - start_t:.2f}s -> {pitch_spoken or clean_prod_img[:60]}",
                style="cyan",
            )

    voice_all = temp_dir / "voice_all.mp3"
    total_duration = _concat_mp3_list(concat_files, mp3_dir / "concat.txt", voice_all)
    # Extend the last card segment cleanly to total_duration
    if segments:
        last_png, last_start, _ = segments[-1]
        segments[-1] = (last_png, last_start, total_duration)

    print_substep(
        f"Total voiceover duration: {total_duration:.2f}s ({len(segments)} cards)",
        style="bold green",
    )
    return voice_all, segments, total_duration


def _pick_local_media(path_str: Optional[str], valid_exts: set[str]) -> Optional[Path]:
    if not path_str:
        return None
    p = Path(path_str)
    if p.is_file():
        return p
    if p.is_dir():
        candidates = [f for f in p.iterdir() if f.is_file() and f.suffix.lower() in valid_exts]
        if candidates:
            return random.choice(candidates)
    return None


AUTO_BG_VIDEO_PRESETS: Dict[str, Dict[str, Any]] = {
    key: {"label": spec.label, "queries": list(spec.yt_queries)}
    for key, spec in BG_STYLE_SPECS.items()
}

# Reused from threads.bg_video_agent._SKIP_TITLE_RE above.


def download_video_from_url(url: str, bg_dir: Optional[Path] = None) -> Optional[Path]:
    """Download a background video directly from a TikTok/YouTube/Reels URL via yt-dlp."""
    clean_url = (url or "").strip()
    if not clean_url.startswith(("http://", "https://")):
        return None
    target_dir = bg_dir or Path("assets/backgrounds/video")
    target_dir.mkdir(parents=True, exist_ok=True)
    slug = hashlib.sha1(clean_url.encode("utf-8")).hexdigest()[:10]
    target = target_dir / f"url_{slug}.mp4"
    if target.is_file() and target.stat().st_size > 10_000:
        return target

    try:
        import yt_dlp

        print_substep(f"Đang tải video nền từ link: {clean_url}...")
        ydl_opts = {
            "format": "bestvideo[vcodec^=avc1][width<=1080][height<=1920][ext=mp4]/bestvideo[width<=1080][height<=1920][ext=mp4]/best[ext=mp4]/best",
            "outtmpl": str(target),
            "retries": 5,
            "socket_timeout": 15,
            "noplaylist": True,
            "quiet": True,
        }
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            ydl.download([clean_url])
        if target.is_file():
            trim_black_edges_inplace(target)
        return target if target.is_file() else None
    except Exception as exc:
        print_substep(
            f"Không tải được link video nền ({exc}); chuyển sang nền mặc định.", style="yellow"
        )
        return None


def _resolve_auto_queries(preset_or_query: str) -> Optional[Tuple[str, List[str]]]:
    raw = (preset_or_query or "").strip()
    if raw in AUTO_BG_VIDEO_PRESETS:
        prefix = raw.replace("-", "_")
        queries = list(AUTO_BG_VIDEO_PRESETS[raw]["queries"])
        return prefix, queries
    if raw.startswith("director:"):
        mood_key = raw.split(":", 1)[1].strip()
        style = _VISUAL_STYLES.get(mood_key)
        if style:
            return f"director_{mood_key}", list(style.bg_video_queries)
        return None
    if raw.startswith("auto:"):
        custom_q = raw[5:].strip()
        if not custom_q:
            return None
        prefix = f"auto_{hashlib.sha1(custom_q.lower().encode('utf-8')).hexdigest()[:6]}"
        return prefix, [f"{custom_q} #shorts", custom_q]
    return None


def batch_research_background_videos(
    preset_or_query: str = "auto-cooking",
    count: int = 3,
    bg_dir: Optional[Path] = None,
) -> List[Path]:
    """Research and download multiple varied clean vertical clips matching a cooking/aesthetic preset."""
    resolved = _resolve_auto_queries(preset_or_query)
    if not resolved:
        return []
    prefix, queries = resolved
    target_dir = bg_dir or Path("assets/backgrounds/video")
    target_dir.mkdir(parents=True, exist_ok=True)

    downloaded: List[Path] = []
    cached = sorted(
        p for p in target_dir.glob(f"{prefix}_*.mp4") if p.is_file() and p.stat().st_size > 10_000
    )
    seen_ids = {p.stem.split("_")[-1] for p in cached}

    try:
        import yt_dlp

        shuffled_queries = list(queries)
        random.shuffle(shuffled_queries)
        candidates: List[Tuple[str, str, str]] = []

        with yt_dlp.YoutubeDL(
            {"quiet": True, "extract_flat": "in_playlist", "socket_timeout": 10, "noplaylist": True}
        ) as ydl:
            for q in shuffled_queries[:3]:
                print_substep(f"Research clip nền: {q}")
                info = ydl.extract_info(f"ytsearch8:{q}", download=False)
                for entry in (info or {}).get("entries") or []:
                    if not isinstance(entry, dict):
                        continue
                    vid_id = str(entry.get("id") or "").strip()
                    title = str(entry.get("title") or "").strip()
                    vid_url = (
                        entry.get("url")
                        or entry.get("webpage_url")
                        or (f"https://www.youtube.com/watch?v={vid_id}" if vid_id else "")
                    )
                    dur = entry.get("duration")
                    if not vid_id or not vid_url or vid_id in seen_ids:
                        continue
                    if _BG_SKIP_TITLE_RE.search(title):
                        continue
                    if dur is not None and not (12 <= float(dur) <= 600):
                        continue
                    seen_ids.add(vid_id)
                    candidates.append((vid_id, vid_url, title))

        # Prioritize native YouTube /shorts/ (vertical 9:16) over horizontal /watch?v= videos
        vertical_cands = [c for c in candidates if "/shorts/" in c[1]]
        other_cands = [c for c in candidates if "/shorts/" not in c[1]]
        random.shuffle(vertical_cands)
        random.shuffle(other_cands)
        ordered_candidates = [*vertical_cands, *other_cands]

        landscape_fallbacks: List[Path] = []
        attempts = 0
        for vid_id, vid_url, title in ordered_candidates:
            if len(downloaded) >= max(1, count) or (
                attempts >= 5 and len(landscape_fallbacks) >= max(1, count)
            ):
                break
            attempts += 1
            target = target_dir / f"{prefix}_{vid_id}.mp4"
            if target.is_file() and target.stat().st_size > 10_000:
                vw, vh = _probe_video_size(target)
                if vh > vw > 0:
                    downloaded.append(target)
                else:
                    landscape_fallbacks.append(target)
                continue
            dl_opts = {
                "format": "bestvideo[vcodec^=avc1][height<=1920][ext=mp4]/bestvideo[height<=1920][ext=mp4]/best[ext=mp4]",
                "js_runtimes": {"node": {}},
                "remote_components": ["ejs:github"],
                "max_filesize": 45 * 1024 * 1024,
                "outtmpl": str(target),
                "retries": 3,
                "socket_timeout": 15,
                "noplaylist": True,
                "quiet": True,
            }
            try:
                with yt_dlp.YoutubeDL(dl_opts) as dl_ydl:
                    dl_ydl.download([vid_url])
                if target.is_file() and target.stat().st_size > 10_000:
                    trim_black_edges_inplace(target)
                    ok_clip, _ = inspect_clip_quality(target)
                    if not ok_clip:
                        target.unlink(missing_ok=True)
                        continue
                    vw, vh = _probe_video_size(target)
                    if vh > vw > 0:
                        downloaded.append(target)
                        print_substep(
                            f"Đã tải clip dọc 9:16: {target.name} ({vw}x{vh}, {title[:42]})",
                            style="green",
                        )
                    elif vw >= 1080 and vh >= 720:
                        landscape_fallbacks.append(target)
                    else:
                        target.unlink(missing_ok=True)
            except Exception:
                target.unlink(missing_ok=True)
        if not downloaded and landscape_fallbacks:
            kept = landscape_fallbacks[: max(1, count)]
            for extra in landscape_fallbacks[max(1, count) :]:
                extra.unlink(missing_ok=True)
            downloaded.extend(kept)
        else:
            for extra in landscape_fallbacks:
                extra.unlink(missing_ok=True)
    except Exception as exc:
        print_substep(f"Research video nền lỗi ({exc}).", style="yellow")

    return downloaded


RECENT_BG_STATE_FILE = Path("video_creation/data/recent_bg_clips.json")

_ROTATE_PRESET_POOLS: Dict[str, Tuple[str, ...]] = {
    "all": (
        "auto-cafe",
        "auto-coloring",
        "auto-nature",
        "auto-fruit",
        "auto-cooking",
        "auto-anime",
        "auto-black-gloves",
    ),
    "tiktok": (
        "auto-cafe",
        "auto-coloring",
        "auto-nature",
        "auto-fruit",
        "auto-cooking",
        "auto-anime",
    ),
    "youtube": ("auto-anime", "auto-nature", "auto-cafe"),
}


def _load_recent_bg_state() -> Dict[str, Any]:
    if not RECENT_BG_STATE_FILE.exists():
        return {"clips": [], "presets": {}}
    try:
        data = json.loads(RECENT_BG_STATE_FILE.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            data.setdefault("clips", [])
            data.setdefault("presets", {})
            return data
    except Exception:
        pass
    return {"clips": [], "presets": {}}


def _save_recent_bg_state(state: Dict[str, Any]) -> None:
    try:
        RECENT_BG_STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
        RECENT_BG_STATE_FILE.write_text(
            json.dumps(state, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
    except Exception:
        pass


def record_recent_bg_clips(clips: List[Path]) -> None:
    """Record used background clip filenames so subsequent renders avoid repeating them."""
    names = [p.name for p in clips if isinstance(p, Path) and p.name]
    if not names:
        return
    state = _load_recent_bg_state()
    hist = [str(x) for x in state.get("clips", []) if isinstance(x, str)]
    for name in names:
        if name in hist:
            hist.remove(name)
        hist.append(name)
    state["clips"] = hist[-80:]
    _save_recent_bg_state(state)


def _rank_by_recency(candidates: List[Path]) -> Tuple[List[Path], List[Path]]:
    """Split candidates into `(fresh_shuffled, recently_used_oldest_first)`."""
    hist = [str(x) for x in _load_recent_bg_state().get("clips", []) if isinstance(x, str)]
    hist_idx = {name: i for i, name in enumerate(hist)}
    fresh = [c for c in candidates if c.name not in hist_idx]
    recent = [c for c in candidates if c.name in hist_idx]
    random.shuffle(fresh)
    recent.sort(key=lambda c: hist_idx.get(c.name, -1))
    return fresh, recent


def _pick_non_recent_clip(candidates: List[Path]) -> Optional[Path]:
    """Pick a clip not used in recent renders; if all were used, pick the least-recent one."""
    if not candidates:
        return None
    fresh, recent = _rank_by_recency(candidates)
    if fresh:
        return random.choice(fresh)
    return recent[0]


def pick_rotating_bg_preset(
    channel: str = "all",
    pool: Optional[Tuple[str, ...]] = None,
) -> str:
    """Pick the next visual background style preset, rotating away from the last used preset."""
    choices = list(pool or _ROTATE_PRESET_POOLS.get(channel, _ROTATE_PRESET_POOLS["all"]))
    state = _load_recent_bg_state()
    presets_map = state.get("presets") if isinstance(state.get("presets"), dict) else {}
    last_used = str(presets_map.get(channel) or "")
    candidates = [p for p in choices if p != last_used] or choices
    chosen = random.choice(candidates)
    presets_map[channel] = chosen
    state["presets"] = presets_map
    _save_recent_bg_state(state)
    return chosen


def auto_fetch_background_video(
    preset_or_query: str,
    bg_dir: Optional[Path] = None,
    max_cache: int = 8,
    force_new: bool = False,
) -> Optional[Path]:
    """Search and download a clean vertical/aesthetic background clip via yt-dlp, rotating cached clips."""
    resolved = _resolve_auto_queries(preset_or_query)
    if not resolved:
        return None
    prefix, _ = resolved
    target_dir = bg_dir or Path("assets/backgrounds/video")
    target_dir.mkdir(parents=True, exist_ok=True)

    cached = sorted(
        p for p in target_dir.glob(f"{prefix}_*.mp4") if p.is_file() and p.stat().st_size > 10_000
    )
    if cached and not force_new and len(cached) >= max_cache:
        return _pick_non_recent_clip(cached)

    newly = batch_research_background_videos(preset_or_query, count=1, bg_dir=target_dir)
    if newly:
        return newly[0]
    return _pick_non_recent_clip(cached) if cached else None


def _probe_video_size(video_path: Path) -> Tuple[int, int]:
    """Return (width, height) of the first video stream, or (0, 0) on failure."""
    ffprobe_bin = shutil.which("ffprobe")
    if not ffprobe_bin:
        return 0, 0
    try:
        res = subprocess.run(
            [
                ffprobe_bin,
                "-v",
                "error",
                "-select_streams",
                "v:0",
                "-show_entries",
                "stream=width,height",
                "-of",
                "default=noprint_wrappers=1:nokey=1",
                str(video_path),
            ],
            capture_output=True,
            text=True,
            check=True,
        )
        nums = [int(x) for x in res.stdout.strip().splitlines() if x.strip().isdigit()]
        if len(nums) >= 2:
            return nums[0], nums[1]
        return 0, 0
    except Exception:
        return 0, 0


def trim_black_edges_inplace(video_path: Path) -> Path:
    """Detect and trim leading/trailing black frames from a downloaded background clip."""
    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin or not video_path.is_file():
        return video_path
    total_dur = probe_duration(video_path)
    if total_dur < 3.0:
        return video_path

    res = subprocess.run(
        [
            ffmpeg_bin,
            "-hide_banner",
            "-i",
            str(video_path),
            "-vf",
            "blackdetect=d=0.4:pix_th=0.10",
            "-f",
            "null",
            "-",
        ],
        capture_output=True,
        text=True,
    )
    trim_start = 0.0
    trim_end = total_dur
    for m in re.finditer(r"black_start:([0-9.]+)\s+black_end:([0-9.]+)", res.stderr or ""):
        b_start, b_end = float(m.group(1)), float(m.group(2))
        if b_start <= 0.2 and b_end < total_dur - 1.5:
            trim_start = max(trim_start, b_end + 0.12)
        elif b_end >= total_dur - 0.35 and b_start > 1.5:
            trim_end = min(trim_end, b_start - 0.12)

    if trim_start <= 0.0 and trim_end >= total_dur - 0.1:
        return video_path
    if trim_end - trim_start < 2.0:
        return video_path

    tmp_out = video_path.with_name(f".trim_{video_path.name}")
    cmd = [ffmpeg_bin, "-y"]
    if trim_start > 0.0:
        cmd.extend(["-ss", f"{trim_start:.2f}"])
    cmd.extend(["-i", str(video_path)])
    if trim_end < total_dur - 0.1:
        cmd.extend(["-t", f"{max(1.5, trim_end - trim_start):.2f}"])
    cmd.extend(["-c", "copy", str(tmp_out)])
    trim_res = subprocess.run(cmd, capture_output=True, text=True)
    if trim_res.returncode == 0 and tmp_out.is_file() and tmp_out.stat().st_size > 10_000:
        tmp_out.replace(video_path)
        print_substep(
            f"✂️ Đã cắt bỏ đoạn đen thừa ở {video_path.name} ({trim_start:.1f}s -> {trim_end:.1f}s)",
            style="green",
        )
    else:
        tmp_out.unlink(missing_ok=True)
    return video_path


def _choose_preferred_video(candidates: List[Path]) -> Optional[Path]:
    """Prefer vertical 9:16 background videos (height > width) while avoiding recently used clips."""
    if not candidates:
        return None
    vertical = []
    for c in candidates:
        w, h = _probe_video_size(c)
        if h > w > 0:
            vertical.append(c)
    return _pick_non_recent_clip(vertical or candidates)


def resolve_background_video(
    bg_video: Optional[str],
    preset: str = "",
    threads_obj: Optional[Dict[str, Any]] = None,
    topic_hint: str = "",
    director_prompt: str = "",
) -> Optional[Path]:
    """Locate a local background video, download a pasted URL, or auto-fetch/download by mood or preset."""
    bg_str = (bg_video or "").strip()
    if bg_str.startswith(("http://", "https://")):
        downloaded = download_video_from_url(bg_str)
        if downloaded:
            record_recent_bg_clips([downloaded])
            return downloaded

    local = _pick_local_media(bg_str, VIDEO_EXTS)
    if local:
        record_recent_bg_clips([local])
        return local

    bg_dir = Path("assets/backgrounds/video")
    if preset in ("auto-rotate", "auto-rotate-tiktok", "auto-rotate-youtube"):
        # Pick directly from ALL clean local clips not used in the last 80 renders (zero repeats!)
        if bg_dir.is_dir():
            all_clips = [
                f
                for f in bg_dir.iterdir()
                if f.is_file() and f.suffix.lower() in VIDEO_EXTS and f.stat().st_size > 50_000
            ]
            if preset == "auto-rotate-tiktok" and len(all_clips) >= 10:
                non_anime = [f for f in all_clips if not f.name.startswith("auto_anime_")]
                if non_anime:
                    all_clips = non_anime
            fresh, _ = _rank_by_recency(all_clips)
            if fresh:
                chosen = random.choice(fresh)
                record_recent_bg_clips([chosen])
                print_substep(
                    f"🎞️ Chọn nền MỚI không trùng ({len(fresh)} clip chưa dùng): {chosen.name}",
                    style="cyan",
                )
                return chosen
        ch_key = preset.replace("auto-rotate-", "") if "-" in preset[len("auto-rotate") :] else "all"
        preset = pick_rotating_bg_preset(ch_key)
        print_substep(f"🎲 Xoay vòng kiểu nền ({ch_key}): {preset}", style="cyan")
    if preset == "auto-director" or director_prompt.strip():
        plan = build_video_edit_plan(
            threads_obj=threads_obj,
            topic_hint=topic_hint,
            director_prompt=director_prompt,
        )
        director_key = f"director:{plan.mood_key}"
        print_substep(
            f"🎬 Video Director Agent đang chọn/săn clip nền hợp chủ đề '{plan.mood_key}'...",
            style="cyan",
        )
        # Reuse cached themed clip immediately if at least 1 exists, else fetch 1 cleanly
        fetched = auto_fetch_background_video(director_key, bg_dir=bg_dir, max_cache=1)
        if fetched:
            record_recent_bg_clips([fetched])
            return fetched
        if preset == "auto-director":
            preset = ""

    if not preset:
        candidates = (
            [f for f in bg_dir.iterdir() if f.is_file() and f.suffix.lower() in VIDEO_EXTS]
            if bg_dir.is_dir()
            else []
        )
        chosen = _choose_preferred_video(candidates)
        if chosen:
            record_recent_bg_clips([chosen])
        return chosen

    if preset in AUTO_BG_VIDEO_PRESETS or preset.startswith("auto:"):
        auto_vid = auto_fetch_background_video(preset, bg_dir=bg_dir)
        if auto_vid:
            record_recent_bg_clips([auto_vid])
            return auto_vid
        candidates = (
            [f for f in bg_dir.iterdir() if f.is_file() and f.suffix.lower() in VIDEO_EXTS]
            if bg_dir.is_dir()
            else []
        )
        chosen = _choose_preferred_video(candidates)
        if chosen:
            record_recent_bg_clips([chosen])
        return chosen

    json_path = Path("utils/background_videos.json")
    if not json_path.exists():
        return None
    options = json.loads(json_path.read_text(encoding="utf-8"))
    options.pop("__comment", None)
    if preset not in options:
        return None

    uri, filename, credit, _ = options[preset]
    bg_dir.mkdir(parents=True, exist_ok=True)
    target = bg_dir / f"{credit}-{filename}"
    if target.is_file():
        return target

    try:
        import yt_dlp

        print_substep(f"Downloading background video preset '{preset}'...")
        ydl_opts = {
            "format": "bestvideo[height<=1080][ext=mp4]/best[ext=mp4]",
            "outtmpl": str(target),
            "retries": 5,
        }
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            ydl.download([uri])
        return target if target.is_file() else None
    except Exception as exc:
        print_substep(
            f"Could not download background video ({exc}); using canvas background.", style="yellow"
        )
        return None


def resolve_background_audio(
    bg_audio: Optional[str],
    preset: str = "",
    threads_obj: Optional[Dict[str, Any]] = None,
    topic_hint: str = "",
    director_prompt: str = "",
    youtube_safe: bool = False,
) -> Optional[Path]:
    """Locate a local background music file or download a preset via yt-dlp if requested."""
    local = _pick_local_media(bg_audio, AUDIO_EXTS)
    if local:
        if youtube_safe and not is_youtube_safe_audio(local):
            print_substep(f"⚠️ Bỏ qua nhạc bản quyền cho YouTube: {local.name}", style="yellow")
        else:
            return local

    bg_dir = Path("assets/backgrounds/audio")
    resolved_preset = (preset or "").strip()
    if youtube_safe and resolved_preset and not is_youtube_safe_audio(resolved_preset):
        print_substep(
            f"⚠️ Preset nhạc '{resolved_preset}' có bản quyền trên YouTube -> chuyển sang 'lofi'.",
            style="yellow",
        )
        resolved_preset = "lofi"

    if resolved_preset.lower() == "auto" or director_prompt.strip():
        music_plan = analyze_music_brief(
            threads_obj=threads_obj,
            topic_hint=topic_hint,
            music_prompt=director_prompt,
            youtube_safe=youtube_safe,
        )
        resolved_preset = music_plan.preset_key
        print_substep(f"🎶 {music_plan.reason} (preset: {resolved_preset})", style="cyan")
        if director_prompt.strip() and music_plan.mood in ("dramatic_ambient", "acoustic_warm"):
            found = research_track_for_plan(
                music_plan,
                bg_dir=bg_dir,
                allow_download=True,
                youtube_safe=youtube_safe,
            )
            if found:
                return found

    if not resolved_preset:
        if youtube_safe and bg_dir.is_dir():
            safe_candidates = [
                p
                for p in sorted(bg_dir.iterdir())
                if p.is_file() and p.suffix.lower() in AUDIO_EXTS and is_youtube_safe_audio(p)
            ]
            return random.choice(safe_candidates) if safe_candidates else None
        existing = _pick_local_media(str(bg_dir), AUDIO_EXTS)
        if existing:
            return existing
        return None

    json_path = Path("utils/background_audios.json")
    if not json_path.exists():
        return None
    options = json.loads(json_path.read_text(encoding="utf-8"))
    options.pop("__comment", None)
    if resolved_preset not in options:
        return None

    uri, filename, credit = options[resolved_preset]
    bg_dir.mkdir(parents=True, exist_ok=True)
    target = bg_dir / f"{credit}-{filename}"
    if youtube_safe and (
        not is_youtube_safe_audio(resolved_preset) or not is_youtube_safe_audio(target)
    ):
        print_substep(f"⚠️ Bỏ qua nhạc bản quyền cho YouTube: {target.name}", style="yellow")
        return None
    if target.is_file():
        return target

    try:
        import yt_dlp

        print_substep(f"Downloading background music preset '{resolved_preset}'...")
        ydl_opts = {
            "outtmpl": str(target.with_suffix("")) + ".%(ext)s",
            "format": "bestaudio/best",
            "postprocessors": [
                {"key": "FFmpegExtractAudio", "preferredcodec": "mp3", "preferredquality": "192"}
            ],
            "noplaylist": True,
            "quiet": True,
        }
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            ydl.download([uri])
        return target if target.is_file() else None
    except Exception as exc:
        print_substep(
            f"Could not download background audio ({exc}); continuing voice-only.", style="yellow"
        )
        return None


def _add_card_shadow(png_path: Path, out_path: Path, radius: int = 18, pad: int = 24) -> Path:
    """Add a soft drop shadow around a card PNG so overlay cards pop crisply over bright cooking videos."""
    try:
        from PIL import ImageFilter

        with Image.open(png_path) as im:
            card = im.convert("RGBA")
        cw, ch = card.size
        shadow_canvas = Image.new("RGBA", (cw + pad * 2, ch + pad * 2), (0, 0, 0, 0))
        alpha = card.getchannel("A")
        shadow_shape = Image.new("RGBA", (cw, ch), (0, 0, 0, 115))
        shadow_canvas.paste(shadow_shape, (pad, pad + 6), mask=alpha)
        shadow_canvas = shadow_canvas.filter(ImageFilter.GaussianBlur(radius))
        shadow_canvas.alpha_composite(card, (pad, pad))
        out_path.parent.mkdir(parents=True, exist_ok=True)
        shadow_canvas.save(out_path, "PNG")
        return out_path
    except Exception:
        return png_path


def _collect_sequence_bg_clips(
    primary_clip: Path, total_duration: float, max_clips: int = 10
) -> List[Path]:
    """Build a non-repetitive sequence of clips from the same folder when primary_clip is shorter than total_duration."""
    try:
        prim_dur = probe_duration(primary_clip)
    except Exception:
        prim_dur = 0.0
    if prim_dur <= 0 or prim_dur >= total_duration - 0.5:
        return [primary_clip]

    parent = primary_clip.parent
    if not parent.is_dir():
        return [primary_clip]

    siblings = [
        p
        for p in parent.iterdir()
        if p.is_file()
        and p.suffix.lower() in VIDEO_EXTS
        and p != primary_clip
        and p.stat().st_size > 20_000
    ]
    if not siblings:
        return [primary_clip]

    # Prefer fresh clips sharing the same style prefix before falling back to recent or other styles
    stem_parts = primary_clip.stem.split("_")
    style_prefix = (
        "_".join(stem_parts[:2]) + "_"
        if len(stem_parts) >= 3 and stem_parts[0] in ("auto", "director", "agent")
        else ""
    )
    same_style = [p for p in siblings if style_prefix and p.name.startswith(style_prefix)]
    other_style = [p for p in siblings if p not in same_style]
    fresh_same, recent_same = _rank_by_recency(same_style)
    fresh_other, recent_other = _rank_by_recency(other_style)
    pool = [primary_clip, *fresh_same, *fresh_other, *recent_same, *recent_other]

    selected: List[Path] = []
    acc_dur = 0.0
    idx = 0
    while acc_dur < total_duration and len(selected) < max_clips:
        cand = pool[idx % len(pool)]
        try:
            cdur = probe_duration(cand)
        except Exception:
            cdur = 0.0
        if cdur >= 2.0:
            selected.append(cand)
            acc_dur += cdur
        idx += 1
        if idx >= len(pool) and not selected:
            break
    chosen = selected or [primary_clip]
    record_recent_bg_clips(chosen)
    return chosen


def render_threads_video(
    threads_obj: Dict[str, Any],
    segments: List[Tuple[Path, float, float]],
    voice_path: Path,
    total_duration: float,
    temp_dir: Path,
    output_path: Optional[Path] = None,
    bg_video_path: Optional[Path] = None,
    bg_audio_path: Optional[Path] = None,
    bg_audio_volume: float = 0.15,
    width: int = 1080,
    height: int = 1920,
    layout: str = "overlay",
    grid_bg: bool = True,
    topic_hint: str = "",
    director_prompt: str = "",
    auto_director: bool = True,
    thumb_output_path: Optional[Path] = None,
    youtube_safe: bool = False,
) -> Path:
    """Render the vertical 9:16 Threads Reel video with FFmpeg."""
    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin:
        raise RuntimeError("ffmpeg not found in PATH.")

    print_step("Rendering final Threads video...")
    width = _even(width)
    height = _even(height)

    results_dir = Path("results/threads")
    results_dir.mkdir(parents=True, exist_ok=True)
    default_stem = build_readable_video_stem(
        str(threads_obj.get("thread_title") or ""),
        str(threads_obj["thread_id"]),
    )
    final_path = output_path or (results_dir / f"{default_stem}.mp4")
    final_path.parent.mkdir(parents=True, exist_ok=True)

    canvas_path = temp_dir / "canvas.png"
    create_canvas_image(canvas_path, width, height, grid_bg=grid_bg)

    embedded_thumb_path: Optional[Path] = None
    if final_path.stem != "_director_preview":
        try:
            if thumb_output_path is not None:
                thumb_out = Path(thumb_output_path)
            elif final_path.name.startswith("."):
                thumb_out = temp_dir / "embedded_thumb.jpg"
            else:
                thumb_out = final_path.with_name(f"{final_path.stem}_thumb.jpg")
            best_card = next(
                (p for p, _, _ in segments if _card_has_attached_image(p)),
                segments[0][0] if segments else None,
            )
            generate_hook_thumbnail(
                threads_obj=threads_obj,
                out_path=thumb_out,
                bg_video_path=bg_video_path,
                card_png_path=best_card,
                topic_hint=topic_hint,
                director_prompt=director_prompt,
                width=width,
                height=height,
            )
            if thumb_out.is_file():
                embedded_thumb_path = thumb_out
        except Exception:
            embedded_thumb_path = None

    cmd: List[str] = [ffmpeg_bin, "-y"]
    filter_parts: List[str] = []

    # Input 0: base 9:16 canvas (looped image at 30fps)
    cmd.extend(
        ["-framerate", "30", "-loop", "1", "-t", f"{total_duration:.3f}", "-i", str(canvas_path)]
    )
    base_stream = "[0:v]"

    input_idx = 1

    edit_plan = (
        build_video_edit_plan(
            threads_obj=threads_obj,
            topic_hint=topic_hint,
            director_prompt=director_prompt,
        )
        if auto_director
        else None
    )
    if edit_plan:
        print_substep(f"🎬 Video Director Agent: {edit_plan.visual_style.style_label}", style="cyan")

    # Optional background video input (auto-sequence multiple clips when primary clip is shorter than total_duration)
    if bg_video_path and bg_video_path.is_file():
        grade_suffix = (
            f",{edit_plan.visual_style.bg_video_filter}"
            if edit_plan and edit_plan.visual_style.bg_video_filter
            else ""
        )
        bg_clips = _collect_sequence_bg_clips(bg_video_path, total_duration)
        if len(bg_clips) > 1:
            print_substep(
                f"🎞️ Tự ghép nối tiếp {len(bg_clips)} clip nền cho đủ {total_duration:.1f}s...",
                style="cyan",
            )
            tw = _even(int(width * 0.90)) if layout == "split" else width
            th = _even(int(tw * 9 / 16)) if layout == "split" else height
            seg_labels: List[str] = []
            for clip_i, clip_path in enumerate(bg_clips):
                cmd.extend(["-i", str(clip_path)])
                c_idx = input_idx
                input_idx += 1
                lbl = f"[bgseg{clip_i}]"
                filter_parts.append(
                    f"[{c_idx}:v]fps=30,scale={tw}:{th}:force_original_aspect_ratio=increase:flags=lanczos,"
                    f"crop={tw}:{th},setsar=1,format=yuv420p{lbl}"
                )
                seg_labels.append(lbl)
            concat_out = "[bgvid]" if layout == "split" else "[vbase]"
            filter_parts.append(
                f"{''.join(seg_labels)}concat=n={len(bg_clips)}:v=1:a=0,"
                f"trim=duration={total_duration:.3f},setpts=PTS-STARTPTS{grade_suffix}{concat_out}"
            )
            if layout == "split":
                video_x = (width - tw) // 2
                video_y = _even(int(height * 0.52))
                filter_parts.append(f"{base_stream}[bgvid]overlay=x={video_x}:y={video_y}[vbase]")
        else:
            vid_dur = probe_duration(bg_video_path)
            if vid_dur > total_duration + 2:
                start_offset = random.uniform(0, max(0.0, vid_dur - total_duration - 1))
                cmd.extend(
                    [
                        "-ss",
                        f"{start_offset:.2f}",
                        "-t",
                        f"{total_duration:.3f}",
                        "-i",
                        str(bg_video_path),
                    ]
                )
            else:
                cmd.extend(
                    ["-stream_loop", "-1", "-t", f"{total_duration:.3f}", "-i", str(bg_video_path)]
                )
            bg_vid_idx = input_idx
            input_idx += 1

            if layout == "split":
                panel_w = _even(int(width * 0.90))
                panel_h = _even(int(panel_w * 9 / 16))
                video_x = (width - panel_w) // 2
                video_y = _even(int(height * 0.52))
                flip_fx = "hflip," if random.random() < 0.5 else ""
                filter_parts.append(
                    f"[{bg_vid_idx}:v]fps=30,{flip_fx}scale={panel_w}:{panel_h}:force_original_aspect_ratio=increase:flags=lanczos,"
                    f"crop={panel_w}:{panel_h},setsar=1{grade_suffix}[bgvid]"
                )
                filter_parts.append(f"{base_stream}[bgvid]overlay=x={video_x}:y={video_y}[vbase]")
            else:
                flip_fx = "hflip," if random.random() < 0.5 else ""
                filter_parts.append(
                    f"[{bg_vid_idx}:v]fps=30,{flip_fx}scale={width}:{height}:force_original_aspect_ratio=increase:flags=lanczos,"
                    f"crop={width}:{height},setsar=1{grade_suffix}[vbase]"
                )
        current_v = "[vbase]"
    else:
        video_y = _even(int(height * 0.52))
        current_v = base_stream

    # Card PNG inputs
    card_w_target = _even(int(width * (0.91 if layout in ("overlay", "top") else 0.90)))
    max_card_h = max(240, (video_y - 110) if layout == "split" else int(height * 0.65))

    for seg_idx, (png_path, start_t, end_t) in enumerate(segments):
        overlay_png = (
            _add_card_shadow(png_path, temp_dir / f"shadow_{seg_idx}.png")
            if layout in ("overlay", "top")
            else png_path
        )
        with Image.open(overlay_png) as im:
            orig_w, orig_h = im.size
        scaled_w = card_w_target
        scaled_h = max(2, _even(int(orig_h * scaled_w / orig_w)))
        if scaled_h > max_card_h:
            scaled_h = _even(max_card_h)
            scaled_w = max(2, _even(int(orig_w * scaled_h / orig_h)))

        card_x = (width - scaled_w) // 2
        if layout == "split":
            upper_zone_bottom = video_y - 36
            card_y = max(80, (upper_zone_bottom - scaled_h) // 2 + 40)
            if card_y + scaled_h > upper_zone_bottom:
                card_y = max(40, upper_zone_bottom - scaled_h)
        elif (layout or "").strip().lower() in ("subtitle", "sub", "asmr"):
            # Anchor compact subtitle pill in lower-third safe zone above TikTok UI bar.
            card_y = max(140, height - scaled_h - 330)
        else:
            card_y = int(height * 0.06) if layout == "top" else (height - scaled_h) // 2

        cmd.extend(["-loop", "1", "-t", f"{total_duration:.3f}", "-i", str(overlay_png)])
        card_idx = input_idx
        input_idx += 1

        eff_start = 0.0 if seg_idx == 0 else start_t
        fade_out_t = max(eff_start, end_t - 0.15)
        fade_in_expr = "" if seg_idx == 0 else f"fade=t=in:st={eff_start:.3f}:d=0.22:alpha=1,"
        filter_parts.append(
            f"[{card_idx}:v]scale={scaled_w}:{scaled_h}:flags=lanczos,format=yuva420p,"
            f"{fade_in_expr}"
            f"fade=t=out:st={fade_out_t:.3f}:d=0.15:alpha=1,setsar=1[card{seg_idx}]"
        )
        slide_y = (
            f"{card_y}"
            if seg_idx == 0
            else f"if(lt(t-{eff_start:.3f},0.28),{card_y}+26*(1-(t-{eff_start:.3f})/0.28),{card_y})"
        )
        out_label = f"[v{seg_idx}]"
        filter_parts.append(
            f"{current_v}[card{seg_idx}]overlay=x={card_x}:y='{slide_y}':"
            f"enable='between(t,{eff_start:.3f},{end_t:.3f})'{out_label}"
        )
        current_v = out_label

    # Bake the 9:16 hook thumbnail into the first 0.10s so TikTok auto-picks it as the cover frame
    if embedded_thumb_path and total_duration > 0.3:
        cmd.extend(["-framerate", "30", "-loop", "1", "-t", "0.120", "-i", str(embedded_thumb_path)])
        thumb_idx = input_idx
        input_idx += 1
        filter_parts.append(
            f"[{thumb_idx}:v]scale={width}:{height}:flags=lanczos,setsar=1[thumb_cover]"
        )
        filter_parts.append(f"{current_v}[thumb_cover]overlay=x=0:y=0:enable='lt(t,0.10)'[vcovered]")
        current_v = "[vcovered]"

    # Ensure exact 9:16 SAR/DAR, smooth fade in/out, and BT.709 YUV420p compatibility
    v_fade = ""
    if edit_plan and total_duration > 2.0:
        fi = (
            0.0
            if embedded_thumb_path
            else min(edit_plan.visual_style.fade_video_in, total_duration * 0.2)
        )
        fo = min(edit_plan.visual_style.fade_video_out, total_duration * 0.25)
        fo_start = max(0.0, total_duration - fo)
        fade_in_part = f",fade=t=in:st=0:d={fi:.2f}" if fi > 0 else ""
        v_fade = f"{fade_in_part},fade=t=out:st={fo_start:.2f}:d={fo:.2f}"
    filter_parts.append(f"{current_v}setsar=1,setdar=9/16{v_fade},format=yuv420p[vfinal]")
    current_v = "[vfinal]"

    # Warm radio mastering on voice (-19 LUFS) when Director Agent is enabled
    active_voice_path = (
        master_voice_for_storytelling(voice_path, temp_dir / "mastered_voice.wav")
        if edit_plan
        else voice_path
    )
    cmd.extend(["-i", str(active_voice_path)])
    voice_idx = input_idx
    input_idx += 1

    # Optional background music input (mastered via Music Agent when available)
    if youtube_safe and bg_audio_path and not is_youtube_safe_audio(bg_audio_path):
        print_substep(
            f"⚠️ Không ghép nhạc bản quyền vào video YouTube: {bg_audio_path.name}",
            style="yellow",
        )
        bg_audio_path = None

    if bg_audio_path and bg_audio_path.is_file() and bg_audio_volume > 0:
        mastered_bgm: Optional[Path] = None
        if edit_plan:
            try:
                print_substep(
                    f"🎛️ Music Agent đang edit nhạc ({edit_plan.music_plan.label}: EQ ấm, -19/-27 LUFS, ducking mượt)...",
                    style="cyan",
                )
                mastered_bgm = edit_background_music(
                    source_audio=bg_audio_path,
                    out_path=temp_dir / "edited_bgm.wav",
                    total_duration=total_duration,
                    plan=edit_plan.music_plan,
                    bg_volume=bg_audio_volume,
                    voice_path=active_voice_path,
                )
            except Exception as exc:
                print_substep(f"Music Agent fallback mix chuẩn ({exc})", style="yellow")
                mastered_bgm = None

        if mastered_bgm and mastered_bgm.is_file():
            cmd.extend(["-i", str(mastered_bgm)])
            music_idx = input_idx
            input_idx += 1
            filter_parts.append(f"[{music_idx}:a]anull[bgmusic]")
        else:
            aud_dur = probe_duration(bg_audio_path)
            if aud_dur > total_duration + 2:
                aud_offset = random.uniform(0, max(0.0, aud_dur - total_duration - 1))
                cmd.extend(
                    [
                        "-ss",
                        f"{aud_offset:.2f}",
                        "-t",
                        f"{total_duration:.3f}",
                        "-i",
                        str(bg_audio_path),
                    ]
                )
            else:
                cmd.extend(
                    ["-stream_loop", "-1", "-t", f"{total_duration:.3f}", "-i", str(bg_audio_path)]
                )
            music_idx = input_idx
            input_idx += 1
            filter_parts.append(f"[{music_idx}:a]volume={bg_audio_volume:.3f}[bgmusic]")
        filter_parts.append(
            f"[{voice_idx}:a][bgmusic]amix=inputs=2:duration=first:normalize=0[aout]"
        )
        audio_map = "[aout]"
    else:
        audio_map = f"{voice_idx}:a"

    filter_complex = ";".join(filter_parts)
    encoder = detect_h264_encoder()

    cmd.extend(
        [
            "-filter_complex",
            filter_complex,
            "-map",
            current_v,
            "-map",
            audio_map,
            "-t",
            f"{total_duration:.3f}",
            "-c:v",
            encoder,
        ]
    )
    # Keep long 90-165s renders crisp at 1080p while fitting cleanly under Telegram's 50 MB bot limit
    target_v_kbps = 5500
    target_crf = 21
    if total_duration > 65.0:
        budget_kbps = int((42.0 * 8192.0) / max(1.0, total_duration)) - 160
        target_v_kbps = max(1600, min(5500, budget_kbps))
        target_crf = 23 if target_v_kbps < 3800 else 22

    if encoder == "h264_nvenc":
        cmd.extend(
            [
                "-b:v",
                f"{target_v_kbps}k",
                "-maxrate",
                f"{target_v_kbps}k",
                "-bufsize",
                f"{target_v_kbps * 2}k",
                "-pix_fmt",
                "yuv420p",
            ]
        )
    else:
        cmd.extend(
            [
                # x264 sizes its thread pool from the host's cores, which outgrows 1 GB of RAM.
                "-threads",
                "4",
                # "medium" peaked about 200 MB higher on the same render.
                "-preset",
                "veryfast",
                "-crf",
                str(target_crf),
                "-maxrate",
                f"{target_v_kbps}k",
                "-bufsize",
                f"{target_v_kbps * 2}k",
                "-pix_fmt",
                "yuv420p",
                "-colorspace",
                "bt709",
                "-color_primaries",
                "bt709",
                "-color_trc",
                "bt709",
            ]
        )

    cmd.extend(["-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", str(final_path)])

    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0:
        # The cause is at the end of stderr, and Telegram cuts long messages off.
        raise RuntimeError(f"FFmpeg render failed:\n{res.stderr[-1500:]}")

    print_substep(f"Done! Video saved to: {final_path}", style="bold green")
    if final_path.stem != "_director_preview" and not final_path.name.startswith("."):
        try:
            from threads.affiliate_agent import (
                create_affiliate_report_for_video,
                research_affiliate_products,
            )

            raw_title = _clean_raw_threads_text(
                str(threads_obj.get("thread_title") or ""), remove_emojis=True
            )
            aff_preview = research_affiliate_products(raw_title, threads_obj.get("comments", []))
            if (topic_hint or "").strip().lower() == "affiliate" or aff_preview.get("has_product"):
                aff_rep = create_affiliate_report_for_video(
                    final_path,
                    threads_obj=threads_obj,
                    fetch_tiktok_links=False,
                )
                print_substep(
                    f"🛒 Gợi ý Affiliate TikTok Shop: {aff_rep.get('summary') or aff_rep.get('primary_keyword')}",
                    style="cyan",
                )
        except Exception:
            pass
    # Persist publishing metadata alongside the video, outside disposable temp files.
    final_path.with_suffix(".source.json").write_text(
        json.dumps(
            {
                "thread_title": threads_obj.get("thread_title", ""),
                "thread_author": threads_obj.get("thread_author", ""),
                "thread_url": threads_obj.get("thread_url", ""),
                "thread_id": threads_obj.get("thread_id", ""),
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    return final_path


def create_preview_thread_card(
    out_path: Path,
    title_text: str,
    author: str = "threads.director",
    theme: str = "light",
) -> Path:
    """Create a realistic crisp Threads preview card PNG for the 5-second Director preview video."""
    import textwrap

    from PIL import ImageFont

    is_dark = (theme or "").strip().lower() == "dark"
    bg_color = (24, 24, 27, 245) if is_dark else (255, 255, 255, 248)
    fg_color = (244, 244, 245, 255) if is_dark else (18, 18, 22, 255)
    muted_color = (161, 161, 170, 255) if is_dark else (110, 118, 129, 255)
    accent_color = (59, 130, 246, 255)

    w = 900
    pad = 42
    font_body = _load_vi_font(34, bold=False)
    font_hdr = _load_vi_font(30, bold=True)

    wrapped = textwrap.wrap(title_text.strip(), width=38) or [""]
    line_h = 46
    h = pad * 2 + 64 + len(wrapped) * line_h + 26

    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.rounded_rectangle([(0, 0), (w - 1, h - 1)], radius=28, fill=bg_color)
    draw.ellipse([(pad, pad), (pad + 46, pad + 46)], fill=accent_color)
    draw.text((pad + 62, pad + 8), f"@{author}", fill=fg_color, font=font_hdr)
    draw.text((w - pad - 150, pad + 10), "Preview", fill=muted_color, font=font_hdr)

    y = pad + 72
    for line in wrapped:
        draw.text((pad, y), line, fill=fg_color, font=font_body)
        y += line_h

    out_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_path, "PNG")
    return out_path


def _resolve_og_image_from_url(page_url: str) -> str:
    """Best-effort fetch of product image from a TikTok Shop link (og_info) or standard og:image meta tag."""
    import urllib.parse
    import urllib.request

    url = (page_url or "").strip()
    if not url.lower().startswith(("http://", "https://")):
        return ""
    try:
        req = urllib.request.Request(
            url,
            headers={
                "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36"
            },
        )
        with urllib.request.urlopen(req, timeout=12) as resp:
            final_url = resp.geturl()
            qs = urllib.parse.parse_qs(urllib.parse.urlparse(final_url).query)
            og_raw = (qs.get("og_info") or [""])[0]
            if og_raw:
                try:
                    og_obj = json.loads(og_raw)
                    og_img = str(og_obj.get("image") or "").strip()
                    if og_img:
                        return og_img.replace("resize-webp:260:260.webp", "resize-webp:800:800.webp")
                except Exception:
                    pass
            raw_html = resp.read(250_000).decode("utf-8", errors="ignore")
        m = re.search(
            r'<meta[^>]+property=["\']og:image["\'][^>]+content=["\']([^"\']+)["\']',
            raw_html,
            flags=re.IGNORECASE,
        ) or re.search(
            r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+property=["\']og:image["\']',
            raw_html,
            flags=re.IGNORECASE,
        )
        return m.group(1).strip() if m else ""
    except Exception:
        return ""


def create_product_showcase_card(
    out_path: Path,
    product_image: str,
    product_title: str = "",
    theme: str = "light",
) -> Optional[Path]:
    """Render a clean end-card displaying the affiliate product photo from a URL or local path."""
    import io
    import textwrap
    import urllib.request

    from PIL import ImageOps

    src = (product_image or "").strip()
    if not src:
        return None

    try:
        if src.lower().startswith(("http://", "https://")):
            req = urllib.request.Request(
                src,
                headers={
                    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36"
                },
            )
            with urllib.request.urlopen(req, timeout=15) as resp:
                raw_bytes = resp.read()
            prod_im = Image.open(io.BytesIO(raw_bytes)).convert("RGBA")
        else:
            local_p = Path(src).expanduser()
            if not local_p.is_file():
                print_substep(f"⚠️ Không tìm thấy ảnh sản phẩm: {src}", style="yellow")
                return None
            prod_im = Image.open(local_p).convert("RGBA")
    except Exception as exc:
        print_substep(f"⚠️ Không tải được ảnh sản phẩm ({exc})", style="yellow")
        return None

    is_dark = (theme or "").strip().lower() == "dark"
    bg_color = (24, 24, 27, 252) if is_dark else (255, 255, 255, 252)
    fg_color = (244, 244, 245, 255) if is_dark else (18, 18, 22, 255)
    muted_color = (161, 161, 170, 255) if is_dark else (105, 112, 122, 255)
    badge_bg = (250, 204, 21, 255)
    badge_fg = (18, 18, 22, 255)

    w = 940
    pad_x = 44
    pad_y = 40
    badge_h = 46
    font_badge = _load_vi_font(25, bold=True)
    font_title = _load_vi_font(34, bold=True)
    font_sub = _load_vi_font(25, bold=False)

    max_img_w = w - pad_x * 2
    max_img_h = 740
    prod_fit = ImageOps.contain(prod_im, (max_img_w, max_img_h))

    clean_title = re.sub(
        r"\s+", " ", "".join(ch for ch in (product_title or "").strip() if ord(ch) <= 0xFFFF)
    ).strip()
    wrapped = textwrap.wrap(clean_title, width=36)[:2] if clean_title else []
    title_h = (len(wrapped) * 44 + 18) if wrapped else 0
    footer_h = 38

    h = pad_y * 2 + badge_h + 26 + prod_fit.height + 24 + title_h + footer_h
    card = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(card)
    draw.rounded_rectangle([(0, 0), (w - 1, h - 1)], radius=32, fill=bg_color)

    badge_label = "SẢN PHẨM TRONG VIDEO"
    bb = draw.textbbox((0, 0), badge_label, font=font_badge)
    bw = (bb[2] - bb[0]) + 40
    bx = (w - bw) // 2
    draw.rounded_rectangle([(bx, pad_y), (bx + bw, pad_y + badge_h)], radius=20, fill=badge_bg)
    draw.text((bx + 20, pad_y + 9), badge_label, fill=badge_fg, font=font_badge)

    cur_y = pad_y + badge_h + 26
    ix = (w - prod_fit.width) // 2
    mask = Image.new("L", prod_fit.size, 0)
    ImageDraw.Draw(mask).rounded_rectangle(
        [(0, 0), (prod_fit.width - 1, prod_fit.height - 1)], radius=22, fill=255
    )
    card.paste(prod_fit, (ix, cur_y), mask)
    cur_y += prod_fit.height + 24

    for line in wrapped:
        lb = draw.textbbox((0, 0), line, font=font_title)
        lw = lb[2] - lb[0]
        draw.text(((w - lw) // 2, cur_y), line, fill=fg_color, font=font_title)
        cur_y += 44
    if wrapped:
        cur_y += 12

    sub_label = "Tham khảo ngay ở giỏ hàng góc trái bên dưới nhé"
    sb = draw.textbbox((0, 0), sub_label, font=font_sub)
    sw = sb[2] - sb[0]
    draw.text(((w - sw) // 2, cur_y), sub_label, fill=muted_color, font=font_sub)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    card.save(out_path, "PNG")
    return out_path


_LEGACY_OUTFIT_OUTRO_SNIPPET = "mấy bà thích mặc tối giản hay phối nhiều đồ"
_DISABLE_OUTRO_VALUES = {"none", "off", "false", "0", "no"}
_OUTFIT_OUTRO_KEYWORDS = (
    "phối đồ",
    "ăn mặc",
    "tối giản",
    "mặc đồ",
    "outfit",
    "mix đồ",
    "chân váy",
    "áo khoác",
    "quần jeans",
    "quần áo",
    "váy ",
)

_OUTRO_RULES: Tuple[Tuple[Tuple[str, ...], str], ...] = (
    (
        _OUTFIT_OUTRO_KEYWORDS,
        "Còn mấy bà thích mặc tối giản hay phối nhiều đồ? Comment bên dưới cho Mèo biết nha 🐾",
    ),
    (
        (
            "xin link",
            "son ",
            "kem ",
            "chống nắng",
            "sữa rửa mặt",
            "skincare",
            "makeup",
            "shopee",
            "tiktok shop",
            "mua ở đâu",
            "đồ gia dụng",
            "rcm",
            "recommend",
            "review",
            "món này",
            "giá bao nhiêu",
            "order",
        ),
        "Có bà nào dùng thử món này chưa cho Mèo xin review thật nhé? Comment bên dưới nha 🐾",
    ),
    (
        (
            "sa thải",
            "layoff",
            "thất nghiệp",
            "nghỉ việc",
            "chuyển nghề",
            "bỏ việc",
            "đuổi việc",
            "tìm việc",
            "mất việc",
        ),
        "Gặp cảnh này bạn chọn ráng tìm tiếp hay rẽ hướng mới luôn? Comment chia sẻ cùng Mèo nha 🐾",
    ),
    (
        (
            "tiết kiệm",
            "chi tiêu",
            "tài chính cá nhân",
            "thuê trọ",
            "mua nhà",
            "tiền nhà",
            "ngân sách",
            "trả góp",
            "nợ ",
            "để dành",
            "15tr",
        ),
        "Tầm thu nhập này bạn chia tiền sao cho dư được chút đỉnh? Comment bí quyết cho mình biết nha 👇",
    ),
    (
        (
            "chia tay",
            "người yêu",
            "nyc",
            "crush",
            "hẹn hò",
            "first date",
            "ở chung",
            "tình yêu",
            "red flag",
            "ngoại tình",
            "hợp đồng",
            "yêu nhau",
        ),
        "Nếu là bạn trong chuyện này thì bạn xử lý sao? Kể mình nghe bên dưới nha 👇",
    ),
    (
        (
            "đi làm",
            "sếp",
            "đồng nghiệp",
            "công ty",
            "văn phòng",
            "hr",
            "thực tập",
            "deadline",
            "kpi",
            "phỏng vấn",
            "tăng ca",
        ),
        "Đi làm gặp tình huống này bạn chọn nhịn cho êm hay nói thẳng? Comment cho mình biết nha 👇",
    ),
    (
        (
            "bố mẹ",
            "ba mẹ",
            "mẹ chồng",
            "gia đình",
            "về quê",
            "con cái",
            "lấy chồng",
            "lấy vợ",
            "vợ chồng",
        ),
        "Chuyện gia đình đúng là khó xử nhỉ... Bạn thấy sao mới vẹn đôi đường? Comment cho mình biết nha 👇",
    ),
    (
        (
            "áp lực",
            "overthinking",
            "ovtk",
            "mệt mỏi",
            "cô đơn",
            "khóc",
            "tâm sự",
            "trầm cảm",
            "thi cử",
            "học hành",
        ),
        "Ai cũng từng có lúc nặng lòng như vậy nhỉ... Comment tâm sự cùng mình cho nhẹ bớt nha 👇",
    ),
)

_OUTRO_TOPIC_FALLBACKS: Dict[str, str] = {
    "affiliate": "Có bà nào dùng thử món này chưa cho mình xin review thật nhé? Comment bên dưới nha 👇",
    "tai_chinh": "Tầm thu nhập này bạn chia tiền sao cho dư được chút đỉnh? Comment bí quyết cho mình biết nha 👇",
    "tinh_yeu": "Nếu là bạn trong chuyện này thì bạn xử lý sao? Kể mình nghe bên dưới nha 👇",
    "cong_so": "Đi làm gặp tình huống này bạn chọn nhịn cho êm hay nói thẳng? Comment cho mình biết nha 👇",
    "tam_su": "Ai cũng từng có lúc nặng lòng như vậy nhỉ... Comment tâm sự cùng mình cho nhẹ bớt nha 👇",
}


def _build_smart_outro_fallback(
    title: str,
    comments: List[str],
    topic_hint: str = "",
) -> str:
    """Pick a topic-matched discussion CTA from post title, top comments, and topic hint."""
    title_l = f" {title.lower()} "
    combined_l = f" {title.lower()} {' '.join(comments).lower()} "
    for text_scope in (title_l, combined_l):
        for keywords, outro in _OUTRO_RULES:
            if any(kw in text_scope for kw in keywords):
                return outro
    t_key = (topic_hint or "").strip().lower()
    if t_key in _OUTRO_TOPIC_FALLBACKS:
        return _OUTRO_TOPIC_FALLBACKS[t_key]
    return "Còn bạn thấy chuyện này thế nào, bạn sẽ xử lý sao? Comment bên dưới cho Mèo biết nha 🐾"


def resolve_outro_text_for_threads(
    threads_obj: Dict[str, Any],
    outro_text: str = "",
    topic_hint: str = "",
    ai_provider: str = "none",
    ai_api_key: Optional[str] = None,
    ai_model: Optional[str] = None,
) -> str:
    """Resolve the end-of-video discussion CTA text, tailoring 'auto' (or mismatched legacy text) to the post."""
    raw = (outro_text or "").strip()
    if not raw or raw.lower() in _DISABLE_OUTRO_VALUES:
        return ""

    raw_title = _clean_raw_threads_text(
        str(threads_obj.get("thread_title") or ""), remove_emojis=True
    )
    raw_comments = [
        _clean_raw_threads_text(str(c.get("comment_body") or ""), remove_emojis=True)[:140]
        for c in (threads_obj.get("comments") or [])[:3]
        if c.get("comment_body")
    ]
    combined_lower = f" {raw_title.lower()} {' '.join(raw_comments).lower()} "

    is_auto = raw.lower() == "auto"
    if not is_auto and _LEGACY_OUTFIT_OUTRO_SNIPPET in raw.lower():
        # Guard against stale outfit CTA saved in config when the actual post is unrelated.
        if not any(kw in combined_lower for kw in _OUTFIT_OUTRO_KEYWORDS):
            is_auto = True

    if not is_auto:
        return raw

    if raw_title:
        from threads.channel_config import get_channel_branding

        branding = get_channel_branding()
        brand_name = branding["brand_name"]
        outro_sig = branding["outro_signature"]
        ai_prompt = (
            f"Bạn là biên tập viên kênh TikTok & YouTube Shorts tiếng Việt của '{brand_name}'. "
            "Hãy đọc kỹ BÀI VIẾT CHÍNH (nội dung gốc của chủ thớt) để viết ĐÚNG 1 câu hỏi thảo luận cuối video.\n"
            "Yêu cầu bắt buộc:\n"
            "- Câu hỏi phải bám sát CHỦ ĐỀ CHÍNH của bài viết gốc (tuyệt đối KHÔNG lấy riêng lẻ 1 chi tiết của 1 bình luận phụ để hỏi như thể đó là nội dung chính).\n"
            "- Tiếng Việt tự nhiên, gần gũi, hoàn chỉnh ngữ pháp, dài 14-24 chữ (tối đa 120 ký tự).\n"
            f"- Kết thúc tự nhiên bằng '{outro_sig}'.\n"
            "- Chỉ trả về đúng câu đó, KHÔNG ngoặc kép, KHÔNG gạch đầu dòng, KHÔNG bịa chi tiết ngoài bài."
        )
        comment_lines = "\n".join(f"- {c}" for c in raw_comments) if raw_comments else "(chưa có)"
        user_msg = (
            f"Chủ đề: {topic_hint or 'chung'}\n"
            f"BÀI VIẾT CHÍNH (ưu tiên bám sát 100%): {raw_title[:420]}\n"
            f"Một vài bình luận tham khảo thêm (chỉ để hiểu không khí):\n{comment_lines}"
        )
        ai_out = ai_generate_short_text(
            system_prompt=ai_prompt,
            user_content=user_msg,
            provider=ai_provider,
            api_key=ai_api_key,
            model=ai_model,
            timeout=12,
            temperature=0.4,
        )
        if ai_out:
            joined = re.sub(r"\s+", " ", ai_out).strip()
            cleaned = re.sub(r'^["\'\-\•\s]+|["\'\s]+$', "", joined).strip()
            has_outfit_in_post = any(kw in combined_lower for kw in _OUTFIT_OUTRO_KEYWORDS)
            last_word = (cleaned.rstrip(".!?🐾 ").split() or [""])[-1].lower()
            is_truncated = last_word in {
                "mà",
                "và",
                "nhưng",
                "của",
                "để",
                "khi",
                "nếu",
                "vì",
                "thì",
                "là",
                "với",
                "cho",
                "r",
                "như",
                "từ",
            } or (len(last_word) == 1 and last_word.isalpha())
            has_proper_ending = bool(
                re.search(r"(?:[.!?🐾]|nha|nhé|ạ|không|sao|nào|đâu)\s*$", cleaned, re.IGNORECASE)
            )
            if (
                32 <= len(cleaned) <= 155
                and not is_truncated
                and has_proper_ending
                and (_LEGACY_OUTFIT_OUTRO_SNIPPET not in cleaned.lower() or has_outfit_in_post)
            ):
                return cleaned

    return _build_smart_outro_fallback(raw_title, raw_comments, topic_hint=topic_hint)


def _generate_ad_pitch_with_gemini(
    product_title: str = "",
    post_title: str = "",
    api_key: str = "",
    model: str = "",
) -> str:
    """Generate a natural 2-sentence Vietnamese TikTok Affiliate sales pitch for the final seconds."""
    prod = (product_title or "").strip()
    fallback = (
        f"Hiện tại {prod} đang có ưu đãi giá rất hời trên giỏ hàng góc trái bên dưới. "
        f"Mấy bà nào đang cần tìm mua thì bấm vào giỏ hàng xem chi tiết và chốt đơn sớm nha!"
        if prod
        else "Món này hiện đang có giá rất hời trên giỏ hàng góc trái bên dưới. Mấy bà nào ưng thì bấm vào giỏ hàng tham khảo ngay nha!"
    )
    resolved_key = (api_key or "").strip()
    if not resolved_key:
        try:
            from threads.channel_config import load_runtime_config

            resolved_key = str(load_runtime_config().get("ai_spellcheck_api_key") or "").strip()
        except Exception:
            resolved_key = ""
    if not resolved_key:
        return fallback
    try:
        prompt = (
            "Viết 1 đoạn văn quảng cáo ngắn gọn (2 câu, 35-55 từ) bằng tiếng Việt tự nhiên để đọc ở 8 giây cuối video TikTok.\n"
            "- Giới thiệu tổng quan công dụng/điểm nổi bật của sản phẩm và kêu gọi mấy bà bấm giỏ hàng góc trái.\n"
            "- KHÔNG viết câu hỏi thảo luận, KHÔNG emoji, KHÔNG gạch đầu dòng, KHÔNG ngoặc kép."
        )
        user_msg = f"Sản phẩm cần quảng cáo: {prod or '(theo bài viết)'}\nNgữ cảnh bài: {(post_title or '')[:240]}"
        out = ai_generate_short_text(
            system_prompt=prompt,
            user_content=user_msg,
            provider="gemini",
            api_key=resolved_key,
            model=model or None,
            timeout=12,
            temperature=0.5,
        )
        cleaned = re.sub(r'^["\'\-\•\s]+|["\'\s]+$', "", (out or "").strip())
        if 25 <= len(cleaned) <= 320:
            return cleaned
    except Exception:
        pass
    return fallback


def create_five_star_review_card(
    out_path: Path,
    review_text: str,
    review_image: str = "",
    reviewer_name: str = "Khách đã mua",
    variant: str = "",
    theme: str = "dark",
) -> Path:
    """Create a TikTok Shop / Shopee 5-star buyer review card PNG (photo + 5 stars + review text)."""
    import io
    import textwrap
    import urllib.request

    from PIL import ImageOps

    is_dark = (theme or "dark").strip().lower() != "light"
    bg_color = (22, 22, 26, 250) if is_dark else (255, 255, 255, 252)
    fg_color = (244, 244, 245, 255) if is_dark else (18, 18, 22, 255)
    muted_color = (161, 161, 170, 255) if is_dark else (105, 112, 122, 255)
    star_color = (250, 204, 21, 255)

    w = 940
    pad_x = 40
    pad_y = 34
    font_name = _load_vi_font(28, bold=True)
    font_meta = _load_vi_font(24, bold=False)
    font_body = _load_vi_font(33, bold=False)

    prod_fit = None
    src = (review_image or "").strip()
    if src:
        try:
            if src.lower().startswith(("http://", "https://")):
                req = urllib.request.Request(src, headers={"User-Agent": "Mozilla/5.0"})
                with urllib.request.urlopen(req, timeout=15) as resp:
                    im = Image.open(io.BytesIO(resp.read())).convert("RGBA")
            else:
                im = Image.open(Path(src).expanduser()).convert("RGBA")
            prod_fit = ImageOps.contain(im, (w - pad_x * 2, 680))
        except Exception:
            prod_fit = None

    clean_text = re.sub(
        r"\s+", " ", "".join(ch for ch in (review_text or "").strip() if ord(ch) <= 0xFFFF)
    ).strip()
    wrapped = textwrap.wrap(clean_text, width=42) or [""]
    line_h = 46

    img_h = (prod_fit.height + 24) if prod_fit else 0
    meta_h = 42 + (34 if variant else 0) + 16
    h = pad_y * 2 + img_h + meta_h + len(wrapped) * line_h

    card = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(card)
    draw.rounded_rectangle([(0, 0), (w - 1, h - 1)], radius=30, fill=bg_color)

    cur_y = pad_y
    if prod_fit:
        ix = (w - prod_fit.width) // 2
        mask = Image.new("L", prod_fit.size, 0)
        ImageDraw.Draw(mask).rounded_rectangle(
            [(0, 0), (prod_fit.width - 1, prod_fit.height - 1)], radius=22, fill=255
        )
        card.paste(prod_fit, (ix, cur_y), mask)
        cur_y += prod_fit.height + 24

    name_clean = re.sub(r"\s+", " ", reviewer_name or "Khách đã mua").strip()[:28]
    draw.text((pad_x, cur_y), name_clean, fill=fg_color, font=font_name)
    nb = draw.textbbox((pad_x, cur_y), name_clean, font=font_name)
    sx = nb[2] + 16
    sy = cur_y + 15
    import math as _math

    for i in range(5):
        cx = sx + i * 30
        pts = []
        for k in range(10):
            ang = -_math.pi / 2 + k * _math.pi / 5
            r = 12 if k % 2 == 0 else 5.2
            pts.append((cx + r * _math.cos(ang), sy + r * _math.sin(ang)))
        draw.polygon(pts, fill=star_color)
    cur_y += 42
    if variant:
        draw.text((pad_x, cur_y), f"Mặt hàng: {variant.strip()}", fill=muted_color, font=font_meta)
        cur_y += 34
    cur_y += 12

    for line in wrapped:
        draw.text((pad_x, cur_y), line, fill=fg_color, font=font_body)
        cur_y += line_h

    out_path.parent.mkdir(parents=True, exist_ok=True)
    card.save(out_path, "PNG")
    return out_path


def create_subtitle_card_image(
    out_path: Path,
    text: str,
    badge_text: str = "",
) -> Path:
    """Create a sleek translucent dark-pill subtitle overlay for ASMR storytelling mode."""
    import textwrap

    display_text = "".join(ch for ch in (text or "").strip() if ord(ch) <= 0xFFFF).strip()
    display_text = re.sub(r"\s+", " ", display_text)
    if not display_text:
        display_text = "..."

    w = 940
    pad_x = 34
    pad_y = 26
    font_body = _load_vi_font(34, bold=True)
    font_badge = _load_vi_font(22, bold=True)

    wrapped = textwrap.wrap(display_text, width=36) or [""]
    line_h = 48
    badge_h = 36 if badge_text else 0
    badge_gap = 14 if badge_text else 0
    h = pad_y * 2 + badge_h + badge_gap + len(wrapped) * line_h

    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.rounded_rectangle([(0, 0), (w - 1, h - 1)], radius=24, fill=(14, 16, 22, 205))

    cur_y = pad_y
    if badge_text:
        bb = draw.textbbox((0, 0), badge_text, font=font_badge)
        bw = (bb[2] - bb[0]) + 28
        bx = (w - bw) // 2
        draw.rounded_rectangle(
            [(bx, cur_y), (bx + bw, cur_y + badge_h)], radius=16, fill=(250, 204, 21, 245)
        )
        draw.text((bx + 14, cur_y + 6), badge_text, fill=(18, 18, 22, 255), font=font_badge)
        cur_y += badge_h + badge_gap

    for line in wrapped:
        lb = draw.textbbox((0, 0), line, font=font_body)
        lw = lb[2] - lb[0]
        lx = max(pad_x, (w - lw) // 2)
        draw.text(
            (lx, cur_y),
            line,
            fill=(255, 255, 255, 255),
            font=font_body,
            stroke_width=2,
            stroke_fill=(0, 0, 0, 220),
        )
        cur_y += line_h

    out_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_path, "PNG")
    return out_path


def _resolve_og_image_from_url(page_url: str) -> str:
    """Best-effort fetch of product image from a TikTok Shop link (og_info) or standard og:image meta tag."""
    import urllib.parse
    import urllib.request

    url = (page_url or "").strip()
    if not url.lower().startswith(("http://", "https://")):
        return ""
    try:
        req = urllib.request.Request(
            url,
            headers={
                "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36"
            },
        )
        with urllib.request.urlopen(req, timeout=12) as resp:
            final_url = resp.geturl()
            qs = urllib.parse.parse_qs(urllib.parse.urlparse(final_url).query)
            og_raw = (qs.get("og_info") or [""])[0]
            if og_raw:
                try:
                    og_obj = json.loads(og_raw)
                    og_img = str(og_obj.get("image") or "").strip()
                    if og_img:
                        return og_img.replace("resize-webp:260:260.webp", "resize-webp:800:800.webp")
                except Exception:
                    pass
            raw_html = resp.read(250_000).decode("utf-8", errors="ignore")
        m = re.search(
            r'<meta[^>]+property=["\']og:image["\'][^>]+content=["\']([^"\']+)["\']',
            raw_html,
            flags=re.IGNORECASE,
        ) or re.search(
            r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+property=["\']og:image["\']',
            raw_html,
            flags=re.IGNORECASE,
        )
        return m.group(1).strip() if m else ""
    except Exception:
        return ""


def create_product_showcase_card(
    out_path: Path,
    product_image: str,
    product_title: str = "",
    theme: str = "light",
) -> Optional[Path]:
    """Render a clean end-card displaying the affiliate product photo from a URL or local path."""
    import io
    import textwrap
    import urllib.request

    from PIL import ImageOps

    src = (product_image or "").strip()
    if not src:
        return None

    try:
        if src.lower().startswith(("http://", "https://")):
            req = urllib.request.Request(
                src,
                headers={
                    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36"
                },
            )
            with urllib.request.urlopen(req, timeout=15) as resp:
                raw_bytes = resp.read()
            prod_im = Image.open(io.BytesIO(raw_bytes)).convert("RGBA")
        else:
            local_p = Path(src).expanduser()
            if not local_p.is_file():
                print_substep(f"⚠️ Không tìm thấy ảnh sản phẩm: {src}", style="yellow")
                return None
            prod_im = Image.open(local_p).convert("RGBA")
    except Exception as exc:
        print_substep(f"⚠️ Không tải được ảnh sản phẩm ({exc})", style="yellow")
        return None

    is_dark = (theme or "").strip().lower() == "dark"
    bg_color = (24, 24, 27, 252) if is_dark else (255, 255, 255, 252)
    fg_color = (244, 244, 245, 255) if is_dark else (18, 18, 22, 255)
    muted_color = (161, 161, 170, 255) if is_dark else (105, 112, 122, 255)
    badge_bg = (250, 204, 21, 255)
    badge_fg = (18, 18, 22, 255)

    w = 940
    pad_x = 44
    pad_y = 40
    badge_h = 46
    font_badge = _load_vi_font(25, bold=True)
    font_title = _load_vi_font(34, bold=True)
    font_sub = _load_vi_font(25, bold=False)

    max_img_w = w - pad_x * 2
    max_img_h = 740
    prod_fit = ImageOps.contain(prod_im, (max_img_w, max_img_h))

    clean_title = re.sub(
        r"\s+", " ", "".join(ch for ch in (product_title or "").strip() if ord(ch) <= 0xFFFF)
    ).strip()
    wrapped = textwrap.wrap(clean_title, width=36)[:2] if clean_title else []
    title_h = (len(wrapped) * 44 + 18) if wrapped else 0
    footer_h = 38

    h = pad_y * 2 + badge_h + 26 + prod_fit.height + 24 + title_h + footer_h
    card = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(card)
    draw.rounded_rectangle([(0, 0), (w - 1, h - 1)], radius=32, fill=bg_color)

    badge_label = "SẢN PHẨM TRONG VIDEO"
    bb = draw.textbbox((0, 0), badge_label, font=font_badge)
    bw = (bb[2] - bb[0]) + 40
    bx = (w - bw) // 2
    draw.rounded_rectangle([(bx, pad_y), (bx + bw, pad_y + badge_h)], radius=20, fill=badge_bg)
    draw.text((bx + 20, pad_y + 9), badge_label, fill=badge_fg, font=font_badge)

    cur_y = pad_y + badge_h + 26
    ix = (w - prod_fit.width) // 2
    mask = Image.new("L", prod_fit.size, 0)
    ImageDraw.Draw(mask).rounded_rectangle(
        [(0, 0), (prod_fit.width - 1, prod_fit.height - 1)], radius=22, fill=255
    )
    card.paste(prod_fit, (ix, cur_y), mask)
    cur_y += prod_fit.height + 24

    for line in wrapped:
        lb = draw.textbbox((0, 0), line, font=font_title)
        lw = lb[2] - lb[0]
        draw.text(((w - lw) // 2, cur_y), line, fill=fg_color, font=font_title)
        cur_y += 44
    if wrapped:
        cur_y += 12

    sub_label = "Tham khảo ngay ở giỏ hàng góc trái bên dưới nhé"
    sb = draw.textbbox((0, 0), sub_label, font=font_sub)
    sw = sb[2] - sb[0]
    draw.text(((w - sw) // 2, cur_y), sub_label, fill=muted_color, font=font_sub)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    card.save(out_path, "PNG")
    return out_path


def create_outro_card_image(
    out_path: Path,
    outro_text: str,
    theme: str = "light",
) -> Path:
    """Create a crisp Threads-style discussion outro card PNG for the end of the video."""
    import textwrap

    is_dark = (theme or "").strip().lower() == "dark"
    bg_color = (24, 24, 27, 250) if is_dark else (255, 255, 255, 252)
    fg_color = (244, 244, 245, 255) if is_dark else (18, 18, 22, 255)
    muted_color = (161, 161, 170, 255) if is_dark else (110, 118, 129, 255)
    badge_bg = (250, 204, 21, 255)
    badge_fg = (18, 18, 22, 255)

    display_text = "".join(ch for ch in outro_text.strip() if ord(ch) <= 0xFFFF).strip()
    display_text = re.sub(r"\s+", " ", display_text)

    w = 940
    pad_x = 48
    pad_y = 44
    font_badge = _load_vi_font(26, bold=True)
    font_body = _load_vi_font(38, bold=True)
    font_sub = _load_vi_font(26, bold=False)

    wrapped = textwrap.wrap(display_text, width=33) or [""]
    line_h = 54
    badge_h = 46
    footer_h = 40
    h = pad_y * 2 + badge_h + 26 + len(wrapped) * line_h + 22 + footer_h

    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.rounded_rectangle([(0, 0), (w - 1, h - 1)], radius=30, fill=bg_color)

    badge_label = "BÀN LUẬN CHÚT NHA"
    bb = draw.textbbox((0, 0), badge_label, font=font_badge)
    bw = (bb[2] - bb[0]) + 36
    bh = badge_h
    bx = (w - bw) // 2
    draw.rounded_rectangle([(bx, pad_y), (bx + bw, pad_y + bh)], radius=20, fill=badge_bg)
    draw.text((bx + 18, pad_y + 9), badge_label, fill=badge_fg, font=font_badge)

    cur_y = pad_y + badge_h + 28
    for line in wrapped:
        lb = draw.textbbox((0, 0), line, font=font_body)
        lw = lb[2] - lb[0]
        lx = max(pad_x, (w - lw) // 2)
        draw.text((lx, cur_y), line, fill=fg_color, font=font_body)
        cur_y += line_h

    sub_label = "Để lại bình luận bên dưới nhé >>"
    sb = draw.textbbox((0, 0), sub_label, font=font_sub)
    sw = sb[2] - sb[0]
    draw.text(((w - sw) // 2, cur_y + 14), sub_label, fill=muted_color, font=font_sub)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_path, "PNG")
    return out_path


def _resolve_og_image_from_url(page_url: str) -> str:
    """Best-effort fetch of product image from a TikTok Shop link (og_info) or standard og:image meta tag."""
    import urllib.parse
    import urllib.request

    url = (page_url or "").strip()
    if not url.lower().startswith(("http://", "https://")):
        return ""
    try:
        req = urllib.request.Request(
            url,
            headers={
                "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36"
            },
        )
        with urllib.request.urlopen(req, timeout=12) as resp:
            final_url = resp.geturl()
            qs = urllib.parse.parse_qs(urllib.parse.urlparse(final_url).query)
            og_raw = (qs.get("og_info") or [""])[0]
            if og_raw:
                try:
                    og_obj = json.loads(og_raw)
                    og_img = str(og_obj.get("image") or "").strip()
                    if og_img:
                        return og_img.replace("resize-webp:260:260.webp", "resize-webp:800:800.webp")
                except Exception:
                    pass
            raw_html = resp.read(250_000).decode("utf-8", errors="ignore")
        m = re.search(
            r'<meta[^>]+property=["\']og:image["\'][^>]+content=["\']([^"\']+)["\']',
            raw_html,
            flags=re.IGNORECASE,
        ) or re.search(
            r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+property=["\']og:image["\']',
            raw_html,
            flags=re.IGNORECASE,
        )
        return m.group(1).strip() if m else ""
    except Exception:
        return ""


def create_product_showcase_card(
    out_path: Path,
    product_image: str,
    product_title: str = "",
    theme: str = "light",
) -> Optional[Path]:
    """Render a clean end-card displaying the affiliate product photo from a URL or local path."""
    import io
    import textwrap
    import urllib.request

    from PIL import ImageOps

    src = (product_image or "").strip()
    if not src:
        return None

    try:
        if src.lower().startswith(("http://", "https://")):
            req = urllib.request.Request(
                src,
                headers={
                    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36"
                },
            )
            with urllib.request.urlopen(req, timeout=15) as resp:
                raw_bytes = resp.read()
            prod_im = Image.open(io.BytesIO(raw_bytes)).convert("RGBA")
        else:
            local_p = Path(src).expanduser()
            if not local_p.is_file():
                print_substep(f"⚠️ Không tìm thấy ảnh sản phẩm: {src}", style="yellow")
                return None
            prod_im = Image.open(local_p).convert("RGBA")
    except Exception as exc:
        print_substep(f"⚠️ Không tải được ảnh sản phẩm ({exc})", style="yellow")
        return None

    is_dark = (theme or "").strip().lower() == "dark"
    bg_color = (24, 24, 27, 252) if is_dark else (255, 255, 255, 252)
    fg_color = (244, 244, 245, 255) if is_dark else (18, 18, 22, 255)
    muted_color = (161, 161, 170, 255) if is_dark else (105, 112, 122, 255)
    badge_bg = (250, 204, 21, 255)
    badge_fg = (18, 18, 22, 255)

    w = 940
    pad_x = 44
    pad_y = 40
    badge_h = 46
    font_badge = _load_vi_font(25, bold=True)
    font_title = _load_vi_font(34, bold=True)
    font_sub = _load_vi_font(25, bold=False)

    max_img_w = w - pad_x * 2
    max_img_h = 740
    prod_fit = ImageOps.contain(prod_im, (max_img_w, max_img_h))

    clean_title = re.sub(
        r"\s+", " ", "".join(ch for ch in (product_title or "").strip() if ord(ch) <= 0xFFFF)
    ).strip()
    wrapped = textwrap.wrap(clean_title, width=36)[:2] if clean_title else []
    title_h = (len(wrapped) * 44 + 18) if wrapped else 0
    footer_h = 38

    h = pad_y * 2 + badge_h + 26 + prod_fit.height + 24 + title_h + footer_h
    card = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(card)
    draw.rounded_rectangle([(0, 0), (w - 1, h - 1)], radius=32, fill=bg_color)

    badge_label = "SẢN PHẨM TRONG VIDEO"
    bb = draw.textbbox((0, 0), badge_label, font=font_badge)
    bw = (bb[2] - bb[0]) + 40
    bx = (w - bw) // 2
    draw.rounded_rectangle([(bx, pad_y), (bx + bw, pad_y + badge_h)], radius=20, fill=badge_bg)
    draw.text((bx + 20, pad_y + 9), badge_label, fill=badge_fg, font=font_badge)

    cur_y = pad_y + badge_h + 26
    ix = (w - prod_fit.width) // 2
    mask = Image.new("L", prod_fit.size, 0)
    ImageDraw.Draw(mask).rounded_rectangle(
        [(0, 0), (prod_fit.width - 1, prod_fit.height - 1)], radius=22, fill=255
    )
    card.paste(prod_fit, (ix, cur_y), mask)
    cur_y += prod_fit.height + 24

    for line in wrapped:
        lb = draw.textbbox((0, 0), line, font=font_title)
        lw = lb[2] - lb[0]
        draw.text(((w - lw) // 2, cur_y), line, fill=fg_color, font=font_title)
        cur_y += 44
    if wrapped:
        cur_y += 12

    sub_label = "Tham khảo ngay ở giỏ hàng góc trái bên dưới nhé"
    sb = draw.textbbox((0, 0), sub_label, font=font_sub)
    sw = sb[2] - sb[0]
    draw.text(((w - sw) // 2, cur_y), sub_label, fill=muted_color, font=font_sub)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    card.save(out_path, "PNG")
    return out_path


def _load_vi_font(size: int, bold: bool = True) -> Any:
    from PIL import ImageFont

    candidates = (
        [
            Path("fonts/Roboto-Black.ttf"),
            Path("fonts/Roboto-Bold.ttf"),
            Path("/System/Library/Fonts/Supplemental/Arial Bold.ttf"),
            Path("/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf"),
            Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
        ]
        if bold
        else [
            Path("fonts/Roboto-Medium.ttf"),
            Path("fonts/Roboto-Regular.ttf"),
            Path("/System/Library/Fonts/Supplemental/Arial.ttf"),
            Path("/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf"),
            Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
        ]
    )
    for fp in candidates:
        if fp.is_file():
            try:
                return ImageFont.truetype(str(fp), size)
            except Exception:
                continue
    return ImageFont.load_default()


def _extract_poster_bullets(
    raw_title: str,
    comments: List[Dict[str, Any]],
    likes: int = 0,
) -> List[str]:
    """Extract 3 concise, high-curiosity bullet pills for Mật-Vụ-style poster thumbnails."""

    def _trim_pill(text: str, limit: int = 38) -> str:
        t = re.sub(r",([^\s\d])", r", \1", (text or ""))
        t = re.sub(r"\s+", " ", t.strip(" ,.;:-•"))
        if len(t) <= limit:
            return t
        cut = t[: max(14, limit - 1)]
        if " " in cut:
            cut = cut.rsplit(" ", 1)[0]
        return cut.rstrip(" ,.;:-") + "…"

    clauses = [
        c.strip()
        for c in re.split(r"(?<=[.?!…])\s+|\n+|[,;]\s+", raw_title or "")
        if len(c.strip()) >= 10
    ]
    # Skip the first clause if it's already used as the big headline, prefer high-signal clauses (numbers/conflict)
    pool = clauses[1:] if len(clauses) > 1 else clauses
    scored: List[Tuple[int, int, str]] = []
    for idx, cl in enumerate(pool):
        score = 0
        if re.search(r"\d+(?:k|tr|trieu|triệu|%|năm|tháng|ngày|tỷ)?", cl, re.IGNORECASE):
            score += 3
        if any(
            w in cl.lower()
            for w in (
                "nhưng",
                "ai ngờ",
                "sợ",
                "tết",
                "lương",
                "sa thải",
                "chia tay",
                "áp lực",
                "hối hận",
            )
        ):
            score += 2
        if 14 <= len(cl) <= 55:
            score += 1
        scored.append((-score, idx, cl))
    scored.sort()

    bullets: List[str] = []
    seen_prefixes: set[str] = set()
    for _, _, cl in scored:
        pill = _trim_pill(cl, 38)
        prefix = pill[:14].lower()
        if pill and prefix not in seen_prefixes:
            seen_prefixes.add(prefix)
            bullets.append(pill)
        if len(bullets) >= 2:
            break

    # 3rd pill: pick top engaging comment snippet or traction stat
    top_cmt = ""
    for cm in comments or []:
        if isinstance(cm, dict):
            txt = _clean_raw_threads_text(
                str(cm.get("comment_body") or cm.get("text") or ""), remove_emojis=True
            )
            if len(txt) >= 14:
                top_cmt = _trim_pill(txt, 38)
                break
    if top_cmt and top_cmt[:14].lower() not in seen_prefixes and len(bullets) < 3:
        bullets.append(top_cmt)

    if len(bullets) < 3 and likes > 0:
        likes_str = f"{likes / 1000:.1f}K" if likes >= 1000 else str(likes)
        bullets.append(f"{likes_str} người tương tác • 2 phe tranh luận")
    while len(bullets) < 3:
        fallbacks = [
            "Nhiều góc nhìn trái chiều",
            "Cộng đồng mạng bình luận gắt",
            "Bạn đứng về phe nào?",
        ]
        bullets.append(fallbacks[len(bullets) % len(fallbacks)])
    return bullets[:3]


def generate_hook_thumbnail(
    threads_obj: Dict[str, Any],
    out_path: Path,
    bg_video_path: Optional[Path] = None,
    card_png_path: Optional[Path] = None,
    topic_hint: str = "",
    director_prompt: str = "",
    width: int = 1080,
    height: int = 1920,
    thumb_style: str = "auto",
) -> Path:
    """Create a 9:16 TikTok/Shorts cover thumbnail ('card' for image cards, 'poster' 3-bullet pills for text posts)."""
    import textwrap

    from PIL import ImageFilter

    from threads.affiliate_agent import research_affiliate_products

    ffmpeg_bin = shutil.which("ffmpeg")
    bg_img: Optional[Image.Image] = None
    if ffmpeg_bin and bg_video_path and bg_video_path.is_file():
        try:
            dur = probe_duration(bg_video_path)
            seek_t = max(0.3, min(dur * 0.25, max(0.3, dur - 1.0))) if dur > 1.0 else 0.0
            tmp_frame = out_path.with_name(f".thumb_bg_{out_path.stem}.jpg")
            subprocess.run(
                [
                    ffmpeg_bin,
                    "-y",
                    "-ss",
                    f"{seek_t:.2f}",
                    "-i",
                    str(bg_video_path),
                    "-frames:v",
                    "1",
                    str(tmp_frame),
                ],
                capture_output=True,
            )
            if tmp_frame.is_file():
                with Image.open(tmp_frame) as im:
                    src = im.convert("RGB")
                # Center-crop cover to 1080x1920
                sw, sh = src.size
                scale = max(width / max(1, sw), height / max(1, sh))
                rw, rh = int(sw * scale), int(sh * scale)
                resized = src.resize((rw, rh), Image.Resampling.LANCZOS)
                left = max(0, (rw - width) // 2)
                top = max(0, (rh - height) // 2)
                bg_img = resized.crop((left, top, left + width, top + height)).filter(
                    ImageFilter.GaussianBlur(4)
                )
                tmp_frame.unlink(missing_ok=True)
        except Exception:
            bg_img = None

    if bg_img is None:
        bg_img = Image.new("RGB", (width, height), (20, 24, 34))

    has_photo_card = bool(
        card_png_path and card_png_path.is_file() and _card_has_attached_image(card_png_path)
    )
    mode = (thumb_style or "auto").strip().lower()
    use_poster = (mode == "poster") or (mode == "auto" and not has_photo_card)

    canvas = bg_img.convert("RGBA")
    # Dark scrim overlay so headline and pills/card pop crisply
    scrim = Image.new("RGBA", (width, height), (10, 12, 18, 160 if use_poster else 125))
    canvas = Image.alpha_composite(canvas, scrim)
    draw = ImageDraw.Draw(canvas)

    raw_title = _clean_raw_threads_text(
        str(threads_obj.get("thread_title") or ""), remove_emojis=True
    )
    comments = threads_obj.get("comments") if isinstance(threads_obj.get("comments"), list) else []
    aff = research_affiliate_products(raw_title, comments)
    hint = (topic_hint or str(threads_obj.get("topic") or "")).strip().lower()

    if hint == "affiliate" or aff.get("has_product"):
        badge_text = "MẤY MOM HỎI NHIỀU"
        badge_bg = (250, 204, 21, 255)
        badge_fg = (18, 18, 22, 255)
        cta_text = "Xem mẫu thật & câu trả lời  >>"
    elif hint in ("cong_so", "tai_chinh") or any(
        w in raw_title.lower() for w in ("sa thải", "lương", "15tr", "tiết kiệm", "chi tiêu")
    ):
        badge_text = "CÕI MẠNG DẬY SÓNG"
        badge_bg = (239, 68, 68, 255)
        badge_fg = (255, 255, 255, 255)
        cta_text = "Bạn đứng về phe nào?  >>"
    elif hint == "tam_su" or "tâm sự" in (director_prompt or "").lower():
        badge_text = "GÓC TÂM SỰ"
        badge_bg = (99, 102, 241, 255)
        badge_fg = (255, 255, 255, 255)
        cta_text = "Nghe hết câu chuyện  >>"
    else:
        badge_text = "CHUYỆN TRÊN THREADS"
        badge_bg = (244, 63, 94, 255)
        badge_fg = (255, 255, 255, 255)
        cta_text = "Xem bình luận cực cuốn  >>"

    # TikTok 3:4 grid safe zone is y=260..1660 -> anchor cleanly from y=330
    cur_y = 330 if not use_poster else 355
    font_badge = _load_vi_font(34, bold=True)
    bbox = draw.textbbox((0, 0), badge_text, font=font_badge)
    bw = (bbox[2] - bbox[0]) + 54
    bh = (bbox[3] - bbox[1]) + 28
    bx = (width - bw) // 2
    draw.rounded_rectangle([(bx, cur_y), (bx + bw, cur_y + bh)], radius=24, fill=badge_bg)
    draw.text((bx + 27, cur_y + 11), badge_text, fill=badge_fg, font=font_badge)
    cur_y += bh + (40 if use_poster else 34)

    # Punchy hook headline (max 3 clean lines without dangling half-words)
    wrap_width = 21 if use_poster else 24
    hook_source = raw_title.strip()
    if hook_source:
        hook_source = hook_source[0].upper() + hook_source[1:]
    else:
        hook_source = "Câu chuyện đang gây bão trên Threads..."
    wrapped_all = textwrap.wrap(hook_source, width=wrap_width)
    hook_lines = wrapped_all[:3]
    if len(wrapped_all) > 3 and hook_lines:
        last = hook_lines[-1].rstrip(" ,.;:-?!")
        words = last.split()
        while len(words) > 2 and (
            len(" ".join(words)) + 4 > wrap_width
            or words[-1].lower().rstrip(".?!")
            in (
                "ai",
                "nó",
                "mà",
                "và",
                "nhưng",
                "vì",
                "khi",
                "để",
                "thì",
                "là",
                "điều",
                "cái",
                "bạn",
            )
        ):
            words.pop()
        hook_lines[-1] = " ".join(words).rstrip(" ,.;:-") + "...?"
    font_hook = _load_vi_font(64 if use_poster else 58, bold=True)
    for l_idx, line in enumerate(hook_lines):
        lb = draw.textbbox((0, 0), line, font=font_hook)
        lw = lb[2] - lb[0]
        lx = (width - lw) // 2
        fill_col = (
            (254, 240, 138, 255)
            if (l_idx == 0 or (use_poster and l_idx == len(hook_lines) - 1))
            else (255, 255, 255, 255)
        )
        draw.text(
            (lx, cur_y),
            line,
            fill=fill_col,
            font=font_hook,
            stroke_width=7 if use_poster else 6,
            stroke_fill=(10, 12, 18, 255),
        )
        cur_y += 84 if use_poster else 74

    cur_y += 28 if use_poster else 22
    likes = int(threads_obj.get("thread_likes") or 0)

    if use_poster:
        # 3 dark bullet pills (Mật Vụ Threads poster style) - crisp & readable on phone profile grid
        bullets = _extract_poster_bullets(raw_title, comments, likes=likes)
        font_pill = _load_vi_font(38, bold=True)
        pill_w = 840
        pill_h = 92
        pill_x = (width - pill_w) // 2
        for b_text in bullets:
            bullet_str = f"•  {b_text}"
            draw.rounded_rectangle(
                [(pill_x, cur_y), (pill_x + pill_w, cur_y + pill_h)],
                radius=22,
                fill=(15, 20, 32, 232),
                outline=(255, 255, 255, 55),
                width=2,
            )
            bb = draw.textbbox((0, 0), bullet_str, font=font_pill)
            tw = bb[2] - bb[0]
            th = bb[3] - bb[1]
            tx = pill_x + max(32, (pill_w - tw) // 2)
            ty = cur_y + (pill_h - th) // 2 - 4
            draw.text((tx, ty), bullet_str, fill=(248, 250, 252, 255), font=font_pill)
            cur_y += pill_h + 24
        cur_y += 18
    elif card_png_path and card_png_path.is_file():
        try:
            with Image.open(card_png_path) as cim:
                card = cim.convert("RGBA")
            cw, ch = card.size
            target_w = 820
            target_h = int(ch * target_w / max(1, cw))
            if target_h > 640:
                target_h = 640
                target_w = int(cw * target_h / max(1, ch))
            card = card.resize((target_w, target_h), Image.Resampling.LANCZOS)
            cx = (width - target_w) // 2
            shadow = Image.new("RGBA", (target_w + 28, target_h + 28), (0, 0, 0, 0))
            sdraw = ImageDraw.Draw(shadow)
            sdraw.rounded_rectangle(
                [(14, 14), (target_w + 14, target_h + 14)], radius=24, fill=(0, 0, 0, 150)
            )
            shadow = shadow.filter(ImageFilter.GaussianBlur(12))
            canvas.alpha_composite(shadow, (cx - 14, cur_y - 8))
            canvas.alpha_composite(card, (cx, cur_y))
            cur_y += target_h + 34
        except Exception:
            cur_y += 40

    # Bottom CTA pill inside safe zone
    if likes > 0 and not use_poster:
        likes_str = f"{likes / 1000:.1f}K" if likes >= 1000 else str(likes)
        cta_text = f"{likes_str} TIM  •  {cta_text}"
    font_cta = _load_vi_font(34 if use_poster else 32, bold=True)
    cb = draw.textbbox((0, 0), cta_text, font=font_cta)
    cw_p = (cb[2] - cb[0]) + 56
    ch_p = (cb[3] - cb[1]) + 28
    cx_p = (width - cw_p) // 2
    cy_p = min(cur_y, 1540)
    cta_bg = (250, 204, 21, 245) if use_poster else (17, 24, 39, 230)
    cta_fg = (18, 18, 22, 255) if use_poster else (255, 255, 255, 255)
    draw.rounded_rectangle(
        [(cx_p, cy_p), (cx_p + cw_p, cy_p + ch_p)],
        radius=24,
        fill=cta_bg,
        outline=(255, 255, 255, 90),
        width=2,
    )
    draw.text((cx_p + 28, cy_p + 11), cta_text, fill=cta_fg, font=font_cta)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    canvas.convert("RGB").save(out_path, "JPEG", quality=92)
    print_substep(
        f"🖼️ Đã tạo Thumbnail TikTok 9:16 ({'Poster 3 ý' if use_poster else 'Card'}): {out_path.name}",
        style="green",
    )
    return out_path


def create_thumbnail_for_existing_video(video_path: Path, thumb_style: str = "auto") -> Path:
    """Generate/refresh a 9:16 hook thumbnail for an already-rendered video in results/threads/."""
    if not video_path.is_file():
        raise FileNotFoundError(f"Không tìm thấy video: {video_path}")
    post_id = extract_post_id_from_stem(video_path.stem)
    temp_dir = Path("assets/temp") / post_id
    data_file = temp_dir / "threads_data.json"
    threads_obj: Dict[str, Any] = (
        json.loads(data_file.read_text(encoding="utf-8"))
        if data_file.is_file()
        else {"thread_id": post_id, "thread_title": f"Video {post_id}", "comments": []}
    )
    png_dir = temp_dir / "png"
    best_card: Optional[Path] = None
    if png_dir.is_dir():
        pngs = [png_dir / "title.png", *sorted(png_dir.glob("comment_*.png"))]
        best_card = next((p for p in pngs if p.is_file() and _card_has_attached_image(p)), None)
        if not best_card:
            best_card = next((p for p in pngs if p.is_file()), None)
    bg_dir = Path("assets/backgrounds/video")
    clean_bgs = (
        [f for f in bg_dir.iterdir() if f.is_file() and f.suffix.lower() in VIDEO_EXTS]
        if bg_dir.is_dir()
        else []
    )
    chosen_bg = _choose_preferred_video(clean_bgs) if clean_bgs else video_path
    thumb_out = video_path.with_name(f"{video_path.stem}_thumb.jpg")
    return generate_hook_thumbnail(
        threads_obj=threads_obj,
        out_path=thumb_out,
        bg_video_path=chosen_bg,
        card_png_path=best_card,
        thumb_style=thumb_style,
    )


def remix_rendered_video(
    video_path: Path,
    bg_video: Optional[str] = None,
    bg_video_preset: str = "",
    bg_audio: Optional[str] = None,
    bg_audio_preset: str = "auto",
    bg_volume: float = 0.28,
    director_prompt: str = "",
    layout: str = "overlay",
    change_video: bool = False,
    change_audio: bool = True,
    youtube_safe: bool = False,
) -> Path:
    """Fast-swap music (-c:v copy in ~1s) and/or background video on an already rendered MP4 using cached temp assets."""
    if not video_path.is_file():
        raise FileNotFoundError(f"Không tìm thấy video: {video_path}")

    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin:
        raise RuntimeError("ffmpeg not found in PATH.")

    post_id = extract_post_id_from_stem(video_path.stem)
    temp_dir = Path("assets/temp") / post_id
    voice_all = temp_dir / "voice_all.mp3"
    if not voice_all.is_file():
        raise RuntimeError(
            "Video này không còn thư mục giọng gốc trong assets/temp/ nên cần dựng lại từ link Threads."
        )

    data_file = temp_dir / "threads_data.json"
    threads_obj: Dict[str, Any] = (
        json.loads(data_file.read_text(encoding="utf-8"))
        if data_file.is_file()
        else {"thread_id": post_id, "thread_title": director_prompt, "comments": []}
    )
    total_duration = probe_duration(voice_all)
    if total_duration <= 0.5:
        total_duration = probe_duration(video_path)

    resolved_audio: Optional[Path] = None
    if change_audio:
        if bg_volume > 0 and (bg_audio or bg_audio_preset):
            resolved_audio = resolve_background_audio(
                bg_audio or None,
                preset=bg_audio_preset,
                threads_obj=threads_obj,
                director_prompt=director_prompt,
                youtube_safe=youtube_safe,
            )
    else:
        existing_bgm = temp_dir / "edited_bgm.wav"
        if existing_bgm.is_file():
            resolved_audio = existing_bgm

    if youtube_safe and resolved_audio and not is_youtube_safe_audio(resolved_audio):
        resolved_audio = None

    # Fast path: ONLY swapping audio -> copy video stream directly (~1s)
    if not change_video:
        plan = build_video_edit_plan(threads_obj=threads_obj, director_prompt=director_prompt)
        mastered_voice = master_voice_for_storytelling(voice_all, temp_dir / "mastered_voice.wav")
        tmp_out = video_path.with_name(f".remix_{video_path.name}")
        if resolved_audio and resolved_audio.is_file() and bg_volume > 0:
            mastered_bgm = edit_background_music(
                source_audio=resolved_audio,
                out_path=temp_dir / "edited_bgm.wav",
                total_duration=total_duration,
                plan=plan.music_plan,
                bg_volume=bg_volume,
                voice_path=mastered_voice,
            )
            cmd = [
                ffmpeg_bin,
                "-y",
                "-i",
                str(video_path),
                "-i",
                str(mastered_voice),
                "-i",
                str(mastered_bgm),
                "-filter_complex",
                "[1:a][2:a]amix=inputs=2:duration=first:normalize=0[aout]",
                "-map",
                "0:v:0",
                "-map",
                "[aout]",
                "-c:v",
                "copy",
                "-c:a",
                "aac",
                "-b:a",
                "192k",
                "-movflags",
                "+faststart",
                str(tmp_out),
            ]
        else:
            cmd = [
                ffmpeg_bin,
                "-y",
                "-i",
                str(video_path),
                "-i",
                str(voice_all),
                "-map",
                "0:v:0",
                "-map",
                "1:a:0",
                "-c:v",
                "copy",
                "-c:a",
                "aac",
                "-b:a",
                "192k",
                "-movflags",
                "+faststart",
                str(tmp_out),
            ]
        res = subprocess.run(cmd, capture_output=True, text=True)
        if res.returncode != 0 or not tmp_out.is_file():
            tmp_out.unlink(missing_ok=True)
            raise RuntimeError(f"Remix audio thất bại: {res.stderr[-400:]}")
        tmp_out.replace(video_path)
        return video_path

    # Full visual remix using cached PNGs + mp3 clips (0s browser, 0s TTS; holds image cards >= 3.2s)
    mp3_dir = temp_dir / "mp3"
    png_dir = temp_dir / "png"
    silence_mp3 = mp3_dir / "silence.mp3"
    silence_dur = probe_duration(silence_mp3) if silence_mp3.is_file() else 0.0
    segments: List[Tuple[Path, float, float]] = []
    remix_concat: List[Path] = []
    cur_t = 0.0
    candidates: List[Tuple[Path, Path]] = [(mp3_dir / "title.mp3", png_dir / "title.png")]
    idx = 0
    while (mp3_dir / f"comment_{idx}.mp3").is_file():
        c_png = png_dir / f"comment_{idx}.png"
        if c_png.is_file():
            candidates.append((mp3_dir / f"comment_{idx}.mp3", c_png))
        idx += 1
    if (mp3_dir / "outro.mp3").is_file() and (png_dir / "outro.png").is_file():
        candidates.append((mp3_dir / "outro.mp3", png_dir / "outro.png"))

    for clip_idx, (clip_mp3, clip_png) in enumerate(candidates):
        if not clip_mp3.is_file() or not clip_png.is_file():
            continue
        if clip_idx > 0 and silence_mp3.is_file() and silence_dur > 0:
            remix_concat.append(silence_mp3)
            cur_t += silence_dur
        d = probe_duration(clip_mp3)
        hold_dur = max(1.6, 4.8 - d) if _card_has_attached_image(clip_png) else 0.0
        remix_concat.append(clip_mp3)
        if hold_dur >= 0.2:
            hold_mp3 = mp3_dir / f"hold_{clip_mp3.stem}.mp3"
            create_silence_mp3(hold_mp3, hold_dur)
            remix_concat.append(hold_mp3)
        end_t = cur_t + d + hold_dur
        segments.append((clip_png, cur_t, end_t))
        cur_t = end_t

    if remix_concat:
        total_duration = _concat_mp3_list(remix_concat, mp3_dir / "concat.txt", voice_all)

    if segments:
        last_png, last_start, _ = segments[-1]
        segments[-1] = (last_png, last_start, total_duration)
    else:
        fallback_png = png_dir / "title.png"
        if not fallback_png.is_file():
            raise RuntimeError("Thiếu ảnh card PNG trong assets/temp/ để đổi video nền.")
        segments = [(fallback_png, 0.0, total_duration)]

    new_bg_video = resolve_background_video(
        bg_video or None,
        preset=bg_video_preset,
        threads_obj=threads_obj,
        director_prompt=director_prompt,
    )
    tmp_out = video_path.with_name(f".remix_{video_path.name}")
    target_thumb = video_path.with_name(f"{video_path.stem}_thumb.jpg")
    render_threads_video(
        threads_obj=threads_obj,
        segments=segments,
        voice_path=voice_all,
        total_duration=total_duration,
        temp_dir=temp_dir,
        output_path=tmp_out,
        bg_video_path=new_bg_video,
        bg_audio_path=resolved_audio,
        bg_audio_volume=bg_volume,
        layout=layout,
        director_prompt=director_prompt,
        thumb_output_path=target_thumb,
    )
    if tmp_out.is_file():
        tmp_out.replace(video_path)
    return video_path
