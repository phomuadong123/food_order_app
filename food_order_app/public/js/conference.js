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
        ["starts_on", "Bắt đầu", "datetime-local", true], ["ends_on", "Kết thúc", "datetime-local", true],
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

    async function api(method, args = {}, post = false, namespace = "api") {
        const params = new URLSearchParams(Object.entries(args).filter(([, value]) => value != null)
            .map(([key, value]) => [key, typeof value === "object" ? JSON.stringify(value) : value]));
        const url = prefix + namespace + "." + method;
        const response = await fetch(post ? url : url + "?" + params, {
            method: post ? "POST" : "GET", cache: "no-store",
            headers: { "X-Frappe-CSRF-Token": document.querySelector("meta[name=vpt-csrf]").content },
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
                    headers: { "X-Frappe-CSRF-Token": document.querySelector("meta[name=vpt-csrf]").content },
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
        const agencies = await api("catalog", { kind: "agency" });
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
        modal(record.name ? "Cập nhật hội nghị" : "Tạo hội nghị", [
            el("div", { class: "vpt-grid" }, conferenceFields.map(def => field(def, record[def[0]], agencies))),
            el("h2", {}, "Các bữa ăn"), meals, button("Thêm bữa", () => addMeal()),
        ], async form => {
            const data = values(form);
            data.venue = form.querySelector("input[name=venue]").value;
            data.meals = [...meals.children].map(row => Object.fromEntries(
                [...row.querySelectorAll("[name]")].map(input => [input.name, input.value])));
            const name = await api("save_conference", { name: record.name, values: data }, true);
            await conferenceDetail(name);
            status("Đã lưu hội nghị.");
        });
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
            results.replaceChildren(table(["Mã hội nghị", "Tên hội nghị", "Bắt đầu", "Hạn xác nhận", "Trạng thái", ""],
                selected.map(row => [row.conference_code, row.conference_name, row.starts_on, row.deadline,
                    row.status, button("Mở", () => conferenceDetail(row.name))])));
        }
        search.addEventListener("input", draw);
        state.addEventListener("change", draw);
        draw();
        content.replaceChildren(el("h1", {}, "Quản lý cơm hội nghị"),
            el("div", { class: "vpt-actions" }, button("Tạo hội nghị", () => conferenceForm(), { class: "vpt-primary" }),
                excel("Xuất danh sách hội nghị", "conferences")),
            el("div", { class: "vpt-grid" }, search, state), results);
    }

    function answerFields(meals, responses, editable = true) {
        return meals.map(row => {
            const group = el("fieldset", { disabled: !editable },
                el("legend", {}, row.meal_period + " · " + row.meal_date), el("p", {}, row.venue));
            for (const [value, label] of [["yes", "Có tham gia cơm hội nghị"], ["no", "Không tham gia cơm hội nghị"]]) {
                group.append(el("label", {}, el("input", { type: "radio", name: row.name, value,
                    checked: responses[row.name] === value, required: editable }), label));
            }
            if (!editable && !responses[row.name]) group.append(el("p", {}, "Chưa phản hồi"));
            return group;
        });
    }

    function responseLabel(row, meals) {
        const replies = Object.values(row.answers);
        if (!replies.length) return "Chưa phản hồi";
        if (replies.length < meals.length) return "Phản hồi một phần";
        return replies.includes("yes") ? "Tham gia" : "Không tham gia";
    }

    async function chooseGuests(conf, refresh) {
        const guests = (await api("catalog", { kind: "guest" })).filter(row => row.active && !conf.invites.some(invite => invite.guest === row.name));
        const agencies = await api("catalog", { kind: "agency" });
        const names = new Map(agencies.map(row => [row.name, row.agency_name]));
        const search = el("input", { placeholder: "Tìm theo tên, chức vụ, cơ quan", "aria-label": "Tìm khách" });
        const filter = select("", [["", "Tất cả cơ quan"], ...names]);
        const list = el("div");
        const picked = new Set();
        function draw() {
            const query = search.value.trim().toLocaleLowerCase("vi");
            const shown = guests.filter(row => (!filter.value || filter.value === row.agency)
                && [row.full_name, row.position, names.get(row.agency)].join(" ").toLocaleLowerCase("vi").includes(query));
            const checks = shown.map(row => {
                const box = el("input", { type: "checkbox", checked: picked.has(row.name) });
                box.addEventListener("change", () => box.checked ? picked.add(row.name) : picked.delete(row.name));
                return el("label", {}, box, " " + [row.full_name, row.position, names.get(row.agency)].filter(Boolean).join(" · "));
            });
            list.replaceChildren(button("Chọn tất cả kết quả", () => { shown.forEach(row => picked.add(row.name)); draw(); }), ...checks);
        }
        search.addEventListener("input", draw);
        filter.addEventListener("change", draw);
        draw();
        modal("Thêm khách mời", [el("div", { class: "vpt-grid" }, search, filter), list], async () => {
            if (!picked.size) throw new Error("Chọn ít nhất một khách mời.");
            await api("add_guests", { conference: conf.name, guests: [...picked] }, true);
            await refresh();
        });
    }

    async function conferenceDetail(name) {
        const conf = await api("detail", { name });
        const refresh = () => conferenceDetail(name);
        const draft = conf.status === "Bản nháp";
        const open = conf.status === "Đang lấy ý kiến";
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
            const results = await api("send", { conference: name, mode, invitations: [...selected] }, true);
            await refresh();
            status(Object.entries(results).map(([label, quantity]) => label + " " + quantity).join(" · "));
        };
        const commands = el("div", { class: "vpt-actions" },
            button("Danh sách hội nghị", conferences),
            draft ? button("Sửa hội nghị", () => conferenceForm(conf)) : null,
            draft ? button("Mở lấy ý kiến", () => transition("open"), { class: "vpt-primary" }) : null,
            draft || open ? button("Thêm khách mời", () => chooseGuests(conf, refresh)) : null,
            draft || open ? upload("invite", refresh, name) : null,
            draft || open ? excel("Mẫu danh sách mời", "invite_template") : null,
            open ? button("Gửi tất cả", () => send("all")) : null,
            open ? button("Gửi đã chọn", () => send("selected")) : null,
            open ? button("Gửi khách mới", () => send("new")) : null,
            open ? button("Nhắc chưa phản hồi đủ", () => send("pending")) : null,
            open || expired ? button("Chốt danh sách", () => {
                const warning = counts.pending || counts.partial
                    ? "Còn " + counts.pending + " khách chưa phản hồi và " + counts.partial + " khách phản hồi một phần."
                    : "Xác nhận chốt danh sách và khóa phản hồi của khách mời.";
                modal("Chốt danh sách", el("p", {}, warning), () => transition("close", "", true), "Xác nhận chốt");
            }, { class: "vpt-primary" }) : null,
            closed ? button("Mở lại", () => modal("Mở lại hội nghị", [
                field(["note", "Lý do", "textarea", true]),
                field(["deadline", "Hạn xác nhận mới", "datetime-local"], conf.deadline),
            ], form => {
                const data = values(form);
                return transition("reopen", data.note, false, data.deadline);
            }, "Mở lại")) : null,
            closed ? button("Hoàn thành", () => transition("complete")) : null,
            draft || open || expired ? button("Hủy hội nghị", () => requestNote("Hủy hội nghị", "cancel")) : null,
            excel("Xuất báo cáo hội nghị", "conference", name));
        const tally = el("div", { class: "vpt-summary" }, [
            ["Khách mời", counts.invited], ["Tham gia", counts.yes], ["Không tham gia", counts.no],
            ["Chưa phản hồi", counts.pending], ["Phản hồi một phần", counts.partial],
        ].map(([label, count]) => el("span", {}, el("strong", {}, count), " " + label)));
        const search = el("input", { placeholder: "Tìm khách mời", "aria-label": "Tìm khách mời" });
        const agency = select("", [["", "Tất cả cơ quan"], ...new Set(conf.invites.map(row => row.agency_name))]);
        const response = select("", [["", "Mọi phản hồi"], "Tham gia", "Không tham gia", "Chưa phản hồi", "Phản hồi một phần"]);
        const meal = select("", [["", "Tất cả bữa"], ...conf.meals.map(row => [row.name, row.meal_period + " " + row.meal_date])]);
        const invites = el("div");
        function draw() {
            const query = search.value.toLocaleLowerCase("vi").trim();
            const rows = conf.invites.filter(row => (!agency.value || row.agency_name === agency.value)
                && (!response.value || responseLabel(row, conf.meals) === response.value)
                && (!meal.value || row.answers[meal.value] === "yes")
                && [row.guest_name, row.position, row.agency_name].join(" ").toLocaleLowerCase("vi").includes(query));
            invites.replaceChildren(table(["Chọn", "STT", "Họ tên", "Chức vụ", "Cơ quan", "Gửi Zalo", "Phản hồi", "Bữa đã đăng ký",
                "Thời gian", "Ghi chú", "Thao tác"], rows.map((row, i) => {
                const checkbox = el("input", { type: "checkbox", checked: selected.has(row.name),
                    "aria-label": "Chọn " + row.guest_name });
                checkbox.addEventListener("change", () => checkbox.checked ? selected.add(row.name) : selected.delete(row.name));
                return [open ? checkbox : null, i + 1, row.guest_name, row.position, row.agency_name, row.delivery,
                    responseLabel(row, conf.meals), conf.meals.filter(item => row.answers[item.name] === "yes")
                        .map(item => item.meal_period + " " + item.meal_date).join(", "), row.responded_on, row.response_note,
                    el("div", { class: "vpt-actions" },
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
                        (draft || open) && row.delivery === "Chưa gửi" && !row.responded_on ? button("Bỏ khách", async () => {
                            await api("remove_guest", { conference: name, invitation: row.name }, true);
                            await refresh();
                        }) : null)];
            })));
        }
        for (const element of [search, agency, response, meal]) element.addEventListener("input", draw);
        draw();
        const messages = conf.events.filter(event => event.details.transport === "mock");
        const history = conf.events.filter(event => !event.details.transport);
        content.replaceChildren(el("h1", {}, conf.conference_name), el("p", {}, conf.status + " · " + conf.venue
            + " · " + conf.starts_on + " · Hạn " + conf.deadline), commands, tally,
        table(["Ngày ăn", "Bữa ăn", "Địa điểm", "Số suất xác nhận"], conf.summary.meals.map(row =>
            [row.meal_date, row.meal_period, row.venue, row.quantity])),
        el("h2", {}, "Khách mời"), el("div", { class: "vpt-grid" }, search, agency, response, meal), invites,
        el("h2", {}, "Tin nhắn Zalo giả lập"), table(["Người nhận", "Trạng thái", "Thời gian", "Nội dung", "Đường dẫn"],
            messages.map(event => [event.details.recipient, event.action, event.creation,
                button("Xem tin", () => modal("Tin nhắn giả lập", el("p", { class: "vpt-message" }, event.details.message))),
                event.details.link ? el("a", { href: event.details.link, target: "_blank", rel: "noreferrer" }, "Mở xác nhận") : null])),
        el("h2", {}, "Lịch sử hội nghị"), table(["Thời gian", "Thao tác", "Người thực hiện", "Chi tiết"],
            history.map(event => [event.creation, event.action, event.actor, event.details.note
                || (event.details.summary ? event.details.summary.meals.map(row => row.meal_period + " " + row.meal_date
                    + " · " + row.quantity + " suất").join(", ") : event.details.source || event.details.after?.status
                    || (typeof event.details.after === "string" ? event.details.after : ""))])));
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
        const token = window.location.hash.slice(1);
        if (!token) throw new Error("Đường dẫn xác nhận không hợp lệ.");
        const data = await api("guest_response", { token }, true);
        status(data.editable ? "" : "Hội nghị đã ngừng nhận xác nhận. Bạn có thể xem kết quả đã ghi nhận.");
        const fields = [
            ["Khách mời", [data.guest_name, data.position, data.agency_name].filter(Boolean).join(" · ")],
            ["Hội nghị", data.conference], ["Thời gian", data.starts_on + " đến " + data.ends_on],
            ["Địa điểm", data.venue], ["Hạn xác nhận", data.deadline],
            ["Liên hệ", [data.coordinator, data.contact].filter(Boolean).join(" · ")],
        ];
        const form = el("form", {}, answerFields(data.meals, data.answers, data.editable));
        if (data.editable) {
            const save = el("button", { type: "submit", class: "vpt-primary" }, "Lưu xác nhận");
            form.append(save);
            form.addEventListener("submit", async event => {
                event.preventDefault();
                save.disabled = true;
                try {
                    await api("guest_response", { token, answers: values(form) }, true);
                    status("Văn phòng Tỉnh uỷ đã ghi nhận xác nhận của Ông/Bà. Trân trọng cảm ơn!");
                } catch (error) { status(error.message, true); }
                finally { save.disabled = false; }
            });
        }
        guest.replaceChildren(el("dl", {}, fields.filter(([, value]) => value).flatMap(([label, value]) =>
            [el("dt", {}, label), el("dd", {}, value)])), form);
    }

    if (guest) guestPage().catch(error => status(error.message, true));
    if (content) {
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
        void open(location.hash.slice(1));
    }
})();
