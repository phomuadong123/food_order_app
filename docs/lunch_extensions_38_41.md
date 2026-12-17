# Mở rộng Lunch Order — yêu cầu 38, 39, 40, 41a, 41b

## Phạm vi và nguyên tắc cách ly

Mở rộng này nằm riêng trong \`food_order_app/lunch_extensions\`, các DocType mới,
hai Desk page mới và hai asset public riêng. Không gọi hay sửa \`api.vote\`,
\`api.cancel_vote\`, API Admin Create/Cancel cũ, \`payment.py\`, hook tài chính,
Excel, Works, scheduler hoặc OAuth Zalo cũ.

\`Lunch Wallet.balance\` không bao giờ được cập nhật trực tiếp. Mỗi phát sinh tài
chính tạo \`Transaction\` thông thường để hook \`Transaction.after_insert\` hiện có
là nơi duy nhất cập nhật ví.

## Danh tính và phân quyền

Phương án đang dùng là **Frappe Identity Mapping**:

1. System Manager tạo User Frappe đang enabled.
2. System Manager gán role \`Lunch Management\` cho cán bộ bếp khi cần thao tác
   quản trị. Role này không được gán mặc định cho bất kỳ ai.
3. System Manager tạo đúng một \`Lunch Extension Identity\` enabled, liên kết User
   Frappe đó với đúng một \`Zalo User Map\` đang active.

API người dùng chỉ lấy Zalo user từ mapping server-side. Không nhận \`zalo_id\`,
giá, actor hoặc role từ client. API quản trị yêu cầu đồng thời role \`System
Manager\` hoặc \`Lunch Management\` và quyền ghi thực tế trên \`Lunch Order\`.

Luồng \`start_vote\`/\`zalo_callback\` cũ chỉ đưa \`zalo_id\` vào URL redirect, không
tạo phiên Frappe đã được xác minh. Nó không được nối với API tài chính mới.
OAuth Zalo độc lập chỉ có thể thực hiện khi có phê duyệt redirect URI/cấu hình
ngoài hệ thống; không có OAuth giả trong source này.

## Thành phần mới

| Thành phần | Mục đích |
| --- | --- |
| \`Lunch Extension Identity\` | Mapping một-một Frappe User ↔ Zalo User Map |
| \`Lunch Adjustment Request\` | State machine cho yêu cầu người dùng và thao tác trực tiếp của quản trị |
| \`Lunch Adjustment Request Order\` | Các Lunch Order chính xác của yêu cầu hủy |
| \`Lunch Adjustment Audit Log\` | Evidence append-only cho thao tác và tài chính |
| \`Lunch Adjustment Notification\` | Outbox local \`Mocked\`, không gọi Zalo thật |
| \`/app/lunch-adjustments\` | Quản trị bổ sung/hủy trực tiếp và duyệt yêu cầu chờ |
| \`/app/lunch-statistics\` | Báo cáo tháng chỉ dành cho quản trị |

## Quy tắc nghiệp vụ

- Bổ sung dùng giá server-side của menu thuộc Lunch Session. Một suất tạo đúng
  một Lunch Order active và một \`Pay\` âm.
- \`Lunch Order.created_at\` và \`Transaction.date\` của bổ sung theo ngày ăn lúc
  \`00:00:01\`; audit dùng thời điểm thao tác thực tế.
- Yêu cầu người dùng ở trạng thái Pending không tạo Order, Pay hoặc thay đổi ví.
  Từ chối không được tạo suất và bắt buộc có lý do.
- Hủy chỉ sau khi session Closed hoặc hết hạn. Hệ thống khóa Order, khóa ví,
  kiểm tra đúng một Pay âm gốc, chưa có Refund và hoàn đúng số tiền Pay gốc.
- Mỗi mutation yêu cầu HTTP POST, khóa idempotency hợp lệ, savepoint và rollback
  khi audit/outbox/tài chính lỗi.
- Các luồng hủy extension dùng thứ tự khóa Order → Request → Wallet để tránh
  vòng chờ giữa duyệt yêu cầu và hủy trực tiếp.
- Outbox pending nhắm tới role \`Lunch Management\`; outbox kết quả/từ chối nhắm
  đúng Zalo User Map. Dedupe key unique ngăn thông báo Mocked trùng.

## API và quyền

| API | Quyền | Ghi chú |
| --- | --- | --- |
| \`submit_supplement_request\` | User Frappe đã mapping | Pending, không trừ tiền |
| \`submit_cancellation_request\` | User Frappe đã mapping | Chỉ own active order sau hạn |
| \`get_my_adjustment_requests\`, \`get_my_cancellable_orders\` | User Frappe đã mapping | Không có IDOR qua URL |
| \`admin_direct_supplement\`, \`admin_direct_cancel\` | Kitchen/System Manager | Thao tác tài chính tức thời, server kiểm tra |
| \`admin_decide_adjustment_request\` | Kitchen/System Manager | Approve/Reject yêu cầu Pending |
| \`admin_*\` lookup, thống kê tháng | Kitchen/System Manager | PII chỉ ở API quản trị |
| \`get_session_summary\` | Guest | Chỉ aggregate active-order, không PII |
| \`get_extension_capability\` | Guest/User | Chỉ cờ năng lực an toàn |

## UI

\`vote.html\` chỉ có ba chèn thêm: link CSS extension, mount
\`#lunch-extension-root\` và script extension. JavaScript không monkey-patch
handler cũ, không đổi ID cũ, không đọc/gửi \`zalo_id\` legacy. Khi extension lỗi,
widget chỉ hiện thông báo riêng; luồng vote/hủy cũ không bị can thiệp.

Widget hiển thị thống kê session cho mọi người, nhưng chỉ bật form bổ sung/hủy
sau khi backend xác nhận mapping Frappe. Nó hiển thị cả lý do từ chối từ kết quả
đã xử lý. Desk page quản trị có xác nhận chi phí hiển thị cho bổ sung; server vẫn
là nguồn giá duy nhất.

## Giới hạn được giữ có chủ đích

- Outbox hiện chỉ là \`Mocked\`; chưa có gửi Zalo thật hay scheduler delivery.
- User public đang dùng URL-only Zalo chưa thể gọi API tài chính mới an toàn.
- Không khẳng định an toàn đồng thời với legacy vì legacy không dùng cùng giao
  thức khóa và không được phép sửa trong phạm vi này.
- Chi tiết kết quả kiểm thử, audit và checklist triển khai nằm tại
  \`docs/lunch_extensions_38_41_review.md\`.

## Trạng thái local E2E mới nhất

E2E browser headless ngày 2026-12-06 đã PASS trên Docker local với Frappe User
QA và Identity Mapping tạm thời, hoàn toàn không dựa vào OAuth hoặc `zalo_id` URL
cho authorization. Luồng `/vote` của guest/user/manager, mobile, hai Desk page,
bổ sung, hủy, mock notification, audit và đối soát ví/Transaction đã được kiểm
tra trên fixture cô lập rồi cleanup. Chi tiết bằng chứng, ảnh và các giới hạn
Production còn lại nằm trong báo cáo review.

## Final concurrency hardening — 2026-12-06

`requests.py` uses connection-local `READ COMMITTED` before its financial
idempotency reads, while retaining row locks for every extension state
transition. This avoids an extension-side old repeatable-read snapshot when a
waiter resumes after the extension lock. It does not fix the frozen Public Vote
legacy race, whose stale wallet snapshot can still cause `TimestampMismatch`.
The extension also returns a terminal replay, rather than a false error, when a
second manager approves the same cancellation after the first has made the
Order inactive. No legacy source or direct Wallet write was changed.

## Safe enablement gate — 2026-12-06

The isolated extension is protected by the server-side site configuration key
`lunch_extensions_enabled`. It defaults to OFF when absent and is never set by
install, migrate, URL parameters, Zalo ID, cookie, localStorage or a Guest API.
When OFF, the vote page does not mount the extension widget; all extension
read/workflow endpoints, direct financial operations, notification creation and
generic REST/Desk creation of extension documents are rejected before writes.
Legacy vote, cancel, payment and legacy administrator flows are untouched.

The local QA site is left with the flag OFF. See the acceptance document for
the controlled local-only procedure to enable it temporarily.
