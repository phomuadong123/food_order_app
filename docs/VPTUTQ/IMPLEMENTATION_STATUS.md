# Tiến độ triển khai VPTUTQ

## Baseline và source

- Bản `origin/vptutq` ban đầu là `b1a04f3b7aa636ed8d02e69852efcff10ff756c0`. Cây mã trùng với REQ42 `2c4134156ff32f257b216fa38f5cf5b5752c2f4e` và chứa REQ38–41 `7226a98517491748f673ab6a2b5b4d60adf32eff`.
- Source chính thức nằm tại `D:\bepan\food_order_app_vptutq`, nhánh `vptutq` tracking `origin/vptutq`. Thư mục Temp chỉ phục vụ chuyển mã và kiểm tra. Đã đối chiếu mã băm 43 tệp triển khai khi tiếp tục phiên. Tệp thử, script smoke và ảnh nằm ngoài repository.
- Baseline chứa các sửa lỗi backend QA về replay, duyệt/từ chối hủy và trường Phiên trong báo cáo tháng. Bản vá QA được tạo trên cây mã khác. Không chép working tree QA vào project mới.

## Môi trường và chức năng

- Docker Compose `vptutq` đang chạy trên `127.0.0.1:8085`. Site `vptutq.localhost` dùng Frappe 15.103.3 và MariaDB với database `vptutq`, hai Redis riêng, worker, scheduler, websocket, mạng và volume riêng. Bench đã cài app, migrate và build thành công.
- Giữ kiến trúc đặt cơm, ví, duyệt, lịch sử và các luồng REQ38–42. Bổ sung nhận diện Văn phòng Tỉnh uỷ và điểm đăng nhập demo cho Vote. Mã QR thanh toán VNPT cũ đã được gỡ khỏi cây mã hiện hành.
- Đã triển khai danh mục cơ quan và khách mời, hội nghị nhiều ngày và nhiều bữa, danh sách mời có thông tin tại thời điểm lập, hộp tin Zalo giả lập, trang xác nhận riêng, lịch sử phản hồi và chốt suất, theo dõi phục vụ, tổng hợp số suất hằng ngày và xuất Excel.
- Nạp dữ liệu độc lập gồm 6 cơ quan, 24 khách mời, 4 hội nghị, các tài khoản mẫu, thực đơn, phiên ăn và ví mẫu. Hội nghị có mã `SMOKE-*` là dữ liệu phát sinh từ kiểm tra kỹ thuật trên site demo.

## Smoke test

| Hạng mục | Kết quả |
| --- | --- |
| Đăng nhập Admin và Văn phòng, mở workspace và danh mục hội nghị | Đạt trên Chrome |
| Xuất và nhập lại danh mục khách mời Excel | Đạt với 24 dòng |
| Tạo hội nghị, thêm khách, chống thêm trùng | Đạt |
| Gửi giả lập thành công, chưa liên kết và thất bại | Đạt |
| Mở link khách mời ở 390 px, lưu lựa chọn, khóa sửa sau chốt | Đạt |
| Cảnh báo khi còn khách chưa phản hồi và lưu chốt | Đạt |
| Mở lại, đổi hạn và giữ bản chốt trước | Đạt |
| Link xác nhận mẫu HN02, HN03, HN04 | Đạt, HN03 chỉ xem |
| Bếp xem số suất chốt, cập nhật tiến độ, bị từ chối khi mở chi tiết dành cho Văn phòng | Đạt |
| Người dùng đặt cơm mở Vote với cookie xác thực, mở trang ví và bị từ chối API quản lý hội nghị | Đạt |
| QA 8081, QA 8083 và demo 8085 | Cả ba trả HTTP 200 ở trang đăng nhập. Các container QA tiếp tục chạy |
| Source cũ | Git status khớp kiểm tra ban đầu, gồm bốn file chỉnh sửa và các tệp untracked hiện hữu |

## Phạm vi giai đoạn sau

- Zalo OA thật, xác minh liên kết qua API OA, chuyển khoản ngân hàng thật, triển khai Production, UAT và kiểm thử hồi quy toàn diện thuộc giai đoạn sau.
- Smoke test Vote xác nhận điểm vào, cookie, màn hình và quyền. Các biến thể phê duyệt, hoàn tác, giao dịch ví và OAuth Zalo thật chưa chạy lại toàn diện trên site mới.
- Ứng dụng hiện dùng image Frappe cục bộ đã có trên máy. Các dịch vụ và dữ liệu hoạt động trên project và site VPTUTQ riêng.
