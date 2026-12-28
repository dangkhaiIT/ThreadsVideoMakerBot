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
  <title>Threads Video — Admin Dashboard</title>
  <style>
    :root {
      --bg: #f1f5f9;
      --panel: #ffffff;
      --panel-2: #f8fafc;
      --border: #e2e8f0;
      --text: #0f172a;
      --muted: #64748b;
      --primary: #0f172a;
      --accent: #2563eb;
      --green: #16a34a;
      --amber: #d97706;
      --red: #dc2626;
    }
    * { box-sizing: border-box; }
    body {
      margin: 0;
      font-family: -apple-system, BlinkMacSystemFont, "Inter", "Segoe UI", sans-serif;
      background: var(--bg);
      color: var(--text);
      min-height: 100vh;
      display: flex;
    }
    .sidebar {
      width: 230px;
      background: #0f172a;
      color: #e2e8f0;
      padding: 20px 14px;
      display: flex;
      flex-direction: column;
      gap: 8px;
      flex-shrink: 0;
    }
    .brand {
      display: flex;
      align-items: center;
      gap: 10px;
      padding: 4px 8px 16px;
      border-bottom: 1px solid rgba(255,255,255,0.1);
      margin-bottom: 8px;
    }
    .brand-icon {
      width: 36px; height: 36px; border-radius: 10px;
      background: linear-gradient(135deg, #3b82f6, #8b5cf6);
      display: flex; align-items: center; justify-content: center;
      font-weight: 800; color: #fff; font-size: 14px;
    }
    .nav-item {
      padding: 10px 12px;
      border-radius: 10px;
      cursor: pointer;
      font-size: 13.5px;
      font-weight: 600;
      color: #94a3b8;
      display: flex;
      align-items: center;
      gap: 9px;
      border: none;
      background: transparent;
      text-align: left;
      width: 100%;
    }
    .nav-item:hover { background: rgba(255,255,255,0.06); color: #fff; }
    .nav-item.active { background: rgba(59,130,246,0.2); color: #fff; }
    .main { flex: 1; padding: 22px 26px; overflow-y: auto; min-width: 0; }
    .topbar {
      display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 12px;
      margin-bottom: 18px;
    }
    .topbar h1 { margin: 0; font-size: 20px; font-weight: 800; }
    .auth-bar { display: flex; gap: 8px; align-items: center; }
    .input, select {
      padding: 9px 12px; border: 1px solid var(--border); border-radius: 10px;
      background: var(--panel); color: var(--text); font-size: 13px; outline: none;
    }
    .input:focus, select:focus { border-color: var(--accent); }
    .btn {
      padding: 8px 13px; border-radius: 9px; border: 1px solid var(--border);
      background: var(--panel); color: var(--text); font-weight: 600; cursor: pointer; font-size: 12.5px;
      white-space: nowrap;
    }
    .btn:hover { background: var(--panel-2); }
    .btn-primary { background: var(--primary); color: #fff; border-color: var(--primary); }
    .btn-primary:hover { opacity: 0.9; background: var(--primary); }
    .btn-accent { background: var(--accent); color: #fff; border-color: var(--accent); }
    .btn-green { background: var(--green); color: #fff; border-color: var(--green); }
    .btn-red { background: var(--red); color: #fff; border-color: var(--red); }

    .kpi-grid {
      display: grid; grid-template-columns: repeat(auto-fit, minmax(195px, 1fr)); gap: 14px; margin-bottom: 18px;
    }
    .kpi-card {
      background: var(--panel); border: 1px solid var(--border); border-radius: 14px; padding: 16px;
      box-shadow: 0 1px 4px rgba(15,23,42,0.04);
    }
    .kpi-label { font-size: 12px; color: var(--muted); font-weight: 600; margin-bottom: 6px; }
    .kpi-val { font-size: 24px; font-weight: 800; }

    .card {
      background: var(--panel); border: 1px solid var(--border); border-radius: 14px; padding: 18px;
      box-shadow: 0 1px 4px rgba(15,23,42,0.04); margin-bottom: 18px;
    }
    .card-head { display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 10px; margin-bottom: 12px; }
    .card-head h3 { margin: 0; font-size: 15.5px; }

    table { width: 100%; border-collapse: collapse; font-size: 13px; }
    th, td { text-align: left; padding: 10px 10px; border-bottom: 1px solid var(--border); vertical-align: middle; }
    th { color: var(--muted); font-weight: 600; font-size: 12px; text-transform: uppercase; letter-spacing: 0.3px; }
    tr:hover td { background: var(--panel-2); }
    code.key {
      background: #f1f5f9; border: 1px solid #cbd5e1; padding: 4px 8px; border-radius: 7px;
      font-family: ui-monospace, SFMono-Regular, monospace; font-weight: 700; font-size: 12px; cursor: pointer;
    }
    .pill {
      display: inline-block; padding: 3px 9px; border-radius: 999px; font-size: 11.5px; font-weight: 700;
    }
    .pill.active, .pill.paid { background: #dcfce7; color: #15803d; }
    .pill.unused { background: #dbeafe; color: #1d4ed8; }
    .pill.pending { background: #fef3c7; color: #b45309; }
    .pill.revoked, .pill.expired { background: #fee2e2; color: #b91c1c; }
    .actions-row { display: flex; gap: 5px; flex-wrap: wrap; }
    @media (max-width: 860px) { .sidebar { display: none; } }
  </style>
</head>
<body>
  <aside class="sidebar">
    <div class="brand">
      <div class="brand-icon">TV</div>
      <div>
        <div style="font-weight:800;font-size:14px;">Threads Video</div>
        <div style="font-size:11px;color:#94a3b8;">Admin Portal v1.0.0</div>
      </div>
    </div>
    <button class="nav-item active" onclick="scrollToSec('sec-kpi', this)">📊 Tổng quan Doanh thu</button>
    <button class="nav-item" onclick="scrollToSec('sec-create', this)">➕ Tạo Key mới</button>
    <button class="nav-item" onclick="scrollToSec('sec-orders', this)">💳 Đơn hàng chuyển khoản</button>
    <button class="nav-item" onclick="scrollToSec('sec-keys', this)">🔑 Danh sách Key</button>
    <div style="flex:1;"></div>
    <div style="font-size:11.5px;color:#64748b;padding:8px;">Backend: <b id="dbTypeTag" style="color:#93c5fd;">...</b></div>
  </aside>

  <main class="main">
    <div class="topbar" id="sec-kpi">
      <div>
        <h1>Quản trị Kinh doanh &amp; License Key</h1>
        <div style="font-size:12.5px;color:var(--muted);">Theo dõi doanh thu, duyệt đơn tự động và quản lý bản quyền khách hàng</div>
      </div>
      <div class="auth-bar">
        <input id="sec" type="password" class="input" placeholder="ADMIN_SECRET (nếu có)" style="width:200px;" />
        <button class="btn btn-primary" onclick="loadAll()">🔄 Tải dữ liệu</button>
      </div>
    </div>

    <div class="kpi-grid">
      <div class="kpi-card">
        <div class="kpi-label">💰 Doanh thu đã thu</div>
        <div class="kpi-val" id="kpiRev" style="color:var(--green);">0đ</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">✅ Key đang hoạt động</div>
        <div class="kpi-val" id="kpiActive">0</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">🎟️ Key chưa sử dụng</div>
        <div class="kpi-val" id="kpiUnused" style="color:var(--accent);">0</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">⏳ Đơn chờ chuyển khoản</div>
        <div class="kpi-val" id="kpiPending" style="color:var(--amber);">0</div>
      </div>
    </div>

    <div class="card" id="sec-create">
      <div class="card-head">
        <h3>➕ Tạo License Key mới</h3>
      </div>
      <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center;">
        <select id="plan">
          <option value="trial_3d">Key 3 ngày (Free)</option>
          <option value="rent_30d" selected>Key 30 ngày (49.000đ)</option>
          <option value="lifetime">Key Vĩnh viễn (499.000đ)</option>
        </select>
        <input id="count" type="number" class="input" min="1" max="50" value="1" style="width:80px;" title="Số lượng key" />
        <input id="note" class="input" placeholder="Ghi chú khách hàng (Tên / Zalo / SĐT)" style="flex:1;min-width:220px;" />
        <button class="btn btn-accent" onclick="genKeys()">+ Tạo Key ngay</button>
      </div>
      <div id="newKeys" style="margin-top:10px;font-size:13px;"></div>
    </div>

    <div class="card" id="sec-orders">
      <div class="card-head">
        <h3>💳 Đơn hàng chuyển khoản gần đây</h3>
        <span style="font-size:12px;color:var(--muted);">Tự động khớp Webhook SePay/Casso hoặc bấm xác nhận tay</span>
      </div>
      <div style="overflow-x:auto;">
        <table>
          <thead><tr><th>Mã CK / Đơn</th><th>Người mua</th><th>Gói &amp; Tiền</th><th>Trạng thái</th><th>Key tự cấp</th><th>Thời gian mua</th><th>Thao tác</th></tr></thead>
          <tbody id="ordersBody"></tbody>
        </table>
      </div>
    </div>

    <div class="card" id="sec-keys">
      <div class="card-head">
        <h3>🔑 Danh sách Key trong Database</h3>
        <div style="display:flex;gap:8px;flex-wrap:wrap;">
          <input id="searchKey" class="input" placeholder="Tìm Key / Ghi chú / Mã máy..." style="width:220px;" oninput="renderKeysTable()" />
          <select id="filterStatus" onchange="renderKeysTable()">
            <option value="all">Tất cả trạng thái</option>
            <option value="active">Đang hoạt động</option>
            <option value="unused">Chưa dùng</option>
            <option value="expired">Hết hạn</option>
            <option value="revoked">Đã khoá</option>
          </select>
        </div>
      </div>
      <div style="overflow-x:auto;">
        <table>
          <thead><tr><th>Key (Bấm để Copy)</th><th>Gói</th><th>Trạng thái</th><th>Mã máy</th><th>Hết hạn</th><th>Ghi chú</th><th>Thao tác</th></tr></thead>
          <tbody id="keysBody"></tbody>
        </table>
      </div>
    </div>
  </main>

  <script>
    let _allKeys = [];
    function scrollToSec(id, btn) {
      document.querySelectorAll('.nav-item').forEach(b => b.classList.remove('active'));
      if (btn) btn.classList.add('active');
      const el = document.getElementById(id);
      if (el) el.scrollIntoView({ behavior: 'smooth' });
    }
    function hdrs() {
      const s = document.getElementById('sec').value.trim();
      if (s) localStorage.setItem('tvm_admin_sec', s);
      return s ? { 'X-Admin-Secret': s, 'Content-Type': 'application/json' } : { 'Content-Type': 'application/json' };
    }
    function copyText(txt) {
      navigator.clipboard.writeText(txt).then(() => {
        const el = document.getElementById('newKeys');
        el.innerHTML = '📋 Đã copy: <code class="key">' + txt + '</code>';
      }).catch(() => {});
    }
    async function loadAll() {
      try {
        const hRes = await fetch('/health').then(r => r.json()).catch(() => ({}));
        if (hRes.db_backend) document.getElementById('dbTypeTag').textContent = hRes.db_backend.toUpperCase();
      } catch {}

      const res = await fetch('/api/admin/keys', { headers: hdrs() });
      const data = await res.json();
      if (!res.ok) return alert(data.error || 'Sai ADMIN_SECRET');

      const orders = data.orders || [];
      _allKeys = data.keys || [];

      const rev = orders.filter(o => o.status === 'paid').reduce((s, o) => s + Number(o.amount_vnd || 0), 0);
      document.getElementById('kpiRev').textContent = rev.toLocaleString('vi-VN') + 'đ';
      document.getElementById('kpiActive').textContent = _allKeys.filter(k => k.status === 'active').length;
      document.getElementById('kpiUnused').textContent = _allKeys.filter(k => k.status === 'unused').length;
      document.getElementById('kpiPending').textContent = orders.filter(o => o.status !== 'paid').length;

      const ob = document.getElementById('ordersBody');
      ob.innerHTML = '';
      window._allOrders = orders;
      orders.forEach((o, idx) => {
        const tr = document.createElement('tr');
        const buyerLine = (o.buyer_name || o.buyer_contact)
          ? `<b>${o.buyer_name || 'Khách'}</b><br/><span style="font-size:11.5px;color:var(--muted);">${o.buyer_contact || ''}</span>`
          : `<span style="font-size:11.5px;color:var(--muted);">${o.device_id}</span>`;
        const timeLine = o.paid_at_text
          ? `<div>TT: <b>${o.paid_at_text}</b></div><div style="font-size:11px;color:var(--muted);">Tạo: ${o.created_at_text || '-'}</div>`
          : `<div>Tạo: ${o.created_at_text || '-'}</div>`;
        tr.innerHTML = `<td><code class="key" onclick="copyText('${o.payment_code}')">${o.payment_code}</code><div style="font-size:11px;color:var(--muted);">${o.order_id}</div></td>
          <td>${buyerLine}</td>
          <td><div>${o.plan_name}</div><b>${Number(o.amount_vnd).toLocaleString('vi-VN')}đ</b></td>
          <td><span class="pill ${o.status === 'paid' ? 'paid' : 'pending'}">${o.status === 'paid' ? 'Đã TT' : 'Chờ TT'}</span></td>
          <td>${o.issued_key ? `<code class="key" onclick="copyText('${o.issued_key}')">${o.issued_key}</code>` : '-'}</td>
          <td>${timeLine}</td>
          <td><div class="actions-row"><button class="btn" onclick="showOrderDetail(${idx})">Chi tiết</button>${o.status !== 'paid' ? `<button class="btn btn-green" onclick="confirmOrd('${o.order_id}')">✓ Duyệt</button>` : ''}</div></td>`;
        ob.appendChild(tr);
      });
      renderKeysTable();
    }

    function showOrderDetail(idx) {
      const o = (window._allOrders || [])[idx];
      if (!o) return;
      alert(
        'CHI TIẾT ĐƠN HÀNG ' + o.payment_code + '\n' +
        '• Mã đơn: ' + o.order_id + '\n' +
        '• Gói: ' + o.plan_name + ' (' + Number(o.amount_vnd).toLocaleString('vi-VN') + 'đ)\n' +
        '• Trạng thái: ' + (o.status === 'paid' ? 'Đã thanh toán' : 'Chờ thanh toán') + '\n' +
        '• Người mua: ' + (o.buyer_name || '(Chưa nhập)') + '\n' +
        '• Zalo/SĐT/Email: ' + (o.buyer_contact || '(Chưa nhập)') + '\n' +
        '• ID thiết bị: ' + o.device_id + '\n' +
        '• Thời gian tạo đơn: ' + (o.created_at_text || '-') + '\n' +
        '• Thời gian thanh toán: ' + (o.paid_at_text || '-') + '\n' +
        '• Mã giao dịch (tx_ref): ' + (o.tx_ref || '-') + '\n' +
        '• Thông tin CK từ ngân hàng: ' + (o.payer_info || '-') + '\n' +
        '• Key đã cấp: ' + (o.issued_key || '-')
      );
    }
    function renderKeysTable() {
      const q = (document.getElementById('searchKey').value || '').trim().toLowerCase();
      const stFilter = document.getElementById('filterStatus').value;
      const kb = document.getElementById('keysBody');
      kb.innerHTML = '';
      _allKeys
        .filter(k => stFilter === 'all' || k.status === stFilter)
        .filter(k => !q || (k.license_key + ' ' + (k.note || '') + ' ' + (k.bound_device_id || '')).toLowerCase().includes(q))
        .forEach(k => {
          const tr = document.createElement('tr');
          const extBtns = !k.is_lifetime
            ? `<button class="btn" onclick="extendKey('${k.license_key}', 30, false)">+30 ngày</button><button class="btn btn-green" onclick="extendKey('${k.license_key}', 0, true)">Vĩnh viễn</button>`
            : `<span class="pill active">Trọn đời</span>`;
          const lockBtn = k.status === 'revoked'
            ? `<button class="btn" onclick="editKey('${k.license_key}', {status:'active'})">Mở khoá</button>`
            : `<button class="btn" onclick="editKey('${k.license_key}', {status:'revoked'})">Khoá</button>`;
          const unbindBtn = k.bound_device_id
            ? `<button class="btn" onclick="editKey('${k.license_key}', {unbind_device:true})">Gỡ máy</button>`
            : '';
          tr.innerHTML = `<td><code class="key" onclick="copyText('${k.license_key}')">${k.license_key}</code></td>
            <td>${k.plan_name}</td>
            <td><span class="pill ${k.status}">${k.status}</span></td>
            <td><span style="font-size:12px;color:var(--muted);">${k.bound_device_id || '-'}</span></td>
            <td>${k.expires_at_text || '-'}</td>
            <td>${k.note || ''}</td>
            <td><div class="actions-row">${extBtns}<button class="btn" onclick="promptEditNote('${k.license_key}', ${JSON.stringify(k.note || '')})">Sửa</button>${unbindBtn}${lockBtn}<button class="btn btn-red" onclick="deleteKey('${k.license_key}')">Xoá</button></div></td>`;
          kb.appendChild(tr);
        });
    }

    async function genKeys() {
      const res = await fetch('/api/admin/keys/generate', {
        method: 'POST', headers: hdrs(),
        body: JSON.stringify({
          plan: document.getElementById('plan').value,
          count: parseInt(document.getElementById('count').value || '1', 10),
          note: document.getElementById('note').value.trim(),
        }),
      });
      const data = await res.json();
      if (!res.ok) return alert(data.error || 'Lỗi tạo key');
      document.getElementById('newKeys').innerHTML = '✅ Key mới (bấm để copy): ' + (data.keys || []).map(k => `<code class="key" onclick="copyText('${k.license_key}')">${k.license_key}</code>`).join(' ');
      loadAll();
    }
    async function confirmOrd(orderId) {
      const res = await fetch('/api/admin/orders/confirm', { method: 'POST', headers: hdrs(), body: JSON.stringify({ order_id: orderId }) });
      const data = await res.json();
      if (!res.ok) return alert(data.error || 'Lỗi xác nhận');
      loadAll();
    }
    async function extendKey(key, addDays, makeLifetime) {
      const res = await fetch('/api/admin/keys/extend', { method: 'POST', headers: hdrs(), body: JSON.stringify({ license_key: key, add_days: addDays, make_lifetime: makeLifetime }) });
      const data = await res.json();
      if (!res.ok) return alert(data.error || 'Lỗi gia hạn key');
      loadAll();
    }
    async function editKey(key, fields) {
      const res = await fetch('/api/admin/keys/update', { method: 'POST', headers: hdrs(), body: JSON.stringify({ license_key: key, ...fields }) });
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
      const res = await fetch('/api/admin/keys/delete', { method: 'POST', headers: hdrs(), body: JSON.stringify({ license_key: key }) });
      const data = await res.json();
      if (!res.ok) return alert(data.error || 'Lỗi xoá key');
      loadAll();
    }

    (function init() {
      const saved = localStorage.getItem('tvm_admin_sec') || '';
      if (saved) document.getElementById('sec').value = saved;
      loadAll();
    })();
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
                self._send_json(
                    create_payment_order(
                        str(data.get("device_id") or ""),
                        str(data.get("plan") or ""),
                        bank_cfg=cfg,
                        buyer_name=str(data.get("buyer_name") or ""),
                        buyer_contact=str(data.get("buyer_contact") or ""),
                    )
                )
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
