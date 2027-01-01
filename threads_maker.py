#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

from threads.bg_video_agent import hunt_background_videos
from threads.discovery import (
    DEFAULT_DONE_FILE,
    DEFAULT_KEYWORDS,
    discover_threads_posts,
    mark_thread_done,
)
from threads.hook_agent import CRITERIA, STYLES, review_post
from threads.music_agent import is_youtube_target
from threads.scraper import (
    extract_threads_post,
    parse_threads_url,
    save_threads_login_state,
)
from threads.story_sources import _rebuild_story_pngs
from threads.telegram_bot import (
    TelegramBotClient,
    _deliver_rendered_video_to_telegram,
    build_social_post_kit,
    push_trends_to_telegram,
    render_story_from_config,
    run_daily_channel_autobuild,
    run_telegram_bot_loop,
)
from threads.trend_agent import DEFAULT_TRENDS_FILE, research_threads_trends
from threads.youtube_uploader import authenticate_youtube_oauth, upload_video_to_youtube
from utils.console import print_step, print_substep
from video_creation.threads_video import (
    generate_threads_tts,
    render_threads_video,
    resolve_background_audio,
    resolve_background_video,
)


class ReviewSkipped(Exception):
    """Candidate did not pass the requested editorial filter."""


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Generate vertical Reel/TikTok videos from Threads posts and top comments."
    )
    parser.add_argument("--hook-style", choices=("off", "auto", *STYLES))
    parser.add_argument("--min-viral-score", type=int)
    parser.add_argument(
        "url",
        nargs="?",
        help="Threads post URL (e.g. https://www.threads.com/@user/post/<id>). Optional when using --auto or --login.",
    )
    parser.add_argument(
        "--auto",
        action="store_true",
        help="Auto-discover high-engagement Threads posts (0 AI tokens) and batch-generate videos.",
    )
    parser.add_argument(
        "--config",
        default="threads_auto.json",
        help="Optional JSON config file for --auto mode defaults (default: threads_auto.json if present).",
    )
    parser.add_argument(
        "--count",
        type=int,
        default=None,
        help="Number of videos to generate in --auto mode (default: 1).",
    )
    parser.add_argument(
        "--keywords",
        default=None,
        help="Comma-separated Threads search keywords for --auto mode (e.g. 'tâm sự,layoff,đi làm').",
    )
    parser.add_argument(
        "--users",
        default=None,
        help="Comma-separated Threads handles to monitor in --auto mode (e.g. 'user1,user2').",
    )
    parser.add_argument(
        "--feed",
        action="store_true",
        help="Include Threads home feed in --auto discovery (works best after --login).",
    )
    parser.add_argument(
        "--min-likes",
        type=int,
        default=None,
        help="Minimum post likes required in --auto mode (default: 50).",
    )
    parser.add_argument(
        "--min-replies",
        type=int,
        default=None,
        help="Minimum post replies required in --auto mode (default: 10).",
    )
    parser.add_argument(
        "--blocked-words",
        default=None,
        help="Comma-separated blocked words/phrases to skip in posts and comments.",
    )
    parser.add_argument(
        "--all-languages",
        action="store_true",
        help="Allow non-Vietnamese/foreign Threads posts in --auto discovery (disabled by default).",
    )
    parser.add_argument(
        "--done-file",
        default=str(DEFAULT_DONE_FILE),
        help=f"JSON history file to avoid duplicate videos (default: {DEFAULT_DONE_FILE}).",
    )
    parser.add_argument(
        "--research",
        action="store_true",
        help="Run Trend Research Agent to scan & rank Vietnamese posts and top comments without rendering yet.",
    )
    parser.add_argument(
        "--topic",
        default="all",
        help="Topic key for --research (all, tam_su, tinh_yeu, cong_so, tai_chinh, gen_z, goc_nhin).",
    )
    parser.add_argument(
        "--research-limit",
        type=int,
        default=6,
        help="Number of top researched posts to output in --research mode (default: 6).",
    )
    parser.add_argument(
        "--trends-file",
        default=str(DEFAULT_TRENDS_FILE),
        help=f"Output JSON file for Trend Research Agent (default: {DEFAULT_TRENDS_FILE}).",
    )
    parser.add_argument(
        "--telegram-bot",
        action="store_true",
        help="Start Telegram Bot listener (handles inline video approval & daily auto-research).",
    )
    parser.add_argument(
        "--push-telegram",
        action="store_true",
        help="Run Trend Research Agent once and send top picks with buttons to Telegram.",
    )
    parser.add_argument(
        "--auto-channels",
        type=int,
        nargs="?",
        const=1,
        default=None,
        help="Auto-research and render N TikTok + N YouTube Shorts videos and send to Telegram (default 1 per channel).",
    )
    parser.add_argument(
        "--yt-login",
        action="store_true",
        help="Authenticate Google/YouTube OAuth2 once for YouTube Data API v3 uploads.",
    )
    parser.add_argument(
        "--yt-upload",
        default=None,
        help="Upload a rendered MP4 video directly to YouTube Studio using stored OAuth2 token.",
    )
    parser.add_argument(
        "--tt-login",
        action="store_true",
        help="Open browser once to sign into TikTok Studio and save session cookies.",
    )
    parser.add_argument(
        "--tt-upload",
        default=None,
        help="Upload a rendered MP4 video directly to TikTok Studio.",
    )
    parser.add_argument(
        "--fb-upload",
        default=None,
        help="Upload a rendered MP4 video directly to Facebook Page Reels via Meta Graph API.",
    )
    parser.add_argument(
        "--login",
        action="store_true",
        help="Open a browser window to log into Threads once and save session cookies.",
    )
    parser.add_argument(
        "--auth-file",
        default="threads_auth.json",
        help="Path to Playwright storage_state JSON for Threads login (default: threads_auth.json).",
    )
    parser.add_argument(
        "--cdp",
        default=None,
        help="Optional Chrome DevTools URL (e.g. http://127.0.0.1:9222) to reuse an open Chrome session.",
    )
    parser.add_argument(
        "--max-comments",
        type=int,
        default=12,
        help="Maximum number of top comments to extract per post (default: 12).",
    )
    parser.add_argument(
        "--selected-comment-ids",
        default="",
        help="Comma-separated comment IDs selected from WebApp UI.",
    )
    parser.add_argument(
        "--min-length",
        type=int,
        default=1,
        help="Minimum comment character length (default: 1).",
    )
    parser.add_argument(
        "--max-length",
        type=int,
        default=800,
        help="Maximum comment character length (default: 800).",
    )
    parser.add_argument(
        "--sort",
        choices=["auto", "likes", "top"],
        default="auto",
        help="Comment ordering: 'auto' (likes for viral posts, 'top' for <300 likes), 'likes', or 'top'. Default: auto.",
    )
    parser.add_argument(
        "--hide-author",
        action="store_true",
        help="Hide author username and timestamp on Threads cards (shown by default).",
    )
    parser.add_argument(
        "--show-author",
        action="store_true",
        help="Deprecated no-op (author username and timestamp are now shown by default).",
    )
    parser.add_argument(
        "--tts",
        choices=["edgetts", "vieneu", "gtts", "piper"],
        default="vieneu",
        help="TTS engine for voiceover (default: vieneu).",
    )
    parser.add_argument(
        "--voice",
        default="auto",
        help="Voice name, auto, clone:<name>, or .onnx path (default: auto).",
    )
    parser.add_argument(
        "--comment-tts",
        choices=["", "edgetts", "vieneu", "gtts", "piper"],
        default="",
        help="Optional separate TTS engine for comments (e.g. vieneu). Leave empty to reuse --tts.",
    )
    parser.add_argument(
        "--comment-voice",
        default="",
        help="Optional separate voice for comments (e.g. clone:nho-ngot-ngao).",
    )
    parser.add_argument(
        "--alternate-voices",
        action="store_true",
        help="Alternate primary and comment voices card-by-card (2-speaker dialogue style).",
    )
    parser.add_argument(
        "--ai-spellcheck",
        choices=["none", "gemini", "groq", "openai", "ollama"],
        default="none",
        help="Optional AI provider to contextually fix Vietnamese spelling before TTS (default: none).",
    )
    parser.add_argument(
        "--ai-api-key",
        default=None,
        help="API key for AI spellcheck (Gemini/Groq/OpenAI; optional if set in threads_auto.json or env).",
    )
    parser.add_argument(
        "--ai-model",
        default="",
        help="Optional model override for AI spellcheck (e.g. gemini-2.5-flash-lite).",
    )
    parser.add_argument(
        "--speed",
        type=float,
        default=1.15,
        help="Reading speed multiplier for TTS (e.g. 1.15 for natural pacing, default: 1.15).",
    )
    parser.add_argument(
        "--lang",
        default="vi",
        help="Language code for gTTS fallback (default: vi).",
    )
    parser.add_argument(
        "--max-duration",
        type=float,
        default=60.0,
        help="Target maximum video duration in seconds (default: 60).",
    )
    parser.add_argument(
        "--silence",
        type=float,
        default=0.32,
        help="Silence pause between cards in seconds (default: 0.32).",
    )
    parser.add_argument(
        "--product-image",
        default="",
        help="Optional product image URL or path to show as an end-card for Affiliate compliance.",
    )
    parser.add_argument(
        "--product-title",
        default="",
        help="Optional short product title on the end-card.",
    )
    parser.add_argument(
        "--product-pitch",
        default="",
        help="Optional voiceover ad script read over the product end-card.",
    )
    parser.add_argument(
        "--product-url",
        default="",
        help="Optional TikTok Shop / product link (used to resolve og:image if --product-image is omitted).",
    )
    parser.add_argument(
        "--video-goal",
        choices=["view", "affiliate_ad", "affiliate_reviews"],
        default="view",
        help="Video mode: 'view' (engagement), 'affiliate_ad' (product ad end-card), or 'affiliate_reviews' (supplied reviews + product ad).",
    )
    parser.add_argument(
        "--extra-reviews-json",
        default="",
        help="Optional JSON list of 5-star buyer reviews ({author, variant, text, image}) for affiliate_reviews mode.",
    )
    parser.add_argument(
        "--product-duration",
        type=float,
        default=3.5,
        help="Duration in seconds to display the product end-card (default: 3.5).",
    )
    parser.add_argument(
        "--bg-video",
        default=None,
        help="Path to local background .mp4 file or folder of videos.",
    )
    parser.add_argument(
        "--bg-video-preset",
        default="",
        help="Optional background video preset key from utils/background_videos.json (e.g. minecraft).",
    )
    parser.add_argument(
        "--bg-audio",
        default=None,
        help="Path to local background music .mp3/.wav file or folder.",
    )
    parser.add_argument(
        "--bg-audio-preset",
        default="auto",
        help="Background music preset key ('auto' picks sad-piano vs lofi by topic, default: auto; pass '' to disable).",
    )
    parser.add_argument(
        "--director-prompt",
        default="",
        help="Optional mood/style prompt for the Video & Music Director Agent (e.g. 'tâm sự piano buồn' or 'gen z lofi').",
    )
    parser.add_argument(
        "--outro-text",
        default="auto",
        help="Discussion/CTA card text at end of video ('auto' tailors to post topic, 'none'/'' disables).",
    )
    parser.add_argument(
        "--hunt-bg",
        default=None,
        help="Hunt & cache clean background videos matching a prompt or preset (e.g. 'pha matcha' or 'auto-cafe').",
    )
    parser.add_argument(
        "--hunt-count",
        type=int,
        default=5,
        help="Number of clean background clips to hunt in --hunt-bg mode (default: 5).",
    )
    parser.add_argument(
        "--hunt-portrait",
        action="store_true",
        help="Only accept vertical 9:16 portrait clips in --hunt-bg mode.",
    )
    parser.add_argument(
        "--bg-volume",
        type=float,
        default=0.28,
        help="Background music volume relative to voice (default: 0.28).",
    )
    parser.add_argument(
        "--story",
        default=None,
        help="Multi-source storytelling mode: Reddit URL, public Facebook URL, Threads URL, or pasted confession text/file.",
    )
    parser.add_argument(
        "--story-channel",
        choices=["youtube", "tiktok"],
        default="youtube",
        help="Target channel when running --story (default: youtube).",
    )
    parser.add_argument(
        "--layout",
        choices=["split", "overlay", "subtitle", "top"],
        default="overlay",
        help="Video layout: 'overlay' (centered card), 'split' (top card + bottom clip), or 'subtitle' (bottom ASMR pill captions). Default: overlay.",
    )
    parser.add_argument(
        "--card-theme",
        choices=["light", "dark"],
        default="light",
        help="Threads card background theme: 'light' (white card) or 'dark' (dark card). Default: light.",
    )
    parser.add_argument(
        "--no-grid",
        action="store_true",
        help="Disable the subtle retro wireframe grid on the black canvas.",
    )
    parser.add_argument(
        "--width",
        type=int,
        default=1080,
        help="Output video width in pixels (default: 1080).",
    )
    parser.add_argument(
        "--height",
        type=int,
        default=1920,
        help="Output video height in pixels (default: 1920).",
    )
    parser.add_argument(
        "--output",
        default=None,
        help="Output MP4 path (default: results/threads/<post_id>.mp4).",
    )
    parser.add_argument(
        "--headed",
        action="store_true",
        help="Run Playwright Chromium with a visible window while scraping Threads.",
    )
    return parser


def _load_auto_config(config_path: Optional[str]) -> Dict[str, Any]:
    if not config_path:
        return {}
    p = Path(config_path)
    if not p.exists():
        return {}
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception as exc:
        print_substep(f"Warning: could not parse {p} ({exc}); using CLI defaults.", style="yellow")
        return {}


def _split_csv(raw: Optional[str]) -> List[str]:
    if not raw:
        return []
    return [part.strip() for part in raw.split(",") if part.strip()]


def _process_single_thread(
    url: str,
    args: argparse.Namespace,
    blocked_words: List[str],
    output_path: Optional[Path] = None,
) -> tuple[Dict[str, Any], Path]:
    _, shortcode = parse_threads_url(url)
    temp_dir = Path("assets/temp") / shortcode

    raw_sel_ids = [
        s.strip()
        for s in str(getattr(args, "selected_comment_ids", "") or "").split(",")
        if s.strip()
    ]
    fetch_max_cmts = max(30, int(args.max_comments)) if raw_sel_ids else int(args.max_comments)

    threads_obj = extract_threads_post(
        url=url,
        max_comments=fetch_max_cmts,
        min_comment_length=args.min_length,
        max_comment_length=args.max_length,
        sort_mode=args.sort,
        mask_author=bool(getattr(args, "hide_author", False)),
        headless=not args.headed,
        cdp_url=args.cdp,
        storage_state=args.auth_file,
        blocked_words=blocked_words,
        vietnamese_only_comments=bool(getattr(args, "vietnamese_only_comments", False)),
        card_theme=str(getattr(args, "card_theme", "light")),
        output_dir=temp_dir,
    )

    if raw_sel_ids:
        sel_set = set(raw_sel_ids)
        if str(getattr(args, "selected_comment_ids", "")).strip() == "__NONE__":
            threads_obj["comments"] = []
        else:
            filtered = [
                c
                for c in (threads_obj.get("comments") or [])
                if str(c.get("comment_id") or "") in sel_set
            ]
            if filtered:
                threads_obj["comments"] = filtered

    if args.hook_style != "off" or args.min_viral_score:
        try:
            scores, hooks, best = review_post(
                threads_obj["thread_title"],
                args.topic,
                args.ai_spellcheck,
                args.ai_api_key,
                args.ai_model,
                blocked_words,
            )
        except ValueError as exc:
            if args.min_viral_score:
                raise ReviewSkipped(str(exc)) from exc
            print_substep(f"{exc} Tiếp tục với bài gốc.", style="yellow")
        else:
            score = sum(scores)
            detail = " · ".join(f"{k} {v}/20" for k, v in zip(CRITERIA, scores))
            print_step(f"Viral Score {score}/100 · {detail}")
            if score < args.min_viral_score:
                raise ReviewSkipped(f"{score} dưới ngưỡng {args.min_viral_score}")
            if args.hook_style != "off":
                choice = best if args.hook_style == "auto" else STYLES.index(args.hook_style)
                for i, hook in enumerate(hooks):
                    print_substep(f"{'✓' if i == choice else '·'} {STYLES[i]} — {hook}")
                threads_obj["opening_hook"] = hooks[choice]

    if str(getattr(args, "layout", "overlay")).strip().lower() == "subtitle":
        _rebuild_story_pngs(
            threads_obj,
            temp_dir=temp_dir,
            style="subtitle",
            card_theme=str(getattr(args, "card_theme", "light")),
            mask_author=bool(args.hide_author),
        )

    voice_path, segments, total_duration = generate_threads_tts(
        threads_obj=threads_obj,
        temp_dir=temp_dir,
        tts_provider=args.tts,
        voice=args.voice,
        comment_tts_provider=getattr(args, "comment_tts", "") or None,
        comment_voice=getattr(args, "comment_voice", "") or None,
        lang=args.lang,
        max_duration=args.max_duration,
        silence_duration=args.silence,
        speed=args.speed,
        ai_spellcheck_provider=getattr(args, "ai_spellcheck", "none"),
        ai_spellcheck_api_key=getattr(args, "ai_api_key", None),
        ai_spellcheck_model=getattr(args, "ai_model", "") or None,
        topic_hint=getattr(args, "topic", "") or "",
        director_prompt=getattr(args, "director_prompt", "") or "",
        outro_text=getattr(args, "outro_text", "") or "",
        card_theme=str(getattr(args, "card_theme", "light")),
        layout=str(getattr(args, "layout", "overlay")),
        alternate_voices=bool(getattr(args, "alternate_voices", False)),
        product_image=str(getattr(args, "product_image", "") or ""),
        product_title=str(getattr(args, "product_title", "") or ""),
        product_pitch=str(getattr(args, "product_pitch", "") or ""),
        product_url=str(getattr(args, "product_url", "") or ""),
        product_duration=float(getattr(args, "product_duration", 3.5) or 3.5),
        video_goal=str(getattr(args, "video_goal", "view") or "view"),
        extra_reviews_json=str(getattr(args, "extra_reviews_json", "") or ""),
    )

    bg_video_path = resolve_background_video(
        args.bg_video,
        preset=args.bg_video_preset,
        threads_obj=threads_obj,
        topic_hint=getattr(args, "topic", "") or "",
        director_prompt=getattr(args, "director_prompt", "") or "",
    )
    yt_safe = bool(getattr(args, "yt_upload", None)) or is_youtube_target(
        str(getattr(args, "story_channel", "") or ""),
        {"youtube_auto_upload": bool(getattr(args, "youtube_auto_upload", False))},
    )
    bg_audio_path = resolve_background_audio(
        args.bg_audio,
        preset=args.bg_audio_preset,
        threads_obj=threads_obj,
        topic_hint=getattr(args, "topic", "") or "",
        director_prompt=getattr(args, "director_prompt", "") or "",
        youtube_safe=yt_safe,
    )

    final_path = render_threads_video(
        threads_obj=threads_obj,
        segments=segments,
        voice_path=voice_path,
        total_duration=total_duration,
        temp_dir=temp_dir,
        output_path=output_path,
        bg_video_path=bg_video_path,
        bg_audio_path=bg_audio_path,
        bg_audio_volume=args.bg_volume,
        width=args.width,
        height=args.height,
        layout=args.layout,
        grid_bg=not args.no_grid,
        topic_hint=getattr(args, "topic", "") or "",
        director_prompt=getattr(args, "director_prompt", "") or "",
        youtube_safe=yt_safe,
    )
    return threads_obj, final_path


def run_threads_pipeline(argv: Optional[List[str]] = None) -> Optional[Path]:
    if argv is None:
        argv = sys.argv[1:]
    parser = build_arg_parser()
    args = parser.parse_args(argv)
    cfg = _load_auto_config(args.config)

    if args.hook_style is None:
        args.hook_style = cfg.get("auto_hook_style", "off") if args.auto else "off"
    if args.min_viral_score is None:
        args.min_viral_score = int(cfg.get("min_viral_score", 0)) if args.auto else 0
    if args.hook_style not in ("off", "auto", *STYLES) or not 0 <= args.min_viral_score <= 100:
        raise ValueError("Kiểm tra kiểu hook và ngưỡng điểm 0–100.")

    if args.login:
        save_threads_login_state(args.auth_file, cdp_url=args.cdp or cfg.get("cdp_url") or None)
        if (
            not args.url
            and not args.auto
            and not args.research
            and not args.telegram_bot
            and not args.push_telegram
            and args.auto_channels is None
            and not args.yt_login
            and not args.yt_upload
            and args.hunt_bg is None
        ):
            return None

    if args.yt_login:
        info = authenticate_youtube_oauth(cfg=cfg, open_browser=True)
        print_step(f"✅ Đã kết nối YouTube: {info.get('channel_title') or info.get('channel_id')}")
        if (
            not args.url
            and not args.auto
            and not args.research
            and not args.telegram_bot
            and not args.push_telegram
            and args.auto_channels is None
            and not args.yt_upload
        ):
            return None

    if args.yt_upload:
        from threads.publish_tracker import extract_post_id_from_stem

        mp4_p = Path(args.yt_upload)
        post_id = extract_post_id_from_stem(mp4_p.stem)
        data_file = Path("assets/temp") / post_id / "threads_data.json"
        tdata = json.loads(data_file.read_text(encoding="utf-8")) if data_file.is_file() else {}
        cmts = [
            {"text": str(c.get("comment_body") or "")}
            for c in (tdata.get("comments") or [])
            if isinstance(c, dict)
        ]
        kit = build_social_post_kit(
            title=str(tdata.get("thread_title") or mp4_p.stem), top_comments=cmts
        )
        rec = upload_video_to_youtube(
            mp4_path=mp4_p,
            title=kit["youtube_title"],
            description=kit["youtube_description"],
            tags=kit["hashtags"],
            privacy_mode=str(cfg.get("youtube_privacy_mode", "schedule") or "schedule"),
            schedule_hhmm=str(cfg.get("youtube_schedule_time", "20:00") or "20:00"),
            cfg=cfg,
        )
        print_step(
            f"✅ Đã upload {mp4_p.name} lên YouTube: {rec.get('studio_url')} ({rec.get('publish_at') or rec.get('privacy_status')})"
        )
        return None

    if getattr(args, "tt_login", False):
        from threads.tiktok_uploader import save_tiktok_login_state

        save_tiktok_login_state(cdp_url=args.cdp or cfg.get("cdp_url") or None)
        if (
            not args.url
            and not args.auto
            and not args.research
            and not args.telegram_bot
            and not args.push_telegram
            and args.auto_channels is None
            and not getattr(args, "tt_upload", None)
        ):
            return None

    if getattr(args, "tt_upload", None):
        from threads.publish_tracker import extract_post_id_from_stem
        from threads.tiktok_uploader import upload_tiktok_video

        mp4_p = Path(args.tt_upload)
        post_id = extract_post_id_from_stem(mp4_p.stem)
        data_file = Path("assets/temp") / post_id / "threads_data.json"
        tdata = json.loads(data_file.read_text(encoding="utf-8")) if data_file.is_file() else {}
        cmts = [
            {"text": str(c.get("comment_body") or "")}
            for c in (tdata.get("comments") or [])
            if isinstance(c, dict)
        ]
        kit = build_social_post_kit(
            title=str(tdata.get("thread_title") or mp4_p.stem), top_comments=cmts
        )
        rec = upload_tiktok_video(
            video_path=mp4_p,
            caption=kit["tiktok_caption"],
            tags=kit["hashtags"],
            privacy_mode=str(cfg.get("tiktok_privacy_mode", "draft") or "draft"),
            schedule_hhmm=str(cfg.get("tiktok_schedule_time", "20:00") or "20:00"),
            cdp_url=args.cdp or cfg.get("cdp_url") or None,
            headless=not args.headed,
            cfg=cfg,
        )
        print_step(
            f"✅ Đã upload {mp4_p.name} lên TikTok Studio: {rec.get('studio_url')} ({rec.get('privacy_mode')})"
        )
        return None

    if getattr(args, "fb_upload", None):
        from threads.facebook_uploader import upload_facebook_reel
        from threads.publish_tracker import extract_post_id_from_stem

        mp4_p = Path(args.fb_upload)
        post_id = extract_post_id_from_stem(mp4_p.stem)
        data_file = Path("assets/temp") / post_id / "threads_data.json"
        tdata = json.loads(data_file.read_text(encoding="utf-8")) if data_file.is_file() else {}
        cmts = [
            {"text": str(c.get("comment_body") or "")}
            for c in (tdata.get("comments") or [])
            if isinstance(c, dict)
        ]
        kit = build_social_post_kit(
            title=str(tdata.get("thread_title") or mp4_p.stem), top_comments=cmts
        )
        rec = upload_facebook_reel(
            video_path=mp4_p,
            caption=kit.get("facebook_caption") or kit["tiktok_caption"],
            tags=kit.get("facebook_hashtags") or ["#reelsfb", "#tiemnhameo"],
            privacy_mode=str(cfg.get("fb_privacy_mode", "schedule") or "schedule"),
            schedule_hhmm=str(cfg.get("fb_schedule_time", "20:00") or "20:00"),
            cfg=cfg,
        )
        print_step(
            f"✅ Đã upload {mp4_p.name} lên Facebook Reels: {rec.get('studio_url')} ({rec.get('privacy_mode')})"
        )
        return None

    if getattr(args, "story", None):
        raw_story_arg = str(args.story).strip()
        p_maybe = Path(raw_story_arg)
        if p_maybe.is_file():
            raw_story_arg = p_maybe.read_text(encoding="utf-8")
        st_layout = (
            "subtitle"
            if str(getattr(args, "layout", "overlay")).strip().lower() == "subtitle"
            else "cards"
        )
        st_topic = getattr(args, "topic", "") or "tam_su"
        _, out_path = render_story_from_config(
            source_input=raw_story_arg,
            config_path=Path(args.config) if args.config else Path("threads_auto.json"),
            done_file=Path(args.done_file),
            headless=not args.headed,
            style=st_layout,
            topic=st_topic,
            explicit_channel=str(getattr(args, "story_channel", "youtube") or "youtube"),
            bg_video_preset_override=str(getattr(args, "bg_video_preset", "") or ""),
            bg_audio_preset_override=str(getattr(args, "bg_audio_preset", "") or ""),
        )
        return out_path

    if args.hunt_bg is not None:
        style_query = str(args.hunt_bg).strip() or str(cfg.get("bg_video_preset", "") or "auto-cafe")
        hunt_count = max(1, min(15, int(args.hunt_count or 5)))
        portrait_only = bool(args.hunt_portrait or cfg.get("bg_hunt_portrait_only", False))
        pexels_key = str(cfg.get("pexels_api_key", "") or "").strip()
        pixabay_key = str(cfg.get("pixabay_api_key", "") or "").strip()
        print_step(f"🕵️ Agent đang săn {hunt_count} clip nền sạch cho: {style_query}...")
        hunt_res = hunt_background_videos(
            style_or_prompt=style_query,
            count=hunt_count,
            pexels_api_key=pexels_key,
            pixabay_api_key=pixabay_key,
            portrait_only=portrait_only,
        )
        for name in hunt_res.get("names", []):
            print_substep(f"  ✅ Đã lưu: assets/backgrounds/video/{name}", style="green")
        if hunt_res.get("rejected"):
            print_substep(
                f"  ⚠️ Đã lọc bỏ {len(hunt_res['rejected'])} clip lỗi/viền đen/không đạt.",
                style="yellow",
            )
        return None

    blocked_words = (
        _split_csv(args.blocked_words)
        if args.blocked_words is not None
        else [str(w).strip() for w in cfg.get("blocked_words", []) if str(w).strip()]
    )

    if args.telegram_bot:
        run_telegram_bot_loop(
            config_path=Path(args.config),
            headless=not args.headed,
        )
        return None

    if args.auto_channels is not None:
        bot_token = str(cfg.get("telegram_bot_token", "")).strip()
        chat_id = str(cfg.get("telegram_chat_id", "")).strip()
        if not bot_token or not chat_id:
            raise ValueError(
                "Thiếu telegram_bot_token hoặc telegram_chat_id trong threads_auto.json."
            )
        run_daily_channel_autobuild(
            bot_token=bot_token,
            chat_ids=[chat_id],
            per_channel=max(1, min(3, int(args.auto_channels or 1))),
            config_path=Path(args.config),
            trends_file=Path(args.trends_file),
            done_file=Path(args.done_file),
            headless=not args.headed,
        )
        return None

    if args.push_telegram:
        bot_token = str(cfg.get("telegram_bot_token", "")).strip()
        chat_id = str(cfg.get("telegram_chat_id", "")).strip()
        if not bot_token or not chat_id:
            raise ValueError(
                "Thiếu telegram_bot_token hoặc telegram_chat_id trong threads_auto.json."
            )
        push_trends_to_telegram(
            bot_token=bot_token,
            chat_id=chat_id,
            topic=args.topic if "--topic" in (argv or []) else str(cfg.get("telegram_topic", "all")),
            limit=(
                args.research_limit
                if "--research-limit" in (argv or [])
                else int(cfg.get("telegram_limit", 5))
            ),
            config_path=Path(args.config),
            trends_file=Path(args.trends_file),
            done_file=Path(args.done_file),
            headless=not args.headed,
        )
        return None

    if args.research:
        custom_kws = _split_csv(args.keywords) if args.keywords is not None else None
        use_feed = bool(args.feed or cfg.get("feed", False))
        min_likes = args.min_likes if args.min_likes is not None else int(cfg.get("min_likes", 40))
        min_replies = (
            args.min_replies if args.min_replies is not None else int(cfg.get("min_replies", 8))
        )
        vietnamese_only = (not args.all_languages) and bool(cfg.get("vietnamese_only", True))
        research_threads_trends(
            topic=args.topic,
            custom_keywords=custom_kws,
            use_feed=use_feed,
            limit=max(1, args.research_limit),
            min_likes=min_likes,
            min_replies=min_replies,
            blocked_words=blocked_words,
            vietnamese_only=vietnamese_only,
            done_file=Path(args.done_file),
            trends_file=Path(args.trends_file),
            headless=not args.headed,
            cdp_url=args.cdp,
            storage_state=args.auth_file,
        )
        return None

    if cfg:
        if args.bg_video is None and cfg.get("bg_video"):
            args.bg_video = cfg["bg_video"]
        if not args.bg_video_preset and cfg.get("bg_video_preset"):
            args.bg_video_preset = cfg["bg_video_preset"]
        if args.bg_audio is None and cfg.get("bg_audio"):
            args.bg_audio = cfg["bg_audio"]
        if "bg_audio_preset" in cfg and "--bg-audio-preset" not in (argv or []):
            args.bg_audio_preset = cfg["bg_audio_preset"]
        if "bg_volume" in cfg and "--bg-volume" not in (argv or []):
            args.bg_volume = float(cfg["bg_volume"])
        if "max_duration" in cfg and args.max_duration == 60.0:
            args.max_duration = float(cfg["max_duration"])
        if "max_comments" in cfg and args.max_comments == 8:
            args.max_comments = int(cfg["max_comments"])
        if cfg.get("tts") and "--tts" not in (argv or []):
            args.tts = str(cfg["tts"])
        if cfg.get("voice") and "--voice" not in (argv or []):
            args.voice = str(cfg["voice"])
        if cfg.get("comment_tts") is not None and "--comment-tts" not in (argv or []):
            args.comment_tts = str(cfg["comment_tts"] or "")
        if cfg.get("comment_voice") is not None and "--comment-voice" not in (argv or []):
            args.comment_voice = str(cfg["comment_voice"] or "")
        if "alternate_voices" in cfg and "--alternate-voices" not in (argv or []):
            args.alternate_voices = bool(cfg.get("alternate_voices"))
        if "speed" in cfg and "--speed" not in (argv or []):
            args.speed = float(cfg["speed"])
        if cfg.get("ai_spellcheck_provider") and "--ai-spellcheck" not in (argv or []):
            args.ai_spellcheck = str(cfg["ai_spellcheck_provider"])
        if cfg.get("ai_spellcheck_api_key") and "--ai-api-key" not in (argv or []):
            args.ai_api_key = str(cfg["ai_spellcheck_api_key"])
        if cfg.get("ai_spellcheck_model") and "--ai-model" not in (argv or []):
            args.ai_model = str(cfg["ai_spellcheck_model"])
        if cfg.get("hide_author") and "--hide-author" not in (argv or []):
            args.hide_author = True
        if cfg.get("layout") and "--layout" not in (argv or []):
            args.layout = str(cfg["layout"])
        if cfg.get("card_theme") and "--card-theme" not in (argv or []):
            args.card_theme = str(cfg["card_theme"])
        if cfg.get("sort") and "--sort" not in (argv or []):
            args.sort = str(cfg["sort"])
        if cfg.get("no_grid") and "--no-grid" not in (argv or []):
            args.no_grid = True
        if "outro_text" in cfg and "--outro-text" not in (argv or []):
            args.outro_text = str(cfg.get("outro_text") or "")
        if args.cdp is None and cfg.get("cdp_url"):
            args.cdp = str(cfg["cdp_url"])
        args.vietnamese_only_comments = (not args.all_languages) and bool(
            cfg.get("vietnamese_only", True)
        )

    if args.auto:
        keywords = (
            _split_csv(args.keywords)
            if args.keywords is not None
            else [str(k).strip() for k in cfg.get("keywords", []) if str(k).strip()]
        )
        users = (
            _split_csv(args.users)
            if args.users is not None
            else [str(u).strip() for u in cfg.get("users", []) if str(u).strip()]
        )
        use_feed = bool(args.feed or cfg.get("feed", False))
        if not keywords and not users and not use_feed:
            keywords = list(DEFAULT_KEYWORDS)

        count = args.count if args.count is not None else int(cfg.get("count", 1))
        min_likes = args.min_likes if args.min_likes is not None else int(cfg.get("min_likes", 50))
        min_replies = (
            args.min_replies if args.min_replies is not None else int(cfg.get("min_replies", 10))
        )

        # Apply optional media/TTS overrides from threads_auto.json when not explicitly passed on CLI
        if args.bg_video is None and cfg.get("bg_video"):
            args.bg_video = cfg["bg_video"]
        if not args.bg_video_preset and cfg.get("bg_video_preset"):
            args.bg_video_preset = cfg["bg_video_preset"]
        if args.bg_audio is None and cfg.get("bg_audio"):
            args.bg_audio = cfg["bg_audio"]
        if "bg_audio_preset" in cfg and "--bg-audio-preset" not in (argv or []):
            args.bg_audio_preset = cfg["bg_audio_preset"]
        if "bg_volume" in cfg and "--bg-volume" not in (argv or []):
            args.bg_volume = float(cfg["bg_volume"])
        if "max_duration" in cfg and args.max_duration == 60.0:
            args.max_duration = float(cfg["max_duration"])
        if "max_comments" in cfg and args.max_comments == 8:
            args.max_comments = int(cfg["max_comments"])
        if cfg.get("tts") and "--tts" not in (argv or []):
            args.tts = str(cfg["tts"])
        if cfg.get("voice") and "--voice" not in (argv or []):
            args.voice = str(cfg["voice"])
        if cfg.get("comment_tts") is not None and "--comment-tts" not in (argv or []):
            args.comment_tts = str(cfg.get("comment_tts") or "")
        if cfg.get("comment_voice") is not None and "--comment-voice" not in (argv or []):
            args.comment_voice = str(cfg.get("comment_voice") or "")
        if "speed" in cfg and "--speed" not in (argv or []):
            args.speed = float(cfg["speed"])
        if cfg.get("ai_spellcheck_provider") and "--ai-spellcheck" not in (argv or []):
            args.ai_spellcheck = str(cfg["ai_spellcheck_provider"])
        if cfg.get("ai_spellcheck_api_key") and "--ai-api-key" not in (argv or []):
            args.ai_api_key = str(cfg["ai_spellcheck_api_key"])
        if cfg.get("ai_spellcheck_model") and "--ai-model" not in (argv or []):
            args.ai_model = str(cfg["ai_spellcheck_model"])
        if cfg.get("hide_author") and "--hide-author" not in (argv or []):
            args.hide_author = True
        if cfg.get("layout") and "--layout" not in (argv or []):
            args.layout = str(cfg["layout"])
        if cfg.get("card_theme") and "--card-theme" not in (argv or []):
            args.card_theme = str(cfg["card_theme"])
        if cfg.get("sort") and "--sort" not in (argv or []):
            args.sort = str(cfg["sort"])
        if cfg.get("no_grid") and "--no-grid" not in (argv or []):
            args.no_grid = True
        if "outro_text" in cfg and "--outro-text" not in (argv or []):
            args.outro_text = str(cfg.get("outro_text") or "")
        if args.cdp is None and cfg.get("cdp_url"):
            args.cdp = str(cfg["cdp_url"])
        vietnamese_only = (not args.all_languages) and bool(cfg.get("vietnamese_only", True))
        args.vietnamese_only_comments = vietnamese_only

        candidates = discover_threads_posts(
            keywords=keywords,
            users=users,
            use_feed=use_feed,
            limit=max(count * 2, count),
            min_likes=min_likes,
            min_replies=min_replies,
            blocked_words=blocked_words,
            vietnamese_only=vietnamese_only,
            done_file=Path(args.done_file),
            headless=not args.headed,
            cdp_url=args.cdp,
            storage_state=args.auth_file,
        )

        if not candidates:
            print_substep("No new qualifying Threads posts found.", style="yellow")
            return None

        rendered_paths: List[Path] = []
        done_path = Path(args.done_file)
        for item in candidates:
            if len(rendered_paths) >= count:
                break
            print_step(
                f"Auto video {len(rendered_paths) + 1}/{count}: @{item['author']} "
                f"({item['likes']} likes, {item['replies']} replies)"
            )
            try:
                threads_obj, out_path = _process_single_thread(
                    url=item["url"],
                    args=args,
                    blocked_words=blocked_words,
                )
                mark_thread_done(
                    done_file=done_path,
                    post_id=threads_obj["thread_id"],
                    url=threads_obj["thread_url"],
                    author=threads_obj["thread_author"],
                    likes=threads_obj["thread_likes"],
                    output_path=str(out_path),
                    title=threads_obj["thread_title"],
                )
                rendered_paths.append(out_path)
            except ReviewSkipped as exc:
                print_substep(f"Bỏ qua {item['post_id']} — {exc}", style="yellow")
                continue
            except Exception as exc:
                print_substep(f"Failed {item['url']} ({exc}); trying next candidate...", style="red")
                continue

        return rendered_paths[-1] if rendered_paths else None

    url = (
        args.url
        or input("Nhập link bài viết Threads (https://www.threads.com/@.../post/...): ").strip()
    )
    if not url:
        raise ValueError("Threads URL is required.")

    output_path = Path(args.output) if args.output else None
    threads_obj, final_path = _process_single_thread(
        url=url,
        args=args,
        blocked_words=blocked_words,
        output_path=output_path,
    )

    try:
        cfg_file = Path(getattr(args, "auto_config", "") or "threads_auto.json")
        tg_cfg = json.loads(cfg_file.read_text(encoding="utf-8")) if cfg_file.is_file() else {}
        bot_token = str(tg_cfg.get("telegram_bot_token") or "").strip()
        chat_id = str(tg_cfg.get("telegram_chat_id") or "").strip()
        if bot_token and chat_id and final_path and Path(final_path).is_file():
            print_substep("📤 Đang gửi video & bộ caption qua Telegram...", style="cyan")
            prod_title = str(getattr(args, "product_title", "") or "").strip()
            prod_url = str(getattr(args, "product_url", "") or "").strip()
            aff_info = (
                {"product_title": prod_title, "product_url": prod_url}
                if (prod_title or prod_url)
                else None
            )
            _deliver_rendered_video_to_telegram(
                client=TelegramBotClient(bot_token),
                chat_id=chat_id,
                mp4_path=Path(final_path),
                title=str(threads_obj.get("thread_title") or ""),
                topic=str(getattr(args, "topic", "") or tg_cfg.get("topic") or "all"),
                author=str(threads_obj.get("thread_author") or ""),
                top_comments=threads_obj.get("comments") or [],
                threads_comments=threads_obj.get("comments") or [],
                affiliate_research=aff_info,
                thread_url=str(threads_obj.get("thread_url") or url),
            )
            print_substep("✅ Đã gửi video qua Telegram!", style="bold green")
    except Exception as exc:
        print_substep(f"⚠️ Không thể tự động gửi Telegram: {exc}", style="yellow")

    return final_path


if __name__ == "__main__":
    run_threads_pipeline()
