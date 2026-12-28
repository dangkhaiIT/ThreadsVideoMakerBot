# Hướng dẫn sử dụng Threads Video Studio v1.0.0

Ứng dụng tạo video ngắn tự động (TikTok, YouTube Shorts, Facebook Reels) từ bài viết Threads, Reddit và nội dung kể chuyện. Hỗ trợ chạy trên **macOS** và **Windows**.

---

## 1. Cài đặt & Mở ứng dụng
- **Trên macOS:** Click đúp vào file `run_desktop.command` (hoặc mở app `ThreadsVideo.app`).
- **Trên Windows:** Click đúp vào file `run_desktop.bat` (hoặc mở `ThreadsVideo.exe`).

---

## 2. Kích hoạt Bản quyền (Dùng thử 3 ngày / Mua Key)
1. Mở tab **🔑 Mua Key** trên thanh menu bên trái.
2. Nếu là lần đầu sử dụng trên máy: bấm **Kích hoạt Free 3 ngày** để trải nghiệm miễn phí toàn bộ tính năng trong 3 ngày.
3. Sau khi hết hạn 3 ngày dùng thử, bạn có thể chọn:
   - **Gói Thuê 30 ngày:** `49.000đ`
   - **Key Vĩnh viễn:** `499.000đ`
4. Bấm nút thanh toán để hiển thị **mã QR VietQR** -> quét QR chuyển khoản đúng nội dung `TVM...` -> hệ thống tự động cấp Key và mở khóa ứng dụng ngay sau vài giây.

---

## 3. Các tính năng chính

### 🎬 Tab Tạo video (Từ 1 Link Threads)
1. Copy link bài viết trên Threads (dạng `https://www.threads.com/@user/post/...`).
2. Dán vào ô nhập link -> bấm **Lấy bài**.
3. Tick chọn bài gốc và các bình luận muốn đưa vào video (hoặc bấm **Vừa đủ 1 phút**).
4. Tùy chỉnh ở cột giữa:
   - **Giọng đọc & Tốc độ:** Chọn giọng VieNeu AI / EdgeTTS, bấm **Nghe thử**.
   - **Nền video:** Tự xoay nền theo chủ đề, nền loang màu, hoặc chọn file video nền có sẵn.
   - **Giao diện thẻ:** Bật/tắt thẻ nền đen, đặt thẻ ở giữa khung, che tên người đăng, in mờ tên kênh.
   - **Nhạc nền & Âm lượng.**
5. Bấm **▶ Tạo video** và xem trước ngay ở cột bên phải.

### 🔥 Tab Săn Trend & Auto Bot
- Chọn chủ đề (*Tâm sự, Công sở, Học đường, Tình cảm, Mẹo vặt...*) và từ khóa -> bấm **Quét Trend ngay** để lọc ra các bài đang nhiều lượt tương tác nhất.
- Bấm **Chọn câu trong bài này** để chỉnh sửa chi tiết hoặc **Auto Bot** để máy tự động tìm và xuất video hàng loạt.

### 📖 Tab Kể chuyện
- Dán link bài Reddit/Facebook hoặc dán trực tiếp nội dung văn bản -> chọn phong cách hiển thị (**Thẻ nổi** hoặc **Phụ đề**) -> bấm **▶ Tạo Video Kể Chuyện**.

### 🎞️ Tab Kho Video
- Xem lại toàn bộ video đã tạo, lọc theo trạng thái **Chưa đăng / Đã đăng**, đẩy thẳng lên **YouTube Shorts, TikTok Studio, Facebook Reels**.

### ⚙️ Tab Cài đặt & Kết nối Kênh Đăng (YouTube • TikTok • Facebook)
- **YouTube Shorts (Token vĩnh viễn):**
  1. Tạo Project trên Google Cloud Console, bật **YouTube Data API v3**.
  2. Vào **OAuth consent screen** -> bấm **PUBLISH APP** (chuyển từ *Testing* sang *In production* để Token dùng **vĩnh viễn**, không bị hết hạn sau 7 ngày).
  3. Tạo OAuth Client ID (*Desktop app*), tải JSON đổi tên thành `client_secret.json` đặt vào thư mục gốc app -> vào **Cài đặt** bấm **Kết nối YouTube OAuth**.
- **TikTok Studio:** Vào **Cài đặt** bấm **Đăng nhập TikTok Studio** -> đăng nhập trên trình duyệt để lưu phiên tự động đẩy video lên TikTok.
- **Facebook Reels (Page Token vĩnh viễn):**
  1. Vào `developers.facebook.com` -> Graph API Explorer, cấp quyền `pages_show_list`, `pages_read_engagement`, `pages_manage_posts`.
  2. Vào **Access Token Debugger** bấm **Extend Access Token** (60 ngày), sau đó gọi `GET /me/accounts` trên Graph Explorer để lấy **Page Access Token** (loại này dùng **vĩnh viễn / Never expire**).
  3. Dán **Page ID** và **Page Token** vào tab **Cài đặt** -> bấm **Lưu & Kiểm tra Facebook**.
- **Gemini AI & Telegram Bot:** Gắn API Key Gemini (lấy miễn phí tại `aistudio.google.com`) và Token Telegram Bot từ `@BotFather` để nhận video tự động về điện thoại sau khi render xong.

---

## 4. Thông tin Liên hệ & Hỗ trợ (v1.0.0)
- **Zalo / Telegram:** `0967072159`
- **Facebook:** https://www.facebook.com/khaideptraivodoi
