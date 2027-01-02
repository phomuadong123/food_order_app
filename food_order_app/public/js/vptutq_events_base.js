/* Fixed same-origin production event website transport and UI primitives. */
(function () {
    "use strict";
    const app = document.getElementById("vpt-event-app");
    if (!app) return;
    const content = document.getElementById("vpt-event-content");
    const live = document.getElementById("vpt-event-status");
    const dialog = document.getElementById("vpt-event-dialog");
    const page = app.dataset.page;
    const admin = app.dataset.admin === "1";
    const kitchen = app.dataset.kitchen === "1";
    let dashboardCSRF = app.dataset.dashboardCsrf;
    let frappeCSRF = app.dataset.frappeCsrf;
    delete app.dataset.dashboardCsrf;
    delete app.dataset.frappeCsrf;
    let concealed = false;
    let generation = 0;
    let dirty = false;
    let inFlight = 0;
    let mutationInFlight = 0;
    let dialogBusy = false;
    let modalDirty = null;
    let dialogReturn = null;
    const gets = new Set(["org_options","org_template","org_manage_list","org_manage_export","directory", "follower_sync_history", "groups", "group_members", "group_selection",
        "list_events", "event_detail", "event_edit_data", "event_guests", "event_notices", "event_audit",
        "download_invitation", "meal_agencies", "event_meal_candidates", "meal_notice_candidates", "event_meals", "event_meal_notices", "event_notice_logs", "event_meal_notice_logs", "event_inbound_logs", "report", "personal_history", "meal_guests", "filter_options"]);
    const posts = new Set(["org_preview_import","org_apply_import","org_save_item","org_set_item_state","save_guest_profile", "sync_followers", "save_group", "archive_group", "selection_people",
        "create_event", "update_event", "update_basic", "respond", "create_meals", "update_meal_basic", "schedule_meal_notices", "retry_notice", "export_report"]);
    const mutations = new Set(["org_apply_import","org_save_item","org_set_item_state","save_guest_profile","sync_followers","save_group","archive_group","create_event","update_event","update_basic","respond","create_meals","update_meal_basic","schedule_meal_notices","retry_notice"]);
    const reportMethods = new Set(["report", "export_report", "personal_history", "meal_guests", "filter_options"]);
    const own = Object.prototype.hasOwnProperty;
    class RequestError extends Error {
        constructor(message, definitive = false, status = 0) {
            super(message);
            this.definitive = definitive;
            this.status = status;
        }
    }
    function text(value) { return value === null || value === undefined ? "—" : String(value); }
    function el(tag, attrs, ...children) {
        const node = document.createElement(tag);
        for (const [k, v] of Object.entries(attrs || {})) {
            if (v === false || v === undefined || v === null) continue;
            if (k === "class") node.className = v;
            else if (k === "value") node.value = v;
            else if (k === "checked" || k === "disabled" || k === "required" || k === "readonly") {
                if (v) node.setAttribute(k, "");
            } else if (k.startsWith("on") && typeof v === "function") node.addEventListener(k.slice(2), v);
            else node.setAttribute(k, text(v));
        }
        function append(v) {
            if (v === null || v === undefined || v === false) return;
            if (Array.isArray(v)) v.forEach(append);
            else node.append(v instanceof Node ? v : document.createTextNode(text(v)));
        }
        children.forEach(append);
        return node;
    }
    function clear(node) { node.replaceChildren(); }
    function cookie() {
        const parts = document.cookie.split(";").map(v => v.trim()).filter(v => v.startsWith("lunch_dashboard_csrf="));
        if (parts.length !== 1) return "";
        try { return decodeURIComponent(parts[0].slice("lunch_dashboard_csrf=".length)); }
        catch (_) { return ""; }
    }
    function conceal() {
        if (concealed) return;
        concealed = true;
        generation += 1;
        dashboardCSRF = frappeCSRF = "";
        dirty = false;
        if (dialog.open) dialog.close();
        window.VPTUTQUI?.clear();
        clear(content);
        app.hidden = true;
        location.replace("/trang-chu");
    }
    function current() {
        if (concealed || !dashboardCSRF || cookie() !== dashboardCSRF) {
            conceal();
            throw new RequestError("Phiên đăng nhập đã thay đổi.");
        }
    }
    const safeMessages = new Set([
        "Danh mục đã thay đổi. Vui lòng tải lại.", "Mã danh mục đã tồn tại.", "Tên danh mục đã tồn tại trong cùng phạm vi.", "Cần ngừng sử dụng đơn vị hoặc phòng ban trực thuộc trước.", "Cơ quan hoặc đơn vị cha không hợp lệ hoặc đã ngừng sử dụng.", "Không được thay đổi mã, loại hoặc cấp cha của danh mục đã tạo.", "Thông tin danh mục không hợp lệ.", "Danh mục quá lớn. Vui lòng lọc trước khi xuất Excel.", "Vui lòng cập nhật tại Danh mục dùng chung.",
        "Thông tin bắt buộc hoặc vượt độ dài.", "Thời gian kết thúc phải sau thời gian bắt đầu.",
        "Chọn thêm đối tượng.", "Một hoặc nhiều khách mời không còn trong danh sách OA. Vui lòng cập nhật lựa chọn.",
        "Nhóm đã thay đổi. Vui lòng tải lại.", "Sự kiện đã thay đổi. Vui lòng tải lại.", "Bữa cơm đã thay đổi. Vui lòng tải lại.",
        "Dữ liệu báo cáo không hợp lệ, cần đối soát.", "Thời gian báo cáo cần được đối soát.", "Báo cáo vượt giới hạn nhóm khách mời. Vui lòng đối soát.",
        "Đã hết hạn phản hồi hoặc chưa có hạn phản hồi.", "Tệp giấy mời vượt giới hạn hoặc không có nội dung.",
        "Tệp giấy mời gửi Zalo OA phải đúng định dạng PDF, DOC, DOCX hoặc CSV, tối đa 5 MB. Tệp PowerPoint (PPTX) cần xuất PDF rồi chọn lại.", "Tệp giấy mời hiện có không thể đối soát. Vui lòng chọn lại tệp PDF, DOC, DOCX hoặc CSV đúng định dạng, tối đa 5 MB.",
        "Danh sách lựa chọn nằm ngoài phạm vi cho phép.", "Tên tệp giấy mời không hợp lệ.",
        "Mã yêu cầu đã được dùng cho nội dung khác.", "Thông tin yêu cầu không hợp lệ.",
        "Bạn không có quyền thực hiện thao tác này.", "Không có tệp giấy mời.", "Hạn phản hồi phải được thiết lập.", "Cần nhập hạn phản hồi tham dự, không tự đặt hạn theo giờ bắt đầu.", "Cần nhập hạn phản hồi tham dự.", "Lựa chọn tệp giấy mời không hợp lệ.", "Sự kiện đã diễn ra. Chỉ được sửa thông tin cơ bản.", "Khách đã được mời dùng cơm. Cần đối soát danh sách bữa trước khi rút giấy mời.", "Lịch sử danh sách khách mời vượt giới hạn xử lý.", "Dữ liệu thông báo cần được đối soát.", "Đang xử lý thông báo. Vui lòng thử lại sau khi đối soát.", "Giấy mời đã có phản hồi hoặc lịch sử gửi. Cần đối soát trước khi mời lại.", "Cần đính kèm tệp giấy mời cho lịch gửi giấy mời đã chọn.", "Cần đính kèm tệp giấy mời khi cấu hình gửi giấy mời.", "Chỉ gửi lại có chủ đích thông báo đã bị từ chối gửi.", "Cần đối soát thông báo chưa rõ kết quả.", "Kiểm tra thời gian bữa ăn và hạn đăng ký.", "Mốc thông báo phải trước hoặc tại lúc bắt đầu bữa ăn.", "Mã yêu cầu đã được dùng cho danh sách bữa khác.", "Có khách mời không còn đủ điều kiện nhận đăng ký cơm.", "Sự kiện đã kết thúc. Chỉ được cập nhật thông tin được phép.", "Báo cáo vượt giới hạn xuất tệp. Vui lòng thu hẹp bộ lọc.", "Ngày kết thúc phải từ ngày bắt đầu trở đi."
    ]);
    function safeError(value) {
        try {
            const rows = JSON.parse(value._server_messages || "[]");
            for (const item of rows) {
                const row = typeof item === "string" ? JSON.parse(item) : item;
                if (row && safeMessages.has(row.message)) return row.message;
            }
        } catch (_) { /* Keep arbitrary exception and technical details private. */ }
        return "";
    }
    function url(method) {
        const org={org_options:"options",org_template:"template",org_preview_import:"preview_import",org_apply_import:"apply_import",org_manage_list:"manage_list",org_manage_export:"manage_export",org_save_item:"save_item",org_set_item_state:"set_item_state"};
        if(Object.hasOwn(org,method))return "/api/method/food_order_app.organization_catalog."+org[method];
        return "/api/method/food_order_app.vptutq_events." + (method==="event_inbound_logs"?"inbound_polling.":reportMethods.has(method)?"reporting.":"api.") + method;
    }
    async function call(method, args = {}, options = {}) {
        current();
        const write = options.write === true;
        if ((write ? posts : gets).has(method) === false) throw new RequestError("Chức năng không hợp lệ.", true);
        if (!args || typeof args !== "object" || Array.isArray(args)) throw new RequestError("Thông tin không hợp lệ.", true);
        const headers = {"Accept": options.download ? "*/*" : "application/json"};
        if (frappeCSRF) headers["X-Frappe-CSRF-Token"] = frappeCSRF;
        const request = {method:write ? "POST" : "GET", credentials:"same-origin", cache:"no-store", referrerPolicy:"no-referrer", redirect:"error", headers};
        let path = url(method);
        if (write) {
            const body = options.file ? new FormData() : new URLSearchParams();
            const orgImport=["org_preview_import","org_apply_import"].includes(method);
            if(!orgImport)body.set("payload", JSON.stringify(args));
            else if(method==="org_apply_import")body.set("preview_digest",String(args.preview_digest||""));
            body.set("dashboard_csrf", dashboardCSRF);
            if (frappeCSRF) body.set("csrf_token", frappeCSRF);
            if (options.file) {
                if (![ "create_event","update_event","org_preview_import","org_apply_import" ].includes(method) || !(options.file instanceof File)) throw new RequestError("Tệp không hợp lệ.", true);
                body.set(orgImport?"file":"invitation", options.file);
            }
            if(orgImport&&!options.file)throw new RequestError("Vui lòng chọn tệp Excel.",true);
            request.body = body;
        } else {
            const query = new URLSearchParams();
            Object.entries(args).forEach(([k,v]) => { if(v !== undefined && v !== null && v !== "") query.set(k,String(v)); });
            if ([...query].length) path += "?" + query.toString();
        }
        inFlight += 1;
        if(write&&mutations.has(method)) mutationInFlight+=1;
        try {
            let response;
            try { response = await fetch(path, request); } catch (_) { throw new RequestError("Không thể xác nhận kết quả. Vui lòng kiểm tra kết nối rồi thử lại.", false); }
            current();
            if (options.download) {
                if (!response.ok || /application\/json/i.test(response.headers.get("content-type") || "")) {
                    throw new RequestError("Không thể tải tệp trong phạm vi quyền hiện tại.", response.status >= 400 && response.status < 500, response.status);
                }
                const blob = await response.blob();
                current();
                if (!blob.size) throw new RequestError("Tệp không có nội dung.", true);
                return blob;
            }
            let result;
            try { result = await response.json(); } catch (_) { throw new RequestError("Không thể xác nhận kết quả từ hệ thống.", false); }
            current();
            if (!response.ok || !result || !own.call(result,"message")) {
                const known = result ? safeError(result) : "";
                const definite = response.status >= 400 && response.status < 500 && Boolean(known);
                throw new RequestError(known || (response.status === 403 ? "Bạn không có quyền thực hiện thao tác này." : "Không thể tải hoặc ghi nhận thông tin. Vui lòng thử lại."), definite, response.status);
            }
            window.VPTUTQTimeline?.observe(response);
            return result.message;
        } finally { inFlight -= 1; if(write&&mutations.has(method)) mutationInFlight-=1; }
    }
    function status(message, error = false, tone = "success") {
        if (concealed) return;
        const feedback=Boolean(window.VPTUTQUI&&message&&(error||!/^Đang /.test(message)));
        live.textContent = feedback ? "" : message || "";
        live.dataset.error = error ? "1" : "0";
        if(feedback)window.VPTUTQUI.toast(message,error?"error":tone);
    }
    function localStatus(node,message,error=false,tone="success") {
        const feedback=Boolean(window.VPTUTQUI&&message&&(error||!/^Đang /.test(message)));
        // Persistent inline correction belongs to a form/dialog; completed
        // actions are always transient feedback, including after re-render.
        node.textContent = feedback&&(!error||!node.closest("form,dialog")) ? "" : message || "";
        node.className = "ev-status";
        node.dataset.error = error ? "1" : "0";
        if(feedback&&error)node.setAttribute("aria-live","off");else node.setAttribute("aria-live","polite");
        if(feedback)window.VPTUTQUI.toast(message,error?"error":tone);
    }
    function start() {
        current();
        generation += 1;
        status("");
        return generation;
    }
    function alive(token) { return !concealed && token === generation; }
    function setDirty(value) { dirty = Boolean(value); }
    function allowLeave() {
        if (mutationInFlight > 0 || dialogBusy) { status("Vui lòng chờ yêu cầu đang xử lý.", true); return false; }
        if(dirty){if(!window.confirm("Bạn có thay đổi chưa lưu. Rời màn hình này?"))return false;dirty=false;}return true;
    }
    function show(node, focus = true) {
        if (concealed) return;
        clear(content);
        content.append(node);
        if (focus) content.focus({preventScroll:true});
    }
    function button(label, action, primary = false, attrs = {}) {
        return el("button", {type:"button", class:primary ? "vpt-primary" : "", onclick:action, ...attrs}, label);
    }
    function actions(...children) { return el("div", {class:"ev-actions"}, children); }
    function link(label,path) {
        // All actual destinations are fixed by the caller and validated as local.
        if (!/^\/[a-z0-9-]+(?:\?[a-zA-Z0-9_=&%.-]+)?$/.test(path)) throw new RequestError("Đường dẫn không hợp lệ.", true);
        return el("a", {href:path, class:"vpt-link-button"},label);
    }
    function historyMealTarget(row){
        if(!row||!row.conference_id||!row.conference_status||
            ["Bản nháp","Draft"].includes(row.conference_status)||row.can_open===false)return null;
        return row.event_id?"event_meal":"history_conference";
    }
    function historyEventOpen(row){
        return Boolean(row&&row.event_id&&row.can_open===true&&row.withdrawn===false);
    }
    function enterConference(conferenceId,target="event_meal") {
        current();
        if(!["event_meal","history_conference"].includes(target))return;
        if (!allowLeave() || typeof conferenceId !== "string" || !conferenceId || conferenceId.length > 140 || /[\x00-\x1f\x7f]/.test(conferenceId) || !frappeCSRF) return;
        // Server dashboard.enter validates link, actual manager/guest capability
        // and issues the native child session. Same tab, no client role claim.
        const form=el("form",{method:"POST",action:"/api/method/food_order_app.dashboard.enter"});
        for(const [name,value] of Object.entries({target,conference_id:conferenceId,dashboard_csrf:dashboardCSRF,csrf_token:frappeCSRF}))
            form.append(el("input",{type:"hidden",name,value}));
        document.body.append(form);form.submit();
    }
    function title(heading, sub = "", ...buttons) {
        return el("div",{class:"ev-title"},el("div",{},el("h1",{},heading),sub?el("p",{class:"ev-subtle"},sub):null),actions(buttons));
    }
    function card(heading,...children) {
        return el("section",{class:"ev-card"},heading?el("h2",{},heading):null,children);
    }
    function field(label,input,hint = "") {
        return el("label",{class:"ev-field"},el("span",{},label),input,hint?el("small",{},hint):null);
    }
    function input(name,value="",opts = {}) { return el("input",{name,value,type:"text",...opts}); }
    function select(name,options,value) {
        const n=el("select",{name},options.map(([k,label])=>el("option",{value:k},label)));
        n.value=value;
        return n;
    }
    function check(label,checked,action,disabled=false,hint="") {
        const n=el("input",{type:"checkbox",checked,disabled,onchange:action});
        return el("label",{class:"ev-person"},n,el("span",{},label,hint?el("small",{},hint):null));
    }
    function badge(label,tone="") { return el("span",{class:"ev-badge","data-tone":tone},label||"—"); }
    function info(message) { return el("p",{class:"ev-note"},message); }
    function empty(message="Không có dữ liệu phù hợp.") { return el("p",{class:"ev-empty"},message); }
    function table(label,headers,rows) {
        if (!rows.length) return empty();
        return el("div",{class:"ev-table",tabindex:0,role:"region","aria-label":label},
            el("table",{},el("thead",{},el("tr",{},headers.map(h=>el("th",{scope:"col"},h)))),
                el("tbody",{},rows.map(row=>el("tr",{},row.map(c=>el("td",{},c)))))));
    }
    function pager(result, onPage, onSize) {
        if(window.VPTUTQUI)return window.VPTUTQUI.pager(result,onPage,onSize);
        return el("div",{class:"ev-page"},el("span",{},"Trang "+text(result.page)),
            actions(button("Trước",()=>onPage(Number(result.page)-1),false,{disabled:Number(result.page)<=1}),
                button("Sau",()=>onPage(Number(result.page)+1),false,{disabled:!result.has_next})));
    }
    function metrics(entries) {
        return el("div",{class:"ev-grid"},entries.map(([label,value])=>el("div",{class:"ev-metric"},el("strong",{},text(value)),el("span",{},label))));
    }
    function deflist(entries) {
        return el("dl",{class:"ev-def ev-grid"},entries.map(([k,v])=>el("div",{},el("dt",{},k),el("dd",{},text(v)||"—"))));
    }
    function tabs(items, currentKey, onChange) {
        return el("div",{class:"ev-choose",role:"tablist","aria-label":"Nội dung"},items.map(([k,t])=>button(t,()=>onChange(k),false,{class:"ev-tab",role:"tab","aria-selected":String(k===currentKey)})));
    }
    function date(value) {
        if (!value) return "—";
        const m=String(value).match(/^(\d{4})-(\d{2})-(\d{2})(?:[T ](\d{2}):(\d{2})(?::\d{2}(?:\.\d+)?)?)?$/);
        if(!m) return "—";
        return m[3]+"/"+m[2]+"/"+m[1]+(m[4]?" "+m[4]+":"+m[5]:"");
    }
    const responseNames = {Pending:"Chưa phản hồi",Attend:"Tham dự",Absent:"Không tham dự",Substitute:"Dự thay"};
    function pcResponseCommands(event){
        if(event?.can_respond!==true||typeof event.event_code!=="string"||!/^SK-[A-F0-9]{16}$/.test(event.event_code))return [];
        const code=event.event_code;
        return [code+" THAMDU",code+" VANG",code+" DUTHAY <Họ tên> | <Đơn vị>"];
    }
    function responseBadge(v) { return badge(responseNames[v] || "Chưa xác định",v==="Attend"?"ok":v==="Pending"?"pending":""); }
    const lifecycle = {Upcoming:"Chưa diễn ra",Ongoing:"Đang diễn ra",Ended:"Đã kết thúc",Scheduled:"Sắp diễn ra",
        "Sắp diễn ra":"Sắp diễn ra","Đang diễn ra":"Đang diễn ra","Đã kết thúc":"Đã kết thúc"};
    function eventState(v, start, end, prominent=false) {
        return window.VPTUTQTimeline?.create({state:v,start,end,prominent}) ||
            badge(lifecycle[v] || "Chưa xác định", ["Ongoing","Đang diễn ra"].includes(v)?"ongoing":["Scheduled","Sắp diễn ra"].includes(v)?"soon":["Upcoming","Chưa diễn ra"].includes(v)?"pending":"");
    }
    function modal(heading,body,footer,options={}) {
        current();
        if (dialogBusy) return;
        if (!dialog.open) dialogReturn = document.activeElement;
        modalDirty=typeof options.dirty==="function"?options.dirty:null;
        clear(dialog);
        const titleNode=el("h2",{id:"vpt-event-dialog-title",tabindex:"-1"},heading);
        const head=el("div",{class:"ev-dialog-head"},titleNode,
            button("×",()=>closeModal(),false,{class:"vpt-dismiss","aria-label":"Đóng hộp thoại"}));
        const errors=el("p",{role:"status","aria-live":"polite"});
        const onlyClose=!footer||(footer.tagName==="BUTTON"&&footer.textContent==="Đóng");
        const foot=el("div",{class:"ev-dialog-footer"},onlyClose?null:footer);
        dialog.append(head,el("div",{class:"ev-dialog-body"},errors,body),foot);
        if (!dialog.open) dialog.showModal();
        titleNode.focus({preventScroll:true});
        return {errors,foot};
    }
    async function guarded(buttonNode, task, errorNode = null) {
        if(buttonNode.disabled || dialogBusy) return;
        buttonNode.disabled=true;
        const useDialog=dialog.open && dialog.contains(buttonNode);
        if(useDialog) dialogBusy=true;
        try { current(); return await task(); }
        catch (e) { if(errorNode)localStatus(errorNode,e.message||"Không thể thực hiện yêu cầu.",true);else status(e.message||"Không thể thực hiện yêu cầu.",true); }
        finally{buttonNode.disabled=false;if(useDialog)dialogBusy=false;}
    }
    function closeModal(force=false) { if(!dialog.open)return;if(force!==true){if(dialogBusy)return;if(modalDirty&&modalDirty()&&!window.confirm("Bỏ các thay đổi chưa lưu?"))return;}dialog.close(); }
    dialog.addEventListener("cancel",e=>{e.preventDefault();closeModal();});
    dialog.addEventListener("close",()=>{dialogBusy=false;modalDirty=null;if(dialogReturn && dialogReturn.isConnected)dialogReturn.focus();});
    function saveBlob(blob,filename) {
        if (!(blob instanceof Blob)) throw new RequestError("Tệp không hợp lệ.",true);
        const safe=String(filename||"tai-lieu").replace(/[\\/\x00-\x1f\x7f]/g,"_").slice(0,140)||"tai-lieu";
        let href=URL.createObjectURL(blob);
        try {const a=el("a",{href,download:safe});document.body.append(a);a.click();a.remove();}
        finally {setTimeout(()=>URL.revokeObjectURL(href),1000);}
    }
    function requireSelectionReady(isBusy){
        if(isBusy())throw new RequestError("Đang đối chiếu danh sách khách mời. Vui lòng chờ hoàn tất.",true);
    }
    function selectionCoordinator(selected,onChanged){
        let prior=JSON.stringify([...selected].sort()),busy=false;
        return Object.freeze({
            changed(){
                const next=JSON.stringify([...selected].sort());
                if(next===prior)return false;
                prior=next;onChanged();return true;
            },
            busy:()=>busy,
            async exclusive(task){
                if(busy)return false;
                busy=true;
                try{await task();return true;}finally{busy=false;}
            }
        });
    }
    async function pageRequest(method,args,token,node,render) {
        node.setAttribute("aria-busy","true");
        try {
            const r=await call(method,args);
            if(!alive(token))return;
            if(!r || !Array.isArray(r.items))throw new RequestError("Dữ liệu trả về không hợp lệ.");
            clear(node); node.append(render(r));return r;
        } catch(e) {if(alive(token)){clear(node);node.append(info(e.message),button("Thử lại",()=>pageRequest(method,args,token,node,render)));}}
        finally{node.removeAttribute("aria-busy");}
    }
    window.addEventListener("pageshow",e=>{if(e.persisted){try{current();location.reload();}catch(_){}}});
    document.addEventListener("visibilitychange",()=>{if(document.visibilityState==="visible")try{current();}catch(_){}});
    window.addEventListener("beforeunload",e=>{if(dirty&&!concealed){e.preventDefault();e.returnValue="";}});
    document.addEventListener("click",e=>{const a=e.target.closest("a");if(a && a.getAttribute("href")?.startsWith("/") && !allowLeave())e.preventDefault();});
    function officialExportButtons(target,node=live){
        if(!admin)return null;
        const args={...target};
        if(args.kind!=="event"&&args.kind!=="meal")return null;
        const make=(variant,label)=>{
            const btn=button(label,()=>guarded(btn,async()=>{
                const blob=await call("export_report",{...args,official_format:variant},{write:true,download:true});
                saveBlob(blob,"vptutq-"+(args.kind==="event"?"su-kien":"com-hoi-nghi")+"-"+(variant==="summary"?"tong-hop":"chi-tiet")+".xlsx");
                localStatus(node,"Đã tải báo cáo Excel theo mẫu.");
            },node),false);
            return btn;
        };
        return actions(make("summary","Xuất tổng hợp"),make("detail","Xuất chi tiết"));
    }
    function officialReportPanel(entries){
        if(!admin||!entries.length)return null;
        return el("section",{class:"vpt-report-export","aria-label":"Xuất báo cáo"},el("h3",{},"Xuất báo cáo"),entries.map(entry=>el("div",{class:"vpt-report-export-row"},entry.label?el("strong",{},entry.label):null,officialExportButtons(entry.target,entry.status||live))));
    }
    window.VPTUTQEvents=Object.freeze({app,content,live,page,admin,kitchen,call,officialExportButtons,officialReportPanel,el,clear,text,status,localStatus,start,alive,show,setDirty,allowLeave,button,actions,link,historyMealTarget,historyEventOpen,enterConference,title,card,field,input,select,check,badge,info,empty,table,pager,metrics,deflist,tabs,date,responseNames,responseBadge,pcResponseCommands,eventState,modal,guarded,closeModal,saveBlob,pageRequest,selectionCoordinator,requireSelectionReady,RequestError,current});
})();
