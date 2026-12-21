# Vận hành demo local

Mở PowerShell tại `D:\bepan\food_order_app_vptutq\deploy\vptutq`. Docker Desktop cần có image `food-order-app-local:4e84b6c` (Frappe 15 với openpyxl và qrcode), `mariadb:10.6`, `redis:6.2-alpine`.

File cục bộ `.env` chứa ba giá trị `VPTUTQ_DB_PASSWORD`, `VPTUTQ_ADMIN_PASSWORD` và `VPTUTQ_DEMO_PASSWORD`. Môi trường hiện tại đã có sẵn file này. Khi tạo môi trường mới, đặt ba giá trị ngẫu nhiên riêng trước lần chạy đầu.

```powershell
docker compose run --rm setup
docker compose up -d
docker compose ps
```

Lệnh `setup` tạo site nếu chưa tồn tại, đồng bộ app và schema, build assets, bật scheduler và nạp dữ liệu mẫu với guard tên site và chế độ demo. Có thể chạy lại để migrate, build và bổ sung dữ liệu mẫu còn thiếu. Việc chạy lại giữ phản hồi, lịch sử chốt và mật khẩu của tài khoản đã tồn tại.

Sau cập nhật mã Python, chạy `docker compose restart backend worker scheduler`, rồi `docker compose restart frontend` để Nginx làm mới địa chỉ backend.

Đợt hoàn thiện 17/12 không thay đổi schema. Từ thư mục Compose, có thể build và bổ sung dữ liệu nghiệm thu vào site QA hiện có bằng các lệnh sau. Hàm tạo mẫu chỉ bổ sung dữ liệu còn thiếu.

```powershell
docker compose run --rm --no-deps --entrypoint bench setup --site vptutq.localhost execute food_order_app.conference.demo.prepare_acceptance
docker compose exec -T backend bench --site vptutq.localhost build --app food_order_app
docker compose restart backend worker scheduler
docker compose restart frontend
```

Khi nghiệm thu trình duyệt thủ công, đăng nhập tại `http://localhost:8085/login` bằng `daibieu@vptutq.example`, `vanphong@vptutq.example` hoặc `bep@vptutq.example` trong hồ sơ trình duyệt riêng. Dùng mật khẩu QA được cấp và bấm **Tiếp tục** trên trang nghiệp vụ nếu phiên hội nghị chưa được cấp. Luồng Zalo OAuth thực dùng phiên đã xác thực từ phần tích hợp hiện có.

Từ thư mục gốc repository, chạy `python tests/local_e2e_conference.py` với `VPTUTQ_DEMO_PASSWORD` trong môi trường tiến trình và `VPTUTQ_BROWSER` trỏ đến trình duyệt đã cài đặt nếu cần. Ảnh mặc định xuất vào `artifacts/vptutq-qa`.

```powershell
docker compose stop
docker compose up -d
```

Hai lệnh trên tác động vào project `vptutq` và giữ các volume. Frontend chỉ mở cổng loopback 8085. MariaDB, Redis, backend và worker dùng mạng riêng. Biến `LUNCH_EXTENSIONS_ENABLED=on` bật các chức năng mở rộng Vote. Demo dùng site riêng và không khai báo thông tin xác thực OA.
