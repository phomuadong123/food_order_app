# Phạm vi VPTUTQ

- Dùng chung phiên Vote, OAuth và quyền hiện hành trong `Zalo User Map`. Backend kiểm tra CSRF, danh tính, quyền và trạng thái phiên trước khi ghi.
- Chọn khách từ hồ sơ Zalo đã kích hoạt hoặc đã xác minh quan tâm OA. Có thể tìm theo tên, cơ quan và chức vụ, chọn toàn bộ kết quả lọc, bỏ chọn và xem lại trước khi lưu. Mỗi lời mời lưu liên kết Zalo và thông tin tại thời điểm mời. Một hồ sơ Zalo có tối đa một lời mời trong phiên.
- Quản trị Zalo tạo và sửa bản nháp, mở đăng ký, gửi và nhắc theo từng người nhận, bổ sung khách, ghi nhận thay, chốt và mở lại kèm lý do. Một phiên có thể có nhiều ngày, nhiều bữa, mốc bắt đầu và hạn đăng ký riêng.
- Khách mời và quản trị dùng chung trang Vote. Khách chỉ thấy thông tin hội nghị và lựa chọn của mình. Có thể lưu từng bữa và sửa trong thời hạn. Sau hạn hoặc khi chốt, kết quả chuyển sang chỉ đọc. Khách chưa phản hồi được tính riêng với khách từ chối.
- Người được mời có thể tự xác nhận theo từng bữa bất kể vai trò. Quản trị và quản trị bếp xem chi tiết, lọc và xuất Excel kể cả khi không được mời. Quản trị bếp cập nhật tiến độ phục vụ và xem số suất chốt. Tạo phiên, gửi, ghi nhận thay, chốt và mở lại thuộc quyền quản trị.
- `/com-hoi-nghi` tổng hợp các phiên, điều hướng tới Vote, cung cấp link theo dõi và tổng hợp phục vụ. Thống kê và thao tác thường xuyên có trên cùng trang Vote chi tiết.
- Local mô phỏng gửi trực tiếp tới từng Zalo User ID theo cấu trúc tin nhắn của luồng nạp tiền. Hộp tin quản trị lưu trạng thái mỗi lượt gửi. Link cá nhân dùng mã ngẫu nhiên và có hiệu lực đến 30 ngày sau hạn xác nhận. Danh tính và vai trò được kiểm tra lại khi mở link.
- Giữ dữ liệu hội nghị, khách mời cũ, nhật ký, bản chốt, báo cáo phục vụ và Excel. Hồ sơ cũ đã xác minh được liên kết khi khớp Zalo ID. Hồ sơ chưa khớp vẫn giữ lịch sử. Nhập Excel danh sách mời bằng Zalo User ID có trong nguồn chung.
- Kế thừa Vote đặt cơm hằng ngày, ví và REQ38–42. Hội nghị không tạo giao dịch ví. Desk phục vụ cấu hình kỹ thuật.
- Tích hợp OA thật, đồng bộ người theo dõi qua API OA, UAT và hồi quy toàn diện thuộc giai đoạn sau.

## Quy tắc đợt hoàn thiện 17/12

- **Lưu đăng ký** thay thế lựa chọn của khách trong phiên đang mở: bữa đã chọn là tham gia; bữa không chọn, kể cả bữa vừa bỏ chọn, là **Chưa phản hồi**. Chỉ **Xác nhận không tham gia** mới từ chối tất cả các bữa. Không lưu tập rỗng qua nút **Lưu đăng ký**. Ghi nhận thay và API trả lời từng bữa vẫn cập nhật từng phần. Không chuyển đổi phản hồi cũ hay sửa lịch sử và bản chốt đã lưu.
- Lịch sử ghi danh tính do backend xác định, lựa chọn trước và sau, lý do ghi nhận thay và thông tin bữa. Lưu lại cùng lựa chọn giữ nguyên nhật ký. Người được mời dùng tab cá nhân, quản trị và bếp có thêm tab nghiệp vụ theo quyền.
- Gửi thông báo trong QA ghi nhận kết quả mô phỏng. Phạm vi gửi hàng loạt đối chiếu số người nhận khi lưu. Gửi lần đầu bỏ qua các lời mời đã ghi nhận thành công. Gửi cho khách đã chọn và nhắc phản hồi là thao tác chủ động.
- Tổng suất cần phục vụ bằng số đơn cơm hằng ngày đang hoạt động cộng số suất hội nghị theo bản chốt hoặc đã hoàn thành. Giữ cách cộng độc lập của hai nguồn dữ liệu, vì chưa có quy tắc đối trừ theo người và bữa. Số suất dự kiến hiển thị riêng trên trang phục vụ.
