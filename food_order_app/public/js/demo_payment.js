(() => {
    const displayPersonName = row => row?.display_name || row?.real_name ||
        (row?.zalo_name ? "Tên Zalo: " + row.zalo_name : row?.full_name ? "Tên ghi nhận trước đây: " + row.full_name : "Chưa có họ tên");
    const status = document.querySelector("#wallet-status");
    const form = document.querySelector("#wallet-credit");
    const amountInput = form.elements.amount;
    const amountError = document.querySelector("#wallet-amount-error");
    const numberFormat = new Intl.NumberFormat("vi-VN");
    const money = value => numberFormat.format(Number(value || 0)) + "\u00a0₫";
    const timestamp = value => value ? value.slice(11, 16) + ", " + value.slice(0, 10).split("-").reverse().join("/") : "";
    const names = { Pending: "Chờ duyệt", Approved: "Đã duyệt", Rejected: "Đã từ chối", Deposit: "Nạp tiền", Pay: "Thanh toán", Refund: "Hoàn tiền" };
    async function call(method, args) {
        const csrf = document.cookie.split("; ").find(value => value.startsWith("lunch_vote_csrf="))?.split("=")[1];
        const response = await fetch("/api/method/food_order_app.demo_payment." + method, args ? {
            method: "POST", headers: { "X-Lunch-Vote-CSRF": csrf }, body: new URLSearchParams(args),
        } : { cache: "no-store" });
        if (!response.ok) throw new Error();
        return (await response.json()).message;
    }
    function draw(container, headings, rows, rowValues, tableLabel, emptyMessage = "Chưa có dữ liệu.") {
        const pageSize = 10;
        if (!rows.length) {
            container.textContent = emptyMessage;
            return;
        }
        let page = 0;
        const pages = Math.ceil(rows.length / pageSize);
        const tableWrap = document.createElement("div");
        tableWrap.className = "vpt-table";
        tableWrap.tabIndex = 0;
        tableWrap.setAttribute("role", "region");
        tableWrap.setAttribute("aria-label", tableLabel);
        const table = document.createElement("table");
        const header = table.createTHead().insertRow();
        for (const title of headings) {
            const column = document.createElement("th");
            column.scope = "col";
            column.textContent = title;
            header.append(column);
        }
        const body = table.createTBody();
        tableWrap.append(table);
        container.replaceChildren(tableWrap);

        const pager = document.createElement("div");
        pager.className = "vpt-pager";
        pager.setAttribute("role", "group");
        pager.setAttribute("aria-label", "Phân trang: " + tableLabel);
        const previous = document.createElement("button");
        previous.type = "button";
        previous.textContent = "Trang trước";
        const summary = document.createElement("span");
        summary.setAttribute("role", "status");
        const next = document.createElement("button");
        next.type = "button";
        next.textContent = "Trang sau";

        function renderPage() {
            // Build only the visible page, especially for queues with two actions per request.
            const batch = document.createDocumentFragment();
            for (const record of rows.slice(page * pageSize, (page + 1) * pageSize)) {
                const row = document.createElement("tr");
                for (const value of rowValues(record)) row.insertCell().append(value);
                batch.append(row);
            }
            body.replaceChildren(batch);
            previous.disabled = page === 0;
            next.disabled = page + 1 === pages;
            summary.textContent = `Trang ${page + 1}/${pages}`;
        }

        function turn(delta, trigger, alternative) {
            const moveFocus = document.activeElement === trigger;
            page += delta;
            renderPage();
            // Disabling the last-used button would otherwise drop the keyboard position.
            if (moveFocus && trigger.disabled) alternative.focus();
        }
        if (pages > 1) {
            previous.addEventListener("click", () => turn(-1, previous, next));
            next.addEventListener("click", () => turn(1, next, previous));
            pager.append(previous, summary, next);
            container.append(pager);
        }
        renderPage();
    }

    function transactionDescription(row) {
        const description = String(row.display_description || row.description || "");
        if (description.startsWith("Hoàn tác thao tác")) return "Đã hoàn tác một điều chỉnh theo quyết định quản trị.";
        if (description.startsWith("Hoàn tiền điều chỉnh qua yêu cầu")) return "Hoàn tiền sau khi điều chỉnh yêu cầu.";
        if (description.startsWith("Điều chỉnh bổ sung qua yêu cầu")) return "Điều chỉnh bổ sung theo yêu cầu đã duyệt.";
        return description || "Giao dịch đã được ghi nhận.";
    }
    const preview = document.querySelector("#wallet-preview");
    const generate = document.querySelector("#generate-qr-btn");
    const confirm = document.querySelector("#confirm-payment-btn");
    const edit = document.querySelector("#wallet-edit");
    const from = document.querySelector("#trans-from-date");
    const to = document.querySelector("#trans-to-date");
    const filterStatus = document.querySelector("#wallet-filter-status");
    let prepared = null, busy = false, latest = null, appliedFrom = "", appliedTo = "";
    function resetPreview() {
        prepared = null;
        preview.hidden = confirm.hidden = edit.hidden = true;
        generate.hidden = false;
        amountInput.readOnly = false;
    }
    function inRange(row) {
        const day = String(row.creation || "").slice(0,10);
        return (!appliedFrom || day >= appliedFrom) && (!appliedTo || day <= appliedTo);
    }
    function knownDecision(data, request) {
        if (!data?.approve || !request) return null;
        const row = data.requests.find(item => item.name === request);
        return row && (row.status === "Approved" || row.status === "Rejected") ? row.status : null;
    }

    function renderWallet(data) {

        document.querySelector("#wallet-balance").textContent = data.approve ? data.person :
            data.person + " · Số dư " + money(data.balance);
        form.hidden = data.approve;
        draw(document.querySelector("#wallet-requests"), ["Người yêu cầu", "Số tiền", "Thời gian", "Trạng thái", "Thao tác"],
            data.requests.filter(inRange), row => {
                const actions = document.createElement("div");
                actions.className = "vpt-actions";
                if (data.approve && row.status === "Pending") {
                    for (const [decision, label] of [["Approved", "Duyệt"], ["Rejected", "Từ chối"]]) {
                        const button = document.createElement("button");
                        button.textContent = label;
                        button.dataset.decision = decision;
                        button.addEventListener("click", async () => {
                            const accepted = await window.vptutqConfirm({
                                title: decision === "Approved" ? "Duyệt yêu cầu nạp tiền" : "Từ chối yêu cầu nạp tiền",
                                message: `${label} yêu cầu nạp ${money(row.amount)} của ${displayPersonName(row)}?`,
                                confirmLabel: label,
                                cancelLabel: "Quay lại",
                                intent: decision === "Approved" ? "success" : "danger",
                            });
                            if (!accepted) return;
                            button.disabled = true;
                            try {
                                await call("decide", { request: row.name, decision });
                                await refresh();
                                status.textContent = "Đã cập nhật yêu cầu.";
                            } catch {
                                const current = await refresh().catch(() => null);
                                const decisionState = knownDecision(current, row.name);
                                status.textContent = decisionState
                                    ? "Yêu cầu đã được xử lý: " + names[decisionState] + "."
                                    : "Không cập nhật được yêu cầu.";
                            } finally {
                                button.disabled = false;
                            }
                        });
                        actions.append(button);
                    }
                }
                const state = document.createElement("span");
                state.textContent = names[row.status] || "";
                state.className = "vpt-state";
                state.dataset.state = row.status;
                return [displayPersonName(row), money(row.amount), timestamp(row.creation), state, actions];
            }, "Lịch sử yêu cầu nạp tiền", "Chưa có yêu cầu nạp tiền.");
        draw(document.querySelector("#wallet-transactions"), ["Loại", "Số tiền", "Thời gian", "Nội dung"],
            data.transactions.filter(inRange), row => [names[row.type] || "Giao dịch", money(row.amount), timestamp(row.creation), transactionDescription(row)], "Lịch sử giao dịch",
            "Chưa có giao dịch.");
    }
    async function refresh() {
        latest = await call("read_wallet");
        renderWallet(latest);
        return latest;
    }
    document.querySelector("#transaction-filters").addEventListener("submit", event => {
        event.preventDefault();
        if (from.value && to.value && from.value > to.value) {
            filterStatus.textContent = "Từ ngày không được sau Đến ngày.";
            return;
        }
        appliedFrom = from.value;
        appliedTo = to.value;
        filterStatus.textContent = "";
        if (latest) renderWallet(latest);
    });
    function validateAmount() {
        const value = Number(amountInput.value);
        const valid = Number.isInteger(value) && value >= 10000 && value <= 1000000;
        amountInput.setAttribute("aria-invalid", String(!valid));
        amountError.textContent = valid ? "" : "Nhập số tiền từ 10.000 đến 1.000.000 đồng.";
        return valid;
    }
    form.noValidate = true;
    amountInput.addEventListener("input", () => {
        if (amountInput.value && validateAmount()) amountError.textContent = "";
    });
    form.addEventListener("submit", async event => {
        event.preventDefault();
        if (!validateAmount()) {
            amountInput.focus();
            return;
        }
        if (busy || prepared !== null) return;
        prepared = Number(amountInput.value);
        amountInput.readOnly = true;
        document.querySelector("#wallet-preview-amount").textContent = "Số tiền: " + money(prepared);
        preview.hidden = confirm.hidden = edit.hidden = false;
        generate.hidden = true;
        confirm.focus();
    });
    edit.addEventListener("click", () => { if (!busy) { resetPreview(); amountInput.focus(); } });
    confirm.addEventListener("click", async () => {
        if (busy || prepared === null) return;
        busy = true;
        const args = { amount: String(prepared) };
        prepared = null; // Consume once before awaiting the server.
        confirm.disabled = edit.disabled = true;
        try {
            if (typeof window.__VPTUTQ_E2E_RUN__ === "string") args.test_run = window.__VPTUTQ_E2E_RUN__;
            await call("request_credit", args);
            form.reset();
            resetPreview();
            amountInput.removeAttribute("aria-invalid");
            amountError.textContent = "";
            status.textContent = "Đã gửi yêu cầu nạp tiền.";
        } catch {
            resetPreview();
            status.textContent = "Chưa xác nhận được kết quả. Hãy kiểm tra Lịch sử nạp tiền trước khi gửi lại.";
        } finally {
            busy = false;
            confirm.disabled = edit.disabled = false;
            await refresh().catch(() => { status.textContent += " Không tải được lịch sử; hãy tải lại trang."; });
        }
    });
    refresh().catch(() => { status.textContent = "Không tải được thông tin tài khoản."; });
})();
