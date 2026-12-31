# Phát hành cập nhật

Ứng dụng kiểm tra release công khai mới nhất tại
https://github.com/dangkhaiIT/ThreadsVideoMakerBot/releases

1. Đổi APP_VERSION trong threads/app_update.py, ví dụ 1.0.2.
2. Build trên từng hệ điều hành. Mac Intel, Mac Apple Silicon và Windows cần bộ cài phù hợp.
3. Tạo GitHub Release với tag v1.0.2, viết ghi chú và đính kèm bộ cài có tên thể hiện hệ điều hành và kiến trúc.
4. Publish release chính thức. Draft và prerelease không được đề xuất cho khách.

Khách tải bộ cài, đóng app và thay phiên bản cũ. Giữ nguyên thư mục dữ liệu ThreadsVideoStudio.
Không đặt token GitHub trong ứng dụng. Nếu repository riêng tư, cần nguồn phát hành công khai riêng.
Bản app cũ chưa có chức năng cập nhật cần được gửi bản có chức năng này một lần.
