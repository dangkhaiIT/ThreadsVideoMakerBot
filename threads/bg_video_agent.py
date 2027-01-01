"""Background Video Hunter & Quality Curator Agent.

Capabilities:
1. Understand natural-language Vietnamese/English style prompts
   (e.g. 'găng tay đen thớt gỗ', 'hái trái cây', 'tô màu', 'cafe', 'mưa đêm')
   or preset keys ('auto-black-gloves', 'auto-fruit', 'auto-cooking', 'auto-coloring', 'auto-cafe').
2. Search vertical / clean no-talking clips on Pexels (if free API key supplied) and YouTube Shorts.
3. Inspect downloaded clips with FFmpeg + NumPy/PIL:
   - Trim leading/trailing black frames
   - Reject split-panel vertical black bars or thick letterbox/pillarbox black borders
   - Reject frozen/static slideshow videos (requires real visual motion)
4. Maintain library metadata in `video_creation/data/bg_video_library.json` to avoid duplicate downloads.
"""

from __future__ import annotations

import hashlib
import json
import os
import random
import re
import shutil
import subprocess
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import requests
from PIL import Image

DEFAULT_BG_VIDEO_DIR = Path("assets/backgrounds/video")
DEFAULT_BG_LIBRARY_PATH = Path("video_creation/data/bg_video_library.json")

_SKIP_TITLE_RE = re.compile(
    r"(?i)\b(?:how to|tutorial|tips|guide|shoot|camera|gear|setup|behind the scenes|"
    r"react|review|podcast|explained|(?<!no )(?<!without )talking|vlog|voiceover|compilation|1 hour|2 hours|"
    r"create|with ai|100% free|step by step|miniature|factory|mass produces|diy)\b"
)


@dataclass(frozen=True)
class BgStyleSpec:
    preset_key: str
    file_prefix: str
    label: str
    yt_queries: Tuple[str, ...]
    pexels_queries: Tuple[str, ...]


BG_STYLE_SPECS: Dict[str, BgStyleSpec] = {
    "auto-black-gloves": BgStyleSpec(
        preset_key="auto-black-gloves",
        file_prefix="auto_black_gloves",
        label="🧤 Nấu ăn găng đen / Thớt gỗ (kiểu @tp.ho.kem.keng)",
        yt_queries=(
            "black gloves cooking ASMR no talking #shorts",
            "chopped sandwich wooden cutting board ASMR #shorts",
            "silent food prep overhead wooden board #shorts",
            "cooking steak black gloves overhead ASMR #shorts",
        ),
        pexels_queries=("chopping food overhead kitchen", "making sandwich wooden board"),
    ),
    "auto-fruit": BgStyleSpec(
        preset_key="auto-fruit",
        file_prefix="auto_fruit",
        label="🍓 Cắt / Hái trái cây POV (tự tìm)",
        yt_queries=(
            "satisfying fruit cutting ASMR no talking #shorts",
            "fresh fruit harvest picking orchard #shorts",
            "slicing mango fresh fruit ASMR #shorts",
        ),
        pexels_queries=("cutting fresh fruit closeup", "harvesting fruit tree"),
    ),
    "auto-douyin-cooking": BgStyleSpec(
        preset_key="auto-douyin-cooking",
        file_prefix="auto_douyin_cooking",
        label="🥢 Ẩm thực POV kiểu Douyin / Trung",
        yt_queries=(
            "沉浸式做饭 no talking #shorts",
            "第一视角切菜 #shorts",
            "治愈系美食制作 #shorts",
        ),
        pexels_queries=("asian cooking wok kitchen pov", "chopping vegetables food prep"),
    ),
    "auto-cooking": BgStyleSpec(
        preset_key="auto-cooking",
        file_prefix="auto_cooking",
        label="🍳 Nấu ăn ASMR (tự tìm nhiều clip)",
        yt_queries=(
            "black gloves cooking ASMR no talking #shorts",
            "cooking ASMR chopping food preparation no talking #shorts",
            "silent home cooking frying aesthetic cozy #shorts",
            "street food cooking sizzling closeup no talking #shorts",
            "late night cooking noodles aesthetic no talking #shorts",
        ),
        pexels_queries=("cooking top view kitchen", "frying pan food closeup"),
    ),
    "auto-coloring": BgStyleSpec(
        preset_key="auto-coloring",
        file_prefix="auto_coloring",
        label="🎨 POV Tô màu / Vẽ tranh (kiểu @zkaoakhhee)",
        yt_queries=(
            "tô màu thư giãn #shorts",
            "coloring markers satisfying #shorts",
            "relaxing coloring pages alcohol markers asmr",
            "cozy coloring book acrylic markers no talking #shorts",
        ),
        pexels_queries=(
            "drawing coloring paper markers",
            "painting watercolor top view",
            "sketchbook drawing hands",
        ),
    ),
    "auto-cafe": BgStyleSpec(
        preset_key="auto-cafe",
        file_prefix="auto_cafe",
        label="☕ Pha chế / Cafe chill (tự tìm)",
        yt_queries=(
            "aesthetic coffee making pouring ASMR no talking #shorts",
            "matcha latte ice pouring cafe aesthetic #shorts",
            "rainy coffee shop desk aesthetic lofi #shorts",
        ),
        pexels_queries=("pouring iced coffee glass", "barista coffee aesthetic"),
    ),
    "auto-satisfying": BgStyleSpec(
        preset_key="auto-satisfying",
        file_prefix="auto_satisfying",
        label="🧼 Cắt ghép / ASMR (tự tìm)",
        yt_queries=(
            "satisfying kinetic sand soap cutting ASMR no talking #shorts",
            "oddly satisfying clay slime mixing asmr #shorts",
        ),
        pexels_queries=("cutting soap clay satisfying", "pouring paint abstract"),
    ),
    "auto-anime": BgStyleSpec(
        preset_key="auto-anime",
        file_prefix="auto_anime",
        label="🌸 Anime Chill / Lofi Aesthetic (tự tìm)",
        yt_queries=(
            "anime rain night window lofi loop no talking #shorts",
            "anime sunset train scenery lofi chill loop #shorts",
            "anime lofi scenery aesthetic loop no talking #shorts",
            "anime cherry blossom street lofi chill loop #shorts",
            "ghibli style aesthetic chill scenery loop",
        ),
        pexels_queries=(
            "anime scenery",
            "rainy night neon window",
            "sunset train sky aesthetic",
            "cherry blossom street",
        ),
    ),
    "auto-nature": BgStyleSpec(
        preset_key="auto-nature",
        file_prefix="auto_nature",
        label="🌿 Thiên nhiên / Hoa lá / Mây trời chill (kiểu @matvu.threads)",
        yt_queries=(
            "aesthetic flowers nature sky loop no talking #shorts",
            "cherry blossom petals blue sky aesthetic chill #shorts",
            "calm river mountains nature relaxing vertical #shorts",
        ),
        pexels_queries=(
            "flowers wind blue sky",
            "calm lake mountains nature",
            "sunlight green forest leaves",
            "pink cherry blossom petals",
        ),
    ),
}

_PROMPT_STYLE_RULES: Tuple[Tuple[str, re.Pattern[str]], ...] = (
    (
        "auto-black-gloves",
        re.compile(
            r"(?i)(?:găng\s*đen|găng\s*tay\s*đen|thớt\s*gỗ|black\s*glove|bagel|sandwich|băm|thịt|steak)"
        ),
    ),
    (
        "auto-douyin-cooking",
        re.compile(
            r"(?i)(?:douyin|trung\s*quốc|tiểu\s*hồng\s*thư|xiaohongshu|沉浸式|第一视角|治愈系)"
        ),
    ),
    (
        "auto-fruit",
        re.compile(r"(?i)(?:trái\s*cây|hoa\s*quả|hái\s*quả|cắt\s*xoài|fruit|mango|peach|cherry)"),
    ),
    ("auto-coloring", re.compile(r"(?i)(?:tô\s*màu|vẽ\s*tranh|coloring|marker|drawing)")),
    ("auto-cafe", re.compile(r"(?i)(?:cafe|cà\s*phê|matcha|pha\s*chế|trà\s*sữa|coffee|latte)")),
    ("auto-satisfying", re.compile(r"(?i)(?:xà\s*phòng|cát|slime|asmr\s*cắt|satisfying|soap|clay)")),
    (
        "auto-anime",
        re.compile(r"(?i)(?:anime|hoạt\s*hình|ghibli|anh\s*đào|cherry\s*blossom|scenery)"),
    ),
    ("auto-cooking", re.compile(r"(?i)(?:nấu\s*ăn|đồ\s*ăn|cooking|chopping|food|kitchen)")),
)


def resolve_hunt_brief(
    style_or_prompt: str,
) -> Tuple[str, str, str, Tuple[str, ...], Tuple[str, ...]]:
    """Map preset key or natural prompt into `(preset_key, file_prefix, label, yt_queries, pexels_queries)`."""
    raw = (style_or_prompt or "").strip()
    if raw in BG_STYLE_SPECS:
        s = BG_STYLE_SPECS[raw]
        return s.preset_key, s.file_prefix, s.label, s.yt_queries, s.pexels_queries

    clean_prompt = raw[5:].strip() if raw.startswith("auto:") else raw
    for preset_key, pat in _PROMPT_STYLE_RULES:
        if pat.search(clean_prompt):
            s = BG_STYLE_SPECS[preset_key]
            return s.preset_key, s.file_prefix, s.label, s.yt_queries, s.pexels_queries

    if not clean_prompt:
        s = BG_STYLE_SPECS["auto-black-gloves"]
        return s.preset_key, s.file_prefix, s.label, s.yt_queries, s.pexels_queries

    slug = hashlib.sha1(clean_prompt.lower().encode("utf-8")).hexdigest()[:6]
    yt_qs = (
        f"{clean_prompt} no talking #shorts",
        f"{clean_prompt} ASMR #shorts",
        clean_prompt,
    )
    return (
        f"auto:{clean_prompt}",
        f"agent_{slug}",
        f"🔎 Agent săn: {clean_prompt}",
        yt_qs,
        (clean_prompt,),
    )


def _probe_video_meta(video_path: Path) -> Tuple[int, int, float]:
    ffprobe_bin = shutil.which("ffprobe")
    if not ffprobe_bin or not video_path.is_file():
        return 0, 0, 0.0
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
                "-show_entries",
                "format=duration",
                "-of",
                "json",
                str(video_path),
            ],
            capture_output=True,
            text=True,
            check=True,
        )
        data = json.loads(res.stdout or "{}")
        streams = data.get("streams") or [{}]
        w = int(streams[0].get("width") or 0)
        h = int(streams[0].get("height") or 0)
        dur = float((data.get("format") or {}).get("duration") or 0.0)
        return w, h, dur
    except Exception:
        return 0, 0, 0.0


def inspect_clip_quality(video_path: Path, portrait_only: bool = False) -> Tuple[bool, str]:
    """Check resolution, orientation, motion, split black bars, and letterbox/pillarbox quality."""
    w, h, dur = _probe_video_meta(video_path)
    if w == 0 or h == 0 or dur < 4.0:
        return False, f"Clip quá ngắn hoặc lỗi stream ({w}x{h}, {dur:.1f}s)"
    if max(w, h) < 720:
        return False, f"Độ phân giải thấp ({w}x{h})"
    if portrait_only and w > h:
        return False, f"Không phải video dọc 9:16 ({w}x{h})"

    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin:
        return True, "OK (không có ffmpeg kiểm frame)"

    try:
        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            arrays: List[np.ndarray] = []
            for idx, frac in enumerate((0.20, 0.55)):
                img_p = tdir / f"f{idx}.jpg"
                subprocess.run(
                    [
                        ffmpeg_bin,
                        "-y",
                        "-ss",
                        f"{max(0.5, dur * frac):.2f}",
                        "-i",
                        str(video_path),
                        "-frames:v",
                        "1",
                        "-vf",
                        "scale=270:-2",
                        str(img_p),
                    ],
                    capture_output=True,
                )
                if img_p.is_file():
                    with Image.open(img_p) as im:
                        arrays.append(np.asarray(im.convert("RGB"), dtype=np.float32))

            if len(arrays) == 2:
                motion_diff = float(np.mean(np.abs(arrays[1] - arrays[0])))
                if motion_diff < 1.6:
                    return False, f"Video tĩnh / gần như đứng yên (motion={motion_diff:.2f})"

                # Check dark black borders or split-column black bars inside the frame
                gray = np.mean(arrays[0], axis=2)
                col_means = np.mean(gray, axis=0)
                row_means = np.mean(gray, axis=1)
                dark_cols_ratio = float(np.mean(col_means < 12.0))
                dark_rows_ratio = float(np.mean(row_means < 12.0))
                if dark_cols_ratio > 0.14 or dark_rows_ratio > 0.18:
                    return (
                        False,
                        f"Có vạch/viền đen lớn (cols={dark_cols_ratio:.0%}, rows={dark_rows_ratio:.0%})",
                    )
    except Exception:
        pass

    return True, f"Sạch đẹp ({w}x{h}, {dur:.1f}s)"


def _load_library(lib_path: Path) -> Dict[str, Any]:
    if not lib_path.is_file():
        return {"clips": [], "rejected_ids": []}
    try:
        data = json.loads(lib_path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            data.setdefault("clips", [])
            data.setdefault("rejected_ids", [])
            return data
    except Exception:
        pass
    return {"clips": [], "rejected_ids": []}


def _save_library(lib_path: Path, data: Dict[str, Any]) -> None:
    lib_path.parent.mkdir(parents=True, exist_ok=True)
    lib_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def _hunt_from_pexels(
    pexels_queries: Tuple[str, ...],
    file_prefix: str,
    count: int,
    bg_dir: Path,
    api_key: str,
    rejected_ids: set[str],
    portrait_only: bool = False,
) -> List[Path]:
    saved: List[Path] = []
    if not api_key.strip():
        return saved
    headers = {"Authorization": api_key.strip()}
    for q in pexels_queries:
        if len(saved) >= count:
            break
        try:
            resp = requests.get(
                "https://api.pexels.com/videos/search",
                headers=headers,
                params={"query": q, "orientation": "portrait", "per_page": 8},
                timeout=15,
            )
            if not resp.ok:
                continue
            for v in resp.json().get("videos") or []:
                if len(saved) >= count:
                    break
                vid_id = f"px_{v.get('id')}"
                if vid_id in rejected_ids:
                    continue
                target = bg_dir / f"{file_prefix}_{vid_id}.mp4"
                if target.is_file() and target.stat().st_size > 20_000:
                    saved.append(target)
                    continue
                files = [
                    f
                    for f in (v.get("video_files") or [])
                    if f.get("file_type") == "video/mp4" and f.get("link")
                ]
                files.sort(
                    key=lambda f: (abs(int(f.get("height") or 0) - 1920), -int(f.get("height") or 0))
                )
                if not files:
                    continue
                r = requests.get(files[0]["link"], stream=True, timeout=30)
                if r.ok:
                    with target.open("wb") as fh:
                        for chunk in r.iter_content(chunk_size=65536):
                            if chunk:
                                fh.write(chunk)
                    ok, _ = inspect_clip_quality(target, portrait_only=portrait_only)
                    if ok:
                        saved.append(target)
                    else:
                        rejected_ids.add(vid_id)
                        target.unlink(missing_ok=True)
        except Exception:
            continue
    return saved


def _resolve_pexels_api_key(explicit_key: str = "") -> str:
    """Resolve Pexels API key from explicit arg, env var, or threads_auto.json."""
    if (explicit_key or "").strip():
        return explicit_key.strip()
    env_key = os.environ.get("PEXELS_API_KEY", "").strip()
    if env_key:
        return env_key
    cfg_path = Path("threads_auto.json")
    if cfg_path.is_file():
        try:
            cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
            if isinstance(cfg, dict):
                return str(cfg.get("pexels_api_key", "") or "").strip()
        except Exception:
            pass
    return ""


def _resolve_pixabay_api_key(explicit_key: str = "") -> str:
    """Resolve Pixabay API key from explicit arg, env var, or threads_auto.json."""
    if (explicit_key or "").strip():
        return explicit_key.strip()
    env_key = os.environ.get("PIXABAY_API_KEY", "").strip()
    if env_key:
        return env_key
    cfg_path = Path("threads_auto.json")
    if cfg_path.is_file():
        try:
            cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
            if isinstance(cfg, dict):
                key = str(cfg.get("pixabay_api_key", "") or "").strip()
                if key:
                    return key
                # Also accept a Pixabay-formatted key (`<digits>-<hex>`) if pasted into pexels_api_key
                px_key = str(cfg.get("pexels_api_key", "") or "").strip()
                if re.match(r"^\d+-[0-9a-fA-F]{16,}$", px_key):
                    return px_key
        except Exception:
            pass
    return ""


def _hunt_from_pixabay(
    queries: Tuple[str, ...],
    file_prefix: str,
    preset_key: str,
    count: int,
    bg_dir: Path,
    api_key: str,
    rejected_ids: set[str],
    lib: Dict[str, Any],
    portrait_only: bool = False,
) -> Tuple[List[Path], List[str]]:
    """Fetch clean watermark-free stock clips from Pixabay Video API."""
    from video_creation.threads_video import trim_black_edges_inplace

    saved: List[Path] = []
    rejected_notes: List[str] = []
    if not api_key.strip():
        return saved, rejected_notes

    existing_ids = {
        p.stem[len(file_prefix) + 1 :]
        for p in bg_dir.glob(f"{file_prefix}_pb_*.mp4")
        if p.is_file() and p.stat().st_size > 20_000
    }
    seen = set(existing_ids) | rejected_ids
    candidates: List[Tuple[str, str, int, int, str]] = []

    for q in queries:
        try:
            resp = requests.get(
                "https://pixabay.com/api/videos/",
                params={"key": api_key.strip(), "q": q, "per_page": 15, "safesearch": "true"},
                timeout=15,
            )
            if not resp.ok:
                continue
            for hit in resp.json().get("hits") or []:
                raw_id = hit.get("id")
                if not raw_id:
                    continue
                vid_id = f"pb_{raw_id}"
                if vid_id in seen:
                    continue
                videos = hit.get("videos") or {}
                best = None
                for tier in ("large", "medium", "small"):
                    info = videos.get(tier) or {}
                    vw = int(info.get("width") or 0)
                    vh = int(info.get("height") or 0)
                    vurl = str(info.get("url") or "").strip()
                    if vurl and max(vw, vh) >= 720:
                        best = (vurl, vw, vh)
                        break
                if not best:
                    continue
                vurl, vw, vh = best
                if portrait_only and vw > vh:
                    continue
                seen.add(vid_id)
                tags = str(hit.get("tags") or q).strip()
                candidates.append((vid_id, vurl, vw, vh, tags))
        except Exception:
            continue

    portrait_first = [c for c in candidates if c[3] >= c[2]]
    landscape_rest = [c for c in candidates if c[3] < c[2]]
    random.shuffle(portrait_first)
    random.shuffle(landscape_rest)

    for vid_id, vurl, vw, vh, tags in [*portrait_first, *landscape_rest]:
        if len(saved) >= count:
            break
        target = bg_dir / f"{file_prefix}_{vid_id}.mp4"
        try:
            r = requests.get(vurl, stream=True, timeout=30)
            if not r.ok:
                continue
            with target.open("wb") as fh:
                for chunk in r.iter_content(chunk_size=65536):
                    if chunk:
                        fh.write(chunk)
            if not target.is_file() or target.stat().st_size < 20_000:
                target.unlink(missing_ok=True)
                continue
            trim_black_edges_inplace(target)
            ok, reason = inspect_clip_quality(target, portrait_only=portrait_only)
            if ok:
                saved.append(target)
                lib["clips"].append(
                    {
                        "name": target.name,
                        "style": preset_key,
                        "source_url": vurl,
                        "title": f"Pixabay: {tags}",
                        "added_at": int(time.time()),
                    }
                )
            else:
                if "Không phải video dọc" not in reason:
                    rejected_ids.add(vid_id)
                rejected_notes.append(f"{target.name}: {reason}")
                target.unlink(missing_ok=True)
        except Exception:
            target.unlink(missing_ok=True)

    return saved, rejected_notes


def hunt_background_videos(
    style_or_prompt: str = "auto-black-gloves",
    count: int = 3,
    bg_dir: Path = DEFAULT_BG_VIDEO_DIR,
    lib_path: Path = DEFAULT_BG_LIBRARY_PATH,
    pexels_api_key: str = "",
    pixabay_api_key: str = "",
    portrait_only: bool = False,
) -> Dict[str, Any]:
    """Autonomously hunt, inspect, and cache clean background clips matching a style or user prompt."""
    from video_creation.threads_video import trim_black_edges_inplace

    bg_dir.mkdir(parents=True, exist_ok=True)
    preset_key, file_prefix, label, yt_queries, pexels_queries = resolve_hunt_brief(style_or_prompt)
    lib = _load_library(lib_path)
    rejected_ids = set(str(x) for x in lib.get("rejected_ids", []))
    resolved_pixabay_key = _resolve_pixabay_api_key(pixabay_api_key)
    resolved_pexels_key = _resolve_pexels_api_key(pexels_api_key)
    if resolved_pexels_key == resolved_pixabay_key:
        resolved_pexels_key = ""

    accepted: List[Path] = []
    rejected_notes: List[str] = []

    # 1. Optional Pixabay stock videos (free instant key, zero text/watermarks)
    if resolved_pixabay_key:
        pb_saved, pb_rej = _hunt_from_pixabay(
            pexels_queries,
            file_prefix,
            preset_key,
            count,
            bg_dir,
            resolved_pixabay_key,
            rejected_ids,
            lib,
            portrait_only=portrait_only,
        )
        accepted.extend(pb_saved)
        rejected_notes.extend(pb_rej)

    # 2. Optional Pexels portrait videos (cleanest, zero text/watermarks)
    if len(accepted) < count and resolved_pexels_key:
        accepted.extend(
            _hunt_from_pexels(
                pexels_queries,
                file_prefix,
                count - len(accepted),
                bg_dir,
                resolved_pexels_key,
                rejected_ids,
                portrait_only=portrait_only,
            )
        )

    # 2. YouTube Shorts / overhead ASMR search
    if len(accepted) < count:
        try:
            import yt_dlp

            existing_ids = {
                p.stem[len(file_prefix) + 1 :]
                for p in bg_dir.glob(f"{file_prefix}_*.mp4")
                if p.is_file() and p.stat().st_size > 20_000
            }
            candidates: List[Tuple[str, str, str]] = []
            seen = set(existing_ids) | rejected_ids
            with yt_dlp.YoutubeDL(
                {
                    "quiet": True,
                    "extract_flat": "in_playlist",
                    "socket_timeout": 12,
                    "noplaylist": True,
                }
            ) as ydl:
                for q in yt_queries:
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
                        if not vid_id or not vid_url or vid_id in seen:
                            continue
                        if _SKIP_TITLE_RE.search(title):
                            continue
                        if dur is not None and not (10 <= float(dur) <= 600):
                            continue
                        seen.add(vid_id)
                        candidates.append((vid_id, vid_url, title))

            vertical_first = [c for c in candidates if "/shorts/" in c[1]]
            others = [c for c in candidates if "/shorts/" not in c[1]]
            random.shuffle(vertical_first)
            random.shuffle(others)

            attempts = 0
            for vid_id, vid_url, title in [*vertical_first, *others]:
                if len(accepted) >= count or attempts >= max(8, count * 4):
                    break
                attempts += 1
                target = bg_dir / f"{file_prefix}_{vid_id}.mp4"
                dl_opts = {
                    "format": "bestvideo[vcodec^=avc1][width<=1080][height<=1920][ext=mp4]/bestvideo[vcodec^=avc1][height<=1080][ext=mp4]/bestvideo[height<=1920][ext=mp4]/best[ext=mp4]",
                    "js_runtimes": {"node": {}},
                    "remote_components": ["ejs:github"],
                    "outtmpl": str(target),
                    "retries": 2,
                    "socket_timeout": 15,
                    "noplaylist": True,
                    "quiet": True,
                }
                try:
                    with yt_dlp.YoutubeDL(dl_opts) as dl_ydl:
                        dl_ydl.download([vid_url])
                    if not target.is_file() or target.stat().st_size < 20_000:
                        target.unlink(missing_ok=True)
                        continue
                    trim_black_edges_inplace(target)
                    ok, reason = inspect_clip_quality(target, portrait_only=portrait_only)
                    if ok:
                        accepted.append(target)
                        lib["clips"].append(
                            {
                                "name": target.name,
                                "style": preset_key,
                                "source_url": vid_url,
                                "title": title,
                                "added_at": int(time.time()),
                            }
                        )
                    else:
                        if "Không phải video dọc" not in reason:
                            rejected_ids.add(vid_id)
                        rejected_notes.append(f"{target.name}: {reason}")
                        target.unlink(missing_ok=True)
                except Exception:
                    target.unlink(missing_ok=True)
        except Exception as exc:
            rejected_notes.append(f"Search error: {exc}")

    lib["rejected_ids"] = sorted(rejected_ids)[-300:]
    _save_library(lib_path, lib)
    return {
        "ok": len(accepted) > 0,
        "preset_key": preset_key,
        "label": label,
        "clips": [str(p) for p in accepted],
        "names": [p.name for p in accepted],
        "rejected": rejected_notes,
    }
