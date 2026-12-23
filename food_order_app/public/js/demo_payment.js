(() => {
    const status = document.querySelector("#wallet-status");
    const form = document.querySelector("#wallet-credit");
    const amountInput = form.elements.amount;
    const amountError = document.querySelector("#wallet-amount-error");
    const money = value => new Intl.NumberFormat("vi-VN").format(Number(value || 0)) + " ₫";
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
    function draw(container, headings, rows, emptyMessage = "Chưa có dữ liệu.") {
        const pageSize = 10;
        let page = 0;

        function render() {
            if (!rows.length) {
                container.classList.remove("vpt-table");
                container.textContent = emptyMessage;
                return;
            }
            const pages = Math.ceil(rows.length / pageSize);
            const tableWrap = document.createElement("div");
            tableWrap.className = "vpt-table";
            const table = document.createElement("table");
            const header = table.createTHead().insertRow();
            for (const title of headings) {
                const column = document.createElement("th");
                column.textContent = title;
                header.append(column);
            }
            const body = table.createTBody();
            for (const values of rows.slice(page * pageSize, (page + 1) * pageSize)) {
                const row = body.insertRow();
                for (const value of values) row.insertCell().append(value);
            }
            tableWrap.append(table);
            container.replaceChildren(tableWrap);
            if (pages > 1) {
                const pager = document.createElement("div");
                pager.className = "vpt-pager";
                const previous = document.createElement("button");
                previous.type = "button";
                previous.textContent = "Trang trước";
                previous.disabled = page === 0;
                previous.addEventListener("click", () => { page -= 1; render(); });
                const summary = document.createElement("span");
                summary.setAttribute("aria-live", "polite");
                summary.textContent = `Trang ${page + 1}/${pages}`;
                const next = document.createElement("button");
                next.type = "button";
                next.textContent = "Trang sau";
                next.disabled = page + 1 === pages;
                next.addEventListener("click", () => { page += 1; render(); });
                pager.append(previous, summary, next);
                container.append(pager);
            }
        }

        render();
    }

    function transactionDescription(row) {
        const description = String(row.description || "");
        if (description.startsWith("Hoàn tác thao tác")) return "Đã hoàn tác một điều chỉnh theo quyết định quản trị.";
        if (description.startsWith("Hoàn tiền điều chỉnh qua yêu cầu")) return "Hoàn tiền sau khi điều chỉnh yêu cầu.";
        if (description.startsWith("Điều chỉnh bổ sung qua yêu cầu")) return "Điều chỉnh bổ sung theo yêu cầu đã duyệt.";
        return description || "Giao dịch đã được ghi nhận.";
    }
    async function refresh() {
        const data = await call("read_wallet");
        document.querySelector("#wallet-balance").textContent = data.approve ? data.person :
            data.person + " · Số dư " + money(data.balance);
        form.hidden = data.approve;
        draw(document.querySelector("#wallet-requests"), ["Người yêu cầu", "Số tiền", "Thời gian", "Trạng thái", "Thao tác"],
            data.requests.map(row => {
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
                                message: `${label} yêu cầu của ${row.full_name}?`,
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
                                status.textContent = "Không cập nhật được yêu cầu.";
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
                return [row.full_name, money(row.amount), timestamp(row.creation), state, actions];
            }), "Chưa có yêu cầu nạp tiền.");
        draw(document.querySelector("#wallet-transactions"), ["Loại", "Số tiền", "Thời gian", "Nội dung"],
            data.transactions.map(row => [names[row.type] || "Giao dịch", money(row.amount), timestamp(row.creation), transactionDescription(row)]),
            "Chưa có giao dịch.");
    }
    function validateAmount() {
        const value = Number(amountInput.value);
        const valid = Number.isInteger(value) && value >= 1000 && value <= 1000000;
        amountInput.setAttribute("aria-invalid", String(!valid));
        amountError.textContent = valid ? "" : "Nhập số tiền từ 1.000 đến 1.000.000 đồng.";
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
        const button = form.querySelector("button");
        button.disabled = true;
        try {
            const args = Object.fromEntries(new FormData(form));
            if (typeof window.__VPTUTQ_E2E_RUN__ === "string") args.test_run = window.__VPTUTQ_E2E_RUN__;
            await call("request_credit", args);
            form.reset();
            amountInput.removeAttribute("aria-invalid");
            amountError.textContent = "";
            await refresh();
            status.textContent = "Đã gửi yêu cầu nạp tiền.";
        } catch {
            status.textContent = "Không gửi được yêu cầu nạp tiền.";
        } finally {
            button.disabled = false;
        }
    });
    refresh().catch(() => { status.textContent = "Không tải được thông tin tài khoản."; });
})();
