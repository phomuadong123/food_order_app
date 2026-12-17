# Tiến độ triển khai VPTUTQ

## Môi trường

- Source tại `D:\bepan\food_order_app_vptutq`, nhánh `vptutq`, trên baseline `0586127c3d2241a6e16bdad14741c9c1079871f6`. Docker Compose `vptutq` phục vụ `vptutq.localhost` trên `127.0.0.1:8085`.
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

Smoke test hội nghị nằm trong `tests/local_e2e_conference.py`. Các phiên có mã `SMOKE-ZALO-*` là dữ liệu thử trên site demo.

OAuth và gửi tin qua Zalo thật, đồng bộ OA qua API, trình duyệt trong Zalo, UAT và hồi quy toàn diện chưa được kiểm thử. Luồng hội nghị hiện dùng xác minh quan tâm OA lưu trên hồ sơ chung và dữ liệu giả lập.
