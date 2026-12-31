from __future__ import annotations

from threads.app_update import APP_VERSION

WEBAPP_HTML = r"""<!DOCTYPE html>
<html lang="vi">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Threads Video v__APP_VERSION__ — Studio Tạo Video Tự Động</title>
  <style>
    :root {
      --bg: #f3f4f6;
      --panel: #ffffff;
      --panel-2: #f9fafb;
      --border: #e5e7eb;
      --text: #111827;
      --muted: #6b7280;
      --primary: #111827;
      --primary-text: #ffffff;
      --accent: #2563eb;
      --green: #16a34a;
      --amber: #d97706;
      --red: #dc2626;
      --shadow: 0 2px 10px rgba(17, 24, 39, 0.06);
      --radius: 14px;
    }
    body.dark {
      --bg: #0b0f17;
      --panel: #121826;
      --panel-2: #182032;
      --border: #253047;
      --text: #f3f4f6;
      --muted: #9ca3af;
      --primary: #f3f4f6;
      --primary-text: #111827;
      --shadow: 0 2px 12px rgba(0, 0, 0, 0.35);
    }
    * { box-sizing: border-box; }
    body {
      margin: 0;
      font-family: -apple-system, BlinkMacSystemFont, "Inter", "Segoe UI", Roboto, sans-serif;
      background: var(--bg);
      color: var(--text);
      height: 100vh;
      overflow: hidden;
      display: flex;
      flex-direction: column;
    }
    .app-shell { display: flex; flex: 1; min-height: 0; }

    /* Sidebar */
    .sidebar {
      width: 82px;
      background: var(--panel);
      border-right: 1px solid var(--border);
      display: flex;
      flex-direction: column;
      align-items: center;
      padding: 12px 6px;
      gap: 6px;
      flex-shrink: 0;
      overflow-y: auto;
    }
    .brand-logo {
      width: 42px;
      height: 42px;
      border-radius: 12px;
      background: linear-gradient(135deg, #0f172a, #2563eb);
      color: #fff;
      display: flex;
      align-items: center;
      justify-content: center;
      font-weight: 800;
      font-size: 16px;
      margin-bottom: 6px;
      flex-shrink: 0;
    }
    .nav-btn {
      width: 68px;
      padding: 8px 4px;
      border: none;
      background: transparent;
      color: var(--muted);
      border-radius: 12px;
      cursor: pointer;
      display: flex;
      flex-direction: column;
      align-items: center;
      gap: 3px;
      font-size: 10.5px;
      font-weight: 600;
      transition: all 0.15s;
      text-align: center;
      line-height: 1.2;
    }
    .nav-btn:hover { background: var(--panel-2); color: var(--text); }
    .nav-btn.active { background: var(--panel-2); color: var(--text); box-shadow: inset 0 0 0 1px var(--border); }
    .nav-btn .ico { font-size: 17px; line-height: 1; }
    .sidebar-spacer { flex: 1; }
    .theme-dock {
      display: flex;
      flex-direction: column;
      gap: 4px;
      background: var(--panel-2);
      border: 1px solid var(--border);
      border-radius: 14px;
      padding: 4px;
      margin-top: 4px;
    }
    .theme-opt {
      width: 34px;
      height: 30px;
      border: none;
      background: transparent;
      border-radius: 10px;
      cursor: pointer;
      font-size: 14px;
      display: flex;
      align-items: center;
      justify-content: center;
      color: var(--muted);
    }
    .theme-opt.active {
      background: var(--panel);
      color: var(--text);
      box-shadow: 0 1px 4px rgba(0,0,0,0.12);
    }
    .app-version-tag {
      font-size: 11px;
      font-weight: 600;
      color: var(--muted);
      margin-top: 4px;
    }
    .license-pill {
      font-size: 10px;
      font-weight: 700;
      padding: 5px 6px;
      border-radius: 8px;
      text-align: center;
      width: 100%;
      cursor: pointer;
      border: 1px solid var(--border);
    }
    .license-pill.ok { background: rgba(22,163,74,0.12); color: var(--green); border-color: rgba(22,163,74,0.3); }
    .license-pill.warn { background: rgba(217,119,6,0.12); color: var(--amber); border-color: rgba(217,119,6,0.3); }
    .license-pill.bad { background: rgba(220,38,38,0.12); color: var(--red); border-color: rgba(220,38,38,0.3); }

    /* Main area */
    .main-area { flex: 1; display: flex; flex-direction: column; min-width: 0; min-height: 0; }
    .topbar {
      height: 46px;
      background: var(--panel);
      border-bottom: 1px solid var(--border);
      display: flex;
      align-items: center;
      justify-content: space-between;
      padding: 0 18px;
      flex-shrink: 0;
    }
    .topbar-left { display: flex; align-items: center; gap: 10px; font-weight: 700; font-size: 14px; }
    .topbar-right { display: flex; align-items: center; gap: 8px; font-size: 12px; color: var(--muted); }
    .badge {
      padding: 4px 10px;
      border-radius: 999px;
      font-size: 11.5px;
      font-weight: 600;
      border: 1px solid var(--border);
      background: var(--panel-2);
      color: var(--text);
    }
    .badge.green { background: rgba(22,163,74,0.12); color: var(--green); border-color: rgba(22,163,74,0.3); }
    .badge.red { background: rgba(220,38,38,0.12); color: var(--red); border-color: rgba(220,38,38,0.3); }

    .tab-view { display: none; flex: 1; min-height: 0; padding: 14px; overflow-y: auto; }
    .tab-view.active { display: flex; flex-direction: column; }

    /* 3-column Creator Grid */
    .creator-grid {
      display: grid;
      grid-template-columns: 1.25fr 0.95fr 0.95fr;
      gap: 14px;
      flex: 1;
      min-height: 0;
    }
    @media (max-width: 1040px) {
      .creator-grid { grid-template-columns: 1fr; }
    }
    .card-col {
      background: var(--panel);
      border: 1px solid var(--border);
      border-radius: var(--radius);
      box-shadow: var(--shadow);
      display: flex;
      flex-direction: column;
      min-height: 0;
      padding: 14px;
    }
    .col-header {
      display: flex;
      align-items: center;
      justify-content: space-between;
      margin-bottom: 10px;
      font-weight: 700;
      font-size: 15px;
    }
    .col-sub { font-size: 12px; color: var(--muted); font-weight: 500; }

    /* Controls */
    .url-bar { display: flex; gap: 6px; margin-bottom: 10px; }
    .input, select, textarea {
      width: 100%;
      padding: 8px 11px;
      border: 1px solid var(--border);
      border-radius: 10px;
      background: var(--panel-2);
      color: var(--text);
      font-size: 13px;
      outline: none;
      font-family: inherit;
    }
    .input:focus, select:focus, textarea:focus { border-color: var(--accent); }
    .btn {
      padding: 8px 12px;
      border-radius: 10px;
      border: 1px solid var(--border);
      background: var(--panel-2);
      color: var(--text);
      font-size: 12.5px;
      font-weight: 600;
      cursor: pointer;
      white-space: nowrap;
      transition: opacity 0.15s, transform 0.05s;
    }
    .btn:hover { opacity: 0.88; }
    .btn:active { transform: scale(0.98); }
    .btn:disabled { opacity: 0.45; cursor: not-allowed; }
    .btn-primary { background: var(--primary); color: var(--primary-text); border-color: var(--primary); }
    .btn-accent { background: var(--accent); color: #fff; border-color: var(--accent); }
    .btn-green { background: var(--green); color: #fff; border-color: var(--green); }
    .btn-danger { background: var(--red); color: #fff; border-color: var(--red); }

    .post-content { flex: 1; overflow-y: auto; display: flex; flex-direction: column; gap: 8px; padding-right: 4px; }
    .cmt-item {
      border: 1px solid var(--border);
      border-radius: 12px;
      padding: 10px 12px;
      display: flex;
      gap: 10px;
      cursor: pointer;
      background: var(--panel);
    }
    #postContainer .cmt-item { cursor:default }
    .cmt-avatar {
      width: 34px; height: 34px; border-radius: 999px; background: #e5e7eb;
      display: flex; align-items: center; justify-content: center;
      font-weight: 700; font-size: 13px; color: #374151; flex-shrink: 0;
    }
    .cmt-body { flex: 1; min-width: 0; }
    .cmt-meta { display: flex; align-items: center; justify-content: space-between; gap: 6px; font-size: 12px; margin-bottom: 4px; }
    .cmt-author { font-weight: 700; }
    .cmt-idx {
      width: 20px; height: 20px; border-radius: 999px; background: var(--primary); color: var(--primary-text);
      font-size: 11px; font-weight: 700; display: inline-flex; align-items: center; justify-content: center;
    }
    .cmt-text { font-size: 13px; line-height: 1.45; white-space: pre-wrap; word-break: break-word; }
    .cmt-stats { margin-top: 6px; font-size: 11.5px; color: var(--muted); display: flex; gap: 12px; }

    .settings-scroll { flex: 1; overflow-y: auto; display: flex; flex-direction: column; gap: 12px; padding-right: 4px; }
    .field-group label { display: block; font-size: 12px; font-weight: 600; color: var(--muted); margin-bottom: 5px; }
    .row-inline { display: flex; gap: 8px; align-items: center; }
    .seg-tabs {
      display: grid; grid-template-columns: repeat(3, 1fr);
      background: var(--panel-2); border: 1px solid var(--border); border-radius: 10px; padding: 3px; gap: 3px;
    }
    .seg-btn { border: none; background: transparent; color: var(--muted); font-size: 12px; font-weight: 600; padding: 6px 4px; border-radius: 8px; cursor: pointer; }
    .seg-btn.active { background: var(--panel); color: var(--text); box-shadow: 0 1px 3px rgba(0,0,0,0.08); }
    .toggle-row { display: flex; align-items: center; justify-content: space-between; padding: 3px 0; font-size: 13px; font-weight: 500; }
    .switch { position: relative; display: inline-block; width: 40px; height: 22px; flex-shrink: 0; }
    .switch input { opacity: 0; width: 0; height: 0; }
    .slider { position: absolute; cursor: pointer; inset: 0; background-color: #d1d5db; transition: .2s; border-radius: 999px; }
    .slider:before { position: absolute; content: ""; height: 16px; width: 16px; left: 3px; bottom: 3px; background-color: white; transition: .2s; border-radius: 50%; }
    input:checked + .slider { background-color: var(--primary); }
    body.dark input:checked + .slider { background-color: var(--accent); }
    input:checked + .slider:before { transform: translateX(18px); }

    /* Preview & Logs */
    .preview-stage { flex: 1; display: flex; flex-direction: column; align-items: center; justify-content: center; min-height: 0; gap: 10px; }
    .phone-frame {
      width: 100%; max-width: 255px; aspect-ratio: 9 / 16; border-radius: 18px; overflow: hidden;
      position: relative; background: linear-gradient(155deg, #0f172a 0%, #3b0764 55%, #1d4ed8 100%);
      box-shadow: 0 12px 30px rgba(0, 0, 0, 0.22); display: flex; flex-direction: column; padding: 16px 12px;
    }
    .phone-frame.centered { justify-content: center; }
    .phone-channel { text-align: center; font-size: 11px; font-weight: 700; color: rgba(255,255,255,0.6); margin-bottom: 8px; }
    .preview-card { background: #fff; color: #111827; border-radius: 14px; padding: 11px 12px; box-shadow: 0 8px 24px rgba(0,0,0,0.28); font-size: 11.5px; line-height: 1.42; }
    .preview-card.dark { background: #18181b; color: #f4f4f5; border: 1px solid #27272a; }
    .preview-card-head { display: flex; align-items: center; gap: 7px; margin-bottom: 5px; font-weight: 700; font-size: 11px; }
    .preview-video { width: 100%; height: 100%; object-fit: cover; position: absolute; inset: 0; background: #000; }
    .mini-log {
      width: 100%; max-height: 92px; overflow-y: auto; font-family: ui-monospace, monospace; font-size: 11px;
      background: var(--panel-2); border: 1px solid var(--border); border-radius: 10px; padding: 8px; color: var(--muted);
    }

    /* Bottom bar */
    .bottom-bar {
      height: 54px; background: var(--panel); border-top: 1px solid var(--border);
      display: flex; align-items: center; justify-content: space-between; padding: 0 18px; flex-shrink: 0; gap: 12px;
    }
    .bottom-status { font-size: 13px; color: var(--muted); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; flex: 1; min-width: 0; }
    .prog-wrap {
      display: none;
      align-items: center;
      gap: 8px;
      min-width: 210px;
    }
    .prog-wrap.active { display: flex; }
    .prog-track {
      width: 110px;
      height: 7px;
      border-radius: 999px;
      background: var(--border);
      overflow: hidden;
    }
    .prog-fill {
      height: 100%;
      width: 0%;
      background: linear-gradient(90deg, #2563eb, #16a34a);
      transition: width 0.35s ease;
    }
    .prog-txt { font-size: 12px; font-weight: 700; color: var(--text); white-space: nowrap; }
    .bottom-actions { display: flex; gap: 8px; align-items: center; }

    /* Shared Page Containers */
    .page-container { max-width: 1060px; width: 100%; margin: 0 auto; display: flex; flex-direction: column; gap: 14px; }
    .panel-box { background: var(--panel); border: 1px solid var(--border); border-radius: var(--radius); padding: 16px; box-shadow: var(--shadow); }
    .grid-2 { display: grid; grid-template-columns: 1fr 1fr; gap: 14px; }
    @media (max-width: 820px) { .grid-2 { grid-template-columns: 1fr; } }
    .plans-grid { display: grid; grid-template-columns: repeat(3, 1fr); gap: 14px; }
    @media (max-width: 820px) { .plans-grid { grid-template-columns: 1fr; } }
    .plan-card { border: 1px solid var(--border); border-radius: 14px; padding: 16px; background: var(--panel-2); display: flex; flex-direction: column; gap: 10px; }
    .plan-card.highlight { border: 2px solid var(--accent); background: var(--panel); }
    .plan-price { font-size: 24px; font-weight: 800; }
    .plan-desc { font-size: 12.5px; color: var(--muted); line-height: 1.45; flex: 1; }

    .video-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(300px, 1fr)); gap: 12px; }
    .vid-card { border: 1px solid var(--border); border-radius: 12px; padding: 12px; background: var(--panel-2); display: flex; flex-direction: column; gap: 8px; }
    .trend-card { border: 1px solid var(--border); border-radius: 12px; padding: 14px 16px; background: var(--panel-2); display: flex; flex-direction: column; gap: 10px; }
    .trend-score-pill { padding: 4px 10px; border-radius: 999px; background: rgba(37, 99, 235, 0.14); color: #3b82f6; border: 1px solid rgba(59, 130, 246, 0.35); font-size: 12px; font-weight: 700; white-space: nowrap; }
    .trend-reason { font-size: 12.5px; color: #10b981; font-weight: 600; line-height: 1.4; }
    .trend-tags { display: flex; gap: 6px; flex-wrap: wrap; align-items: center; font-size: 12px; }
    .trend-tag-cat { padding: 3px 9px; border-radius: 6px; background: rgba(59, 130, 246, 0.12); color: #3b82f6; font-weight: 600; }
    .trend-tag-fit { padding: 3px 9px; border-radius: 6px; background: rgba(245, 158, 11, 0.14); color: #d97706; font-weight: 600; }
    .trend-cmts { display: flex; flex-direction: column; gap: 6px; margin-top: 2px; }
    .trend-cmt { background: var(--panel); border: 1px solid var(--border); border-radius: 9px; padding: 8px 11px; font-size: 12.5px; line-height: 1.48; }
    .trend-cmt-author { color: #3b82f6; font-weight: 700; }
    .trend-chip { border: 1px solid var(--border); background: var(--panel-2); color: var(--text); border-radius: 999px; padding: 4px 11px; font-size: 12px; font-weight: 600; cursor: pointer; transition: 0.15s; }
    .trend-chip:hover { border-color: #3b82f6; color: #3b82f6; }
    .trend-meta-bar { font-size: 13px; color: var(--muted); margin: 4px 0 8px; line-height: 1.5; }
    code.key-code { background: var(--panel-2); padding: 3px 7px; border-radius: 6px; border: 1px solid var(--border); font-family: ui-monospace, monospace; font-weight: 700; }

    .toast-box {
      position: fixed;
      top: 16px;
      right: 16px;
      z-index: 2000;
      display: flex;
      flex-direction: column;
      gap: 8px;
      pointer-events: none;
    }
    .toast-item {
      background: #0f172a;
      color: #fff;
      padding: 10px 14px;
      border-radius: 10px;
      font-size: 13px;
      font-weight: 600;
      box-shadow: 0 10px 24px rgba(0,0,0,0.28);
      max-width: 380px;
      pointer-events: auto;
    }
    .toast-item.ok { background: #15803d; }
    .toast-item.err { background: #b91c1c; }
    /* Modal */
    .modal-backdrop { position: fixed; inset: 0; background: rgba(0,0,0,0.55); display: none; align-items: center; justify-content: center; z-index: 999; padding: 16px; }
    .modal-backdrop.open { display: flex; }
    .modal-box { background: var(--panel); color: var(--text); border: 1px solid var(--border); border-radius: 16px; max-width: 500px; width: 100%; padding: 20px; box-shadow: 0 20px 50px rgba(0,0,0,0.3); }
    details.adv-box { border: 1px dashed var(--border); border-radius: 10px; padding: 8px 10px; background: var(--panel-2); }
    details.adv-box summary { cursor: pointer; font-size: 12.5px; font-weight: 600; color: var(--muted); }
    /* Studio workspace */
    :root {
      --bg:#f4f5fa; --panel-2:#f7f8fc; --text:#202338; --muted:#626b82;
      --border:#e2e5ef; --shadow:0 3px 10px #23234706;
      --primary:#5946d6; --accent:#5946d6; --tint:#efedff;
    }
    body.dark {
      --primary:#7161e8; --primary-text:white; --accent:#b3a8ff; --tint:#302b53;
    }
    button,input,select,textarea { font-family:inherit; min-width:0 }
    .sidebar { overflow-y:auto; gap:4px; width:88px }
    .sidebar>* { flex-shrink:0 }
    .brand-logo, .studio-mark {
      background: url("/studio-logo.png") center / cover no-repeat;
      border-radius:50%;
    }
    .studio-mark {
      width:clamp(130px,22vh,210px); aspect-ratio:1; margin:0 auto 26px;
      box-shadow:0 12px 42px #644ff238, -10px -6px 32px #12c7ff20;
    }
    .nav-btn { padding:9px 0; gap:6px }
    .nav-btn svg { width:21px; height:21px; fill:none; stroke:currentColor; stroke-width:1.8; stroke-linejoin:round; stroke-linecap:round }
    .nav-btn.active,.seg-btn.active,.start-panel .btn { color:var(--accent); background:var(--tint); box-shadow:none; border-color:transparent }
    .app-version-tag,#sidebarLicensePill { display:none }
    .topbar { height:56px }
    .topbar-left { font-size:16px; letter-spacing:-.3px }
    .badge { letter-spacing:normal }
    .creator-grid { grid-template-columns:minmax(0,1.26fr) minmax(310px,1fr) minmax(255px,.92fr) }
    .card-col { min-width:0; padding:16px }
    .col-header { min-height:30px; margin-bottom:16px; font-size:16px; gap:6px; flex-wrap:wrap }
    .col-header>span:first-child { display:flex; gap:9px; align-items:center }
    .creator-grid { counter-reset:stage }
    .creator-grid .col-header>span:first-child:before {
      counter-increment:stage; content:counter(stage); width:24px; height:24px; display:grid; place-items:center;
      border-radius:8px; font-size:12px; color:var(--accent); background:var(--tint)
    }
    .url-bar { margin-bottom:16px }
    .url-bar>* { height:40px }
    .start-panel { text-align:center; margin:auto; padding:20px 0 12%; max-width:300px }
    .start-panel h2 { font-size:18px; margin:15px 0 8px; letter-spacing:-.35px }
    .start-panel p { color:var(--muted); font-size:14px; line-height:1.6; margin:0 auto 18px }
    .btn { border-radius:9px; min-width:max-content }
    .btn-primary:hover { opacity:1; filter:brightness(1.09) }
    #renderBtn { padding:11px 25px; box-shadow:0 3px 9px #5741cf30; font-size:14px }
    #bottomStatus:before { content:''; display:inline-block; background:var(--accent); border-radius:50%; width:7px; height:7px; margin-right:8px }
    .input,select,textarea { border-radius:9px; font-size:13px; min-height:36px }
    select { appearance:none; -webkit-appearance:none; padding-right:27px; text-overflow:ellipsis; cursor:pointer;
      background-image:linear-gradient(45deg,transparent 50%,var(--muted) 50%),linear-gradient(135deg,var(--muted) 50%, transparent 50%);
      background-position:right 15px center,right 10px center; background-size:5px 5px; background-repeat:no-repeat }
    :focus-visible,.switch input:focus-visible+.slider { outline:2px solid var(--accent); outline-offset:1px }
    .settings-scroll { gap:14px; padding:2px 5px 10px 2px }
    .settings-scroll>* { flex-shrink:0 }
    .studio-group { border-bottom:1px solid var(--border); padding-bottom:14px }
    .studio-group summary { list-style:none; cursor:pointer; font-size:14px; font-weight:650 }
    .studio-group summary::-webkit-details-marker { display:none }
    .studio-group summary:after { content:'+'; float:right; color:var(--accent); font-size:17px; line-height:1 }
    .studio-group[open] summary:after { content:'−' }
    .studio-fields { display:grid; grid-template-columns:minmax(0,1fr); gap:11px; padding-top:13px }
    .field-group label b { color:var(--accent); float:right }
    #hookHint { color:var(--muted); font-size:12px }
    input[type=range] { margin:4px 0; accent-color:var(--primary); cursor:pointer }
    .preview-stage { position:relative; background-color:var(--panel-2); background-image:radial-gradient(var(--border) .85px,transparent 1px); background-size:14px 14px; border-radius:12px; padding:14px 14px 56px; container-type:size }
    .phone-frame { flex:none; width:min(100%, 47cqh, 290px); max-width:none; padding:18px 10px;
      background:radial-gradient(ellipse at 100% 90%,#967afc,transparent 55%),radial-gradient(ellipse at 0 75%,#5541d7,transparent 60%),linear-gradient(145deg,#13122e,#362270 72%,#5041ba);
      box-shadow:0 10px 22px #25194633 }
    .preview-card { overflow:auto; overflow-wrap:anywhere }
    .mini-log { position:absolute; bottom:12px; width:calc(100% - 24px); max-height:13%; background:var(--panel); white-space:pre-wrap; overflow-wrap:anywhere }
    @media(max-height:790px) {
      .nav-btn { padding:6px 0; gap:4px }
      .sidebar { gap:2px }
      .card-col { padding:12px }
    }
    @media(max-width:1080px) {
      #deviceIdLabel { display:none }
      .creator-grid { grid-template-columns:minmax(0,1fr) minmax(300px,1fr); flex:none }
      .creator-grid .card-col:first-child { grid-column:1/-1; min-height:330px; max-height:55vh }
      .creator-grid .card-col:not(:first-child) { height:640px }
      .start-panel { padding:0 }
      .studio-mark { width:78px; margin-bottom:12px }
    }
    @media(max-width:760px) {
      .creator-grid { grid-template-columns:minmax(0,1fr); overflow-x:clip }
      .topbar-right,.topbar-left .badge,.bottom-status { display:none }
      .bottom-bar { overflow:auto }
      .bottom-actions { flex-wrap:wrap }
      .sidebar { width:70px }
      .tab-view { padding:7px }
      .url-bar { flex-wrap:wrap }
      .url-bar .input { flex:1 0 130px }
    }
  </style>
</head>
<body>
  <div class="app-shell">
    <!-- Sidebar -->
    <aside class="sidebar">
      <div class="brand-logo" role="img" aria-label="ToolMMO Studio"></div>
      <button class="nav-btn active" onclick="switchTab('creator', this)"><svg aria-hidden="true" viewBox="0 0 24 24"><path d="M3 5h13v14H3z M16 10l5-3v10l-5-3"/></svg><span>Tạo video</span></button>
      <button class="nav-btn" onclick="switchTab('trends', this)"><svg aria-hidden="true" viewBox="0 0 24 24"><path d="M2 18l8-8 4 4 8-9 M15 5h7v7"/></svg><span>Săn Trend</span></button>
      <button class="nav-btn" onclick="switchTab('story', this)"><svg aria-hidden="true" viewBox="0 0 24 24"><path d="M12 7Q8 4 2 5v14q6-1 10 2 4-3 10-2V5q-6-1-10 2v14"/></svg><span>Kể chuyện</span></button>
      <button class="nav-btn" onclick="switchTab('videos', this)"><svg aria-hidden="true" viewBox="0 0 24 24"><path d="M3 7h18v14H3z M6 3h12 M10 11l5 3-5 3z"/></svg><span>Kho Video</span></button>
      <button class="nav-btn" onclick="switchTab('voices', this)"><svg aria-hidden="true" viewBox="0 0 24 24"><path d="M9 5a3 3 0 0 1 6 0v6a3 3 0 0 1-6 0z M5 10a7 7 0 0 0 14 0 M12 17v5 M9 22h6"/></svg><span>Giọng đọc</span></button>
      <button class="nav-btn" onclick="switchTab('settings', this)"><svg aria-hidden="true" viewBox="0 0 24 24"><path d="M3 6h5m4 0h9M3 17h10m4 0h4M8 4h4v4H8zM13 15h4v4h-4z"/></svg><span>Cài đặt</span></button>
      <button class="nav-btn" onclick="switchTab('guide', this)"><svg aria-hidden="true" viewBox="0 0 24 24"><path d="M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0 M9 9a3 3 0 1 1 4 3l-1 1v1 M12 17h.01"/></svg><span>Hướng dẫn</span></button>
      <button class="nav-btn" onclick="switchTab('billing', this)"><svg aria-hidden="true" viewBox="0 0 24 24"><path d="M10 14a6.5 6.5 0 1 1 3 3l-2 2H8v3H2v-4z M16 8h.01"/></svg><span>Mua Key</span></button>

      <div class="sidebar-spacer"></div>
      <div id="sidebarLicensePill" class="license-pill warn" onclick="switchTab('billing')">Đang kiểm tra...</div>
      <div class="theme-dock" title="Chế độ giao diện">
        <button id="themeBtnLight" class="theme-opt active" onclick="setThemeMode('light')" title="Sáng">☀️</button>
        <button id="themeBtnDark" class="theme-opt" onclick="setThemeMode('dark')" title="Tối">🌙</button>
        <button id="themeBtnSystem" class="theme-opt" onclick="setThemeMode('system')" title="Theo hệ thống">🖥️</button>
      </div>
      <div class="app-version-tag">v__APP_VERSION__</div>
    </aside>

    <div class="main-area">
      <!-- Topbar -->
      <header class="topbar">
        <div class="topbar-left">
          <span>Threads Video Studio <span style="font-size:12px;color:var(--muted);font-weight:600;">v__APP_VERSION__</span></span>
          <span class="badge" id="topPlanBadge">Đang kiểm tra...</span>
        </div>
        <div class="topbar-right">
          <button id="checkUpdateBtn" class="btn" onclick="checkAppUpdate(true)">Kiểm tra cập nhật</button>
          <span id="deviceIdLabel">ID: ...</span>
          <button class="btn" onclick="switchTab('billing')">Gia hạn / Nhập Key</button>
        </div>
      </header>

      <!-- TAB 1: CREATOR (3-COLUMN UI) -->
      <section id="tab-creator" class="tab-view active">
        <div class="creator-grid">
          <!-- Column 1: Threads post -->
          <div class="card-col">
            <div class="col-header">
              <span>Nội dung</span>
              <span class="col-sub" id="selectionSummary">Chưa lấy bài viết</span>
            </div>
            <div class="url-bar">
              <input id="threadUrlInput" aria-label="Liên kết Threads" onkeydown="if(event.key==='Enter') document.getElementById('fetchBtn').click()" class="input" placeholder="Dán liên kết Threads…" />
              <button class="btn" onclick="pasteUrl()">Dán</button>
              <button class="btn btn-primary" id="fetchBtn" onclick="fetchThreadPost()">Lấy bài</button>
            </div>
            <div id="postContainer" class="post-content">
              <div class="start-panel">
                <div class="studio-mark" aria-hidden="true"></div>
                <h2>Bắt đầu từ một bài Threads</h2>
                <p>Dán liên kết ở trên và nhấn <b>Lấy bài</b> để xem trước nội dung video.</p>
                <button class="btn" onclick="switchTab('trends')">Khám phá bài thịnh hành →</button>
              </div>
            </div>
          </div>

          <!-- Column 2: Customization -->
          <div class="card-col">
            <div class="col-header">
              <span>Tùy chỉnh</span>
              <div style="display:flex;gap:4px;">
                <button class="btn" style="padding:4px 8px;font-size:11px;" onclick="applyPreset('tiktok')">TikTok</button>
                <button class="btn" style="padding:4px 8px;font-size:11px;" onclick="applyPreset('youtube')">YouTube</button>
              </div>
            </div>
            <div class="settings-scroll">
              <details class="studio-group" open>
                <summary>Lời đọc</summary>
                <div class="studio-fields">
              <div class="field-group">
                <label>Giọng đọc</label>
                <div class="row-inline">
                  <select id="voiceSelect"></select>
                  <button class="btn" onclick="previewVoiceSample()">Nghe thử</button>
                </div>
                <audio id="voiceSampleAudio" style="display:none;width:100%;margin-top:6px;" controls></audio>
              </div>

              <div class="field-group">
                <label>Tốc độ đọc: <b id="speedLabel">1.15x</b></label>
                <input id="speedRange" type="range" min="0.8" max="1.5" step="0.05" value="1.15" style="width:100%;" oninput="document.getElementById('speedLabel').textContent=this.value+'x'; updateEstimate();" />
              </div>

              <div class="toggle-row">
                <span>AI sửa chính tả · Gemini</span>
                <label class="switch"><input id="spellcheckToggle" type="checkbox" checked /><span class="slider"></span></label>
              </div>

              <div class="field-group">
                <label for="hookStyle">Câu mở đầu AI</label>
                <select id="hookStyle" onchange="document.getElementById('hookHint').hidden=this.value==='off'">
                  <option value="off">Giữ nguyên bài gốc</option>
                  <option value="auto">AI chọn câu hay nhất</option>
                  <option value="drama">Kịch tính</option>
                  <option value="curiosity">Gợi tò mò</option>
                  <option value="debate">Gợi tranh luận</option>
                </select>
                <small id="hookHint" hidden>Bật AI sửa chính tả để tạo câu dẫn và chấm điểm bài khi xuất video.</small>
              </div>
                </div>
              </details>
              <details class="studio-group" open>
                <summary>Hình ảnh</summary>
                <div class="studio-fields">
              <div class="field-group">
                <label>Nền video</label>
                <div class="seg-tabs">
                  <button class="seg-btn active" onclick="setBgMode('preset', this)">Tự xoay nền</button>
                  <button class="seg-btn" onclick="setBgMode('gradient', this)">Loang màu</button>
                  <button class="seg-btn" onclick="setBgMode('file', this)">Chọn file</button>
                </div>
                <select id="bgPresetSelect" style="margin-top:8px;">
                  <option value="auto-rotate-tiktok">Tự xoay ngẫu nhiên (TikTok)</option>
                  <option value="auto-minecraft">Minecraft Parkour</option>
                  <option value="auto-gta">GTA V</option>
                  <option value="auto-slime">ASMR Slime</option>
                  <option value="auto-cooking">Cooking / Đồ ăn</option>
                  <option value="auto-nature">Thiên nhiên</option>
                </select>
                <select id="bgFileSelect" style="margin-top:8px;display:none;"></select>
              </div>

              <div class="field-group">
                <label>Tên kênh trên thẻ</label>
                <input id="channelWatermark" class="input" placeholder="Ví dụ: @chuyenthreads" oninput="updateLivePreview()" />
              </div>

              <div class="toggle-row"><span>Thẻ nền đen</span><label class="switch"><input id="darkCardToggle" type="checkbox" onchange="updateLivePreview()" /><span class="slider"></span></label></div>
              <div class="toggle-row"><span>Đặt thẻ ở giữa khung</span><label class="switch"><input id="centerCardToggle" type="checkbox" onchange="updateLivePreview()" /><span class="slider"></span></label></div>
              <div class="toggle-row"><span>Che tên người đăng</span><label class="switch"><input id="hideAuthorToggle" type="checkbox" checked onchange="updateLivePreview()" /><span class="slider"></span></label></div>

                </div>
              </details>
              <details class="studio-group">
                <summary>Nhạc nền</summary>
                <div class="studio-fields">
              <div class="field-group">
                <label>Nhạc nền</label>
                <select id="bgAudioSelect">
                  <option value="lofi">Lofi chill nhẹ nhàng</option>
                  <option value="sad-piano">Piano tâm sự</option>
                  <option value="auto">Tự động theo chủ đề</option>
                  <option value="none">Không dùng nhạc nền</option>
                </select>
              </div>

              <div class="field-group">
                <label>Âm lượng nhạc: <b id="bgVolLabel">28%</b></label>
                <input id="bgVolRange" type="range" min="0" max="60" step="2" value="28" style="width:100%;" oninput="document.getElementById('bgVolLabel').textContent=this.value+'%';" />
              </div>

                </div>
              </details>
              <div class="field-group">
                <label>Thời lượng mục tiêu</label>
                <select id="maxDurationSelect">
                  <option value="45">45s — Gọn nhanh TikTok</option>
                  <option value="65">65s — Cân bằng</option>
                  <option value="90">90s — Kể chuyện vừa</option>
                  <option value="120" selected>120 giây · Chi tiết</option>
                  <option value="150">150 giây · Bài dài</option>
                </select>
              </div>

              <details class="adv-box">
                <summary>Tiếp thị liên kết</summary>
                <div style="display:flex;flex-direction:column;gap:8px;margin-top:8px;">
                  <select id="videoGoalSelect">
                    <option value="view">Video Viral (kéo view bình thường)</option>
                    <option value="affiliate_reviews">Video Q/C (gắn sản phẩm + đánh giá cuối clip)</option>
                  </select>
                  <input id="qcProductTitle" class="input" placeholder="Tên sản phẩm Q/C..." />
                  <textarea id="qcProductPitch" rows="2" placeholder="Lời kêu gọi mua hàng cuối video..."></textarea>
                  <input id="qcProductImage" class="input" placeholder="Đường dẫn ảnh sản phẩm (nếu có)" />
                </div>
              </details>
            </div>
          </div>

          <!-- Column 3: Live Preview & Logs -->
          <div class="card-col">
            <div class="col-header">
              <span>Xem trước</span>
              <span class="col-sub" id="previewModeTag">Thẻ mẫu 9:16</span>
            </div>
            <div class="preview-stage">
              <div id="phoneFrame" class="phone-frame">
                <div id="previewChannel" class="phone-channel"></div>
                <div id="previewCard" class="preview-card">
                  <div class="preview-card-head">
                    <span id="previewAuthor">@threads_user</span>
                    <span style="color:var(--muted);font-weight:400;">1 ngày</span>
                  </div>
                  <div id="previewBody">Bài viết của bạn sẽ hiển thị ở đây.</div>
                </div>
                <video id="previewVideoPlayer" class="preview-video" controls style="display:none;"></video>
              </div>
              <div id="miniLogBox" class="mini-log">Chưa có hoạt động</div>
            </div>
          </div>
        </div>
      </section>

      <!-- TAB 2: TREND RESEARCH & AUTO BOT -->
      <section id="tab-trends" class="tab-view">
        <div class="page-container">
          <div class="panel-box">
            <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:10px;margin-bottom:12px;">
              <div>
                <h3 style="margin:0 0 4px;">🔥 Nghiên Cứu Trend &amp; Auto Bot Threads</h3>
                <div style="font-size:12.5px;color:var(--muted);">Tự động tìm bài viết viral nhiều lượt thảo luận theo chủ đề để tạo video hàng loạt.</div>
              </div>
              <div style="display:flex;gap:8px;">
                <button class="btn btn-primary" onclick="runTrendResearch()">🔍 Quét Trend ngay</button>
                <button class="btn btn-accent" onclick="runAutoBot()">🤖 Auto Bot (Tự tìm &amp; làm)</button>
                <button class="btn btn-danger" onclick="stopRunningJob()">⏹ Dừng</button>
              </div>
            </div>
            <div class="grid-2">
              <div class="field-group">
                <label>Chủ đề nghiên cứu</label>
                <div class="row-inline">
                  <select id="trendTopicSelect"></select>
                  <input id="trendLimitInput" type="number" class="input" min="1" max="20" value="6" style="width:76px;" title="Số bài Agent lọc ra" />
                </div>
              </div>
              <div class="field-group">
                <label>Từ khóa bổ sung (tuỳ chọn, cách nhau dấu phẩy)</label>
                <input id="trendKeywords" class="input" placeholder="vd: tiền lương, sếp khó tính, phòng trọ..." />
              </div>
            </div>
            <label style="display:inline-flex;align-items:center;gap:8px;margin-top:10px;font-size:12.5px;cursor:pointer;">
              <input id="trendIncludeFeed" type="checkbox" />
              <span>Quét thêm Feed trang chủ (ưu tiên bài VN)</span>
            </label>
          </div>
          <div id="trendMetaInfo" class="trend-meta-bar"></div>
          <div id="trendHotTerms" class="row-inline" style="flex-wrap:wrap;gap:6px;margin-bottom:10px;"></div>
          <div id="trendsListBox" style="display:flex;flex-direction:column;gap:12px;"></div>
        </div>
      </section>

      <!-- TAB 3: STORYTELLING -->
      <section id="tab-story" class="tab-view">
        <div class="page-container">
          <div class="panel-box">
            <h3 style="margin:0 0 6px;">📖 Tạo Video Kể Chuyện (Reddit • Facebook • Văn bản)</h3>
            <p style="margin:0 0 12px;font-size:12.5px;color:var(--muted);">Dán link bài Reddit / Facebook hoặc dán trực tiếp câu chuyện của bạn để chuyển thành video lồng tiếng.</p>
            <div class="grid-2" style="margin-bottom:10px;">
              <div class="field-group">
                <label>Phong cách hiển thị</label>
                <select id="storyStyleSelect">
                  <option value="overlay">Thẻ nổi trên nền (Overlay)</option>
                  <option value="subtitle">Phụ đề chạy chữ (Subtitle)</option>
                </select>
              </div>
              <div class="field-group">
                <label>Định hướng kênh</label>
                <select id="storyChannelSelect">
                  <option value="tiktok">TikTok (ngắn gọn, nhịp nhanh)</option>
                  <option value="youtube">YouTube Shorts</option>
                </select>
              </div>
            </div>
            <div class="field-group" style="margin-bottom:12px;">
              <label>Link hoặc Nội dung câu chuyện</label>
              <textarea id="storyInputBox" rows="7" placeholder="Dán link bài viết Reddit / Facebook hoặc gõ/dán nguyên nội dung câu chuyện..."></textarea>
            </div>
            <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center;">
              <button class="btn btn-primary" onclick="runStoryVideo()">▶ Tạo Video Kể Chuyện</button>
              <select id="redditPresetSelect" style="width:auto;">
                <option value="confession">Reddit: Tâm sự (r/confession)</option>
                <option value="relationship">Reddit: Tình cảm</option>
                <option value="aita">Reddit: Đúng hay Sai (AITA)</option>
                <option value="work">Reddit: Công sở</option>
              </select>
              <button class="btn" id="scanRedditBtn" onclick="scanRedditHot()">🔍 Quét bài hot Reddit</button>
            </div>
            <div style="margin-top:8px;font-size:12px;color:var(--muted);">
              💡 <b>Lưu ý Reddit tại Việt Nam:</b> Nhà mạng VN thường chặn Reddit — hãy bật <a href="https://1.1.1.1/" target="_blank" style="color:var(--accent);font-weight:600;">1.1.1.1 (WARP)</a> hoặc VPN trước khi quét/lấy link Reddit (dán văn bản hoặc Facebook không cần 1.1.1.1).
            </div>
          </div>
          <div id="redditListBox" style="display:flex;flex-direction:column;gap:10px;"></div>
        </div>
      </section>

      <!-- TAB 4: VIDEO LIBRARY -->
      <section id="tab-videos" class="tab-view">
        <div class="page-container">
          <div class="panel-box" style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:10px;">
            <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap;">
              <h3 style="margin:0;margin-right:8px;">🎞️ Kho Video Đã Tạo</h3>
              <button class="btn" onclick="setVideoFilter('all')">Tất cả</button>
              <button class="btn" onclick="setVideoFilter('unpub')">Chưa đăng</button>
              <button class="btn" onclick="setVideoFilter('pub')">Đã đăng</button>
            </div>
            <div style="display:flex;gap:8px;flex-wrap:wrap;">
              <button class="btn btn-accent" onclick="syncYtToFb()">🔄 Đồng bộ YT → FB</button>
              <button class="btn" onclick="reportTelegram()">📨 Báo cáo Telegram</button>
              <button class="btn" onclick="loadVideosList()">↻ Làm mới</button>
              <button class="btn" onclick="openResultsFolder()">📂 Mở thư mục</button>
            </div>
          </div>
          <div id="videosGridBox" class="video-grid"></div>
        </div>
      </section>

      <!-- TAB 5: VOICES -->
      <section id="tab-voices" class="tab-view">
        <div class="page-container">
          <div class="panel-box">
            <h3 style="margin:0 0 8px;">🎙️ Danh sách Giọng đọc AI</h3>
            <p style="margin:0 0 14px;font-size:13px;color:var(--muted);">Bấm chọn giọng muốn dùng mặc định cho Tab Tạo video.</p>
            <div id="voicesGrid" style="display:grid;grid-template-columns:repeat(auto-fill,minmax(240px,1fr));gap:10px;"></div>
          </div>
        </div>
      </section>

      <!-- TAB 6: SETTINGS & INTEGRATIONS -->
      <section id="tab-settings" class="tab-view">
        <div class="page-container">
          <div class="panel-box">
            <h3 style="margin:0 0 10px;">⚙️ Cài đặt AI, Đăng Đa Kênh &amp; Kết nối (Tuỳ chọn)</h3>
            <div class="grid-2">
              <div class="field-group">
                <label>Gemini / AI API Key (sửa chính tả &amp; viết caption)</label>
                <input id="cfgAiKey" class="input" type="password" placeholder="AIza..." />
              </div>
              <div class="field-group">
                <label>Pixabay API Key (tự săn video nền sạch)</label>
                <input id="cfgPixabayKey" class="input" type="password" placeholder="Pixabay key..." />
              </div>
              <div class="field-group">
                <label>Telegram Bot Token (gửi video tự động về ĐT)</label>
                <input id="cfgTgToken" class="input" type="password" placeholder="123456:ABC..." />
              </div>
              <div class="field-group">
                <label>Telegram Chat ID</label>
                <input id="cfgTgChatId" class="input" placeholder="123456789" />
              </div>
            </div>
            <div style="margin-top:12px;display:flex;gap:8px;flex-wrap:wrap;">
              <button class="btn btn-primary" onclick="saveAdvancedSettings()">💾 Lưu cài đặt</button>
              <button class="btn" onclick="startTelegramBotFromUi()">🤖 Bật Telegram Bot</button>
            </div>
          </div>

          <div class="panel-box">
            <h3 style="margin:0 0 6px;">🔗 Kết nối Kênh Đăng (YouTube • TikTok • Facebook)</h3>
            <p style="margin:0 0 10px;font-size:12.5px;color:var(--muted);">Kết nối để bấm 1 nút đẩy video lên YouTube Shorts, TikTok Studio hoặc Facebook Reels từ Kho Video (xem hướng dẫn chi tiết ở tab <b>📘 Hướng dẫn</b>).</p>
            <div class="grid-2" style="margin-bottom:10px;">
              <div class="field-group">
                <label>Facebook Page ID</label>
                <input id="cfgFbPageId" class="input" placeholder="Ví dụ: 1501306853071558" />
              </div>
              <div class="field-group">
                <label>Facebook Page Access Token</label>
                <input id="cfgFbToken" class="input" type="password" placeholder="Dán Token từ Graph API Explorer..." />
              </div>
            </div>
            <div style="display:flex;gap:8px;flex-wrap:wrap;">
              <button class="btn" onclick="connectYoutubeAuth()">▶️ Kết nối YouTube OAuth</button>
              <button class="btn" onclick="connectTiktokAuth()">📱 Đăng nhập TikTok Studio</button>
              <button class="btn" onclick="testFacebookConn()">📘 Lưu &amp; Kiểm tra Facebook</button>
            </div>
          </div>

          <div class="panel-box">
            <details class="adv-box">
              <summary>🔐 Tài khoản Threads (Tuỳ chọn — bình thường KHÔNG cần đăng nhập vẫn lấy bài được)</summary>
              <p style="font-size:12.5px;color:var(--muted);margin:8px 0;">Chỉ cần dùng nếu bạn muốn quét Feed cá nhân hoặc xem bài viết giới hạn.</p>
              <button class="btn" onclick="api('/api/run','POST',{mode:'login'}).then(()=>alert('Đã mở trình duyệt đăng nhập Threads!'))">🔑 Đăng nhập Threads (1 lần)</button>
            </details>
          </div>
        </div>
      </section>

      <!-- TAB 7: GUIDE & CONTACT -->
      <section id="tab-guide" class="tab-view">
        <div class="page-container">
          <div class="panel-box">
            <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px;margin-bottom:8px;">
              <h3 style="margin:0;">📘 Hướng dẫn sử dụng Threads Video Studio</h3>
              <span class="badge">Phiên bản v__APP_VERSION__</span>
            </div>
            <p style="margin:0;font-size:13px;color:var(--muted);">Tài liệu hướng dẫn nhanh giúp bạn tạo video ngắn TikTok / YouTube Shorts / Facebook Reels từ Threads chỉ trong 1 phút.</p>
          </div>

          <div class="grid-2">
            <div class="panel-box">
              <h4 style="margin:0 0 8px;">1. Kích hoạt dùng thử 3 ngày hoặc nhập Key</h4>
              <ul style="margin:0;padding-left:18px;font-size:13px;line-height:1.7;color:var(--text);">
                <li>Mở tab <b>🔑 Mua Key</b> -&gt; bấm <b>Kích hoạt Free 3 ngày</b> (mỗi máy được 1 lần dùng miễn phí 3 ngày).</li>
                <li>Sau 3 ngày, bạn có thể chọn gói <b>Thuê 30 ngày (49.000đ)</b> hoặc <b>Key Vĩnh viễn (499.000đ)</b>, quét mã VietQR để hệ thống tự động mở khóa.</li>
                <li>Nếu đã mua Key trực tiếp, nhập mã <code>TVM...</code> vào ô kích hoạt.</li>
              </ul>
            </div>

            <div class="panel-box">
              <h4 style="margin:0 0 8px;">2. Tạo Video từ 1 Link Threads</h4>
              <ul style="margin:0;padding-left:18px;font-size:13px;line-height:1.7;color:var(--text);">
                <li>Copy link bài viết trên Threads -&gt; vào tab <b>🎬 Tạo video</b> -&gt; bấm <b>Dán</b> -&gt; <b>Lấy bài</b>.</li>
                <li>Kiểm tra bài gốc và chọn giọng đọc.</li>
                <li>Chọn giọng đọc, nền video, nhạc nền, thẻ đen/trắng ở cột giữa -&gt; bấm <b>▶ Tạo video</b>.</li>
              </ul>
            </div>

            <div class="panel-box">
              <h4 style="margin:0 0 8px;">3. Săn Trend &amp; Auto Bot tự động</h4>
              <ul style="margin:0;padding-left:18px;font-size:13px;line-height:1.7;color:var(--text);">
                <li>Vào tab <b>🔥 Săn Trend</b>, chọn chủ đề (<i>Tâm sự, Công sở, Học đường, Mẹo vặt...</i>) -&gt; bấm <b>Quét Trend ngay</b>.</li>
                <li>Chọn bài nhiều tim/bình luận để nạp sang trình chỉnh sửa hoặc bấm <b>Auto Bot</b> để máy tự làm hàng loạt.</li>
              </ul>
            </div>

            <div class="panel-box">
              <h4 style="margin:0 0 8px;">4. Kể chuyện &amp; Đăng đa kênh</h4>
              <ul style="margin:0;padding-left:18px;font-size:13px;line-height:1.7;color:var(--text);">
                <li>Tab <b>📖 Kể chuyện</b>: dán link Reddit / Facebook hoặc nội dung truyện dài để tạo video lồng tiếng. <i>(Nếu dùng Reddit tại VN, hãy bật <a href="https://1.1.1.1/" target="_blank" style="color:var(--accent);font-weight:600;">1.1.1.1 WARP</a> hoặc VPN để không bị nhà mạng chặn).</i></li>
                <li>Tab <b>🎞️ Kho Video</b>: xem lại video đã xuất, đẩy thẳng lên <b>YouTube Shorts, TikTok Studio, Facebook Reels</b>.</li>
                <li>Tab <b>⚙️ Cài đặt</b>: gắn API Key Gemini (sửa chính tả thông minh), Telegram Bot nhận video tự động về điện thoại.</li>
              </ul>
            </div>
          </div>

          <div class="panel-box">
            <h4 style="margin:0 0 10px;">5. Hướng dẫn Kết nối Kênh Đăng &amp; API</h4>
            <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(260px,1fr));gap:12px;font-size:13px;line-height:1.6;">
              <div style="padding:12px;border:1px solid var(--border);border-radius:10px;background:var(--panel-2);">
                <b>▶️ YouTube Shorts (OAuth Vĩnh viễn)</b>
                <ol style="margin:6px 0 0;padding-left:18px;">
                  <li>Vào <b>Google Cloud Console</b> -&gt; tạo Project -&gt; bật <b>YouTube Data API v3</b>.</li>
                  <li>Vào <b>OAuth consent screen</b> -&gt; bấm <b>PUBLISH APP</b> (chuyển từ <i>Testing</i> sang <i>In production</i> để Token <b>không bao giờ bị hết hạn sau 7 ngày</b>).</li>
                  <li>Vào <b>Credentials</b> -&gt; tạo <b>OAuth client ID (Desktop app)</b> -&gt; tải JSON đổi tên thành <code>client_secret.json</code> đặt vào thư mục gốc app.</li>
                  <li>Vào tab <b>⚙️ Cài đặt</b> -&gt; bấm <b>▶️ Kết nối YouTube OAuth</b> và đăng nhập Gmail kênh YouTube.</li>
                </ol>
              </div>
              <div style="padding:12px;border:1px solid var(--border);border-radius:10px;background:var(--panel-2);">
                <b>📱 TikTok Studio</b>
                <ol style="margin:6px 0 0;padding-left:18px;">
                  <li>Vào tab <b>⚙️ Cài đặt</b> -&gt; bấm <b>📱 Đăng nhập TikTok Studio</b>.</li>
                  <li>Trình duyệt sẽ mở trang TikTok -&gt; bạn quét QR hoặc đăng nhập nick TikTok của mình.</li>
                  <li>Đăng nhập xong hệ thống tự lưu phiên để bạn bấm 1 nút đẩy video lên <b>Bản nháp (Drafts)</b> từ <b>Kho Video</b>.</li>
                  <li><b>Nơi xem Bản nháp:</b> mở <a href="https://www.tiktok.com/tiktokstudio/content" target="_blank" style="color:var(--accent);font-weight:600;">tiktok.com/tiktokstudio/content</a> trên trình duyệt máy tính → chọn tab <b>Bản nháp (Drafts)</b> (bản nháp trên web không đồng bộ sang app điện thoại).</li>
                  <li><b>💡 Khuyên dùng:</b> Nên <b>đăng tay từ Bản nháp</b> (hoặc gửi video qua <b>Telegram để đăng tay trên điện thoại</b>) và <b>chỉ đăng 2–3 video/ngày</b> (giãn cách vài tiếng, không đăng dồn 2–3 video cùng 1 lúc) để tránh bị TikTok đánh dấu spam / bóp tương tác.</li>
                </ol>
              </div>
              <div style="padding:12px;border:1px solid var(--border);border-radius:10px;background:var(--panel-2);">
                <b>📘 Facebook Reels (Page Token Vĩnh viễn)</b>
                <ol style="margin:6px 0 0;padding-left:18px;">
                  <li>Vào <b>developers.facebook.com</b> -&gt; tạo App -&gt; mở <b>Graph API Explorer</b>, cấp quyền <code>pages_show_list</code>, <code>pages_read_engagement</code>, <code>pages_manage_posts</code>.</li>
                  <li><b>Để lấy Token Vĩnh viễn (Never expire):</b> dán User Token vào <b>Access Token Debugger</b> (<code>/tools/debug/accesstoken</code>) -&gt; bấm <b>Extend Access Token</b>, rồi gọi <code>GET /me/accounts</code> trên Graph Explorer để lấy <b>Page Access Token</b> của Fanpage (loại này dùng vĩnh viễn không hết hạn).</li>
                  <li>Dán <b>Page ID</b> &amp; <b>Page Token</b> vào tab <b>⚙️ Cài đặt</b> -&gt; bấm <b>Lưu &amp; Kiểm tra Facebook</b>.</li>
                </ol>
              </div>
              <div style="padding:12px;border:1px solid var(--border);border-radius:10px;background:var(--panel-2);">
                <b>🤖 Gemini AI &amp; Telegram Bot</b>
                <ol style="margin:6px 0 0;padding-left:18px;">
                  <li><b>Gemini API Key:</b> lấy miễn phí tại <code>aistudio.google.com</code> để sửa chính tả và đọc tiếng Anh theo âm Việt.</li>
                  <li><b>Telegram Bot:</b> nhắn <code>/newbot</code> cho <b>@BotFather</b> lấy Token, dán vào tab Cài đặt để nhận video tự động về điện thoại.</li>
                </ol>
              </div>
            </div>
          </div>

          <div class="panel-box">
            <h4 style="margin:0 0 10px;">📞 Liên hệ Hỗ trợ &amp; Mua Key</h4>
            <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:10px;font-size:13px;">
              <div style="padding:10px 12px;border:1px solid var(--border);border-radius:10px;background:var(--panel-2);">
                <b>💬 Zalo / Hotline Hỗ trợ:</b><br/>
                <span id="contactZalo">0967072159 (Hỗ trợ 24/7)</span>
              </div>
              <div style="padding:10px 12px;border:1px solid var(--border);border-radius:10px;background:var(--panel-2);">
                <b>✈️ Telegram Admin:</b><br/>
                <span id="contactTelegram">0967072159</span>
              </div>
              <div style="padding:10px 12px;border:1px solid var(--border);border-radius:10px;background:var(--panel-2);">
                <b>📘 Facebook:</b><br/>
                <a id="contactFacebook" href="https://www.facebook.com/khaideptraivodoi" target="_blank" style="color:var(--accent);text-decoration:none;font-weight:600;">facebook.com/khaideptraivodoi</a>
              </div>
            </div>
            <p style="margin:10px 0 0;font-size:12px;color:var(--muted);">Phiên bản ứng dụng: <b>Threads Video Studio v__APP_VERSION__</b> · Hỗ trợ macOS &amp; Windows.</p>
          </div>
        </div>
      </section>

      <!-- TAB 8: BILLING & LICENSE -->
      <section id="tab-billing" class="tab-view">
        <div class="page-container">
          <div class="panel-box">
            <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:12px;">
              <div>
                <h3 style="margin:0 0 4px;">Trạng thái Bản quyền</h3>
                <div id="licenseDetailText" style="font-size:13px;color:var(--muted);">Đang kiểm tra...</div>
              </div>
              <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap;">
                <input id="activateKeyInput" class="input" style="width:240px;" placeholder="Nhập License Key (TVM...)" />
                <button class="btn btn-primary" onclick="activateKey()">Kích hoạt Key</button>
                <button class="btn" onclick="refreshLicenseStatus(true)" title="Kiểm tra lại trạng thái Key từ máy chủ">🔄 Cập nhật</button>
              </div>
            </div>
          </div>

          <div class="panel-box" style="display:flex;gap:10px;flex-wrap:wrap;align-items:center;">
            <span style="font-size:13px;font-weight:600;">Thông tin người mua <span style="font-weight:400;color:var(--muted);">(tuỳ chọn — điền Zalo/SĐT để Shop hỗ trợ nhanh nếu chuyển nhầm)</span>:</span>
            <input id="buyerNameInput" class="input" style="width:200px;" placeholder="Tên của bạn (tuỳ chọn)" />
            <input id="buyerContactInput" class="input" style="width:240px;" placeholder="Zalo / SĐT / Email (tuỳ chọn)" />
          </div>

          <div class="plans-grid">
            <div class="plan-card">
              <div style="font-weight:700;font-size:16px;">🎁 Dùng thử 3 ngày</div>
              <div class="plan-price">0đ <span style="font-size:13px;font-weight:500;color:var(--muted);">/ 3 ngày</span></div>
              <div class="plan-desc">Dùng thử miễn phí toàn bộ tính năng trong 3 ngày đầu tiên. Hết 3 ngày cần mua key để tiếp tục.</div>
              <button id="startTrialBtn" class="btn btn-primary" onclick="startFreeTrial()">Kích hoạt Free 3 ngày</button>
              <div style="font-size:11.5px;color:var(--muted);text-align:center;">Tối đa 1 lần / thiết bị (kiểm tra HWID trên máy chủ)</div>
            </div>

            <div class="plan-card">
              <div style="font-weight:700;font-size:16px;">⚡ Thuê App 30 ngày</div>
              <div class="plan-price">49.000đ <span style="font-size:13px;font-weight:500;color:var(--muted);">/ 30 ngày</span></div>
              <div id="rent30Desc" class="plan-desc">Sử dụng không giới hạn trong 30 ngày. Gia hạn cộng dồn ngày khi mua thêm.</div>
              <button id="rent30Btn" class="btn btn-accent" onclick="createOrder('rent_30d')">Thanh toán 49.000đ</button>
            </div>

            <div class="plan-card highlight">
              <div style="font-weight:700;font-size:16px;">👑 Key Vĩnh viễn</div>
              <div class="plan-price">499.000đ <span style="font-size:13px;font-weight:500;color:var(--muted);">/ Trọn đời</span></div>
              <div class="plan-desc">Mua 1 lần dùng vĩnh viễn không cần gia hạn hàng tháng. Bao gồm mọi bản cập nhật mới.</div>
              <button id="lifetimeBtn" class="btn btn-green" onclick="createOrder('lifetime')">Mua Key Vĩnh viễn 499k</button>
            </div>
          </div>

          <div id="paymentBox" class="panel-box" style="display:none;">
            <h3 style="margin:0 0 12px;">Thanh toán Chuyển khoản Ngân hàng (VietQR)</h3>
            <div style="display:flex;gap:20px;flex-wrap:wrap;align-items:center;">
              <img id="qrImage" src="" alt="VietQR" style="width:220px;height:220px;border-radius:12px;border:1px solid var(--border);background:#fff;" />
              <div style="flex:1;min-width:240px;font-size:13.5px;line-height:1.7;">
                <div><b>Gói đã chọn:</b> <span id="ordPlanName"></span></div>
                <div><b>Số tiền:</b> <span id="ordAmount" style="color:var(--red);font-weight:800;font-size:16px;"></span></div>
                <div><b>Ngân hàng:</b> <span id="ordBankName"></span> — <b>STK:</b> <code class="key-code" id="ordBankAcc"></code></div>
                <div><b>Chủ tài khoản:</b> <span id="ordBankOwner"></span></div>
                <div><b>Nội dung chuyển khoản (Bắt buộc):</b> <code class="key-code" id="ordCode"></code></div>
                <div><b>Trạng thái:</b> <span id="ordStatus" class="badge">Chờ gửi bill qua Zalo / Facebook</span></div>
                <div style="margin-top:10px;padding:10px 12px;border-radius:10px;background:var(--panel-2);border:1px solid var(--border);font-size:12.5px;line-height:1.55;">
                  <div><b>📩 Bước tiếp theo để nhận Key nhanh (1–5 phút):</b></div>
                  <div style="color:var(--muted);">Sau khi chuyển khoản xong, bạn chụp ảnh bill + bấm <b>Copy thông tin đơn</b> rồi gửi qua <b>Zalo / SĐT</b> hoặc <b>Facebook</b> bên dưới để Shop gửi mã Key kích hoạt ngay.</div>
                  <div style="margin-top:8px;display:flex;gap:8px;flex-wrap:wrap;">
                    <a class="btn btn-primary" style="text-decoration:none;" href="https://zalo.me/0967072159" target="_blank">💬 Zalo / SĐT: 0967072159</a>
                    <a class="btn" style="text-decoration:none;border-color:#2563eb;color:#2563eb;" href="https://www.facebook.com/khaideptraivodoi" target="_blank">📘 Nhắn Facebook</a>
                    <button class="btn" type="button" onclick="copyCurrentOrderInfo()">📋 Copy thông tin đơn</button>
                  </div>
                </div>
              </div>
            </div>
          </div>
        </div>
      </section>

      <!-- Bottom status bar -->
      <footer class="bottom-bar">
        <div id="bottomStatus" class="bottom-status">Sẵn sàng tạo video</div>
        <div id="bottomProgWrap" class="prog-wrap">
          <div class="prog-track"><div id="bottomProgFill" class="prog-fill"></div></div>
          <span id="bottomProgTxt" class="prog-txt">0% · 00:00</span>
        </div>
        <div class="bottom-actions">
          <button class="btn" onclick="openResultsFolder()">Mở thư mục</button>
          <button class="btn" id="watchVideoBtn" disabled onclick="playLastRenderedVideo()">Xem video</button>
          <button class="btn btn-primary" id="renderBtn" onclick="startRenderVideo()">▶ Tạo video</button>
        </div>
      </footer>
    </div>
  </div>

  <div id="appUpdateModal" class="modal-backdrop">
    <div class="modal-box" role="dialog" aria-modal="true" aria-labelledby="updateTitle">
      <h2 id="updateTitle">Có phiên bản mới <span id="updateVersion"></span></h2>
      <p id="updateMachine"></p>
      <div id="updateNotes" style="white-space:pre-wrap;max-height:240px;overflow:auto;"></div>
      <p>Chọn bộ cài đúng loại máy. Tải xong, đóng app rồi thay bản cũ. Giữ thư mục dữ liệu ThreadsVideoStudio.</p>
      <a class="btn btn-primary" href="https://github.com/dangkhaiIT/ThreadsVideoMakerBot/releases" target="_blank" rel="noopener noreferrer">Mở trang tải bản mới</a>
      <button class="btn" onclick="document.getElementById('appUpdateModal').classList.remove('open')">Để sau</button>
    </div>
  </div>
  <div id="toastBox" class="toast-box"></div>

  <!-- Lock Modal -->
  <div id="lockModal" class="modal-backdrop">
    <div class="modal-box">
      <h3 style="margin:0 0 8px;">🔒 Bản quyền cần kích hoạt</h3>
      <p id="lockModalMsg" style="font-size:13.5px;color:var(--muted);line-height:1.5;margin:0 0 14px;"></p>
      <div style="display:flex;gap:8px;flex-wrap:wrap;justify-content:flex-end;">
        <button class="btn" onclick="closeLockModal()">Đóng</button>
        <button class="btn btn-primary" onclick="closeLockModal(); switchTab('billing');">Mở trang Mua Key / Dùng thử</button>
      </div>
    </div>
  </div>

  <!-- Video Detail & Publish Modal (2 columns: Player + Captions/Hashtags/Publish) -->
  <div id="postKitModal" class="modal-backdrop">
    <div class="modal-box" style="max-width:1180px;width:96%;max-height:92vh;overflow-y:auto;">
      <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:12px;gap:10px;">
        <h3 style="margin:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;" id="detailModalTitle">🎬 Chi tiết Video &amp; Đăng đa kênh</h3>
        <button class="btn" onclick="closeVideoDetailModal()">Đóng ✕</button>
      </div>
      <div id="postKitModalBody"></div>
    </div>
  </div>

  <!-- Fullscreen Video View Modal -->
  <div id="videoZoomOverlay" class="modal-backdrop" style="z-index:1100;background:rgba(0,0,0,0.92);" onclick="if(event.target===this) closeZoomLightbox()">
    <div style="display:flex;flex-direction:column;align-items:center;gap:10px;max-width:96vw;max-height:96vh;">
      <div style="display:flex;justify-content:flex-end;width:100%;">
        <button class="btn btn-danger" onclick="closeZoomLightbox()">Đóng toàn màn hình ✕</button>
      </div>
      <video id="zoomLightboxVideo" controls style="height:calc(92vh - 52px);max-width:94vw;border-radius:14px;background:#000;object-fit:contain;"></video>
    </div>
  </div>

  <script>
    let currentPost = null;
    let bgMode = 'preset';
    let lastRenderedVideoUrl = '';
    let currentOrderId = '';
    let statusPollTimer = null;
    let paymentPollTimer = null;
    let currentVideoFilter = 'all';

    function getDeviceId() {
      const qs = new URLSearchParams(window.location.search);
      const hw = (qs.get('hw_id') || '').trim();
      if (hw) { localStorage.setItem('tvm_device_id', hw); return hw; }
      let id = localStorage.getItem('tvm_device_id');
      if (!id) {
        id = 'dev_' + Math.random().toString(36).slice(2, 10) + Date.now().toString(36);
        localStorage.setItem('tvm_device_id', id);
      }
      return id;
    }

    async function api(path, method = 'GET', body = null) {
      const opts = { method, headers: { 'Content-Type': 'application/json', 'X-Device-Id': getDeviceId() } };
      if (body !== null) opts.body = JSON.stringify(body);
      const res = await fetch(path, opts);
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        const err = new Error(data.error || `HTTP ${res.status}`);
        err.status = res.status;
        if (res.status === 402) openLockModal(err.message);
        throw err;
      }
      return data;
    }

    function setThemeMode(mode) {
      localStorage.setItem('tvm_theme_mode', mode);
      const prefersDark = window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches;
      const useDark = mode === 'dark' || (mode === 'system' && prefersDark);
      document.body.classList.toggle('dark', useDark);
      ['Light', 'Dark', 'System'].forEach(k => {
        const el = document.getElementById('themeBtn' + k);
        if (el) el.classList.toggle('active', mode === k.toLowerCase());
      });
    }

    function switchTab(name, btnEl = null) {
      document.querySelectorAll('.tab-view').forEach(el => el.classList.remove('active'));
      const target = document.getElementById('tab-' + name);
      if (target) target.classList.add('active');
      document.querySelectorAll('.sidebar .nav-btn').forEach(b => b.classList.remove('active'));
      const nav = btnEl || document.querySelector(`.nav-btn[onclick*="'${name}'"]`);
      if (nav) nav.classList.add('active');
      if (name === 'billing') refreshLicenseStatus();
      if (name === 'trends') loadTrendsList();
      if (name === 'videos') loadVideosList();
      if (name === 'settings') loadSettingsForm();
    }

    function openLockModal(msg) {
      document.getElementById('lockModalMsg').textContent = msg || 'Tài khoản đã hết hạn dùng thử 3 ngày. Vui lòng mua gói 30 ngày (49k) hoặc Key Vĩnh viễn (499k).';
      document.getElementById('lockModal').classList.add('open');
    }
    function closeLockModal() { document.getElementById('lockModal').classList.remove('open'); }

    function escapeHtml(s) {
      return String(s || '').replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;');
    }

    async function refreshLicenseStatus() {
      const devId = getDeviceId();
      document.getElementById('deviceIdLabel').textContent = 'ID: ' + devId;
      try {
        let st = await api('/api/license/status?device_id=' + encodeURIComponent(devId));
        if (!st.active && st.trial_eligible) {
          try {
            st = await api('/api/license/start-trial', 'POST', { device_id: devId });
          } catch {}
        }
        const pill = document.getElementById('sidebarLicensePill');
        const badge = document.getElementById('topPlanBadge');
        const detail = document.getElementById('licenseDetailText');
        const trialBtn = document.getElementById('startTrialBtn');
        const rent30Btn = document.getElementById('rent30Btn');
        const rent30Desc = document.getElementById('rent30Desc');
        const lifetimeBtn = document.getElementById('lifetimeBtn');

        if (st.active) {
          const leftTxt = st.is_lifetime ? 'Vĩnh viễn' : `Còn ${st.days_left} ngày ${st.hours_left}h`;
          const isTrial = st.plan === 'trial_3d';
          pill.className = 'license-pill ok';
          pill.textContent = st.is_lifetime ? 'Vĩnh viễn' : `${st.days_left} ngày`;
          badge.className = 'badge green';
          badge.textContent = isTrial ? `${st.plan_label} (${leftTxt}) · Tối đa 1 lần / thiết bị` : `${st.plan_label} (${leftTxt})`;
          detail.innerHTML = `Gói hiện tại: <b>${st.plan_label}</b>${isTrial ? ' <span style="font-size:12px;color:var(--muted);">(Tối đa 1 lần / thiết bị)</span>' : ''} · Key: <code class="key-code">${st.key}</code> · Hạn: <b>${st.expires_at_text}</b>`;
          trialBtn.disabled = true;
          trialBtn.textContent = isTrial ? 'Đang dùng thử (1 lần/thiết bị)' : 'Đã kích hoạt';
          if (rent30Btn && lifetimeBtn) {
            if (st.is_lifetime) {
              rent30Btn.disabled = true;
              rent30Btn.textContent = 'Đã sở hữu Vĩnh viễn';
              lifetimeBtn.disabled = true;
              lifetimeBtn.textContent = '✅ Đang sử dụng Vĩnh viễn';
            } else if (st.plan === 'rent_30d') {
              rent30Btn.disabled = false;
              rent30Btn.textContent = '➕ Gia hạn tiếp +30 ngày (49.000đ)';
              if (rent30Desc) rent30Desc.textContent = 'Bạn đang dùng gói 30 ngày — bấm để gia hạn cộng dồn thêm +30 ngày vào hạn hiện tại.';
              lifetimeBtn.disabled = false;
              lifetimeBtn.textContent = 'Nâng cấp Vĩnh viễn 499k';
            } else {
              rent30Btn.disabled = false;
              rent30Btn.textContent = 'Thanh toán 49.000đ';
              lifetimeBtn.disabled = false;
              lifetimeBtn.textContent = 'Mua Key Vĩnh viễn 499k';
            }
          }
        } else {
          pill.className = st.trial_eligible ? 'license-pill warn' : 'license-pill bad';
          pill.textContent = st.trial_eligible ? 'Free 3 ngày' : 'Hết hạn';
          badge.className = 'badge red';
          badge.textContent = st.trial_eligible ? 'Chưa kích hoạt (Free 3 ngày)' : 'Đã hết hạn dùng thử (1 lần/thiết bị)';
          detail.textContent = st.locked_reason || 'Chưa kích hoạt bản quyền.';
          trialBtn.disabled = !st.trial_eligible;
          trialBtn.textContent = st.trial_eligible ? 'Kích hoạt Free 3 ngày' : 'Đã hết lượt (1 lần/thiết bị)';
          if (rent30Btn && lifetimeBtn) {
            rent30Btn.disabled = false;
            rent30Btn.textContent = 'Thanh toán 49.000đ';
            if (rent30Desc) rent30Desc.textContent = 'Sử dụng không giới hạn trong 30 ngày. Gia hạn cộng dồn ngày khi mua thêm.';
            lifetimeBtn.disabled = false;
            lifetimeBtn.textContent = 'Mua Key Vĩnh viễn 499k';
          }
        }
      } catch {}
    }

    async function startFreeTrial() {
      try {
        await api('/api/license/start-trial', 'POST', { device_id: getDeviceId() });
        await refreshLicenseStatus();
        alert('Đã kích hoạt gói Dùng thử 3 ngày miễn phí thành công!');
      } catch (e) { alert(e.message); }
    }

    let isActivatingKey = false;

    async function activateKey() {
      if (isActivatingKey) return;
      const key = document.getElementById('activateKeyInput').value.trim();
      if (!key) return showToast('Vui lòng nhập mã Key!', 'error');
      isActivatingKey = true;
      showToast('⏳ Đang kiểm tra & kích hoạt Key...', 'info');
      try {
        await api('/api/license/activate', 'POST', { device_id: getDeviceId(), key });
        document.getElementById('activateKeyInput').value = '';
        await refreshLicenseStatus();
        showToast('✅ Kích hoạt License Key thành công!', 'success');
      } catch (e) {
        await refreshLicenseStatus();
        showToast('ℹ️ ' + e.message, 'info');
      } finally {
        isActivatingKey = false;
      }
    }

    let orderRequestSeq = 0;

    async function createOrder(plan) {
      const nameEl = document.getElementById('buyerNameInput');
      const contactEl = document.getElementById('buyerContactInput');
      const buyer_name = (nameEl?.value || '').trim();
      const buyer_contact = (contactEl?.value || '').trim();
      const seq = ++orderRequestSeq;
      const boxEl = document.getElementById('paymentBox');
      const stEl = document.getElementById('ordStatus');
      if (boxEl) {
        boxEl.style.display = 'block';
        document.getElementById('ordPlanName').textContent = plan === 'lifetime' ? 'Key Vĩnh viễn' : 'Thuê App 30 ngày';
        document.getElementById('ordAmount').textContent = plan === 'lifetime' ? '499.000đ' : '49.000đ';
        document.getElementById('ordCode').textContent = 'Đang tạo...';
        if (stEl) {
          stEl.textContent = '⏳ Đang tạo mã VietQR trên máy chủ...';
          stEl.className = 'badge';
        }
        boxEl.scrollIntoView({ behavior: 'smooth' });
      }
      showToast('⏳ Đang tạo mã VietQR thanh toán...', 'info');
      try {
        const ord = await api('/api/payment/create-order', 'POST', {
          device_id: getDeviceId(),
          plan,
          buyer_name,
          buyer_contact,
        });
        if (seq !== orderRequestSeq) return;
        currentOrderId = ord.order_id;
        document.getElementById('paymentBox').style.display = 'block';
        document.getElementById('qrImage').src = ord.bank.qr_url;
        document.getElementById('ordPlanName').textContent = ord.plan_name;
        document.getElementById('ordAmount').textContent = Number(ord.amount_vnd).toLocaleString('vi-VN') + 'đ';
        document.getElementById('ordBankName').textContent = ord.bank.bank_id;
        document.getElementById('ordBankAcc').textContent = ord.bank.account_no;
        document.getElementById('ordBankOwner').textContent = ord.bank.account_name;
        document.getElementById('ordCode').textContent = ord.payment_code;
        document.getElementById('ordStatus').textContent = 'Chờ gửi bill qua Zalo / Facebook để nhận Key';
        document.getElementById('ordStatus').className = 'badge';
        document.getElementById('paymentBox').scrollIntoView({ behavior: 'smooth' });
        if (paymentPollTimer) { clearInterval(paymentPollTimer); paymentPollTimer = null; }
      } catch (e) {
        if (seq === orderRequestSeq) {
          if (stEl) stEl.textContent = '❌ Lỗi tạo đơn: ' + e.message;
          alert(e.message);
        }
      }
    }

    function copyCurrentOrderInfo() {
      const code = document.getElementById('ordCode')?.textContent || '';
      const plan = document.getElementById('ordPlanName')?.textContent || '';
      const amount = document.getElementById('ordAmount')?.textContent || '';
      const name = (document.getElementById('buyerNameInput')?.value || '').trim();
      const contact = (document.getElementById('buyerContactInput')?.value || '').trim();
      const buyerParts = [name, contact].filter(Boolean).join(' - ');
      const lines = [
        'Đơn mua Key Threads Video Studio',
        `- Mã đơn / Nội dung CK: ${code}`,
        `- Gói: ${plan} (${amount})`,
        ...(buyerParts ? [`- Người mua: ${buyerParts}`] : []),
        `- ID máy: ${getDeviceId()}`,
      ];
      const txt = lines.join('\n');
      navigator.clipboard.writeText(txt).then(() => {
        showToast('Đã copy thông tin đơn! Hãy dán gửi qua Zalo/Facebook kèm ảnh bill.', 'success');
      }).catch(() => {
        prompt('Copy thông tin đơn bên dưới:', txt);
      });
    }

    async function checkCurrentOrderStatus(silent = false) {
      if (!currentOrderId) return;
      try {
        const ord = await api('/api/payment/order-status?order_id=' + encodeURIComponent(currentOrderId));
        const stEl = document.getElementById('ordStatus');
        if (ord.status === 'paid') {
          if (paymentPollTimer) { clearInterval(paymentPollTimer); paymentPollTimer = null; }
          stEl.textContent = 'Đã thanh toán · Key: ' + (ord.issued_key || '');
          stEl.className = 'badge green';
          if (ord.issued_key) {
            await api('/api/license/activate', 'POST', { device_id: getDeviceId(), key: ord.issued_key }).catch(() => {});
          }
          await refreshLicenseStatus();
          alert('Thanh toán thành công! Key ' + ord.issued_key + ' đã được tự động kích hoạt.');
        } else if (!silent) {
          stEl.textContent = 'Chưa nhận được chuyển khoản (Pending)';
          stEl.className = 'badge';
        }
      } catch (e) { if (!silent) alert(e.message); }
    }

    async function loadVoicesAndMedia() {
      try {
        const vData = await api('/api/voices');
        const sel = document.getElementById('voiceSelect');
        const grid = document.getElementById('voicesGrid');
        sel.innerHTML = ''; grid.innerHTML = '';
        const list = [];
        (vData.vieneu || []).forEach(v => {
          const vid = Array.isArray(v) ? v[0] : (v && v.id ? v.id : String(v));
          const vlabel = Array.isArray(v) ? (v[1] || vid) : (v && v.label ? v.label : vid);
          list.push({ val: 'vieneu:' + vid, label: vlabel });
        });
        (vData.piper || []).forEach(v => list.push({ val: 'piper:' + v, label: 'Piper: ' + v }));
        list.push({ val: 'edgetts:vi-VN-HoaiMyNeural', label: 'Nữ (Hoài My - EdgeTTS)' });
        list.push({ val: 'edgetts:vi-VN-NamMinhNeural', label: 'Nam (Nam Minh - EdgeTTS)' });
        list.forEach(item => {
          const opt = document.createElement('option');
          opt.value = item.val; opt.textContent = item.label;
          if (item.val.includes('nho-ngot-ngao')) opt.selected = true;
          sel.appendChild(opt);
          const card = document.createElement('div');
          card.className = 'plan-card';
          card.innerHTML = `<div style="font-weight:700;font-size:13px;">${escapeHtml(item.label)}</div>
            <button class="btn" onclick="document.getElementById('voiceSelect').value='${item.val}'; switchTab('creator');">Chọn giọng này</button>`;
          grid.appendChild(card);
        });
        const mData = await api('/api/media');
        const bgFileSel = document.getElementById('bgFileSelect');
        bgFileSel.innerHTML = '<option value="">-- Chọn file video nền --</option>';
        (mData.video_files || mData.videos || []).forEach(f => {
          const o = document.createElement('option'); o.value = f; o.textContent = f; bgFileSel.appendChild(o);
        });
      } catch {}
    }

    function applyPreset(kind) {
      document.getElementById('maxDurationSelect').value = kind === 'tiktok' ? '45' : '90';
      if (kind === 'tiktok') {
        document.getElementById('speedRange').value = '1.15';
        document.getElementById('speedLabel').textContent = '1.15x';
        document.getElementById('bgPresetSelect').value = 'auto-rotate-tiktok';
        document.getElementById('bgAudioSelect').value = 'lofi';
        document.getElementById('bottomStatus').textContent = 'Đã áp dụng cấu hình chuẩn TikTok (35–45s tăng giữ chân, tốc độ 1.15x).';
      } else {
        document.getElementById('speedRange').value = '1.1';
        document.getElementById('speedLabel').textContent = '1.1x';
        document.getElementById('bgPresetSelect').value = 'auto-minecraft';
        document.getElementById('bgAudioSelect').value = 'auto';
        document.getElementById('bottomStatus').textContent = 'Đã áp dụng cấu hình chuẩn YouTube Shorts.';
      }
    }

    async function pasteUrl() {
      try {
        const text = await navigator.clipboard.readText();
        if (text) document.getElementById('threadUrlInput').value = text.trim();
      } catch { alert('Bạn nhấn Cmd+V / Ctrl+V để dán nhé.'); }
    }

    async function fetchThreadPost() {
      const url = document.getElementById('threadUrlInput').value.trim();
      if (!url) return alert('Vui lòng nhập link Threads!');
      const btn = document.getElementById('fetchBtn');
      btn.disabled = true; btn.textContent = 'Đang lấy...';
      document.getElementById('bottomStatus').textContent = 'Đang lấy bài viết từ Threads...';
      try {
        const res = await api('/api/webapp/fetch-thread', 'POST', {
          url,
          device_id: getDeviceId(),
          hide_author: document.getElementById('hideAuthorToggle').checked,
          card_theme: document.getElementById('darkCardToggle').checked ? 'dark' : 'light',
        });
        currentPost = res.post;
        renderPost();
        document.getElementById('bottomStatus').textContent = 'Đã lấy bài của @' + currentPost.thread_author;
        updateLivePreview();
      } catch (e) {
        if (e.status !== 402) alert(e.message);
        document.getElementById('bottomStatus').textContent = 'Lỗi: ' + e.message;
      } finally {
        btn.disabled = false; btn.textContent = 'Lấy bài';
      }
    }

    function estimateSeconds(text) {
      const words = (text || '').trim().split(/\s+/).filter(Boolean).length;
      const speed = parseFloat(document.getElementById('speedRange').value || '1.15');
      return Math.max(1.5, (words / 3.4) / speed + 0.6);
    }

    function updateEstimate() {
      if (!currentPost) return;
      const sec = Math.round(estimateSeconds(currentPost.thread_title || ''));
      const mm = Math.floor(sec / 60);
      const ss = Math.round(sec % 60).toString().padStart(2, '0');
      document.getElementById('selectionSummary').textContent = `Bài gốc · khoảng ${mm}:${ss}`;
    }

    function renderPost() {
      const box = document.getElementById('postContainer');
      box.replaceChildren();
      const mainEl = document.createElement('div');
      mainEl.className = 'cmt-item';
      mainEl.innerHTML = `<div class="cmt-avatar">${(currentPost.thread_author || 'T')[0].toUpperCase()}</div>
        <div class="cmt-body">
          <div class="cmt-meta"><span><span class="cmt-author">@${escapeHtml(currentPost.thread_author)}</span> · Bài gốc</span><span class="cmt-idx">1</span></div>
          <div class="cmt-text">${escapeHtml(currentPost.thread_title || '')}</div>
          <div class="cmt-stats"><span>❤️ ${currentPost.thread_likes || 0}</span></div>
        </div>`;
      box.appendChild(mainEl);

      updateEstimate();
    }

    function setBgMode(mode, btn) {
      bgMode = mode;
      document.querySelectorAll('.seg-btn').forEach(b => b.classList.remove('active'));
      if (btn) btn.classList.add('active');
      document.getElementById('bgPresetSelect').style.display = mode === 'preset' ? 'block' : 'none';
      document.getElementById('bgFileSelect').style.display = mode === 'file' ? 'block' : 'none';
    }

    function updateLivePreview() {
      const frame = document.getElementById('phoneFrame');
      const card = document.getElementById('previewCard');
      const ch = document.getElementById('previewChannel');
      const auth = document.getElementById('previewAuthor');
      const body = document.getElementById('previewBody');
      frame.classList.toggle('centered', document.getElementById('centerCardToggle').checked);
      card.classList.toggle('dark', document.getElementById('darkCardToggle').checked);
      ch.textContent = document.getElementById('channelWatermark').value.trim();
      const hide = document.getElementById('hideAuthorToggle').checked;
      if (currentPost) {
        auth.textContent = hide ? '@tác_giả' : '@' + (currentPost.thread_author || 'user');
        body.textContent = currentPost.thread_title || '';
      }
    }

    async function previewVoiceSample() {
      const raw = document.getElementById('voiceSelect').value;
      const [tts, voice] = raw.includes(':') ? [raw.split(':')[0], raw.split(':').slice(1).join(':')] : ['vieneu', raw];
      try {
        await api('/api/preview-voice', 'POST', { tts, voice, speed: parseFloat(document.getElementById('speedRange').value || '1.15') });
        const aud = document.getElementById('voiceSampleAudio');
        aud.style.display = 'block';
        aud.src = '/preview-voice.mp3?t=' + Date.now();
        aud.play();
      } catch (e) { alert(e.message); }
    }

    async function startRenderVideo() {
      const url = document.getElementById('threadUrlInput').value.trim();
      if (!url) return alert('Vui lòng nhập link Threads trước!');
      const rawVoice = document.getElementById('voiceSelect').value;
      const [tts, voice] = rawVoice.includes(':') ? [rawVoice.split(':')[0], rawVoice.split(':').slice(1).join(':')] : ['vieneu', rawVoice];
      const payload = {
        device_id: getDeviceId(),
        url,
        max_duration: Number(document.getElementById('maxDurationSelect').value),
        hook_style: document.getElementById('hookStyle').value,
        tts, voice,
        speed: parseFloat(document.getElementById('speedRange').value || '1.15'),
        ai_spellcheck_provider: document.getElementById('spellcheckToggle').checked ? 'gemini' : 'none',
        bg_video_preset: bgMode === 'preset' ? document.getElementById('bgPresetSelect').value : '',
        bg_video: bgMode === 'file' ? document.getElementById('bgFileSelect').value : '',
        card_theme: document.getElementById('darkCardToggle').checked ? 'dark' : 'light',
        layout: document.getElementById('centerCardToggle').checked ? 'center' : 'overlay',
        hide_author: document.getElementById('hideAuthorToggle').checked,
        bg_audio_preset: document.getElementById('bgAudioSelect').value,
        bg_volume: parseFloat(document.getElementById('bgVolRange').value || '28') / 100,
        video_goal: document.getElementById('videoGoalSelect').value,
        product_title: document.getElementById('qcProductTitle').value.trim(),
        product_pitch: document.getElementById('qcProductPitch').value.trim(),
        product_image: document.getElementById('qcProductImage').value.trim(),
      };
      if (payload.hook_style !== 'off' && payload.ai_spellcheck_provider === 'none')
        return alert('Bật AI sửa chính tả trong mục Lời đọc để dùng câu mở đầu AI.');
      const btn = document.getElementById('renderBtn');
      btn.disabled = true; btn.textContent = 'Đang render...';
      document.getElementById('bottomStatus').textContent = 'Đang tạo giọng đọc và render video...';
      try {
        await api('/api/webapp/render', 'POST', payload);
        pollRenderUntilDone();
      } catch (e) {
        btn.disabled = false; btn.textContent = '▶ Tạo video';
        if (e.status !== 402) alert(e.message);
      }
    }

    let _jobStartMs = 0;

    function estimateJobProgress(logs, mode) {
      const txt = (logs || []).join('\n');
      if (mode === 'research') {
        if (txt.includes('Saved ')) return { pct: 96, label: 'Đang lưu danh sách Trend...', est: '~1:30' };
        if (txt.includes('Inspecting #')) {
          const matches = txt.match(/Inspecting #(\d+)/g) || [];
          const n = matches.length;
          return { pct: Math.min(92, 62 + n * 3), label: `Đang đọc sâu bình luận bài #${n}...`, est: '~1:30' };
        }
        if (txt.includes('Found ')) return { pct: 60, label: 'Đã lọc ứng viên, chuẩn bị chấm điểm...', est: '~1:30' };
        if (txt.includes('Scanning ')) {
          const scans = (txt.match(/Scanning /g) || []).length;
          return { pct: Math.min(55, 22 + scans * 5), label: `Đang quét nguồn từ khóa (${scans})...`, est: '~1:30' };
        }
        return { pct: 15, label: 'Đang mở trình duyệt quét Trend...', est: '~1:30' };
      }
      if (txt.includes('Done! Video saved')) return { pct: 100, label: 'Hoàn tất!', est: '' };
      if (txt.includes('Music Agent') || txt.includes('Rendering final')) return { pct: 84, label: 'Đang ghép video & edit nhạc...', est: '~2:00' };
      if (txt.includes('Generating Vietnamese voiceover') || txt.includes('TTS') || txt.includes('chỉnh chính tả')) return { pct: 55, label: 'Đang tạo giọng đọc AI...', est: '~2:00' };
      if (txt.includes('Extracted post')) return { pct: 34, label: 'Đã lấy bài, chuẩn bị tạo giọng...', est: '~2:00' };
      if (txt.includes('Fetching Threads')) return { pct: 18, label: 'Đang lấy bài & chụp thẻ Threads...', est: '~2:00' };
      return { pct: 10, label: 'Đang khởi chạy...', est: '~2:00' };
    }

    function fmtElapsed(ms) {
      const s = Math.max(0, Math.floor(ms / 1000));
      return String(Math.floor(s / 60)).padStart(2, '0') + ':' + String(s % 60).padStart(2, '0');
    }

    function pollRenderUntilDone(modeHint = 'single') {
      if (statusPollTimer) clearInterval(statusPollTimer);
      _jobStartMs = Date.now();
      const pWrap = document.getElementById('bottomProgWrap');
      const pFill = document.getElementById('bottomProgFill');
      const pTxt = document.getElementById('bottomProgTxt');
      if (pWrap) pWrap.classList.add('active');

      statusPollTimer = setInterval(async () => {
        try {
          const st = await api('/api/status');
          const logs = st.logs || [];
          const prog = estimateJobProgress(logs, st.mode || modeHint);
          const elapsed = fmtElapsed(Date.now() - _jobStartMs);
          if (pFill) pFill.style.width = prog.pct + '%';
          if (pTxt) pTxt.textContent = `${prog.pct}% · ⏱️ ${elapsed}${prog.est ? ' / ' + prog.est : ''}`;
          document.getElementById('bottomStatus').textContent = prog.label;
          if (logs.length) {
            const box = document.getElementById('miniLogBox');
            if (box) { box.textContent = logs.slice(-8).join('\n'); box.scrollTop = box.scrollHeight; }
          }
          if (!st.running) {
            clearInterval(statusPollTimer); statusPollTimer = null;
            if (pFill) pFill.style.width = '100%';
            if (pTxt) pTxt.textContent = `100% · ⏱️ ${elapsed}`;
            setTimeout(() => { if (pWrap) pWrap.classList.remove('active'); }, 3500);
            const btn = document.getElementById('renderBtn');
            btn.disabled = false; btn.textContent = '▶ Tạo video';
            if (st.last_exit_code === 0) {
              if ((st.mode || modeHint) === 'research') {
                loadTrendsList();
                document.getElementById('bottomStatus').textContent = `✅ Đã quét xong Trend trong ${elapsed}!`;
              } else {
                const vList = await api('/api/videos');
                const latest = (vList.videos || [])[0];
                if (latest) {
                  const fname = latest.name || latest.filename || '';
                  lastRenderedVideoUrl = latest.url || ('/videos/' + encodeURIComponent(fname));
                  document.getElementById('watchVideoBtn').disabled = false;
                  playLastRenderedVideo();
                }
                document.getElementById('bottomStatus').textContent = `✅ Tạo video hoàn tất trong ${elapsed}!`;
              }
            } else {
              document.getElementById('bottomStatus').textContent = '❌ Tiến trình kết thúc với lỗi.';
            }
          }
        } catch {}
      }, 1500);
    }

    function playLastRenderedVideo() {
      if (!lastRenderedVideoUrl) return;
      const vid = document.getElementById('previewVideoPlayer');
      vid.style.display = 'block';
      vid.src = lastRenderedVideoUrl;
      vid.play();
      document.getElementById('previewModeTag').textContent = 'Video đã xuất';
    }

    // Trends & Auto Bot
    async function loadTrendsList() {
      try {
        const res = await api('/api/trends');
        const sel = document.getElementById('trendTopicSelect');
        if (sel && Array.isArray(res.topics) && res.topics.length) {
          const prev = sel.value || 'all';
          sel.innerHTML = '';
          res.topics.forEach(t => {
            const opt = document.createElement('option');
            opt.value = t.id;
            opt.textContent = t.label;
            if (t.id === prev) opt.selected = true;
            sel.appendChild(opt);
          });
        }
        const metaEl = document.getElementById('trendMetaInfo');
        const termsEl = document.getElementById('trendHotTerms');
        const box = document.getElementById('trendsListBox');
        const report = res.report || {};
        const items = report.items || report.trends || [];

        if (metaEl) {
          if (report.updated_at) {
            const dt = new Date(report.updated_at * 1000).toLocaleString('vi-VN');
            metaEl.innerHTML = `<b style="color:var(--text);">${escapeHtml(report.topic_label || 'Tổng hợp Trend')}</b> · Cập nhật: ${escapeHtml(dt)} · Đã quét <b>${report.total_scanned || 0}</b> bài VN, lọc top <b>${items.length}</b> bài hay nhất:`;
          } else {
            metaEl.textContent = 'Chưa có dữ liệu nghiên cứu. Chọn chủ đề rồi bấm "Quét Trend ngay".';
          }
        }

        if (termsEl) {
          const terms = report.hot_terms || [];
          termsEl.innerHTML = terms.length
            ? '<span style="font-size:12px;color:var(--muted);align-self:center;">Cụm từ hot:</span>' +
              terms.map(t => `<button type="button" class="trend-chip" onclick="applyTrendTerm('${escapeHtml(t)}')">${escapeHtml(t)}</button>`).join('')
            : '';
        }

        box.innerHTML = '';
        if (!items.length) {
          box.innerHTML = '<div class="panel-box" style="color:var(--muted);">Chưa có dữ liệu Trend. Bấm <b>Quét Trend ngay</b> để tìm bài hot mới nhất.</div>';
          return;
        }
        items.forEach((it, i) => {
          const card = document.createElement('div');
          card.className = 'trend-card';
          const scoreBadge = it.trend_score != null
            ? `<span class="trend-score-pill">Điểm Trend: ${it.trend_score}</span>`
            : `<span class="trend-score-pill">❤️ ${it.likes || 0} · 💬 ${it.replies || 0}</span>`;
          const reasonText = it.reason || `${(it.likes || 0).toLocaleString('vi-VN')} tim · ${(it.replies || 0).toLocaleString('vi-VN')} cmt`;
          const cTags = it.channel_tags;
          const tagHtml = (cTags && cTags.category_label) ? `
            <div class="trend-tags">
              <span class="trend-tag-cat">${escapeHtml(cTags.category_label)}</span>
              ${cTags.affiliate_fit ? `<span class="trend-tag-fit">${escapeHtml(cTags.affiliate_fit)}</span>` : ''}
              ${(cTags.recommended_tags || []).length ? `<span style="font-size:11.5px;color:var(--muted);font-family:ui-monospace,monospace;">${escapeHtml(cTags.recommended_tags.join(' '))}</span>` : ''}
            </div>` : '';
          const aff = it.affiliate_research;
          const affHtml = (aff && aff.primary_keyword) ? `
            <div style="padding:9px 11px;border-radius:9px;background:var(--panel);border:1px solid var(--border);font-size:12px;">
              <div><b>🛒 Gợi ý gắn Affiliate:</b> ${escapeHtml(aff.summary || aff.primary_keyword)}</div>
              <div style="margin-top:5px;display:flex;gap:8px;flex-wrap:wrap;align-items:center;">
                <span>Từ khoá: <code class="key-code">${escapeHtml(aff.primary_keyword)}</code></span>
                ${aff.shopee_url ? `<a class="btn" style="padding:3px 9px;font-size:11.5px;text-decoration:none;" href="${escapeHtml(aff.shopee_url)}" target="_blank">🛍️ Tìm Shopee</a>` : ''}
                ${aff.tiktok_search_url ? `<a class="btn" style="padding:3px 9px;font-size:11.5px;text-decoration:none;" href="${escapeHtml(aff.tiktok_search_url)}" target="_blank">🎵 Tìm TikTok</a>` : ''}
              </div>
            </div>` : '';
          card.innerHTML = `
            <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;">
              <b style="font-size:15px;">#${i + 1} @${escapeHtml(it.author || 'threads')}</b>
              ${scoreBadge}
            </div>
            <div class="trend-reason">✨ ${escapeHtml(reasonText)}</div>
            ${tagHtml}
            <div style="font-size:13.5px;line-height:1.55;white-space:pre-line;">${escapeHtml(it.title || it.text || '')}</div>
            ${affHtml}
            <div style="display:flex;gap:8px;flex-wrap:wrap;margin-top:4px;">
              <button class="btn btn-primary" onclick="quickRenderFromTrend('${escapeHtml(it.url)}')">🎬 Tạo video</button>
              <button class="btn" style="border-color:#ea580c;color:#f97316;background:rgba(234,88,12,0.08);" onclick='prepareQcFromTrend(${JSON.stringify(it.url)}, ${JSON.stringify((aff && (aff.vision_product_name || aff.primary_keyword)) || "")})'>📢 Làm Video Q/C (Bán hàng)</button>
              <button class="btn" onclick="loadTrendToCreator('${escapeHtml(it.url)}')">📥 Xem bài gốc</button>
              <a class="btn" style="text-decoration:none;" href="${escapeHtml(it.url)}" target="_blank">🔗 Mở trên Threads</a>
            </div>`;
          box.appendChild(card);
        });
      } catch {}
    }

    function loadTrendToCreator(url) {
      document.getElementById('threadUrlInput').value = url;
      switchTab('creator');
      fetchThreadPost();
    }

    function prepareQcFromTrend(url, productHint) {
      document.getElementById('threadUrlInput').value = url;
      const goalSel = document.getElementById('videoGoalSelect');
      if (goalSel) {
        goalSel.value = 'affiliate_reviews';
        const adv = goalSel.closest('details');
        if (adv) adv.open = true;
      }
      const titleEl = document.getElementById('qcProductTitle');
      if (titleEl && productHint) titleEl.value = productHint;
      switchTab('creator');
      fetchThreadPost();
      if (titleEl) {
        setTimeout(() => {
          titleEl.scrollIntoView({ behavior: 'smooth', block: 'center' });
          titleEl.focus();
        }, 250);
      }
      showToast('Đã chuyển sang chế độ Video Q/C (Bán hàng) — nhập tên/link SP rồi bấm Tạo video!', 'info');
    }

    async function quickRenderFromTrend(url) {
      try {
        const maxDur = parseInt(document.getElementById('maxDurationSelect')?.value || '120', 10);
        await api('/api/run', 'POST', {
          mode: 'single',
          url,
          device_id: getDeviceId(),
          max_duration: maxDur,
        });
        switchTab('creator');
        pollRenderUntilDone();
      } catch (e) { if (e.status !== 402) alert(e.message); }
    }

    function applyTrendTerm(term) {
      const el = document.getElementById('trendKeywords');
      if (el) {
        el.value = term;
        showToast('Đã chọn từ khóa: ' + term, 'info');
      }
    }

    async function runTrendResearch() {
      try {
        await api('/api/run', 'POST', {
          mode: 'research',
          device_id: getDeviceId(),
          topic: document.getElementById('trendTopicSelect').value || 'all',
          keywords: document.getElementById('trendKeywords').value.trim(),
          limit: parseInt(document.getElementById('trendLimitInput')?.value || '6', 10),
          feed: !!document.getElementById('trendIncludeFeed')?.checked,
        });
        document.getElementById('bottomStatus').textContent = 'Đang quét bài viết Trend mới trên Threads...';
        pollRenderUntilDone('research');
      } catch (e) { if (e.status !== 402) alert(e.message); }
    }

    async function runAutoBot() {
      try {
        await api('/api/run', 'POST', { mode: 'auto', device_id: getDeviceId() });
        document.getElementById('bottomStatus').textContent = 'Auto Bot đang tự động tìm bài hot & tạo video...';
        pollRenderUntilDone();
      } catch (e) { if (e.status !== 402) alert(e.message); }
    }

    async function scanRedditHot() {
      const btn = document.getElementById('scanRedditBtn');
      btn.disabled = true; btn.textContent = '⏳ Đang quét...';
      try {
        const res = await api('/api/reddit/scan', 'POST', {
          preset: document.getElementById('redditPresetSelect').value || 'confession',
          limit: 6,
        });
        const box = document.getElementById('redditListBox');
        box.innerHTML = '';
        const items = res.items || res.posts || [];
        if (!items.length) {
          box.innerHTML = '<div class="panel-box" style="color:var(--muted);">Không tìm thấy bài Reddit nào phù hợp.</div>';
          return;
        }
        items.forEach((it, idx) => {
          const card = document.createElement('div');
          card.className = 'trend-card';
          const textOrUrl = it.url || it.selftext || it.title || '';
          card.innerHTML = `
            <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;">
              <b>#${idx + 1} r/${escapeHtml(it.subreddit || 'reddit')}</b>
              <span class="badge">⬆️ ${it.score || 0} · 💬 ${it.num_comments || 0}</span>
            </div>
            <div style="font-weight:700;font-size:13.5px;">${escapeHtml(it.title || '')}</div>
            <div style="font-size:12.5px;color:var(--muted);">${escapeHtml((it.selftext || '').slice(0, 220))}...</div>
            <div><button class="btn btn-primary" onclick="document.getElementById('storyInputBox').value = ${JSON.stringify(textOrUrl)}; showToast('✅ Đã nạp bài Reddit vào khung kể chuyện!');">📥 Nạp vào ô kể chuyện</button></div>`;
          box.appendChild(card);
        });
      } catch (e) { showToast('❌ ' + e.message, 'err'); }
      finally { btn.disabled = false; btn.textContent = '🔍 Quét bài hot Reddit'; }
    }
    async function stopRunningJob() {
      await api('/api/stop', 'POST', {}).catch(() => {});
      document.getElementById('bottomStatus').textContent = 'Đã gửi lệnh dừng tiến trình.';
    }

    // Story
    async function runStoryVideo() {
      const story_input = document.getElementById('storyInputBox').value.trim();
      if (!story_input) return alert('Vui lòng nhập link hoặc nội dung câu chuyện!');
      try {
        await api('/api/run', 'POST', {
          mode: 'story',
          device_id: getDeviceId(),
          story_input,
          story_style: document.getElementById('storyStyleSelect').value,
          story_channel: document.getElementById('storyChannelSelect').value,
        });
        switchTab('creator');
        pollRenderUntilDone();
      } catch (e) { if (e.status !== 402) alert(e.message); }
    }

    // Videos Library
    function setVideoFilter(f) { currentVideoFilter = f; loadVideosList(); }
    async function loadVideosList() {
      try {
        const res = await api('/api/videos');
        const box = document.getElementById('videosGridBox');
        box.innerHTML = '';
        const getPlats = (v) => {
          const yt = Boolean(v.youtube_posted || (v.yt_upload && v.yt_upload.video_id));
          const tt = Boolean(v.tiktok_posted || (v.tt_upload && v.tt_upload.ok));
          const fb = Boolean(v.fb_upload && v.fb_upload.ok);
          return { yt, tt, fb, allThree: yt && tt && fb };
        };
        let list = res.videos || [];
        window._libraryVideos = list;
        if (currentVideoFilter === 'unpub') list = list.filter(v => !getPlats(v).allThree);
        if (currentVideoFilter === 'pub') list = list.filter(v => getPlats(v).allThree);
        list.slice(0, 40).forEach((v, vIdx) => {
          const fname = v.name || v.filename || '';
          const encName = encodeURIComponent(fname);
          const vurl = v.url || ('/videos/' + encName);
          const pState = getPlats(v);
          const hasYt = pState.yt;
          const hasTt = pState.tt;
          const hasFb = pState.fb;
          const posted = pState.allThree;
          const plats = [];
          if (hasYt) plats.push('YT');
          if (hasFb) plats.push('FB');
          if (hasTt) plats.push('TT');
          const statusTxt = posted
            ? `✅ Đã đăng đủ 3/3 (YT · FB · TT)`
            : (plats.length ? `⏳ Đã up ${plats.length}/3 (${plats.join(' · ')})` : '⏳ Chưa đăng');
          const ytBtnCls = hasYt ? 'btn btn-green' : 'btn';
          const fbBtnCls = hasFb ? 'btn btn-green' : 'btn';
          const ttBtnCls = hasTt ? 'btn btn-green' : 'btn';
          const card = document.createElement('div');
          card.className = 'vid-card';
          const thumbHtml = v.thumb_url
            ? `<img src="${v.thumb_url}" onclick="openPostKitModal('${encName}')" style="cursor:pointer;width:68px;height:110px;object-fit:cover;border-radius:8px;flex-shrink:0;border:1px solid var(--border);" />`
            : '';
          card.innerHTML = `
            <div style="display:flex;gap:10px;align-items:flex-start;">
              ${thumbHtml}
              <div style="flex:1;min-width:0;display:flex;flex-direction:column;gap:6px;">
                <div style="font-weight:700;font-size:13px;word-break:break-word;cursor:pointer;" onclick="openPostKitModal('${encName}')">${escapeHtml(v.title || fname)}</div>
                <div style="font-size:11.5px;color:${posted ? 'var(--green)' : 'var(--muted)'};font-weight:${posted ? '600' : '400'};">${v.size_mb || '?'} MB · ${statusTxt}</div>
                <div style="display:flex;gap:6px;flex-wrap:wrap;">
                  <button class="btn btn-primary" onclick="openPostKitModal('${encName}')">▶ Xem &amp; Chi tiết</button>
                  <button class="${ytBtnCls}" onclick="uploadVideoPlatform('youtube','${encName}', this)">${hasYt ? '✓ YT' : '▶️ YT'}</button>
                  <button class="${fbBtnCls}" onclick="uploadVideoPlatform('facebook','${encName}', this)">${hasFb ? '✓ FB' : '📘 FB'}</button>
                  <button class="${ttBtnCls}" onclick="toggleTikTokPublished('${encName}')" title="Đổi trạng thái TikTok (đã/chưa đăng tay)">${hasTt ? '✓ TT (Tay)' : '☑️ Đã đăng TT'}</button>
                  <button class="btn btn-danger" onclick="deleteLibraryVideo('${encName}')">🗑️</button>
                </div>
              </div>
            </div>`;
          box.appendChild(card);
        });
      } catch {}
    }

    let _detailZoom = 1;
    let _lightboxZoom = 1;

    function closeVideoDetailModal() {
      const vid = document.getElementById('detailVideoPlayer');
      if (vid) { try { vid.pause(); vid.src = ''; } catch {} }
      closeZoomLightbox();
      document.getElementById('postKitModal').classList.remove('open');
    }

    function setDetailVideoWidth(px) {
      const grid = document.getElementById('detailLayoutGrid');
      if (grid) grid.style.gridTemplateColumns = `${px}px 1fr`;
    }

    function toggleNativeFullscreen(vurl) {
      const vid = document.getElementById('detailVideoPlayer');
      if (vid) {
        const fn = vid.requestFullscreen || vid.webkitRequestFullscreen || vid.webkitEnterFullscreen;
        if (fn) {
          try {
            const p = fn.call(vid);
            if (p && typeof p.catch === 'function') p.catch(() => openZoomLightbox(vurl));
            return;
          } catch {}
        }
      }
      openZoomLightbox(vurl);
    }

    function openZoomLightbox(vurl) {
      const smallVid = document.getElementById('detailVideoPlayer');
      const curTime = smallVid ? smallVid.currentTime : 0;
      if (smallVid) smallVid.pause();
      const bigVid = document.getElementById('zoomLightboxVideo');
      bigVid.style.height = '85vh';
      bigVid.src = vurl;
      bigVid.currentTime = curTime;
      document.getElementById('videoZoomOverlay').classList.add('open');
      bigVid.play().catch(() => {});
    }

    function setLightboxSize(h) {
      const bigVid = document.getElementById('zoomLightboxVideo');
      if (bigVid) bigVid.style.height = h;
    }

    function closeZoomLightbox() {
      const bigVid = document.getElementById('zoomLightboxVideo');
      if (bigVid) { try { bigVid.pause(); bigVid.src = ''; } catch {} }
      document.getElementById('videoZoomOverlay').classList.remove('open');
    }

    function openPostKitModal(encName) {
      const fname = decodeURIComponent(encName);
      const v = (window._libraryVideos || []).find(x => (x.name || x.filename) === fname);
      if (!v) return;
      const pk = v.post_kit || {};
      const vurl = v.url || ('/videos/' + encName);
      document.getElementById('detailModalTitle').textContent = '🎬 ' + (v.title || fname);
      const box = document.getElementById('postKitModalBody');
      const copyField = (label, val) => {
        const safe = escapeHtml(val || '');
        const b64 = btoa(unescape(encodeURIComponent(val || '')));
        return `<div style="border:1px solid var(--border);border-radius:10px;padding:10px;background:var(--panel-2);">
          <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:5px;">
            <b>${label}</b>
            <button class="btn" style="padding:4px 9px;font-size:11.5px;" onclick="navigator.clipboard.writeText(decodeURIComponent(escape(atob('${b64}')))).then(()=>this.textContent='✅ Đã copy')">📋 Copy</button>
          </div>
          <div style="white-space:pre-wrap;word-break:break-word;line-height:1.45;color:var(--text);font-size:12.5px;">${safe || '<i style=\"color:var(--muted)\">Chưa có dữ liệu</i>'}</div>
        </div>`;
      };
      const hasYt = Boolean(v.youtube_posted || (v.yt_upload && v.yt_upload.video_id));
      const hasTt = Boolean(v.tiktok_posted || (v.tt_upload && v.tt_upload.ok));
      const hasFb = Boolean(v.fb_upload && v.fb_upload.ok);
      const posted = Boolean(v.any_posted || hasYt || hasTt || hasFb);
      box.innerHTML = `
        <div id="detailLayoutGrid" style="display:grid;grid-template-columns:clamp(240px, 28vw, 340px) 1fr;gap:18px;align-items:start;">
          <div style="display:flex;flex-direction:column;gap:8px;">
            <div style="position:relative;border-radius:14px;background:#000;overflow:hidden;display:flex;align-items:center;justify-content:center;">
              <video id="detailVideoPlayer" src="${vurl}" controls autoplay playsinline ondblclick="toggleNativeFullscreen('${vurl}')" style="width:100%;aspect-ratio:9/16;object-fit:contain;"></video>
              <button onclick="toggleNativeFullscreen('${vurl}')" title="Xem toàn màn hình" style="position:absolute;top:10px;left:10px;width:34px;height:34px;border-radius:999px;border:none;background:rgba(0,0,0,0.58);color:#fff;font-size:16px;cursor:pointer;display:flex;align-items:center;justify-content:center;backdrop-filter:blur(4px);">⤢</button>
            </div>
            <div style="display:flex;gap:6px;align-items:center;">
              <button class="btn btn-primary" style="padding:7px 12px;font-size:12.5px;width:100%;" onclick="toggleNativeFullscreen('${vurl}')">⤢ Toàn màn hình</button>
            </div>
            <div style="font-size:12px;color:var(--muted);word-break:break-all;">
              <b>File:</b> ${escapeHtml(fname)}<br/>
              <b>Dung lượng:</b> ${v.size_mb || '?'} MB · <b>Trạng thái:</b> ${posted ? '✅ Đã đăng' : '⏳ Chưa đăng'}
            </div>
            <div style="display:flex;flex-direction:column;gap:6px;">
              <button class="btn ${hasYt ? 'btn-green' : 'btn-primary'}" onclick="uploadVideoPlatform('youtube','${encName}', this)">${hasYt ? '✓ Đã upload YouTube' : '▶️ Đăng YouTube Shorts'}</button>
              <button class="btn ${hasFb ? 'btn-green' : 'btn-green'}" onclick="uploadVideoPlatform('facebook','${encName}', this)">${hasFb ? '✓ Đã upload Facebook' : '📘 Đăng Facebook Reels'}</button>
              <button class="btn ${hasTt ? 'btn-green' : 'btn-accent'}" onclick="toggleTikTokPublished('${encName}', true)">${hasTt ? '✓ Đã đăng TikTok (Bấm để hoàn tác)' : '☑️ Đánh dấu đã đăng TikTok (Tay)'}</button>
              <button class="btn" onclick="uploadVideoPlatform('tiktok','${encName}', this)">📱 Đẩy lên TikTok Studio</button>
              <button class="btn" onclick="openVideoInFolder('${encName}')">📂 Mở thư mục chứa video</button>
              <div style="display:grid;grid-template-columns:1fr 1fr;gap:6px;">
                <button class="btn" onclick="sendVideoToTelegram('${encName}')">✈️ Gửi Telegram</button>
                <button class="btn" onclick="regenVideoThumbnail('${encName}')">🖼️ Tạo lại Thumb</button>
                <button class="btn" onclick="remixVideoBg('${encName}')">🎨 Remix nền/nhạc</button>
                <button class="btn" onclick="researchVideoAffiliate('${encName}')">🛒 Research SP</button>
              </div>
              <div id="detailAffiliateBox" style="font-size:12px;color:var(--muted);"></div>
            </div>
          </div>
          <div style="display:flex;flex-direction:column;gap:10px;font-size:13px;min-width:0;">
            ${pk.recommended_label ? `<div style="padding:8px 12px;border-radius:10px;background:rgba(37,99,235,0.1);border:1px solid rgba(37,99,235,0.25);font-size:12.5px;word-break:break-word;"><b>🎯 Kênh đề xuất:</b> ${escapeHtml(pk.recommended_label)}<br/><span style="color:var(--muted);">${escapeHtml(pk.recommended_reason || '')}</span></div>` : ''}
            ${copyField('📱 Caption + Hashtag TikTok', pk.tiktok_caption || '')}
            ${copyField('▶️ Tiêu đề YouTube Shorts', pk.youtube_title || '')}
            ${copyField('▶️ Mô tả + Hashtag YouTube', pk.youtube_description || '')}
            ${copyField('📘 Nội dung + Hashtag Facebook Reels', pk.facebook_caption || '')}
            ${copyField('💬 Bình luận ghim gợi ý', pk.pinned_comment || '')}
          </div>
        </div>
      `;
      document.getElementById('postKitModal').classList.add('open');
    }

    let _uploadingKeys = new Set();

    function showToast(msg, kind = 'ok') {
      const box = document.getElementById('toastBox');
      if (!box) return;
      const el = document.createElement('div');
      el.className = 'toast-item ' + kind;
      el.textContent = msg;
      box.appendChild(el);
      setTimeout(() => { el.remove(); }, 4500);
    }

    async function uploadVideoPlatform(platform, encName, btnEl = null) {
      const name = decodeURIComponent(encName);
      const lockKey = platform + ':' + name;
      if (_uploadingKeys.has(lockKey)) return;
      _uploadingKeys.add(lockKey);
      const oldTxt = btnEl ? btnEl.textContent : '';
      if (btnEl) { btnEl.disabled = true; btnEl.textContent = '⏳ Đang đẩy...'; }
      const endpoint = platform === 'youtube' ? '/api/videos/youtube-upload' : (platform === 'tiktok' ? '/api/videos/tiktok-upload' : '/api/videos/facebook-upload');
      document.getElementById('bottomStatus').textContent = `Đang đẩy ${name} lên ${platform.toUpperCase()}...`;
      try {
        const res = await api(endpoint, 'POST', { name });
        if (res && res.async && platform === 'tiktok') {
          showToast(`⏳ Đang đẩy ${name} lên TikTok Studio chạy ngầm...`, 'info');
          const progWrap = document.getElementById('bottomProgWrap');
          const progFill = document.getElementById('bottomProgFill');
          const progTxt = document.getElementById('bottomProgTxt');
          if (progWrap) progWrap.classList.add('show');
          const t0 = Date.now();
          let fakePct = 15;
          const setPct = (p, msg) => {
            if (progFill) progFill.style.width = p + '%';
            if (progTxt) progTxt.textContent = `${p}% · ${Math.round((Date.now() - t0) / 1000)}s`;
            if (btnEl) btnEl.textContent = `⏳ Đang đẩy... ${p}%`;
            if (msg) document.getElementById('bottomStatus').textContent = msg;
          };
          setPct(15, `⏳ Đang mở TikTok Studio và tải ${name}...`);
          await new Promise((resolve, reject) => {
            const timer = setInterval(async () => {
              if (Date.now() - t0 > 240000) {
                clearInterval(timer);
                reject(new Error('Quá thời gian chờ TikTok Studio (4 phút). Vui lòng kiểm tra mục Bản nháp trên web.'));
                return;
              }
              try {
                const st = await api('/api/videos/tiktok-upload-status?name=' + encodeURIComponent(name));
                const srvPct = Number(st.percent || 0);
                fakePct = Math.min(92, Math.max(fakePct + 4, srvPct));
                if (st.status === 'running') {
                  setPct(fakePct, st.message || `⏳ Đang đẩy ${name} lên TikTok Studio... (${fakePct}%)`);
                } else if (st.status === 'done') {
                  clearInterval(timer);
                  setPct(100, `✅ Đã đẩy ${name} lên TikTok Studio (Bản nháp)!`);
                  resolve(st);
                } else if (st.status === 'error') {
                  clearInterval(timer);
                  reject(new Error(st.error || 'Upload TikTok Studio thất bại.'));
                }
              } catch {}
            }, 2500);
          });
          showToast(`✅ Đã đẩy ${name} lên TikTok Studio (Bản nháp) thành công!`, 'ok');
          if (btnEl) { btnEl.disabled = false; btnEl.textContent = '✅ Đã đẩy vào Nháp TikTok'; }
          setTimeout(() => { if (progWrap) progWrap.classList.remove('show'); }, 3000);
          loadVideosList();
          return;
        }
        showToast(`✅ Đã đẩy ${name} lên ${platform.toUpperCase()} thành công!`, 'ok');
        document.getElementById('bottomStatus').textContent = `✅ Đã đẩy ${name} lên ${platform.toUpperCase()}!`;
        if (btnEl) btnEl.textContent = `✅ Đã đăng ${platform.toUpperCase()}`;
        loadVideosList();
      } catch (e) {
        showToast('❌ ' + e.message, 'err');
        document.getElementById('bottomStatus').textContent = 'Lỗi upload: ' + e.message;
        if (btnEl) { btnEl.disabled = false; btnEl.textContent = oldTxt; }
      } finally {
        _uploadingKeys.delete(lockKey);
      }
    }

    async function toggleTikTokPublished(encName, reopenModal = false) {
      const name = decodeURIComponent(encName);
      try {
        const res = await api('/api/videos/mark-published', 'POST', { name, platform: 'tiktok' });
        showToast(res.tiktok_posted ? `✓ Đã đánh dấu Đã đăng TikTok: ${name}` : `↺ Đã chuyển về Chưa đăng TikTok: ${name}`, 'ok');
        await loadVideosList();
        if (reopenModal) openPostKitModal(encName);
      } catch (e) {
        showToast('❌ ' + e.message, 'err');
      }
    }

    async function syncYtToFb() {
      showToast('🔄 Đang đồng bộ video từ YouTube sang Facebook...', 'ok');
      try {
        const res = await api('/api/videos/sync-yt-to-fb', 'POST', { limit: 10 });
        showToast(res.message || '✅ Đã đồng bộ xong YT → FB!', 'ok');
        loadVideosList();
      } catch (e) { showToast('❌ ' + e.message, 'err'); }
    }

    async function reportTelegram() {
      try {
        const res = await api('/api/videos/report-telegram', 'POST', { filter: 'unposted' });
        showToast(res.ok ? '📨 Đã gửi báo cáo kho video qua Telegram!' : (res.error || 'Lỗi gửi báo cáo'), res.ok ? 'ok' : 'err');
      } catch (e) { showToast('❌ ' + e.message, 'err'); }
    }

    async function sendVideoToTelegram(encName) {
      const name = decodeURIComponent(encName);
      try {
        await api('/api/videos/send-telegram', 'POST', { name });
        showToast('✈️ Đã gửi video qua Telegram!', 'ok');
      } catch (e) { showToast('❌ ' + e.message, 'err'); }
    }

    async function regenVideoThumbnail(encName) {
      const name = decodeURIComponent(encName);
      try {
        await api('/api/videos/thumbnail', 'POST', { name });
        showToast('🖼️ Đã tạo lại Thumbnail mới!', 'ok');
        loadVideosList();
      } catch (e) { showToast('❌ ' + e.message, 'err'); }
    }

    async function remixVideoBg(encName) {
      const name = decodeURIComponent(encName);
      showToast('🎨 Đang đổi nền & nhạc mới cho video...', 'ok');
      try {
        await api('/api/videos/remix', 'POST', { name, audio_choice: 'auto', video_choice: 'auto' });
        showToast('✅ Đã Remix xong video mới!', 'ok');
        loadVideosList();
        openPostKitModal(encName);
      } catch (e) { showToast('❌ ' + e.message, 'err'); }
    }

    async function researchVideoAffiliate(encName) {
      const name = decodeURIComponent(encName);
      const box = document.getElementById('detailAffiliateBox');
      if (box) box.textContent = '⏳ Đang phân tích sản phẩm Affiliate...';
      try {
        const res = await api('/api/videos/affiliate', 'POST', { name });
        const aff = res.affiliate || res;
        if (box) box.innerHTML = `<div style="padding:8px;border:1px solid var(--border);border-radius:8px;background:var(--panel-2);margin-top:4px;"><b>🛒 Gợi ý SP:</b> ${escapeHtml(aff.primary_keyword || aff.category || JSON.stringify(aff))}</div>`;
      } catch (e) {
        if (box) box.textContent = '❌ ' + e.message;
      }
    }

    async function deleteLibraryVideo(encName) {
      const name = decodeURIComponent(encName);
      if (!confirm('Xoá video ' + name + '?')) return;
      await api('/api/videos/delete', 'POST', { name }).catch(e => alert(e.message));
      loadVideosList();
    }

    // Settings
    async function loadSettingsForm() {
      try {
        const cfg = await api('/api/config');
        document.getElementById('cfgAiKey').value = cfg.ai_spellcheck_api_key || '';
        document.getElementById('cfgPixabayKey').value = cfg.pixabay_api_key || '';
        document.getElementById('cfgTgToken').value = cfg.telegram_bot_token || '';
        document.getElementById('cfgTgChatId').value = cfg.telegram_chat_id || '';
        if (document.getElementById('cfgFbPageId')) document.getElementById('cfgFbPageId').value = cfg.fb_page_id || '';
        if (document.getElementById('cfgFbToken')) document.getElementById('cfgFbToken').value = cfg.fb_page_access_token || '';
      } catch {}
    }

    async function saveAdvancedSettings() {
      try {
        const cfg = await api('/api/config');
        cfg.ai_spellcheck_api_key = document.getElementById('cfgAiKey').value.trim();
        cfg.pixabay_api_key = document.getElementById('cfgPixabayKey').value.trim();
        cfg.telegram_bot_token = document.getElementById('cfgTgToken').value.trim();
        cfg.telegram_chat_id = document.getElementById('cfgTgChatId').value.trim();
        if (document.getElementById('cfgFbPageId')) cfg.fb_page_id = document.getElementById('cfgFbPageId').value.trim();
        if (document.getElementById('cfgFbToken')) cfg.fb_page_access_token = document.getElementById('cfgFbToken').value.trim();
        await api('/api/config', 'POST', cfg);
        alert('Đã lưu cài đặt thành công!');
      } catch (e) { alert(e.message); }
    }

    async function testFacebookConn() {
      await saveAdvancedSettings();
      try {
        const res = await api('/api/facebook/test', 'POST', {});
        alert(res.ok ? ('✅ Kết nối Facebook thành công: ' + (res.page_name || res.page_id || 'OK')) : (res.error || 'Lỗi kết nối Facebook'));
      } catch (e) { alert(e.message); }
    }

    async function startTelegramBotFromUi() {
      await api('/api/telegram/start', 'POST', {}).then(() => alert('Đã khởi động Telegram Bot!')).catch(e => alert(e.message));
    }
    async function connectYoutubeAuth() {
      try {
        const res = await api('/api/youtube/auth', 'POST', {});
        alert(res.ok ? ('✅ Đã kết nối YouTube: ' + (res.channel_title || 'OK')) : (res.error || 'Lỗi kết nối YouTube'));
      } catch (e) {
        alert(e.message);
      }
    }
    async function connectTiktokAuth() {
      await api('/api/tiktok/auth', 'POST', {}).then(() => alert('Đã mở cửa sổ đăng nhập TikTok Studio!')).catch(e => alert(e.message));
    }
    async function openResultsFolder() {
      await api('/api/open-results', 'POST', {}).catch(() => {});
    }
    async function openVideoInFolder(encName) {
      const name = decodeURIComponent(encName);
      await api('/api/open-results', 'POST', { name }).catch(() => {});
    }

    async function checkAppUpdate(manual = false) {
      const button = document.getElementById('checkUpdateBtn');
      if (button.disabled) return;
      button.disabled = true;
      button.textContent = 'Đang kiểm tra…';
      try {
        const result = await api('/api/app-update');
        if (result.error) {
          if (manual) alert(result.error);
          return;
        }
        if (result.available) {
          document.getElementById('updateVersion').textContent = result.latest;
          document.getElementById('updateNotes').textContent = result.notes || 'Có bản cập nhật mới.';
          document.getElementById('updateMachine').textContent = result.platform + ' · ' + result.architecture;
          document.getElementById('appUpdateModal').classList.add('open');
        } else if (manual) {
          alert('Bạn đang dùng bản mới nhất được công bố (' + result.current + ').');
        }
      } catch (error) {
        if (manual) alert('Không kiểm tra được cập nhật. Hãy thử lại sau.');
      } finally {
        button.disabled = false;
        button.textContent = 'Kiểm tra cập nhật';
      }
    }

    (function init() {
      const savedMode = localStorage.getItem('tvm_theme_mode') || 'light';
      setThemeMode(savedMode);
      refreshLicenseStatus();
      loadVoicesAndMedia();
      checkAppUpdate();
    })();
  </script>
</body>
</html>
"""

WEBAPP_HTML = WEBAPP_HTML.replace("__APP_VERSION__", APP_VERSION)
