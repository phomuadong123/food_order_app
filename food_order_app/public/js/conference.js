(() => {
    "use strict";

    const content = document.querySelector("#vpt-content");
    const guest = document.querySelector("#vpt-guest");
    const dialog = document.querySelector("#vpt-dialog");
    const notice = document.querySelector("#vpt-status");
    let dialogReturn = null;
    const prefix = "/api/method/food_order_app.conference.";
    const Org=window.VPTUTQOrgSelector;
    const orgOptions=({kind,...params})=>api("catalog",{kind:"organization",option_kind:kind,...params});
    const orgMeta=row=>["agency","unit","department","position"].map(k=>Org.metadata(row,k)).filter(v=>v!=="—").join(" · ");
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
        ["conference_name", "Tên phiên cơm", "text", true],
        ["organizer", "Đơn vị tổ chức", "agency", true],
        ["venue", "Địa điểm phục vụ", "text", true],
        ["registration_starts_on", "Mở đăng ký", "datetime-local", true], ["deadline", "Hạn đăng ký", "datetime-local", true],
        ["description", "Nội dung", "textarea"], ["coordinator", "Người phụ trách"], ["contact", "Thông tin liên hệ"],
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

    function modalButton(label, action, options = {}) {
        let node;
        node = button(label, () => action(node.closest(".vpt-menu")?.querySelector(":scope > summary") || node), options);
        return node;
    }

    function modalFrom(opener, title, elements, submit, label) {
        return modal(title, elements, submit, label, opener);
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
            registration:row.status,label:"Lịch cơm hội nghị",prominent});
        return el("div",{class:"vpt-schedule-status"},timeline,
            el("div",{},el("small",{},"Đăng ký: "),conferenceState(row.status)));
    }

    function modal(title, elements, submit, label = "Lưu", opener = document.activeElement) {
        if (opener?.isConnected && opener !== document.body && opener !== document.documentElement && !dialog.contains(opener)) dialogReturn=opener;
        const body = el("div", { class: "vpt-dialog-body" }, elements);
        const form = el("form", {}, body);
        const errorMessage = el("p", { role: "alert", class: "vpt-error" });
        const close = submit ? button("Hủy", () => dialog.close()) : null;
        const dismiss = button("×", () => dialog.close(), { "aria-label": "Đóng hộp thoại", class: "vpt-dismiss" });
        const save = el("button", { type: "submit", class: "vpt-primary" }, label);
        if (submit) form.append(errorMessage, el("div", { class: "vpt-actions" }, close, save));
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
        const heading = el("h2", { id: "vpt-dialog-title", tabindex: "-1" }, title);
        dialog.replaceChildren(el("div", { class: "vpt-dialog-head" }, heading, dismiss), form);
        dialog.onclose = () => {
            if(dialog.open)return;
            const target=dialogReturn;dialogReturn=null;
            if(target?.isConnected && !target.disabled)target.focus({preventScroll:true});
        };
        dialog.showModal();
        heading.focus({preventScroll:true});
    }

    function excel(label, kind, conference = "", filters = {}) {
        return el("a", { class: "vpt-link-button", href: prefix + "spreadsheets.export_xlsx?"
            + new URLSearchParams({ kind, conference, filters: JSON.stringify(filters) }) }, label);
    }

    function upload(kind, refresh, conference = "") {
        return modalButton("Nhập Excel", opener => {
            const input = el("input", { type: "file", accept: ".xlsx", required: true });
            const template = excel("Tải tệp mẫu", kind + "_template");
            modalFrom(opener, "Nhập Excel", [el("p", {}, "Dùng tệp mẫu và giữ nguyên tiêu đề cột. Tối đa 1.000 dòng và 2 MB."),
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
        const edit = (record = { active: 1 }, opener) => modalFrom(opener, record.name ? "Cập nhật" : "Thêm mới",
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
                ...(!limitedAgency ? [modalButton("Sửa", opener => edit(row, opener))] : []),
            ]))));
        }
        for (const element of [search, agencyFilter, active]) element.addEventListener("input", draw);
        draw();
        content.replaceChildren(heading(title, modalButton("Thêm mới", opener => edit(undefined, opener), { class: "vpt-primary" }),
            kind==="agency"&&!limitedAgency?el("a",{class:"vpt-link-button",href:"/danh-muc-dung-chung"},"Danh mục dùng chung"):null,
            menu("Excel", limitedAgency || kind==="agency" ? null : upload(kind, () => catalog(kind)),
                limitedAgency || kind==="agency" ? null : excel("Tải mẫu", kind + "_template"), excel("Xuất Excel", kind))),
            el("div", { class: "vpt-filters" }, search, kind === "guest" ? agencyFilter : null, active), results);
    }

    // Standalone native session: child dates/periods are the real meal roster;
    // only one shared service envelope is stored by the existing native schema.
    // Do not invent individual hours for multiple children or require an event.
    function standaloneMealPayload(form, rows, organizerId, record = {}) {
        const fail=message=>{throw new Error(message);};
        const day=v=>typeof v==="string"&&/^\d{4}-\d{2}-\d{2}$/.test(v)&&Number.isFinite(Date.parse(v+"T00:00:00Z"))&&new Date(v+"T00:00:00Z").toISOString().slice(0,10)===v;
        const clock=v=>typeof v==="string"&&/^([01]\d|2[0-3]):[0-5]\d$/.test(v);
        const dt=v=>typeof v==="string"&&v.length===16&&v[10]==="T"&&day(v.slice(0,10))&&clock(v.slice(11));
        const title=String(form.conference_name||"").trim(), venue=String(form.venue||"").trim();
        if(!title||!venue||!organizerId)fail("Nhập tên phiên cơm, đơn vị tổ chức và địa điểm phục vụ.");
        if(!Array.isArray(rows)||!rows.length||rows.some(r=>!day(r.meal_date)||!periods.includes(r.meal_period)))fail("Chọn ngày ăn và bữa ăn hợp lệ.");
        const keys=rows.map(r=>r.meal_date+"|"+r.meal_period);
        if(new Set(keys).size!==keys.length)fail("Không nhập trùng ngày và bữa ăn.");
        if(!clock(form.service_start)||!clock(form.service_end))fail("Nhập giờ bắt đầu và kết thúc phục vụ.");
        const days=rows.map(r=>r.meal_date).sort();
        let start=days[0]+"T"+form.service_start,end=days[days.length-1]+"T"+form.service_end;
        // When editing an established draft, preserve existing native envelope
        // byte-for-byte if meal dates and service clocks were not changed.
        const previousDays=(record.meals||[]).map(r=>r.meal_date).sort();
        if(record.name&&previousDays.length===days.length&&previousDays.every((v,i)=>v===days[i])&&
            String(record.starts_on||"").slice(11,16)===form.service_start&&String(record.ends_on||"").slice(11,16)===form.service_end){
            start=String(record.starts_on).replace(" ","T");end=String(record.ends_on).replace(" ","T");
        }
        if(start>=end)fail("Giờ kết thúc phục vụ phải sau giờ bắt đầu.");
        if(!dt(form.registration_starts_on)||!dt(form.deadline)||form.registration_starts_on>=form.deadline)fail("Thời điểm mở đăng ký phải trước hạn đăng ký.");
        const data=Object.fromEntries(conferenceFields.map(([key])=>[key,form[key]||""]));
        Object.assign(data,{conference_name:title,organizer:organizerId,venue,starts_on:start,ends_on:end,
            meals:rows.map(r=>({meal_date:r.meal_date,meal_period:r.meal_period,venue:String(r.meal_venue||"").trim()||venue}))});
        return data;
    }

    async function conferenceCreateChoice(opener=content.querySelector("[data-vpt-create-trigger]")){
        // Open standalone directly. Linking an existing event is an explicit
        // alternative, never a prerequisite or hidden default.
        try{await conferenceForm({},opener);}catch(error){status(error.message,true);}
    }
    async function conferenceForm(record = {}, opener) {
        const agencies=record.name&&!record.organizer_label?await api("catalog",{kind:"agency"}):[];
        const label=record.organizer_label||agencies.find(row=>row.name===record.organizer)?.agency_name||"";
        const organizer=Org.create({levels:[{key:"organizer",label:"Đơn vị tổ chức *"}],getOptions:orgOptions,
            initial:{organizer:{id:record.organizer||"",label}}});
        const picker = record.name ? null : guestPicker();
        const meals = el("div");
        function addMeal(row = {}) {
            const index = meals.children.length + 1;
            const fields = el("div", { class: "vpt-grid vpt-meal-editor", "data-meal": index },
                field(["meal_date", "Ngày ăn", "date", true], row.meal_date),
                field(["meal_period", "Bữa ăn", periods, true], row.meal_period||"Trưa"),
                el("details",{class:"vpt-disclosure",open:Boolean(row.venue&&row.venue!==record.venue)},el("summary",{},"Địa điểm riêng của bữa (nếu khác)"),
                    field(["meal_venue", "Địa điểm riêng", "text"], row.venue&&row.venue!==record.venue?row.venue:"")),
                button("Xóa bữa", () => { if (meals.children.length > 1) fields.remove(); }));
            meals.append(fields);
        }
        for (const row of record.meals?.length?record.meals:[{}]) addMeal(row);
        const renderFields = keys => el("div", { class: "vpt-grid" }, conferenceFields.filter(def=>keys.includes(def[0])).map(def => def[0]==="organizer"?organizer.node:
            field(def, record[def[0]], agencies.filter(row => row.active || row.name === record.organizer))));
        modalFrom(opener, record.name ? "Cập nhật phiên cơm" : "Tạo phiên cơm độc lập", [
            !record.name?el("p",{class:"vpt-subtle"},"Không cần tạo sự kiện trước. ",el("a",{class:"vpt-link-button",href:"/su-kien?view=meal-select"},"Gắn sự kiện đã có")):null,
            renderFields(["conference_name","organizer","venue"]),
            el("h3", {}, "Bữa ăn và phục vụ"), meals, button("Thêm bữa", () => addMeal()),
            el("div", {class:"vpt-grid"},field(["service_start","Giờ bắt đầu phục vụ (ngày ăn đầu tiên)","time",true],String(record.starts_on||"").slice(11,16)),
                field(["service_end","Giờ kết thúc phục vụ (ngày ăn cuối cùng)","time",true],String(record.ends_on||"").slice(11,16))),
            el("h3", {}, "Thời gian đăng ký"), renderFields(["registration_starts_on","deadline"]),
            picker ? el("details", { class: "vpt-disclosure",open:true }, el("summary", {}, "Chọn khách mời"), picker.node) : null,
            el("details", { class: "vpt-disclosure" }, el("summary", {}, "Thông tin bổ sung"),
                renderFields(["description","coordinator","contact","message","notes"])),
        ], async form => {
            const rows=[...meals.children].map(row=>Object.fromEntries([...row.querySelectorAll("[name]")].map(input=>[input.name,input.value])));
            const data=standaloneMealPayload(values(form),rows,organizer.values().organizer.id,record);
            if (picker) { picker.ready(); data.zalo_users = [...picker.picked]; }
            const name = await api("save_conference", { name: record.name, values: data }, true);
            window.VPTUTQUI?.flash(record.name?"Đã lưu phiên cơm.":"Đã tạo bản nháp phiên cơm.");
            location.assign("/xac-nhan-com-hoi-nghi?" + new URLSearchParams({ conference: name }));
        }, "Lưu bản nháp");
    }

    async function conferences() {
        const search = el("input", { placeholder: "Tìm theo tên phiên cơm", "aria-label": "Tìm phiên cơm" });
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
                results.replaceChildren(table(["Phiên cơm hội nghị","Trạng thái","Hạn đăng ký","Khách đã phản hồi","Số bữa","Thao tác"],result.items.map(row=>[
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
            ? modalButton("Tạo phiên đăng ký", conferenceCreateChoice, { class: "vpt-primary", "data-vpt-create-trigger": "" }) : null,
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
            const oaChild=event.source==="Zalo OA"?meals.find(m=>m.name===event.response_child):null;
            const oaAnswer=oaChild?event.after?.[oaChild.name]:null;
            return el("li", {}, el("strong", {}, actorName(event)), el("small", {}, datetime(event.creation)),
                oaChild&&["yes","no"].includes(oaAnswer)?el("p",{},mealLabel(oaChild)+" · "+(oaAnswer==="yes"?"Đăng ký cơm":"Không đăng ký")):null,
                event.source === "Zalo OA" ? el("p", {}, "Khách xác nhận qua Zalo OA") : event.source && event.source !== "Khách tự xác nhận" ? el("p", {}, "Ghi nhận thay qua " + event.source) : null,
                event.provider_occurred_on ? el("p", {}, "Thời điểm phản hồi trên Zalo · " + datetime(event.provider_occurred_on)) : null,
                event.fetched_on ? el("p", {}, "Tiếp nhận lúc · " + datetime(event.fetched_on)) : null,
                event.processed_on ? el("p", {}, "Ghi nhận lúc · " + datetime(event.processed_on)) : null,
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
        return [el("p",{},"OA tiếp nhận chưa đồng nghĩa đã xác minh giao tin hoặc khách đã đăng ký."),
            paginate(messages, page => table(["Người nhận", "Người lập yêu cầu", "Kết quả", "Thời gian lập", "Thử gửi lúc", "Chi tiết"],
            page.map(event => {
                const info = event.details.notification;
                const head=[event.details.recipient_display_name || "Chưa có họ tên",actorName(event)];
                if (!info) return [...head,display(event.action),datetime(event.creation),"—","—"];
                const body = el("details", {}, el("summary", {}, "Xem nội dung và kết quả"),
                    info.reason ? el("p", {}, info.reason) : null,
                    ...String(info.content || "").split("\n").filter(Boolean).map(line => el("p", {}, line)),
                    ...(Array.isArray(info.meals)?info.meals.filter(m=>m&&typeof m.status==="string").map(m=>el("section",{},
                        el("strong",{},[m.period,m.meal_date,m.venue].filter(Boolean).join(" · ")),el("p",{},m.status),
                        m.reason?el("p",{},m.reason):null,m.attempted_on?el("p",{},"Thử gửi lúc · "+datetime(m.attempted_on)):null,
                        m.result_on?el("p",{},"Ghi nhận kết quả lúc · "+datetime(m.result_on)):null,
                        m.provider_on?el("p",{},"OA ghi nhận · "+datetime(m.provider_on)):null,
                        m.content?el("p",{class:"vpt-message"},m.content):null,
                        Array.isArray(m.buttons)&&m.buttons.length?el("p",{},"Nút xác nhận · "+m.buttons.join(" / ")):null)):[]),
                    info.provider_on ? el("p", {}, "OA ghi nhận: " + datetime(info.provider_on)) : null,
                    info.checked_on ? el("p", {}, "Kiểm tra lúc: " + datetime(info.checked_on)) : null,
                    info.result_on ? el("p", {}, "Ghi nhận kết quả: " + datetime(info.result_on)) : null);
                return [...head,info.status,datetime(event.creation),datetime(info.attempted_on),body];
            })))];
    }

    function linkedNotificationHistory(name) {
        const root=el("section",{},el("p",{},"Thông báo đúng bữa cơm liên kết theo các mốc đã lập. Hồ sơ không ghi nhận người thực hiện riêng cho từng lượt tự xử lý. OA tiếp nhận chưa đồng nghĩa đã xác minh giao tin hoặc khách đã đăng ký."));
        const area=el("div",{role:"region","aria-label":"Lịch sử thông báo bữa cơm"});root.append(area);
        let page=1,size=25,seq=0,notice=null;
        const load=async()=>{
            const token=++seq;area.replaceChildren(el("p",{},"Đang tải lịch sử…"));
            try{
                const r=await api("detail",{name,compact:1,history_page:page,history_page_size:size,...(notice?{history_notice:notice}:{} )});
                if(token!==seq||!root.isConnected)return;
                if(!r||!Array.isArray(r.items))throw new Error("Dữ liệu lịch sử không hợp lệ.");
                page=r.page;
                if(notice){const phase={Evaluation:"Đánh giá mốc",Claim:"Nhận xử lý",Result:"Kết quả gửi",Verification:"Đối soát"};
                    const outcome={Ready:"Đã đánh giá, chờ xử lý",Claimed:"Đã nhận xử lý, chưa xác nhận gửi","Not evaluated":"Chưa đánh giá","Not attempted":"Chưa thực hiện gửi",Unconfigured:"Dịch vụ chưa bật","Failed confirmed":"Bị từ chối",Unknown:"Chưa xác nhận kết quả","OA accepted unverified":"OA tiếp nhận, chưa đối soát","Verified success":"Chưa đủ chứng cứ đối soát","Legacy unverified":"Lịch sử chưa đối soát"};
                    area.replaceChildren(button("Về danh sách thông báo",()=>{notice=null;page=1;load();}),
                        r.items.length?table(["Người nhận", "Ghi nhận", "Kết quả", "Thời gian", "Thử gửi", "OA tiếp nhận", "Xác minh", "Nội dung / lý do"],r.items.map(v=>[v.recipient_name||"—",phase[v.phase]||"Ghi nhận lịch sử",v.outcome==="Verified success"&&v.verified_on?"Đã đối soát gửi":Object.hasOwn(outcome,v.outcome)?outcome[v.outcome]:"Cần đối soát",datetime(v.observed_on),datetime(v.attempted_on),datetime(v.accepted_on),datetime(v.verified_on),el("div",{},v.reason?el("p",{},v.reason):null,v.content_text?el("p",{class:"vpt-message"},v.content_text):null)])):el("p",{},"Chưa có ghi nhận chi tiết cho thông báo này."));
                }else area.replaceChildren(r.items.length?table(["Người nhận", "Dự kiến gửi", "Đánh giá mốc", "Thử gửi", "OA tiếp nhận", "Xác minh", "Kết quả", "Chi tiết"],r.items.map(v=>[v.recipient_name||"—",datetime(v.due_on),datetime(v.evaluated_on),datetime(v.attempted_on),datetime(v.accepted_on),datetime(v.verified_on),el("div",{},v.label,v.reason?el("small",{},v.reason):null),button("Xem chi tiết",()=>{notice=v.id;page=1;load();})])):el("p",{},"Chưa có mốc thông báo được ghi nhận cho bữa cơm này."));
                if(window.VPTUTQUI?.pager)area.append(window.VPTUTQUI.pager(r,n=>{page=n;load();},n=>{size=n;page=1;load();},"ghi nhận"));
            }catch(e){if(token===seq&&root.isConnected)area.replaceChildren(el("p",{},"Không thể tải lịch sử thông báo."),button("Thử lại",load));}
        };
        queueMicrotask(load);return root;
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

    // Selection remains one Set across page, search and catalogue filter changes.
    // IDs are native map names, not Zalo IDs. Only the server supplies candidates.
    function guestSelection(invited, limit=10000) {
        const picked=new Set(),unavailable=new Set();
        const valid=id=>typeof id==="string"&&id.length>0&&id.length<=140&&!/[\x00-\x1f\x7f]/.test(id);
        function idsExact(ids){if(!Array.isArray(ids)||!ids.every(valid)||new Set(ids).size!==ids.length)throw new Error("Danh sách lựa chọn không hợp lệ.");return ids;}
        function add(ids){
            const next=new Set(picked);
            for(const id of idsExact(ids))if(!invited.has(id))next.add(id);
            if(next.size>limit)throw new Error("Danh sách lựa chọn vượt giới hạn. Vui lòng thu hẹp bộ lọc.");
            for(const id of next)picked.add(id);
        }
        function selectAll(result){
            if(!result||!Number.isInteger(result.total_records)||result.total_records<0||result.total_records>limit||
               !Array.isArray(result.ids)||result.ids.length!==result.total_records)throw new Error("Danh sách lựa chọn không hợp lệ.");
            add(result.ids);
        }
        function remove(id){picked.delete(id);unavailable.delete(id);}
        function clear(){picked.clear();unavailable.clear();}
        function selectedPage(page,size){const all=[...picked],max=Math.max(1,Math.ceil(all.length/size));page=Math.max(1,Math.min(page,max));return {ids:all.slice((page-1)*size,page*size),pager:{page,page_size:size,total_records:all.length,total_pages:max,has_next:page<max}};}
        function materialize(ids,result){
            idsExact(ids);if(!result||!Array.isArray(result.items))throw new Error("Dữ liệu danh sách không hợp lệ.");
            const missing=idsExact(result.unavailable_ids),expected=new Set(ids),rows=new Map();
            for(const row of result.items){
                if(!row||!valid(row.name)||!expected.has(row.name)||rows.has(row.name)||row.available===false||(row.id!=null&&row.id!==row.name))throw new Error("Dữ liệu danh sách không hợp lệ.");
                rows.set(row.name,row);
            }
            for(const id of missing){if(!expected.has(id)||rows.has(id))throw new Error("Dữ liệu danh sách không hợp lệ.");rows.set(id,{name:id,available:false,display_name:"Không còn khả dụng"});}
            if(rows.size!==expected.size)throw new Error("Dữ liệu danh sách không đầy đủ.");
            for(const id of ids)if(picked.has(id)){if(rows.get(id).available===false)unavailable.add(id);else unavailable.delete(id);}
            return ids.map(id=>rows.get(id));
        }
        function selectedBatches(ids){
            idsExact(ids);const batches=[];let batch=[];
            for(const id of ids){
                const next=[...batch,id],encoded=new URLSearchParams({selected_ids:JSON.stringify(next)}).toString().length;
                if(batch.length&&(next.length>25||encoded>6000)){batches.push(batch);batch=[id];}
                else batch=next;
                if(new URLSearchParams({selected_ids:JSON.stringify(batch)}).toString().length>6000)throw new Error("Danh sách lựa chọn không hợp lệ.");
            }
            if(batch.length)batches.push(batch);return batches;
        }
        function ready(){if(unavailable.size)throw new Error("Có khách đã chọn không còn khả dụng. Vui lòng kiểm tra và bỏ chọn trước khi lưu.");}
        return {picked,add,selectAll,remove,clear,selectedPage,materialize,selectedBatches,ready};
    }
    function guestPicker(invited = new Set()) {
        const search=el("input",{placeholder:"Tìm họ tên, chức vụ, cơ quan", "aria-label":"Tìm khách"});
        const list=el("div",{class:"vpt-picker-list"}),count=el("strong",{"aria-live":"polite"}),showPicked=el("input",{type:"checkbox"});
        const state=guestSelection(invited),picked=state.picked;
        let page=1,size=25,seq=0,visible=[],bulkSeq=0,bulkPending=false,drawing=false;
        let allButton,pageButton;
        function controls(){if(allButton)allButton.disabled=bulkPending||drawing||showPicked.checked;if(pageButton)pageButton.disabled=bulkPending||drawing||!visible.length;}
        function cancelBulk(){bulkSeq++;bulkPending=false;controls();}
        const filter=Org.filter({getOptions:orgOptions,onChange:()=>{cancelBulk();showPicked.checked=false;page=1;draw();}});
        const updateCount=()=>{count.textContent=(bulkPending?"Đang chọn kết quả… · ":"")+"Đã chọn "+picked.size+" người";controls();};
        const currentQuery=()=>({search:search.value.trim(),...filter.params()});
        function render(rows,result){
            visible=rows;
            list.replaceChildren(el("div",{},rows.length?rows.map(row=>{
                const alreadyInvited=invited.has(row.name),box=el("input",{type:"checkbox",checked:picked.has(row.name),
                    disabled:alreadyInvited||row.available===false&&!picked.has(row.name)});
                box.addEventListener("change",()=>{
                    cancelBulk();
                    try{box.checked?state.add([row.name]):state.remove(row.name);}
                    catch(error){box.checked=picked.has(row.name);status(error.message,true);}
                    updateCount();if(showPicked.checked)draw();
                });
                return el("label",{},box," "+[personName(row),orgMeta(row),alreadyInvited?"Đã có trong danh sách":""].filter(Boolean).join(" · "));
            }):el("p",{},"Không có người dùng phù hợp.")));
            if(window.VPTUTQUI?.pager)list.append(window.VPTUTQUI.pager(result,n=>{page=n;draw()},n=>{page=1;size=n;draw()},"khách mời"));
            updateCount();
        }
        async function draw(){
            const token=++seq;drawing=true;visible=[];controls();list.setAttribute("aria-busy","true");list.replaceChildren(el("p",{},"Đang tải danh sách."));
            try{
                if(showPicked.checked){
                    const part=state.selectedPage(page,size);page=part.pager.page;
                    const rows=[];
                    // Each selected-page slice is server-revalidated in bounded requests.
                    // Never turn an unreturned ID into a silently dropped selection.
                    for(const ids of state.selectedBatches(part.ids)){
                        const r=await api("zalo_users",{selected_ids:ids});
                        if(token!==seq||!list.isConnected)return;
                        rows.push(...state.materialize(ids,r));
                    }
                    if(token!==seq||!list.isConnected)return;
                    render(rows,part.pager);return;
                }
                const r=await api("zalo_users",{page,page_size:size,...currentQuery()});
                if(token!==seq||!list.isConnected)return;if(!Array.isArray(r.items))throw new Error("Dữ liệu danh sách không hợp lệ.");
                page=r.page;render(r.items,r);
            }catch(error){if(token===seq&&list.isConnected)list.replaceChildren(el("p",{},error.message),button("Thử lại",draw));}
            finally{if(token===seq){drawing=false;list.removeAttribute("aria-busy");controls();}}
        }
        async function selectAllResults(){
            if(bulkPending||showPicked.checked)return;
            const token=++bulkSeq,query=currentQuery(),scope=JSON.stringify(query);
            bulkPending=true;updateCount();
            try{
                const r=await api("zalo_users",{...query,select_all:1});
                if(token!==bulkSeq||!list.isConnected||showPicked.checked||JSON.stringify(currentQuery())!==scope)return;
                state.selectAll(r);
                draw();
            }catch(error){if(token===bulkSeq&&list.isConnected)status(error.message,true);}
            finally{if(token===bulkSeq){bulkPending=false;updateCount();}}
        }
        let timer;search.addEventListener("input",()=>{cancelBulk();showPicked.checked=false;page=1;seq++;visible=[];controls();clearTimeout(timer);timer=setTimeout(draw,200);});
        showPicked.addEventListener("change",()=>{cancelBulk();page=1;draw();});
        pageButton=button("Chọn trang này",()=>{cancelBulk();try{state.add(visible.filter(row=>!invited.has(row.name)&&row.available!==false).map(row=>row.name));draw();}catch(error){status(error.message,true);}});
        allButton=button("Chọn tất cả kết quả",selectAllResults);
        const commands=el("div",{class:"vpt-actions"},count,pageButton,allButton,
            button("Bỏ chọn tất cả",()=>{cancelBulk();state.clear();draw();}),el("label",{},showPicked," Xem người đã chọn"));
        updateCount();queueMicrotask(draw);
        return {picked,node:el("div",{},search,filter.node,commands,list),ready(){if(bulkPending||drawing&&showPicked.checked)throw new Error("Vui lòng chờ tải danh sách khách mời.");state.ready();}};
    }

    async function chooseGuests(conf, refresh, opener) {
        if(conf.roster_compact!==true||!Array.isArray(conf.invited_user_ids))throw new Error("Chưa tải được danh sách khách mời.");
        const invited = new Set(conf.invited_user_ids);
        const picker = guestPicker(invited);
        modalFrom(opener, "Bổ sung khách mời", picker.node, async () => {
            picker.ready();const { picked } = picker;
            if (!picked.size) throw new Error("Chọn ít nhất một khách mời.");
            await api("add_guests", { conference: conf.name, guests: [...picked] }, true);
            await refresh();
            status("Đã thêm khách mời.");
        });
    }

    function copyTracking(path) {
        return modalButton("Sao chép link theo dõi", async opener => {
            const url = new URL(path, location.origin).href;
            if (navigator.clipboard) {
                try {
                    await navigator.clipboard.writeText(url);
                    status("Đã sao chép đường dẫn theo dõi.");
                    return;
                } catch { /* Show the URL for manual copying. */ }
            }
            modalFrom(opener, "Đường dẫn theo dõi", el("input", { readonly: true, value: url, "aria-label": "Đường dẫn theo dõi" }));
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
        const conf = await api("detail", { name, compact:1 });
        if(conf.roster_compact!==true)throw new Error("Dữ liệu hội nghị không hợp lệ.");
        const deliveryStates=Array.isArray(conf.delivery_states)?conf.delivery_states:[];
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
        const requestNote = (title, action, opener) => modalFrom(opener, title, field(["note", "Lý do", "textarea", true]),
            form => transition(action, values(form).note), title);
        const send = async (mode, title, opener) => {
            if (mode === "selected" && !selected.size) throw new Error("Chọn ít nhất một khách mời.");
            const expected_count = {
                selected: selected.size, pending: counts.incomplete,
                all: conf.send_counts?.all,
                new: conf.send_counts?.new,
                tracking: mode === "tracking" ? await api("tracking_count") : 0,
            }[mode];
            if (!Number.isInteger(expected_count)||expected_count<=0) throw new Error("Không có người nhận trong phạm vi này.");
            modalFrom(opener, title, el("p", {}, "Số người nhận · " + expected_count), async () => {
                const results = mode === "tracking"
                    ? await api("send_tracking", { conference: name, expected_count }, true)
                    : await api("send", { conference: name, mode, invitations: [...selected], expected_count }, true);
                await refresh();
                status(Object.entries(results).filter(([, quantity]) => quantity)
                    .map(([label, quantity]) => display(label) + " · " + quantity).join(" · "),false,"info");
            }, "Xác nhận gửi");
        };
        const sendButton = (mode, label) => modalButton(label, opener => send(mode, label, opener));
        const commands = el("div", { class: "vpt-actions" },
            el("a", {class:"vpt-link-button",href:"/com-hoi-nghi"}, "← Quay lại"),
            menu("Điều hướng",
                el("a", { href: "/com-hoi-nghi?view=service" }, "Tổng hợp phục vụ")),
            canEditStructure && draft ? modalButton("Sửa phiên cơm", opener => conferenceForm(conf, opener)) : null,
            office && draft ? button("Mở đăng ký", () => transition("open"), { class: "vpt-primary" }) : null,
            canEditStructure && canInvite ? menu("Quản lý khách mời", modalButton("Thêm khách mời", opener => chooseGuests(conf, refresh, opener)),
                upload("invite", refresh, name), excel("Mẫu danh sách mời", "invite_template")) : null,
            office && conf.can_notify ? menu("Gửi thông báo",
                sending ? sendButton("all", "Gửi thông báo đăng ký") : null,
                sending ? sendButton("selected", "Gửi cho khách đã chọn") : null,
                sending ? sendButton("new", "Gửi cho khách mới") : null,
                sending ? sendButton("pending", "Nhắc khách chưa phản hồi") : null,
                sendButton("tracking", "Gửi đường dẫn theo dõi")) : null,
            office && (sending || expired) ? modalButton("Chốt danh sách", opener => {
                const warning = counts.incomplete
                    ? "Còn " + counts.incomplete + " khách chưa phản hồi đủ các bữa."
                    : "Xác nhận chốt danh sách và khóa phản hồi của khách mời.";
                modalFrom(opener, "Chốt danh sách", [el("p", {}, warning), summary([
                    ["Khách mời", counts.invited], ["Đã phản hồi", counts.invited - counts.pending],
                    ["Chưa phản hồi", counts.pending], ["Tham gia", counts.yes],
                ]), table(["Bữa ăn", "Địa điểm", "Số suất"], conf.summary.meals.map(
                    row => [mealLabel(row), row.venue, row.quantity]))], () => transition("close", "", true), "Xác nhận chốt");
            }, { class: "vpt-primary" }) : null,
            menu("Trạng thái hội nghị", !conf.linked_event_meal && canReopenConference(conf, office) ? modalButton("Mở lại", opener => modalFrom(opener, "Mở lại hội nghị", [
                field(["note", "Lý do", "textarea", true]),
                field(["deadline", "Hạn xác nhận mới", "datetime-local"], conf.deadline),
            ], form => {
                const data = values(form);
                return transition("reopen", data.note, false, data.deadline);
            }, "Mở lại")) : null,
            canCompleteConference(conf, office) ? button("Hoàn thành", () => transition("complete")) : null,
            office && canInvite ? modalButton("Hủy hội nghị", opener => requestNote("Hủy hội nghị", "cancel", opener)) : null),
            menu("Báo cáo và chia sẻ", excel("Xuất báo cáo hội nghị", "conference", name), copyTracking(conf.tracking_url)));
        const tally = summary([
            ["Khách mời", counts.invited], ["Tham gia", counts.yes], ["Không tham gia", counts.no],
            ["Đã phản hồi", counts.invited - counts.pending], ["Chưa phản hồi", counts.pending],
            ["Tỷ lệ phản hồi", conf.summary.response_rate + "%"],
        ]);
        const search = el("input", { placeholder: "Tìm khách mời", "aria-label": "Tìm khách mời" });
        const response = select("", [["all","Mọi phản hồi"],["yes","Tham gia"],["no","Không tham gia"],["pending","Chưa phản hồi"],["partial","Phản hồi một phần"]]);
        response.setAttribute("aria-label", "Lọc theo phản hồi");
        const meal = select("", [["", "Tất cả bữa"], ...conf.meals.map(row => [row.name, mealLabel(row)])]);
        meal.setAttribute("aria-label", "Lọc theo bữa đã đăng ký");
        const delivery = select("", [["", "Mọi trạng thái thông báo"], ...deliveryStates.map(value => [value, display(value)])]);
        delivery.setAttribute("aria-label", "Trạng thái thông báo");
        const selectedCount = el("p", { "aria-live": "polite" });
        const updateCount = () => { selectedCount.textContent = "Đã chọn " + selected.size + " khách"; };
        updateCount();
        const invites = el("div");
        let invitePage=1,inviteSize=25,inviteSeq=0,inviteTimer;
        const org=Org.filter({getOptions:orgOptions,onChange:()=>{invitePage=1;draw();}});
        async function draw() {
            const token=++inviteSeq;invites.setAttribute("aria-busy","true");invites.replaceChildren(el("p",{},"Đang tải danh sách."));
            try{
            const result=await api("invited_people",{conference:name,page:invitePage,page_size:inviteSize,search:search.value.trim(),response:response.value,meal_id:meal.value,delivery:office?delivery.value:"",...org.params()});
            if(token!==inviteSeq||!invites.isConnected)return;
            invitePage=result.page;
            invites.replaceChildren(table(
                [...(office && sending ? ["Chọn"] : []), "Khách mời", "Phản hồi", "Bữa đã chọn", "Thông báo", "Cập nhật", ""], result.items.map(row => {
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
                        el("small", {}, orgMeta(row)),recordedName(row)),
                    responseLabel(row, conf.meals), `${registered.length}/${conf.meals.length}`,
                    display(row.delivery), datetime(row.responded_on),
                    menu("Thao tác",
                        modalButton("Xem chi tiết", opener => modalFrom(opener, personName(row), [
                            recordedName(row),el("p", {}, conf.conference_name), el("p", {}, responseLabel(row, conf.meals)),
                            el("ul", {}, conf.meals.map(item => el("li", {}, mealLabel(item), " · ", item.venue, " · ",
                                row.answers[item.name]==="yes"?"Đăng ký cơm":row.answers[item.name]==="no"?"Không đăng ký":"Chưa phản hồi"))),
                            row.responded_on?el("p",{},"Thời điểm phản hồi gần nhất · "+datetime(row.responded_on)):null,
                            ["Zalo OA","Khách tự xác nhận","Điện thoại","Văn bản","Trực tiếp","Khác"].includes(row.response_source)?el("p",{},"Nguồn phản hồi · "+row.response_source):null,
                            office && row.response_note ? el("p", {}, row.response_note) : null,
                        ])),
                        office ? modalButton("Xem trước thông báo", async opener => modalFrom(opener, "Nội dung thông báo",
                            el("p", { class: "vpt-message" }, await api("preview", { conference: name, invitation: row.name })))) : null,
                        responseCommand ? modalButton(responseCommand, opener => modalFrom(opener, responseCommand,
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
                        canEditStructure && canInvite && row.delivery === "Chưa gửi" && !row.responded_on ? modalButton("Xóa khỏi danh sách mời", opener => modalFrom(opener, "Xóa khỏi danh sách mời", el("p", {}, personName(row)), async () => {
                            await api("remove_guest", { conference: name, invitation: row.name }, true);
                            await refresh();
                            status("Đã xóa khỏi danh sách mời.");
                        }, "Xác nhận xóa")) : null)];
            })));
            if(window.VPTUTQUI?.pager)invites.append(window.VPTUTQUI.pager(result,n=>{invitePage=n;draw()},n=>{inviteSize=n;invitePage=1;draw()},"khách mời"));
            }catch(error){if(token===inviteSeq&&invites.isConnected)invites.replaceChildren(el("p",{},error.message),button("Thử lại",draw));}
            finally{if(token===inviteSeq)invites.removeAttribute("aria-busy");}
        }
        search.addEventListener("input",()=>{invitePage=1;inviteSeq++;clearTimeout(inviteTimer);inviteTimer=setTimeout(draw,200);});
        for(const control of [response,meal,delivery])control.addEventListener("change",()=>{invitePage=1;draw();});
        queueMicrotask(draw);
        const messages = conf.events.filter(event => event.details.transport === "mock" || (["zalo","zalo-v2-government-reply","zalo-v2-government-active-events"].includes(event.details.transport) && event.details.notification));
        const history = conf.events.filter(event => !event.details.transport);
        const serviceMeals = conf.closure.summary && (closed || conf.status === "Hoàn thành")
            ? conf.closure.summary.meals : conf.summary.meals;
        replaceConferenceSections(content, el("h2", {}, "Quản lý đăng ký"), commands, tally,
        table(["Ngày ăn", "Bữa ăn", "Địa điểm", closed || conf.status === "Hoàn thành" ? "Số suất đã chốt" : "Số suất dự kiến",
            "Tiến độ phục vụ"], serviceMeals.map(row => [
            date(row.meal_date), row.meal_period, row.venue, row.quantity,
            closed || conf.status === "Hoàn thành" ? conf.service[row.name]?.status || "Chờ phục vụ" : "—",
        ])),
        canReadOffice && serviceMeals.some(row=>row.name) ? el("section",{class:"vpt-report-export","aria-label":"Xuất báo cáo"},el("h3",{},"Xuất báo cáo"),serviceMeals.filter(row=>row.name).map(row=>el("div",{class:"vpt-report-export-row"},el("strong",{},mealLabel(row)),el("div",{class:"vpt-actions"},excel("Xuất tổng hợp","official_summary",name,{meal_id:row.name}),excel("Xuất chi tiết","official_detail",name,{meal_id:row.name}))))) : null,
        el("h2", {}, "Khách mời"), el("div", { class: "vpt-filters" }, search, response, meal, office ? delivery : null),org.node,
        office && sending ? selectedCount : null, invites,
        canReadOffice ? el("div", { class: "vpt-actions" },
            modalButton("Lịch sử gửi thông báo", opener => modalFrom(opener, "Lịch sử gửi thông báo", conf.has_linked_notice_history===true?linkedNotificationHistory(name):notificationHistory(messages))),
            modalButton("Lịch sử phản hồi", opener => modalFrom(opener, "Lịch sử phản hồi", administrationHistory(history.filter(v=>v.action==="Ghi nhận phản hồi"),conf.meals))),
            modalButton("Lịch sử hội nghị", opener => modalFrom(opener, "Lịch sử hội nghị", administrationHistory(history, conf.meals)))) : null);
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
                        row.conference_status === "Đã chốt" && row.can_update_service !== false ? modalButton("Cập nhật", opener => modalFrom(opener, "Cập nhật phục vụ", [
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
                        Object.keys(row.conferences).length ? modalButton("Xem hội nghị", opener => modalFrom(opener, "Hội nghị trong báo cáo",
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
            modalButton("Lịch sử đăng ký", opener => modalFrom(opener, "Lịch sử đăng ký", historyEntries(data.history, data.meals))));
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
        const decline = modalButton("Tôi không tham gia", opener => modalFrom(opener, "Xác nhận không tham gia",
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
            }, { "data-view": "personal" }), button(data.office ? "Quản lý cơm hội nghị" : "Theo dõi cơm hội nghị", () => {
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
        if(view==="agency"&&content.dataset.office==="1"&&content.dataset.catalogLink==="1"){location.replace("/danh-muc-dung-chung");return;}
        void (async () => {
            await open(location.hash.slice(1) || view || "conferences");
            if (view === "create" && content.dataset.office === "1") {
                try { conferenceCreateChoice(); }
                catch (error) { status(error.message, true); }
            }
        })();
    }
})();
