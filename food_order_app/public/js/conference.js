(() => {
    "use strict";

    const content = document.querySelector("#vpt-content");
    const guest = document.querySelector("#vpt-guest");
    const dialog = document.querySelector("#vpt-dialog");
    const notice = document.querySelector("#vpt-status");
    const prefix = "/api/method/food_order_app.conference.";
    const periods = ["Sáng", "Trưa", "Tối"];
    const labels = {
        "Đang lấy ý kiến": "Đang mở đăng ký", "Hết hạn lấy ý kiến": "Đã hết hạn đăng ký",
        "Đã huỷ": "Đã hủy", "Đã gửi giả lập": "Đã ghi nhận yêu cầu",
        "Gửi giả lập thất bại": "Chưa xử lý được",
    };
    const display = value => labels[value] || value || "—";
    const date = value => value?.slice(0, 10).split("-").reverse().join("/") || "—";
    const datetime = value => value ? value.slice(11, 16) + ", " + date(value) : "—";
    const mealLabel = row => "Bữa " + row.meal_period.toLocaleLowerCase("vi") + " · " + date(row.meal_date);
    const textMatches = (values, query) => values.filter(Boolean).join(" ").toLocaleLowerCase("vi")
        .includes(query.trim().toLocaleLowerCase("vi"));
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
        ["conference_name", "Tên hội nghị", "text", true],
        ["organizer", "Đơn vị tổ chức", "agency", true], ["description", "Nội dung", "textarea"],
        ["starts_on", "Hội nghị bắt đầu", "datetime-local", true], ["ends_on", "Hội nghị kết thúc", "datetime-local", true],
        ["registration_starts_on", "Bắt đầu đăng ký", "datetime-local", true],
        ["venue", "Địa điểm hội nghị", "text", true], ["deadline", "Hạn đăng ký", "datetime-local", true],
        ["coordinator", "Người phụ trách"], ["contact", "Thông tin liên hệ"],
        ["message", "Nội dung thông báo", "textarea"], ["notes", "Ghi chú", "textarea"],
    ];

    function el(tag, attributes = {}, ...children) {
        const element = document.createElement(tag);
        for (const [key, value] of Object.entries(attributes)) {
            if (value !== undefined && value !== null && value !== false) {
                element.setAttribute(key, value === true ? "" : value);
            }
        }
        for (const child of children.flat()) {
            if (child instanceof Node || ["string", "number"].includes(typeof child)) element.append(child);
        }
        return element;
    }

    function replaceConferenceSections(target, ...sections) {
        target.replaceChildren(...sections.filter(section => section != null));
    }

    function status(message = "", error = false, tone = "success") {
        const feedback=Boolean(window.VPTUTQUI&&message&&(error||!/^Đang /.test(message)));
        notice.textContent = feedback ? "" : message;
        notice.toggleAttribute("data-error", error);
        if(feedback)window.VPTUTQUI.toast(message,error?"error":tone);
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
        let response;
        try {
            response = await fetch(post ? url : url + "?" + params, {
                method: post ? "POST" : "GET", cache: "no-store",
                headers: post ? csrfHeaders() : {},
                body: post ? params : undefined,
            });
        } catch (_) { throw new Error(post ? "Không thể xác nhận kết quả. Vui lòng kiểm tra lại trạng thái trước khi thử lại." : "Không thể tải dữ liệu. Vui lòng kiểm tra kết nối."); }
        return readResponse(response);
    }

    async function readResponse(response) {
        const result = await response.json().catch(() => ({}));
        if (!response.ok || result.exc_type) {
            let message = "Không thực hiện được thao tác. Vui lòng thử lại.";
            if (response.status === 403) {
                message = "Bạn chưa có quyền truy cập hoặc phiên đăng nhập đã hết hạn. Hãy mở lại đường dẫn từ Zalo.";
            } else if (result.exc_type === "ValidationError" && result._server_messages) {
                try {
                    const entry = JSON.parse(JSON.parse(result._server_messages)[0]);
                    const parsed = new DOMParser().parseFromString(entry.message, "text/html");
                    const detail = parsed.body.textContent.trim();
                    if (detail.length <= 220 && !/Traceback|Exception|DocType|mock|giả lập/i.test(detail)) message = detail || message;
                } catch { /* Keep the generic message for malformed errors. */ }
            }
            throw new Error(message);
        }
        if (Object.prototype.hasOwnProperty.call(result,"message")) window.VPTUTQTimeline?.observe(response);
        return result.message;
    }

    function button(label, action, options = {}) {
        const node = el("button", { type: "button", ...options }, label);
        node.addEventListener("click", async () => {
            node.disabled = true;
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

    function table(headers, rows, totals) {
        const isNumeric = headers.map((label, i) => rows.some(row => typeof row[i] === "number")
            || typeof totals?.[i] === "number");
        const cell = (tag, value, i, attributes = {}) => el(tag, {
            ...attributes, class: isNumeric[i] ? "vpt-number" : undefined,
        }, value == null || value === "" ? "—" : value);
        const head = el("thead", {}, el("tr", {}, headers.map((label, i) => el("th", { scope: "col", class: isNumeric[i] ? "vpt-number" : undefined }, label))));
        const body = el("tbody", {}, rows.length ? rows.map(row => el("tr", {}, row.map((value, i) => cell("td", value, i))))
            : el("tr", {}, el("td", { colspan: headers.length }, "Không có dữ liệu phù hợp.")));
        const foot = totals ? el("tfoot", {}, el("tr", {}, totals.map((value, i) => i === 0
            ? cell("th", value, i, { scope: "row" }) : el("td", { class: isNumeric[i] ? "vpt-number" : undefined }, value)))) : null;
        return el("div", { class: "vpt-table", tabindex: "0", "aria-label": "Bảng dữ liệu" }, el("table", {}, head, body, foot));
    }

    function paginate(rows, render, size = 12) {
        const target = el("div");
        let page = 0;
        function draw() {
            const total=Math.max(1,Math.ceil(rows.length/size));
            page=Math.max(0,Math.min(page,total-1));
            target.replaceChildren(render(rows.slice(page * size, (page + 1) * size)));
            if(window.VPTUTQUI){target.append(window.VPTUTQUI.pager({page:page+1,page_size:size,total_records:rows.length,total_pages:total,has_next:page+1<total},n=>{page=n-1;draw();},n=>{size=n;page=0;draw();}));return;}
            if (total < 2) return;
            target.append(el("div", { class: "vpt-pager" },
                button("Trang trước", () => { page--; draw(); }, { disabled: page === 0 }),
                el("span", { "aria-live": "polite" }, `Trang ${page + 1}/${total}`),
                button("Trang sau", () => { page++; draw(); }, { disabled: page + 1 === total })));
        }
        draw();
        return target;
    }

    function heading(title, ...actions) {
        return el("div", { class: "vpt-heading" }, el("h1", {}, title),
            actions.length ? el("div", { class: "vpt-actions" }, actions) : null);
    }

    function summary(items) {
        return el("dl", { class: "vpt-summary" }, items.map(([label, value]) =>
            el("div", {}, el("dt", {}, label), el("dd", {}, value))));
    }

    let closeActionList = null;

    function menu(label, ...items) {
        const available = items.filter(Boolean);
        if (!available.length) return null;
        const trigger = el("summary", {}, label);
        const panel = el("div", { class: "vpt-menu-items" }, available);
        const list = el("details", { class: "vpt-menu" }, trigger, panel);
        const nativePopover = typeof panel.showPopover === "function";
        if (nativePopover) panel.setAttribute("popover", "manual");
        let listeners;
        const close = () => { list.open = false; };
        list.addEventListener("toggle", () => {
            listeners?.abort();
            if (!list.open) {
                if (nativePopover && panel.matches(":popover-open")) panel.hidePopover();
                if (closeActionList === close) closeActionList = null;
                return;
            }
            if (closeActionList !== close) closeActionList?.();
            closeActionList = close;
            if (nativePopover && !panel.matches(":popover-open")) panel.showPopover();
            listeners = new AbortController();
            const options = { signal: listeners.signal };
            const position = () => {
                const anchor = trigger.getBoundingClientRect();
                const width = document.documentElement.clientWidth, height = window.innerHeight;
                const table = list.closest(".vpt-table")?.getBoundingClientRect();
                if (!list.isConnected || anchor.bottom < 0 || anchor.top > height ||
                    (table && (anchor.right <= table.left || anchor.left >= table.right))) { close(); return; }
                const spaceBelow = height - anchor.bottom - 12, spaceAbove = anchor.top - 12;
                const above = panel.scrollHeight > spaceBelow && spaceAbove > spaceBelow;
                panel.style.maxHeight = Math.max(44, above ? spaceAbove : spaceBelow) + "px";
                const rect = panel.getBoundingClientRect();
                panel.style.left = Math.max(8, Math.min(anchor.right - rect.width, width - rect.width - 8)) + "px";
                panel.style.top = Math.max(8, above ? anchor.top - rect.height - 4 : anchor.bottom + 4) + "px";
            };
            position();
            window.addEventListener("resize", position, options);
            document.addEventListener("scroll", position, { ...options, capture: true, passive: true });
            document.addEventListener("pointerdown", e => { if (!list.contains(e.target)) close(); }, options);
            document.addEventListener("focusin", e => { if (!list.contains(e.target)) close(); }, options);
            document.addEventListener("keydown", e => {
                if (e.key === "Escape") { e.preventDefault(); close(); trigger.focus(); }
            }, options);
        });
        panel.addEventListener("click", e => { if (e.target.closest("a,button")) close(); });
        return list;
    }

    function conferenceState(value) {
        const kind = {
            "Đang lấy ý kiến": "open", "Hết hạn lấy ý kiến": "expired", "Chưa đến giờ đăng ký": "upcoming",
            "Đã chốt": "finalized", "Hoàn thành": "completed", "Đã huỷ": "cancelled", "Bản nháp": "draft",
        }[value] || "draft";
        return el("span", { class: "vpt-state", "data-conference-state": kind }, display(value));
    }

    function conferenceSchedule(row, prominent=false) {
        const timeline=window.VPTUTQTimeline?.create({start:row.starts_on,end:row.ends_on,
            registration:row.status,label:"Lịch hội nghị",prominent});
        return el("div",{class:"vpt-schedule-status"},timeline,
            el("div",{},el("small",{},"Đăng ký: "),conferenceState(row.status)));
    }

    function modal(title, elements, submit, label = "Lưu") {
        const body = el("div", { class: "vpt-dialog-body" }, elements);
        const form = el("form", {}, body);
        const errorMessage = el("p", { role: "alert", class: "vpt-error" });
        const close = button(submit ? "Hủy" : "Đóng", () => dialog.close());
        const dismiss = button("×", () => dialog.close(), { "aria-label": "Đóng hộp thoại", class: "vpt-dismiss" });
        const save = el("button", { type: "submit", class: "vpt-primary" }, label);
        form.append(errorMessage, el("div", { class: "vpt-actions" }, close, submit ? save : null));
        if (submit) form.addEventListener("submit", async event => {
            event.preventDefault();
            save.disabled = close.disabled = dismiss.disabled = true;
            dialog.setAttribute("aria-busy", "true");
            save.textContent = "Đang xử lý…";
            errorMessage.textContent = "";
            try { await submit(form); dialog.close(); }
            catch (error) { if(window.VPTUTQUI){errorMessage.setAttribute("aria-live","off");status(error.message,true);} errorMessage.textContent = error.message; }
            finally {
                save.disabled = close.disabled = dismiss.disabled = false;
                save.textContent = label;
                dialog.removeAttribute("aria-busy");
            }
        });
        dialog.oncancel = event => { if (save.disabled) event.preventDefault(); };
        dialog.setAttribute("aria-labelledby", "vpt-dialog-title");
        dialog.replaceChildren(el("div", { class: "vpt-dialog-head" },
            el("h2", { id: "vpt-dialog-title" }, title), dismiss), form);
        dialog.showModal();
    }

    function excel(label, kind, conference = "", filters = {}) {
        return el("a", { class: "vpt-link-button", href: prefix + "spreadsheets.export_xlsx?"
            + new URLSearchParams({ kind, conference, filters: JSON.stringify(filters) }) }, label);
    }

    function upload(kind, refresh, conference = "") {
        return button("Nhập Excel", () => {
            const input = el("input", { type: "file", accept: ".xlsx", required: true });
            const template = excel("Tải tệp mẫu", kind + "_template");
            modal("Nhập Excel", [el("p", {}, "Dùng tệp mẫu và giữ nguyên tiêu đề cột. Tối đa 1.000 dòng và 2 MB."),
                template, el("label", {}, "Tệp danh sách", input)], async () => {
                const data = new FormData();
                data.append("file", input.files[0]);
                data.append("kind", kind);
                data.append("conference", conference);
                const response = await fetch(prefix + "spreadsheets.import_xlsx", {
                    method: "POST", body: data,
                    headers: csrfHeaders(),
                });
                const added = await readResponse(response);
                await refresh();
                status("Đã nhập " + added + " dòng.");
            }, "Nhập");
        });
    }

    async function catalog(kind) {
        const limitedAgency = kind === "agency" && content.dataset.fullAgencyTools !== "1";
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
            const headers = kind === "guest" ? ["Mã", "Họ và tên", "Chức vụ", "Cơ quan", "Điện thoại", "Zalo", "Trạng thái"]
                : ["Mã", "Tên cơ quan", "Tên viết tắt", "Trạng thái"];
            if (!limitedAgency) headers.push("Thao tác");
            results.replaceChildren(paginate(shown, page => table(headers, page.map(row => [
                ...(kind === "guest" ? [row.guest_code, personName(row), row.position, agencyNames.get(row.agency),
                    row.phone, row.zalo_verified ? "Đã xác minh" : "Chưa xác minh"]
                    : [row.agency_code, row.agency_name, row.abbreviation]),
                row.active ? "Đang hoạt động" : "Ngừng sử dụng",
                ...(!limitedAgency ? [button("Sửa", () => edit(row))] : []),
            ]))));
        }
        for (const element of [search, agencyFilter, active]) element.addEventListener("input", draw);
        draw();
        content.replaceChildren(heading(title, button("Thêm mới", () => edit(), { class: "vpt-primary" }),
            menu("Excel", limitedAgency ? null : upload(kind, () => catalog(kind)),
                limitedAgency ? null : excel("Tải mẫu", kind + "_template"), excel("Xuất Excel", kind))),
            el("div", { class: "vpt-filters" }, search, kind === "guest" ? agencyFilter : null, active), results);
    }

    function conferenceCreateChoice(){
        modal("Tạo phiên đăng ký",[
            el("p",{},"Bạn muốn tạo cơm hội nghị theo sự kiện có sẵn hay tạo phiên độc lập?"),
            el("div",{class:"vpt-actions"},
                el("a",{class:"vpt-link-button vpt-primary",href:"/su-kien?view=meal-select"},"Theo sự kiện có sẵn"),
                button("Tạo phiên độc lập",async()=>{dialog.close();try{await conferenceForm();}catch(error){status(error.message,true);}}))
        ]);
    }
    async function conferenceForm(record = {}) {
        const [agencies, guests] = await Promise.all([
            api("catalog", { kind: "agency" }), record.name ? [] : api("zalo_users"),
        ]);
        const picker = record.name ? null : guestPicker(guests);
        const meals = el("div");
        function addMeal(row = {}) {
            const index = meals.children.length + 1;
            const fields = el("div", { class: "vpt-grid vpt-meal-editor", "data-meal": index },
                field(["meal_date", "Ngày ăn", "date", true], row.meal_date),
                field(["meal_period", "Bữa ăn", periods], row.meal_period),
                field(["venue", "Địa điểm phục vụ", "text", true], row.venue),
                button("Xóa bữa", () => { if (meals.children.length > 1) fields.remove(); }));
            meals.append(fields);
        }
        for (const row of record.meals || [{}]) addMeal(row);
        const registrationFields = new Set(["registration_starts_on", "deadline"]);
        const optionalFields = new Set(["message", "notes"]);
        const renderFields = definitions => el("div", { class: "vpt-grid" }, definitions.map(def =>
            field(def, record[def[0]], agencies.filter(row => row.active || row.name === record.organizer))));
        modal(record.name ? "Cập nhật phiên đăng ký" : "Tạo phiên đăng ký", [
            el("h3", {}, "Thông tin hội nghị"),
            renderFields(conferenceFields.filter(def => !registrationFields.has(def[0]) && !optionalFields.has(def[0]))),
            el("h3", {}, "Thời gian đăng ký"), renderFields(conferenceFields.filter(def => registrationFields.has(def[0]))),
            el("h3", {}, "Danh sách bữa ăn"), meals, button("Thêm bữa", () => addMeal()),
            picker ? el("details", { class: "vpt-disclosure" }, el("summary", {}, "Chọn khách mời"), picker.node) : null,
            el("details", { class: "vpt-disclosure" }, el("summary", {}, "Thông tin bổ sung"),
                renderFields(conferenceFields.filter(def => optionalFields.has(def[0])))),
        ], async form => {
            const data = values(form);
            data.venue = form.querySelector("input[name=venue]").value;
            data.meals = [...meals.children].map(row => Object.fromEntries(
                [...row.querySelectorAll("[name]")].map(input => [input.name, input.value])));
            if (picker) data.zalo_users = [...picker.picked];
            const name = await api("save_conference", { name: record.name, values: data }, true);
            window.VPTUTQUI?.flash(record.name?"Đã lưu thông tin hội nghị.":"Đã tạo bản nháp hội nghị.");
            location.assign("/xac-nhan-com-hoi-nghi?" + new URLSearchParams({ conference: name }));
        }, "Lưu bản nháp");
    }

    async function conferences() {
        const search = el("input", { placeholder: "Tìm theo tên hội nghị", "aria-label": "Tìm hội nghị" });
        const states=["Bản nháp","Chưa đến giờ đăng ký","Đang lấy ý kiến","Hết hạn lấy ý kiến","Đã chốt","Hoàn thành","Đã huỷ"];
        const state=select("",[["","Tất cả trạng thái"],...states.map(value=>[value,display(value)])]);
        state.setAttribute("aria-label", "Trạng thái hội nghị");
        const start=field(["start","Từ ngày","date"]),end=field(["end","Đến ngày","date"]);
        const results=el("div",{role:"region","aria-label":"Danh sách hội nghị"});
        let page=1,size=20,seq=0,timer;
        async function draw(){
            const id=++seq;
            const from=start.firstElementChild.value,to=end.firstElementChild.value;
            if(from&&to&&from>to){results.removeAttribute("aria-busy");status("Ngày kết thúc phải từ ngày bắt đầu trở đi.",true);return;}
            results.setAttribute("aria-busy","true");status("Đang tải danh sách…");
            try{
                const result=await api("conferences",{page,page_size:size,search:search.value.trim(),state:state.value,start:from,end:to});
                if(id!==seq||!results.isConnected)return;
                if(!result||!Array.isArray(result.items))throw new Error("Dữ liệu trả về không hợp lệ.");
                page=Number(result.page)||1;
                results.replaceChildren(table(["Hội nghị","Trạng thái","Hạn đăng ký","Khách đã phản hồi","Số bữa","Thao tác"],result.items.map(row=>[
                    el("div",{class:"vpt-row-title"},el("a",{href:row.vote_url},row.conference_name),el("small",{},datetime(row.starts_on)),el("small",{},"Đến "+datetime(row.ends_on))),
                    conferenceSchedule(row),datetime(row.deadline),`${row.replied}/${row.invited}`,row.meal_count,menu("Thao tác",copyTracking(row.tracking_url))])));
                if(window.VPTUTQUI)results.append(window.VPTUTQUI.pager(result,n=>{page=n;draw();},n=>{page=1;size=n;draw();},"hội nghị"));
                status();
            }catch(error){if(id===seq&&results.isConnected){results.replaceChildren(el("p",{},error.message),button("Thử lại",draw));status(error.message,true);}}
            finally{if(id===seq)results.removeAttribute("aria-busy");}
        }
        function reset(wait=false){clearTimeout(timer);seq++;page=1;if(wait)timer=setTimeout(()=>{if(results.isConnected)draw();},250);else draw();}
        search.addEventListener("input",()=>reset(true));
        for(const control of [state,start.firstElementChild,end.firstElementChild])control.addEventListener("change",()=>reset());
        content.replaceChildren(heading("Quản lý cơm hội nghị", content.dataset.office === "1"
            ? button("Tạo phiên đăng ký", conferenceCreateChoice, { class: "vpt-primary" }) : null,
            excel("Xuất Excel", "conferences")),
        el("div", { class: "vpt-filters vpt-report-filters" },
            el("label", {}, "Tên hội nghị", search), el("label", {}, "Trạng thái", state), start, end), results);
        await draw();
    }

    function answerFields(meals, responses, editable = true) {
        return meals.map(row => {
            const group = el("fieldset", { disabled: !editable },
                el("legend", {}, mealLabel(row)), el("p", {}, display(row.venue)));
            for (const [value, label] of [["yes", "Tham gia"], ["no", "Không tham gia"]]) {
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

    const personName=p=>p?.display_name||window.VPTUTQUI?.personName?.(p)||"Chưa có họ tên";
    const actorName=p=>window.VPTUTQUI?.actorName?.(p)||"Không ghi nhận người thực hiện";
    const eventGuestName=p=>p?.display_name||(p?.guest_name?personName(p):"");
    const recordedName=p=>p?.recorded_name_if_different?el("small",{},"Tên khi mời: "+p.recorded_name_if_different):null;
    function historyEntries(events, meals) {
        return paginate(events, page => page.length ? el("ol", { class: "vpt-history" }, page.map(event => {
            const added = meals.filter(row => event.before?.[row.name] !== "yes" && event.after?.[row.name] === "yes");
            const removed = meals.filter(row => event.before?.[row.name] === "yes" && event.after?.[row.name] === "no");
            const declined = meals.filter(row => event.before?.[row.name] == null && event.after?.[row.name] === "no");
            const pending = meals.filter(row => event.before?.[row.name] != null && event.after?.[row.name] == null);
            return el("li", {}, el("strong", {}, actorName(event)), el("small", {}, datetime(event.creation)),
                event.source && event.source !== "Khách tự xác nhận" ? el("p", {}, "Ghi nhận thay qua " + event.source) : null,
                added.length ? el("p", {}, "Đăng ký " + added.map(mealLabel).join(", ")) : null,
                removed.length ? el("p", {}, "Bỏ đăng ký " + removed.map(mealLabel).join(", ")) : null,
                declined.length ? el("p", {}, "Không tham gia " + declined.map(mealLabel).join(", ")) : null,
                pending.length ? el("p", {}, "Chuyển về chưa phản hồi: " + pending.map(mealLabel).join(", ")) : null,
                event.note ? el("p", {}, "Lý do · " + event.note) : null);
        })) : el("p", {}, "Chưa có lịch sử đăng ký."), 8);
    }

    function sealedCorrectionHistory(details) {
        const previous = new Map((details.before?.meals || []).map(row => [row.name, row.quantity]));
        const changed = (details.after?.meals || []).filter(row => previous.has(row.name)
            && previous.get(row.name) !== row.quantity);
        const revision = Number(details.revision);
        return el("details", {},
            el("summary", {}, [personName(details), revision > 1 ? "Lần điều chỉnh " + (revision - 1) : ""]
                .filter(Boolean).join(" · ") || "Xem điều chỉnh"),
            details.source ? el("p", {}, "Nguồn xác nhận · " + details.source) : null,
            details.note ? el("p", {}, "Lý do · " + details.note) : null,
            changed.length ? el("ul", {}, changed.map(row => el("li", {},
                mealLabel(row), " · Trước: ", previous.get(row.name), " suất · Sau: ", row.quantity, " suất")))
                : el("p", {}, "Số suất không thay đổi."));
    }

    function notificationHistory(messages) {
        const real = messages.some(event => event.details.notification);
        if (!real) return paginate(messages, page => table(["Ng\u01b0\u1eddi nh\u1eadn", "Tr\u1ea1ng th\u00e1i", "Th\u1eddi gian"],
            page.map(event => [event.details.recipient_display_name || "Chưa có họ tên", display(event.action), datetime(event.creation)])));
        return paginate(messages, page => table(["Ng\u01b0\u1eddi nh\u1eadn", "Tr\u1ea1ng th\u00e1i", "Th\u1eddi gian l\u1eadp", "Th\u1eddi gian g\u1eedi", "Chi ti\u1ebft"],
            page.map(event => {
                const info = event.details.notification;
                if (!info) return [event.details.recipient_display_name || "Chưa có họ tên", display(event.action), datetime(event.creation), "-", "-"];
                const body = el("details", {}, el("summary", {}, "Xem n\u1ed9i dung"),
                    info.reason ? el("p", {}, info.reason) : null,
                    ...String(info.content || "").split("\n").filter(Boolean).map(line => el("p", {}, line)),
                    info.provider_on ? el("p", {}, "OA ghi nh\u1eadn: " + datetime(info.provider_on)) : null,
                    info.checked_on ? el("p", {}, "Ki\u1ec3m tra l\u00fac: " + datetime(info.checked_on)) : null);
                return [event.details.recipient_display_name || "Chưa có họ tên", info.status, datetime(event.creation), datetime(info.attempted_on), body];
            })));
    }

    function administrationHistory(events, meals) {
        const search = el("input", { placeholder: "Tìm người thực hiện, khách mời hoặc ghi chú", "aria-label": "Tìm lịch sử" });
        const action = select("", [["", "Tất cả thao tác"], ...new Set(events.map(event => event.action))]);
        action.setAttribute("aria-label", "Lọc theo thao tác");
        const results = el("div");
        function draw() {
            const rows = events.filter(event => (!action.value || event.action === action.value)
                && textMatches([actorName(event), eventGuestName(event.details), event.details.note], search.value));
            results.replaceChildren(paginate(rows, page => table(
                ["Thời gian", "Thao tác", "Người thực hiện", "Chi tiết"], page.map(event => {
                    const details = event.details;
                    const description = [eventGuestName(details), details.meal?.meal_date ? mealLabel(details.meal) : "",
                        details.after?.status || (typeof details.after === "string" ? display(details.after) : ""),
                        details.note].filter(Boolean).join(" · ");
                    return [datetime(event.creation), event.action, actorName(event),
                        event.action === "Ghi nhận phản hồi" ? el("details", {},
                            el("summary", {}, personName(details)),
                            historyEntries([{ ...details, actor_name: event.actor_name, actor_name_source: event.actor_name_source, creation: event.creation }], details.meals || meals))
                            : event.action === "Điều chỉnh danh sách đã chốt" ? sealedCorrectionHistory(details)
                            : description];
                })), 8));
        }
        search.addEventListener("input", draw);
        action.addEventListener("change", draw);
        draw();
        return [el("div", { class: "vpt-filters" }, search, action), results];
    }

    function guestPicker(guests, invited = new Set()) {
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
                && [personName(row),row.real_name,row.zalo_name,row.position,row.agency_name].join(" ").toLocaleLowerCase("vi").includes(query));
        };
        function draw() {
            updateCount();
            list.replaceChildren(paginate(visibleRows(), page => el("div", {}, page.length ? page.map(row => {
                const alreadyInvited = invited.has(row.name);
                const box = el("input", { type: "checkbox", checked: picked.has(row.name), disabled: alreadyInvited });
                box.addEventListener("change", () => {
                    if (box.checked) picked.add(row.name);
                    else picked.delete(row.name);
                    if (showPicked.checked) draw();
                    else updateCount();
                });
                return el("label", {}, box, " " + [personName(row), row.position, row.agency_name,
                    alreadyInvited ? "Đã có trong danh sách" : ""].filter(Boolean).join(" · "));
            }) : el("p", {}, "Không có người dùng phù hợp.")), 8));
        }
        search.addEventListener("input", draw);
        filter.addEventListener("change", draw);
        showPicked.addEventListener("change", () => { search.value = ""; filter.value = ""; draw(); });
        draw();
        const commands = el("div", { class: "vpt-actions" }, count,
            button("Chọn tất cả kết quả", () => {
                visibleRows().filter(row => !invited.has(row.name)).forEach(row => picked.add(row.name));
                draw();
            }),
            button("Bỏ chọn tất cả", () => { picked.clear(); draw(); }),
            el("label", {}, showPicked, " Xem người đã chọn"));
        return { picked, node: el("div", {}, el("div", { class: "vpt-grid" }, search, filter), commands, list) };
    }

    async function chooseGuests(conf, refresh) {
        const invited = new Set(conf.invites.map(row => row.zalo_user));
        const picker = guestPicker(await api("zalo_users"), invited);
        modal("Bổ sung khách mời", picker.node, async () => {
            const { picked } = picker;
            if (!picked.size) throw new Error("Chọn ít nhất một khách mời.");
            await api("add_guests", { conference: conf.name, guests: [...picked] }, true);
            await refresh();
            status("Đã thêm khách mời.");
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
            status("Không thể sao chép tự động. Vui lòng sao chép thủ công.",false,"info");
        });
    }

    function responseAction(conf, office) {
        if (!office) return "";
        if (conf.status === "Đang lấy ý kiến") return "Ghi nhận thay";
        if (conf.status === "Hết hạn lấy ý kiến" || (conf.status === "Đã chốt" && conf.can_adjust_closed)) {
            return "Điều chỉnh sau chốt";
        }
        return "";
    }

    function canReopenConference(conf, office) {
        return Boolean(office && conf.status === "Đã chốt"
            && Object.values(conf.service).every(item => item.status === "Chờ phục vụ"));
    }

    function canCompleteConference(conf, office) {
        return Boolean(office && conf.status === "Đã chốt"
            && conf.meals.every(meal => conf.service[meal.name]?.status === "Đã phục vụ"));
    }

    async function conferenceDetail(name, office) {
        const conf = await api("detail", { name });
        const canReadOffice = office;
        if (conf.linked_event_meal) office = Boolean(office && conf.can_manage);
        const canEditStructure = office && !conf.linked_event_meal;
        const refresh = guestPage;
        const draft = conf.status === "Bản nháp";
        const open = conf.status === "Đang lấy ý kiến";
        const scheduled = conf.status === "Chưa đến giờ đăng ký";
        const sending = open || scheduled;
        const canInvite = draft || sending;
        const expired = conf.status === "Hết hạn lấy ý kiến";
        const closed = conf.status === "Đã chốt";
        const responseCommand = responseAction(conf, office);
        const counts = conf.summary.totals;
        const selected = new Set();
        const transition = async (action, note = "", accept_pending = false, deadline = null) => {
            await api("transition", { conference: name, action, note, accept_pending, deadline }, true);
            await refresh();
            status("Đã cập nhật trạng thái hội nghị.");
        };
        const requestNote = (title, action) => modal(title, field(["note", "Lý do", "textarea", true]),
            form => transition(action, values(form).note), title);
        const send = async (mode, title) => {
            if (mode === "selected" && !selected.size) throw new Error("Chọn ít nhất một khách mời.");
            const expected_count = {
                selected: selected.size, pending: counts.incomplete,
                all: conf.invites.filter(row => !["Đã gửi giả lập", "Chờ gửi Zalo", "Đang gửi Zalo",
                    "Đã gửi Zalo", "Chưa xác nhận gửi Zalo"].includes(row.delivery)).length,
                new: conf.invites.filter(row => row.delivery === "Chưa gửi").length,
                tracking: mode === "tracking" ? await api("tracking_count") : 0,
            }[mode];
            if (!expected_count) throw new Error("Không có người nhận trong phạm vi này.");
            modal(title, el("p", {}, "Số người nhận · " + expected_count), async () => {
                const results = mode === "tracking"
                    ? await api("send_tracking", { conference: name, expected_count }, true)
                    : await api("send", { conference: name, mode, invitations: [...selected], expected_count }, true);
                await refresh();
                status(Object.entries(results).filter(([, quantity]) => quantity)
                    .map(([label, quantity]) => display(label) + " · " + quantity).join(" · "),false,"info");
            }, "Xác nhận gửi");
        };
        const sendButton = (mode, label) => button(label, () => send(mode, label));
        const commands = el("div", { class: "vpt-actions" },
            menu("Điều hướng", el("a", { href: "/com-hoi-nghi" }, "Danh sách hội nghị"),
                el("a", { href: "/com-hoi-nghi?view=service" }, "Tổng hợp phục vụ")),
            canEditStructure && draft ? button("Sửa hội nghị", () => conferenceForm(conf)) : null,
            office && draft ? button("Mở đăng ký", () => transition("open"), { class: "vpt-primary" }) : null,
            canEditStructure && canInvite ? menu("Quản lý khách mời", button("Thêm khách mời", () => chooseGuests(conf, refresh)),
                upload("invite", refresh, name), excel("Mẫu danh sách mời", "invite_template")) : null,
            office && conf.can_notify ? menu("Gửi thông báo",
                sending ? sendButton("all", "Gửi thông báo đăng ký") : null,
                sending ? sendButton("selected", "Gửi cho khách đã chọn") : null,
                sending ? sendButton("new", "Gửi cho khách mới") : null,
                sending ? sendButton("pending", "Nhắc khách chưa phản hồi") : null,
                sendButton("tracking", "Gửi đường dẫn theo dõi")) : null,
            office && (sending || expired) ? button("Chốt danh sách", () => {
                const warning = counts.incomplete
                    ? "Còn " + counts.incomplete + " khách chưa phản hồi đủ các bữa."
                    : "Xác nhận chốt danh sách và khóa phản hồi của khách mời.";
                modal("Chốt danh sách", [el("p", {}, warning), summary([
                    ["Khách mời", counts.invited], ["Đã phản hồi", counts.invited - counts.pending],
                    ["Chưa phản hồi", counts.pending], ["Tham gia", counts.yes],
                ]), table(["Bữa ăn", "Địa điểm", "Số suất"], conf.summary.meals.map(
                    row => [mealLabel(row), row.venue, row.quantity]))], () => transition("close", "", true), "Xác nhận chốt");
            }, { class: "vpt-primary" }) : null,
            menu("Trạng thái hội nghị", !conf.linked_event_meal && canReopenConference(conf, office) ? button("Mở lại", () => modal("Mở lại hội nghị", [
                field(["note", "Lý do", "textarea", true]),
                field(["deadline", "Hạn xác nhận mới", "datetime-local"], conf.deadline),
            ], form => {
                const data = values(form);
                return transition("reopen", data.note, false, data.deadline);
            }, "Mở lại")) : null,
            canCompleteConference(conf, office) ? button("Hoàn thành", () => transition("complete")) : null,
            office && canInvite ? button("Hủy hội nghị", () => requestNote("Hủy hội nghị", "cancel")) : null),
            menu("Báo cáo và chia sẻ", excel("Xuất báo cáo hội nghị", "conference", name), copyTracking(conf.tracking_url)));
        const tally = summary([
            ["Khách mời", counts.invited], ["Tham gia", counts.yes], ["Không tham gia", counts.no],
            ["Đã phản hồi", counts.invited - counts.pending], ["Chưa phản hồi", counts.pending],
            ["Tỷ lệ phản hồi", conf.summary.response_rate + "%"],
        ]);
        const search = el("input", { placeholder: "Tìm khách mời", "aria-label": "Tìm khách mời" });
        const agency = select("", [["", "Tất cả cơ quan"], ...new Set(conf.invites.map(row => row.agency_name).filter(Boolean))]);
        agency.setAttribute("aria-label", "Lọc theo cơ quan");
        const response = select("", [["", "Mọi phản hồi"], "Tham gia", "Không tham gia", "Chưa phản hồi", "Phản hồi một phần"]);
        response.setAttribute("aria-label", "Lọc theo phản hồi");
        const meal = select("", [["", "Tất cả bữa"], ...conf.meals.map(row => [row.name, mealLabel(row)])]);
        meal.setAttribute("aria-label", "Lọc theo bữa đã đăng ký");
        const delivery = select("", [["", "Mọi trạng thái thông báo"], ...[...new Set(conf.invites.map(row => row.delivery))]
            .map(value => [value, display(value)])]);
        delivery.setAttribute("aria-label", "Trạng thái thông báo");
        const selectedCount = el("p", { "aria-live": "polite" });
        const updateCount = () => { selectedCount.textContent = "Đã chọn " + selected.size + " khách"; };
        updateCount();
        const invites = el("div");
        function draw() {
            const query = search.value.toLocaleLowerCase("vi").trim();
            const rows = conf.invites.filter(row => (!agency.value || row.agency_name === agency.value)
                && (!response.value || responseLabel(row, conf.meals) === response.value)
                && (!meal.value || row.answers[meal.value] === "yes")
                && (!delivery.value || row.delivery === delivery.value)
                && [personName(row),row.real_name,row.zalo_name,row.position,row.agency_name].join(" ").toLocaleLowerCase("vi").includes(query));
            invites.replaceChildren(paginate(rows, page => table(
                [...(office && sending ? ["Chọn"] : []), "Khách mời", "Phản hồi", "Bữa đã chọn", "Thông báo", "Cập nhật", ""], page.map(row => {
                const checkbox = el("input", { type: "checkbox", checked: selected.has(row.name),
                    "aria-label": "Chọn " + personName(row) });
                checkbox.addEventListener("change", () => {
                    if (checkbox.checked) selected.add(row.name);
                    else selected.delete(row.name);
                    updateCount();
                });
                const registered = conf.meals.filter(item => row.answers[item.name] === "yes");
                return [...(office && sending ? [checkbox] : []),
                    el("div", { class: "vpt-row-title" }, el("strong", {}, personName(row)),
                        el("small", {}, [row.position, row.agency_name].filter(Boolean).join(" · ")),recordedName(row)),
                    responseLabel(row, conf.meals), `${registered.length}/${conf.meals.length}`,
                    display(row.delivery), datetime(row.responded_on),
                    menu("Thao tác",
                        button("Xem chi tiết", () => modal(personName(row), [
                            recordedName(row),el("p", {}, conf.conference_name), el("p", {}, responseLabel(row, conf.meals)),
                            el("ul", {}, registered.map(item => el("li", {}, mealLabel(item), " · ", item.venue))),
                            office && row.response_note ? el("p", {}, row.response_note) : null,
                        ])),
                        office ? button("Xem trước thông báo", async () => modal("Nội dung thông báo",
                            el("p", { class: "vpt-message" }, await api("preview", { conference: name, invitation: row.name })))) : null,
                        responseCommand ? button(responseCommand, () => modal(responseCommand,
                            [el("p", {}, el("strong", {}, personName(row))), el("p", {}, conf.conference_name),
                                el("p", {}, "Hiện tại · " + (registered.map(mealLabel).join(", ") || responseLabel(row, conf.meals))),
                                ...answerFields(conf.meals, row.answers),
                                field(["source", "Nguồn xác nhận", ["Điện thoại", "Văn bản", "Trực tiếp", "Khác"]]),
                                field(["note", "Lý do ghi nhận thay", "textarea", true])], async form => {
                                const { source, note, ...answers } = values(form);
                                await api("record_response", { conference: name, invitation: row.name, source, note, answers }, true);
                                await refresh();
                                status("Đã cập nhật đăng ký.");
                            })) : null,
                        canEditStructure && canInvite && row.delivery === "Chưa gửi" && !row.responded_on ? button("Xóa khỏi danh sách mời",
                            () => modal("Xóa khỏi danh sách mời", el("p", {}, personName(row)), async () => {
                            await api("remove_guest", { conference: name, invitation: row.name }, true);
                            await refresh();
                            status("Đã xóa khỏi danh sách mời.");
                        }, "Xác nhận xóa")) : null)];
            }))));
        }
        for (const element of [search, agency, response, meal, delivery]) element.addEventListener("input", draw);
        draw();
        const messages = conf.events.filter(event => event.details.transport === "mock" || (event.details.transport === "zalo" && event.details.notification));
        const history = conf.events.filter(event => !event.details.transport);
        const serviceMeals = conf.closure.summary && (closed || conf.status === "Hoàn thành")
            ? conf.closure.summary.meals : conf.summary.meals;
        replaceConferenceSections(content, el("h2", {}, "Quản lý đăng ký"), commands, tally,
        table(["Ngày ăn", "Bữa ăn", "Địa điểm", closed || conf.status === "Hoàn thành" ? "Số suất đã chốt" : "Số suất dự kiến",
            "Tiến độ phục vụ"], serviceMeals.map(row => [
            date(row.meal_date), row.meal_period, row.venue, row.quantity,
            closed || conf.status === "Hoàn thành" ? conf.service[row.name]?.status || "Chờ phục vụ" : "—",
        ])),
        el("h2", {}, "Khách mời"), el("div", { class: "vpt-filters" }, search, agency, response, meal, office ? delivery : null),
        office && sending ? selectedCount : null, invites,
        canReadOffice ? el("div", { class: "vpt-actions" },
            button("Lịch sử gửi thông báo", () => modal("Lịch sử gửi thông báo", notificationHistory(messages))),
            button("Lịch sử hội nghị", () => modal("Lịch sử hội nghị", administrationHistory(history, conf.meals)))) : null);
    }

    function wireReportFilters(controls, apply) {
        const kind = controls.elements.kind;
        function syncConferenceFields() {
            if (!kind) return;
            for (const key of ["conference", "period", "venue"]) {
                controls.elements[key].disabled = kind.value === "daily";
            }
        }
        kind?.addEventListener("change", syncConferenceFields);
        controls.addEventListener("submit", event => { event.preventDefault(); apply(); });
        controls.addEventListener("reset", () => setTimeout(() => {
            // Native reset restores select values after the reset event.
            syncConferenceFields();
            apply();
        }, 0));
    }

    async function report(kind) {
        const service = kind === "service";
        const [conferences, options] = await Promise.all([api("conferences"), api("service_plan", { forecast: service })]);
        const state = ["Dự kiến", "Chờ phục vụ", "Đang chuẩn bị", "Đã phục vụ"];
        const today = new Intl.DateTimeFormat("sv-SE", { timeZone: "Asia/Ho_Chi_Minh" }).format(new Date());
        const controls = el("form", { class: "vpt-filters vpt-report-filters" },
            field(["start", "Từ ngày", "date"], service ? today : ""),
            field(["end", "Đến ngày", "date"]),
            !service ? field(["kind", "Loại cơm", [["", "Tất cả"], ["daily", "Cơm hằng ngày"], ["conference", "Cơm hội nghị"]]]) : null,
            field(["conference", "Hội nghị", [["", "Tất cả hội nghị"], ...conferences.map(row => [row.name, row.conference_name])]]),
            field(["period", "Bữa ăn", [["", "Tất cả bữa"], ...periods]]),
            field(["venue", "Địa điểm phục vụ", [["", "Tất cả địa điểm"], ...new Set(options.map(row => row.venue).filter(Boolean))]]),
            service ? field(["status", "Trạng thái phục vụ", [["", "Tất cả trạng thái"], ...state]]) :
                field(["breakdown", "Chi tiết theo bữa", "checkbox"]),
            el("div", { class: "vpt-actions" }, el("button", { type: "submit", class: "vpt-primary" }, "Áp dụng"),
                el("button", { type: "reset" }, "Đặt lại")));
        const action = el("div", { class: "vpt-actions" });
        const body = el("div");
        let latestRequest = 0;
        let appliedFilters = {};
        function render(rows, filters) {
            const total = (key, records = rows) => records.reduce((sum, row) => sum + row[key], 0);
            action.replaceChildren(excel("Xuất Excel", kind, "", filters));
            if (service) {
                const confirmed = rows.filter(row => !row.forecast);
                body.replaceChildren(summary([
                    ["Hội nghị", new Set(rows.map(row => row.conference)).size],
                    ["Bữa ăn", rows.length], ["Suất đã chốt", total("quantity", confirmed)],
                    ["Bữa đã phục vụ", confirmed.filter(row => row.status === "Đã phục vụ").length + "/" + confirmed.length],
                ]), paginate(rows, page => table(
                    ["Hội nghị", "Ngày ăn", "Bữa", "Địa điểm", "Số suất", "Phụ trách", "Trạng thái", "Thao tác"],
                    page.map(row => [
                        el("a", { href: conferenceUrl(row.conference) }, row.conference_name), date(row.meal_date),
                        row.meal_period, row.venue, row.quantity + (row.forecast ? " dự kiến" : " đã chốt"),
                        row.coordinator, display(row.status),
                        row.conference_status === "Đã chốt" && row.can_update_service !== false ? button("Cập nhật", () => modal("Cập nhật phục vụ", [
                            el("p", {}, el("strong", {}, row.conference_name)),
                            el("p", {}, [mealLabel(row), row.venue, row.quantity + " suất đã chốt"].filter(Boolean).join(" · ")),
                            el("p", {}, "Hiện tại · " + row.status),
                            field(["status", "Trạng thái mới", state.slice(state.indexOf(row.status))], row.status),
                            field(["note", "Ghi chú", "textarea"], row.note),
                        ], async form => {
                            await api("update_service", { conference: row.conference, meal: row.name, ...values(form) }, true);
                            await load(appliedFilters);
                            status("Đã cập nhật trạng thái phục vụ.");
                        }, "Lưu cập nhật")) : null,
                    ]))));
            } else {
                body.replaceChildren(summary([
                    ["Cơm hằng ngày", total("daily")], ["Cơm hội nghị đã chốt", total("conference")],
                    ["Tổng cần phục vụ", total("total")],
                ]), paginate(rows, page => table(
                    ["Ngày", ...(filters.breakdown ? ["Bữa ăn"] : []), "Cơm hằng ngày", "Cơm hội nghị đã chốt", "Tổng cần phục vụ", "Thao tác"],
                    page.map(row => [
                        date(row.date), ...(filters.breakdown ? [row.period] : []), row.daily, row.conference, row.total,
                        Object.keys(row.conferences).length ? button("Xem hội nghị", () => modal("Hội nghị trong báo cáo",
                            el("ul", {}, Object.entries(row.conferences).map(([name, title]) =>
                                el("li", {}, el("a", { href: conferenceUrl(name) }, title)))))) : null,
                    ]), ["Tổng cộng", ...(filters.breakdown ? [""] : []), total("daily"), total("conference"), total("total"), ""])));
            }
        }
        async function load(filters) {
            const request = ++latestRequest;
            const rows = await api(service ? "service_plan" : "daily_totals", filters);
            if (request !== latestRequest) return;
            appliedFilters = filters;
            render(rows, filters);
        }
        function apply() {
            const filters = values(controls);
            if (filters.start && filters.end && filters.start > filters.end) {
                status("Ngày kết thúc phải từ ngày bắt đầu trở đi.", true);
                return;
            }
            if (filters.kind === "daily") {
                for (const field of ["conference", "period", "venue"]) delete filters[field];
            }
            if (service) filters.forecast = 1;
            status("Đang tải dữ liệu…");
            load(filters).then(() => status()).catch(error => status(error.message, true));
        }
        wireReportFilters(controls, apply);
        content.replaceChildren(el("div", { class: "vpt-heading" },
            el("h1", {}, service ? "Tổng hợp phục vụ" : "Báo cáo, thống kê"), action), controls, body);
        await load(service ? { forecast: 1, start: today } : {});
    }

    function conferenceUrl(name) {
        return "/xac-nhan-com-hoi-nghi?" + new URLSearchParams({ conference: name });
    }

    let activeGuestTab = "personal";

    function registrationForm(data) {
        const chosen = data.meals.filter(meal => data.answers[meal.name] === "yes");
        const pending = data.meals.filter(meal => !data.answers[meal.name]);
        const group = responseLabel(data, data.meals);
        const result = chosen.length ? `Đã đăng ký ${chosen.length}/${data.meals.length} bữa`
            : group === "Không tham gia" ? "Đã xác nhận không tham gia" : group === "Phản hồi một phần" ? group : "Chưa phản hồi";
        const record = el("section", { class: "vpt-registration-result" },
            el("h2", {}, "Kết quả đăng ký"), el("strong", {}, result),
            data.responded_on ? el("p", {}, "Cập nhật lúc " + datetime(data.responded_on)) : null,
            chosen.length ? el("ul", {}, chosen.map(row => el("li", {}, mealLabel(row), row.venue ? " · " + row.venue : ""))) : null,
            data.responded_on && pending.length ? el("p", {}, "Chưa phản hồi: " + pending.map(mealLabel).join(", ")) : null,
            button("Lịch sử đăng ký", () => modal("Lịch sử đăng ký", historyEntries(data.history, data.meals))));
        if (!data.editable) {
            const message = {
                "Hết hạn lấy ý kiến": "Đã hết thời hạn đăng ký. Bạn có thể xem lại kết quả bên dưới.",
                "Đã chốt": "Danh sách đã chốt. Bạn có thể xem lại kết quả bên dưới.",
                "Đã huỷ": "Hội nghị đã hủy.",
                "Chưa đến giờ đăng ký": "Phiên chưa đến giờ đăng ký.",
            }[data.status];
            return el("div", { class: "vpt-guest" }, message ? el("p", { class: "vpt-callout" }, message) : null, record);
        }
        const groups = new Map();
        for (const meal of data.meals) {
            if (!groups.has(meal.meal_date)) groups.set(meal.meal_date, []);
            groups.get(meal.meal_date).push(meal);
        }
        const count = el("strong", { "aria-live": "polite" });
        const save = el("button", { type: "submit", class: "vpt-primary" }, "Lưu và gửi");
        const errorMessage = el("p", { role: "alert", class: "vpt-error" });
        const decline = button("Tôi không tham gia", () => modal("Xác nhận không tham gia",
            el("p", {}, "Bạn sẽ không đăng ký bữa ăn nào tại hội nghị này."), () => submit([], true), "Xác nhận"));
        const form = el("form", {}, [...groups].map(([day, meals]) => el("fieldset", { class: "vpt-meal-group" },
            el("legend", {}, date(day)), meals.map(row => el("label", { class: "vpt-meal-choice" },
                el("input", { type: "checkbox", value: row.name, checked: data.answers[row.name] === "yes" }),
                el("span", {}, el("strong", {}, "Bữa " + row.meal_period.toLocaleLowerCase("vi")),
                    row.venue ? el("small", {}, row.venue) : null))))));
        const boxes = [...form.querySelectorAll("input")];
        const selected = () => boxes.filter(box => box.checked).map(box => box.value);
        const update = () => {
            count.textContent = "Đã chọn " + selected().length + "/" + boxes.length + " bữa";
            save.disabled = !selected().length;
        };
        const toggle = button("Chọn hoặc bỏ chọn tất cả", () => {
            const checked = selected().length !== boxes.length;
            for (const box of boxes) box.checked = checked;
            update();
        });
        async function submit(selected_meals, declined = false) {
            form.setAttribute("aria-busy", "true");
            for (const control of [...boxes, toggle, save, decline]) control.disabled = true;
            save.textContent = "Đang lưu…";
            try {
                const changed = await api("respond", { conference: data.name, selected_meals, decline: declined }, true);
                await guestPage();
                status(declined ? "Đã ghi nhận: Không tham gia." : changed ? "Đã gửi đăng ký." : "Đăng ký của bạn đã được ghi nhận.");
            } finally {
                for (const control of [...boxes, toggle, decline]) control.disabled = false;
                save.textContent = "Lưu và gửi";
                form.removeAttribute("aria-busy");
                update();
            }
        }
        form.addEventListener("change", update);
        form.addEventListener("submit", async event => {
            event.preventDefault();
            if (save.disabled) return;
            errorMessage.textContent = "";
            try { await submit(selected()); }
            catch (error) { if(window.VPTUTQUI){errorMessage.setAttribute("aria-live","off");status(error.message,true);} errorMessage.textContent = error.message; }
        });
        form.prepend(el("p", {}, "Khi lưu, bữa không chọn sẽ ở trạng thái Chưa phản hồi."),
            el("div", { class: "vpt-actions" }, count, boxes.length > 1 ? toggle : null));
        form.append(errorMessage, el("div", { class: "vpt-actions vpt-registration-actions" }, save, decline));
        update();
        return el("div", { class: "vpt-guest" },
            el("section", { class: "vpt-register-choice" }, el("h2", {}, "Chọn bữa ăn"), form), record);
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
            if (guest.dataset.demo !== "1" || guest.dataset.qaSignedIn === "1") {
                guest.replaceChildren(el("a", { href: guest.dataset.authUrl, class: "vpt-primary" },
                    guest.dataset.qaSignedIn === "1" ? "Tiếp tục" : "Xác thực qua Zalo"));
            }
            throw error;
        }
        const registration = document.querySelector("#vpt-registration");
        const tabs = document.querySelector("#vpt-guest-tabs");
        document.querySelector("#vpt-person").textContent = data.person ? "Xin chào, " + data.person : "";
        const meta = [
            ["Thời gian", datetime(data.starts_on) + " đến " + datetime(data.ends_on)],
            ["Địa điểm", data.venue], ["Đơn vị tổ chức", data.organizer_name],
            ["Hạn đăng ký", data.deadline && datetime(data.deadline)],
        ];
        const details = [
            ["Nội dung", data.description], ["Mở đăng ký", data.registration_starts_on && datetime(data.registration_starts_on)],
            ["Liên hệ", [data.coordinator, data.contact].filter(Boolean).join(" · ")],
        ].filter(([, value]) => value);
        const definitionList = rows => el("dl", { class: "vpt-vote-details" }, rows.filter(([, value]) => value)
            .map(([label, value]) => el("div", {}, el("dt", {}, label), el("dd", {}, value))));
        replaceConferenceSections(guest, el("h1", {}, data.conference_name),
            conferenceSchedule(data,true), definitionList(meta),
            details.length ? el("details", { class: "vpt-disclosure" }, el("summary", {}, "Thông tin hội nghị"),
                definitionList(details)) : null);
        if (data.invited) registration.replaceChildren(registrationForm(data));
        async function showTab(tab) {
            const managing = tab === "manage";
            registration.hidden = managing;
            content.hidden = !managing;
            for (const item of tabs.children) item.toggleAttribute("data-active", item.dataset.view === tab);
            if (managing) await conferenceDetail(conference, data.office);
        }
        tabs.hidden = !(data.invited && data.kitchen);
        if (!tabs.hidden) {
            tabs.replaceChildren(button("Đăng ký của tôi", () => {
                activeGuestTab = "personal";
                return showTab(activeGuestTab);
            }, { "data-view": "personal" }), button(data.office ? "Quản lý hội nghị" : "Theo dõi hội nghị", () => {
                activeGuestTab = "manage";
                return showTab(activeGuestTab);
            }, { "data-view": "manage" }));
        }
        await showTab(data.kitchen && (!data.invited || activeGuestTab === "manage") ? "manage" : "personal");
        status();window.VPTUTQUI?.consumeFlash();
    }

    if (guest) guestPage().catch(error => status(error.message, true));
    else if (content) {
        const tabs = { conferences, guest: () => catalog("guest"), agency: () => catalog("agency"),
            service: () => report("service"), daily: () => report("daily") };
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
            const view = node.dataset.tab;
            history.replaceState(null, "", view === "conferences" ? location.pathname : "?view=" + view);
            void open(node.dataset.tab);
        });
        const view = new URLSearchParams(location.search).get("view");
        void (async () => {
            await open(location.hash.slice(1) || view || "conferences");
            if (view === "create" && content.dataset.office === "1") {
                try { conferenceCreateChoice(); }
                catch (error) { status(error.message, true); }
            }
        })();
    }
})();
