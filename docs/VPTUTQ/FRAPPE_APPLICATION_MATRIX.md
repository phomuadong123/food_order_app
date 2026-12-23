# Ma trận ứng dụng Frappe thực tế

Tài liệu này là đối chiếu source của ứng dụng Frappe `food_order_app`, tham
chiếu giao diện Cloudflare s28 và source VNPT chỉ-đọc. Cloudflare s28 chỉ là
bằng chứng trình bày; không phải đích triển khai, không giữ dữ liệu nghiệp vụ
và không thay thế bất kỳ route Frappe nào dưới đây.

## Ranh giới kiến trúc

- Nguồn nghiệp vụ duy nhất là Frappe: DocType, API server, phiên Vote cookie,
  quyền `Zalo User Map`, audit và database MariaDB.
- Các thao tác cơm, ví, Payment Request, yêu cầu sau hạn, hoàn tác và hội
  nghị đều gọi API Frappe và ghi server. `sessionStorage` chỉ lưu trạng thái
  mở/đóng của dock giao diện; không lưu dữ liệu nghiệp vụ.
- `trai-nghiem`, `dat-com-demo` và `nap-tien-trai-nghiem` là hỗ trợ QA cục bộ.
  Chúng chỉ được mở trên `vptutq.localhost` khi site có `vptutq_demo` và cờ
  QA tương ứng. Chúng không là URL phát hành hoặc cơ chế xác thực Production.
- Ngoài môi trường demo cô lập, Vote/Payment/Hội nghị yêu cầu verified-web:
  cookie phiên do callback Zalo ký, CSRF cho mutation, `host_name` HTTPS khớp
  `BASE_URL` và `vptutq_verified_web=true`. Không chấp nhận `zalo_id` từ URL.

## Đối chiếu source VNPT chỉ-đọc

Đã kiểm tra trực tiếp source `D:\bepan\food_order_app`, nhánh
`tinvan85-dev`, mà không sửa hay merge toàn bộ nhánh đó.

| Commit tham chiếu | Phạm vi đã đối chiếu | Cách kế thừa trong VPTUTQ |
| --- | --- | --- |
| `4e84b6c` | Baseline legacy | Giữ route/DocType Daily, Wallet, Payment, Zalo và Desk đang có. |
| `7226a985` | REQ38–41 | Giữ request/audit/notification/statistics, role map, session auth, UI Vote và monthly report. |
| `2c413415` | REQ42 | Giữ sáu dạng undo, `Lunch Undo Transaction`, audit/idempotency và test DocType. |
| `99998c5` | Zalo User Map | Giữ CRUD legacy cho `Lunch Management`/`System Manager`; không mở rộng quyền này thành Admin Vote. |

Các khác biệt VPTUTQ chỉ bổ sung presentation thực tế, conference và lớp
fail-closed cho website public; không ghi đè source VNPT hoặc đẩy lên
`tinvan85-dev`.

## Màn hình và route

| Nhóm | Route Frappe thực tế | Đối chiếu s28 / VNPT | Dữ liệu, quyền server |
| --- | --- | --- | --- |
| Đặt cơm hằng ngày | `/vote?session=<Lunch Session>` | s28 `datcom`; legacy Vote | Callback Zalo tạo `Vote Auth Session`; `Lunch Order`, ví, menu, lịch sử và ba thao tác đăng ký/hủy do API xử lý. |
| Yêu cầu sau hạn, xử lý, hoàn tác | `/vote?session=<Lunch Session>` và `/lunch_extension_statistics?session=<Lunch Session>` | s28 `yeucau`, `baocao`; REQ38–REQ42 | `Lunch Adjustment Request`, audit, undo, Pay/Refund/Wallet. Manager phải là map role `Admin` hoặc `Quản trị bếp`. |
| Ví, nạp tiền, duyệt và lịch sử | `/payment` | s28 `vi`; legacy Payment | `Payment Request`, `Transaction`, `Lunch Wallet`; cá nhân/Admin được xác định bằng phiên server. |
| Thống kê phiên/tháng | `/vote`, `/lunch_extension_statistics?session=<Lunch Session>` | s28 `baocao`; REQ38–REQ42 | Tổng hợp từ `Lunch Order` và adjustment đã duyệt; không dùng số liệu hard-code. |
| Đại biểu hội nghị | `/xac-nhan-com-hoi-nghi?conference=<Meal Conference>` | s28 `hoi`; VNPT conference vote | Invitation theo `Zalo User Map`, trả lời một/nhiều bữa, sửa, lịch sử và từ chối đều ghi `Conference Invitation/Event`. |
| Quản lý hội nghị | `/com-hoi-nghi` và `?view=create|agency|service|daily` | s28 `hoi`, `phucvu`, `baocao`; VNPT manager | Chỉ map role `Admin` hoặc `Quản trị bếp`; tạo, khách mời, gửi, chốt, service, report/Excel sử dụng API Frappe. |
| Desk kỹ thuật | `/app/zalo-user-map`, `/app/lunch-session`, `/app/lunch-order`, `/app/lunch-wallet`, `/app/payment-request`, `/app/transaction`, `/app/meal-conference` và DocType liên quan | VNPT Desk | Desk role giữ quyền kỹ thuật/legacy. `System Manager` hoặc `Lunch Management` không tự thành Vote Admin nếu map role không cấp. |

Các route có tham số dùng tên DocType do server cấp trong notification/callback;
không dùng hash route s28, mật khẩu, token, vai trò hoặc định danh chưa xác
thực trong URL.

## Khoảng cách s28 đã xử lý trong Frappe

| Điểm trình bày s28 đáng giữ | Cách áp dụng trong Frappe |
| --- | --- |
| Nhận diện đỏ `#C90013`, vàng `#FFD100`, bảng/popup/focus rõ ràng | `public/css/vptutq_theme.css`, `conference.css`, `lunch_extensions_vote.css` và template Vote/Payment/Hội nghị. |
| Các nhóm Daily, ví, yêu cầu, hội nghị, phục vụ, báo cáo | Chia thành route Frappe có API và phân quyền server như bảng trên; không chuyển hash-route hoặc localStorage sang production. |
| Nút đăng ký, đăng ký thêm, hủy và cảnh báo ví âm | Vote server vẫn cho phép số dư âm theo nghiệp vụ; client không tự chặn vì thiếu số dư. |
| Lịch sử, bảng, tìm kiếm, lọc, phân trang, mobile | Vote/Payment dùng lọc/trang; Hội nghị có tìm kiếm/lọc/chọn khách/phân trang và modal server-backed. |

## Ma trận kiểm tra cần giữ khi nghiệm thu

| Ca | Bằng chứng hiện có | Trạng thái |
| --- | --- | --- |
| Flag Lunch Extensions bật/tắt và năm nhóm role | `tests/test_lunch_extension_feature_matrix.py` | Đạt offline; Desk legacy tách khỏi Vote manager. |
| Quyền `Zalo User Map` patch 99998c5 | `tests/test_zalo_user_map_legacy_permissions.py` | Đạt offline. |
| Không tự nâng quyền System Manager/Lunch Management ở Vote hội nghị | `tests/test_public_vote_boundaries.py` | Đạt sau bản vá này. |
| REQ42 sáu loại undo, audit, idempotency | DocType test `test_lunch_adjustment_undo` | Đã chạy trên QA trước khi chốt baseline. |
| Browser nhiều context: delegate/office/kitchen, chốt/service/Excel/concurrency | `tests/local_e2e_conference.py` | Đã chạy trên Frappe QA cục bộ. |
| Daily, Payment, role links và giao diện | `tests/local_e2e_presentation.py` | Đã chạy trên Frappe QA cục bộ; support QA chỉ cục bộ. |
| Desktop và mobile giả lập | 11 ảnh `artifacts/vptutq-qa` do E2E tạo | Đã kiểm tra giả lập; chưa phải điện thoại vật lý/Zalo in-app. |
| OAuth/OA/Payment thật, domain HTTPS ngoài, điện thoại/Zalo thật | Cần hạ tầng/tài khoản được cấp | Chưa kiểm tra, không coi mock QA là PASS. |

## Điều kiện trước Production

1. Cấp domain HTTPS ổn định, certificate/gateway, `BASE_URL` và `host_name`
   cùng một origin; không dùng localhost hoặc Quick Tunnel cố định.
2. Bật `vptutq_verified_web=true`, cấu hình Zalo OAuth/OA thật, callback đã
   đăng ký, secret ngoài repository và test account được chủ hệ thống duyệt.
3. Cấu hình Payment thật theo quy trình được phê duyệt; không mang dữ liệu,
   user QA hoặc `vptutq_demo` sang Production.
4. Dùng image/pipeline đã phê duyệt, backup trước migrate và chạy runbook
   Compose. Không mở Desk, DB, Redis hoặc websocket nội bộ trực tiếp ra mạng
   Internet.
