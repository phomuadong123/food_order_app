# Nghiệm thu local requirements 38–41

Ngày cập nhật: 2026-12-06. Tài liệu này chỉ mô tả kết quả QA local; không xác
nhận Production-ready và không gọi Zalo hay cổng thanh toán thật.

## Trạng thái fixture

Toàn bộ fixture `QA_*` và `DEMO_EXT_20261206` đã được dọn khỏi site local
`frontend` sau khi hoàn thành QA. Vì vậy các URL, session ID và tài khoản demo
trong báo cáo nghiệm thu trước đây đã hết hiệu lực và không được dùng lại.

Cleanup được thực hiện sau database backup, theo ID đã inventory trước, với
thứ tự phụ thuộc. Kết quả cuối: không còn session, menu, Zalo map, wallet,
order, transaction, request, audit, notification, identity, Contact, role,
session đăng nhập hoặc User demo; không còn orphan của extension.

Không có mật khẩu, token, URL đăng nhập hay credential demo trong repository.
Khi cần QA lại, tạo fixture mới trong local với ID mới, backup trước và cleanup
theo closure của fixture đó sau khi test.

## Kết quả đã kiểm thử

- Browser E2E local trước cleanup: PASS cho luồng supplement/cancel, direct
  actions, thống kê và hai Desk page.
- Build trong image với Node có sẵn và PATH tạm thời: PASS.
- Feature flag server-side `lunch_extensions_enabled`: mặc định OFF khi thiếu
  cấu hình; local hiện OFF. Khi OFF, vote không khởi tạo UI extension và các
  API/Desk/internal mutation của extension bị từ chối.

## Điều kiện trước Production

Không coi local PASS là Production-ready. Cần phê duyệt OAuth/identity entry
point thật, notification transport cùng retry/monitoring, quy trình release
asset và quyết định xử lý các race legacy CON-08/CON-09 được nêu trong review.
Extension phải tiếp tục ở OFF cho đến khi các điều kiện đó được đáp ứng.

## Bật lại an toàn cho QA local

Chỉ trên site local có backup và fixture cô lập:

```bash
bench --site frontend set-config lunch_extensions_enabled 1
```

Sau QA phải tắt lại bằng giá trị `0` và restart backend nếu cần nạp lại cấu
hình. Đây là site configuration do vận hành quản lý; không có query string,
cookie, localStorage, Zalo ID hay API Guest nào có thể bật extension.
