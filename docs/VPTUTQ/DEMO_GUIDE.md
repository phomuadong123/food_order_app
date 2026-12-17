# Hướng dẫn demo

Đăng nhập tại [localhost:8085/login](http://localhost:8085/login). Mỗi vai trò nên dùng cửa sổ trình duyệt riêng.

| Vai trò | Tên đăng nhập | Tên biến mật khẩu trong `deploy/vptutq/.env` |
| --- | --- | --- |
| Quản trị hệ thống | `Administrator` | `VPTUTQ_ADMIN_PASSWORD` |
| Cán bộ Văn phòng | `vanphong@vptutq.example` | `VPTUTQ_DEMO_PASSWORD` |
| Quản trị bếp | `bep@vptutq.example` | `VPTUTQ_DEMO_PASSWORD` |
| Người dùng đặt cơm | `datcom1@vptutq.example`, `datcom2@vptutq.example`, `datcom3@vptutq.example` | `VPTUTQ_DEMO_PASSWORD` |

Mở file `.env` trong VS Code trên máy demo để xem giá trị tương ứng. Tài khoản và mật khẩu này chỉ dùng cho site local.

1. Đăng nhập Văn phòng và mở [Quản lý cơm hội nghị](http://localhost:8085/com-hoi-nghi). Các tab danh mục chứa cơ quan và khách mời mẫu. `HN01` là bản nháp, `HN02` đang nhận xác nhận, `HN03` đã chốt, `HN04` trải qua nhiều bữa.
2. Mở hội nghị và xem bảng **Tin nhắn Zalo giả lập**. Chọn **Mở xác nhận** để mở link của khách mẫu. Có thể dùng [Danh sách URL mẫu](http://localhost:8085/api/method/food_order_app.conference.demo.sample_links) sau khi đăng nhập Văn phòng. URL mở trình duyệt ngay trên máy demo. Mở link trong cửa sổ ẩn danh để trình diễn vai trò khách mời.
3. Khi hội nghị đang nhận xác nhận, chọn từng bữa và lưu rồi xem số liệu trên màn hình Văn phòng. Chốt hội nghị để khóa sửa và cố định số suất. Hồ sơ `HN03` có thể dùng để trình diễn chế độ chỉ xem.
4. Đăng nhập bếp và mở [Tổng hợp phục vụ](http://localhost:8085/com-hoi-nghi#service) hoặc [Báo cáo, thống kê](http://localhost:8085/com-hoi-nghi#daily). Màn hình phục vụ hiển thị các bữa đã chốt và cho phép cập nhật tiến độ.
5. Đăng nhập người đặt cơm và mở [Đặt cơm hằng ngày](http://localhost:8085/dat-com-demo). Màn hình này cấp cookie phiên cho danh tính demo và chuyển đến Vote. Quản trị hệ thống xem [Workspace bếp](http://localhost:8085/app/food_order_app).
