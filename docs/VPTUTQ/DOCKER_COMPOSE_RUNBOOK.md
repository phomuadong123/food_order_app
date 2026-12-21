# Runbook Docker Compose đã đối chiếu

Tài liệu ghi đúng cấu hình trong repository tại thời điểm kiểm tra; không phải
lệnh triển khai production tự động.

## Kiến trúc thực tế

- Compose: `deploy/vptutq/compose.yaml`, project `vptutq`; site `vptutq.localhost`.
- Image: `food-order-app-local:4e84b6c`, OCI revision `4e84b6c3a9f5a0f18dcd471d892f3ae05a3a9b42`.
- Không có `Dockerfile` trong repository. Không có lệnh `docker build` hợp lệ ở đây; image mới phải do pipeline đã phê duyệt cung cấp trước khi đổi `image:`.
- Service: `db`, `redis-cache`, `redis-queue`, `backend`, `frontend`, `websocket`, `worker`, `scheduler`; `setup` chỉ thuộc profile `setup`.
- Volume: `vptutq_database`, `vptutq_queue`, `vptutq_sites`, `vptutq_assets`, `vptutq_logs`. App bind-mount chỉ-đọc vào `/home/frappe/frappe-bench/apps/food_order_app`.
- `frontend` chỉ bind HTTP `127.0.0.1:8085`; TLS phải do gateway/reverse proxy hiện hữu chấm dứt.

`deploy/vptutq/setup.sh` tạo site demo, bật `vptutq_demo` và seed demo. Không chạy profile `setup` trên production hoặc site đã có dữ liệu.

## Quy trình QA hiện hữu

Chạy tại root repository có `deploy/vptutq/compose.yaml`. File `deploy/vptutq/.env` phải tồn tại; không in hay commit bí mật.

```powershell
git status --short
git fetch origin
git log --oneline HEAD..origin/vptutq
git pull --ff-only origin vptutq
git rev-parse HEAD
git ls-remote origin refs/heads/vptutq

# QA only: start from deploy/vptutq/.env.example. Keep .env local and secret.
# The setup profile additionally requires VPTUTQ_QA_MODE=1. Presentation/demo
# flags default to 0 and may only be set to 1 on vptutq.localhost for an
# isolated acceptance run; they are never production authentication settings.
docker compose --env-file deploy/vptutq/.env -f deploy/vptutq/compose.yaml ps
docker image inspect food-order-app-local:4e84b6c --format '{{index .Config.Labels "org.opencontainers.image.revision"}}'
```

Chỉ tiếp tục nếu worktree sạch hoặc thay đổi đã được kiểm duyệt/commit. Sao lưu trước migrate; lệnh in tên file backup thực tế, và tên đó là đầu vào duy nhất cho phục hồi.

```powershell
docker compose --env-file deploy/vptutq/.env -f deploy/vptutq/compose.yaml exec -T backend bench --site vptutq.localhost backup --with-files
docker compose --env-file deploy/vptutq/.env -f deploy/vptutq/compose.yaml run --rm --no-deps backend bench --site vptutq.localhost migrate
docker compose --env-file deploy/vptutq/.env -f deploy/vptutq/compose.yaml run --rm --no-deps backend bench build --app food_order_app
docker compose --env-file deploy/vptutq/.env -f deploy/vptutq/compose.yaml run --rm --no-deps backend bench --site vptutq.localhost clear-cache
docker compose --env-file deploy/vptutq/.env -f deploy/vptutq/compose.yaml run --rm --no-deps backend bench --site vptutq.localhost clear-website-cache
docker compose --env-file deploy/vptutq/.env -f deploy/vptutq/compose.yaml up -d db redis-cache redis-queue backend frontend websocket worker scheduler
docker compose --env-file deploy/vptutq/.env -f deploy/vptutq/compose.yaml ps
```

`worker` và `scheduler` cần chạy cho queue, thông báo và scheduled jobs.

## Cổng nghiệm thu sau cập nhật

```powershell
curl.exe -sS -D - -o NUL -H 'Host: vptutq.localhost' http://127.0.0.1:8085/vote
docker compose --env-file deploy/vptutq/.env -f deploy/vptutq/compose.yaml exec -T frontend sha256sum sites/assets/assets.json sites/assets/food_order_app/css/lunch_extensions_vote.css sites/assets/food_order_app/js/lunch_extensions_vote.js
```

Asset chỉ đạt khi HTML tham chiếu URL trả đúng `Content-Type` CSS/JS, nội dung không phải HTML, và checksum trùng source/container. Frappe có thể chuẩn hóa CRLF thành LF khi trả file website.

Xác nhận User, Quản trị bếp, Admin nghiệp vụ, Lunch Management và System Manager khi `LUNCH_EXTENSIONS_ENABLED` tắt/bật; không tự đổi OAuth, Payment hay domain/callback legacy.

## HTTPS và quay lui

`vptutq.localhost:8085` là HTTP QA. HTTPS phải kiểm qua gateway TLS đã phê duyệt; không tắt verified-web HTTPS, không mở Desk/database/service nội bộ ra Internet.

Khi quay lui sau migration: dừng nhận giao dịch và kênh gửi, ghi nhận SHA cùng thời điểm backup, rồi khôi phục **cùng bộ** database và public/private files từ lệnh backup vừa in. Sau đó dùng commit/image trước đó, build asset và clear cache. Không hạ code đơn lẻ lên schema mới, không xóa volume, không ghi đè dữ liệu nếu còn Pay/Refund/hoàn tác sau mốc backup.
