# Hướng dẫn demo cơm hội nghị

Mỗi link cấp phiên Vote cho một danh tính Zalo mẫu trên localhost 8085. Dùng các hồ sơ trình duyệt riêng hoặc lần lượt mở link để đổi danh tính trong cùng trình duyệt.

| Màn hình | Link trực tiếp |
| --- | --- |
| Quản lý bằng Zalo quản trị | [Quản lý cơm hội nghị](http://localhost:8085/api/method/food_order_app.conference.demo.open_conference?identity=admin) |
| Tạo phiên bằng Zalo quản trị | [Tạo phiên Vote](http://localhost:8085/api/method/food_order_app.conference.demo.open_conference?identity=admin&page=create) |
| Vote bằng Zalo khách mời | [Vote khách mời HN05](http://localhost:8085/api/method/food_order_app.conference.demo.open_conference?identity=guest&page=vote) |
| Vote bằng Zalo quản trị | [Vote quản trị HN05](http://localhost:8085/api/method/food_order_app.conference.demo.open_conference?identity=admin&page=vote) |
| Vote bằng Zalo quản trị bếp | [Vote quản trị bếp HN05](http://localhost:8085/api/method/food_order_app.conference.demo.open_conference?identity=kitchen&page=vote) |
| Tổng hợp số suất đã chốt | [Tổng hợp phục vụ](http://localhost:8085/api/method/food_order_app.conference.demo.open_conference?identity=kitchen&page=service) |

1. Mở link tạo phiên. Nhập thông tin, các bữa ăn, mốc bắt đầu đăng ký và hạn xác nhận. Tìm người dùng theo họ tên, chức vụ hoặc cơ quan. Dùng **Xem người đã chọn** để rà soát và lưu bản nháp.
2. Chọn **Mở đăng ký** rồi **Gửi tất cả**. Mục **Tin nhắn Zalo giả lập** lưu Zalo User ID, nội dung, trạng thái và link riêng. Có thể gửi khách mới, nhắc người chưa phản hồi đủ và gửi link theo dõi cho quản trị và bếp.
3. Mở link cá nhân bằng một hồ sơ trình duyệt khác. Chọn tham gia hoặc không tham gia theo từng bữa và lưu. Khách mời Demo 01 có hồ sơ Zalo xác minh quan tâm OA và tham gia bằng danh tính này.
4. Mở Vote bằng Zalo quản trị để xem thống kê, lọc khách và xuất Excel. **Chốt danh sách** khóa tự đăng ký và lưu số suất từng bữa. **Mở lại** yêu cầu lý do và hạn còn hiệu lực, trước khi bếp bắt đầu phục vụ.
5. Mở **Tổng hợp phục vụ** bằng Zalo bếp để xem số suất đã chốt và cập nhật tiến độ. `HN01` là bản nháp, `HN03` đã chốt, `HN05` lấy ý kiến nhiều bữa và `HN06` đã hết hạn.

Frappe Desk vẫn dùng tài khoản kỹ thuật tại [Đăng nhập kỹ thuật](http://localhost:8085/login). Với luồng đặt cơm hằng ngày, dùng tài khoản `datcom1@vptutq.example`, `datcom2@vptutq.example` hoặc `datcom3@vptutq.example` với biến `VPTUTQ_DEMO_PASSWORD` trong `deploy/vptutq/.env`. Sau khi đăng nhập, mở [Vote hằng ngày](http://localhost:8085/dat-com-demo).
