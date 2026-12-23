/* Manager-only monthly report. All authorization remains server-side. */
(function () {
    "use strict";

    const method = "food_order_app.lunch_extensions.statistics.admin_get_monthly_statistics";
    const allowedPageSizes = new Set([10, 20, 50, 100, 200, 500]);
    const pad = (value) => String(value).padStart(2, "0");

    // This report is intentionally a standalone extension asset: unlike the
    // Vote-page asset, it does not share the Vote module's DOM helpers.
    // Keep the tiny local helper here so a successful backend response always
    // reaches the registration table instead of failing at render time.
    function textNode(tagName, value, className = "") {
        const node = document.createElement(tagName);
        node.textContent = value == null ? "" : String(value);
        if (className) node.className = className;
        return node;
    }

    function displayDate(value) {
        const match = String(value || "").match(/^(\d{4})-(\d{2})-(\d{2})$/);
        return match ? `${match[3]}/${match[2]}/${match[1]}` : (value || "");
    }

    function displayDateTime(value) {
        const match = String(value || "").match(/^(\d{4})-(\d{2})-(\d{2})[ T](\d{2}:\d{2})/);
        return match ? `${match[3]}/${match[2]}/${match[1]} ${match[4]}` : (value || "");
    }

    function voteCsrfToken() {
        const prefix = "lunch_vote_csrf=";
        return document.cookie.split(";").map((part) => part.trim()).find((part) => part.startsWith(prefix))?.slice(prefix.length) || null;
    }

    function frappeCsrfToken() {
        const token = window.frappe?.csrf_token;
        const value = typeof token === "string" ? token.trim() : "";
        return value && value !== "None" ? value : null;
    }

    function extensionHeaders(headers) {
        // A Frappe session CSRF token is required when the website has one.
        // Zalo-only Vote sessions are Frappe Guests and have no such token;
        // their separate Lunch Vote CSRF proof remains mandatory below.
        const csrf = frappeCsrfToken();
        return csrf ? { ...headers, "X-Frappe-CSRF-Token": csrf } : headers;
    }

    function call(args) {
        const csrf = voteCsrfToken();
        const headers = extensionHeaders(csrf ? { "X-Lunch-Vote-CSRF": decodeURIComponent(csrf) } : {});
        if (window.$ && $.ajax) {
            return new Promise((resolve, reject) => {
                $.ajax({
                    url: `/api/method/${method}`,
                    type: "POST",
                    data: args,
                    headers,
                    dataType: "json",
                }).done((response) => resolve(response.message)).fail((xhr) => reject(xhr));
            });
        }
        return fetch(`/api/method/${method}`, {
            method: "POST",
            credentials: "same-origin",
            headers: { ...headers, "Content-Type": "application/x-www-form-urlencoded;charset=UTF-8" },
            body: new URLSearchParams(args),
        }).then(async (response) => {
            const payload = await response.json();
            if (!response.ok) throw payload;
            return payload.message;
        });
    }

    function dayLabel(value) {
        const parts = String(value || "").split("-");
        return parts.length === 3 ? String(Number(parts[2])) : value;
    }

    function appendCells(row, values, tagName) {
        values.forEach((value) => {
            const cell = document.createElement(tagName);
            cell.textContent = value;
            row.appendChild(cell);
        });
    }

    function renderAdjustmentPagination(data, nodes) {
        const page = data.adjustment_pagination || {};
        const current = Number(page.page || 1);
        const totalPages = Number(page.total_pages || 1);
        const totalRecords = Number(page.total_records || 0);
        const start = totalRecords ? ((current - 1) * Number(page.page_size || 20)) + 1 : 0;
        const end = totalRecords ? Math.min(start + Number(page.page_size || 20) - 1, totalRecords) : 0;
        nodes.adjustmentPagination.hidden = totalRecords <= 1;
        nodes.adjustmentPage.closest("label").hidden = totalPages <= 1;
        nodes.adjustmentPage.value = current;
        nodes.adjustmentPage.max = totalPages;
        nodes.adjustmentPageSummary.textContent = totalPages > 1 ? `/ ${totalPages}` : `Trang ${current} / ${totalPages}`;
        nodes.adjustmentRange.textContent = `Đang hiển thị ${start}–${end} / ${totalRecords} bản ghi`;
        nodes.adjustmentFirst.hidden = nodes.adjustmentPrevious.hidden = current <= 1;
        nodes.adjustmentNext.hidden = nodes.adjustmentLast.hidden = current >= totalPages;
    }

    function renderReport(data, nodes) {
        const dates = data.date_headers || [];
        const daily = new Map((data.daily || []).map((item) => [item.meal_date, item]));
        nodes.head.replaceChildren();
        nodes.body.replaceChildren();
        nodes.foot.replaceChildren();

        const head = document.createElement("tr");
        const indexHead = textNode("th", "STT", "lunch-extension-report-sticky-index");
        const nameHead = textNode("th", "Họ và tên", "lunch-extension-report-sticky-name");
        head.append(indexHead, nameHead);
        appendCells(head, [...dates.map(dayLabel), "Tổng"], "th");
        nodes.head.appendChild(head);
        nodes.head.hidden = false;
        nodes.foot.hidden = false;

        const users = data.users || [];
        if (!users.length) {
            nodes.head.hidden = true;
            nodes.foot.hidden = true;
            const row = document.createElement("tr");
            const cell = document.createElement("td");
            cell.colSpan = 1;
            cell.className = "lunch-extension-report-empty";
            cell.textContent = "Chưa có đơn đăng ký còn hoạt động trong tháng này.";
            row.appendChild(cell);
            nodes.body.appendChild(row);
        } else {
            users.forEach((user, index) => {
                const row = document.createElement("tr");
                const indexCell = textNode("td", index + 1, "lunch-extension-report-sticky-index is-number");
                const nameCell = textNode("td", user.full_name || "Không rõ", "lunch-extension-report-sticky-name");
                row.append(indexCell, nameCell);
                dates.forEach((day) => {
                    const cell = document.createElement("td");
                    cell.className = "is-number";
                    cell.textContent = user.daily_servings && user.daily_servings[day] ? user.daily_servings[day] : "";
                    row.appendChild(cell);
                });
                const total = document.createElement("td");
                total.className = "is-number is-total";
                total.textContent = user.total_servings || 0;
                row.appendChild(total);
                nodes.body.appendChild(row);
            });
        }

        const footer = document.createElement("tr");
        footer.append(textNode("th", "", "lunch-extension-report-sticky-index"), textNode("th", "Tổng suất", "lunch-extension-report-sticky-name"));
        let visibleDailyTotal = 0;
        dates.forEach((day) => {
            const value = (daily.get(day) || {}).total_servings || 0;
            visibleDailyTotal += value;
            const cell = document.createElement("th");
            cell.className = "is-number";
            cell.textContent = value;
            footer.appendChild(cell);
        });
        const total = document.createElement("th");
        total.className = "is-number is-total";
        total.textContent = data.monthly_total_servings != null ? data.monthly_total_servings : visibleDailyTotal;
        footer.appendChild(total);
        nodes.foot.appendChild(footer);
        nodes.head.closest("table").classList.toggle("is-empty", !users.length);

        const totalRecords = Number(data.registration_total_records || users.length);
        nodes.summary.replaceChildren(
            textNode("span", `${totalRecords} người đăng ký`, "lunch-extension-report-metric"),
            textNode("span", `${total.textContent} suất ăn`, "lunch-extension-report-metric is-main"),
            textNode("span", `${pad(data.month_number)}/${data.year}`, "lunch-extension-report-period")
        );
        nodes.adjustmentSummary.replaceChildren(
            textNode("span", `Bổ sung: ${(data.adjustment_totals || {}).supplement_servings || 0} suất`, "lunch-extension-report-badge is-add"),
            textNode("span", `Hủy: ${(data.adjustment_totals || {}).cancellation_servings || 0} suất`, "lunch-extension-report-badge is-cancel")
        );
        nodes.adjustments.replaceChildren();
        const adjustments = data.adjustments || [];
        nodes.adjustments.closest("table").classList.toggle("is-empty", !adjustments.length);
        nodes.adjustments.closest("table").querySelector("thead").hidden = !adjustments.length;
        if (!adjustments.length) {
            const row = document.createElement("tr");
            const cell = document.createElement("td");
            cell.colSpan = 10;
            cell.className = "lunch-extension-report-empty";
            cell.textContent = "Không có điều chỉnh sau hạn đã duyệt trong tháng này.";
            row.appendChild(cell);
            nodes.adjustments.appendChild(row);
        } else {
            const adjustmentPagination = data.adjustment_pagination || {};
            const adjustmentOffset = (Number(adjustmentPagination.page || 1) - 1) * Number(adjustmentPagination.page_size || 20);
            const adjustmentLabels = ["STT", "Ngày ăn", "Người dùng", "Phiên", "Loại điều chỉnh", "Số suất", "Phương thức", "Người xử lý", "Xử lý lúc", "Lý do"];
            adjustments.forEach((item, index) => {
                const row = document.createElement("tr");
                const walletDelta = Number(item.wallet_delta || 0);
                const walletEffect = walletDelta
                    ? `${walletDelta > 0 ? "Hoàn" : "Trừ"} ${Math.abs(walletDelta).toLocaleString("vi-VN")} VNĐ`
                    : "";
                const reason = [item.reason, walletEffect].filter(Boolean).join(" · ");
                [
                    adjustmentOffset + index + 1, displayDate(item.meal_date), item.full_name || "Không rõ", item.session_name || "—", item.adjustment_type || "",
                    item.servings || 0, item.method === "Quản trị thực hiện trực tiếp" ? "Trực tiếp" : item.method || "", item.processor_name || "Không rõ",
                    displayDateTime(item.processed_at), reason,
                ].forEach((value, index) => {
                    const cell = document.createElement("td");
                    if (index === 5) cell.className = "is-number";
                    cell.dataset.label = adjustmentLabels[index];
                    cell.textContent = value;
                    if (index === 4) cell.replaceChildren(textNode("span", value, `lunch-extension-report-badge ${value === "Hủy" ? "is-cancel" : "is-add"}`));
                    if (index === 8) {
                        const dateTime = /^(\d{2}\/\d{2}\/\d{4}) (\d{2}:\d{2})$/.exec(value);
                        if (dateTime) cell.replaceChildren(textNode("span", dateTime[1], "lunch-extension-report-date-part"), " ", dateTime[2]);
                    }
                    if (!cell.textContent.trim() || cell.textContent === "—") cell.dataset.empty = "true";
                    row.appendChild(cell);
                });
                nodes.adjustments.appendChild(row);
            });
        }
        renderAdjustmentPagination(data, nodes);
    }

    function init() {
        const root = document.getElementById("lunch-extension-statistics-page");
        if (!root || !window.frappe) return;
        document.title = "Thống kê suất ăn theo tháng | VNPT Tuyên Quang";
        const current = new Date();
        const monthSelect = document.getElementById("monthly-statistics-month");
        const yearSelect = document.getElementById("monthly-statistics-year");
        const apply = document.getElementById("monthly-statistics-apply");
        const message = document.getElementById("monthly-statistics-message");
        const nodes = {
            head: document.getElementById("monthly-statistics-head"), body: document.getElementById("monthly-statistics-body"),
            foot: document.getElementById("monthly-statistics-foot"), summary: document.getElementById("monthly-statistics-summary"),
            adjustments: document.getElementById("monthly-adjustments-body"), adjustmentSummary: document.getElementById("monthly-adjustments-summary"),
            adjustmentPagination: document.getElementById("monthly-adjustments-pagination"),
            adjustmentPageSize: document.getElementById("monthly-adjustments-page-size"),
            adjustmentPage: document.getElementById("monthly-adjustments-page"),
            adjustmentPageSummary: document.getElementById("monthly-adjustments-page-summary"),
            adjustmentRange: document.getElementById("monthly-adjustments-range"),
            adjustmentFirst: document.getElementById("monthly-adjustments-first"),
            adjustmentPrevious: document.getElementById("monthly-adjustments-previous"),
            adjustmentNext: document.getElementById("monthly-adjustments-next"),
            adjustmentLast: document.getElementById("monthly-adjustments-last"),
        };
        const adjustmentPageLabel = nodes.adjustmentPage.closest("label");
        adjustmentPageLabel.parentElement.prepend(adjustmentPageLabel, nodes.adjustmentPageSummary);
        let requestedAdjustmentPage = 1;
        let appliedPeriod = null;
        for (let month = 1; month <= 12; month += 1) {
            const option = document.createElement("option");
            option.value = month;
            option.textContent = `Tháng ${month}`;
            if (month === current.getMonth() + 1) option.selected = true;
            monthSelect.appendChild(option);
        }
        for (let year = current.getFullYear(); year >= current.getFullYear() - 5; year -= 1) {
            const option = document.createElement("option");
            option.value = year;
            option.textContent = year;
            yearSelect.appendChild(option);
        }
        function setLoading(isLoading) {
            apply.disabled = isLoading;
            [nodes.adjustmentFirst, nodes.adjustmentPrevious, nodes.adjustmentNext, nodes.adjustmentLast, nodes.adjustmentPage, nodes.adjustmentPageSize].forEach((node) => { node.disabled = isLoading; });
        }
        async function load(page, useNewPeriod = false, revealAdjustments = false) {
            requestedAdjustmentPage = Math.max(1, Number(page || requestedAdjustmentPage || 1));
            const pageSize = Number(nodes.adjustmentPageSize.value || 20);
            if (!allowedPageSizes.has(pageSize)) return;
            setLoading(true);
            message.textContent = "Đang tải số liệu…";
            try {
                const period = useNewPeriod || !appliedPeriod ? { month: monthSelect.value, year: yearSelect.value } : appliedPeriod;
                const result = await call({ ...period, adjustment_page: requestedAdjustmentPage, adjustment_page_size: pageSize });
                if (!result || !result.success) throw new Error("Không nhận được dữ liệu thống kê.");
                appliedPeriod = period;
                requestedAdjustmentPage = Number((result.adjustment_pagination || {}).page || 1);
                renderReport(result, nodes);
                if (revealAdjustments) nodes.adjustments.closest(".lunch-extension-report-table-wrap").scrollIntoView({ block: "start" });
                message.textContent = "";
            } catch (error) {
                message.textContent = "Không thể tải thống kê. Vui lòng thử lại.";
            } finally {
                setLoading(false);
            }
        }
        apply.addEventListener("click", () => { requestedAdjustmentPage = 1; void load(1, true); });

        const loadAdjustmentPage = (page) => void load(page, false, true);
        nodes.adjustmentPageSize.addEventListener("change", () => loadAdjustmentPage(1));
        nodes.adjustmentFirst.addEventListener("click", () => loadAdjustmentPage(1));
        nodes.adjustmentPrevious.addEventListener("click", () => loadAdjustmentPage(Math.max(1, requestedAdjustmentPage - 1)));
        nodes.adjustmentNext.addEventListener("click", () => loadAdjustmentPage(requestedAdjustmentPage + 1));
        nodes.adjustmentLast.addEventListener("click", () => loadAdjustmentPage(Number(nodes.adjustmentPage.max || 1)));
        nodes.adjustmentPage.addEventListener("keydown", (event) => {
            if (event.key !== "Enter") return;
            event.preventDefault();
            const maximum = Number(nodes.adjustmentPage.max || 1);
            const page = Number(nodes.adjustmentPage.value);
            if (!Number.isInteger(page) || page < 1 || page > maximum) { nodes.adjustmentPage.value = requestedAdjustmentPage; return; }
            loadAdjustmentPage(page);
        });
        void load(1);
    }

    // Web templates can load this standalone extension asset before Frappe's
    // web bundle installs and drains its ready queue.  Keep the normal Frappe
    // path, with a DOM-ready fallback guarded so the report loads once only.
    let initialized = false;
    const start = () => {
        if (initialized) return;
        // On website routes the parser can reach this asset before the web
        // bundle defines ``window.frappe``.  Do not consume the one-time
        // initializer until that dependency exists.
        if (!window.frappe) {
            window.setTimeout(start, 25);
            return;
        }
        initialized = true;
        init();
    };
    if (window.frappe && frappe.ready) frappe.ready(start);
    if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start, { once: true });
    else start();
    // ``frappe.ready`` in this website bundle only queues callbacks.  Schedule
    // one independent turn as well; ``initialized`` makes all entry paths
    // idempotent when Frappe later drains its queue.
    window.setTimeout(start, 0);
})();
