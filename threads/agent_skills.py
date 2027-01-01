"""Modular daily skills for the Toolmmo Hub Telegram Agent: sales & reports."""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from typing import Any, Dict, List, Optional

from threads.agent_memory import format_memory_telegram, load_memory

DEFAULT_LICENSE_SERVER_URL = "https://threads-video-maker-bot.vercel.app"


def fetch_sales_summary(
    cfg: Dict[str, Any],
    timeout: int = 12,
) -> Dict[str, Any]:
    """Query the License Server admin endpoint for Toolmmo Studio key & order stats."""
    base_url = (
        (
            os.environ.get("LICENSE_SERVER_URL")
            or str(cfg.get("license_server_url") or "")
            or DEFAULT_LICENSE_SERVER_URL
        )
        .strip()
        .rstrip("/")
    )
    admin_secret = (
        os.environ.get("ADMIN_SECRET")
        or os.environ.get("LICENSE_ADMIN_SECRET")
        or str(cfg.get("admin_secret") or "")
    ).strip()
    if not admin_secret:
        return {
            "ok": False,
            "configured": False,
            "error": "Chưa cấu hình biến môi trường ADMIN_SECRET trên Railway.",
        }

    req = urllib.request.Request(
        f"{base_url}/api/admin/keys",
        headers={
            "X-Admin-Secret": admin_secret,
            "Accept": "application/json",
            "User-Agent": "Toolmmo-Hub-Agent/1.0",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        return {"ok": False, "configured": True, "error": f"HTTP {exc.code} từ License Server."}
    except Exception as exc:
        return {"ok": False, "configured": True, "error": str(exc)[:180]}

    keys: List[Dict[str, Any]] = list(data.get("keys") or [])
    orders: List[Dict[str, Any]] = list(data.get("orders") or [])
    paid_orders = [o for o in orders if str(o.get("status") or "").lower() in ("paid", "confirmed")]
    pending_orders = [o for o in orders if str(o.get("status") or "").lower() == "pending"]
    active_keys = [k for k in keys if str(k.get("status") or "").lower() == "active"]
    revenue_vnd = sum(int(o.get("amount_vnd") or 0) for o in paid_orders)

    return {
        "ok": True,
        "configured": True,
        "total_keys": len(keys),
        "active_keys": len(active_keys),
        "total_orders": len(orders),
        "paid_orders": len(paid_orders),
        "pending_orders": len(pending_orders),
        "revenue_vnd": revenue_vnd,
        "recent_pending": pending_orders[:5],
    }


def format_sales_telegram(cfg: Dict[str, Any], sales: Optional[Dict[str, Any]] = None) -> str:
    """Format Toolmmo Studio sales stats for Telegram HTML."""
    info = sales if sales is not None else fetch_sales_summary(cfg)
    if not info.get("ok"):
        return (
            "💰 <b>Doanh thu Toolmmo Studio</b>\n"
            f"• ⚠️ {info.get('error', 'Không lấy được dữ liệu.')}\n"
            "• <i>Thêm biến ADMIN_SECRET vào Railway Variables để bot tự báo đơn &amp; doanh thu.</i>"
        )

    rev = f"{int(info.get('revenue_vnd') or 0):,}".replace(",", ".")
    lines = [
        "💰 <b>Doanh thu Toolmmo Studio</b>",
        f"• Doanh thu (đơn đã duyệt): <b>{rev}đ</b>",
        f"• Đơn hàng: <b>{info['paid_orders']}</b> đã duyệt · <b>{info['pending_orders']}</b> chờ duyệt",
        f"• License Key: <b>{info['active_keys']}</b> đang hoạt động / {info['total_keys']} tổng",
    ]
    pending = info.get("recent_pending") or []
    if pending:
        lines.append("\n<b>Đơn đang chờ duyệt:</b>")
        for o in pending:
            code = o.get("payment_code") or o.get("order_id") or "?"
            amt = f"{int(o.get('amount_vnd') or 0):,}".replace(",", ".")
            lines.append(
                f"  - <code>{code}</code> ({o.get('plan_name') or o.get('plan') or 'key'} · {amt}đ)"
            )
    return "\n".join(lines)


def build_daily_hub_report(
    cfg: Dict[str, Any],
    publish_report: Optional[Dict[str, Any]] = None,
    sales: Optional[Dict[str, Any]] = None,
    memory_path: Optional[Any] = None,
) -> str:
    """Build combined daily Hub report (videos + memory + Toolmmo sales)."""
    parts = ["📊 <b>Báo cáo Toolmmo Hub Agent</b>"]
    if publish_report:
        parts.append(
            "\n🎬 <b>Kho Video</b>\n"
            f"• Chưa đăng: <b>{publish_report.get('unposted_total', 0)}</b> · "
            f"Đã đăng: <b>{publish_report.get('posted_total', 0)}</b>\n"
            f"• TikTok chờ: <b>{len(publish_report.get('unposted_tiktok') or [])}</b> · "
            f"YouTube chờ: <b>{len(publish_report.get('unposted_youtube') or [])}</b>"
        )
    parts.append("\n" + format_sales_telegram(cfg, sales=sales))
    mem = load_memory(memory_path)
    if mem.get("likes_count") or mem.get("dislikes_count") or mem.get("lessons"):
        parts.append("\n" + format_memory_telegram(memory_path))
    return "\n".join(parts)


def build_trend_radar_telegram(
    trends_path: Optional[Any] = None,
    memory_path: Optional[Any] = None,
    limit: int = 5,
) -> str:
    """Summarize top hot topics from local threads_trends.json boosted by agent_memory (TrendRadar style)."""
    from pathlib import Path

    from threads.agent_memory import score_adjustment_for_text

    data_dir = os.environ.get("THREADS_DATA_DIR", "").strip()
    t_path = (
        Path(trends_path)
        if trends_path
        else (Path(data_dir) if data_dir else Path("."))
        / "video_creation"
        / "data"
        / "threads_trends.json"
    )
    if not t_path.is_file():
        return (
            "📡 <b>Trend Radar</b>\n"
            "• Chưa có dữ liệu xu hướng mới. Gửi <code>/trend tinhyeu</code> hoặc <code>/trend congso</code> để quét!"
        )
    try:
        raw = json.loads(t_path.read_text(encoding="utf-8"))
        items = raw.get("items") if isinstance(raw, dict) else raw
        items = list(items or [])
    except Exception:
        return "📡 <b>Trend Radar</b>\n• Không đọc được dữ liệu xu hướng hiện tại."

    if not items:
        return "📡 <b>Trend Radar</b>\n• Chưa có bài nổi bật nào. Thử gửi <code>/trend</code> để quét mới!"

    ranked = sorted(
        items,
        key=lambda x: int(x.get("likes") or x.get("thread_likes") or 0)
        + score_adjustment_for_text(
            str(x.get("title") or x.get("thread_title") or ""), path=memory_path
        )
        * 500,
        reverse=True,
    )[:limit]
    lines = ["📡 <b>Trend Radar — Top chủ đề đáng làm hôm nay</b>"]
    for i, it in enumerate(ranked, 1):
        title = " ".join(str(it.get("title") or it.get("thread_title") or "").split())[:90]
        likes = int(it.get("likes") or it.get("thread_likes") or 0)
        boost = score_adjustment_for_text(title, path=memory_path)
        tag = f" <i>(+gu {boost})</i>" if boost > 0 else ""
        lines.append(f"{i}. {title} (❤️ {likes}){tag}")
    lines.append(
        "\n<i>Gửi <code>/trend &lt;chủ đề&gt;</code> để quét mới hoặc <code>/humanize &lt;text&gt;</code> để viết mượt tự nhiên hơn!</i>"
    )
    return "\n".join(lines)
