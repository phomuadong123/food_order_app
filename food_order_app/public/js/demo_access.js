(() => {
    "use strict";

    const status = document.querySelector("#presentation-status");
    const directory = document.querySelector("#presentation-links");
    const roleLabel = document.querySelector("#presentation-role");
    const help = document.querySelector("#presentation-help");
    const token = location.hash.slice(1);
    history.replaceState(null, "", location.pathname);

    const tiles = {
        daily: ["Đặt cơm hằng ngày", "Mở bữa ăn đã chuẩn bị sẵn để đăng ký, thay đổi hoặc xem kết quả.",
            "M4 5v5a3 3 0 0 0 6 0V5M7 5v15M17 5c-2 2-3 5-3 8h4m0-8v15"],
        adjustments: ["Điều chỉnh sau hạn", "Xem phiên đã đóng và gửi yêu cầu bổ sung hoặc hủy nếu đủ điều kiện.",
            "M12 8v4l3 2m6-2a9 9 0 1 1-18 0 9 9 0 0 1 18 0"],
        wallet: ["Ví và giao dịch", "Xem số dư, gửi yêu cầu nạp tiền và tra cứu lịch sử giao dịch.",
            "M4 6h14a2 2 0 0 1 2 2v2m-2 0H8a3 3 0 0 0 0 6h12V8M4 6a2 2 0 0 0-2 2v10a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2v-2m-5-3h1"],
        approval: ["Duyệt nạp tiền", "Kiểm tra, duyệt hoặc từ chối yêu cầu nạp tiền.",
            "M5 3h12l3 3v15H5zM17 3v4h4M8 14l3 3 5-6"],
        dailyManagement: ["Quản lý đặt cơm hằng ngày", "Theo dõi các phiên đang mở, đã đóng và thao tác theo vai trò được cấp.",
            "M5 4h14v16H5zM8 8h8m-8 4h8m-8 4h4"],
        guest: ["Đăng ký cơm hội nghị", "Chọn bữa tham dự, xem kết quả và lịch sử theo tình trạng hội nghị.",
            "M4 4h16v16H4zM4 9h16M8 2v4m8-4v4m-7 9 2 2 4-4"],
        conference: ["Quản lý cơm hội nghị", "Tạo phiên, theo dõi khách mời, ghi nhận phản hồi và chốt đăng ký.",
            "M4 4h16v16H4zM4 9h16M8 2v4m8-4v4m-8 10h8"],
        agencies: ["Danh mục cơ quan, đơn vị", "Xem danh sách, thêm cơ quan hoặc xuất danh mục.",
            "M3 20h18M5 20V7h5v13m0 0V4h9v16m-6-12h3m-3 4h3m-3 4h3"],
        kitchen: ["Phục vụ cơm hội nghị", "Theo dõi số suất đã chốt và cập nhật tiến độ phục vụ.",
            "M3 17h18M5 17a7 7 0 1 1 14 0m-7-8V6m-3 0h6"],
        reports: ["Thống kê và báo cáo", "Xem số liệu theo phiên hoặc báo cáo cơm hội nghị theo vai trò được cấp.",
            "M4 4v16h16M8 16v-4m4 4V8m4 8v-6"],
        other: ["Chức năng được cấp", "Mở các tình huống đã được chuẩn bị cho vai trò này.",
            "M4 4h7v7H4zM13 4h7v7h-7zM4 13h7v7H4zM13 13h7v7h-7z"],
    };

    const node = (tag, className, text) => {
        const result = document.createElement(tag);
        if (className) result.className = className;
        if (text) result.textContent = text;
        return result;
    };

    function icon(path) {
        const ns = "http://www.w3.org/2000/svg";
        const svg = document.createElementNS(ns, "svg");
        svg.setAttribute("viewBox", "0 0 24 24");
        svg.setAttribute("aria-hidden", "true");
        svg.setAttribute("focusable", "false");
        const item = document.createElementNS(ns, "path");
        item.setAttribute("d", path);
        svg.append(item);
        return svg;
    }

    function localLink(raw) {
        try {
            const url = new URL(raw);
            const slotHost = /^show-[a-f0-9]{16}\.(.+)$/;
            const current = slotHost.exec(location.hostname), target = slotHost.exec(url.hostname);
            const loopback = current && (current[1] === "localhost" || current[1].endsWith(".localhost"));
            if (current && target && current[1] === target[1] && url.protocol === location.protocol
                && (url.protocol === "https:" || (url.protocol === "http:" && loopback))
                && url.port === location.port && url.port !== "8085" && url.pathname === "/trai-nghiem" && !url.search
                && !url.username && !url.password && /^#[a-f0-9]{64}$/.test(url.hash)) return url.href;
        } catch {
            // Ignore an unusable display link without exposing its contents.
        }
        return null;
    }

    function category(item, group) {
        if (group === "C") return item.title.startsWith("Duyệt") ? "approval" : "wallet";
        if (group === "D" || group === "E") return item.title.startsWith("Thống kê") ? "reports" : "dailyManagement";
        if (group === "G") return item.title.startsWith("Danh mục") ? "agencies" : "conference";
        return { A: "daily", B: "adjustments", F: "guest", H: "kitchen", I: "reports" }[group] || "other";
    }

    function role(groups, first) {
        if (groups.has("E") || groups.has("G")) return "Quản trị";
        if (groups.has("D") || groups.has("H")) return "Quản trị bếp";
        if (groups.has("F")) return "Đại biểu";
        if (groups.has("A")) return first?.account ? "Người dùng · " + first.account : "Người dùng";
        return "Vai trò được cấp";
    }

    function render(links) {
        if (!Array.isArray(links)) throw new Error();
        const available = new Map();
        const groups = new Set();
        let first;
        for (const item of links) {
            if (!item || typeof item.title !== "string" || typeof item.group !== "string") continue;
            const href = localLink(item.url);
            if (!href) continue;
            const group = item.group.split(".")[0];
            groups.add(group);
            first ||= item;
            const key = category(item, group);
            if (!available.has(key)) available.set(key, []);
            available.get(key).push({ title: item.title, href });
        }
        if (!available.size) throw new Error();
        roleLabel.textContent = role(groups, first);
        roleLabel.hidden = false;
        for (const [key, [name, description, drawing]] of Object.entries(tiles)) {
            const items = available.get(key);
            if (!items) continue;
            const section = node("section", "vpt-dashboard-tile");
            const glyph = node("span", "vpt-dashboard-icon");
            glyph.append(icon(drawing));
            section.append(glyph, node("h2", "vpt-dashboard-tile-title", name),
                node("p", "vpt-dashboard-description", description));
            const actions = node("ul", "vpt-dashboard-actions");
            for (const item of items) {
                const row = node("li");
                const link = node("a", "vpt-dashboard-action");
                link.href = item.href;
                link.target = "_blank";
                link.rel = "noopener noreferrer";
                const arrow = node("span", "vpt-dashboard-arrow", "↗");
                arrow.setAttribute("aria-hidden", "true");
                link.append(node("span", "", item.title), arrow);
                row.append(link);
                actions.append(row);
            }
            section.append(actions);
            directory.append(section);
        }
        status.textContent = "";
        status.hidden = true;
        help.hidden = false;
        directory.hidden = false;
    }

    async function open() {
        if (!token) throw new Error();
        const response = await fetch("/api/method/food_order_app.demo_access.redeem", {
            method: "POST", cache: "no-store", referrerPolicy: "no-referrer",
            body: new URLSearchParams({ token }),
        });
        if (!response.ok) throw new Error();
        const { message } = await response.json();
        if (message?.target) {
            location.replace(message.target);
            return;
        }
        render(message?.links);
    }

    open().catch(() => {
        status.textContent = "Không mở được trang chức năng. Vui lòng mở lại liên kết đã được cấp.";
        status.dataset.error = "1";
    });
})();
