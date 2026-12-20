# Hướng dẫn Deploy ThreadsVideoMakerBot lên Server / Oracle Cloud (ARM64)

## 1. Chuẩn bị file cấu hình
1. Copy file mẫu:
   ```bash
   cp threads_auto.example.json threads_auto.json
   cp .env.example .env
   ```
2. Điền thông tin vào `.env` (hoặc `threads_auto.json`):
   - `THREADS_GUI_PASSWORD`: Mật khẩu đăng nhập Web GUI (bắt buộc nếu mở công khai ra Internet).
   - `GEMINI_API_KEY`: API key Gemini để viết lại nội dung & bình luận.
   - `TELEGRAM_BOT_TOKEN` & `TELEGRAM_CHAT_ID`: Token bot Telegram và Chat ID mặc định.
   - `REDDIT_CLIENT_ID` & `REDDIT_CLIENT_SECRET`: Khuyến nghị điền khi chạy trên VPS để không bị Reddit chặn `403`/`429`.
   - `THREADS_TIKTOK_HANDLE`, `THREADS_YOUTUBE_HANDLE`, `THREADS_BRAND_NAME`, `THREADS_OUTRO_SIGNATURE`: Tuỳ chỉnh tên kênh của bạn.

## 2. Chạy bằng Docker Compose (Khuyên dùng cho VPS Ubuntu ARM64/AMD64)
```bash
docker compose up -d --build
```
- Kiểm tra trạng thái: `curl http://127.0.0.1:4500/health`
- Truy cập Web GUI: `http://<IP-VPS>:4500` (nhập mật khẩu `THREADS_GUI_PASSWORD` nếu đã đặt).

## 3. Kết nối YouTube API v3 trên Server từ xa (Headless)
Do VPS không mở được trình duyệt trực tiếp, bạn kết nối YouTube bằng 2 bước:
1. Upload `youtube_client_secret.json` vào `video_creation/data/youtube_client_secret.json`.
2. Gọi `GET /api/youtube/auth_url` để lấy link Google OAuth → mở link trên trình duyệt máy cá nhân để cấp quyền → copy URL `http://localhost/?code=...` gửi vào `POST /api/youtube/exchange_code` (`{"code_or_url": "..."}`).

## 4. Cho nhiều người dùng chung qua Telegram
- Trong `threads_auto.json`, bật `"telegram_public_mode": true` để người khác nhắn trực tiếp cho Bot Telegram và nhận video về `chat_id` riêng của họ.
- Hoặc đặt `"telegram_public_mode": false` và liệt kê các ID được phép trong `"telegram_allowed_chat_ids": ["123456", "789012"]`.
