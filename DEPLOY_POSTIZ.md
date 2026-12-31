# Tự host Postiz (Thay thế Buffer khi vượt 3 kênh miễn phí)

Tham khảo repo mã nguồn mở: https://github.com/gitroomhq/postiz-app

## Khi nào nên chuyển từ Buffer Free → Postiz?
- **Buffer Free:** Tối đa **3 kênh** & **10 bài chờ/kênh** (cực gọn cho 1 TikTok + 1 YouTube + 1 Fanpage).
- **Postiz tự host (trên VPS Ubuntu + Coolify / Oracle Cloud Free):**
  - Không giới hạn số kênh/tài khoản, không giới hạn số bài lên lịch.
  - Hỗ trợ TikTok, YouTube, Facebook Page, Threads, Instagram.
  - Có API để **`Toolmmo Hub Agent`** tự đẩy video thẳng lên nhiều kênh cùng lúc.

## Ghi chú triển khai gọn trên Coolify / VPS
1. **Không nên chạy Postiz trên Railway Hobby chung với container render video** (Postiz cần thêm Postgres + Redis, tốn RAM).
2. Khi lên **VPS Ubuntu (4 vCPU · 8 GB RAM)** hoặc **Oracle Cloud Always Free (4 OCPU · 24 GB RAM)** cài **Coolify**:
   - Tạo dịch vụ **Postiz** từ mẫu 1-click có sẵn trong Coolify.
   - Nối domain/SSL miễn phí.
   - Cắm các kênh TikTok / YouTube / FB Page / Threads vào 1 chỗ → lấy API key gắn vào `Toolmmo Hub Agent`.
