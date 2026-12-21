# Rà soát và hoàn thiện VPTUTQ — 21/12/2026

## Phạm vi và mốc đối chiếu

- Mã chuẩn chỉ đọc: `D:\bepan\food_order_app`, commit `2c4134156ff32f257b216fa38f5cf5b5752c2f4e`.
- Nhánh đích đang làm việc: `vptutq`, HEAD ban đầu `a6b76bd7db80b63baa48f9478f7efe9c87788f9b`.
- Các thay đổi có sẵn trong working tree được giữ nguyên. Bổ sung của đợt này chỉ tập trung vào ranh giới phát hành, xác thực web, Vote, nạp tiền, hội nghị và kiểm thử cục bộ.
- Không commit, push, merge, deploy hoặc thay đổi Cloudflare/public host.

## Kết quả đối chiếu và hoàn thiện

| Nhóm | Trạng thái | Kết quả |
| --- | --- | --- |
| Nhận diện giao diện | Đạt local | Nhãn hệ thống là “Hệ thống quản lý Bếp ăn”; header/footer và palette đỏ-vàng dùng chung vẫn được áp dụng trên các trang VPTUTQ. |
| Vote hằng ngày | Đạt local | Giới hạn số lượng nguyên 1–10; từ chối ngoài thời gian mở; hủy cũng bị chặn ngoài khung hợp lệ. Không tin `zalo_id` từ URL trong chế độ website đã xác thực. |
| Website/OAuth | Đạt cấu hình | Chế độ website xác minh chỉ bật khi có cấu hình phát hành hợp lệ, origin HTTPS hợp lệ và không phải demo/local. Danh tính lấy từ session server-side, POST yêu cầu CSRF. |
| Nạp tiền | Đạt local/mock | Số tiền được kiểm tra chặt; duyệt yêu cầu khóa bản ghi Pending và ghi giao dịch một lần. Local presentation chỉ dùng mock; không phát Zalo, không tạo QR/chuyển khoản thật. |
| Hội nghị | Đạt local | Có bữa ăn độc lập, chọn nhiều bữa, lịch sử thay đổi, chốt danh sách, phục vụ, báo cáo/Excel và gửi thông báo mô phỏng. Khóa hội nghị cùng locking read của danh sách mời bảo đảm phản hồi được API nhận sẽ không bị mất khỏi snapshot chốt. |
| Thông báo | Đạt rào chắn | Local/demo luôn mock. Gửi thật chỉ được phép khi cấu hình transport và origin production hợp lệ; trạng thái hàng đợi/gửi/thất bại không suy diễn thành đã giao thành công. |
| Trình diễn và dữ liệu QA | Đạt local | Link riêng theo host, token không xuất hiện trong URL sau khi đổi trang; chặn Desk/API ngoài phạm vi. E2E tự xóa request nạp tiền và hội nghị tạm, khôi phục số dư mock. |

## Bằng chứng kiểm thử

Đã chạy thành công tại `D:\bepan\food_order_app_vptutq`:

| Lệnh/kịch bản | Kết quả |
| --- | --- |
| `python tests/test_vptutq_release.py` | Đạt, 7 tests. |
| `python tests/test_daily_vote_bounds.py` (trong `tests`) | Đạt, 6 tests. |
| `python -m compileall -q food_order_app tests` | Đạt. |
| `node --check food_order_app/public/js/demo_payment.js` | Đạt. |
| `docker compose -f deploy/vptutq/compose.yaml exec -T backend bench --site vptutq.localhost build --app food_order_app` | Đạt. |
| `python tests/local_e2e_presentation.py` | Đạt: 29 link riêng tư, nhiều vai trò, token sai, chặn Desk, đặt/hủy cơm, duyệt/từ chối nạp mock. |
| `python tests/local_e2e_conference.py` | Đạt: phân quyền, chọn khách, gửi mock, lịch sử, race phản hồi–chốt, Excel, 12 viewport, 11 ảnh. |
| `food_order_app.conference.demo.cleanup_e2e_records` | Đạt sau E2E, `removed: 0`; không còn hội nghị test. |

Ảnh QA mới của luồng hội nghị nằm tại `artifacts/vptutq-qa/` (11 ảnh màn hình desktop/mobile).

## Giới hạn xác nhận

- Chưa và không kiểm thử Zalo OAuth/OA, API gửi tin hay thanh toán/QR thật: đây là rào chắn chủ đích của môi trường local demo.
- Không triển khai production, không thay đổi hostname/public URL hoặc dữ liệu thật.
- Không tìm thấy file Word cần cập nhật trong workspace `D:\bepan`; vì vậy chưa sửa tài liệu Word bên ngoài workspace.
- Trình duyệt tương tác native không khả dụng trong phiên này; E2E Playwright headless đã kiểm tra giao diện và responsive trong môi trường Docker local.

## Cấu hình phát hành cần xác nhận trước production

- `vptutq_verified_web` và origin HTTPS production hợp lệ.
- Cấu hình Zalo/OAuth và notification transport, cùng worker/scheduler xử lý hàng đợi.
- Cấu hình ngân hàng/thanh toán và quy trình đối soát có người phê duyệt.
- Sao lưu dữ liệu, smoke test role-based, kiểm tra callback/CSRF và kế hoạch rollback.
