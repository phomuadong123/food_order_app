# Tiến độ triển khai VPTUTQ

## Đợt hoàn thiện ngày 17/12/2026

| Nhóm | File chính | Kết quả kiểm tra |
| --- | --- | --- |
| Đăng ký, lịch sử và phân quyền | `conference/api.py`, `public/js/conference.js`, hai trang hội nghị trong `www/` | Edge đạt luồng lưu, tải lại, cập nhật, từ chối, lịch sử cá nhân, khóa sau chốt, hết hạn và hủy. Hai phiên cùng khách gửi trùng đồng thời chỉ áp dụng một lần. API từ chối khách ngoài danh sách, yêu cầu thiếu CSRF và hành động chốt của bếp. |
| Quản lý và báo cáo | `conference/spreadsheets.py`, `conference/notifications.py`, `public/css/conference.css`, template header | Nhập Excel thành công, từ chối tệp có khách trùng hoặc thiếu ánh xạ, giữ dữ liệu khi lỗi. Kiểm tra xóa khách vừa nhập và giữ nhật ký. Số suất theo bữa và tổng Excel khớp API. 12 chiều rộng đạt trên trang đăng ký và quản lý chi tiết. |
| Triển khai QA và đăng nhập | `conference/demo.py`, controller hai trang, `tests/local_e2e_conference.py` | Đã build, khởi động lại QA 8085 và tạo 5 phiên TN. Tài khoản QA phải đăng nhập trước khi cấp phiên. Edge đã chạy lại thành công, gồm kiểm tra khách chưa đăng nhập bị từ chối và 11 ảnh. |
| Hồi quy Bếp ăn | `test_lunch_adjustment_undo.py` | 8/8 đạt trong container QA, rollback giao dịch fixture sau lượt kiểm thử. Edge đạt 2/2 ca mở đặt cơm hằng ngày và xác định quyền của người dùng và bếp. |

### Nghiệm thu QA

- Đăng nhập tài khoản QA theo hướng dẫn vận hành, rồi mở trang cần kiểm tra. Chọn **Tiếp tục** khi site yêu cầu lập phiên hội nghị.
- Quản trị dùng [Quản lý](http://localhost:8085/com-hoi-nghi), [Danh mục cơ quan, đơn vị](http://localhost:8085/com-hoi-nghi?view=agency) và [phiên nhiều bữa](http://localhost:8085/xac-nhan-com-hoi-nghi?conference=656b9vp3vb) để kiểm tra cả tab cá nhân và quản lý.
- Đại biểu dùng [một bữa, chưa phản hồi](http://localhost:8085/xac-nhan-com-hoi-nghi?conference=654iv1a8en), [nhiều bữa, đã đăng ký một phần](http://localhost:8085/xac-nhan-com-hoi-nghi?conference=656b9vp3vb) và [đã xác nhận vắng](http://localhost:8085/xac-nhan-com-hoi-nghi?conference=6578gl7eog).
- Bếp dùng [hội nghị đã chốt](http://localhost:8085/xac-nhan-com-hoi-nghi?conference=657fca6utr), [hội nghị đã hoàn thành](http://localhost:8085/xac-nhan-com-hoi-nghi?conference=658sij539l), [Tổng hợp phục vụ](http://localhost:8085/com-hoi-nghi?view=service) và [Báo cáo, thống kê](http://localhost:8085/com-hoi-nghi?view=daily).
- Báo cáo chạy có 1 kịch bản nghiệp vụ hội nghị, 12 kích thước trên 2 màn hình, 11 ảnh trên trình duyệt, 3 ca mở URL sau khi đăng nhập, 8 bài hồi quy giao dịch và 2 ca mở Bếp ăn theo vai trò. Các nhóm đều đạt trong lượt chạy cuối tương ứng. Ảnh nằm tại `artifacts/vptutq-qa`.
- Kịch bản hội nghị còn kiểm tra đăng ký đồng thời với chốt. Số suất trong bản chốt khớp với kết quả chấp nhận hoặc từ chối đăng ký.
- Các ca chưa xác minh gồm Zalo OAuth và trình duyệt trong ứng dụng Zalo, gửi thật, kiểm thử bảo mật toàn diện và toàn bộ bộ E2E Bếp ăn dùng fixture riêng. Kết quả gửi trong QA chỉ ghi nhận mô phỏng.
- Dữ liệu QA bổ sung 5 phiên trình diễn, tài khoản đại biểu và 3 hồ sơ mẫu. Dữ liệu kiểm thử cũ được giữ và ẩn khỏi các danh sách trình diễn bằng mã fixture trên site QA. Không thay đổi schema.

## Môi trường

- Source tại `D:\bepan\food_order_app_vptutq`, nhánh `vptutq`, trên baseline `a6b76bd7db80b63baa48f9478f7efe9c87788f9b`. Docker Compose `vptutq` phục vụ `vptutq.localhost` trên `127.0.0.1:8085`.
- Giả lập hội nghị kiểm tra tên site, cờ site, địa chỉ local và biến runtime riêng của backend Compose. Frontend chỉ mở trên loopback. OAuth thật dùng callback kế thừa và cấu hình HTTPS của site.

## Phần đã triển khai

- Mở rộng `Vote Auth Session` để dùng cookie Zalo chung cho hội nghị. Backend đọc vai trò `Admin` và `Quản trị bếp` từ `Zalo User Map`. Bếp xem và xuất danh sách, xem số suất, cập nhật phục vụ. Quản trị thực hiện các thao tác quản lý phiên.
- Dùng tên, phòng ban và chức vụ trên hồ sơ Zalo. Thêm trạng thái xác minh quan tâm OA trên cùng hồ sơ để mời người chưa có ví hoặc quyền đặt cơm hằng ngày. Hồ sơ cũ được liên kết theo Zalo ID đã xác minh và giữ lại lịch sử.
- Dùng lại dữ liệu hội nghị nhiều bữa, bản chốt, lịch sử và báo cáo phục vụ. Bổ sung mốc mở đăng ký, chọn người dùng Zalo, theo dõi phản hồi từng bữa, nhập danh sách mời theo Zalo ID và xuất Excel. Bảng phục vụ lấy số suất từ bản chốt.
- Mô phỏng tin theo từng Zalo User ID bằng cấu trúc tin trực tiếp của luồng nạp tiền và dùng danh sách quản trị đang hoạt động của luồng thông báo REQ38–42.

## Kiểm tra trên localhost 8085

| Hạng mục | Kết quả |
| --- | --- |
| Migrate DocType và liên kết dữ liệu lịch sử | Đạt |
| Mở form tạo phiên bằng Zalo quản trị, lọc và chọn khách, lưu bản nháp | Đạt trên Edge |
| Chống mời trùng, gửi từng người, mở link riêng cho khách và bếp | Đạt |
| Khách chỉ xem dữ liệu của mình, lưu các bữa độc lập, từ chối yêu cầu thiếu CSRF | Đạt ở viewport 390 px |
| Khách ngoài danh sách bị từ chối. Bếp không chốt hoặc tự đăng ký khi ngoài danh sách | Đạt |
| Chốt phiên khóa sửa. Số suất bếp khớp, cập nhật tiến độ và tải Excel | Đạt |
| Vote hằng ngày hiển thị ví và mở quản lý hội nghị bằng phiên Zalo quản trị hiện có | Đạt trên Edge |

Các dòng trong bảng phía trên mục này ghi kết quả triển khai ban đầu. Kết quả của đợt 17/12 được ghi ở đầu tài liệu. Kịch bản hội nghị nằm trong `tests/local_e2e_conference.py`.

OAuth và gửi tin qua Zalo thật, đồng bộ OA qua API, trình duyệt trong Zalo, UAT và hồi quy toàn diện chưa được kiểm thử. Luồng hội nghị hiện dùng xác minh quan tâm OA lưu trên hồ sơ chung và dữ liệu giả lập.
