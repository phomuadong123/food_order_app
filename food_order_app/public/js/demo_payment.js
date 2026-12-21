(() => {
    const status = document.querySelector("#wallet-status");
    const form = document.querySelector("#wallet-credit");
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
    function draw(container, headings, rows) {
        const table = document.createElement("table");
        const header = table.createTHead().insertRow();
        for (const title of headings) {
            const column = document.createElement("th");
            column.textContent = title;
            header.append(column);
        }
        const body = table.createTBody();
        for (const values of rows) {
            const row = body.insertRow();
            for (const value of values) row.insertCell().append(value);
        }
        container.replaceChildren(rows.length ? table : "Chưa có giao dịch.");
        container.classList.toggle("vpt-table", rows.length > 0);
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
                            if (!window.confirm(label + " yêu cầu của " + row.full_name + "?")) return;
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
            }));
        draw(document.querySelector("#wallet-transactions"), ["Loại", "Số tiền", "Thời gian", "Nội dung"],
            data.transactions.map(row => [names[row.type] || "Giao dịch", money(row.amount), timestamp(row.creation), row.description || ""]));
    }
    form.addEventListener("submit", async event => {
        event.preventDefault();
        const button = form.querySelector("button");
        button.disabled = true;
        try {
            const args = Object.fromEntries(new FormData(form));
            if (typeof window.__VPTUTQ_E2E_RUN__ === "string") args.test_run = window.__VPTUTQ_E2E_RUN__;
            await call("request_credit", args);
            form.reset();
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
