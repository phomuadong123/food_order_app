# Chuẩn bị phát hành hệ thống quản lý Bếp ăn
Văn phòng Tỉnh uỷ tỉnh Tuyên Quang

## Phạm vi

Bản mã nguồn này dành cho bench Frappe riêng của đơn vị. Không dùng Docker Compose demo 8085, dữ liệu mẫu, tài khoản thử, đường dẫn trình diễn hoặc cấu hình/khóa của đơn vị khác trên môi trường thật. Bảng chức năng một chạm tại 8085 chỉ phục vụ trình diễn; người dùng thật mở các đường dẫn nghiệp vụ qua Zalo theo tài khoản và vai trò được ánh xạ.

## Điều kiện trước cài đặt

- Chốt đúng commit nhánh `vptutq`; lưu commit đang chạy, bản sao cơ sở dữ liệu và tệp riêng/công khai. Thử khôi phục trên môi trường cô lập.
- Dùng bench Frappe v15 đã kiểm định với Python từ 3.11.6, cơ sở dữ liệu, Redis và tiến trình phục vụ riêng. Chốt phiên bản chính xác của bench/Frappe/ứng dụng và dependencies theo máy đích. Build package Python dùng Flit theo `pyproject.toml`; có thể chạy `python -m pip wheel --no-deps .` trên môi trường build.
- Chuẩn bị site mới hoặc bản sao dữ liệu đã làm sạch; không sao chép dữ liệu demo. Kiểm tra trước nâng cấp không có tài khoản, hội nghị, ví, giao dịch hoặc hàng đợi mô phỏng. Không chạy lệnh seed hoặc import demo.
- Kiểm tra tên miền HTTPS, bản ghi DNS, chứng chỉ, reverse proxy và callback với chủ hệ thống. Giới hạn truy cập đến khi đạt mục nghiệm thu. Không nhập khóa thật trong lệnh dùng chung, Git, biên bản hoặc tài liệu.

## Trình tự dành cho người triển khai

1. Với site mới, cài app từ đúng mã nguồn lên bench rồi chạy `bench --site <site> install-app food_order_app`. Với site đã có app, kiểm tra module và phiên bản, không cài lại dữ liệu.
2. Dựng asset: `bench build --app food_order_app`. Trên bản sao cô lập trước, chạy `bench --site <site> migrate`; kiểm tra schema, trạng thái hội nghị/ví và quyền. Lặp trên môi trường thật chỉ trong cửa sổ đã phê duyệt, có sao lưu và quãng dừng phù hợp. Sau khi triển khai, nạp lại dịch vụ bằng cách vận hành chuẩn của bench nơi cài.
3. Bắt buộc khai báo `vptutq_verified_web` bằng boolean JSON `true` **trước khi cho người dùng truy cập**. Đặt `BASE_URL` các tiến trình app/worker trùng origin HTTPS với `host_name` của site. Không để `vptutq_demo`, `VPTUTQ_LOCAL_CONFERENCE_DEMO` hoặc `VPTUTQ_PRESENTATION` bật. Nếu không đáp ứng, giữ site nội bộ: chế độ tương thích cũ không đảm bảo URL không có ID Zalo.
4. Đặt `LUNCH_EXTENSIONS_ENABLED=on` trên web/worker nếu dùng chức năng quản trị và yêu cầu sau hạn. Phần OAuth dùng các cấu hình hiện có `ZALO_APP_ID`, `ZALO_REDIRECT_URI`, `ZALO_SECRET` và mục Zalo Config theo hướng dẫn riêng của chủ hệ thống. Đường dẫn callback phải là đường nội bộ cùng origin, đúng với cấu hình OA; không thử token hoặc gửi thật trong giai đoạn cài đặt.
5. Ban đầu giữ `vptutq_payments_enabled` tắt, và không đặt `vptutq_conference_notification_transport`, `lunch_extensions_notification_transport`, `vptutq_payment_notification_transport` thành `zalo`. Chủ hệ thống đối chiếu tên ngân hàng/tài khoản/chủ tài khoản trong `vptutq_bank_name`, `vptutq_bank_account`, `vptutq_bank_holder` và xác nhận mã QR, sổ giao dịch, phê duyệt trước khi bật nạp tiền. Chỉ bật từng kênh Zalo theo kế hoạch kiểm chứng riêng của chủ hệ thống.
6. Tạo ánh xạ thật trong Zalo User Map theo đúng chức trách người dùng, quản trị bếp và quản trị. Sau khi OAuth được chủ hệ thống thiết lập, người dùng mở từ Zalo, không chọn vai trò và không đăng nhập Desk để sử dụng chức năng thường ngày.

## Nghiệm thu trước mở chính thức

- Mở đúng phiên Đặt cơm từ Zalo với người dùng, bếp và quản trị; URL trang chỉ có mã phiên, không có ID Zalo. Kiểm tra tải lại, trở về từ thống kê và quay qua ví, đúng vai trò, không lẫn lịch sử hoặc dữ liệu tài chính.
- Kiểm tra đặt/hủy và số dư; duyệt một lần, từ chối không cộng tiền. Hội nghị: chọn một bữa, các bữa còn lại Chưa phản hồi; sửa lựa chọn, từ chối rõ ràng, chốt và đối chiếu báo cáo/Excel. Kiểm tra giờ đóng/mở và dữ liệu đầu ngày.
- Kiểm tra thông báo trong môi trường thử do chủ hệ thống chỉ định; xác nhận tuyến nhận/nhắc/chốt và xử lý lỗi. Những thông báo đang gửi hoặc chưa xác nhận không được gửi lại hàng loạt. Kiểm tra lịch sử với nhà cung cấp/người nhận trước khi quyết định gửi lại, vì worker có thể ngắt sau khi yêu cầu đã được gửi.
- Chỉ mở chính thức sau khi sao lưu đã thử phục hồi, migrate/staging đạt, OAuth đúng luồng, cấu hình tiền và thông báo thật đã được chủ hệ thống phê duyệt. Kiểm thử mô phỏng hoặc build wheel không thay cho những bước này.

## Quay lui

Ngừng nhận yêu cầu mới và tắt kênh gửi trước. Quay về mã/asset và cấu hình đã sao lưu theo kế hoạch của bench; nếu có thay đổi schema hoặc dữ liệu, đánh giá khả năng tương thích trước khi khôi phục cơ sở dữ liệu. Đối soát các giao dịch/đăng ký đã phát sinh sau mốc sao lưu trước khi mở lại, không tự động xóa hoặc khôi phục ghi đè.
