# Báo cáo review, hardening và nghiệm thu cục bộ 38–41

Ngày rà soát: 2026-12-06
Repository: D:/bepan/food_order_app
Branch/HEAD: tinvan85-dev / 4e84b6c3a9f5a0f18dcd471d892f3ae05a3a9b42
Baseline Production: origin/main tại cùng baseline đã được chỉ định.
Phạm vi Git: không commit, không push, không merge, không reset.

## Kết luận ngắn

Backend extension đã có luồng độc lập cho bổ sung/hủy, state machine, khóa tài
chính, audit và outbox Mocked. UI extension đã được cô lập khỏi vote legacy.

**Chưa được phép coi là production-ready.** Các blocker còn lại là xác thực
public Zalo đã được phê duyệt, transport Zalo thật, kiểm thử đồng thời với legacy,
UI E2E với browser/QA identity, và môi trường build thiếu Node.

## Mapping yêu cầu

| Yêu cầu | Backend | Frontend | Trạng thái |
| --- | --- | --- | --- |
| 38 — User yêu cầu bổ sung | Pending, mapping danh tính, approve/reject, không phát sinh tài chính khi Pending/Rejected | Form trong widget chỉ mở khi backend xác nhận mapping; hiện trạng thái/lý do từ chối | Backend PASS; public E2E BLOCKED |
| 39 — Bổ sung trực tiếp quản trị | Giá server-side, Pay, audit, savepoint, idempotency; Open/Closed hợp lệ | /app/lunch-adjustments, chọn session/user/menu, xác nhận tổng tiền hiển thị | Backend PASS; Desk E2E SKIPPED |
| 40 — Thống kê | Aggregate public không PII; báo cáo tháng theo ngày ăn, chỉ active order | Widget góc phải; link chi tiết theo quyền; Desk report tháng | Backend PASS; widget asset HTTP PASS; E2E SKIPPED |
| 41a — User yêu cầu hủy sau hạn | Chỉ own active order, Pending không refund, approve/refuse có lý do | Chọn chính xác Order; hiện trạng thái/lý do từ chối | Backend PASS; public E2E BLOCKED |
| 41b — Hủy trực tiếp quản trị | Lock Order/Wallet, exact original Pay, Refund một lần, audit | Chọn user và Order cụ thể | Backend PASS; Desk E2E SKIPPED |

## Phương án danh tính và cấp quyền bếp

Đã chọn phương án A: **Frappe Identity Mapping**. Không có mapping tự động theo
tên hay zalo_id do client gửi.

- System Manager tạo/sửa User Frappe và gán role Lunch Management trong giao
  diện User chuẩn của Frappe.
- System Manager tạo Lunch Extension Identity một-một tới Zalo User Map.
- Backend kiểm tra User Frappe enabled, mapping enabled và Zalo User Map active.
- API quản trị còn kiểm tra effective write permission trên Lunch Order.

Đây là cấu hình tối thiểu, additive, không thay đổi role hoặc quyền legacy.
Luồng OAuth public mới không được tạo vì cần phê duyệt redirect URI, provider
configuration và chính sách lưu/luân chuyển token. Luồng cũ không được dùng như
danh tính đã xác minh vì callback đưa zalo_id vào URL.

## API và dữ liệu mới

DocType mới: Lunch Extension Identity, Lunch Adjustment Request,
Lunch Adjustment Request Order, Lunch Adjustment Audit Log, và
Lunch Adjustment Notification.

| Nhóm API | Xác thực/phân quyền | Dữ liệu nhạy cảm |
| --- | --- | --- |
| User request/query | Frappe login + mapping server-side | Không nhận Zalo ID/price/role từ client |
| Direct manager + approval | System Manager hoặc Lunch Management + quyền ghi Lunch Order | Actor lấy từ phiên server |
| Manager lookup/statistics | Cùng quyền manager | PII chỉ trả về manager |
| Session summary | Guest được phép | Chỉ aggregate active-order, không PII |
| Capability | Guest được phép | Chỉ cờ boolean |

URL mới: /app/lunch-adjustments, /app/lunch-statistics; widget public dùng asset
/assets/food_order_app/js/lunch_extensions_vote.js và CSS tương ứng.

## Audit source và hardening

| Vấn đề phát hiện | Mức độ | File, vị trí | Cách xử lý trong extension | Kết quả |
| --- | --- | --- | --- | --- |
| Service tài chính có thể bị gọi nội bộ mà không có savepoint riêng | Cao | orders.py:172,309 | Wrapper create_supplement_orders/cancel_orders rollback toàn bộ batch | PASS financial matrix |
| Mutation có nguy cơ bị gọi HTTP GET | Cao | permissions.py:26 | require_post_for_mutation ở toàn bộ endpoint ghi | PASS guard test |
| Mapping chưa kiểm tra User/Zalo active | Cao | permissions.py:39 | Join User enabled, mapping enabled, Zalo User Map active | PASS identity fixture |
| Concurrent approver có thể đọc Pending stale sau FOR UPDATE | Nghiêm trọng | requests.py:572-619 | Re-read current locked row bằng for_update=True trước state transition | PASS concurrent approval |
| Thứ tự khóa hủy không nhất quán | Cao | orders.py:249, requests.py:594 | Canonical Order → Request → Wallet; truyền locked order vào refund | PASS cancel/direct-cancel race fixture |
| Replay idempotency cạnh tranh có thể đọc bản ghi cũ | Cao | requests.py:304,371,479,524 | Lookup sau duplicate dùng row lock | PASS concurrent replay |
| Pending request không có đích thông báo bếp an toàn | Trung bình | notifications.py:13,67 | Outbox target role Lunch Management, không hardcode Zalo ID | PASS Mocked outbox |
| Outbox có thể tạo bản ghi trùng khi concurrent | Trung bình | notifications.py:60 | Unique dedupe key + lấy lại bản ghi đã khóa | PASS retry test |
| User không thấy lý do reject trong widget | Trung bình | lunch_extensions_vote.js:191-197 | Hiển thị bằng textContent, không HTML injection | PASS static review |
| Audit/Request có thể sửa ngoài state machine | Trung bình | controller Request :38-47; Audit Log | Request immutable/state transition; audit append-only/no delete | PASS source/runtime |

Không phát hiện extension gọi api.vote, api.cancel_vote, Admin Create/Cancel
legacy hoặc cập nhật trực tiếp Lunch Wallet.balance. Lệnh set_value duy nhất
trong extension đặt Lunch Order.is_active = 0 trong luồng refund đã khóa.

## Kết quả kiểm thử

| Hạng mục | Trạng thái | Bằng chứng |
| --- | --- | --- |
| Migration schema trước test | PASS | bench --site frontend migrate hoàn tất sau backup DB local |
| Python runtime extension/controller | PASS | QA integration import và gọi thực tế các service/DocType |
| JavaScript syntax | PASS | node --check cho widget và hai Desk page |
| git diff --check | PASS | Không có whitespace error |
| Financial matrix | PASS | Bổ sung 1/nhiều suất, giá server-side, inactive/missing/duplicate wallet, menu/session invalid, Pay failure atomic, exact original Pay refund, duplicate/inactive Pay/refund, audit/outbox failure rollback |
| Pending/reject không tác động tài chính | PASS | QA_EXT hardening_smoke và financial matrix |
| State machine/reject reason | PASS | Pending → terminal hợp lệ, reject thiếu reason bị chặn |
| Summary/thống kê tháng | PASS | Active-only, hai session cùng ngày, distinct user và 1/2+ suất theo ngày ăn |
| Hai approver cùng duyệt | PASS | QA_EXT stale_snapshot_concurrency: một result replay, đúng một effect |
| Concurrent idempotency retry | PASS | QA_IDEMPOTENCY_CONCURRENCY=PASS: 1 Order, 1 Pay, outcomes Approved/non-replay + Approved/replay |
| Hủy extension cạnh tranh với hủy trực tiếp | PASS | Fixture controlled lock-order test; request Pending liên quan được supersede |
| Hai admin approve/reject khác quyết định | SKIPPED | Chưa chạy case riêng; state lock đã kiểm tra cùng-approve |
| Race với Admin Cancel/public cancel/Admin Create/public vote legacy | BLOCKED | Legacy bị đóng băng, không dùng chung locking protocol; không được sửa để claim safety |
| Mock outbox/dedupe | PASS | Role target pending, user target terminal, rollback và unique dedupe đã kiểm tra |
| Gửi Zalo thật | SKIPPED | Chủ đích không gọi dịch vụ ngoài, outbox chỉ Mocked |
| HTTP smoke local | PASS | /api/method/ping, /vote, /payment, /works = 200; asset CSS/JS mới = 200; Desk routes redirect login 301 |
| UI browser E2E/console/network/responsive | SKIPPED | Không có browser QA Frappe đã xác thực và không chiếm tab người dùng |
| Legacy functional regression đầy đủ | SKIPPED | Không chạy thao tác legacy trên dữ liệu local thật; hash/diff legacy được kiểm tra |
| bench build --app food_order_app hiện tại | BLOCKED | Container backend không có node trên PATH; không cài dependency hay sửa Docker |
| Clear cache | PASS | bench --site frontend clear-cache hoàn tất |
| QA cleanup | PASS | Sau test: Zalo User Map qa-% = 0; Lunch Session QA % = 0; Lunch Menu Item QA % = 0 |
| Pending admin query | PASS | admin_list_pending_adjustment_requests(100) thực thi, 0 bản ghi thật |

Lưu ý: compileall không dùng làm kết luận vì bind mount source read-only, nên không
ghi được __pycache__. Đây không phải SyntaxError; runtime QA và Node syntax là
bằng chứng được dùng.

## Notification và Zalo

Notification extension là outbox DB transactional:

- Pending supplement/cancellation → target role Lunch Management.
- Approved/rejected/superseded → target Zalo user chính xác.
- Reject payload chứa lý do.
- Không gửi trước commit: nếu savepoint rollback, record outbox rollback theo.
- Unique dedupe key ngăn một request/event/recipient tạo Mocked record trùng.

Không có API/token/secret Zalo nào được đọc, log hoặc gọi. Để delivery thật cần
phê duyệt riêng về provider API, token storage, recipient resolution, retry,
observability và scheduler/worker; không dùng group chung để thay thế thông báo
cá nhân.

## UI E2E cần chạy thủ công sau khi có QA browser

1. Đăng nhập bằng một Frappe User QA đã mapping với Zalo User Map QA active.
2. Mở /vote?session=<QA-session>; xác minh statistics, form, status và lý do
   reject; console không có error, mutation là POST và widget lỗi không làm hỏng
   vote/hủy legacy.
3. Đăng nhập Kitchen Manager; kiểm tra /app/lunch-adjustments chọn session,
   user, menu, confirm supplement, pending approve/reject và direct cancel.
4. Kiểm tra /app/lunch-statistics cho tháng có nhiều session cùng ngày, active/
   inactive order, ngày ăn khác ngày tạo, giao diện mobile.
5. Chạy regression legacy bằng fixture isolated: vote, cancel trong hạn/hết hạn,
   admin create/cancel, payment/history, totals và Excel — không gọi Zalo thật.

## Review diff và bảo vệ baseline

- api.py hash: d272641eb06621ee6e2e2611a2394d8c28955d2a — đúng baseline.
- api.py, payment.py, admin_lunch_order.py, hooks.py — diff rỗng.
- File tracked duy nhất thay đổi: food_order_app/www/vote.html. Diff chỉ thêm
  link CSS, mount riêng và link JS extension; không thay handler/ID/CSS legacy.
- File untracked: tài liệu thiết kế/báo cáo; 5 DocType mới (15 file); 2 Page mới
  (6 file); package service (8 file); CSS/JS public (2 file).
- Không có .env, credential, token, database backup hay cấu hình Docker local
  trong danh sách source untracked.
- git diff --check PASS. Không commit/push/merge/reset được thực hiện.

Trước review, 30 file extension untracked ban đầu đã được backup ngoài repository:
C:/Users/Admin/AppData/Local/Temp/food-order-app-review-backups/tinvan85-dev-ext-pre-review-20261206-064035.zip
(SHA-256 C0D33C6300303A738CE5643EE16CD0D2BC84F020ABD647F354C325F058327C62).
Archive không chứa .env, secret, token hoặc database.

## Quyết định cần phê duyệt

1. Đăng ký và cấu hình một entry point OAuth Zalo độc lập, hoặc chấp nhận người
   dùng extension phải dùng Frappe Identity Mapping.
2. Phê duyệt transport Zalo thật và mô hình retry/monitoring trước khi bật gửi.
3. Cung cấp Node build toolchain trong image local/CI; không cài trực tiếp vào
   container đang vận hành.
4. Cung cấp QA browser/identity fixture để chạy E2E và regression legacy.
5. Nếu muốn đảm bảo race với legacy, cần phê duyệt thay đổi legacy để cùng một
   transaction/locking protocol; trong phạm vi hiện tại điều đó bị BLOCKED.

## Cập nhật hoàn thiện E2E local — 2026-12-06

Đợt E2E này dùng các Frappe User QA tạm thời cùng `Lunch Extension Identity`
server-side. URL `/vote?session=...&zalo_id=...` chỉ dùng để điều hướng và hiển
thị trang; các API tài chính không nhận URL làm bằng chứng danh tính. Không thêm
endpoint bypass, token, OAuth giả hoặc credential vào source deploy.

### Các sửa đổi bổ sung trong extension

- Widget `/vote` có panel **Quản trị bếp** tách biệt: bổ sung trực tiếp, hủy
  trực tiếp theo user/Order, duyệt hoặc từ chối request chờ. Luồng hủy có dropdown
  user riêng, không dùng lại control nằm trong form bổ sung bị ẩn.
- User bắt buộc nhập lý do trước khi gửi yêu cầu hủy. Backend cũng kiểm tra lý do,
  nên không thể vượt qua bằng request thủ công.
- Lookup read-only các Order có thể hủy trả về danh sách rỗng khi session Open;
  mutation vẫn bị backend từ chối. Vì vậy widget không làm xuất hiện modal framework
  trong trạng thái bình thường.
- `tests/local_e2e_lunch_extensions.py` là harness browser headless; không tạo
  fixture, không chứa credential và chỉ nhận ID/credential QA tạm qua tham số CLI.

### E2E browser và đối soát database

Lượt chạy cuối: **PASS** (Chromium headless, context riêng cho Guest, User và
Kitchen Manager), với các fixture tiền tố `QA_EXT_E2E_20261206`.

- Widget guest desktop và mobile: tổng 6 suất, 3 người, 1 người một suất, 2 người
  từ hai suất trở lên.
- User gửi bổ sung Pending; manager duyệt; manager bổ sung trực tiếp.
- User gửi hủy Closed có lý do: một lần bị từ chối kèm lý do, một lần được duyệt.
  Manager hủy trực tiếp Order của user khác theo picker riêng.
- `/app/lunch-statistics` và `/app/lunch-adjustments` render thành công bằng
  Kitchen Manager QA. Báo cáo tháng hiển thị dữ liệu fixture theo ngày ăn.
- Đối soát database: 10 Adjustment Request, 19 audit log, 13 notification Mocked.
  Mỗi ví bằng số dư khởi tạo cộng tổng Transaction; hai Refund bằng đúng trị tuyệt
  đối của Pay gốc và mỗi user còn đúng một Order Closed active/một inactive.
- Negative checks PASS: Guest không mutation; user thường không gọi được API
  manager; user A không thể đưa Order active của user B vào yêu cầu hủy.

Ảnh nghiệm thu local (ngoài repository, không chứa credential) nằm tại
`C:/Users/Admin/AppData/Local/Temp/food-order-app-e2e-20261206/`, gồm desktop,
mobile, request Pending/approved, cancellation, statistics và adjustments Desk.

### Giới hạn còn lại

- `bench build --app food_order_app` vẫn BLOCKED vì image backend không có Node;
  không cài dependency hay sửa Docker. Asset extension đang được local server phục
  vụ và đã được browser E2E tải thực tế.
- OAuth Zalo thật, transport notification thật và regression/race với các luồng
  legacy vẫn không thuộc phạm vi an toàn hiện tại; không được xem là production-ready
  cho đến khi có phê duyệt/cấu hình riêng.
- Bằng chứng concurrency extension hiện có trong phần kết quả trước của báo cáo;
  lượt cập nhật này tập trung E2E browser, tài chính và phân quyền local.
- Browser smoke không ghi nhận page error, console error extension hay HTTP lỗi cho
  API extension. Có 4 warning `Error connecting to socket.io: Invalid origin` từ
  realtime Socket.IO của Docker local khi dùng Chromium headless; không sửa Docker
  hay cấu hình legacy ngoài phạm vi. Các luồng HTTP/UI kiểm thử vẫn PASS.

## Final QA — 2026-12-06

Real concurrent MariaDB connections: CON-01/02/03/04/05/06/07/10/11/12 PASS
or PASS-SAFETY; CON-09 is not applicable because legacy Public Cancel requires
Open while extension cancel requires Closed/expired. CON-08 is BLOCKED by a
verified frozen-legacy race: Public Vote rolls back with `TimestampMismatch`
in `api.py:update_wallet_on_transaction` when it races extension supplement.
No money was lost: only the extension operation committed (+1 Order/+1 Pay,
wallet 640000 to 600000). Fixing both sides requires an approved legacy locking
change and was not attempted.

Backend restart, DocType/Page/module registry and HTTP asset smoke tests PASS.
`bench build --app food_order_app` remains BLOCKED because the image has no
Node. Browser E2E using `DEMO_EXT_20261206` PASS; screenshots are outside the
repository at `C:\Users\Admin\AppData\Local\Temp\food-order-app-acceptance-20261206`.
QA_FINAL fixture cleanup PASS (sessions/maps/orders/transactions/requests/users
and extension audit/outbox references zero). The later Safe finalization section
records the subsequent removal of DEMO_EXT as well.

## Targeted final review — 2026-12-06

This section supersedes the earlier provisional CON-08/CON-09 and Node notes.

### CON-08: baseline defect, not introduced by extension

`git diff 4e84b6c -- api.py admin_lunch_order.py payment.py hooks.py` is empty;
the legacy code executed in this isolated QA run is byte-for-byte baseline.
Each worker used a different MariaDB connection and a start barrier.

| Matrix | Runs | Operations | Success / rollback | Order = Pay | Wallet reconciliation |
| --- | ---: | ---: | ---: | ---: | --- |
| Public Vote + Public Vote | 5 | 10 | 5 / 5 | 5 / 5 | PASS |
| Public Vote + Admin Create legacy | 5 | 10 | 5 / 5 | 5 / 5 | PASS |
| Public Vote + Direct Supplement | 5 | 10 | 6 / 4 | 6 / 6 | PASS |
| Public Vote + Approve Supplement | 5 | 10 | 5 / 5 | 5 / 5 | PASS |
| 2 Public Vote + 2 Direct Supplement | 3 | 12 | 6 / 6 | 6 / 6 | PASS |

All failed Public Vote calls rolled back with the legacy generic error; every
matrix row reconciled `wallet_delta == -40000 * Pay` and produced no Refund.
The baseline matrices already fail one valid request every run, so the
extension does not introduce the defect. It cannot reliably solve it alone:
Public Vote neither locks the wallet nor participates in the extension's
idempotency/lock protocol, while its frozen `after_insert` wallet hook saves a
stale document snapshot. Removing extension locks or bypassing the timestamp
check would make financial integrity worse and was not attempted.

### CON-09: deadline boundary is possible and BLOCKED

The source predicates overlap across a transaction boundary: Public Cancel
accepts an Open session before `end_date` at `api.py:521`; extension cancel
accepts the same Open session after `end_date` through
`session_is_closed_or_expired`. A controlled QA pause after Public Cancel read
the Open session and active Order, then extension cancellation after deadline,
reproduced the race:

- Extension created one linked Refund `8t6bnbluji` for Order `8ruum0bj75` and
  moved Wallet `8,840,000 -> 8,880,000`.
- Resumed Public Cancel inserted a second aggregate, unlinked Refund
  `8t8vt1ds4v`, then returned failure from `TimestampMismatchError`.
- Final QA state: 1 Pay, 2 Refund records, Wallet credited once.

This is a legacy atomicity/data-consistency defect. Extension-only code cannot
prevent a legacy call that has already read its inputs from writing an
unconditional Order update and Refund. Required remedy needs approval to change
legacy cancellation transaction/locking/rollback semantics; no legacy change
was made.

### Packaging and production gates

The local baseline image already contains Node `v20.19.2` at
`/home/frappe/.nvm/versions/node/v20.19.2/bin`, but Compose runtime PATH omits
that directory. Plain `bench build` therefore fails falsely. Running the exact
same image with a one-command temporary PATH passed `bench build --app
food_order_app`; no installation or Docker configuration change occurred.
Public assets are linked from the read-only application bind mount into the
assets volume and were HTTP-smoke-tested after build.

Production remains NOT READY: local E2E authenticates with Frappe login plus
server-side `Lunch Extension Identity`; legacy Zalo URL identity is not an
extension financial credential. OAuth bridge/approved redirect configuration,
real notification transport, retry/monitoring and a release build PATH are
absent. Notification rows are explicitly `Mocked`, not sent. No mock identity
is activatable by URL, query, cookie or body, but there is also no dedicated
server-side extension feature flag/kill switch yet; adding one is a separate
approved scope and was not improvised.

## Safe finalization — 2026-12-06

This section supersedes the earlier statement that no extension kill switch
exists.

### CON-09 re-verification and containment

The isolated CON-09 run was checked after both transactions completed through
an independent database connection. It confirmed one committed Pay, two
committed Refund rows, one Wallet credit and an inactive Order. The second
legacy Refund was unlinked; the legacy call ended in `TimestampMismatchError`.
Thus it is not a safe PASS-SAFETY result: a valid legacy cancellation can still
fail and leave a misleading financial row. Fixing it requires a legacy change
to cancellation transaction/locking/rollback behavior, which remains outside
this scope. No legacy file was modified.

Containment is now available in the new extension only: all risky extension
operations are disabled by default. The extension is not production-ready.

### Server-side feature flag

`lunch_extensions_enabled` is read only from trusted Frappe site configuration.
An absent value is false, and no installation/migration writes it. With the flag
OFF, `vote.html` leaves the extension root empty, and the extension's workflow,
direct financial, notification, lookup/statistics, Desk and generic REST paths
reject before an extension write. `Lunch Adjustment Request`, child request,
identity, audit and notification DocType controllers also guard create, update
and delete (where deletion is otherwise allowed), so an internal or generic-
document call cannot bypass the API guards. Flag state
cannot be derived from a query string, Zalo ID, localStorage, cookie or a Guest
API. Legacy code remains unmodified.

QA verified: absent configuration is OFF; ON permitted one isolated extension
supplement; switching to OFF rejected the same internal mutation and a generic
REST request create with `PermissionError`. The local site was left OFF.

### Cleanup and backups

Source was archived outside the repository at
`D:\bepan\food_order_app-finalization-source-20261206-1635.zip`
(SHA-256 `DB62D51B025DCF3F088F473ABFDD44D9CCCBBBD77C7169379D6347C5DB95B4DC`),
and the local site backup completed at `20261206_184655` before cleanup.

The verified `DEMO_EXT_20261206` closure was removed from local `frontend`:
27 notifications, 34 audits, 4 request children, 21 requests, 24 transactions,
21 orders, 5 session-menu rows, 5 sessions, 4 wallets, 4 identities, 1 menu,
4 Zalo maps, 4 users, plus their exact local Contact, role, Social Login,
DocShare, default-value, activity-log and session records. Post-cleanup checks
found zero fixture records, zero extension orphans and zero pending QA
notifications. Non-fixture wallet/order/transaction totals were unchanged.
The old demo URLs and accounts are invalid and are not retained in the
acceptance document.

### Final local build status

The image's existing Node `v20.19.2` was invoked with a temporary PATH and
`bench build --app food_order_app` completed successfully. No Node package or
Docker configuration was changed. The ordinary Compose runtime PATH still does
not expose Node, so a release build must explicitly provide its approved Node
PATH/toolchain rather than treating the local success as a production package
guarantee.
