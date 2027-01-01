"""TikTok Studio Playwright Auto-Uploader (mirrors threads/youtube_uploader.py)."""

from __future__ import annotations

import json
import re
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional

from playwright.sync_api import sync_playwright

from threads.publish_tracker import extract_post_id_from_stem, toggle_video_published
from utils.console import print_step, print_substep

DEFAULT_TT_AUTH_FILE = Path("threads_tiktok_auth.json")
DEFAULT_TT_UPLOADS_FILE = Path("video_creation/data/tiktok_uploads.json")

_TT_UPLOAD_URL = "https://www.tiktok.com/tiktokstudio/upload?from=webapp"
_TT_CONTENT_URL = "https://www.tiktok.com/tiktokstudio/content"


def _load_json(path: Path) -> Dict[str, Any]:
    if not path.is_file():
        return {}
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
        return obj if isinstance(obj, dict) else {}
    except Exception:
        return {}


def _save_json(path: Path, data: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def has_valid_tiktok_session(auth_file: Path = DEFAULT_TT_AUTH_FILE) -> bool:
    """Return True when auth_file contains active TikTok session cookies."""
    if not auth_file.is_file():
        return False
    try:
        state = json.loads(auth_file.read_text(encoding="utf-8"))
        cookies = state.get("cookies") or []
        names = {str(c.get("name") or "") for c in cookies if isinstance(c, dict)}
        return bool({"sessionid", "sid_tt", "sessionid_ss"} & names)
    except Exception:
        return False


def load_tiktok_uploads_map(
    uploads_file: Path = DEFAULT_TT_UPLOADS_FILE,
) -> Dict[str, Dict[str, Any]]:
    data = _load_json(uploads_file)
    items = data.get("items")
    return items if isinstance(items, dict) else {}


def record_tiktok_upload(
    video_path: Path,
    result: Dict[str, Any],
    uploads_file: Path = DEFAULT_TT_UPLOADS_FILE,
) -> None:
    data = _load_json(uploads_file)
    items = data.setdefault("items", {})
    post_id = extract_post_id_from_stem(video_path.stem)
    entry = {
        **result,
        "video_name": video_path.name,
        "stem": video_path.stem,
        "post_id": post_id,
        "uploaded_at": int(time.time()),
    }
    items[post_id] = entry
    if video_path.stem != post_id:
        items[video_path.stem] = entry
    _save_json(uploads_file, data)


def get_tiktok_auth_status(
    auth_file: Path = DEFAULT_TT_AUTH_FILE,
    cfg: Optional[Dict[str, Any]] = None,
    uploads_file: Path = DEFAULT_TT_UPLOADS_FILE,
) -> Dict[str, Any]:
    cdp_url = str((cfg or {}).get("cdp_url") or "").strip()
    logged_in = has_valid_tiktok_session(auth_file)
    uploads = load_tiktok_uploads_map(uploads_file)
    return {
        "authenticated": logged_in,
        "has_cdp": bool(cdp_url),
        "auth_file": str(auth_file),
        "uploads_count": len(
            {v.get("post_id") or k for k, v in uploads.items() if isinstance(v, dict)}
        ),
    }


def compute_next_tt_schedule_dt(
    schedule_hhmm: str = "20:00", min_lead_minutes: int = 20
) -> datetime:
    """Return the next local datetime matching HH:MM at least `min_lead_minutes` in the future."""
    hh, mm = 20, 0
    m = re.match(r"^\s*(\d{1,2}):(\d{2})\s*$", schedule_hhmm or "")
    if m:
        hh = max(0, min(23, int(m.group(1))))
        mm = max(0, min(59, int(m.group(2))))
    now = datetime.now()
    target = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
    if target <= now + timedelta(minutes=min_lead_minutes):
        target += timedelta(days=1)
    return target


def save_tiktok_login_state(
    auth_file: Path = DEFAULT_TT_AUTH_FILE,
    cdp_url: Optional[str] = None,
    timeout_sec: int = 180,
) -> Dict[str, Any]:
    """Open TikTok Studio upload page so the user can scan QR/sign in once, then save session."""
    print_step("Mở trình duyệt để kết nối TikTok Studio (quét QR trên điện thoại)...")
    with sync_playwright() as p:
        browser = None
        if cdp_url:
            browser = p.chromium.connect_over_cdp(cdp_url)
            ctx = browser.contexts[0] if browser.contexts else browser.new_context()
            page = ctx.new_page()
        else:
            browser = p.chromium.launch(headless=False)
            ctx = browser.new_context(viewport={"width": 1280, "height": 860})
            page = ctx.new_page()

        try:
            page.goto(_TT_UPLOAD_URL, wait_until="domcontentloaded", timeout=35000)
            deadline = time.time() + max(30, int(timeout_sec))
            logged_in = False
            while time.time() < deadline:
                cookies = ctx.cookies("https://www.tiktok.com")
                names = {c.get("name") for c in cookies}
                if {"sessionid", "sid_tt", "sessionid_ss"} & names and "/login" not in page.url:
                    logged_in = True
                    break
                page.wait_for_timeout(1500)

            if not logged_in:
                raise RuntimeError(
                    "Hết thời gian chờ đăng nhập TikTok Studio (chưa thấy phiên đăng nhập)."
                )

            auth_file.parent.mkdir(parents=True, exist_ok=True)
            ctx.storage_state(path=str(auth_file))
            print_substep(
                f"✅ Đã lưu phiên đăng nhập TikTok Studio vào {auth_file}", style="bold green"
            )
            return {"authenticated": True, "auth_file": str(auth_file)}
        finally:
            if not cdp_url and browser is not None:
                browser.close()


def _dismiss_tiktok_studio_overlays(page: Any) -> None:
    """Close onboarding/tour overlays (e.g. react-joyride-portal) on TikTok Studio."""
    try:
        page.evaluate("""() => {
                const portal = document.getElementById('react-joyride-portal');
                if (portal) {
                    const btns = Array.from(portal.querySelectorAll('button, [role="button"]'));
                    for (const b of btns) {
                        const t = (b.innerText || '').trim();
                        if (/^(đã hiểu|got it|bỏ qua|skip|đóng|close|x|tiếp|next)$/i.test(t)) {
                            b.click();
                        }
                    }
                    portal.remove();
                }
                for (const ov of document.querySelectorAll('.react-joyride__overlay, [data-test-id="overlay"]')) {
                    ov.remove();
                }
            }""")
    except Exception:
        pass


def _detect_captcha_or_login_block(page: Any) -> Optional[str]:
    url_low = (page.url or "").lower()
    if "/login" in url_low:
        return "Chưa đăng nhập TikTok Studio (bị chuyển về trang đăng nhập). Hãy bấm 'Kết nối TikTok' để quét QR lại."
    try:
        has_cap = page.evaluate("""() => {
                const txt = (document.body?.innerText || '').toLowerCase();
                if (document.querySelector('[id*="captcha"], [class*="captcha"], iframe[src*="captcha"]')) return true;
                return txt.includes('verify to continue') || txt.includes('xác minh để tiếp tục');
            }""")
        if has_cap:
            return "TikTok yêu cầu xác minh CAPTCHA trên trình duyệt. Vui lòng mở trình duyệt xác minh thủ công rồi thử lại."
    except Exception:
        pass
    return None


def upload_tiktok_video(
    video_path: Path,
    caption: str = "",
    tags: Optional[List[str]] = None,
    privacy_mode: str = "draft",
    schedule_hhmm: str = "20:00",
    auth_file: Path = DEFAULT_TT_AUTH_FILE,
    cdp_url: Optional[str] = None,
    headless: bool = True,
    cfg: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Upload a vertical MP4 video to TikTok Studio Web via Playwright."""
    if not video_path.is_file():
        raise FileNotFoundError(f"Không tìm thấy file video: {video_path}")

    resolved_cdp = (cdp_url or (cfg or {}).get("cdp_url") or "").strip() or None
    if not resolved_cdp and not has_valid_tiktok_session(auth_file):
        raise RuntimeError(
            "Chưa kết nối tài khoản TikTok Studio. Hãy bấm 'Kết nối TikTok' trên Web UI (hoặc chạy --tt-login) để quét QR 1 lần."
        )

    full_caption = (caption or "").strip()
    if tags:
        clean_tags = " ".join(
            t if str(t).startswith("#") else f"#{str(t).strip()}" for t in tags if str(t).strip()
        )
        if clean_tags and clean_tags not in full_caption:
            full_caption = f"{full_caption} {clean_tags}".strip()
    full_caption = full_caption[:2200]

    mode_norm = (privacy_mode or "draft").strip().lower()
    if mode_norm not in ("self_only", "public", "schedule", "draft"):
        mode_norm = "draft"

    print_step(f"Đang upload {video_path.name} lên TikTok Studio ({mode_norm})...")

    with sync_playwright() as p:
        browser = None
        created_ctx = False
        if resolved_cdp:
            browser = p.chromium.connect_over_cdp(resolved_cdp)
            ctx = browser.contexts[0] if browser.contexts else browser.new_context()
            page = ctx.new_page()
        else:
            browser = p.chromium.launch(headless=headless)
            ctx = browser.new_context(
                storage_state=str(auth_file),
                viewport={"width": 1366, "height": 900},
                locale="vi-VN",
            )
            created_ctx = True
            page = ctx.new_page()

        try:
            page.goto(_TT_UPLOAD_URL, wait_until="domcontentloaded", timeout=40000)
            page.wait_for_timeout(2500)

            block_msg = _detect_captcha_or_login_block(page)
            if block_msg:
                raise RuntimeError(block_msg)

            file_input = page.locator('input[type="file"]').first
            file_input.wait_for(state="attached", timeout=25000)
            file_input.set_input_files(str(video_path.resolve()))
            print_substep("📤 Đã nạp file MP4 vào TikTok Studio, đang chờ xử lý video...")

            editor = page.locator('div[contenteditable="true"]').first
            editor.wait_for(state="visible", timeout=90000)
            page.wait_for_timeout(1500)
            _dismiss_tiktok_studio_overlays(page)

            if full_caption:
                editor.click(force=True)
                page.keyboard.press("Meta+A")
                page.keyboard.press("Control+A")
                page.keyboard.press("Backspace")
                page.keyboard.insert_text(full_caption)
                page.wait_for_timeout(800)

            # Wait until TikTok finishes uploading/processing (post/draft button enabled)
            deadline = time.time() + 180
            while time.time() < deadline:
                block_msg = _detect_captcha_or_login_block(page)
                if block_msg:
                    raise RuntimeError(block_msg)
                ready = page.evaluate("""() => {
                        const btns = Array.from(document.querySelectorAll('button'));
                        const postBtn = btns.find(b => /^(đăng|post|lên lịch|schedule)$/i.test((b.innerText || '').trim()));
                        return Boolean(postBtn && !postBtn.disabled && postBtn.getAttribute('aria-disabled') !== 'true');
                    }""")
                if ready:
                    break
                page.wait_for_timeout(1500)

            _dismiss_tiktok_studio_overlays(page)
            publish_note = ""
            sched_str = ""
            if mode_norm == "draft":
                draft_btn = page.locator('button[data-e2e="save_draft_button"]').first
                if draft_btn.count() == 0:
                    draft_btn = (
                        page.locator("button")
                        .filter(
                            has_text=re.compile(r"^(Bản nháp|Lưu bản nháp|Save draft|Draft)$", re.I)
                        )
                        .first
                    )
                if draft_btn.count() > 0:
                    saved_ok = False
                    for _attempt in range(3):
                        _dismiss_tiktok_studio_overlays(page)
                        try:
                            draft_btn.scroll_into_view_if_needed(timeout=3000)
                        except Exception:
                            pass
                        _dismiss_tiktok_studio_overlays(page)
                        try:
                            draft_btn.click(timeout=5000)
                        except Exception:
                            draft_btn.evaluate("el => el.click()")
                        # Wait up to 8s for redirect to /content or saved-to-draft confirmation
                        for _w in range(8):
                            page.wait_for_timeout(1000)
                            if "/tiktokstudio/content" in (page.url or ""):
                                saved_ok = True
                                break
                            try:
                                body_t = (page.inner_text("body") or "").lower()
                                if any(
                                    k in body_t
                                    for k in (
                                        "saved to draft",
                                        "đã lưu vào bản nháp",
                                        "lưu bản nháp thành công",
                                        "draft saved",
                                    )
                                ):
                                    saved_ok = True
                                    break
                            except Exception:
                                pass
                        if saved_ok:
                            break
                    if not saved_ok:
                        raise RuntimeError(
                            "Đã bấm Save draft nhưng TikTok Studio không xác nhận lưu bản nháp (thử lại hoặc kiểm tra trình duyệt)."
                        )
                    publish_note = "Đã lưu vào Bản nháp TikTok Studio."
                else:
                    raise RuntimeError("Không tìm thấy nút Lưu bản nháp trên TikTok Studio.")
            else:
                if mode_norm == "self_only":
                    # Must select "Chỉ mình tôi" / "Only you" / "Only me" before posting; never post public by accident
                    _dismiss_tiktok_studio_overlays(page)
                    private_re = re.compile(
                        r"(Chỉ mình bạn|Chỉ mình tôi|Only you|Only me|Private|Riêng tư)", re.I
                    )
                    public_re = re.compile(r"^(Mọi người|Everyone|Công khai|Public)$", re.I)
                    dd = (
                        page.locator(
                            'button[role="combobox"].Select__trigger, [role="combobox"], button'
                        )
                        .filter(has_text=public_re)
                        .first
                    )
                    already_private = (
                        page.locator('button[role="combobox"].Select__trigger, [role="combobox"]')
                        .filter(has_text=private_re)
                        .first
                    )
                    if already_private.count() == 0:
                        picked_private = False
                        for _attempt in range(3):
                            _dismiss_tiktok_studio_overlays(page)
                            if dd.count() > 0:
                                try:
                                    dd.scroll_into_view_if_needed(timeout=3000)
                                except Exception:
                                    pass
                                dd.click(force=True)
                            else:
                                page.evaluate("""() => {
                                        const candidates = Array.from(document.querySelectorAll('button[role="combobox"], [role="combobox"], button'));
                                        for (const el of candidates) {
                                            const t = (el.innerText || '').trim();
                                            if (/^(Mọi người|Everyone|Công khai|Public)$/i.test(t)) {
                                                el.scrollIntoView({block: 'center'});
                                                el.click();
                                                break;
                                            }
                                        }
                                    }""")
                            page.wait_for_timeout(800)
                            opt = (
                                page.locator(
                                    '[role="option"].Select__item, [role="option"], [role="menuitem"]'
                                )
                                .filter(has_text=private_re)
                                .first
                            )
                            if opt.count() > 0:
                                try:
                                    opt.scroll_into_view_if_needed(timeout=3000)
                                    opt.click(force=True, timeout=4000)
                                    picked_private = True
                                except Exception:
                                    picked_private = False
                            if not picked_private:
                                picked_private = page.evaluate("""() => {
                                        const opts = Array.from(document.querySelectorAll('[role="option"].Select__item, [role="option"], [role="menuitem"], .Select__item'));
                                        for (const el of opts) {
                                            const t = (el.innerText || '').trim();
                                            if (/(Chỉ mình bạn|Chỉ mình tôi|Only you|Only me|Private|Riêng tư)/i.test(t)) {
                                                el.click();
                                                return true;
                                            }
                                        }
                                        return false;
                                    }""")
                            page.wait_for_timeout(700)
                            if (
                                picked_private
                                and page.locator(
                                    'button[role="combobox"].Select__trigger, [role="combobox"]'
                                )
                                .filter(has_text=private_re)
                                .count()
                                > 0
                            ):
                                break
                            picked_private = False
                        if not picked_private:
                            raise RuntimeError(
                                "Không chọn được chế độ 'Chỉ mình tôi (Only me)' trên TikTok Studio nên đã dừng để tránh đăng công khai nhầm."
                            )
                    page.wait_for_timeout(600)
                elif mode_norm == "schedule":
                    dt = compute_next_tt_schedule_dt(schedule_hhmm)
                    sched_str = dt.strftime("%Y-%m-%d %H:%M")
                    # Toggle schedule switch if present
                    toggled = page.evaluate("""() => {
                            const lbls = Array.from(document.querySelectorAll('label, span, div'));
                            for (const el of lbls) {
                                const t = (el.innerText || '').trim();
                                if (/^(Lên lịch|Schedule)$/i.test(t)) {
                                    const sw = el.parentElement?.querySelector('input[type="checkbox"], [role="switch"]') || el;
                                    sw.click();
                                    return true;
                                }
                            }
                            return false;
                        }""")
                    if toggled:
                        page.wait_for_timeout(800)
                    publish_note = (
                        f"Đã chọn lịch {sched_str} (kiểm tra lại giờ trên TikTok Studio nếu cần)."
                    )

                post_btn = (
                    page.locator("button")
                    .filter(has_text=re.compile(r"^(Đăng|Post|Lên lịch|Schedule)$", re.I))
                    .last
                )
                post_btn.wait_for(state="visible", timeout=15000)
                post_btn.click()
                page.wait_for_timeout(4000)

                # Confirm modal if TikTok asks "Đăng ngay?" / "Post now?"
                confirm_btn = (
                    page.locator("button")
                    .filter(has_text=re.compile(r"^(Đăng ngay|Post now|Xác nhận|Confirm)$", re.I))
                    .first
                )
                if confirm_btn.count() > 0:
                    try:
                        confirm_btn.click(timeout=3000)
                        page.wait_for_timeout(3000)
                    except Exception:
                        pass

            if created_ctx:
                try:
                    ctx.storage_state(path=str(auth_file))
                except Exception:
                    pass

            result = {
                "ok": True,
                "privacy_mode": mode_norm,
                "publish_at": sched_str,
                "caption": full_caption,
                "studio_url": _TT_CONTENT_URL,
                "note": publish_note,
            }
            record_tiktok_upload(video_path, result)
            if mode_norm != "draft":
                post_id = extract_post_id_from_stem(video_path.stem)
                try:
                    toggle_video_published(post_id, "tiktok")
                except Exception:
                    pass
            print_substep(f"✅ Đã đẩy {video_path.name} lên TikTok Studio!", style="bold green")
            return result
        finally:
            if created_ctx and browser is not None:
                browser.close()
