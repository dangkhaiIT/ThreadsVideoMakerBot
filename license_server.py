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
    delete_payment_order,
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
      --bg: #f4f6fb;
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
    }
    .header {
      position: sticky; top: 0; z-index: 30;
      background: rgba(255,255,255,0.92); backdrop-filter: blur(10px);
      border-bottom: 1px solid var(--border);
      padding: 12px 24px;
      display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 12px;
    }
    .brand { display: flex; align-items: center; gap: 11px; }
    .brand-icon {
      width: 36px; height: 36px; border-radius: 10px;
      background: linear-gradient(135deg, #2563eb, #7c3aed);
      display: flex; align-items: center; justify-content: center;
      font-weight: 800; color: #fff; font-size: 14px;
      box-shadow: 0 4px 10px rgba(37,99,235,0.22);
    }
    .nav-tabs { display: flex; gap: 6px; flex-wrap: wrap; }
    .nav-tab {
      padding: 8px 14px; border-radius: 10px; border: 1px solid transparent;
      background: transparent; color: var(--muted); font-weight: 600; font-size: 13px; cursor: pointer;
    }
    .nav-tab:hover { background: var(--panel-2); color: var(--text); }
    .nav-tab.active { background: #eff6ff; color: var(--accent); border-color: #bfdbfe; }

    .auth-bar { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }
    .db-pill {
      font-size: 11.5px; font-weight: 700; padding: 5px 10px; border-radius: 999px;
      background: #ecfdf5; color: #15803d; border: 1px solid #bbf7d0;
    }
    .wrap { max-width: 1280px; margin: 0 auto; padding: 20px 22px 48px; }
    .input, select {
      padding: 9px 12px; border: 1px solid var(--border); border-radius: 10px;
      background: var(--panel); color: var(--text); font-size: 13px; outline: none;
    }
    .input:focus, select:focus { border-color: var(--accent); box-shadow: 0 0 0 3px rgba(37,99,235,0.1); }
    .btn {
      padding: 8px 13px; border-radius: 9px; border: 1px solid var(--border);
      background: var(--panel); color: var(--text); font-weight: 600; cursor: pointer; font-size: 12.5px;
      white-space: nowrap; transition: 0.12s;
    }
    .btn:hover { background: var(--panel-2); }
    .btn-primary { background: var(--primary); color: #fff; border-color: var(--primary); }
    .btn-primary:hover { opacity: 0.92; background: var(--primary); }
    .btn-accent { background: var(--accent); color: #fff; border-color: var(--accent); }
    .btn-accent:hover { opacity: 0.92; background: var(--accent); }
    .btn-green { background: var(--green); color: #fff; border-color: var(--green); }
    .btn-green:hover { opacity: 0.92; background: var(--green); }
    .btn-red { background: #fff1f2; color: var(--red); border-color: #fecdd3; }
    .btn-red:hover { background: var(--red); color: #fff; border-color: var(--red); }

    .kpi-grid {
      display: grid; grid-template-columns: repeat(auto-fit, minmax(210px, 1fr)); gap: 14px; margin-bottom: 18px;
    }
    .kpi-card {
      background: var(--panel); border: 1px solid var(--border); border-radius: 14px; padding: 16px 18px;
      box-shadow: 0 1px 3px rgba(15,23,42,0.04);
    }
    .kpi-label { font-size: 12px; color: var(--muted); font-weight: 600; margin-bottom: 6px; }
    .kpi-val { font-size: 25px; font-weight: 800; letter-spacing: -0.5px; }

    .card {
      background: var(--panel); border: 1px solid var(--border); border-radius: 16px; padding: 18px 20px;
      box-shadow: 0 1px 3px rgba(15,23,42,0.04); margin-bottom: 18px;
    }
    .card-head { display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 10px; margin-bottom: 14px; }
    .card-head h3 { margin: 0; font-size: 15.5px; font-weight: 700; }
    .seg { display: inline-flex; gap: 4px; background: var(--panel-2); padding: 4px; border-radius: 10px; border: 1px solid var(--border); }
    .seg button {
      border: none; background: transparent; padding: 6px 11px; border-radius: 7px;
      font-size: 12px; font-weight: 600; color: var(--muted); cursor: pointer;
    }
    .seg button.active { background: #fff; color: var(--text); box-shadow: 0 1px 2px rgba(0,0,0,0.08); }

    table { width: 100%; border-collapse: collapse; font-size: 13px; }
    th, td { text-align: left; padding: 11px 10px; border-bottom: 1px solid var(--border); vertical-align: middle; }
    th { color: var(--muted); font-weight: 600; font-size: 11.5px; text-transform: uppercase; letter-spacing: 0.4px; background: var(--panel-2); }
    tr:hover td { background: #f8fafc; }
    code.key {
      background: #f1f5f9; border: 1px solid #cbd5e1; padding: 4px 8px; border-radius: 7px;
      font-family: ui-monospace, SFMono-Regular, monospace; font-weight: 700; font-size: 12px; cursor: pointer;
      display: inline-block;
    }
    code.key:hover { border-color: var(--accent); color: var(--accent); }
    .pill { display: inline-block; padding: 3px 10px; border-radius: 999px; font-size: 11.5px; font-weight: 700; }
    .pill.active, .pill.paid { background: #dcfce7; color: #15803d; }
    .pill.unused { background: #dbeafe; color: #1d4ed8; }
    .pill.pending { background: #fef3c7; color: #b45309; }
    .pill.revoked, .pill.expired { background: #fee2e2; color: #b91c1c; }
    .actions-row { display: flex; gap: 6px; flex-wrap: wrap; }

    /* Modal & Toast */
    .modal-backdrop {
      position: fixed; inset: 0; background: rgba(15,23,42,0.52); backdrop-filter: blur(3px);
      display: none; align-items: center; justify-content: center; padding: 18px; z-index: 60;
    }
    .modal-backdrop.open { display: flex; }
    .modal {
      width: 100%; max-width: 540px; background: #fff; border-radius: 16px;
      border: 1px solid var(--border); box-shadow: 0 24px 60px rgba(15,23,42,0.22);
      overflow: hidden;
    }
    .modal-head {
      padding: 15px 18px; border-bottom: 1px solid var(--border);
      display: flex; justify-content: space-between; align-items: center;
    }
    .modal-head h3 { margin: 0; font-size: 16px; }
    .modal-body { padding: 18px; font-size: 13.5px; line-height: 1.6; }
    .modal-foot {
      padding: 12px 18px; border-top: 1px solid var(--border); background: var(--panel-2);
      display: flex; justify-content: flex-end; gap: 8px; flex-wrap: wrap;
    }
    .kv-grid { display: grid; grid-template-columns: 140px 1fr; gap: 8px 12px; align-items: center; }
    .kv-k { color: var(--muted); font-size: 12.5px; font-weight: 600; }
    .kv-v { font-weight: 600; word-break: break-all; }
    .toast {
      position: fixed; right: 18px; bottom: 18px; z-index: 80;
      background: #0f172a; color: #fff; padding: 10px 15px; border-radius: 10px;
      font-size: 13px; font-weight: 600; box-shadow: 0 10px 25px rgba(0,0,0,0.2);
      display: none;
    }
  </style>
</head>
<body>
  <header class="header">
    <div class="brand">
      <div class="brand-icon">TV</div>
      <div>
        <div style="font-weight:800;font-size:15px;">Threads Video — Admin</div>
        <div style="font-size:11.5px;color:var(--muted);">Quản lý Doanh thu, Đơn hàng &amp; License Key</div>
      </div>
    </div>
    <nav class="nav-tabs">
      <button class="nav-tab active" onclick="scrollToSec('sec-create', this)">🎁 Tạo Key</button>
      <button class="nav-tab" onclick="scrollToSec('sec-orders', this)">💳 Đơn hàng</button>
      <button class="nav-tab" onclick="scrollToSec('sec-keys', this)">🔑 Kho Key</button>
    </nav>
    <div class="auth-bar">
      <span class="db-pill" id="dbTypeTag">DB: ...</span>
      <button class="btn" id="liveSyncBtn" onclick="toggleLiveSync()" title="Tự động cập nhật đơn mới không cần F5">🟢 Live (8s)</button>
      <input id="sec" type="password" class="input" placeholder="ADMIN_SECRET" style="width:165px;" />
      <button class="btn btn-primary" onclick="loadAll(false)">🔄 Làm mới</button>
    </div>
  </header>

  <main class="wrap">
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
        <div class="kpi-label">⏳ Đơn chờ xác nhận</div>
        <div class="kpi-val" id="kpiPending" style="color:var(--amber);">0</div>
      </div>
    </div>

    <div class="card" id="sec-create">
      <div class="card-head">
        <h3>➕ Tạo License Key mới (hoặc Key Tặng 7 ngày cho ae test)</h3>
        <button class="btn" style="border-color:#7c3aed;color:#7c3aed;background:#f5f3ff;" onclick="quickGen7d()">🎁 Tạo nhanh 5 Key 7 ngày</button>
      </div>
      <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center;">
        <select id="plan">
          <option value="gift_7d" selected>🎁 Key Tặng 7 ngày (Phát Free ae test)</option>
          <option value="trial_3d">Key 3 ngày (Free)</option>
          <option value="rent_30d">Key 30 ngày (49.000đ)</option>
          <option value="lifetime">Key Vĩnh viễn (499.000đ)</option>
        </select>
        <input id="count" type="number" class="input" min="1" max="50" value="1" style="width:80px;" title="Số lượng key" />
        <input id="note" class="input" placeholder="Ghi chú (vd: Tặng ae test nhóm, hoặc Tên / Zalo khách)" style="flex:1;min-width:220px;" />
        <button class="btn btn-accent" onclick="genKeys()">+ Tạo Key ngay</button>
      </div>
      <div id="newKeys" style="margin-top:12px;font-size:13px;display:flex;gap:8px;flex-wrap:wrap;align-items:center;"></div>
    </div>

    <div class="card" id="sec-orders">
      <div class="card-head">
        <h3>💳 Đơn hàng chuyển khoản gần đây</h3>
        <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center;">
          <div class="seg" id="ordFilterSeg">
            <button class="active" onclick="setOrderFilter('all', this)">Tất cả</button>
            <button onclick="setOrderFilter('pending', this)">Chờ duyệt</button>
            <button onclick="setOrderFilter('paid', this)">Đã duyệt</button>
          </div>
          <input id="searchOrd" class="input" placeholder="Tìm mã CK / Tên / SĐT..." style="width:200px;" oninput="renderOrdersTable()" />
          <button class="btn btn-red" onclick="deletePendingOrders()">🧹 Xoá đơn Chờ TT</button>
        </div>
      </div>
      <div style="overflow-x:auto;">
        <table>
          <thead><tr><th>Mã CK / Đơn</th><th>Người mua</th><th>Gói &amp; Tiền</th><th>Trạng thái</th><th>Key tự cấp</th><th>Thời gian</th><th>Thao tác</th></tr></thead>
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
          <thead><tr><th>Key (Bấm để Copy)</th><th>Gói</th><th>Trạng thái</th><th>User / Mã máy</th><th>Hết hạn</th><th>Ghi chú</th><th>Thao tác</th></tr></thead>
          <tbody id="keysBody"></tbody>
        </table>
      </div>
    </div>
  </main>

  <!-- Modal Chi tiết Đơn hàng -->
  <div id="orderModal" class="modal-backdrop" onclick="if(event.target===this) closeModal('orderModal')">
    <div class="modal">
      <div class="modal-head">
        <h3 id="omTitle">Chi tiết đơn hàng</h3>
        <button class="btn" onclick="closeModal('orderModal')">✕</button>
      </div>
      <div class="modal-body" id="omBody"></div>
      <div class="modal-foot" id="omFoot"></div>
    </div>
  </div>

  <!-- Modal Sửa Key -->
  <div id="keyModal" class="modal-backdrop" onclick="if(event.target===this) closeModal('keyModal')">
    <div class="modal">
      <div class="modal-head">
        <h3 id="kmTitle">Quản lý Key</h3>
        <button class="btn" onclick="closeModal('keyModal')">✕</button>
      </div>
      <div class="modal-body">
        <div style="margin-bottom:12px;">Ghi chú khách hàng / nhóm test:</div>
        <input id="kmNote" class="input" style="width:100%;" placeholder="Nhập ghi chú..." />
        <div style="margin-top:14px;display:flex;gap:8px;flex-wrap:wrap;" id="kmQuickActions"></div>
      </div>
      <div class="modal-foot">
        <button class="btn" onclick="closeModal('keyModal')">Đóng</button>
        <button class="btn btn-accent" onclick="saveKeyNote()">💾 Lưu ghi chú</button>
      </div>
    </div>
  </div>

  <div id="toast" class="toast"></div>

  <script>
    let _allKeys = [];
    let _allOrders = [];
    let _ordFilter = 'all';
    let _editingKey = '';

    function showToast(msg) {
      const t = document.getElementById('toast');
      t.textContent = msg;
      t.style.display = 'block';
      clearTimeout(window._toastTimer);
      window._toastTimer = setTimeout(() => { t.style.display = 'none'; }, 2600);
    }
    function openModal(id) { document.getElementById(id).classList.add('open'); }
    function closeModal(id) { document.getElementById(id).classList.remove('open'); }
    function scrollToSec(id, btn) {
      document.querySelectorAll('.nav-tab').forEach(b => b.classList.remove('active'));
      if (btn) btn.classList.add('active');
      const el = document.getElementById(id);
      if (el) el.scrollIntoView({ behavior: 'smooth', block: 'start' });
    }
    function hdrs() {
      const s = document.getElementById('sec').value.trim();
      if (s) localStorage.setItem('tvm_admin_sec', s);
      return s ? { 'X-Admin-Secret': s, 'Content-Type': 'application/json' } : { 'Content-Type': 'application/json' };
    }
    function copyText(txt) {
      navigator.clipboard.writeText(txt).then(() => showToast('📋 Đã copy: ' + txt)).catch(() => {});
    }
    function setOrderFilter(val, btn) {
      _ordFilter = val;
      document.querySelectorAll('#ordFilterSeg button').forEach(b => b.classList.remove('active'));
      if (btn) btn.classList.add('active');
      renderOrdersTable();
    }

    let _liveSync = true;
    let _lastOrderCount = null;

    function toggleLiveSync() {
      _liveSync = !_liveSync;
      const b = document.getElementById('liveSyncBtn');
      if (b) b.textContent = _liveSync ? '🟢 Live (8s)' : '⏸️ Tắt Live';
    }

    async function loadAll(silent = false) {
      try {
        const hRes = await fetch('/health').then(r => r.json()).catch(() => ({}));
        if (hRes.db_backend) document.getElementById('dbTypeTag').textContent = 'DB: ' + hRes.db_backend.toUpperCase();
      } catch {}

      const res = await fetch('/api/admin/keys', { headers: hdrs() });
      const data = await res.json();
      if (!res.ok) {
        if (!silent) showToast('❌ ' + (data.error || 'Sai ADMIN_SECRET'));
        return;
      }

      const newOrders = data.orders || [];
      if (_lastOrderCount !== null && newOrders.length > _lastOrderCount) {
        showToast('🔔 Có ' + (newOrders.length - _lastOrderCount) + ' đơn hàng mới!');
      }
      _lastOrderCount = newOrders.length;
      _allOrders = newOrders;
      _allKeys = data.keys || [];

      const rev = _allOrders.filter(o => o.status === 'paid').reduce((s, o) => s + Number(o.amount_vnd || 0), 0);
      document.getElementById('kpiRev').textContent = rev.toLocaleString('vi-VN') + 'đ';
      document.getElementById('kpiActive').textContent = _allKeys.filter(k => k.status === 'active').length;
      document.getElementById('kpiUnused').textContent = _allKeys.filter(k => k.status === 'unused').length;
      document.getElementById('kpiPending').textContent = _allOrders.filter(o => o.status !== 'paid').length;

      renderOrdersTable();
      renderKeysTable();
    }

    function renderOrdersTable() {
      const q = (document.getElementById('searchOrd')?.value || '').trim().toLowerCase();
      const ob = document.getElementById('ordersBody');
      ob.innerHTML = '';
      _allOrders
        .filter(o => _ordFilter === 'all' || (o.status === 'paid' ? 'paid' : 'pending') === _ordFilter)
        .filter(o => !q || (o.payment_code + ' ' + o.order_id + ' ' + (o.buyer_name || '') + ' ' + (o.buyer_contact || '') + ' ' + (o.device_id || '')).toLowerCase().includes(q))
        .forEach(o => {
          const tr = document.createElement('tr');
          const buyerLine = (o.buyer_name || o.buyer_contact)
            ? `<b>${o.buyer_name || 'Khách'}</b><br/><span style="font-size:11.5px;color:var(--muted);">${o.buyer_contact || ''}</span>`
            : `<span style="font-size:11.5px;color:var(--muted);">${o.device_id}</span>`;
          const timeLine = o.paid_at_text
            ? `<div>TT: <b>${o.paid_at_text}</b></div><div style="font-size:11px;color:var(--muted);">Tạo: ${o.created_at_text || '-'}</div>`
            : `<div>${o.created_at_text || '-'}</div>`;
          tr.innerHTML = `<td><code class="key" onclick="copyText('${o.payment_code}')">${o.payment_code}</code><div style="font-size:11px;color:var(--muted);">${o.order_id}</div></td>
            <td>${buyerLine}</td>
            <td><div>${o.plan_name}</div><b>${Number(o.amount_vnd).toLocaleString('vi-VN')}đ</b></td>
            <td><span class="pill ${o.status === 'paid' ? 'paid' : 'pending'}">${o.status === 'paid' ? 'Đã TT' : 'Chờ TT'}</span></td>
            <td>${o.issued_key ? `<code class="key" onclick="copyText('${o.issued_key}')">${o.issued_key}</code>` : '-'}</td>
            <td>${timeLine}</td>
            <td><div class="actions-row"><button class="btn" onclick="showOrderDetail('${o.order_id}')">Chi tiết</button>${o.status !== 'paid' ? `<button class="btn btn-green" onclick="confirmOrd('${o.order_id}')">✓ Duyệt</button>` : ''}<button class="btn btn-red" onclick="deleteOrd('${o.order_id}')">Xoá</button></div></td>`;
          ob.appendChild(tr);
        });
    }

    function showOrderDetail(orderId) {
      const o = _allOrders.find(x => x.order_id === orderId);
      if (!o) return;
      document.getElementById('omTitle').textContent = 'Đơn hàng ' + o.payment_code;
      document.getElementById('omBody').innerHTML = `
        <div class="kv-grid">
          <div class="kv-k">Mã đơn</div><div class="kv-v">${o.order_id}</div>
          <div class="kv-k">Nội dung CK</div><div class="kv-v"><code class="key" onclick="copyText('${o.payment_code}')">${o.payment_code}</code></div>
          <div class="kv-k">Gói &amp; Số tiền</div><div class="kv-v">${o.plan_name} — <b style="color:var(--green);">${Number(o.amount_vnd).toLocaleString('vi-VN')}đ</b></div>
          <div class="kv-k">Trạng thái</div><div class="kv-v"><span class="pill ${o.status === 'paid' ? 'paid' : 'pending'}">${o.status === 'paid' ? 'Đã thanh toán' : 'Chờ thanh toán'}</span></div>
          <div class="kv-k">Người mua</div><div class="kv-v">${o.buyer_name || '<span style="color:var(--muted);">(Chưa nhập)</span>'}</div>
          <div class="kv-k">Zalo / SĐT</div><div class="kv-v">${o.buyer_contact || '<span style="color:var(--muted);">(Chưa nhập)</span>'}</div>
          <div class="kv-k">ID thiết bị</div><div class="kv-v"><code class="key" onclick="copyText('${o.device_id}')">${o.device_id}</code></div>
          <div class="kv-k">Thời gian tạo</div><div class="kv-v">${o.created_at_text || '-'}</div>
          <div class="kv-k">Thời gian TT</div><div class="kv-v">${o.paid_at_text || '-'}</div>
          <div class="kv-k">Mã GD (tx_ref)</div><div class="kv-v">${o.tx_ref || '-'}</div>
          <div class="kv-k">Key đã cấp</div><div class="kv-v">${o.issued_key ? `<code class="key" onclick="copyText('${o.issued_key}')">${o.issued_key}</code>` : '-'}</div>
        </div>`;
      document.getElementById('omFoot').innerHTML =
        (o.issued_key ? `<button class="btn" onclick="copyText('${o.issued_key}')">📋 Copy Key</button>` : '') +
        (o.status !== 'paid' ? `<button class="btn btn-green" onclick="confirmOrd('${o.order_id}', true)">✓ Duyệt &amp; Cấp Key ngay</button>` : '') +
        `<button class="btn btn-red" onclick="deleteOrd('${o.order_id}', true)">🗑️ Xoá đơn</button>` +
        `<button class="btn" onclick="closeModal('orderModal')">Đóng</button>`;
      openModal('orderModal');
    }

    function renderKeysTable() {
      const q = (document.getElementById('searchKey').value || '').trim().toLowerCase();
      const stFilter = document.getElementById('filterStatus').value;
      const kb = document.getElementById('keysBody');
      kb.innerHTML = '';
      _allKeys
        .map(k => {
          const ordMatch = _allOrders.find(o => o.issued_key === k.license_key && (o.buyer_name || o.buyer_contact))
            || (k.bound_device_id ? _allOrders.find(o => o.device_id === k.bound_device_id && (o.buyer_name || o.buyer_contact)) : null);
          const ownerTxt = ordMatch ? [ordMatch.buyer_name, ordMatch.buyer_contact].filter(Boolean).join(' · ') : '';
          return { ...k, _owner: ownerTxt };
        })
        .filter(k => stFilter === 'all' || k.status === stFilter)
        .filter(k => !q || (k.license_key + ' ' + (k.note || '') + ' ' + (k.bound_device_id || '') + ' ' + (k._owner || '')).toLowerCase().includes(q))
        .forEach(k => {
          const tr = document.createElement('tr');
          const extBtns = !k.is_lifetime
            ? `<button class="btn" onclick="extendKey('${k.license_key}', 7, false)">+7d</button><button class="btn" onclick="extendKey('${k.license_key}', 30, false)">+30d</button>`
            : `<span class="pill active">Trọn đời</span>`;
          const userCell = k._owner
            ? `<div><b>${k._owner}</b></div><div style="font-size:11.5px;color:var(--muted);">${k.bound_device_id || '-'}</div>`
            : `<span style="font-size:12px;color:var(--muted);">${k.bound_device_id || '-'}</span>`;
          tr.innerHTML = `<td><code class="key" onclick="copyText('${k.license_key}')">${k.license_key}</code></td>
            <td>${k.plan_name}</td>
            <td><span class="pill ${k.status}">${k.status}</span></td>
            <td>${userCell}</td>
            <td>${k.expires_at_text || '-'}</td>
            <td>${k.note || ''}</td>
            <td><div class="actions-row">${extBtns}<button class="btn" onclick="openKeyModal('${k.license_key}')">Quản lý</button><button class="btn btn-red" onclick="deleteKey('${k.license_key}')">Xoá</button></div></td>`;
          kb.appendChild(tr);
        });
    }

    function openKeyModal(key) {
      const k = _allKeys.find(x => x.license_key === key);
      if (!k) return;
      _editingKey = key;
      document.getElementById('kmTitle').textContent = 'Key: ' + key;
      document.getElementById('kmNote').value = k.note || '';
      const lockBtn = k.status === 'revoked'
        ? `<button class="btn btn-green" onclick="editKey('${key}', {status:'active'}, true)">🔓 Mở khoá Key</button>`
        : `<button class="btn btn-red" onclick="editKey('${key}', {status:'revoked'}, true)">🔒 Khoá Key</button>`;
      const unbindBtn = k.bound_device_id
        ? `<button class="btn" onclick="editKey('${key}', {unbind_device:true}, true)">📱 Gỡ máy (${k.bound_device_id})</button>`
        : '';
      const ltBtn = !k.is_lifetime
        ? `<button class="btn btn-green" onclick="extendKey('${key}', 0, true, true)">👑 Nâng Vĩnh viễn</button>`
        : '';
      document.getElementById('kmQuickActions').innerHTML = `${ltBtn}${unbindBtn}${lockBtn}`;
      openModal('keyModal');
    }
    function saveKeyNote() {
      if (!_editingKey) return;
      editKey(_editingKey, { note: document.getElementById('kmNote').value.trim() }, true);
    }

    async function quickGen7d() {
      document.getElementById('plan').value = 'gift_7d';
      document.getElementById('count').value = '5';
      if (!document.getElementById('note').value.trim()) document.getElementById('note').value = 'Key tặng 7 ngày ae test';
      await genKeys();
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
      if (!res.ok) return showToast('❌ ' + (data.error || 'Lỗi tạo key'));
      const created = (data.keys || []).map(k => k.license_key);
      const box = document.getElementById('newKeys');
      box.innerHTML = '<span>✅ Đã tạo (bấm để copy):</span>' +
        created.map(c => `<code class="key" onclick="copyText('${c}')">${c}</code>`).join('') +
        (created.length > 1 ? `<button class="btn" onclick='copyText(${JSON.stringify(created.join("\n"))})'>📋 Copy tất cả (${created.length})</button>` : '');
      showToast('✅ Đã tạo ' + created.length + ' Key mới!');
      loadAll();
    }
    async function confirmOrd(orderId, closeM = false) {
      const res = await fetch('/api/admin/orders/confirm', { method: 'POST', headers: hdrs(), body: JSON.stringify({ order_id: orderId }) });
      const data = await res.json();
      if (!res.ok) return showToast('❌ ' + (data.error || 'Lỗi xác nhận'));
      if (closeM) closeModal('orderModal');
      showToast('✅ Đã duyệt đơn & cấp Key!');
      loadAll();
    }
    async function deleteOrd(orderId, closeM = false) {
      if (!confirm('Xoá đơn hàng ' + orderId + '?')) return;
      const res = await fetch('/api/admin/orders/delete', { method: 'POST', headers: hdrs(), body: JSON.stringify({ order_id: orderId }) });
      const data = await res.json();
      if (!res.ok) return showToast('❌ ' + (data.error || 'Lỗi xoá đơn'));
      if (closeM) closeModal('orderModal');
      showToast('🗑️ Đã xoá đơn hàng!');
      loadAll();
    }
    async function deletePendingOrders() {
      if (!confirm('Xoá toàn bộ các đơn đang Chờ TT (đơn test)? Các đơn Đã TT sẽ được giữ lại.')) return;
      const res = await fetch('/api/admin/orders/delete', { method: 'POST', headers: hdrs(), body: JSON.stringify({ pending_only: true }) });
      const data = await res.json();
      if (!res.ok) return showToast('❌ ' + (data.error || 'Lỗi xoá đơn'));
      showToast('🧹 Đã dọn sạch các đơn Chờ TT!');
      loadAll();
    }
    async function extendKey(key, addDays, makeLifetime, closeM = false) {
      const res = await fetch('/api/admin/keys/extend', { method: 'POST', headers: hdrs(), body: JSON.stringify({ license_key: key, add_days: addDays, make_lifetime: makeLifetime }) });
      const data = await res.json();
      if (!res.ok) return showToast('❌ ' + (data.error || 'Lỗi gia hạn'));
      if (closeM) closeModal('keyModal');
      showToast('✅ Đã gia hạn Key!');
      loadAll();
    }
    async function editKey(key, fields, closeM = false) {
      const res = await fetch('/api/admin/keys/update', { method: 'POST', headers: hdrs(), body: JSON.stringify({ license_key: key, ...fields }) });
      const data = await res.json();
      if (!res.ok) return showToast('❌ ' + (data.error || 'Lỗi sửa key'));
      if (closeM) closeModal('keyModal');
      showToast('✅ Đã cập nhật Key!');
      loadAll();
    }
    async function deleteKey(key) {
      if (!confirm('Bạn chắc chắn muốn XOÁ vĩnh viễn Key ' + key + '?')) return;
      const res = await fetch('/api/admin/keys/delete', { method: 'POST', headers: hdrs(), body: JSON.stringify({ license_key: key }) });
      const data = await res.json();
      if (!res.ok) return showToast('❌ ' + (data.error || 'Lỗi xoá key'));
      showToast('🗑️ Đã xoá Key ' + key);
      loadAll();
    }

    (function init() {
      const saved = localStorage.getItem('tvm_admin_sec') || '';
      if (saved) document.getElementById('sec').value = saved;
      loadAll(false);
      setInterval(() => {
        if (!_liveSync || document.hidden) return;
        const modalOpen = document.querySelector('.modal-backdrop.open');
        if (modalOpen) return;
        loadAll(true);
      }, 8000);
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
        expected = (
            os.environ.get("ADMIN_SECRET") or _load_bank_cfg().get("admin_secret") or ""
        ).strip()
        if expected and (self.headers.get("X-Admin-Secret") or "").strip() != expected:
            self._send_json({"ok": False, "error": "Sai ADMIN_SECRET."}, status=403)
            return False
        return True

    def do_GET(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path == "/health":
            self._send_json(
                {
                    "ok": True,
                    "service": "threads-license-server",
                    "db_backend": get_db_backend_name(),
                }
            )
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
            self._send_json(
                {
                    "ok": True,
                    "keys": list_all_keys(limit=100),
                    "orders": list_recent_orders(limit=50, bank_cfg=_load_bank_cfg()),
                }
            )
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
                self._send_json(
                    activate_license_key(
                        str(data.get("device_id") or ""), str(data.get("key") or "")
                    )
                )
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
            wh_sec = str(
                os.environ.get("PAYMENT_WEBHOOK_SECRET") or cfg.get("payment_webhook_secret") or ""
            ).strip()
            if wh_sec:
                inc = (
                    (self.headers.get("Authorization") or self.headers.get("X-Webhook-Secret") or "")
                    .replace("Apikey ", "")
                    .replace("Bearer ", "")
                    .strip()
                )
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

        if parsed.path == "/api/admin/orders/delete":
            if not self._check_admin():
                return
            try:
                res = delete_payment_order(
                    order_id=str(data.get("order_id") or ""),
                    pending_only=bool(data.get("pending_only", False)),
                )
                self._send_json(res)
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
