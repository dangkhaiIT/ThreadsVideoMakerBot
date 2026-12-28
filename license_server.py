"""Standalone License & Billing Web Server (Deployable on Render/Koyeb/VPS Free Tier).

- Admin Web Portal: GET /admin (protected by ADMIN_SECRET)
- Public Client APIs for Desktop App:
    GET  /health
    GET  /api/license/status?device_id=...
    POST /api/license/start-trial
    POST /api/license/activate
    GET  /api/payment/plans
    POST /api/payment/create-order
    GET  /api/payment/order-status?order_id=...
    POST /api/payment/webhook
- Admin APIs (require X-Admin-Secret):
    GET  /api/admin/keys
    POST /api/admin/keys/generate
    POST /api/admin/orders/confirm
"""
from __future__ import annotations

import json
import os
import urllib.parse
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict

from threads.licensing import (
    PLANS,
    activate_license_key,
    confirm_payment_order,
    create_payment_order,
    delete_license_key,
    extend_license_key,
    generate_keys,
    get_db_backend_name,
    get_license_status,
    get_order_status,
    handle_payment_webhook,
    init_licensing_db,
    list_all_keys,
    list_recent_orders,
    start_free_trial,
    update_license_key,
)

ADMIN_HTML = r"""<!DOCTYPE html>
<html lang="vi">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Threads Video — Web Quản Trị Key & Thanh Toán</title>
  <style>
    body { font-family: -apple-system, BlinkMacSystemFont, "Inter", sans-serif; background:#f3f4f6; color:#111827; margin:0; padding:24px; }
    .wrap { max-width: 1040px; margin:0 auto; display:flex; flex-direction:column; gap:16px; }
    .card { background:#fff; border:1px solid #e5e7eb; border-radius:14px; padding:18px; box-shadow:0 2px 8px rgba(0,0,0,0.04); }
    h2, h3 { margin:0 0 10px; }
    .row { display:flex; gap:8px; flex-wrap:wrap; align-items:center; }
    input, select { padding:8px 11px; border:1px solid #d1d5db; border-radius:8px; font-size:13px; }
    .btn { padding:8px 14px; border-radius:8px; border:1px solid #d1d5db; background:#f9fafb; font-weight:600; cursor:pointer; font-size:13px; }
    .btn-primary { background:#111827; color:#fff; border-color:#111827; }
    .btn-green { background:#16a34a; color:#fff; border-color:#16a34a; }
    table { width:100%; border-collapse:collapse; font-size:13px; }
    th, td { text-align:left; padding:8px 10px; border-bottom:1px solid #e5e7eb; }
    th { color:#6b7280; }
    code { background:#f3f4f6; padding:2px 6px; border-radius:6px; font-weight:700; }
    .badge { padding:3px 8px; border-radius:999px; font-size:12px; font-weight:600; background:#f3f4f6; }
    .badge.paid { background:#dcfce7; color:#15803d; }
  </style>
</head>
<body>
  <div class="wrap">
    <div class="card">
      <h2>🔑 Web Quản Trị Key & Doanh Thu — Threads Video</h2>
      <p style="margin:0 0 12px;color:#6b7280;font-size:13px;">Trang này chạy trên Server riêng của bạn. Khách dùng Desktop App sẽ không thấy trang này.</p>
      <div class="row">
        <input id="sec" type="password" placeholder="Nhập ADMIN_SECRET" style="width:220px;" />
        <button class="btn btn-primary" onclick="loadAll()">Đăng nhập / Tải dữ liệu</button>
      </div>
    </div>

    <div class="card">
      <h3>Tạo License Key thủ công</h3>
      <div class="row">
        <select id="plan">
          <option value="trial_3d">Key 3 ngày (Free)</option>
          <option value="rent_30d" selected>Key 30 ngày (49.000đ)</option>
          <option value="lifetime">Key Vĩnh viễn (499.000đ)</option>
        </select>
        <input id="count" type="number" min="1" max="50" value="1" style="width:80px;" />
        <input id="note" placeholder="Ghi chú (tên khách / SĐT / Zalo)" style="width:240px;" />
        <button class="btn btn-primary" onclick="genKeys()">+ Tạo Key</button>
      </div>
      <div id="newKeys" style="margin-top:10px;font-size:13px;"></div>
    </div>

    <div class="card">
      <h3>Đơn hàng chuyển khoản gần đây</h3>
      <div style="overflow-x:auto;">
        <table>
          <thead><tr><th>Mã CK</th><th>Gói</th><th>Số tiền</th><th>Trạng thái</th><th>Key tự cấp</th><th>Thời gian</th><th>Thao tác</th></tr></thead>
          <tbody id="ordersBody"></tbody>
        </table>
      </div>
    </div>

    <div class="card">
      <h3>Danh sách Key trong Database</h3>
      <div style="overflow-x:auto;">
        <table>
          <thead><tr><th>Key</th><th>Gói</th><th>Trạng thái</th><th>Mã máy</th><th>Hết hạn</th><th>Ghi chú</th><th>Thao tác (Sửa / Gia hạn / Xoá)</th></tr></thead>
          <tbody id="keysBody"></tbody>
        </table>
      </div>
    </div>
  </div>
  <script>
    function hdrs() {
      const s = document.getElementById('sec').value.trim();
      return s ? { 'X-Admin-Secret': s, 'Content-Type': 'application/json' } : { 'Content-Type': 'application/json' };
    }
    async function loadAll() {
      const res = await fetch('/api/admin/keys', { headers: hdrs() });
      const data = await res.json();
      if (!res.ok) return alert(data.error || 'Sai ADMIN_SECRET');
      const ob = document.getElementById('ordersBody');
      ob.innerHTML = '';
      (data.orders || []).forEach(o => {
        const tr = document.createElement('tr');
        tr.innerHTML = `<td><code>${o.payment_code}</code></td><td>${o.plan_name}</td><td>${Number(o.amount_vnd).toLocaleString('vi-VN')}đ</td>
          <td><span class="badge ${o.status === 'paid' ? 'paid' : ''}">${o.status === 'paid' ? 'Đã TT' : 'Chờ TT'}</span></td>
          <td>${o.issued_key ? `<code>${o.issued_key}</code>` : '-'}</td>
          <td>${o.paid_at_text || o.created_at_text || '-'}</td>
          <td>${o.status !== 'paid' ? `<button class="btn btn-green" onclick="confirmOrd('${o.order_id}')">Xác nhận đã thu tiền</button>` : 'Xong'}</td>`;
        ob.appendChild(tr);
      });
      const kb = document.getElementById('keysBody');
      kb.innerHTML = '';
      (data.keys || []).forEach(k => {
        const tr = document.createElement('tr');
        const extBtns = !k.is_lifetime
          ? `<button class="btn" onclick="extendKey('${k.license_key}', 30, false)">+30 ngày</button> <button class="btn btn-green" onclick="extendKey('${k.license_key}', 0, true)">Vĩnh viễn</button>`
          : `<span class="badge paid">Trọn đời</span>`;
        const lockBtn = k.status === 'revoked'
          ? `<button class="btn" onclick="editKey('${k.license_key}', {status:'active'})">Mở khoá</button>`
          : `<button class="btn" onclick="editKey('${k.license_key}', {status:'revoked'})">Khoá</button>`;
        const unbindBtn = k.bound_device_id
          ? `<button class="btn" onclick="editKey('${k.license_key}', {unbind_device:true})" title="Gỡ khỏi máy cũ để chuyển sang máy mới">Gỡ máy</button>`
          : '';
        tr.innerHTML = `<td><code>${k.license_key}</code></td><td>${k.plan_name}</td><td>${k.status}</td>
          <td>${k.bound_device_id || '-'}</td><td>${k.expires_at_text || '-'}</td><td>${k.note || ''}</td>
          <td style="display:flex;gap:4px;flex-wrap:wrap;">
            ${extBtns}
            <button class="btn" onclick="promptEditNote('${k.license_key}', ${JSON.stringify(k.note || '')})">Sửa ghi chú</button>
            ${unbindBtn}
            ${lockBtn}
            <button class="btn" style="background:#dc2626;color:#fff;border-color:#dc2626;" onclick="deleteKey('${k.license_key}')">Xoá</button>
          </td>`;
        kb.appendChild(tr);
      });
    }
    async function extendKey(key, addDays, makeLifetime) {
      const res = await fetch('/api/admin/keys/extend', {
        method: 'POST',
        headers: hdrs(),
        body: JSON.stringify({ license_key: key, add_days: addDays, make_lifetime: makeLifetime }),
      });
      const data = await res.json();
      if (!res.ok) return alert(data.error || 'Lỗi gia hạn key');
      loadAll();
    }
    async function editKey(key, fields) {
      const res = await fetch('/api/admin/keys/update', {
        method: 'POST',
        headers: hdrs(),
        body: JSON.stringify({ license_key: key, ...fields }),
      });
      const data = await res.json();
      if (!res.ok) return alert(data.error || 'Lỗi sửa key');
      loadAll();
    }
    function promptEditNote(key, oldNote) {
      const n = prompt('Nhập ghi chú mới cho Key ' + key + ':', oldNote);
      if (n !== null) editKey(key, { note: n });
    }
    async function deleteKey(key) {
      if (!confirm('Bạn chắc chắn muốn XOÁ vĩnh viễn Key ' + key + '?')) return;
      const res = await fetch('/api/admin/keys/delete', {
        method: 'POST',
        headers: hdrs(),
        body: JSON.stringify({ license_key: key }),
      });
      const data = await res.json();
      if (!res.ok) return alert(data.error || 'Lỗi xoá key');
      loadAll();
    }
    async function genKeys() {
      const res = await fetch('/api/admin/keys/generate', {
        method: 'POST',
        headers: hdrs(),
        body: JSON.stringify({
          plan: document.getElementById('plan').value,
          count: parseInt(document.getElementById('count').value || '1', 10),
          note: document.getElementById('note').value.trim(),
        }),
      });
      const data = await res.json();
      if (!res.ok) return alert(data.error || 'Lỗi tạo key');
      document.getElementById('newKeys').innerHTML = 'Key mới: ' + (data.keys || []).map(k => `<code>${k.license_key}</code>`).join(' ');
      loadAll();
    }
    async function confirmOrd(orderId) {
      const res = await fetch('/api/admin/orders/confirm', {
        method: 'POST',
        headers: hdrs(),
        body: JSON.stringify({ order_id: orderId }),
      });
      const data = await res.json();
      if (!res.ok) return alert(data.error || 'Lỗi xác nhận');
      loadAll();
    }
  </script>
</body>
</html>
"""


def _load_bank_cfg() -> Dict[str, Any]:
    p = Path("threads_auto.json")
    cfg = json.loads(p.read_text(encoding="utf-8")) if p.is_file() else {}
    return cfg if isinstance(cfg, dict) else {}


class LicenseServerHandler(BaseHTTPRequestHandler):
    def _send_json(self, payload: Any, status: int = 200) -> None:
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _read_json(self) -> Dict[str, Any]:
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0:
            return {}
        return json.loads(self.rfile.read(length).decode("utf-8"))

    def _check_admin(self) -> bool:
        expected = (os.environ.get("ADMIN_SECRET") or _load_bank_cfg().get("admin_secret") or "").strip()
        if expected and (self.headers.get("X-Admin-Secret") or "").strip() != expected:
            self._send_json({"ok": False, "error": "Sai ADMIN_SECRET."}, status=403)
            return False
        return True

    def do_GET(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path == "/health":
            self._send_json({"ok": True, "service": "threads-license-server", "db_backend": get_db_backend_name()})
            return
        if parsed.path in ("/", "/admin"):
            body = ADMIN_HTML.encode("utf-8")
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if parsed.path == "/api/license/status":
            qs = urllib.parse.parse_qs(parsed.query or "")
            dev_id = (qs.get("device_id") or ["default-browser"])[0]
            self._send_json(get_license_status(dev_id))
            return
        if parsed.path == "/api/payment/plans":
            self._send_json({"ok": True, "plans": PLANS})
            return
        if parsed.path == "/api/payment/order-status":
            qs = urllib.parse.parse_qs(parsed.query or "")
            order_id = (qs.get("order_id") or [""])[0]
            try:
                self._send_json(get_order_status(order_id, bank_cfg=_load_bank_cfg()))
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)}, status=404)
            return
        if parsed.path == "/api/admin/keys":
            if not self._check_admin():
                return
            self._send_json({
                "ok": True,
                "keys": list_all_keys(limit=100),
                "orders": list_recent_orders(limit=50, bank_cfg=_load_bank_cfg()),
            })
            return
        self.send_error(HTTPStatus.NOT_FOUND)

    def do_POST(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        data = self._read_json()
        cfg = _load_bank_cfg()

        if parsed.path == "/api/license/start-trial":
            try:
                self._send_json(start_free_trial(str(data.get("device_id") or "")))
            except PermissionError as exc:
                self._send_json({"ok": False, "error": str(exc)}, status=403)
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)}, status=400)
            return

        if parsed.path == "/api/license/activate":
            try:
                self._send_json(activate_license_key(str(data.get("device_id") or ""), str(data.get("key") or "")))
            except PermissionError as exc:
                self._send_json({"ok": False, "error": str(exc)}, status=403)
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)}, status=400)
            return

        if parsed.path == "/api/payment/create-order":
            try:
                self._send_json(create_payment_order(str(data.get("device_id") or ""), str(data.get("plan") or ""), bank_cfg=cfg))
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)}, status=400)
            return

        if parsed.path == "/api/payment/webhook":
            wh_sec = str(os.environ.get("PAYMENT_WEBHOOK_SECRET") or cfg.get("payment_webhook_secret") or "").strip()
            if wh_sec:
                inc = (self.headers.get("Authorization") or self.headers.get("X-Webhook-Secret") or "").replace("Apikey ", "").replace("Bearer ", "").strip()
                if inc != wh_sec:
                    self._send_json({"ok": False, "error": "Invalid webhook secret"}, status=403)
                    return
            try:
                self._send_json(handle_payment_webhook(data, bank_cfg=cfg))
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)}, status=400)
            return

        if parsed.path == "/api/admin/keys/generate":
            if not self._check_admin():
                return
            try:
                keys = generate_keys(
                    plan=str(data.get("plan") or "rent_30d"),
                    count=int(data.get("count") or 1),
                    note=str(data.get("note") or ""),
                )
                self._send_json({"ok": True, "keys": keys})
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)}, status=400)
            return

        if parsed.path == "/api/admin/keys/extend":
            if not self._check_admin():
                return
            try:
                res = extend_license_key(
                    raw_key=str(data.get("license_key") or data.get("key") or ""),
                    add_days=int(data.get("add_days") or 30),
                    make_lifetime=bool(data.get("make_lifetime", False)),
                )
                self._send_json(res)
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)}, status=400)
            return

        if parsed.path == "/api/admin/keys/update":
            if not self._check_admin():
                return
            try:
                res = update_license_key(
                    raw_key=str(data.get("license_key") or data.get("key") or ""),
                    note=data.get("note") if "note" in data else None,
                    status=data.get("status") if "status" in data else None,
                    unbind_device=bool(data.get("unbind_device", False)),
                )
                self._send_json(res)
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)}, status=400)
            return

        if parsed.path == "/api/admin/keys/delete":
            if not self._check_admin():
                return
            try:
                res = delete_license_key(str(data.get("license_key") or data.get("key") or ""))
                self._send_json(res)
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)}, status=400)
            return

        if parsed.path == "/api/admin/orders/confirm":
            if not self._check_admin():
                return
            try:
                self._send_json(confirm_payment_order(str(data.get("order_id") or ""), bank_cfg=cfg))
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)}, status=400)
            return

        self.send_error(HTTPStatus.NOT_FOUND)


def main() -> None:
    init_licensing_db()
    host = os.environ.get("HOST", "0.0.0.0")
    port = int(os.environ.get("PORT", "8787"))
    srv = ThreadingHTTPServer((host, port), LicenseServerHandler)
    print(f"License & Billing Server running at http://{host}:{port}/admin")
    srv.serve_forever()


if __name__ == "__main__":
    main()
