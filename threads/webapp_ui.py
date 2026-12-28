from __future__ import annotations

WEBAPP_HTML = r"""<!DOCTYPE html>
<html lang="vi">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Threads Video — WebApp Tạo Video & Bản Quyền</title>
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
    .app-shell {
      display: flex;
      flex: 1;
      min-height: 0;
    }
    /* Sidebar */
    .sidebar {
      width: 78px;
      background: var(--panel);
      border-right: 1px solid var(--border);
      display: flex;
      flex-direction: column;
      align-items: center;
      padding: 14px 8px;
      gap: 10px;
      flex-shrink: 0;
    }
    .brand-logo {
      width: 42px;
      height: 42px;
      border-radius: 12px;
      background: linear-gradient(135deg, #0f172a, #1d4ed8);
      color: #fff;
      display: flex;
      align-items: center;
      justify-content: center;
      font-weight: 800;
      font-size: 16px;
      margin-bottom: 6px;
      letter-spacing: -0.5px;
    }
    .nav-btn {
      width: 62px;
      padding: 9px 4px;
      border: none;
      background: transparent;
      color: var(--muted);
      border-radius: 12px;
      cursor: pointer;
      display: flex;
      flex-direction: column;
      align-items: center;
      gap: 4px;
      font-size: 11px;
      font-weight: 600;
      transition: all 0.15s;
    }
    .nav-btn:hover { background: var(--panel-2); color: var(--text); }
    .nav-btn.active { background: var(--panel-2); color: var(--text); box-shadow: inset 0 0 0 1px var(--border); }
    .nav-btn .ico { font-size: 18px; line-height: 1; }
    .sidebar-spacer { flex: 1; }
    .license-pill {
      font-size: 10px;
      font-weight: 700;
      padding: 4px 6px;
      border-radius: 8px;
      text-align: center;
      width: 100%;
      cursor: pointer;
      border: 1px solid var(--border);
    }
    .license-pill.ok { background: rgba(22,163,74,0.12); color: var(--green); border-color: rgba(22,163,74,0.3); }
    .license-pill.warn { background: rgba(217,119,6,0.12); color: var(--amber); border-color: rgba(217,119,6,0.3); }
    .license-pill.bad { background: rgba(220,38,38,0.12); color: var(--red); border-color: rgba(220,38,38,0.3); }

    /* Main Workspace */
    .main-area {
      flex: 1;
      display: flex;
      flex-direction: column;
      min-width: 0;
      min-height: 0;
    }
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
    .topbar-right { display: flex; align-items: center; gap: 10px; font-size: 12px; color: var(--muted); }
    .badge {
      padding: 4px 10px;
      border-radius: 999px;
      font-size: 12px;
      font-weight: 600;
      border: 1px solid var(--border);
      background: var(--panel-2);
      color: var(--text);
    }
    .badge.green { background: rgba(22,163,74,0.12); color: var(--green); border-color: rgba(22,163,74,0.3); }
    .badge.red { background: rgba(220,38,38,0.12); color: var(--red); border-color: rgba(220,38,38,0.3); }

    /* Tab views */
    .tab-view { display: none; flex: 1; min-height: 0; padding: 14px; overflow: auto; }
    .tab-view.active { display: flex; flex-direction: column; }

    /* 3-column Creator Grid */
    .creator-grid {
      display: grid;
      grid-template-columns: 1.25fr 0.95fr 0.95fr;
      gap: 14px;
      flex: 1;
      min-height: 0;
    }
    @media (max-width: 1080px) {
      .creator-grid { grid-template-columns: 1fr; overflow: auto; }
      body { height: auto; overflow: auto; }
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

    /* Inputs & Buttons */
    .url-bar {
      display: flex;
      gap: 6px;
      margin-bottom: 10px;
    }
    .input, select {
      width: 100%;
      padding: 9px 11px;
      border: 1px solid var(--border);
      border-radius: 10px;
      background: var(--panel-2);
      color: var(--text);
      font-size: 13px;
      outline: none;
    }
    .input:focus, select:focus { border-color: var(--accent); }
    .btn {
      padding: 8px 13px;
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
    .btn:hover { opacity: 0.9; }
    .btn:active { transform: scale(0.98); }
    .btn:disabled { opacity: 0.45; cursor: not-allowed; }
    .btn-primary {
      background: var(--primary);
      color: var(--primary-text);
      border-color: var(--primary);
    }
    .btn-accent {
      background: var(--accent);
      color: #fff;
      border-color: var(--accent);
    }
    .btn-green {
      background: var(--green);
      color: #fff;
      border-color: var(--green);
    }

    .toolbar-row {
      display: flex;
      align-items: center;
      gap: 6px;
      flex-wrap: wrap;
      margin-bottom: 10px;
    }
    .comments-list {
      flex: 1;
      overflow-y: auto;
      display: flex;
      flex-direction: column;
      gap: 8px;
      padding-right: 4px;
    }
    .cmt-item {
      border: 1px solid var(--border);
      border-radius: 12px;
      padding: 10px 12px;
      display: flex;
      gap: 10px;
      cursor: pointer;
      background: var(--panel);
      transition: border-color 0.15s, background 0.15s;
    }
    .cmt-item.selected {
      border-color: var(--text);
      background: var(--panel-2);
    }
    .cmt-avatar {
      width: 34px;
      height: 34px;
      border-radius: 999px;
      background: #e5e7eb;
      display: flex;
      align-items: center;
      justify-content: center;
      font-weight: 700;
      font-size: 13px;
      color: #374151;
      flex-shrink: 0;
    }
    .cmt-body { flex: 1; min-width: 0; }
    .cmt-meta {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 6px;
      font-size: 12px;
      margin-bottom: 4px;
    }
    .cmt-author { font-weight: 700; }
    .cmt-idx {
      width: 20px;
      height: 20px;
      border-radius: 999px;
      background: var(--primary);
      color: var(--primary-text);
      font-size: 11px;
      font-weight: 700;
      display: inline-flex;
      align-items: center;
      justify-content: center;
    }
    .cmt-text {
      font-size: 13px;
      line-height: 1.45;
      white-space: pre-wrap;
      word-break: break-word;
    }
    .cmt-stats {
      margin-top: 6px;
      font-size: 11.5px;
      color: var(--muted);
      display: flex;
      gap: 12px;
    }

    /* Middle settings column */
    .settings-scroll {
      flex: 1;
      overflow-y: auto;
      display: flex;
      flex-direction: column;
      gap: 13px;
      padding-right: 4px;
    }
    .field-group label {
      display: block;
      font-size: 12px;
      font-weight: 600;
      color: var(--muted);
      margin-bottom: 5px;
    }
    .row-inline { display: flex; gap: 8px; align-items: center; }
    .seg-tabs {
      display: grid;
      grid-template-columns: repeat(3, 1fr);
      background: var(--panel-2);
      border: 1px solid var(--border);
      border-radius: 10px;
      padding: 3px;
      gap: 3px;
    }
    .seg-btn {
      border: none;
      background: transparent;
      color: var(--muted);
      font-size: 12px;
      font-weight: 600;
      padding: 6px 4px;
      border-radius: 8px;
      cursor: pointer;
    }
    .seg-btn.active {
      background: var(--panel);
      color: var(--text);
      box-shadow: 0 1px 3px rgba(0,0,0,0.08);
    }
    .toggle-row {
      display: flex;
      align-items: center;
      justify-content: space-between;
      padding: 4px 0;
      font-size: 13px;
      font-weight: 500;
    }
    .switch {
      position: relative;
      display: inline-block;
      width: 40px;
      height: 22px;
      flex-shrink: 0;
    }
    .switch input { opacity: 0; width: 0; height: 0; }
    .slider {
      position: absolute;
      cursor: pointer;
      inset: 0;
      background-color: #d1d5db;
      transition: .2s;
      border-radius: 999px;
    }
    .slider:before {
      position: absolute;
      content: "";
      height: 16px;
      width: 16px;
      left: 3px;
      bottom: 3px;
      background-color: white;
      transition: .2s;
      border-radius: 50%;
    }
    input:checked + .slider { background-color: var(--primary); }
    body.dark input:checked + .slider { background-color: var(--accent); }
    input:checked + .slider:before { transform: translateX(18px); }

    /* Right preview column */
    .preview-stage {
      flex: 1;
      display: flex;
      flex-direction: column;
      align-items: center;
      justify-content: center;
      min-height: 0;
    }
    .phone-frame {
      width: 100%;
      max-width: 280px;
      aspect-ratio: 9 / 16;
      border-radius: 18px;
      overflow: hidden;
      position: relative;
      background: linear-gradient(155deg, #0f172a 0%, #3b0764 55%, #1d4ed8 100%);
      box-shadow: 0 12px 30px rgba(0, 0, 0, 0.22);
      display: flex;
      flex-direction: column;
      padding: 18px 14px;
    }
    .phone-frame.centered { justify-content: center; }
    .phone-channel {
      text-align: center;
      font-size: 11px;
      font-weight: 700;
      color: rgba(255,255,255,0.55);
      margin-bottom: 8px;
      letter-spacing: 0.4px;
    }
    .preview-card {
      background: #ffffff;
      color: #111827;
      border-radius: 14px;
      padding: 12px 13px;
      box-shadow: 0 8px 24px rgba(0,0,0,0.28);
      font-size: 12px;
      line-height: 1.42;
    }
    .preview-card.dark {
      background: #18181b;
      color: #f4f4f5;
      border: 1px solid #27272a;
    }
    .preview-card-head {
      display: flex;
      align-items: center;
      gap: 7px;
      margin-bottom: 6px;
      font-weight: 700;
      font-size: 11.5px;
    }
    .preview-video {
      width: 100%;
      height: 100%;
      object-fit: cover;
      position: absolute;
      inset: 0;
      background: #000;
    }

    /* Bottom bar */
    .bottom-bar {
      height: 54px;
      background: var(--panel);
      border-top: 1px solid var(--border);
      display: flex;
      align-items: center;
      justify-content: space-between;
      padding: 0 18px;
      flex-shrink: 0;
      gap: 12px;
    }
    .bottom-status {
      font-size: 13px;
      color: var(--muted);
      white-space: nowrap;
      overflow: hidden;
      text-overflow: ellipsis;
    }
    .bottom-actions { display: flex; gap: 8px; align-items: center; }

    /* Billing & Admin Tabs */
    .page-container {
      max-width: 980px;
      width: 100%;
      margin: 0 auto;
      display: flex;
      flex-direction: column;
      gap: 16px;
    }
    .panel-box {
      background: var(--panel);
      border: 1px solid var(--border);
      border-radius: var(--radius);
      padding: 18px;
      box-shadow: var(--shadow);
    }
    .plans-grid {
      display: grid;
      grid-template-columns: repeat(3, 1fr);
      gap: 14px;
    }
    @media (max-width: 820px) {
      .plans-grid { grid-template-columns: 1fr; }
    }
    .plan-card {
      border: 1px solid var(--border);
      border-radius: 14px;
      padding: 16px;
      background: var(--panel-2);
      display: flex;
      flex-direction: column;
      gap: 10px;
    }
    .plan-card.highlight {
      border: 2px solid var(--accent);
      background: var(--panel);
    }
    .plan-price { font-size: 24px; font-weight: 800; }
    .plan-desc { font-size: 12.5px; color: var(--muted); line-height: 1.45; flex: 1; }

    table { width: 100%; border-collapse: collapse; font-size: 12.5px; }
    th, td { text-align: left; padding: 8px 10px; border-bottom: 1px solid var(--border); }
    th { color: var(--muted); font-weight: 600; }
    code.key-code {
      background: var(--panel-2);
      padding: 3px 7px;
      border-radius: 6px;
      border: 1px solid var(--border);
      font-family: ui-monospace, SFMono-Regular, monospace;
      font-weight: 700;
    }

    /* Modal */
    .modal-backdrop {
      position: fixed;
      inset: 0;
      background: rgba(0,0,0,0.5);
      display: none;
      align-items: center;
      justify-content: center;
      z-index: 999;
      padding: 16px;
    }
    .modal-backdrop.open { display: flex; }
    .modal-box {
      background: var(--panel);
      color: var(--text);
      border: 1px solid var(--border);
      border-radius: 16px;
      max-width: 460px;
      width: 100%;
      padding: 20px;
      box-shadow: 0 20px 50px rgba(0,0,0,0.3);
    }
  </style>
</head>
<body>
  <div class="app-shell">
    <!-- Sidebar -->
    <aside class="sidebar">
      <div class="brand-logo">TV</div>
      <button class="nav-btn active" onclick="switchTab('creator', this)">
        <span class="ico">🎬</span><span>Tạo video</span>
      </button>
      <button class="nav-btn" onclick="switchTab('voices', this)">
        <span class="ico">🎙️</span><span>Giọng đọc</span>
      </button>
      <button class="nav-btn" onclick="switchTab('billing', this)">
        <span class="ico">🔑</span><span>Mua Key</span>
      </button>
      <button class="nav-btn" onclick="switchTab('admin', this)">
        <span class="ico">⚙️</span><span>Quản trị</span>
      </button>

      <div class="sidebar-spacer"></div>
      <div id="sidebarLicensePill" class="license-pill warn" onclick="switchTab('billing')">Đang kiểm tra...</div>
      <button class="nav-btn" onclick="toggleTheme()" title="Đổi giao diện Sáng/Tối">
        <span class="ico">🌓</span><span>Giao diện</span>
      </button>
      <button class="nav-btn" onclick="window.location.href='/'" title="Mở Dashboard nâng cao">
        <span class="ico">🧰</span><span>Dashboard</span>
      </button>
    </aside>

    <div class="main-area">
      <!-- Topbar -->
      <header class="topbar">
        <div class="topbar-left">
          <span>Threads Video WebApp</span>
          <span class="badge" id="topPlanBadge">Đang tải bản quyền...</span>
        </div>
        <div class="topbar-right">
          <span id="deviceIdLabel">ID thiết bị: ...</span>
          <button class="btn" onclick="switchTab('billing')">Gia hạn / Nhập Key</button>
        </div>
      </header>

      <!-- TAB 1: CREATOR (3-COLUMN UI) -->
      <section id="tab-creator" class="tab-view active">
        <div class="creator-grid">
          <!-- Column 1: Threads Input & Comments -->
          <div class="card-col">
            <div class="col-header">
              <span>Threads Video</span>
              <span class="col-sub" id="selectionSummary">Chưa lấy bài viết</span>
            </div>
            <div class="url-bar">
              <input id="threadUrlInput" class="input" placeholder="Dán link bài viết Threads (https://www.threads.com/@.../post/...)" />
              <button class="btn" onclick="pasteUrl()">Dán</button>
              <button class="btn btn-primary" id="fetchBtn" onclick="fetchThreadPost()">Lấy bài</button>
            </div>
            <div class="toolbar-row">
              <button class="btn" onclick="selectOneMinute()">Vừa đủ 1 phút</button>
              <button class="btn" onclick="selectAllCards(true)">Chọn hết</button>
              <button class="btn" onclick="selectAllCards(false)">Bỏ hết</button>
              <select id="sortSelect" style="width:auto;margin-left:auto;" onchange="renderCardList()">
                <option value="top">Thứ tự gốc</option>
                <option value="likes">Nhiều tim nhất</option>
              </select>
            </div>
            <div id="commentsContainer" class="comments-list">
              <div style="text-align:center;color:var(--muted);padding:36px 16px;font-size:13px;">
                Dán link Threads ở trên rồi bấm <b>Lấy bài</b> để chọn các bình luận muốn đưa vào video.
              </div>
            </div>
          </div>

          <!-- Column 2: Customization -->
          <div class="card-col">
            <div class="col-header">
              <span>Tùy chỉnh</span>
            </div>
            <div class="settings-scroll">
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
                <span>Đọc tiếng Anh theo âm Việt</span>
                <label class="switch">
                  <input id="spellcheckToggle" type="checkbox" checked />
                  <span class="slider"></span>
                </label>
              </div>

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
                <label>Tên kênh, in mờ phía trên thẻ</label>
                <input id="channelWatermark" class="input" placeholder="Ví dụ: @chuyenthreads" oninput="updateLivePreview()" />
              </div>

              <div class="toggle-row">
                <span>Thẻ nền đen</span>
                <label class="switch">
                  <input id="darkCardToggle" type="checkbox" onchange="updateLivePreview()" />
                  <span class="slider"></span>
                </label>
              </div>

              <div class="toggle-row">
                <span>Đặt thẻ ở giữa khung</span>
                <label class="switch">
                  <input id="centerCardToggle" type="checkbox" onchange="updateLivePreview()" />
                  <span class="slider"></span>
                </label>
              </div>

              <div class="toggle-row">
                <span>Che tên người đăng</span>
                <label class="switch">
                  <input id="hideAuthorToggle" type="checkbox" checked onchange="updateLivePreview()" />
                  <span class="slider"></span>
                </label>
              </div>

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
          </div>

          <!-- Column 3: Live Preview -->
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
                  <div id="previewBody">
                    Dán link Threads và bấm "Lấy bài" để xem trước nội dung thẻ và tạo video nhanh chóng.
                  </div>
                </div>
                <video id="previewVideoPlayer" class="preview-video" controls style="display:none;"></video>
              </div>
            </div>
          </div>
        </div>
      </section>

      <!-- TAB 2: VOICES -->
      <section id="tab-voices" class="tab-view">
        <div class="page-container">
          <div class="panel-box">
            <h3 style="margin:0 0 8px;">Danh sách Giọng đọc AI có sẵn</h3>
            <p style="margin:0 0 14px;font-size:13px;color:var(--muted);">Chọn giọng bạn muốn sử dụng mặc định cho trình tạo video.</p>
            <div id="voicesGrid" style="display:grid;grid-template-columns:repeat(auto-fill,minmax(240px,1fr));gap:10px;"></div>
          </div>
        </div>
      </section>

      <!-- TAB 3: BILLING & LICENSE -->
      <section id="tab-billing" class="tab-view">
        <div class="page-container">
          <div class="panel-box">
            <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:12px;">
              <div>
                <h3 style="margin:0 0 4px;">Trạng thái Bản quyền</h3>
                <div id="licenseDetailText" style="font-size:13px;color:var(--muted);">Đang kiểm tra...</div>
              </div>
              <div style="display:flex;gap:8px;align-items:center;">
                <input id="activateKeyInput" class="input" style="width:240px;" placeholder="Nhập License Key (TVM...)" />
                <button class="btn btn-primary" onclick="activateKey()">Kích hoạt Key</button>
              </div>
            </div>
          </div>

          <div class="plans-grid">
            <div class="plan-card">
              <div style="font-weight:700;font-size:16px;">🎁 Dùng thử 7 ngày</div>
              <div class="plan-price">0đ <span style="font-size:13px;font-weight:500;color:var(--muted);">/ 7 ngày</span></div>
              <div class="plan-desc">
                Dùng thử miễn phí toàn bộ tính năng tạo video Threads trong 7 ngày đầu tiên (mỗi thiết bị 1 lần). Hết 7 ngày cần mua key để tiếp tục.
              </div>
              <button id="startTrialBtn" class="btn btn-primary" onclick="startFreeTrial()">Kích hoạt Free 7 ngày</button>
            </div>

            <div class="plan-card">
              <div style="font-weight:700;font-size:16px;">⚡ Thuê App 30 ngày</div>
              <div class="plan-price">49.000đ <span style="font-size:13px;font-weight:500;color:var(--muted);">/ 30 ngày</span></div>
              <div class="plan-desc">
                Sử dụng không giới hạn trong 30 ngày. Tự động cấp Key và mở khóa ngay sau khi chuyển khoản thành công.
              </div>
              <button class="btn btn-accent" onclick="createOrder('rent_30d')">Thanh toán 49.000đ</button>
            </div>

            <div class="plan-card highlight">
              <div style="font-weight:700;font-size:16px;">👑 Key Vĩnh viễn</div>
              <div class="plan-price">499.000đ <span style="font-size:13px;font-weight:500;color:var(--muted);">/ Trọn đời</span></div>
              <div class="plan-desc">
                Mua 1 lần dùng vĩnh viễn không cần gia hạn hàng tháng. Bao gồm toàn bộ cập nhật tính năng mới.
              </div>
              <button class="btn btn-green" onclick="createOrder('lifetime')">Mua Key Vĩnh viễn 499k</button>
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
                <div><b>Trạng thái:</b> <span id="ordStatus" class="badge">Chờ thanh toán</span></div>
                <div style="margin-top:12px;display:flex;gap:8px;flex-wrap:wrap;">
                  <button class="btn btn-primary" onclick="checkCurrentOrderStatus()">🔄 Kiểm tra đã nhận tiền</button>
                </div>
              </div>
            </div>
          </div>
        </div>
      </section>

      <!-- TAB 4: ADMIN KEY & ORDER MANAGEMENT -->
      <section id="tab-admin" class="tab-view">
        <div class="page-container">
          <div class="panel-box">
            <h3 style="margin:0 0 10px;">Quản trị Tạo Key & Duyệt Đơn hàng (Chủ Shop)</h3>
            <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center;margin-bottom:12px;">
              <input id="adminSecretInput" class="input" type="password" style="width:200px;" placeholder="Admin Secret (nếu có)" />
              <select id="adminGenPlan" style="width:180px;">
                <option value="trial_7d">Key 7 ngày (Free)</option>
                <option value="rent_30d">Key 30 ngày (49k)</option>
                <option value="lifetime">Key Vĩnh viễn (499k)</option>
              </select>
              <input id="adminGenCount" class="input" type="number" min="1" max="50" value="1" style="width:80px;" />
              <input id="adminGenNote" class="input" style="width:180px;" placeholder="Ghi chú khách hàng" />
              <button class="btn btn-primary" onclick="adminGenerateKeys()">+ Tạo Key</button>
              <button class="btn" onclick="loadAdminData()">↻ Tải lại</button>
            </div>
            <div id="adminNewKeys" style="margin-bottom:12px;font-size:13px;"></div>
            <h4 style="margin:12px 0 6px;">Đơn hàng thanh toán gần đây</h4>
            <div style="overflow-x:auto;">
              <table>
                <thead><tr><th>Mã CK</th><th>Gói</th><th>Số tiền</th><th>Trạng thái</th><th>Key cấp</th><th>Thao tác</th></tr></thead>
                <tbody id="adminOrdersBody"></tbody>
              </table>
            </div>
            <h4 style="margin:16px 0 6px;">Danh sách License Key</h4>
            <div style="overflow-x:auto;">
              <table>
                <thead><tr><th>Key</th><th>Gói</th><th>Trạng thái</th><th>Thiết bị</th><th>Hết hạn</th><th>Ghi chú</th></tr></thead>
                <tbody id="adminKeysBody"></tbody>
              </table>
            </div>
          </div>
        </div>
      </section>

      <!-- Bottom status bar -->
      <footer class="bottom-bar">
        <div id="bottomStatus" class="bottom-status">Sẵn sàng. Hãy dán link Threads và bấm Lấy bài.</div>
        <div class="bottom-actions">
          <button class="btn" onclick="openResultsFolder()">Mở thư mục</button>
          <button class="btn" id="watchVideoBtn" disabled onclick="playLastRenderedVideo()">Xem video</button>
          <button class="btn btn-primary" id="renderBtn" onclick="startRenderVideo()">▶ Tạo video</button>
        </div>
      </footer>
    </div>
  </div>

  <!-- Upgrade / Lock Modal -->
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

  <script>
    let currentPost = null;
    let selectedCommentIds = new Set();
    let includeMainPost = true;
    let bgMode = 'preset';
    let lastRenderedVideoUrl = '';
    let currentOrderId = '';
    let statusPollTimer = null;

    function getDeviceId() {
      const qs = new URLSearchParams(window.location.search);
      const hw = (qs.get('hw_id') || '').trim();
      if (hw) {
        localStorage.setItem('tvm_device_id', hw);
        return hw;
      }
      let id = localStorage.getItem('tvm_device_id');
      if (!id) {
        id = 'dev_' + Math.random().toString(36).slice(2, 10) + Date.now().toString(36);
        localStorage.setItem('tvm_device_id', id);
      }
      return id;
    }

    async function api(path, method = 'GET', body = null, extraHeaders = {}) {
      const opts = { method, headers: { 'Content-Type': 'application/json', ...extraHeaders } };
      if (body !== null) opts.body = JSON.stringify(body);
      const res = await fetch(path, opts);
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        const err = new Error(data.error || `HTTP ${res.status}`);
        err.status = res.status;
        err.data = data;
        throw err;
      }
      return data;
    }

    function toggleTheme() {
      document.body.classList.toggle('dark');
      localStorage.setItem('tvm_theme', document.body.classList.contains('dark') ? 'dark' : 'light');
    }

    function switchTab(name, btnEl = null) {
      document.querySelectorAll('.tab-view').forEach(el => el.classList.remove('active'));
      const target = document.getElementById('tab-' + name);
      if (target) target.classList.add('active');
      document.querySelectorAll('.sidebar .nav-btn').forEach(b => b.classList.remove('active'));
      if (btnEl) btnEl.classList.add('active');
      if (name === 'billing') refreshLicenseStatus();
      if (name === 'admin') loadAdminData();
    }

    function openLockModal(msg) {
      document.getElementById('lockModalMsg').textContent = msg || 'Tài khoản đã hết hạn dùng thử 7 ngày. Vui lòng mua gói 30 ngày (49k) hoặc Key Vĩnh viễn (499k).';
      document.getElementById('lockModal').classList.add('open');
    }
    function closeLockModal() {
      document.getElementById('lockModal').classList.remove('open');
    }

    async function refreshLicenseStatus() {
      const devId = getDeviceId();
      document.getElementById('deviceIdLabel').textContent = 'ID: ' + devId;
      try {
        const st = await api('/api/license/status?device_id=' + encodeURIComponent(devId));
        const pill = document.getElementById('sidebarLicensePill');
        const badge = document.getElementById('topPlanBadge');
        const detail = document.getElementById('licenseDetailText');
        const trialBtn = document.getElementById('startTrialBtn');

        if (st.active) {
          const leftTxt = st.is_lifetime ? 'Vĩnh viễn' : `Còn ${st.days_left} ngày ${st.hours_left}h`;
          pill.className = 'license-pill ok';
          pill.textContent = st.is_lifetime ? 'Vĩnh viễn' : `${st.days_left} ngày`;
          badge.className = 'badge green';
          badge.textContent = `${st.plan_label} (${leftTxt})`;
          detail.innerHTML = `Gói hiện tại: <b>${st.plan_label}</b> · Key: <code class="key-code">${st.key}</code> · Hạn: <b>${st.expires_at_text}</b>`;
          trialBtn.disabled = true;
          trialBtn.textContent = 'Đã kích hoạt';
        } else {
          pill.className = st.trial_eligible ? 'license-pill warn' : 'license-pill bad';
          pill.textContent = st.trial_eligible ? 'Chưa kích hoạt' : 'Hết hạn';
          badge.className = 'badge red';
          badge.textContent = st.trial_eligible ? 'Chưa kích hoạt (Free 7 ngày)' : 'Đã hết hạn dùng thử';
          detail.textContent = st.locked_reason || 'Chưa kích hoạt bản quyền.';
          trialBtn.disabled = !st.trial_eligible;
          trialBtn.textContent = st.trial_eligible ? 'Kích hoạt Free 7 ngày' : 'Đã dùng hết lượt Free';
        }
      } catch (e) {
        console.error(e);
      }
    }

    async function startFreeTrial() {
      try {
        await api('/api/license/start-trial', 'POST', { device_id: getDeviceId() });
        await refreshLicenseStatus();
        alert('Đã kích hoạt gói Dùng thử 7 ngày miễn phí thành công!');
      } catch (e) {
        alert(e.message);
      }
    }

    async function activateKey() {
      const key = document.getElementById('activateKeyInput').value.trim();
      if (!key) return alert('Vui lòng nhập mã Key!');
      try {
        await api('/api/license/activate', 'POST', { device_id: getDeviceId(), key });
        document.getElementById('activateKeyInput').value = '';
        await refreshLicenseStatus();
        alert('Kích hoạt License Key thành công!');
      } catch (e) {
        alert(e.message);
      }
    }

    async function createOrder(plan) {
      try {
        const ord = await api('/api/payment/create-order', 'POST', { device_id: getDeviceId(), plan });
        currentOrderId = ord.order_id;
        document.getElementById('paymentBox').style.display = 'block';
        document.getElementById('qrImage').src = ord.bank.qr_url;
        document.getElementById('ordPlanName').textContent = ord.plan_name;
        document.getElementById('ordAmount').textContent = Number(ord.amount_vnd).toLocaleString('vi-VN') + 'đ';
        document.getElementById('ordBankName').textContent = ord.bank.bank_id;
        document.getElementById('ordBankAcc').textContent = ord.bank.account_no;
        document.getElementById('ordBankOwner').textContent = ord.bank.account_name;
        document.getElementById('ordCode').textContent = ord.payment_code;
        document.getElementById('ordStatus').textContent = 'Chờ thanh toán';
        document.getElementById('ordStatus').className = 'badge';
        document.getElementById('paymentBox').scrollIntoView({ behavior: 'smooth' });
      } catch (e) {
        alert(e.message);
      }
    }

    async function checkCurrentOrderStatus() {
      if (!currentOrderId) return;
      try {
        const ord = await api('/api/payment/order-status?order_id=' + encodeURIComponent(currentOrderId));
        const stEl = document.getElementById('ordStatus');
        if (ord.status === 'paid') {
          stEl.textContent = 'Đã thanh toán · Key: ' + (ord.issued_key || '');
          stEl.className = 'badge green';
          await refreshLicenseStatus();
          alert('Thanh toán thành công! Key ' + ord.issued_key + ' đã được tự động kích hoạt.');
        } else {
          stEl.textContent = 'Chưa nhận được chuyển khoản (Pending)';
          stEl.className = 'badge';
        }
      } catch (e) {
        alert(e.message);
      }
    }

    async function loadVoicesAndMedia() {
      try {
        const vData = await api('/api/voices');
        const sel = document.getElementById('voiceSelect');
        const grid = document.getElementById('voicesGrid');
        sel.innerHTML = '';
        grid.innerHTML = '';
        const list = [];
        (vData.vieneu || []).forEach(v => list.push({ val: 'vieneu:' + v, label: 'VieNeu: ' + v }));
        list.push({ val: 'edgetts:vi-VN-HoaiMyNeural', label: 'Nữ (Hoài My - EdgeTTS)' });
        list.push({ val: 'edgetts:vi-VN-NamMinhNeural', label: 'Nam (Nam Minh - EdgeTTS)' });

        list.forEach(item => {
          const opt = document.createElement('option');
          opt.value = item.val;
          opt.textContent = item.label;
          if (item.val.includes('nho-ngot-ngao')) opt.selected = true;
          sel.appendChild(opt);

          const card = document.createElement('div');
          card.className = 'plan-card';
          card.innerHTML = `<div style="font-weight:700;font-size:13px;">${item.label}</div>
            <button class="btn" onclick="document.getElementById('voiceSelect').value='${item.val}'; switchTab('creator');">Chọn giọng này</button>`;
          grid.appendChild(card);
        });

        const mData = await api('/api/media');
        const bgFileSel = document.getElementById('bgFileSelect');
        bgFileSel.innerHTML = '<option value="">-- Chọn file video nền --</option>';
        (mData.videos || []).forEach(f => {
          const o = document.createElement('option');
          o.value = f;
          o.textContent = f;
          bgFileSel.appendChild(o);
        });
      } catch (e) {
        console.error(e);
      }
    }

    async function pasteUrl() {
      try {
        const text = await navigator.clipboard.readText();
        if (text) document.getElementById('threadUrlInput').value = text.trim();
      } catch {
        alert('Trình duyệt không cho đọc clipboard tự động, bạn dán Ctrl+V / Cmd+V giúp mình nhé.');
      }
    }

    async function fetchThreadPost() {
      const url = document.getElementById('threadUrlInput').value.trim();
      if (!url) return alert('Vui lòng nhập link Threads!');
      const btn = document.getElementById('fetchBtn');
      btn.disabled = true;
      btn.textContent = 'Đang lấy...';
      document.getElementById('bottomStatus').textContent = 'Đang lấy bài viết & bình luận từ Threads...';
      try {
        const res = await api('/api/webapp/fetch-thread', 'POST', {
          url,
          device_id: getDeviceId(),
          hide_author: document.getElementById('hideAuthorToggle').checked,
          card_theme: document.getElementById('darkCardToggle').checked ? 'dark' : 'light',
        });
        currentPost = res.post;
        includeMainPost = true;
        selectedCommentIds = new Set();
        selectOneMinute();
        document.getElementById('bottomStatus').textContent = `Đã lấy bài của @${currentPost.thread_author} và ${(currentPost.comments || []).length} bình luận.`;
        updateLivePreview();
      } catch (e) {
        if (e.status === 402 || e.status === 403) {
          openLockModal(e.message);
        } else {
          alert(e.message);
        }
        document.getElementById('bottomStatus').textContent = 'Lỗi: ' + e.message;
      } finally {
        btn.disabled = false;
        btn.textContent = 'Lấy bài';
      }
    }

    function getSortedComments() {
      if (!currentPost) return [];
      const arr = [...(currentPost.comments || [])];
      if (document.getElementById('sortSelect').value === 'likes') {
        arr.sort((a, b) => (b.comment_likes || 0) - (a.comment_likes || 0));
      }
      return arr;
    }

    function selectOneMinute() {
      if (!currentPost) return;
      selectedCommentIds = new Set();
      let estSec = estimateSeconds(currentPost.thread_title || '');
      for (const c of getSortedComments()) {
        const s = estimateSeconds(c.comment_body || '');
        if (estSec + s <= 62 || selectedCommentIds.size === 0) {
          selectedCommentIds.add(c.comment_id);
          estSec += s;
        }
      }
      renderCardList();
    }

    function selectAllCards(on) {
      if (!currentPost) return;
      selectedCommentIds = new Set();
      if (on) {
        (currentPost.comments || []).forEach(c => selectedCommentIds.add(c.comment_id));
      }
      renderCardList();
    }

    function estimateSeconds(text) {
      const words = (text || '').trim().split(/\s+/).filter(Boolean).length;
      const speed = parseFloat(document.getElementById('speedRange').value || '1.15');
      return Math.max(1.5, (words / 3.4) / speed + 0.6);
    }

    function updateEstimate() {
      if (!currentPost) return;
      const cmts = currentPost.comments || [];
      let sec = includeMainPost ? estimateSeconds(currentPost.thread_title || '') : 0;
      cmts.forEach(c => {
        if (selectedCommentIds.has(c.comment_id)) sec += estimateSeconds(c.comment_body || '');
      });
      const mm = Math.floor(sec / 60);
      const ss = Math.round(sec % 60).toString().padStart(2, '0');
      const totalItems = cmts.length + 1;
      const picked = selectedCommentIds.size + (includeMainPost ? 1 : 0);
      document.getElementById('selectionSummary').textContent = `Đã chọn ${picked}/${totalItems} · khoảng ${mm}:${ss}`;
    }

    function renderCardList() {
      const box = document.getElementById('commentsContainer');
      if (!currentPost) return;
      box.innerHTML = '';

      // Main post
      const mainEl = document.createElement('div');
      mainEl.className = 'cmt-item' + (includeMainPost ? ' selected' : '');
      mainEl.onclick = () => { includeMainPost = !includeMainPost; renderCardList(); updateLivePreview(); };
      mainEl.innerHTML = `
        <div class="cmt-avatar">${(currentPost.thread_author || 'T')[0].toUpperCase()}</div>
        <div class="cmt-body">
          <div class="cmt-meta">
            <span><span class="cmt-author">@${currentPost.thread_author}</span> · Bài gốc</span>
            <span class="cmt-idx">1</span>
          </div>
          <div class="cmt-text">${escapeHtml(currentPost.thread_title || '')}</div>
          <div class="cmt-stats"><span>❤️ ${currentPost.thread_likes || 0}</span></div>
        </div>`;
      box.appendChild(mainEl);

      const cmts = getSortedComments();
      cmts.forEach((c, idx) => {
        const isSel = selectedCommentIds.has(c.comment_id);
        const el = document.createElement('div');
        el.className = 'cmt-item' + (isSel ? ' selected' : '');
        el.onclick = () => {
          if (selectedCommentIds.has(c.comment_id)) selectedCommentIds.delete(c.comment_id);
          else selectedCommentIds.add(c.comment_id);
          renderCardList();
          updateLivePreview(c);
        };
        el.innerHTML = `
          <div class="cmt-avatar">${(c.comment_author || 'U')[0].toUpperCase()}</div>
          <div class="cmt-body">
            <div class="cmt-meta">
              <span class="cmt-author">@${escapeHtml(c.comment_author || 'user')}</span>
              <span class="cmt-idx">${idx + 2}</span>
            </div>
            <div class="cmt-text">${escapeHtml(c.comment_body || '')}</div>
            <div class="cmt-stats"><span>❤️ ${c.comment_likes || 0}</span></div>
          </div>`;
        box.appendChild(el);
      });
      updateEstimate();
    }

    function escapeHtml(s) {
      return String(s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;');
    }

    function setBgMode(mode, btn) {
      bgMode = mode;
      document.querySelectorAll('.seg-btn').forEach(b => b.classList.remove('active'));
      if (btn) btn.classList.add('active');
      document.getElementById('bgPresetSelect').style.display = mode === 'preset' ? 'block' : 'none';
      document.getElementById('bgFileSelect').style.display = mode === 'file' ? 'block' : 'none';
    }

    function updateLivePreview(focusComment = null) {
      const frame = document.getElementById('phoneFrame');
      const card = document.getElementById('previewCard');
      const ch = document.getElementById('previewChannel');
      const auth = document.getElementById('previewAuthor');
      const body = document.getElementById('previewBody');

      frame.classList.toggle('centered', document.getElementById('centerCardToggle').checked);
      card.classList.toggle('dark', document.getElementById('darkCardToggle').checked);
      ch.textContent = document.getElementById('channelWatermark').value.trim();

      const hide = document.getElementById('hideAuthorToggle').checked;
      if (focusComment) {
        auth.textContent = hide ? '@người_dùng' : '@' + (focusComment.comment_author || 'user');
        body.textContent = focusComment.comment_body || '';
      } else if (currentPost) {
        auth.textContent = hide ? '@tác_giả' : '@' + (currentPost.thread_author || 'user');
        body.textContent = currentPost.thread_title || '';
      }
    }

    async function previewVoiceSample() {
      const raw = document.getElementById('voiceSelect').value;
      const [tts, voice] = raw.includes(':') ? [raw.split(':')[0], raw.split(':').slice(1).join(':')] : ['vieneu', raw];
      try {
        await api('/api/preview-voice', 'POST', {
          tts,
          voice,
          speed: parseFloat(document.getElementById('speedRange').value || '1.15'),
        });
        const aud = document.getElementById('voiceSampleAudio');
        aud.style.display = 'block';
        aud.src = '/preview-voice.mp3?t=' + Date.now();
        aud.play();
      } catch (e) {
        alert(e.message);
      }
    }

    async function startRenderVideo() {
      const url = document.getElementById('threadUrlInput').value.trim();
      if (!url) return alert('Vui lòng nhập link Threads và bấm Lấy bài trước!');
      const rawVoice = document.getElementById('voiceSelect').value;
      const [tts, voice] = rawVoice.includes(':') ? [rawVoice.split(':')[0], rawVoice.split(':').slice(1).join(':')] : ['vieneu', rawVoice];

      const payload = {
        device_id: getDeviceId(),
        url,
        selected_comment_ids: Array.from(selectedCommentIds),
        tts,
        voice,
        speed: parseFloat(document.getElementById('speedRange').value || '1.15'),
        ai_spellcheck_provider: document.getElementById('spellcheckToggle').checked ? 'gemini' : 'none',
        bg_video_preset: bgMode === 'preset' ? document.getElementById('bgPresetSelect').value : '',
        bg_video: bgMode === 'file' ? document.getElementById('bgFileSelect').value : '',
        card_theme: document.getElementById('darkCardToggle').checked ? 'dark' : 'light',
        layout: document.getElementById('centerCardToggle').checked ? 'center' : 'overlay',
        hide_author: document.getElementById('hideAuthorToggle').checked,
        bg_audio_preset: document.getElementById('bgAudioSelect').value,
        bg_volume: parseFloat(document.getElementById('bgVolRange').value || '28') / 100,
        sort: document.getElementById('sortSelect').value,
      };

      const btn = document.getElementById('renderBtn');
      btn.disabled = true;
      btn.textContent = 'Đang render...';
      document.getElementById('bottomStatus').textContent = 'Đang tạo giọng đọc và render video...';

      try {
        await api('/api/webapp/render', 'POST', payload);
        pollRenderUntilDone();
      } catch (e) {
        btn.disabled = false;
        btn.textContent = '▶ Tạo video';
        if (e.status === 402 || e.status === 403) {
          openLockModal(e.message);
        } else {
          alert(e.message);
        }
      }
    }

    function pollRenderUntilDone() {
      if (statusPollTimer) clearInterval(statusPollTimer);
      statusPollTimer = setInterval(async () => {
        try {
          const st = await api('/api/status');
          const logs = st.logs || [];
          if (logs.length) {
            document.getElementById('bottomStatus').textContent = logs[logs.length - 1];
          }
          if (!st.running) {
            clearInterval(statusPollTimer);
            statusPollTimer = null;
            const btn = document.getElementById('renderBtn');
            btn.disabled = false;
            btn.textContent = '▶ Tạo video';
            if (st.last_exit_code === 0) {
              const vList = await api('/api/videos');
              const latest = (vList.videos || [])[0];
              if (latest) {
                lastRenderedVideoUrl = '/videos/' + encodeURIComponent(latest.filename);
                document.getElementById('watchVideoBtn').disabled = false;
                playLastRenderedVideo();
              }
              document.getElementById('bottomStatus').textContent = '✅ Tạo video hoàn tất và đã gửi qua Telegram!';
            }
          }
        } catch {}
      }, 2500);
    }

    function playLastRenderedVideo() {
      if (!lastRenderedVideoUrl) return;
      const vid = document.getElementById('previewVideoPlayer');
      vid.style.display = 'block';
      vid.src = lastRenderedVideoUrl;
      vid.play();
      document.getElementById('previewModeTag').textContent = 'Video đã xuất';
    }

    async function openResultsFolder() {
      await api('/api/open-results', 'POST', {}).catch(() => {});
    }

    // Admin functions
    function adminHeaders() {
      const sec = document.getElementById('adminSecretInput').value.trim();
      return sec ? { 'X-Admin-Secret': sec } : {};
    }
    async function adminGenerateKeys() {
      try {
        const res = await api('/api/admin/keys/generate', 'POST', {
          plan: document.getElementById('adminGenPlan').value,
          count: parseInt(document.getElementById('adminGenCount').value || '1', 10),
          note: document.getElementById('adminGenNote').value.trim(),
        }, adminHeaders());
        const keys = (res.keys || []).map(k => `<code class="key-code">${k.license_key}</code>`).join(' ');
        document.getElementById('adminNewKeys').innerHTML = 'Key vừa tạo: ' + keys;
        loadAdminData();
      } catch (e) {
        alert(e.message);
      }
    }
    async function adminConfirmOrder(orderId) {
      try {
        await api('/api/admin/orders/confirm', 'POST', { order_id: orderId }, adminHeaders());
        await loadAdminData();
        await refreshLicenseStatus();
      } catch (e) {
        alert(e.message);
      }
    }
    async function loadAdminData() {
      try {
        const res = await api('/api/admin/keys', 'GET', null, adminHeaders());
        const oBody = document.getElementById('adminOrdersBody');
        oBody.innerHTML = '';
        (res.orders || []).forEach(o => {
          const tr = document.createElement('tr');
          tr.innerHTML = `
            <td><code class="key-code">${o.payment_code}</code></td>
            <td>${o.plan_name}</td>
            <td>${Number(o.amount_vnd).toLocaleString('vi-VN')}đ</td>
            <td>${o.status === 'paid' ? '<span class="badge green">Đã thanh toán</span>' : '<span class="badge">Chờ TT</span>'}</td>
            <td>${o.issued_key ? `<code class="key-code">${o.issued_key}</code>` : '-'}</td>
            <td>${o.status !== 'paid' ? `<button class="btn btn-green" onclick="adminConfirmOrder('${o.order_id}')">Xác nhận đã thu tiền</button>` : 'Xong'}</td>`;
          oBody.appendChild(tr);
        });

        const kBody = document.getElementById('adminKeysBody');
        kBody.innerHTML = '';
        (res.keys || []).forEach(k => {
          const tr = document.createElement('tr');
          tr.innerHTML = `
            <td><code class="key-code">${k.license_key}</code></td>
            <td>${k.plan_name}</td>
            <td>${k.status}</td>
            <td>${k.bound_device_id || '-'}</td>
            <td>${k.expires_at_text || '-'}</td>
            <td>${escapeHtml(k.note || '')}</td>`;
          kBody.appendChild(tr);
        });
      } catch (e) {
        console.error(e);
      }
    }

    (function init() {
      if (localStorage.getItem('tvm_theme') === 'dark') document.body.classList.add('dark');
      refreshLicenseStatus();
      loadVoicesAndMedia();
    })();
  </script>
</body>
</html>
"""
