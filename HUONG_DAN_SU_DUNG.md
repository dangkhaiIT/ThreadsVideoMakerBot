# 🎬 Threads Video Maker — Hướng dẫn sử dụng đầy đủ

Công cụ tự động cào bài viết & top bình luận tiếng Việt từ **Threads** (`threads.com`), chụp ảnh từng card sắc nét (hỗ trợ nền trắng/tối bo góc đè lên video nền kiểu TikTok/Reels), đọc giọng tiếng Việt tự nhiên (VieNeu-TTS Offline + Voice Clone / EdgeTTS / Piper ONNX), chuẩn hoá chính tả & từ viết tắt trước khi đọc, ghép nhạc nền + video nền 9:16 và xuất ra file `.mp4` trong `results/threads/`.

Hỗ trợ cả **Web GUI** (`http://127.0.0.1:4500`), **Auto Bot**, **Trend Research Agent** và **Telegram Bot** điều khiển từ xa.

---

## 1. Cài đặt ban đầu (cho máy mới / clone từ GitHub)

### Yêu cầu
- Python **3.10+** (khuyên dùng `.venv`)
- `ffmpeg` cài sẵn trên máy (`brew install ffmpeg` trên macOS)
- Trình duyệt Chromium của Playwright

### Các bước cài đặt
```bash
git clone https://github.com/dangkhaiIT/<ten-repo>.git
cd <ten-repo>

python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
playwright install chromium
```

### Tạo file cấu hình cá nhân
File cấu hình cá nhân (`threads_auto.json`) và cookie đăng nhập (`threads_auth.json`) **không** được đưa lên GitHub vì lý do bảo mật. Khi clone về máy mới, bạn copy file mẫu:
```bash
cp threads_auto.example.json threads_auto.json
```
Sau đó mở Web GUI để điền API Key / Token hoặc chỉnh trực tiếp `threads_auto.json`.

---

## 2. Cách chạy nhanh hằng ngày (macOS)

Trong thư mục dự án có sẵn 2 file nhấp đúp (`.command`):

1. **Mở Giao diện Web (`http://127.0.0.1:4500`)**:
   - Nhấp đúp [Run_Threads_GUI.command](Run_Threads_GUI.command) hoặc chạy:
     ```bash
     .venv/bin/python threads_gui.py
     ```
2. **Chạy Bot Telegram lắng nghe độc lập (tuỳ chọn)**:
   - Nhấp đúp [Run_Telegram_Bot.command](Run_Telegram_Bot.command) hoặc chạy:
     ```bash
     .venv/bin/python -u threads_maker.py --telegram-bot
     ```
   - Khi bấm tạo video từ Telegram, tiến trình & nhật ký được ghi dùng chung sang `video_creation/data/telegram_bot.log` và `video_creation/data/telegram_state.json`, nên Web GUI sẽ **tự hiển thị log trực tiếp** và tự làm mới danh sách **🎥 Video đã tạo**.

---

## 3. Đăng nhập Threads (để cào được nhiều bài & comment nhất)

- **Cách nhanh nhất (dán Cookie / `sessionid` — tránh CAPTCHA)**:
  1. Đăng nhập sẵn `https://www.threads.com` trên Chrome cá nhân.
  2. Mở DevTools (`Option + Cmd + I`) → tab **Application** → **Cookies** → `https://www.threads.com` → copy giá trị dòng `sessionid` (hoặc export JSON bằng extension *Cookie-Editor*).
  3. Trên Web GUI bấm nút **🍪 Dán Cookie** (góc trên bên phải thanh công cụ) → dán giá trị vừa copy → bấm **Lưu Cookie**.
- Hệ thống sẽ lưu phiên vào `threads_auth.json` (tự nhận diện trạng thái `🟢 Đã lưu phiên Threads`).

---

## 4. Các chế độ hoạt động trên Web GUI (`threads_gui.py`)

### Tab 1: 🔗 Tạo từ 1 Link
- Dán link bài viết Threads (vd: `https://www.threads.com/@user/post/...`) → bấm **▶ Tạo Video từ Link**.

### Tab 2: 🤖 Auto Bot (Tự tìm bài hot)
- Tự động quét theo **từ khoá tiếng Việt**, tài khoản theo dõi, hoặc trang chủ Threads (`feed`).
- Tự lọc bỏ bài ngoại ngữ (`vietnamese_only`), bài chứa từ cấm (`blocked_words`), bài dưới ngưỡng tim/comment (`min_likes`, `min_replies`) và tránh trùng các bài đã dựng trong `video_creation/data/threads_done.json`.

### Tab 3: 🔥 Nghiên cứu Trend & Telegram Bot
- **Trend Agent**: Quét & chấm điểm độ sâu bình luận (`score_comment_for_video`) theo 7 nhóm chủ đề:
  - `all`: Tổng hợp đang Hot (Việt Nam)
  - `tam_su`: Tâm sự & Chữa lành
  - `tinh_yeu`: Tình yêu & First Date
  - `cong_so`: Đi làm & Công sở
  - `tai_chinh`: Nhà trọ & Tài chính
  - `gen_z`: Trend Gen Z & Hỏi đáp
  - `goc_nhin`: Góc nhìn & Tranh luận
- Cho phép bấm **🎬 Tạo Video Bài Này** ngay trên web hoặc đẩy danh sách gợi ý sang **Telegram Bot**.

---

## 5. Cài đặt Video, Giọng đọc & AI sửa chính tả

Trong mục **⚙️ Cài đặt Video chung** trên Web GUI (nhớ bấm **💾 Lưu mặc định** sau khi chỉnh):

- **Bố cục Video (`layout`)**:
  - `overlay`: Thẻ bài viết & comment bo góc đè trực tiếp lên video nền toàn màn hình 9:16 (kiểu TikTok/Reels).
  - `split`: Chia đôi trên/dưới kiểu Reel.
- **Giao diện thẻ (`card_theme`)**:
  - `light`: Nền sáng chữ đen dễ đọc.
  - `dark`: Nền tối chữ trắng.
- **Video nền (`bg_video` / `bg_video_preset`)**:
  - Chọn **🍳 Nấu ăn ASMR (tự tìm nhiều clip)**, **☕ Pha chế / Cafe chill**, **🧼 Cắt ghép / ASMR** để tool tự tìm, tải và xoay vòng nhiều video nền sạch từ YouTube/Shorts (`yt-dlp`), hoặc bấm **⬇ Tải mẫu** ngay trên Web GUI.
  - Hoặc dán trực tiếp link TikTok / YouTube (vd: link video nấu ăn TikTok) hay chọn thư mục video có sẵn vào ô **Video nền**.
- **Giọng đọc (TTS)**:
  - **VieNeu-TTS Offline (0 giới hạn, hỗ trợ Clone Voice)**: Chạy trực tiếp trên máy không cần API Key; tích hợp sẵn giọng clone `Nhỏ Ngọt Ngào` (`clone:nho-ngot-ngao`), `Thanh Khuê` và các giọng đọc sẵn như `Mỹ Duyên`, `Trúc Ly`... Bạn chỉ cần thả file mẫu `.wav`/`.mp3` (`3–10 giây`, kèm file `.txt` lời thoại cùng tên nếu muốn chuẩn hơn) vào thư mục `assets/voice_clones/` là có thể chọn clone ngay trên Web GUI.
  - Hoặc dùng **EdgeTTS** (`vi-VN-HoaiMyNeural` / `vi-VN-NamMinhNeural`) — miễn phí, ổn định, nhanh.
- **Chuẩn hoá từ viết tắt & AI sửa chính tả trước khi đọc TTS**:
  - Tự động dịch teencode/viết tắt phổ biến qua `utils/vi_slang.json` & `utils/vi_text.py` (vd: `ko` → `không`, `đc` → `được`, `mng` → `mọi người`, `nam9`/`nữ9` → `nam chính`/`nữ chính`, `=)))` → bỏ ký tự thừa).
  - Nếu bật **AI sửa chính tả** (`gemini` / `groq` / `openai` / `ollama`) và dán API Key, câu chữ sẽ được chỉnh đúng dấu & chính tả theo ngữ cảnh trước khi đọc voice (ảnh chụp thẻ bài viết vẫn giữ nguyên bản gốc).

---

## 6. Lệnh Telegram Bot

Sau khi dán `telegram_bot_token` vào cấu hình và bật Bot (`Run_Telegram_Bot.command` hoặc nút **▶ Bật Bot Lắng Nghe**):

- `/start` hoặc `/help`: Kết nối & xem hướng dẫn lệnh.
- `/trend`: Quét chủ đề mặc định và gửi các thẻ bài kèm nút **🎬 Tạo Video & Gửi về đây** / **⏭️ Bỏ qua**.
- `/trend tinhyeu`, `/trend tamsu`, `/trend congso`, `/trend taichinh`, `/trend genz`, `/trend gocnhin`: Quét nhanh theo chủ đề.
- `/trend <từ khoá>`: Quét chính xác theo từ khoá bất kỳ bạn nhắn.
- **Dán trực tiếp link `https://www.threads.com/...`**: Bot tự dựng video và gửi lại file `.mp4` kèm caption + hashtag TikTok viết sẵn.

*(Chế độ `telegram_public_mode: true` cho phép ai nhắn tới Bot cũng dùng được; tắt chế độ này và điền `telegram_chat_id` / `telegram_allowed_chat_ids` để giới hạn chỉ riêng bạn dùng).*

---

## 7. Chạy bằng dòng lệnh (CLI)

```bash
# Tạo video từ 1 link
.venv/bin/python threads_maker.py "https://www.threads.com/@user/post/<id>" --layout overlay --card-theme light

# Chạy Auto Bot theo threads_auto.json
.venv/bin/python threads_maker.py --auto

# Quét Trend Agent theo chủ đề
.venv/bin/python threads_maker.py --research --topic tinh_yeu --research-limit 6

# Đẩy Trend qua Telegram một lần rồi thoát
.venv/bin/python threads_maker.py --push-telegram

# Chạy Telegram Bot lắng nghe liên tục
.venv/bin/python -u threads_maker.py --telegram-bot
```
