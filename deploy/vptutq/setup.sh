#!/usr/bin/env bash
set -euo pipefail

site=vptutq.localhost
if [[ "${VPTUTQ_QA_MODE:-0}" != "1" ]]; then
    echo "Refusing setup: this script only creates the isolated vptutq.localhost QA site."
    exit 64
fi

printf '%s\n' frappe erpnext food_order_app > sites/apps.txt
bench set-config -g db_host db
bench set-config -gp db_port 3306
bench set-config -g redis_cache redis://redis-cache:6379
bench set-config -g redis_queue redis://redis-queue:6379
bench set-config -g redis_socketio redis://redis-queue:6379
bench set-config -gp socketio_port 9000

if [[ ! -f "sites/$site/site_config.json" ]]; then
    bench new-site "$site" --db-name vptutq --db-root-password "$VPTUTQ_DB_PASSWORD" \
        --admin-password "$VPTUTQ_ADMIN_PASSWORD" --mariadb-user-host-login-scope='%'
fi

bench use "$site"
bench --site "$site" set-config host_name http://localhost:8085
bench --site "$site" set-config -p vptutq_demo True
bench --site "$site" install-app food_order_app
bench --site "$site" migrate
bench build --app food_order_app
bench --site "$site" enable-scheduler


bench --site "$site" execute food_order_app.conference.demo.seed
