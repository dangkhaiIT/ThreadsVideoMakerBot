# Triển khai Bot Telegram 24/7 lên Railway (hoặc Coolify / VPS)

`Dockerfile.railway` đã được tối ưu nhẹ (bỏ `torch`, `transformers`, `spacy`, `pywebview`) để build nhanh trên cloud và chạy thẳng **`threads_maker.py --telegram-bot`**.

> **Khuyến nghị trên cloud:** Trong `threads_auto.json`, đặt `"tts": "edgetts"` (nhẹ, nhanh, 0đ) và **luôn giữ khóa whitelist**:
> - `"telegram_public_mode": false`
> - `"telegram_allowed_chat_ids": ["5531918382"]`

## Bước 1 — Tạo project trên Railway
1. Đăng nhập https://railway.com → **New Project** → **Deploy from GitHub repo**.
2. Chọn repo **`dangkhaiIT/ThreadsVideoMakerBot`** (nhánh `master`).
3. Railway sẽ tự đọc `railway.json` và build bằng `Dockerfile.railway`.

## Bước 2 — Gắn Volume giữ dữ liệu bền
1. Trong service vừa tạo → tab **Volumes** → **Add Volume**.
2. Đặt **Mount Path**: **`/data`**.
3. Đưa các file cấu hình cá nhân vào `/data` (không bao giờ commit lên GitHub):
   - `/data/threads_auto.json` *(bot token, chat_id, whitelist, gemini key...)*
   - `/data/threads_auth.json` *(nếu có — cookie Threads)*
   - `/data/threads_tiktok_auth.json` *(nếu muốn đẩy nháp TikTok Studio)*
   - `/data/video_creation/data/youtube_token.json` *(nếu đăng YouTube Shorts)*

> Mẹo đưa file nhanh bằng Railway CLI: `railway shell` hoặc mở terminal container rồi paste/upload nội dung file vào `/data/`.

## Bước 3 — Khởi động & Kiểm tra log
1. Tab **Deployments** → **Redeploy**.
2. Xem **View Logs** thấy dòng:
   - `Telegram Bot @threads_trend_vn_bot đang lắng nghe lệnh & lịch quét hằng ngày...`
   - `Bảo mật whitelist đang bật — chỉ cho phép Chat ID: 5531918382`
3. **Tắt máy Mac hoàn toàn**, mở Telegram nhắn thử cho bot — bot vẫn chạy 24/7!

## Lưu ý
- **Không chạy cùng lúc** bot trên máy Mac và trên Railway với **cùng 1 token Telegram** (Telegram sẽ báo lỗi xung đột `getUpdates Conflict`).
- Sau này nếu chuyển sang **VPS Ubuntu + Coolify / Oracle Cloud Free**, chỉ cần chọn cùng file `Dockerfile.railway` là chạy y hệt!
