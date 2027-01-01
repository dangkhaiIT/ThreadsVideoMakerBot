from __future__ import annotations

import json
import re
import select
import sys
from contextlib import contextmanager
from pathlib import Path
from typing import TYPE_CHECKING, Any, Dict, Iterator, List, Optional, Tuple

from PIL import Image, ImageDraw, ImageFont

from utils.console import print_step, print_substep
from utils.vi_text import is_vietnamese_text

if TYPE_CHECKING:
    from playwright.sync_api import Page

THREADS_POST_RE = re.compile(r"/@([^/]+)/post/([A-Za-z0-9_-]+)")

_JUNK_FILLER_RE = re.compile(
    r"(?i)^(?:hóng+|chấm+|xin\s*vía+|tui\s*cũng\s*(?:vậy|thế)|t\s*cũng\s*(?:vậy|thế)|"
    r"giống\s*tui+|đồng\s*cảm+|chia\s*buồn+|tội\s*quá+|thật\s*(?:luôn|à|hả)|"
    r"vậy\s*[àá]|oke+|ok+|chuẩn+|đúng\s*(?:r|rồi)|real+|same+|cứu+|tag\b.*)$"
)
_WIT_CUE_RE = re.compile(
    r"(?i)(?:=\)+|:\)+|:\)\)+|=\)\)+|ủa\b|khum\b|chứ\s*bộ|tưởng\b|ai\s*ngờ|cười|"
    r"[😂🤣💀😭🤡🥹👀]|(?<!\w)\d+(?:k|tr|trieu|triệu|%|năm|tháng|ngày)\b|\?)"
)


_ECOM_SEEDING_RE = re.compile(
    r"(?i)(?:s\.shopee\.vn|shopee\.vn|shp\.ee|lazada\.vn|tiki\.vn|sendo\.vn|"
    r"(?:https?://\S*(?:shopee|lazada|tiki|sendo))|"
    r"(?:\bshopee\b|\bshoppe\b|\bsọp\s*pe\b).{0,40}(?:link|mua|sốp|shop|ở\s*đây))"
)
_OFFTOPIC_NOTICE_RE = re.compile(
    r"(?i)(?:cảnh\s*báo\s*lừa\s*đảo|sử\s*dụng\s*ảnh\s*của\s*mình\s*để\s*giả\s*mạo|"
    r"tài\s*khoản\s*không\s*chính\s*chủ|tuyệt\s*đối\s*không\s*chuyển\s*tiền|"
    r"nhận\s*pr\b|liên\s*hệ\s*booking|tuyển\s*ctv)"
)


def is_affiliate_seeding_comment(text: str) -> bool:
    """Return True for affiliate link-spam / seeding or off-topic account-warning replies."""
    t = text or ""
    return bool(_ECOM_SEEDING_RE.search(t) or _OFFTOPIC_NOTICE_RE.search(t))


def is_junk_comment(text: str) -> bool:
    """Return True for empty/filler or affiliate-link seeding replies while preserving short witty zingers."""
    body = re.sub(r"\s+", " ", (text or "").strip())
    if not body:
        return True
    if is_affiliate_seeding_comment(body):
        return True
    alpha_tokens = re.findall(r"[a-zA-ZÀ-ỹ0-9]+", body)
    if len(alpha_tokens) < 2:
        return True
    cleaned_no_punct = re.sub(r"[.!?,~…\s]+$", "", body).strip()
    if len(cleaned_no_punct) < 28 and _JUNK_FILLER_RE.match(cleaned_no_punct):
        return True
    # Very short (< 12 chars) comments without wit/laughter cues or numbers are usually low-value noise
    if len(body) < 12 and not _WIT_CUE_RE.search(body):
        return True
    return False


def score_comment_smart(text: str, likes: int = 0) -> float:
    """Score a comment balancing likes, storytelling depth, and short witty punchlines."""
    import math

    body = re.sub(r"\s+", " ", (text or "").strip())
    length = len(body)
    safe_likes = max(0, int(likes or 0))
    if is_junk_comment(body):
        return -50.0

    # Narrative/insight depth reward (40-420 chars reads great in longer videos)
    depth_bonus = min(length, 320) * 0.24
    if 40 <= length <= 420:
        depth_bonus += 26.0

    # Preserve short-to-medium funny zingers so comedy/satire replies aren't buried
    wit_bonus = 22.0 if (12 <= length <= 90 and _WIT_CUE_RE.search(body)) else 0.0
    punct_bonus = 8.0 if any(p in body for p in (".", ",", "?", "!")) else 0.0
    link_penalty = -45.0 if ("http://" in body.lower() or "https://" in body.lower()) else 0.0

    return round(
        safe_likes * 1.25
        + math.log1p(safe_likes) * 14.0
        + depth_bonus
        + wit_bonus
        + punct_bonus
        + link_penalty,
        2,
    )


def parse_threads_url(url: str) -> Tuple[str, str]:
    """Extract `(author_handle, shortcode)` from a Threads post URL."""
    match = THREADS_POST_RE.search(url)
    if not match:
        raise ValueError(
            f"Invalid Threads post URL: {url!r}. Expected format like https://www.threads.com/@user/post/<id>"
        )
    return match.group(1), match.group(2)


def parse_count(raw: str) -> int:
    """Parse Threads localized count strings like '10,6K', '1.8K', '2M', '286' into integers."""
    if not raw:
        return 0
    cleaned = raw.strip().upper().replace("\u00a0", "")
    match = re.search(r"(\d+(?:[.,]\d+)?)\s*([KMB])?", cleaned)
    if not match:
        return 0
    num_str, suffix = match.groups()
    if suffix:
        num_val = float(num_str.replace(",", "."))
        multiplier = {"K": 1_000, "M": 1_000_000, "B": 1_000_000_000}[suffix]
        return int(num_val * multiplier)
    digits = re.sub(r"[.,]", "", num_str)
    return int(digits) if digits.isdigit() else 0


_EXTRACT_CARDS_JS = r"""
() => {
    const region = document.querySelector('[role="region"]') || document.body;
    const cards = Array.from(region.querySelectorAll('div[data-pressable-container="true"]')).filter(
        (el) => !el.parentElement.closest('div[data-pressable-container="true"]')
    );

    const parseCard = (card, index) => {
        const postLinks = Array.from(card.querySelectorAll('a[href*="/post/"]'));
        let permalink = "";
        let postId = "";
        for (const a of postLinks) {
            const href = a.getAttribute("href") || "";
            const m = href.match(/\/@[^/]+\/post\/([A-Za-z0-9_-]+)/);
            if (m) {
                permalink = href.split("?")[0];
                postId = m[1];
                break;
            }
        }

        let author = "";
        const authorLinks = Array.from(card.querySelectorAll('a[href^="/@"]'));
        for (const a of authorLinks) {
            const href = a.getAttribute("href") || "";
            const m = href.match(/^\/@([^/?#]+)/);
            if (m) {
                author = m[1];
                break;
            }
        }

        let likesText = "";
        let repliesText = "";
        const buttons = Array.from(card.querySelectorAll('div[role="button"], button'));
        for (const btn of buttons) {
            const titleEl = btn.querySelector("svg title");
            const aria = (btn.getAttribute("aria-label") || "").trim();
            const label = (titleEl ? titleEl.textContent : aria).trim();
            if (/^(Thích|Like)$/i.test(label)) {
                likesText = (btn.innerText || "").trim();
            } else if (/^(Trả lời|Bình luận|Reply|Comment)$/i.test(label)) {
                repliesText = (btn.innerText || "").trim();
            }
        }

        // Collect text from body spans/divs while excluding header metadata, buttons, and action counts.
        const ignoredTexts = new Set([
            author,
            "@" + author,
            "Dịch",
            "Translate",
            "Xem thêm",
            "More",
            "Đã ghim",
            "Pinned",
            "Tác giả",
            "Author",
            "·",
            likesText,
            repliesText,
        ]);

        const relTimeRe = /^(?:(?:khoảng\s+)?\d+\s*(?:giây|phút|giờ|ngày|tuần|tháng|năm|[smhdwy])(?:\s+trước)?|\d{1,2}\/\d{1,2}\/\d{2,4})$/i;
        const hasTopicTag = Boolean(card.querySelector('a[href*="/search"], a[href*="/tag"]'));

        const candidateNodes = Array.from(card.querySelectorAll('span[dir="auto"], div[dir="auto"]'));
        const lines = [];
        const seen = new Set();

        for (const node of candidateNodes) {
            // Skip if inside author link, post timestamp link, topic link, time tag, or interactive button
            if (
                node.closest('a[href^="/@"]') ||
                node.closest('a[href*="/post/"]') ||
                node.closest('a[href*="/search"]') ||
                node.closest('a[href*="/tag"]') ||
                node.closest("time") ||
                node.closest('div[role="button"]') ||
                node.closest("button")
            ) {
                continue;
            }
            // Skip container nodes that have nested dir="auto" children to avoid duplicate parent/child lines
            if (node.querySelector('span[dir="auto"], div[dir="auto"]')) {
                continue;
            }
            let text = (node.innerText || "").trim();
            text = text.replace(/\n+(?:Dịch|Translate)\s*$/i, "").trim();
            // Strip Threads multi-part counter badge (e.g. "1/2", "2/3") attached at end of a post
            text = text.replace(/\s+(\d{1,2})\/(\d{1,2})\s*$/, (full, a, b) => {
                const na = Number(a), nb = Number(b);
                return (na >= 1 && na <= nb && nb >= 2 && nb <= 20) ? "" : full;
            }).trim();
            if (!text || ignoredTexts.has(text) || relTimeRe.test(text)) {
                continue;
            }
            const partMatch = text.match(/^(\d{1,2})\/(\d{1,2})$/);
            if (partMatch && Number(partMatch[1]) >= 1 && Number(partMatch[1]) <= Number(partMatch[2]) && Number(partMatch[2]) >= 2 && Number(partMatch[2]) <= 20) {
                continue;
            }
            if (/^\d+(?:[.,]\d+)?\s*[KMB]?$/i.test(text)) {
                continue;
            }
            if (/^(?:Trả lời|Reply to)\s+[A-Za-z0-9_.]+\.{3}$/i.test(text) || /^(?:Xem hoạt động|View activity)$/i.test(text)) {
                continue;
            }
            if (!seen.has(text)) {
                seen.add(text);
                lines.push(text);
            }
        }

        return {
            index,
            post_id: postId,
            permalink,
            author,
            likes_text: likesText,
            replies_text: repliesText,
            has_topic_tag: hasTopicTag,
            text: lines.join("\n").trim(),
        };
    };

    return cards.map((c, idx) => parseCard(c, idx));
}
"""


def _dismiss_popups(page: Page) -> None:
    """Close or hide login modals and floating signup overlays if present."""
    for label in ("Đóng", "Close", "Not now", "Lúc khác"):
        locator = page.locator(
            f'[role="dialog"] button[aria-label="{label}"], [role="dialog"] [role="button"][aria-label="{label}"]'
        ).first
        try:
            if locator.is_visible(timeout=300):
                locator.click()
                page.wait_for_timeout(200)
                break
        except Exception:
            pass

    # Remove any remaining fixed/sticky dialogs, backdrops, or column headers without touching thread cards
    try:
        page.evaluate("""
            () => {
                for (const el of document.querySelectorAll('[role="dialog"], [aria-modal="true"], [role="tooltip"], [role="status"], [role="alert"]')) {
                    if (!el.querySelector('[role="region"], div[data-pressable-container="true"]')) {
                        el.style.display = 'none';
                    }
                }
                for (const el of document.querySelectorAll('div, header, nav')) {
                    if (el.querySelector('div[data-pressable-container="true"]')) {
                        continue;
                    }
                    const st = getComputedStyle(el);
                    if (st.position === 'fixed' || st.position === 'sticky') {
                        const txt = el.innerText || '';
                        const rect = el.getBoundingClientRect();
                        const isBackdrop = rect.width >= window.innerWidth * 0.8 && rect.height >= window.innerHeight * 0.8;
                        const isStickyHeader = st.position === 'sticky' && rect.top <= 10 && rect.height < 160;
                        if (
                            isBackdrop ||
                            isStickyHeader ||
                            /Tham gia Threads|Đăng nhập hoặc đăng ký|Log in or sign up|lượt xem|views|^Thread$|nhắn tin cho mọi người|message anyone/im.test(txt)
                        ) {
                            el.style.display = 'none';
                        }
                    }
                }
            }
            """)
    except Exception:
        pass


def _ensure_top_sort(page: Page) -> None:
    """Ensure the Threads replies sort dropdown is set to Top ('Hàng đầu' / 'Top')."""
    try:
        region = page.locator('[role="region"]').first
        sort_btn = region.locator(
            '[role="button"]:has-text("Mới đây"), [role="button"]:has-text("Recent")'
        ).first
        if sort_btn.is_visible(timeout=1000):
            print_substep("Switching Threads comment sort to Top (Hàng đầu)...")
            sort_btn.click()
            page.wait_for_timeout(400)
            for top_label in ("Hàng đầu", "Top"):
                option = page.locator(
                    f'[role="menuitem"]:has-text("{top_label}"), [role="button"]:has-text("{top_label}")'
                ).first
                if option.is_visible(timeout=1000):
                    option.click()
                    page.wait_for_timeout(1500)
                    break
    except Exception:
        pass


def _inject_card_styles(page: Page, mask_author: bool = True, card_theme: str = "dark") -> None:
    """Style Threads cards for crisp Reel screenshots (light or dark card theme)."""
    is_light = (card_theme or "dark").strip().lower() == "light"
    page_bg = "#ffffff" if is_light else "#000000"
    card_bg = "#ffffff" if is_light else "#181818"
    card_border = "rgba(0, 0, 0, 0.10)" if is_light else "rgba(255, 255, 255, 0.14)"
    card_shadow = "0 6px 24px rgba(0, 0, 0, 0.12)" if is_light else "none"
    mask_css = ""
    if mask_author:
        mask_css = """
        div[data-pressable-container="true"] a[href*="/@"]:not(:has(img)):not(:has(video)) {
            filter: blur(5.5px) !important;
            opacity: 0.88 !important;
            display: inline-block !important;
        }
        div[data-pressable-container="true"] svg[aria-label="Đã xác minh"],
        div[data-pressable-container="true"] svg[aria-label="Verified"] {
            filter: blur(4px) !important;
            opacity: 0.75 !important;
        }
        div[data-pressable-container="true"] [aria-label="Xem thêm"],
        div[data-pressable-container="true"] [aria-label="More"] {
            visibility: hidden !important;
        }
        """

    css = f"""
    html, body {{
        background-color: {page_bg} !important;
    }}
    header, nav, [role="banner"], [role="dialog"], [aria-modal="true"] {{
        display: none !important;
    }}
    div[data-pressable-container="true"] {{
        background-color: {card_bg} !important;
        border: 1px solid {card_border} !important;
        box-shadow: {card_shadow} !important;
        border-radius: 14px !important;
        padding: 16px 18px !important;
        margin: 8px 0 !important;
    }}
    {mask_css}
    """
    text_color = "#111111" if is_light else "#f5f5f5"
    page.add_style_tag(content=css)
    _dismiss_popups(page)
    page.evaluate(
        f"""
        ([maskAuthor, textColor]) => {{
            const cards = document.querySelectorAll('div[data-pressable-container="true"]');
            for (const card of cards) {{
                // Reveal Threads spoiler overlays (sparkle canvas + transparent/hidden text spans) before screenshot
                for (const cnv of card.querySelectorAll('canvas')) {{
                    const trigger = cnv.closest('[role="button"], button, div') || cnv.parentElement || cnv;
                    try {{ cnv.click(); }} catch (e) {{}}
                    try {{ trigger.click(); }} catch (e) {{}}
                    cnv.style.setProperty('display', 'none', 'important');
                    const targets = [trigger, ...trigger.querySelectorAll('*')];
                    for (const t of targets) {{
                        if (t.tagName === 'CANVAS') continue;
                        t.style.setProperty('opacity', '1', 'important');
                        t.style.setProperty('visibility', 'visible', 'important');
                        t.style.setProperty('filter', 'none', 'important');
                        t.style.setProperty('color', textColor, 'important');
                        t.style.setProperty('-webkit-text-fill-color', textColor, 'important');
                    }}
                }}
                for (const el of card.querySelectorAll('span, div')) {{
                    if (!el.innerText || !el.innerText.trim()) continue;
                    const cs = window.getComputedStyle(el);
                    if (cs.opacity === '0' || cs.color === 'rgba(0, 0, 0, 0)' || cs.color === 'transparent' || cs.webkitTextFillColor === 'rgba(0, 0, 0, 0)') {{
                        el.style.setProperty('opacity', '1', 'important');
                        el.style.setProperty('visibility', 'visible', 'important');
                        el.style.setProperty('color', textColor, 'important');
                        el.style.setProperty('-webkit-text-fill-color', textColor, 'important');
                    }}
                }}
                // Hide "Dịch" / "Translate" triggers cleanly
                for (const el of card.querySelectorAll('span, div, a, button, [role="button"]')) {{
                    if (el.children.length === 0) {{
                        const t = (el.innerText || '').trim();
                        if (t === 'Dịch' || t === 'Translate') {{
                            el.style.display = 'none';
                        }}
                    }}
                }}
                // Hide logged-in footer controls inside main post card (sort dropdown, Xem hoạt động, Trả lời... composer)
                const innerWrap = card.firstElementChild;
                if (innerWrap) {{
                    for (const row of Array.from(innerWrap.children)) {{
                        if (row.querySelector('a[href*="/post/"]')) continue;
                        const hasLike = Array.from(row.querySelectorAll('svg title, [aria-label]')).some(
                            x => /^(Thích|Like)$/i.test((x.textContent || x.getAttribute('aria-label') || '').trim())
                        );
                        if (hasLike) continue;
                        const rowTxt = (row.innerText || '').trim();
                        if (
                            /Xem hoạt động|View activity/i.test(rowTxt) ||
                            /^(?:Hàng đầu|Mới đây|Top|Recent)(?:\\s|$)/i.test(rowTxt) ||
                            /^(?:Trả lời|Reply to)\\s+[A-Za-z0-9_.]+\\.{{3}}/i.test(rowTxt)
                        ) {{
                            row.style.display = 'none';
                        }}
                    }}
                }}
                // Always blur external e-commerce links (Shopee, Lazada, Tiki...) & their link-preview cards/logos
                const _ecomRe = /(?:s\\.shopee\\.vn|shopee\\.vn|shp\\.ee|lazada\\.vn|tiki\\.vn|sendo\\.vn|shopee|shoppe)/i;
                for (const a of card.querySelectorAll('a[href]')) {{
                    const href = a.getAttribute('href') || '';
                    const aTxt = a.innerText || '';
                    if (href.startsWith('/@') || href.includes('/post/')) continue;
                    if (_ecomRe.test(href) || _ecomRe.test(aTxt) || href.includes('l.threads.')) {{
                        const hasPreviewImg = Boolean(a.querySelector('img'));
                        a.style.filter = hasPreviewImg ? 'blur(10px)' : 'blur(6px)';
                        a.style.opacity = '0.75';
                        if (!hasPreviewImg) a.style.display = 'inline-block';
                    }}
                }}
                const _walker = document.createTreeWalker(card, NodeFilter.SHOW_TEXT, null);
                const _textNodes = [];
                while (_walker.nextNode()) _textNodes.push(_walker.currentNode);
                const _inlineEcomRe = /((?:https?:\\/\\/)?(?:s\\.shopee\\.vn|shopee\\.vn|shp\\.ee|lazada\\.vn|tiki\\.vn|sendo\\.vn)\\S*|\\bshoppe\\b|\\bshopee\\b)/gi;
                for (const tn of _textNodes) {{
                    const parentEl = tn.parentElement;
                    if (!parentEl || parentEl.closest('a[href]')) continue;
                    const val = tn.nodeValue || '';
                    if (!_inlineEcomRe.test(val)) continue;
                    _inlineEcomRe.lastIndex = 0;
                    const frag = document.createDocumentFragment();
                    let lastIdx = 0;
                    let m;
                    while ((m = _inlineEcomRe.exec(val)) !== null) {{
                        if (m.index > lastIdx) frag.appendChild(document.createTextNode(val.slice(lastIdx, m.index)));
                        const sp = document.createElement('span');
                        sp.textContent = m[0];
                        sp.style.filter = 'blur(6px)';
                        sp.style.display = 'inline-block';
                        sp.style.opacity = '0.75';
                        frag.appendChild(sp);
                        lastIdx = m.index + m[0].length;
                    }}
                    if (lastIdx < val.length) frag.appendChild(document.createTextNode(val.slice(lastIdx)));
                    parentEl.replaceChild(frag, tn);
                }}
                if (!maskAuthor) continue;
                for (const img of card.querySelectorAll('img')) {{
                    const alt = (img.getAttribute('alt') || '').toLowerCase();
                    const rect = img.getBoundingClientRect();
                    const isAvatar =
                        alt.includes('ảnh đại diện') ||
                        alt.includes('profile picture') ||
                        alt.includes('avatar') ||
                        (rect.width > 0 && rect.width <= 56 && rect.height > 0 && rect.height <= 56 && !img.closest('a[href*="/post/"]'));
                    if (isAvatar) {{
                        img.style.filter = 'blur(5px)';
                        img.style.transform = 'scale(1.06)';
                        img.style.visibility = 'visible';
                    }}
                }}
                for (const a of card.querySelectorAll('a[href*="/@"]')) {{
                    if (!a.querySelector('img, video')) {{
                        a.style.filter = 'blur(5.5px)';
                        a.style.opacity = '0.88';
                        a.style.display = 'inline-block';
                        a.style.visibility = 'visible';
                    }}
                }}
                for (const btn of card.querySelectorAll('[role="button"], button')) {{
                    const title = btn.querySelector('svg title')?.textContent?.trim() || '';
                    const aria = btn.getAttribute('aria-label') || '';
                    if (/^(Xem thêm|More|Theo dõi|Follow)$/i.test(title) || /^(Xem thêm|More|Theo dõi|Follow)$/i.test(aria)) {{
                        if (btn.querySelector('img')) {{
                            for (const svg of btn.querySelectorAll('svg')) {{
                                svg.style.visibility = 'hidden';
                            }}
                        }} else {{
                            btn.style.visibility = 'hidden';
                        }}
                    }}
                }}
            }}
        }}
        """,
        [mask_author, text_color],
    )
    page.wait_for_timeout(200)


def _round_card_corners(image_path: Path, radius: int = 24) -> None:
    """Apply smooth transparent rounded corners to a captured card PNG for clean video overlay."""
    with Image.open(image_path) as im:
        rgba = im.convert("RGBA")
        mask = Image.new("L", rgba.size, 0)
        ImageDraw.Draw(mask).rounded_rectangle(
            [(0, 0), (rgba.width - 1, rgba.height - 1)],
            radius=radius,
            fill=255,
        )
        rgba.putalpha(mask)
        rgba.save(image_path)


def _reveal_card_hidden_media(locator: Any, page: Page) -> None:
    """Click Threads sensitive/spoiler overlay buttons (e.g. 'Spoiler', 'Tiết lộ nội dung') before capture."""
    try:
        clicked = locator.evaluate("""
            (card) => {
                let count = 0;
                const revealRe = /^(?:Spoiler|Tiết lộ|Tiết lộ nội dung|Hiển thị nội dung|Xem nội dung|Xem ảnh|Hiển thị ảnh|Xem spoiler|Show content|Reveal content|Show spoiler|Reveal spoiler|See photo|View content|Show media)$/i;
                for (const btn of card.querySelectorAll('button, div[role="button"], span[role="button"], span')) {
                    if (btn.tagName === 'A') continue;
                    const txt = (btn.innerText || '').trim();
                    const aria = (btn.getAttribute('aria-label') || '').trim();
                    if (revealRe.test(txt) || revealRe.test(aria)) {
                        const target = btn.closest('button, [role="button"]') || btn;
                        target.click();
                        count += 1;
                    }
                }
                return count;
            }
            """)
        if clicked:
            page.wait_for_timeout(650)
    except Exception:
        pass


def _capture_card_screenshot(locator: Any, output_path: Path, page: Page) -> None:
    """Center a card in viewport, reveal hidden media if gated, wait for images, hide sticky overlays, and screenshot."""
    locator.evaluate("el => el.scrollIntoView({ block: 'center', inline: 'nearest' })")
    _reveal_card_hidden_media(locator, page)
    locator.evaluate("""
        async (card) => {
            const imgs = Array.from(card.querySelectorAll('img'));
            await Promise.all(imgs.map(img => (img.complete && img.naturalWidth > 0) ? null : new Promise(r => {
                img.addEventListener('load', r, {once: true});
                img.addEventListener('error', r, {once: true});
                setTimeout(r, 4000);
            })));
        }
        """)
    page.wait_for_timeout(250)
    _dismiss_popups(page)
    locator.screenshot(path=str(output_path))
    _round_card_corners(output_path, radius=24)


def _render_fallback_card(
    text: str,
    likes: int,
    output_path: Path,
    is_main: bool = False,
    author: str = "",
    mask_author: bool = False,
    card_theme: str = "dark",
) -> None:
    """Render a Threads-style card with Pillow if DOM screenshot is unavailable."""
    # Strip emoji/pictograph chars unsupported by Roboto so no tofu boxes appear
    clean_text = re.sub(
        r"[\U0001F300-\U0001FAFF\U00002700-\U000027BF\U00002600-\U000026FF\uFE0F]",
        "",
        text,
    ).strip()

    width = 960
    padding = 40
    avatar_size = 64
    text_x = padding + avatar_size + 24
    max_text_w = width - text_x - padding

    font_path = Path("fonts/Roboto-Regular.ttf")
    bold_path = Path("fonts/Roboto-Bold.ttf")
    font_size = 34 if is_main else 31
    font = (
        ImageFont.truetype(str(font_path), font_size)
        if font_path.exists()
        else ImageFont.load_default()
    )
    meta_font = (
        ImageFont.truetype(str(bold_path if bold_path.exists() else font_path), 24)
        if font_path.exists()
        else ImageFont.load_default()
    )

    dummy = Image.new("RGB", (width, 200))
    draw = ImageDraw.Draw(dummy)
    wrapped_lines: List[str] = []
    for paragraph in clean_text.splitlines() or [""]:
        words = paragraph.split(" ")
        current = ""
        for w in words:
            trial = f"{current} {w}".strip()
            bbox = draw.textbbox((0, 0), trial, font=font)
            if bbox[2] - bbox[0] <= max_text_w or not current:
                current = trial
            else:
                wrapped_lines.append(current)
                current = w
        if current:
            wrapped_lines.append(current)

    line_h = int(font_size * 1.38)
    body_h = max(line_h, len(wrapped_lines) * line_h)
    height = padding + 42 + body_h + 64 + padding

    is_light = (card_theme or "dark").strip().lower() == "light"
    bg_rgb = (255, 255, 255) if is_light else (24, 24, 24)
    border_rgb = (224, 226, 232) if is_light else (55, 55, 55)
    avatar_rgb = (210, 214, 222) if is_light else (72, 72, 76)
    text_rgb = (20, 20, 22) if is_light else (243, 245, 247)
    icon_color = (110, 114, 122) if is_light else (160, 160, 165)

    img = Image.new("RGB", (width, height), color=bg_rgb)
    draw = ImageDraw.Draw(img)
    draw.rounded_rectangle(
        [(1, 1), (width - 2, height - 2)],
        radius=20,
        outline=border_rgb,
        width=2,
    )

    # Circular avatar placeholder with initial letter when author is shown
    draw.ellipse(
        [(padding, padding), (padding + avatar_size, padding + avatar_size)],
        fill=avatar_rgb,
    )
    if author and not mask_author:
        draw.text((text_x, padding + 2), author, font=meta_font, fill=text_rgb)
        initial = author[0].upper()
        draw.text((padding + 22, padding + 16), initial, font=meta_font, fill=text_rgb)

    y = padding + 38
    for line in wrapped_lines:
        draw.text((text_x, y), line, font=font, fill=text_rgb)
        y += line_h

    likes_str = f"{likes:,}" if likes else ""
    footer_y = y + 26
    # Vector heart icon
    hx, hy = text_x + 10, footer_y + 10
    draw.ellipse([(hx - 8, hy - 7), (hx, hy + 1)], outline=icon_color, width=2)
    draw.ellipse([(hx, hy - 7), (hx + 8, hy + 1)], outline=icon_color, width=2)
    draw.polygon([(hx - 8, hy - 1), (hx + 8, hy - 1), (hx, hy + 9)], outline=icon_color, fill=bg_rgb)
    if likes_str:
        draw.text((hx + 16, footer_y - 2), likes_str, font=meta_font, fill=icon_color)
    img.save(output_path)
    _round_card_corners(output_path, radius=20)


def _normalize_same_site(val: Any) -> Optional[str]:
    low = str(val or "").strip().lower()
    if low in ("strict",):
        return "Strict"
    if low in ("lax",):
        return "Lax"
    if low in ("none", "no_restriction"):
        return "None"
    return None


def import_threads_cookies(
    raw_input: str,
    auth_file: str | Path = "threads_auth.json",
) -> Path:
    """Parse browser cookies (Cookie-Editor JSON, Cookie header, or sessionid) and save Playwright storage_state."""
    raw = (raw_input or "").strip()
    if not raw:
        raise ValueError("Bạn chưa dán nội dung cookie hoặc sessionid.")

    cookies_out: List[Dict[str, Any]] = []

    if raw.startswith("{") or raw.startswith("["):
        parsed = json.loads(raw)
        items = parsed.get("cookies", []) if isinstance(parsed, dict) else parsed
        if not isinstance(items, list):
            raise ValueError("JSON cookie không đúng định dạng mảng cookies.")
        for item in items:
            if not isinstance(item, dict):
                continue
            name = str(item.get("name") or "").strip()
            value = str(item.get("value") or "")
            if not name:
                continue
            domain = str(item.get("domain") or ".threads.com").strip()
            cookie_obj: Dict[str, Any] = {
                "name": name,
                "value": value,
                "domain": domain,
                "path": str(item.get("path") or "/"),
                "httpOnly": bool(item.get("httpOnly", name == "sessionid")),
                "secure": bool(item.get("secure", True)),
            }
            exp = item.get("expirationDate", item.get("expires"))
            if isinstance(exp, (int, float)) and exp > 0:
                cookie_obj["expires"] = float(exp)
            same_site = _normalize_same_site(item.get("sameSite"))
            if same_site:
                cookie_obj["sameSite"] = same_site
            cookies_out.append(cookie_obj)
    elif "=" in raw:
        # Support HTTP Cookie header ("a=1; b=2") or line-separated key=value pairs
        cleaned = raw.removeprefix("Cookie:").removeprefix("cookie:").strip()
        for part in re.split(r"[;\n]+", cleaned):
            seg = part.strip()
            if "=" not in seg:
                continue
            name, value = seg.split("=", 1)
            name = name.strip()
            value = value.strip()
            if not name:
                continue
            cookies_out.append(
                {
                    "name": name,
                    "value": value,
                    "domain": ".threads.com",
                    "path": "/",
                    "httpOnly": name == "sessionid",
                    "secure": True,
                }
            )
    else:
        # Single raw sessionid value pasted directly from Chrome DevTools Application -> Cookies
        cookies_out.append(
            {
                "name": "sessionid",
                "value": raw,
                "domain": ".threads.com",
                "path": "/",
                "httpOnly": True,
                "secure": True,
            }
        )

    has_auth = any(
        c.get("name") in ("sessionid", "ds_user_id") and c.get("value") for c in cookies_out
    )
    if not has_auth:
        raise ValueError(
            "Không tìm thấy cookie đăng nhập (sessionid hoặc ds_user_id) trong nội dung bạn dán."
        )

    auth_path = Path(auth_file)
    auth_path.parent.mkdir(parents=True, exist_ok=True)
    auth_path.write_text(
        json.dumps({"cookies": cookies_out, "origins": []}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return auth_path


def has_valid_threads_session(auth_file: str | Path = "threads_auth.json") -> bool:
    """Return True only when auth_file contains authenticated Threads/Instagram session cookies."""
    auth_path = Path(auth_file)
    if not auth_path.is_file():
        return False
    try:
        data = json.loads(auth_path.read_text(encoding="utf-8"))
        for c in data.get("cookies", []):
            name = c.get("name")
            domain = c.get("domain") or ""
            if (
                name in ("sessionid", "ds_user_id")
                and c.get("value")
                and ("threads." in domain or "instagram." in domain)
            ):
                return True
    except Exception:
        pass
    return False


def save_threads_login_state(
    auth_file: str | Path = "threads_auth.json",
    cdp_url: Optional[str] = None,
) -> Path:
    """Save authenticated Threads session cookies via an existing Chrome CDP session or login browser."""
    from playwright.sync_api import sync_playwright

    auth_path = Path(auth_file)
    if cdp_url:
        print_step(f"Đang kết nối Chrome qua CDP để lưu phiên Threads: {cdp_url}")
        with sync_playwright() as p:
            browser = p.chromium.connect_over_cdp(cdp_url)
            if not browser.contexts:
                raise RuntimeError("Không tìm thấy phiên trình duyệt đang mở qua CDP.")
            context = browser.contexts[0]
            cookies = context.cookies()
            has_session = any(
                c.get("name") in ("sessionid", "ds_user_id")
                and c.get("value")
                and (
                    "threads." in (c.get("domain") or "") or "instagram." in (c.get("domain") or "")
                )
                for c in cookies
            )
            if not has_session:
                raise RuntimeError(
                    "Chrome đang kết nối CDP chưa đăng nhập Threads. "
                    "Hãy đăng nhập https://www.threads.com/ trên Chrome đó rồi bấm lại."
                )
            context.storage_state(path=str(auth_path))
        print_substep(
            f"Đã lưu phiên đăng nhập Threads từ Chrome CDP vào {auth_path}", style="bold green"
        )
        return auth_path

    print_step(
        "Đang mở cửa sổ đăng nhập Threads... Hãy đăng nhập trên cửa sổ trình duyệt vừa mở "
        "(tự động lưu sau khi đăng nhập xong, hoặc bấm 'Lưu phiên đăng nhập' / Enter)."
    )
    with sync_playwright() as p:
        launch_kwargs: Dict[str, Any] = {
            "headless": False,
            "ignore_default_args": ["--enable-automation"],
            "args": ["--disable-blink-features=AutomationControlled"],
        }
        try:
            browser = p.chromium.launch(channel="chrome", **launch_kwargs)
        except Exception:
            browser = p.chromium.launch(**launch_kwargs)

        context = browser.new_context(
            color_scheme="dark",
            viewport={"width": 1200, "height": 900},
            locale="vi-VN",
            timezone_id="Asia/Ho_Chi_Minh",
        )
        context.add_init_script(
            "Object.defineProperty(navigator, 'webdriver', {get: () => undefined})"
        )
        page = context.new_page()
        page.goto("https://www.threads.com/login", wait_until="domcontentloaded")

        saved = False
        while True:
            # 1. Auto-detect authenticated session cookies (Threads or Instagram SSO)
            try:
                cookies = context.cookies()
                has_threads_session = any(
                    c.get("name") in ("sessionid", "ds_user_id")
                    and ("threads." in (c.get("domain") or ""))
                    and c.get("value")
                    for c in cookies
                )
                has_any_ig_session = any(
                    c.get("name") in ("sessionid", "ds_user_id")
                    and ("instagram." in (c.get("domain") or ""))
                    and c.get("value")
                    for c in cookies
                )
                active_pages = [pg for pg in context.pages if not pg.is_closed()]
                current_url = (active_pages[-1].url if active_pages else (page.url or "")).lower()
                is_login_page = "/login" in current_url or "accounts/login" in current_url

                if (has_threads_session or has_any_ig_session) and not is_login_page:
                    # Navigate once to threads.com home if IG session just succeeded so threads.com cookies populate
                    if not has_threads_session and active_pages:
                        try:
                            active_pages[-1].goto(
                                "https://www.threads.com/",
                                wait_until="domcontentloaded",
                                timeout=15000,
                            )
                        except Exception:
                            pass
                    page.wait_for_timeout(1500)
                    context.storage_state(path=str(auth_path))
                    saved = True
                    break
            except Exception:
                pass

            if not any(not pg.is_closed() for pg in context.pages):
                break

            # 2. Check for manual Enter from terminal or Web GUI stdin signal
            try:
                if sys.stdin and not sys.stdin.closed:
                    ready, _, _ = select.select([sys.stdin], [], [], 0)
                    if ready:
                        sys.stdin.readline()
                        context.storage_state(path=str(auth_path))
                        saved = True
                        break
            except Exception:
                pass

            try:
                page.wait_for_timeout(400)
            except Exception:
                break

        try:
            browser.close()
        except Exception:
            pass

    if saved:
        print_substep(f"Đã lưu phiên đăng nhập Threads vào {auth_path}", style="bold green")
    else:
        print_substep("Đã đóng cửa sổ đăng nhập trước khi lưu phiên.", style="yellow")
    return auth_path


@contextmanager
def open_threads_page(
    headless: bool = True,
    cdp_url: Optional[str] = None,
    storage_state: Optional[str] = None,
    color_scheme: str = "dark",
) -> Iterator[Page]:
    """Open a Playwright page configured for Threads and clean it up on exit."""
    from playwright.sync_api import sync_playwright

    scheme = "light" if (color_scheme or "dark").strip().lower() == "light" else "dark"
    with sync_playwright() as p:
        own_browser = False
        if cdp_url:
            print_substep(f"Connecting to existing Chrome via CDP: {cdp_url}")
            browser = p.chromium.connect_over_cdp(cdp_url)
            context = (
                browser.contexts[0] if browser.contexts else browser.new_context(color_scheme=scheme)
            )
        else:
            browser = p.chromium.launch(headless=headless)
            own_browser = True
            ctx_kwargs: Dict[str, Any] = {
                "color_scheme": scheme,
                "viewport": {"width": 900, "height": 1600},
                "device_scale_factor": 2,
                "locale": "vi-VN",
                "timezone_id": "Asia/Ho_Chi_Minh",
            }
            if storage_state and Path(storage_state).exists():
                print_substep(f"Loading Threads session from {storage_state}")
                ctx_kwargs["storage_state"] = storage_state
            context = browser.new_context(**ctx_kwargs)

        page = context.new_page()
        page.set_default_timeout(20000)
        try:
            yield page
        finally:
            if cdp_url:
                try:
                    page.close()
                except Exception:
                    pass
            elif own_browser:
                browser.close()


def extract_threads_post(
    url: str,
    max_comments: int = 8,
    min_comment_length: int = 1,
    max_comment_length: int = 800,
    sort_mode: str = "likes",
    mask_author: bool = False,
    scroll_rounds: int = 6,
    headless: bool = True,
    cdp_url: Optional[str] = None,
    storage_state: Optional[str] = None,
    blocked_words: Optional[List[str]] = None,
    vietnamese_only_comments: bool = False,
    card_theme: str = "dark",
    output_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    """Fetch a Threads post and its top comments, plus capture card screenshots."""
    author_handle, shortcode = parse_threads_url(url)
    blocked = [w.strip().lower() for w in (blocked_words or []) if w.strip()]
    theme = "light" if (card_theme or "dark").strip().lower() == "light" else "dark"

    temp_root = Path(output_dir) if output_dir else Path(f"assets/temp/{shortcode}")
    png_dir = temp_root / "png"
    png_dir.mkdir(parents=True, exist_ok=True)

    print_step(f"Fetching Threads post & top comments: {url}")

    attempts = [storage_state, None] if (storage_state and not cdp_url) else [storage_state]
    main_post: Optional[Dict[str, Any]] = None
    collected_by_id: Dict[str, Dict[str, Any]] = {}

    for attempt_idx, attempt_storage in enumerate(attempts):
        retry_without_auth = False
        with open_threads_page(
            headless=headless,
            cdp_url=cdp_url,
            storage_state=attempt_storage,
            color_scheme=theme,
        ) as page:
            page.goto(url, wait_until="domcontentloaded", timeout=30000)
            if attempt_storage and not cdp_url and shortcode and shortcode not in (page.url or ""):
                print_substep(
                    f"Phiên đăng nhập ({attempt_storage}) bị Threads chuyển hướng sang {page.url}; thử tải lại không cần đăng nhập..."
                )
                retry_without_auth = True
            else:
                try:
                    page.wait_for_selector(
                        '[role="region"] div[data-pressable-container="true"]', timeout=20000
                    )
                except Exception as exc:
                    raise RuntimeError(
                        "Could not load Threads post cards. If Threads requires login on this IP/post, "
                        "run with --login first or pass --cdp."
                    ) from exc

                page.wait_for_timeout(1500)
                if (
                    attempt_storage
                    and not cdp_url
                    and shortcode
                    and shortcode not in (page.url or "")
                ):
                    print_substep(
                        f"Phiên đăng nhập ({attempt_storage}) bị Threads chuyển hướng sang {page.url}; thử tải lại không cần đăng nhập..."
                    )
                    retry_without_auth = True

            if retry_without_auth:
                continue

            _dismiss_popups(page)
            if max_comments > 0:
                _ensure_top_sort(page)

            collected_by_id = {}
            main_post = None
            on_target_page = (not shortcode) or (shortcode in (page.url or ""))

            for scroll_idx in range(max(1, scroll_rounds)):
                _dismiss_popups(page)
                cards: List[Dict[str, Any]] = page.evaluate(_EXTRACT_CARDS_JS)
                for card in cards:
                    pid = card.get("post_id") or ""
                    if not pid:
                        continue
                    card["likes"] = parse_count(card.get("likes_text", ""))
                    card["replies"] = parse_count(card.get("replies_text", ""))

                    if pid == shortcode and main_post is None:
                        main_post = card
                    elif main_post is None and card["index"] == 0 and on_target_page:
                        main_post = card
                    elif max_comments > 0 and pid != (
                        main_post["post_id"] if main_post else shortcode
                    ):
                        # Skip unrelated suggested/topic posts that Threads inserts below replies when logged out
                        if card.get("has_topic_tag"):
                            continue
                        if pid not in collected_by_id:
                            card["_orig_idx"] = len(collected_by_id)
                            collected_by_id[pid] = card

                if (max_comments <= 0 and main_post) or (
                    max_comments > 0 and len(collected_by_id) >= max_comments * 3
                ):
                    break
                if scroll_idx < scroll_rounds - 1:
                    page.mouse.wheel(0, 1400)
                    page.wait_for_timeout(1200)

            if main_post is None or not main_post.get("text"):
                raise RuntimeError("Failed to extract main post text from Threads page.")

            def _parse_thread_part(txt: str) -> Optional[tuple[int, int]]:
                m = re.search(
                    r"(?:^|[\s(])(\d{1,2})\s*/\s*(\d{1,2})(?:$|[\s).,!?:])", (txt or "").strip()
                )
                if not m:
                    return None
                cur_n, tot_n = int(m.group(1)), int(m.group(2))
                if 1 <= cur_n <= tot_n <= 20 and tot_n >= 2:
                    return (cur_n, tot_n)
                return None

            main_author_l = (
                str(main_post.get("author") or author_handle or "").strip().lstrip("@").lower()
            )
            main_part = _parse_thread_part(main_post.get("text", ""))
            author_chain_replies: List[Dict[str, Any]] = []
            community_candidates: List[Dict[str, Any]] = []

            for reply in collected_by_id.values():
                body = reply.get("text", "").strip()
                if not body:
                    continue
                if is_affiliate_seeding_comment(body):
                    continue
                r_author_l = str(reply.get("author") or "").strip().lstrip("@").lower()
                r_part = _parse_thread_part(body)
                is_author_continuation = bool(
                    main_author_l
                    and r_author_l == main_author_l
                    and (
                        (r_part is not None and r_part[0] >= 2)
                        or (
                            main_part is not None
                            and main_part[0] == 1
                            and reply.get("_orig_idx", 999) <= main_part[1] + 2
                        )
                    )
                )
                if is_author_continuation:
                    reply["_part_num"] = (
                        r_part[0] if r_part else (100 + int(reply.get("_orig_idx", 0)))
                    )
                    reply["_is_author_chain"] = True
                    author_chain_replies.append(reply)
                else:
                    community_candidates.append(reply)

            author_chain_replies.sort(
                key=lambda c: (int(c.get("_part_num", 999)), int(c.get("_orig_idx", 0)))
            )
            if author_chain_replies:
                print_substep(
                    f"Phát hiện chuỗi bài viết nối tiếp của tác giả ({len(author_chain_replies)} phần tiếp theo) — ưu tiên đọc & chụp đủ trước bình luận.",
                    style="cyan",
                )

            # Filter community replies (drop meaningless filler while keeping witty short zingers & deep stories)
            valid_replies: List[Dict[str, Any]] = []
            for reply in community_candidates:
                body = reply.get("text", "").strip()
                if not body:
                    continue
                if len(body) < min_comment_length or len(body) > max_comment_length:
                    continue
                if is_junk_comment(body):
                    continue
                body_lower = body.lower()
                if blocked and any(w in body_lower for w in blocked):
                    continue
                if vietnamese_only_comments and len(body) >= 25 and not is_vietnamese_text(body):
                    continue
                reply["_smart_score"] = score_comment_smart(body, reply.get("likes", 0))
                valid_replies.append(reply)

            main_likes = int(main_post.get("likes") or 0)
            resolved_sort = sort_mode
            if sort_mode == "auto":
                resolved_sort = "likes" if main_likes >= 300 else "top"

            if resolved_sort == "likes":
                valid_replies.sort(
                    key=lambda c: (-c.get("_smart_score", 0.0), -c["likes"], c["_orig_idx"])
                )
            else:
                # For newer/smaller posts (<300 likes), keep Threads "Hàng đầu" relevance while floating rich/witty replies
                valid_replies.sort(
                    key=lambda c: (
                        (
                            0
                            if len(c.get("text", "")) >= 30 or _WIT_CUE_RE.search(c.get("text", ""))
                            else 1
                        ),
                        c["_orig_idx"],
                    )
                )

            selected_replies = author_chain_replies + valid_replies[:max_comments]

            # Style and screenshot main post + selected top comments
            _inject_card_styles(page, mask_author=mask_author, card_theme=theme)
            page.wait_for_timeout(300)

            # Scroll back to top to capture main post cleanly
            page.evaluate("window.scrollTo(0, 0)")
            page.wait_for_timeout(500)

            title_png = png_dir / "title.png"
            try:
                main_locator = page.locator(
                    f'div[data-pressable-container="true"]:has(a[href*="/post/{main_post["post_id"]}"])'
                ).first
                _capture_card_screenshot(main_locator, title_png, page)
            except Exception:
                _render_fallback_card(
                    main_post["text"],
                    main_post.get("likes", 0),
                    title_png,
                    is_main=True,
                    author=main_post.get("author") or author_handle,
                    mask_author=mask_author,
                    card_theme=theme,
                )

            comments_out: List[Dict[str, Any]] = []
            for idx, reply in enumerate(selected_replies):
                comment_png = png_dir / f"comment_{idx}.png"
                captured = False
                try:
                    card_loc = page.locator(
                        f'div[data-pressable-container="true"]:has(a[href*="/post/{reply["post_id"]}"])'
                    ).first
                    if card_loc.count() == 0:
                        # Reset to top first so replies ordered out of DOM order are always found across virtualized scrolling
                        page.evaluate("window.scrollTo(0, 0)")
                        page.wait_for_timeout(350)
                        for _ in range(max(8, scroll_rounds * 2)):
                            if card_loc.count() > 0:
                                break
                            page.mouse.wheel(0, 900)
                            page.wait_for_timeout(550)
                    if card_loc.count() > 0:
                        _capture_card_screenshot(card_loc, comment_png, page)
                        captured = True
                except Exception:
                    captured = False

                if not captured:
                    _render_fallback_card(
                        reply["text"],
                        reply.get("likes", 0),
                        comment_png,
                        is_main=False,
                        author=reply.get("author", ""),
                        mask_author=mask_author,
                        card_theme=theme,
                    )

                comments_out.append(
                    {
                        "comment_body": reply["text"],
                        "comment_url": reply["permalink"],
                        "comment_id": reply["post_id"],
                        "comment_author": reply["author"],
                        "comment_likes": reply["likes"],
                        "screenshot_path": str(comment_png),
                        "is_story_part": bool(reply.get("_is_author_chain")),
                    }
                )

            break
    result = {
        "platform": "threads",
        "thread_url": url,
        "thread_title": main_post["text"],
        "thread_id": shortcode,
        "thread_author": main_post.get("author") or author_handle,
        "thread_likes": main_post.get("likes", 0),
        "is_nsfw": False,
        "comments": comments_out,
    }

    (temp_root / "threads_data.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print_substep(
        f"Extracted post @{result['thread_author']} and {len(comments_out)} top comments.",
        style="bold green",
    )
    return result
