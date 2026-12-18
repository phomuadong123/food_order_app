(() => {
    "use strict";

    const content = document.querySelector("#vpt-content");
    const guest = document.querySelector("#vpt-guest");
    const dialog = document.querySelector("#vpt-dialog");
    const notice = document.querySelector("#vpt-status");
    const prefix = "/api/method/food_order_app.conference.";
    const periods = ["Sáng", "Trưa", "Tối"];
    const guestFields = [
        ["guest_code", "Mã khách mời", "text", true], ["full_name", "Họ và tên", "text", true],
        ["position", "Chức vụ"], ["agency", "Cơ quan, đơn vị", "agency", true],
        ["phone", "Số điện thoại", "tel"], ["zalo_id", "Zalo User ID"],
        ["zalo_verified", "Đã xác minh liên kết", "checkbox"],
        ["oa_follow", "Quan tâm OA", ["Chưa xác minh", "Có", "Không"]],
        ["active", "Hoạt động", "checkbox"], ["notes", "Ghi chú", "textarea"],
    ];
    const agencyFields = [
        ["agency_code", "Mã cơ quan", "text", true], ["agency_name", "Tên cơ quan, đơn vị", "text", true],
        ["abbreviation", "Tên viết tắt"], ["active", "Hoạt động", "checkbox"], ["notes", "Ghi chú", "textarea"],
    ];
    const conferenceFields = [
        ["conference_code", "Mã hội nghị", "text", true], ["conference_name", "Tên hội nghị", "text", true],
        ["organizer", "Đơn vị tổ chức", "agency", true], ["description", "Nội dung", "textarea"],
        ["starts_on", "Hội nghị bắt đầu", "datetime-local", true], ["ends_on", "Hội nghị kết thúc", "datetime-local", true],
        ["registration_starts_on", "Bắt đầu đăng ký", "datetime-local", true],
        ["venue", "Địa điểm hội nghị", "text", true], ["deadline", "Hạn xác nhận", "datetime-local", true],
        ["coordinator", "Người phụ trách"], ["contact", "Thông tin liên hệ"],
        ["message", "Nội dung gửi xin ý kiến", "textarea"], ["notes", "Ghi chú", "textarea"],
    ];

    function el(tag, attributes = {}, ...children) {
        const element = document.createElement(tag);
        for (const [key, value] of Object.entries(attributes)) {
            if (value !== undefined && value !== null && value !== false) {
                element.setAttribute(key, value === true ? "" : value);
            }
        }
        for (const child of children.flat()) {
            if (child !== undefined && child !== null) element.append(child instanceof Node ? child : String(child));
        }
        return element;
    }

    function status(message = "", error = false) {
        notice.textContent = message;
        notice.toggleAttribute("data-error", error);
    }

    function csrfHeaders() {
        const voteCsrf = document.cookie.split("; ").find(value => value.startsWith("lunch_vote_csrf="));
        return {
            "X-Frappe-CSRF-Token": document.querySelector("meta[name=vpt-csrf]").content,
            "X-Lunch-Vote-CSRF": voteCsrf?.split("=", 2)[1] || "",
        };
    }

    async function api(method, args = {}, post = false, namespace = "api") {
        const params = new URLSearchParams(Object.entries(args).filter(([, value]) => value != null)
            .map(([key, value]) => [key, typeof value === "object" ? JSON.stringify(value) : value]));
        const url = prefix + namespace + "." + method;
        const response = await fetch(post ? url : url + "?" + params, {
            method: post ? "POST" : "GET", cache: "no-store",
            headers: post ? csrfHeaders() : {},
            body: post ? params : undefined,
        });
        const result = await response.json();
        if (!response.ok || result.exc_type) {
            let message = "Không thực hiện được thao tác. Vui lòng thử lại.";
            if (["ValidationError", "PermissionError", "MandatoryError"].includes(result.exc_type) && result._server_messages) {
                try {
                    const entry = JSON.parse(JSON.parse(result._server_messages)[0]);
                    const parsed = new DOMParser().parseFromString(entry.message, "text/html");
                    message = parsed.body.textContent || message;
                } catch { /* Keep the generic message for malformed errors. */ }
            }
            throw new Error(message);
        }
        return result.message;
    }

    function button(label, action, options = {}) {
        const node = el("button", { type: "button", ...options }, label);
        node.addEventListener("click", async () => {
            node.disabled = true;
            status();
            try { await action(); }
            catch (error) { status(error.message, true); }
            finally { node.disabled = false; }
        });
        return node;
    }

    function select(name, options, value) {
        const node = el("select", { name });
        for (const option of options) {
            const [key, label] = Array.isArray(option) ? option : [option, option];
            node.append(el("option", { value: key }, label));
        }
        node.value = value ?? node.options[0]?.value ?? "";
        return node;
    }

    function field(definition, value, agencies = []) {
        const [name, label, type = "text", required] = definition;
        let input;
        if (type === "agency") input = select(name, [["", "Chọn cơ quan"], ...agencies.map(row => [row.name, row.agency_name])], value);
        else if (Array.isArray(type)) input = select(name, type, value);
        else if (type === "textarea") input = el("textarea", { name }, value);
        else if (type === "checkbox") input = el("input", { name, type, checked: Boolean(value) });
        else input = el("input", { name, type, value: type === "datetime-local" ? value?.replace(" ", "T").slice(0, 16) : value });
        input.required = Boolean(required);
        return el("label", {}, label, input);
    }

    function values(form) {
        const data = Object.fromEntries(new FormData(form));
        for (const box of form.querySelectorAll("input[type=checkbox][name]")) data[box.name] = Number(box.checked);
        return data;
    }

    function table(headers, rows) {
        const head = el("thead", {}, el("tr", {}, headers.map(label => el("th", { scope: "col" }, label))));
        const body = el("tbody");
        body.replaceChildren(...(rows.length ? rows.map(row => el("tr", {}, row.map(value => el("td", {}, value))))
            : [el("tr", {}, el("td", { colspan: headers.length }, "Chưa có dữ liệu."))]));
        return el("div", { class: "vpt-table" }, el("table", {}, head, body));
    }

    function modal(title, elements, submit, label = "Lưu") {
        const form = el("form", {}, elements);
        const errorMessage = el("p", { role: "alert" });
        const close = button(submit ? "Hủy" : "Đóng", () => dialog.close());
        const save = el("button", { type: "submit", class: "vpt-primary" }, label);
        form.append(errorMessage, el("div", { class: "vpt-actions" }, close, submit ? save : null));
        if (submit) form.addEventListener("submit", async event => {
            event.preventDefault();
            save.disabled = true;
            errorMessage.textContent = "";
            try { await submit(form); dialog.close(); }
            catch (error) { errorMessage.textContent = error.message; }
            finally { save.disabled = false; }
        });
        dialog.replaceChildren(el("h2", {}, title), form);
        dialog.showModal();
    }

    function excel(label, kind, conference = "") {
        return el("a", { class: "vpt-primary", href: prefix + "spreadsheets.export_xlsx?"
            + new URLSearchParams({ kind, conference }) }, label);
    }

    function upload(kind, refresh, conference = "") {
        return button("Nhập Excel", () => {
            const input = el("input", { type: "file", accept: ".xlsx", required: true });
            modal("Nhập Excel", input, async () => {
                const data = new FormData();
                data.append("file", input.files[0]);
                data.append("kind", kind);
                data.append("conference", conference);
                const response = await fetch(prefix + "spreadsheets.import_xlsx", {
                    method: "POST", body: data,
                    headers: csrfHeaders(),
                });
                const result = await response.json();
                if (!response.ok || result.exc_type) throw new Error(result._server_messages
                    ? JSON.parse(JSON.parse(result._server_messages)[0]).message
                    : "Không nhập được tệp. Hãy dùng đúng mẫu Excel.");
                await refresh();
                status("Đã nhập " + result.message + " dòng.");
            }, "Nhập");
        });
    }

    async function catalog(kind) {
        const title = kind === "guest" ? "Danh mục khách mời" : "Danh mục cơ quan, đơn vị";
        const definitions = kind === "guest" ? guestFields : agencyFields;
        const [records, agencies] = await Promise.all([api("catalog", { kind }), kind === "guest" ? api("catalog", { kind: "agency" }) : []]);
        const agencyNames = new Map(agencies.map(row => [row.name, row.agency_name]));
        const search = el("input", { placeholder: "Tìm theo tên, mã, chức vụ hoặc số điện thoại", "aria-label": "Tìm kiếm" });
        const agencyFilter = select("", [["", "Tất cả cơ quan"], ...agencies.map(row => [row.name, row.agency_name])]);
        agencyFilter.setAttribute("aria-label", "Lọc theo cơ quan");
        const active = select("", [["", "Tất cả trạng thái"], ["1", "Đang hoạt động"], ["0", "Ngừng sử dụng"]]);
        active.setAttribute("aria-label", "Lọc theo trạng thái");
        const results = el("div");
        const edit = (record = { active: 1 }) => modal(record.name ? "Cập nhật" : "Thêm mới",
            el("div", { class: "vpt-grid" }, definitions.map(def => field(def, record[def[0]], agencies))),
            async form => {
                await api("save_catalog", { kind, name: record.name, values: values(form) }, true);
                await catalog(kind);
                status("Đã lưu danh mục.");
            });
        function draw() {
            const query = search.value.toLocaleLowerCase("vi").trim();
            const shown = records.filter(row => (!agencyFilter.value || row.agency === agencyFilter.value)
                && (!active.value || Number(active.value) === row.active)
                && [...Object.values(row), agencyNames.get(row.agency)].join(" ").toLocaleLowerCase("vi").includes(query));
            const headers = kind === "guest" ? ["Mã", "Họ và tên", "Chức vụ", "Cơ quan", "Điện thoại", "Zalo", "Trạng thái", ""]
                : ["Mã", "Tên cơ quan", "Tên viết tắt", "Trạng thái", ""];
            results.replaceChildren(table(headers, shown.map(row => [
                ...(kind === "guest" ? [row.guest_code, row.full_name, row.position, agencyNames.get(row.agency),
                    row.phone, row.zalo_verified ? "Đã xác minh" : "Chưa xác minh"]
                    : [row.agency_code, row.agency_name, row.abbreviation]),
                row.active ? "Đang hoạt động" : "Ngừng sử dụng", button("Sửa", () => edit(row)),
            ])));
        }
        for (const element of [search, agencyFilter, active]) element.addEventListener("input", draw);
        draw();
        content.replaceChildren(el("h1", {}, title), el("div", { class: "vpt-actions" },
            button("Thêm mới", () => edit(), { class: "vpt-primary" }), upload(kind, () => catalog(kind)),
            excel("Tải mẫu", kind + "_template"), excel("Xuất Excel", kind)),
        el("div", { class: "vpt-grid" }, search, kind === "guest" ? agencyFilter : null, active), results);
    }

    async function conferenceForm(record = {}) {
        const [agencies, guests] = await Promise.all([
            api("catalog", { kind: "agency" }), record.name ? [] : api("zalo_users"),
        ]);
        const picker = record.name ? null : guestPicker(guests);
        const meals = el("div");
        function addMeal(row = {}) {
            const index = meals.children.length + 1;
            const fields = el("div", { class: "vpt-grid", "data-meal": index },
                field(["meal_date", "Ngày ăn", "date", true], row.meal_date),
                field(["meal_period", "Bữa ăn", periods], row.meal_period),
                field(["venue", "Địa điểm ăn", "text", true], row.venue),
                button("Bỏ bữa", () => fields.remove()));
            meals.append(fields);
        }
        for (const row of record.meals || [{}]) addMeal(row);
        modal(record.name ? "Cập nhật phiên Vote" : "Tạo phiên Vote hội nghị", [
            el("div", { class: "vpt-grid" }, conferenceFields.map(def => field(def, record[def[0]], agencies))),
            el("h2", {}, "Các bữa ăn"), meals, button("Thêm bữa", () => addMeal()),
            picker ? el("h2", {}, "Khách mời từ danh sách Zalo") : null, picker?.node,
        ], async form => {
            const data = values(form);
            data.venue = form.querySelector("input[name=venue]").value;
            data.meals = [...meals.children].map(row => Object.fromEntries(
                [...row.querySelectorAll("[name]")].map(input => [input.name, input.value])));
            if (picker) data.zalo_users = [...picker.picked];
            const name = await api("save_conference", { name: record.name, values: data }, true);
            location.assign("/xac-nhan-com-hoi-nghi?" + new URLSearchParams({ conference: name }));
        }, "Lưu bản nháp");
    }

    async function conferences() {
        const rows = await api("conferences");
        const search = el("input", { placeholder: "Tìm theo tên hoặc mã hội nghị", "aria-label": "Tìm hội nghị" });
        const state = select("", [["", "Tất cả trạng thái"], ...new Set(rows.map(row => row.status))]);
        const results = el("div");
        function draw() {
            const selected = rows.filter(row => (!state.value || row.status === state.value)
                && (row.conference_code + " " + row.conference_name).toLocaleLowerCase("vi")
                    .includes(search.value.toLocaleLowerCase("vi").trim()));
            results.replaceChildren(table(["Mã hội nghị", "Tên hội nghị", "Bắt đầu", "Hạn xác nhận", "Trạng thái", "Thao tác"],
                selected.map(row => [row.conference_code, row.conference_name, row.starts_on, row.deadline,
                    row.status, el("div", { class: "vpt-actions" }, el("a", { href: row.vote_url }, "Mở Vote"),
                        copyTracking(row.tracking_url))])));
        }
        search.addEventListener("input", draw);
        state.addEventListener("change", draw);
        draw();
        content.replaceChildren(el("h1", {}, "Quản lý cơm hội nghị"),
            el("div", { class: "vpt-actions" }, content.dataset.office === "1"
                ? button("Tạo phiên Vote", () => conferenceForm(), { class: "vpt-primary" }) : null,
                excel("Xuất danh sách hội nghị", "conferences")),
            el("div", { class: "vpt-grid" }, search, state), results);
    }

    function answerFields(meals, responses, editable = true) {
        return meals.map(row => {
            const group = el("fieldset", { disabled: !editable },
                el("legend", {}, row.meal_period + " · " + row.meal_date), el("p", {}, row.venue));
            for (const [value, label] of [["yes", "Có tham gia cơm hội nghị"], ["no", "Không tham gia cơm hội nghị"]]) {
                group.append(el("label", {}, el("input", { type: "radio", name: row.name, value,
                    checked: responses[row.name] === value }), label));
            }
            if (!editable && !responses[row.name]) group.append(el("p", {}, "Chưa phản hồi"));
            return group;
        });
    }

    function responseLabel(row, meals) {
        const replies = meals.map(meal => row.answers[meal.name]).filter(Boolean);
        if (!replies.length) return "Chưa phản hồi";
        if (replies.includes("yes")) return "Tham gia";
        if (replies.length < meals.length) return "Phản hồi một phần";
        return "Không tham gia";
    }

    function guestPicker(guests) {
        const units = [...new Set(guests.map(row => row.agency_name).filter(Boolean))].sort();
        const search = el("input", { placeholder: "Tìm theo tên, chức vụ, cơ quan", "aria-label": "Tìm khách" });
        const filter = select("", [["", "Tất cả cơ quan"], ...units]);
        filter.setAttribute("aria-label", "Lọc khách theo cơ quan");
        const list = el("div", { class: "vpt-picker-list" });
        const count = el("strong", { "aria-live": "polite" });
        const showPicked = el("input", { type: "checkbox" });
        const picked = new Set();
        const updateCount = () => { count.textContent = "Đã chọn " + picked.size + " người"; };
        const visibleRows = () => {
            const query = search.value.trim().toLocaleLowerCase("vi");
            return guests.filter(row => (!showPicked.checked || picked.has(row.name))
                && (!filter.value || filter.value === row.agency_name)
                && [row.full_name, row.position, row.agency_name].join(" ").toLocaleLowerCase("vi").includes(query));
        };
        function draw() {
            updateCount();
            const checks = visibleRows().map(row => {
                const box = el("input", { type: "checkbox", checked: picked.has(row.name) });
                box.addEventListener("change", () => {
                    if (box.checked) picked.add(row.name);
                    else picked.delete(row.name);
                    if (showPicked.checked) draw();
                    else updateCount();
                });
                return el("label", {}, box, " " + [row.full_name, row.position, row.agency_name].filter(Boolean).join(" · "));
            });
            list.replaceChildren(...(checks.length ? checks : [el("p", {}, "Không có người dùng phù hợp.")]));
        }
        search.addEventListener("input", draw);
        filter.addEventListener("change", draw);
        showPicked.addEventListener("change", () => { search.value = ""; filter.value = ""; draw(); });
        draw();
        const commands = el("div", { class: "vpt-actions" }, count,
            button("Chọn tất cả kết quả", () => { visibleRows().forEach(row => picked.add(row.name)); draw(); }),
            button("Bỏ chọn tất cả", () => { picked.clear(); draw(); }),
            el("label", {}, showPicked, " Xem người đã chọn"));
        return { picked, node: el("div", {}, el("div", { class: "vpt-grid" }, search, filter), commands, list) };
    }

    async function chooseGuests(conf, refresh) {
        const invited = new Set(conf.invites.map(row => row.zalo_user));
        const picker = guestPicker((await api("zalo_users")).filter(row => !invited.has(row.name)));
        modal("Bổ sung khách mời", picker.node, async () => {
            const { picked } = picker;
            if (!picked.size) throw new Error("Chọn ít nhất một khách mời.");
            await api("add_guests", { conference: conf.name, guests: [...picked] }, true);
            await refresh();
        });
    }

    function copyTracking(path) {
        return button("Sao chép link theo dõi", async () => {
            const url = new URL(path, location.origin).href;
            if (navigator.clipboard) {
                try {
                    await navigator.clipboard.writeText(url);
                    status("Đã sao chép đường dẫn theo dõi.");
                    return;
                } catch { /* Show the URL for manual copying. */ }
            }
            modal("Đường dẫn theo dõi", el("input", { readonly: true, value: url, "aria-label": "Đường dẫn theo dõi" }));
        });
    }

    async function conferenceDetail(name, office) {
        const conf = await api("detail", { name });
        const refresh = guestPage;
        const draft = conf.status === "Bản nháp";
        const open = conf.status === "Đang lấy ý kiến";
        const scheduled = conf.status === "Chưa đến giờ đăng ký";
        const sending = open || scheduled;
        const canInvite = draft || sending;
        const expired = conf.status === "Hết hạn lấy ý kiến";
        const closed = conf.status === "Đã chốt";
        const counts = conf.summary.totals;
        const selected = new Set();
        const transition = async (action, note = "", accept_pending = false, deadline = null) => {
            await api("transition", { conference: name, action, note, accept_pending, deadline }, true);
            await refresh();
            status("Đã cập nhật trạng thái hội nghị.");
        };
        const requestNote = (title, action) => modal(title, field(["note", "Lý do", "textarea", true]),
            form => transition(action, values(form).note), title);
        const send = async mode => {
            if (mode === "selected" && !selected.size) throw new Error("Chọn ít nhất một khách mời.");
            const expected_count = {
                selected: selected.size,
                pending: counts.incomplete,
                all: conf.invites.filter(row => !["Đã gửi giả lập", "Chờ gửi Zalo", "Đang gửi Zalo",
                    "Đã gửi Zalo", "Chưa xác nhận gửi Zalo"].includes(row.delivery)).length,
                new: conf.invites.filter(row => row.delivery === "Chưa gửi").length,
                tracking: mode === "tracking" ? await api("tracking_count") : 0,
            }[mode];
            if (!expected_count) throw new Error("Không có người nhận trong phạm vi này.");
            modal("Gửi thông báo", el("p", {}, "Số người nhận · " + expected_count), async () => {
                const results = mode === "tracking"
                    ? await api("send_tracking", { conference: name, expected_count }, true)
                    : await api("send", { conference: name, mode, invitations: [...selected], expected_count }, true);
                await refresh();
                status(Object.entries(results).filter(([, quantity]) => quantity)
                    .map(([label, quantity]) => label + " " + quantity).join(" · "));
            }, "Xác nhận gửi");
        };
        const commands = el("div", { class: "vpt-actions" },
            el("a", { href: "/com-hoi-nghi" }, "Danh sách hội nghị"),
            el("a", { href: "/com-hoi-nghi?view=service" }, "Tổng hợp phục vụ"),
            copyTracking(conf.tracking_url),
            office && draft ? button("Sửa hội nghị", () => conferenceForm(conf)) : null,
            office && draft ? button("Mở đăng ký", () => transition("open"), { class: "vpt-primary" }) : null,
            office && canInvite ? button("Thêm khách mời", () => chooseGuests(conf, refresh)) : null,
            office && canInvite ? upload("invite", refresh, name) : null,
            office && canInvite ? excel("Mẫu danh sách mời", "invite_template") : null,
            office && conf.can_notify && sending ? button("Gửi tất cả", () => send("all")) : null,
            office && conf.can_notify && sending ? button("Gửi đã chọn", () => send("selected")) : null,
            office && conf.can_notify && sending ? button("Gửi khách mới", () => send("new")) : null,
            office && conf.can_notify && sending ? button("Nhắc chưa phản hồi đủ", () => send("pending")) : null,
            office && conf.can_notify ? button("Gửi link theo dõi cho quản trị và bếp", () => send("tracking")) : null,
            office && (sending || expired) ? button("Chốt danh sách", () => {
                const warning = counts.incomplete
                    ? "Còn " + counts.incomplete + " khách chưa phản hồi đủ các bữa."
                    : "Xác nhận chốt danh sách và khóa phản hồi của khách mời.";
                modal("Chốt danh sách", el("p", {}, warning), () => transition("close", "", true), "Xác nhận chốt");
            }, { class: "vpt-primary" }) : null,
            office && closed ? button("Mở lại", () => modal("Mở lại hội nghị", [
                field(["note", "Lý do", "textarea", true]),
                field(["deadline", "Hạn xác nhận mới", "datetime-local"], conf.deadline),
            ], form => {
                const data = values(form);
                return transition("reopen", data.note, false, data.deadline);
            }, "Mở lại")) : null,
            office && closed ? button("Hoàn thành", () => transition("complete")) : null,
            office && (canInvite || expired) ? button("Hủy hội nghị", () => requestNote("Hủy hội nghị", "cancel")) : null,
            excel("Xuất báo cáo hội nghị", "conference", name));
        const tally = el("div", { class: "vpt-summary" }, [
            ["Khách mời", counts.invited], ["Tham gia", counts.yes], ["Không tham gia", counts.no],
            ["Chưa phản hồi", counts.pending], ["Chỉ từ chối một số bữa", counts.partial],
            ["Tỷ lệ phản hồi", conf.summary.response_rate + "%"],
        ].map(([label, count]) => el("div", {}, el("strong", {}, count), el("span", {}, label))));
        const search = el("input", { placeholder: "Tìm khách mời", "aria-label": "Tìm khách mời" });
        const agency = select("", [["", "Tất cả cơ quan"], ...new Set(conf.invites.map(row => row.agency_name).filter(Boolean))]);
        agency.setAttribute("aria-label", "Lọc theo cơ quan");
        const response = select("", [["", "Mọi phản hồi"], "Tham gia", "Không tham gia", "Chưa phản hồi", "Phản hồi một phần"]);
        response.setAttribute("aria-label", "Lọc theo phản hồi");
        const meal = select("", [["", "Tất cả bữa"], ...conf.meals.map(row => [row.name, row.meal_period + " " + row.meal_date])]);
        meal.setAttribute("aria-label", "Lọc theo bữa đã đăng ký");
        const invites = el("div");
        function draw() {
            const query = search.value.toLocaleLowerCase("vi").trim();
            const rows = conf.invites.filter(row => (!agency.value || row.agency_name === agency.value)
                && (!response.value || responseLabel(row, conf.meals) === response.value)
                && (!meal.value || row.answers[meal.value] === "yes")
                && [row.guest_name, row.position, row.agency_name].join(" ").toLocaleLowerCase("vi").includes(query));
            invites.replaceChildren(table([...(office && sending ? ["Chọn"] : []), "Họ tên", "Chức vụ", "Cơ quan", "Gửi Zalo", "Phản hồi",
                "Bữa đã đăng ký", "Thời gian", "Ghi chú", ...(office ? ["Thao tác"] : [])], rows.map(row => {
                const checkbox = el("input", { type: "checkbox", checked: selected.has(row.name),
                    "aria-label": "Chọn " + row.guest_name });
                checkbox.addEventListener("change", () => checkbox.checked ? selected.add(row.name) : selected.delete(row.name));
                return [...(office && sending ? [checkbox] : []), row.guest_name, row.position, row.agency_name, row.delivery,
                    responseLabel(row, conf.meals), conf.meals.filter(item => row.answers[item.name] === "yes")
                        .map(item => item.meal_period + " " + item.meal_date).join(", "), row.responded_on, row.response_note,
                    ...(office ? [el("div", { class: "vpt-actions" },
                        button("Xem trước", async () => modal("Nội dung gửi",
                            el("p", { class: "vpt-message" }, await api("preview", { conference: name, invitation: row.name })))),
                        open || expired ? button("Ghi nhận thay", () => modal(row.guest_name,
                            [...answerFields(conf.meals, row.answers),
                                field(["source", "Nguồn xác nhận", ["Điện thoại", "Văn bản", "Trực tiếp", "Khác"]]),
                                field(["note", "Ghi chú", "textarea", true])], async form => {
                                const { source, note, ...answers } = values(form);
                                await api("record_response", { conference: name, invitation: row.name, source, note, answers }, true);
                                await refresh();
                            })) : null,
                        canInvite && row.delivery === "Chưa gửi" && !row.responded_on ? button("Bỏ khách", async () => {
                            await api("remove_guest", { conference: name, invitation: row.name }, true);
                            await refresh();
                        }) : null)] : [])];
            })));
        }
        for (const element of [search, agency, response, meal]) element.addEventListener("input", draw);
        draw();
        const messages = conf.events.filter(event => event.details.transport === "mock");
        const history = conf.events.filter(event => !event.details.transport);
        const serviceMeals = conf.closure.summary && (closed || conf.status === "Hoàn thành")
            ? conf.closure.summary.meals : conf.summary.meals;
        content.replaceChildren(el("h2", {}, "Quản lý đăng ký"), commands, tally,
        table(["Ngày ăn", "Bữa ăn", "Địa điểm", "Số suất", "Tiến độ phục vụ"], serviceMeals.map(row => [
            row.meal_date, row.meal_period, row.venue, row.quantity,
            closed || conf.status === "Hoàn thành" ? conf.service[row.name]?.status || "Chờ phục vụ" : "—",
        ])),
        el("h2", {}, "Khách mời"), el("div", { class: "vpt-grid" }, search, agency, response, meal), invites,
        office ? el("section", {}, el("h2", {}, "Tin nhắn Zalo giả lập"),
            table(["Người nhận", "Zalo User ID", "Trạng thái", "Thời gian", "Nội dung", "Đường dẫn"],
            messages.map(event => [event.details.recipient, event.details.zalo_id, event.action, event.creation,
                button("Xem tin", () => modal("Tin nhắn giả lập", el("p", { class: "vpt-message" }, event.details.message))),
                event.details.link ? el("a", { href: event.details.link, target: "_blank", rel: "noreferrer" }, "Mở Vote") : null]))) : null,
        office ? el("section", {}, el("h2", {}, "Lịch sử hội nghị"), table(["Thời gian", "Thao tác", "Người thực hiện", "Chi tiết"],
            history.map(event => [event.creation, event.action, event.actor, event.details.note
                || (event.details.summary ? event.details.summary.meals.map(row => row.meal_period + " " + row.meal_date
                    + " · " + row.quantity + " suất").join(", ") : event.details.source || event.details.after?.status
                    || (typeof event.details.after === "string" ? event.details.after : ""))]))) : null);
    }

    async function service() {
        const rows = await api("service_plan");
        const statuses = ["Chờ phục vụ", "Đang chuẩn bị", "Đã phục vụ"];
        content.replaceChildren(el("h1", {}, "Tổng hợp phục vụ"), excel("Xuất Excel", "service"),
            table(["Hội nghị", "Ngày ăn", "Bữa", "Địa điểm", "Số suất", "Phụ trách", "Trạng thái", "Ghi chú", ""],
                rows.map(row => [row.conference_name, row.meal_date, row.meal_period, row.venue, row.quantity,
                    row.coordinator, row.status, row.note, row.conference_status === "Đã chốt"
                        ? button("Cập nhật", () => modal("Cập nhật phục vụ", [
                            field(["status", "Trạng thái", statuses.slice(statuses.indexOf(row.status))], row.status),
                            field(["note", "Ghi chú", "textarea"], row.note),
                        ], async form => {
                            await api("update_service", { conference: row.conference, meal: row.name, ...values(form) }, true);
                            await service();
                        })) : null])));
    }

    async function daily() {
        const rows = await api("daily_totals");
        content.replaceChildren(el("h1", {}, "Tổng hợp suất ăn theo ngày"), excel("Xuất Excel", "daily"),
            table(["Ngày", "Cơm hằng ngày", "Cơm hội nghị đã chốt", "Tổng cần phục vụ"],
                rows.map(row => [row.date, row.daily, row.conference, row.total])));
    }

    async function guestPage() {
        const conference = guest.dataset.conference;
        const ticket = location.hash.slice(1);
        if (!conference && ticket && guest.dataset.demo === "1") {
            location.replace(await api("redeem_message", { ticket }, true, "demo"));
            return;
        }
        if (!conference) throw new Error("Đường dẫn xác nhận không hợp lệ.");
        let data;
        try { data = await api("vote", { conference }); }
        catch (error) {
            if (guest.dataset.demo !== "1") {
                guest.replaceChildren(el("a", { href: guest.dataset.authUrl, class: "vpt-primary" }, "Xác thực qua Zalo"));
            }
            throw error;
        }
        const fields = [
            ["Người dùng", [data.person, data.position, data.agency_name].filter(Boolean).join(" · ")],
            ["Thời gian hội nghị", data.starts_on + " đến " + data.ends_on],
            ["Địa điểm", data.venue], ["Mở đăng ký", data.registration_starts_on],
            ["Hạn xác nhận", data.deadline],
            ["Liên hệ", [data.coordinator, data.contact].filter(Boolean).join(" · ")],
        ];
        const counts = Object.values(data.answers).length;
        const summary = data.invited
            ? "Đã xác nhận " + counts + "/" + data.meals.length + " bữa"
            : data.office ? "Quản trị · Theo dõi phiên" : "Quản trị bếp · Theo dõi phiên";
        const boxes = data.meals.map(row => el("input", { type: "checkbox", value: row.name,
            checked: data.answers[row.name] === "yes", disabled: !data.editable }));
        const form = el("form", {}, data.meals.map((row, i) => el("label", { class: "vpt-meal-choice" },
            boxes[i], mealLabel(row), row.venue ? " · " + row.venue : "")));
        const save = el("button", { type: "submit", class: "vpt-primary", disabled: !data.editable }, "Lưu đăng ký");
        if (data.invited) {
            form.append(save, button("Xác nhận không tham gia", () => {
                if (!data.editable) return;
                modal("Xác nhận không tham gia", el("p", {}, "Không tham gia tất cả các bữa ăn?"), async () => {
                    await api("respond", { conference, selected_meals: [], decline: true }, true);
                    await guestPage();
                    status("Đã lưu xác nhận không tham gia.");
                }, "Xác nhận");
            }, { disabled: !data.editable }));
            form.addEventListener("submit", async event => {
                event.preventDefault();
                save.disabled = true;
                try {
                    const selected_meals = boxes.filter(box => box.checked).map(box => box.value);
                    if (!selected_meals.length) throw new Error("Chọn bữa ăn hoặc xác nhận không tham gia.");
                    await api("respond", { conference, selected_meals }, true);
                    await guestPage();
                    status("Đã lưu xác nhận của bạn.");
                } catch (error) { status(error.message, true); }
                finally { save.disabled = !data.editable; }
            });
        }
        guest.replaceChildren(el("h1", {}, data.conference_name),
            el("p", { class: "vpt-person" }, data.status + " · " + summary),
            data.description ? el("p", {}, data.description) : null,
            el("dl", { class: "vpt-vote-details" }, fields.filter(([, value]) => value).map(([label, value]) =>
                el("div", {}, el("dt", {}, label), el("dd", {}, value)))),
            data.invited ? el("div", { class: "vpt-guest" }, el("h2", {}, "Xác nhận từng bữa"), form) : null);
        if (data.kitchen) {
            content.hidden = false;
            await conferenceDetail(conference, data.office);
        }
        status();
    }

    if (guest) guestPage().catch(error => status(error.message, true));
    else if (content) {
        const tabs = { conferences, guest: () => catalog("guest"), agency: () => catalog("agency"), service, daily };
        const tabButtons = [...document.querySelectorAll("[data-tab]")];
        async function open(tab) {
            const active = tabButtons.find(node => node.dataset.tab === tab) || tabButtons[0];
            for (const node of tabButtons) node.removeAttribute("aria-current");
            active.setAttribute("aria-current", "page");
            status();
            try { await tabs[active.dataset.tab](); }
            catch (error) { status(error.message, true); }
        }
        for (const node of tabButtons) node.addEventListener("click", () => {
            history.replaceState(null, "", "#" + node.dataset.tab);
            void open(node.dataset.tab);
        });
        const view = new URLSearchParams(location.search).get("view");
        void (async () => {
            await open(location.hash.slice(1) || (view === "service" ? "service" : "conferences"));
            if (view === "create" && content.dataset.office === "1") {
                try { await conferenceForm(); }
                catch (error) { status(error.message, true); }
            }
        })();
    }
})();
