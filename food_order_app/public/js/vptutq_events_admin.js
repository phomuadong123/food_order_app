/* Production event/directory/group UI. All data and permissions are server-scoped. */
(function () {
    "use strict";
    const U=window.VPTUTQEvents;
    if(!U || !["events","groups","directory"].includes(U.page))return;
    const {el,clear,button,actions,title,card,field,input,select,check,badge,info,empty,table,pager,metrics,deflist,tabs,date,responseBadge,eventState}=U;
    const states=[["all","Tất cả"],["Pending","Chưa phản hồi"],["Attend","Tham dự"],["Absent","Không tham dự"],["Substitute","Dự thay"]];
    const milestones=[["creation","Ngay khi tạo sự kiện"],["before_24h","Trước khi bắt đầu 24 giờ"],["before_1h","Trước khi bắt đầu 01 giờ"],["start","Khi sự kiện bắt đầu"],["end","Khi sự kiện kết thúc và cảm ơn"]];
    const groupNames={Private:"Dùng riêng",Shared:"Dùng chung"};
    const fieldsBasic=[["title","Tên sự kiện"],["summary","Tóm tắt nội dung"],["preparation","Lưu ý chuẩn bị"],["contact","Đầu mối liên hệ"]];
    const identityName=p=>p?.display_name||window.VPTUTQUI?.personName?.(p)||"Chưa có họ tên";
    const actorName=p=>window.VPTUTQUI?.actorName?.(p)||"Không ghi nhận người thực hiện";
    const Org=window.VPTUTQOrgSelector;
    const orgOptions=params=>U.call("org_options",params);
    const orgFilter=onChange=>Org.filter({getOptions:orgOptions,onChange});
    const orgMeta=(p,k)=>Org.metadata(p,k);
    const personMeta=p=>["agency","unit","department","position"].map(k=>orgMeta(p,k)).filter(v=>v!=="—").join(" · ");
    const displayPerson=p=>el("div",{},el("strong",{},identityName(p)),personMeta(p)?el("small",{},personMeta(p)):null,p.recorded_name_if_different?el("small",{},"Tên khi mời: "+p.recorded_name_if_different):null);
    const write=(method,payload,options={})=>U.call(method,payload,{write:true,...options});
    let listState={search:"",owner:U.admin?"all":"invited",page:1,page_size:25};
    let directoryState={search:"",page:1,page_size:25};
    let groupState={search:"",tab:"mine",page:1,page_size:25};
    let navMode={view:"list",event:null};
    const pageSize=25;
    const validPageId=value=>typeof value==="string"&&value.length>0&&value.length<=140&&!/[\x00-\x1f\x7f]/.test(value);
    function errNode(){return el("p",{role:"status","aria-live":"polite"});}
    function personLine(p,selected,onChange,disabled=false){
        return check(identityName(p),selected,onChange,disabled,[personMeta(p),p.pending_link?"Chưa liên kết tài khoản":p.available===false?"Không còn khả dụng":""].filter(Boolean).join(" · "));
    }
    function nav(view,event=null,replace=false){
        if(U.page!=="events"||(!replace&&!U.allowLeave()))return;
        if(["create","meal-select"].includes(view)&&!U.admin)view="list";
        if((view==="detail"||view==="meal-create"||view==="edit")&&!validPageId(event)){view="list";event=null;}
        U.setDirty(false);
        navMode={view,event};
        const q=new URLSearchParams();
        if(["create","meal-select"].includes(view))q.set("view",view);
        if(view==="meal-create"||view==="edit"){q.set("view",view);q.set("event",event);}
        if(view==="detail"&&event)q.set("event",event);
        const path="/su-kien"+(q.toString()?"?"+q.toString():"");
        if(replace)history.replaceState(navMode,"",path);else history.pushState(navMode,"",path);
        showEventRoute();
    }
    function readRoute(){
        const q=new URLSearchParams(location.search);
        if(q.getAll("event").length===1&&validPageId(q.get("event")))return {view:U.kitchen&&q.get("view")==="assigned-meals"?"assigned-meals":U.admin&&["meal-create","edit"].includes(q.get("view"))?q.get("view"):"detail",event:q.get("event")};
        if(U.admin&&q.getAll("view").length===1&&["create","meal-select"].includes(q.get("view")))return {view:q.get("view"),event:null};
        return {view:"list",event:null};
    }
    function showEventRoute(){if(navMode.view==="assigned-meals"&&U.kitchen&&window.VPTUTQEventMeals)window.VPTUTQEventMeals.assigned(navMode.event);else if(navMode.view==="meal-select"&&U.admin)mealEventChooser();else if(navMode.view==="create")createEvent();else if(navMode.view==="edit"&&U.admin)editEvent(navMode.event);else if(navMode.view==="meal-create"&&U.admin&&window.VPTUTQEventMeals)window.VPTUTQEventMeals.create(navMode.event,id=>nav("detail",id,true),()=>nav("detail",navMode.event));else if(navMode.view==="detail")eventDetail(navMode.event);else eventList();}
    function eventList(){
        const token=U.start();
        const area=el("section",{"aria-busy":"true"});
        const s=input("search",listState.search,{placeholder:"Tìm tên, đơn vị hoặc mã sự kiện",maxlength:120});
        const owner=U.admin?select("owner",[["all","Tất cả sự kiện"],["mine","Do tôi tạo"],["others","Quản trị khác"],["invited","Sự kiện tôi được mời"]],listState.owner):null;
        const submit=button("Tìm kiếm",()=>{listState={...listState,search:s.value.trim(),owner:owner?owner.value:"invited",page:1};loadList()},true);
        s.addEventListener("keydown",e=>{if(e.key==="Enter"){e.preventDefault();submit.click()}});
        const filter=card("",el("div",{class:"ev-filter"},field("Tìm kiếm",s),owner?field("Người tạo / danh mục",owner):null,
            actions(submit,button("Xóa lọc",()=>{s.value="";if(owner)owner.value="all";submit.click();}))));
        U.show(el("div",{},title(U.admin?"Quản lý sự kiện":"Giấy mời của tôi","",
            U.admin?button("＋ Tạo sự kiện",()=>nav("create"),true):null,U.admin?U.link("Tra cứu theo người / nhóm","/bao-cao-su-kien"):null),filter,area));
        let seq=0;
        async function loadList(){
            const epoch=++seq;
            area.setAttribute("aria-busy","true");
            U.status("Đang tải danh sách…");
            try{
                const result=await U.call("list_events",listState);
                if(!U.alive(token)||epoch!==seq)return;
                listState.page=result.page;
                const rows=result.items.map(v=>[el("div",{},el("strong",{},v.title),el("small",{},v.event_type+" · "+v.organizer),el("small",{},v.event_code)),
                    el("div",{},date(v.starts_on),el("small",{},"Đến "+date(v.ends_on))),eventState(v.state,v.starts_on,v.ends_on),U.admin?textCreator(v):null,
                    button("Xem chi tiết",()=>nav("detail",v.id))].filter(x=>x!==null));
                clear(area);area.append(table("Danh sách sự kiện",U.admin?["Sự kiện","Thời gian","Trạng thái","Người tạo","Thao tác"]:["Sự kiện","Thời gian","Trạng thái","Thao tác"],rows),
                    pager(result,p=>{listState.page=p;loadList();},n=>{listState.page_size=n;listState.page=1;loadList();}));
                U.status("");
            }catch(e){if(U.alive(token)&&epoch===seq){clear(area);area.append(info(e.message),button("Thử lại",loadList));U.status("",false);}}
            finally{if(epoch===seq)area.removeAttribute("aria-busy")}
        }
        loadList();
    }
    function mealEventChooser(){
        const token=U.start(), area=el("section",{"aria-busy":"true"});
        const search=input("search","",{placeholder:"Tìm tên hoặc đơn vị tổ chức",maxlength:120});
        let state={search:"",owner:"all",meal_eligible:1,page:1,page_size:25},seq=0;
        const run=button("Tìm kiếm",()=>{state={...state,search:search.value.trim(),page:1};load();},true);
        search.addEventListener("keydown",e=>{if(e.key==="Enter"){e.preventDefault();run.click();}});
        U.show(el("div",{},title("Chọn sự kiện để tạo cơm hội nghị","",U.link("Quay lại quản lý cơm hội nghị","/com-hoi-nghi")),
            card("",el("div",{class:"ev-filter"},field("Tìm sự kiện",search),actions(run,button("Xóa lọc",()=>{search.value="";run.click();})))),area));
        async function load(){
            const epoch=++seq;area.setAttribute("aria-busy","true");clear(area);area.append(empty("Đang tải danh sách."));
            try{
                const r=await U.call("list_events",state);
                if(!U.alive(token)||epoch!==seq)return;
                state.page=r.page;clear(area);
                if(!r.items.length)area.append(empty("Không có sự kiện phù hợp để tạo cơm hội nghị."));
                else area.append(table("Sự kiện có thể tạo cơm hội nghị",["Sự kiện","Thời gian","Trạng thái","Thao tác"],r.items.map(v=>[
                    el("div",{},el("strong",{},v.title),el("small",{},v.organizer||"")),
                    el("div",{},date(v.starts_on),el("small",{},"Đến "+date(v.ends_on))),
                    eventState(v.state,v.starts_on,v.ends_on),button("Chọn sự kiện",()=>nav("meal-create",v.id),true)])));
                area.append(pager(r,n=>{state.page=n;load()},n=>{state.page_size=n;state.page=1;load()}));
            }catch(e){if(U.alive(token)&&epoch===seq){clear(area);area.append(info(e.message),button("Thử lại",load));}}
            finally{if(epoch===seq)area.removeAttribute("aria-busy");}
        }
        load();
    }
    function textCreator(v){return el("div",{},v.creator_name||"Không ghi nhận người thực hiện")}
    function directory(){
        const token=U.start(),area=el("section",{}),syncArea=el("section",{"aria-live":"polite"});
        const org=orgFilter(params=>{directoryState={...directoryState,...params,page:1};load();});
        const search=input("search",directoryState.search,{maxlength:120,placeholder:"Họ tên, tên Zalo, chức vụ, đơn vị, phòng ban"});
        const run=button("Tìm kiếm",()=>{directoryState={...directoryState,search:search.value.trim(),page:1};load()},true);
        search.addEventListener("keydown",e=>{if(e.key==="Enter"){e.preventDefault();run.click()}});
        const syncButton=button("Đồng bộ người quan tâm OA",()=>U.guarded(syncButton,async()=>{
            await write("sync_followers",{});U.status("Đã ghi nhận yêu cầu đồng bộ.",false,"info");pollRemaining=12;await loadSync();
        }),true);
        const refresh=button("Làm mới dữ liệu",()=>{pollRemaining=12;load();loadSync();});
        const syncLabels={Queued:"Chờ đồng bộ",Running:"Đang đồng bộ",Completed:"Hoàn tất lượt quét",Partial:"Đã ghi nhận một phần",Held:"Chưa đồng bộ được",Busy:"Đang có lượt đồng bộ khác",Failed:"Đồng bộ chưa hoàn tất"};
        const syncReasons={provider_off:"OA chưa được cấu hình hoặc bật đồng bộ.",provider_configuration_unavailable:"Cấu hình OA chưa khả dụng.",configuration_changed:"Cấu hình OA đã thay đổi.",provider_account_mismatch:"Chưa xác minh đúng tài khoản OA.",rate_limit:"Đạt giới hạn tốc độ của OA. Có thể đồng bộ lại sau.",provider_quota:"Đạt hạn mức OA.",provider_response_unavailable:"Chưa nhận được phản hồi hợp lệ từ OA.",provider_rejected:"OA từ chối truy vấn.",scan_budget:"Đã đạt giới hạn một lượt. Có thể tiếp tục đồng bộ sau.",provider_window_cap:"Danh sách vượt cửa sổ 10.000 của OA, cần đối soát.",unstable_listing:"Danh sách thay đổi trong khi quét. Có thể đồng bộ lại.",timezone_not_vietnam:"Chưa thiết lập múi giờ Việt Nam.",another_sync_running:"Đang có lượt đồng bộ khác.",actor_no_longer_authorized:"Quyền yêu cầu không còn hiệu lực.",account_scope_changed:"Tài khoản OA thay đổi, cần quản trị đối soát."};
        let seq=0,syncSeq=0,pollRemaining=12,pollTimer=null,syncWasActive=false;
        U.show(el("div",{},title("Danh sách khách mời","",
                syncButton,U.link("Nhóm khách mời","/nhom-khach-moi"),button("Danh mục cơ quan / đơn vị",organizationCatalog)),
            card("",el("div",{class:"ev-filter"},field("Tìm khách mời",search),actions(run,button("Xóa lọc",()=>{search.value="";org.reset();directoryState={...directoryState,...org.params()};run.click()}),refresh)),org.node),
            area,syncArea));
        async function loadSync(){
            const n=++syncSeq;
            if(pollTimer!==null){clearTimeout(pollTimer);pollTimer=null;}
            try{
                const history=await U.call("follower_sync_history",{});
                if(!U.alive(token)||n!==syncSeq)return;
                const rows=Array.isArray(history)?history:[];
                const latest=rows[0],active=latest&&["Queued","Running"].includes(latest.status);
                clear(syncArea);
                syncArea.append(card("Lịch sử đồng bộ OA",
                    el("p",{class:"ev-subtle"},"Tự động lúc 02:00 mỗi ngày · Chỉ bổ sung người mới"),
                    latest?el("p",{},badge(syncLabels[latest.status]||"Chưa xác định",latest.status==="Completed"?"ok":""),
                        latest.reason?el("span",{}," · "+(syncReasons[latest.reason]||"Cần kiểm tra lại kết quả.")):null):empty("Chưa có lịch sử đồng bộ."),
                    rows.length?table("Lịch sử đồng bộ",["Thời điểm yêu cầu","Người thực hiện","Trạng thái","Đã kiểm tra","Thêm liên kết","Chờ liên kết"],rows.map(v=>[
                        date(v.requested_at),v.trigger==="Nightly"?"Lịch tự động":actorName(v),syncLabels[v.status]||"—",v.seen_count||0,v.added_count||0,v.pending_count||0])):null));
                if(syncWasActive&&!active)load();
                syncWasActive=Boolean(active);
                if(active&&pollRemaining>0){pollRemaining--;pollTimer=setTimeout(()=>{if(U.alive(token))loadSync();},5000);}
            }catch(e){if(U.alive(token)&&n===syncSeq){clear(syncArea);syncArea.append(info("Chưa tải được lịch sử đồng bộ."));}}
        }
        async function load(){
            const id=++seq;area.setAttribute("aria-busy","true");
            try{
                const r=await U.call("directory",{...directoryState,...org.params()});
                if(!U.alive(token)||id!==seq)return;
                directoryState.page=r.page;
                clear(area);area.append(table("Khách mời OA",["Họ tên / Tên Zalo","Cơ quan","Đơn vị","Phòng ban","Chức vụ","Trạng thái","Thao tác"],
                    r.items.map(p=>[identityName(p),...["agency","unit","department","position"].map(k=>orgMeta(p,k)),badge(p.pending_link?"Chưa liên kết tài khoản":p.available?"Đang quan tâm":"Không còn khả dụng",p.available?"ok":""),
                        button("Cập nhật",()=>editPerson(p,load),false,{disabled:!p.available})])),pager(r,p=>{directoryState.page=p;load()},n=>{directoryState.page_size=n;directoryState.page=1;load()}));
            }catch(e){if(U.alive(token)&&id===seq){clear(area);area.append(info(e.message),button("Thử lại",load));}}
            finally{if(id===seq)area.removeAttribute("aria-busy")}
        }
        load();loadSync();
        if(new URLSearchParams(location.search).get("view")==="organization-catalog"&&U.admin)queueMicrotask(organizationCatalog);
    }
    function organizationCatalog(){
        if(!U.admin)return;
        const types=[["organizer","Cơ quan / đơn vị / phòng ban"],["position","Chức vụ"]];
        const kind=select("catalog_kind",types,"organizer"),search=input("catalog_search","",{maxlength:120,placeholder:"Tìm tên hoặc mã danh mục"}),area=el("div",{});
        let page=1,size=25,seq=0;
        const download=button("Tải tệp Excel mẫu",()=>U.guarded(download,async()=>{
            const blob=await U.call("org_template",{},{download:true});
            U.saveBlob(blob,"VPTUTQ_mau_danh_muc_co_quan_don_vi_phong_ban_chuc_vu.xlsx");
        }),true);
        const importBtn=button("Nhập Excel",organizationImport);
        const run=button("Tìm kiếm",()=>{page=1;load()},true);
        const m=U.modal("Danh mục cơ quan, đơn vị, phòng ban và chức vụ",
            el("div",{},actions(download,importBtn),el("div",{class:"ev-filter"},field("Danh mục",kind),field("Tìm kiếm",search),run),area),button("Đóng",U.closeModal));
        kind.addEventListener("change",()=>{page=1;load()});search.addEventListener("keydown",e=>{if(e.key==="Enter"){e.preventDefault();run.click()}});
        async function load(){
            const token=++seq;area.setAttribute("aria-busy","true");clear(area);area.append(empty("Đang tải danh mục."));
            try{
                const r=await orgOptions({kind:kind.value,search:search.value.trim(),page,page_size:size});
                if(token!==seq||!area.isConnected)return;page=r.page;clear(area);
                const names={Agency:"Cơ quan",Unit:"Đơn vị",Department:"Phòng ban",Position:"Chức vụ"};
                area.append(table("Danh mục đang sử dụng",["Mã danh mục","Tên danh mục","Loại"],r.items.map(row=>[row.code,row.label,names[row.kind]||"—"])),
                    pager(r,n=>{page=n;load()},n=>{page=1;size=n;load()}));
            }catch(e){if(token===seq&&area.isConnected){clear(area);area.append(info(e.message),button("Thử lại",load));}}
            finally{if(token===seq)area.removeAttribute("aria-busy");}
        }
        load();
    }
    function organizationImport(){
        if(!U.admin)return;
        const file=input("catalog_file","",{type:"file",accept:".xlsx",required:true}),result=el("div",{}),labels={New:"Mới",Unchanged:"Không thay đổi",Duplicate:"Trùng khớp",Conflict:"Xung đột",Invalid:"Không hợp lệ"};
        const reasons={ambiguous_existing_code:"Mã hiện có chưa duy nhất",identical_duplicate:"Dòng trùng khớp trong tệp",duplicate_code_conflict:"Mã trùng nhưng nội dung khác",unknown_or_inactive_agency:"Cơ quan chưa tồn tại hoặc ngừng sử dụng",invalid_department_parent:"Đơn vị cha không hợp lệ",already_exists:"Đã có trong danh mục",existing_code_differs:"Mã hiện tại có nội dung khác",existing_name_other_code:"Tên đã tồn tại với mã khác",new:"Thêm mới",formula:"Không dùng công thức Excel"};
        let preview=null,lockedFile=null;
        const check=button("Xem trước kết quả",()=>U.guarded(check,async()=>{
            if(!file.files?.length)throw new U.RequestError("Vui lòng chọn tệp Excel.",true);
            preview=null;lockedFile=file.files[0];clear(result);
            const r=await U.call("org_preview_import",{},{write:true,file:lockedFile});
            if(!Array.isArray(r.rows)||!r.counts||typeof r.valid!=="boolean"||!/^[0-9a-f]{64}$/.test(r.preview_digest))throw new U.RequestError("Chưa nhận được kết quả xem trước hợp lệ.",true);
            if(file.files?.[0]!==lockedFile)return;
            preview=r;let page=1,size=25;
            const tableArea=el("div",{}),status=el("p",{},r.valid?"Danh sách đã được kiểm tra. Chỉ thêm mục mới, không ghi đè hoặc xóa dữ liệu cũ.":"Vui lòng sửa các dòng xung đột hoặc không hợp lệ rồi xem trước lại.");
            function draw(){
                const max=Math.max(1,Math.ceil(r.rows.length/size));page=Math.min(page,max);clear(tableArea);
                tableArea.append(table("Đối chiếu Excel",["Bảng / Dòng","Mã","Tên","Kết quả","Ghi chú"],r.rows.slice((page-1)*size,page*size).map(row=>[
                    [row.sheet,row.row].filter(Boolean).join(" · "),row.code||"—",row.label||"—",badge(labels[row.status]||"Không xác định",row.status==="New"?"ok":""),reasons[row.reason]||"Kiểm tra lại thông tin"
                ])),pager({page,page_size:size,total_records:r.rows.length,total_pages:max,has_next:page<max},n=>{page=n;draw()},n=>{size=n;page=1;draw()}));
            }
            const apply=button("Xác nhận nhập",()=>U.guarded(apply,async()=>{
                if(!preview?.valid||file.files?.[0]!==lockedFile)throw new U.RequestError("Cần xem trước lại tệp Excel.",true);
                const body={preview_digest:preview.preview_digest},exactFile=lockedFile;
                preview=null;clear(result);result.append(info("Đang ghi nhận danh mục đã kiểm tra."));
                try{const applied=await U.call("org_apply_import",body,{write:true,file:exactFile});
                    U.closeModal(true);U.status("Đã nhập "+Number(applied.created||0)+" mục mới.");
                }catch(e){clear(result);result.append(info("Chưa xác nhận kết quả nhập. Vui lòng xem trước lại trước khi thực hiện tiếp."));throw e;}
            },m.errors),true,{disabled:!r.valid});
            result.append(metrics(Object.entries(labels).map(([k,v])=>[v,Number(r.counts[k]||0)])),status,tableArea,actions(apply));draw();
        },m.errors),true);
        file.addEventListener("change",()=>{preview=null;lockedFile=null;clear(result);});
        const m=U.modal("Nhập danh mục từ Excel",el("div",{},info("Tệp gồm bốn bảng: Cơ quan, Đơn vị, Phòng ban, Chức vụ; tối đa 1.000 dòng dữ liệu mỗi tệp (có thể nhập nhiều lần). Dùng mã duy nhất, ví dụ CQ001 / DV001 / PB001, mã chức vụ CV001. Mã cấp cha phải có sẵn hoặc có trong cùng tệp. Xem trước và kiểm tra trước khi xác nhận nhập."),field("Tệp Excel",file),actions(check),result),button("Đóng",U.closeModal));
    }
    function editPerson(p,refresh){
        const realName=input("real_name",p.real_name||"",{maxlength:140,autocomplete:"off"});
        const org=Org.create({initial:Org.fromPerson(p),getOptions:orgOptions});
        const form=el("div",{},el("div",{class:"ev-grid"},field("Họ và tên",realName,"Điền họ tên thực tế. Để trống nếu chưa xác định."),
            field("Tên Zalo",input("zalo_name",p.zalo_name||"",{readonly:true,placeholder:"Chưa có tên Zalo"}))),org.node);
        realName.addEventListener("input",()=>realName.setCustomValidity(""));
        const save=button("Lưu thông tin",()=>U.guarded(save,async()=>{
            if(window.VPTUTQUI?.validRealName?.(realName.value)===false){
                const message="Nhập họ tên thực tế, không dùng chữ số hoặc ký tự không hợp lệ.";
                realName.setCustomValidity(message);realName.reportValidity();
                throw new U.RequestError(message,true);
            }
            const values=org.values(),touched=new Set(org.changed());
            const raw=(key,field)=>touched.has(key)?(values[key].id?values[key].label:""):(p[field]||"");
            await write("save_guest_profile",{guest_id:p.id,real_name:realName.value.trim(),position:raw("position","position"),organization:raw("agency","organization"),department:raw("department","department"),...Org.catalogPayload(org)});
            U.closeModal(true);U.status("Đã cập nhật thông tin khách mời.");refresh();
        },m.errors),true);
        const m=U.modal("Cập nhật thông tin: "+identityName(p),form,actions(button("Hủy",U.closeModal),save),{dirty:()=>realName.value!==(p.real_name||"")||org.changed().length>0});
    }
    // A picker owns one unique Set; filter/tab/page changes never replace it.
    function picker(config){
        const selected=config.selected, known=new Map((config.known||[]).map(p=>[p.id,p])), unavailable=new Set();
        let tab=config.groupMode?(config.groupId?"existing":"all"):"all", group=null, search="", page=1, seq=0,pickSize=pageSize,reviewSize=pageSize;
        let groupCache=new Map(), selectionReviewPage=1;
        let reviewTimer=null;
        const root=el("div",{}), summary=el("div",{class:"ev-summary"}), bar=el("div",{}), body=el("div",{class:"ev-select-list"}), bottom=el("div",{}),
            review=el("section",{class:"ev-card"}), error=errNode();
        root.append(summary,bar,error,body,bottom,review);
        const org=orgFilter(()=>{page=1;load();});
        let previousSelection=JSON.stringify([...selected].sort());
        const coordinator=U.selectionCoordinator(selected,()=>{
            // Loading/filtering/paginating a list is not an edit. Preserve the
            // unsaved-change guard only for an actual selection change.
            const snapshot=JSON.stringify([...selected].sort());
            if(snapshot!==previousSelection){
                previousSelection=snapshot;if(config.changed)config.changed();
            }
            if(!review.hidden){
                reviewSeq+=1;clear(review);review.append(el("h3",{},"Danh sách đã chọn"),empty("Đang cập nhật lựa chọn…"));
                if(reviewTimer!==null)clearTimeout(reviewTimer);
                reviewTimer=setTimeout(()=>{reviewTimer=null;if(root.isConnected&&!review.hidden)renderReview();},100);
            }
        });
        function setBulkDisabled(value){root.querySelectorAll("[data-bulk-pick],[data-bulk-lock]").forEach(n=>n.disabled=value||n.dataset.baseDisabled==="1");}
        function lockControl(node,base=false){node.dataset.bulkLock="1";node.dataset.baseDisabled=base?"1":"0";node.disabled=base||coordinator.busy();return node;}
        function note(){clear(summary);
            const toggle=button(review.hidden?"Xem danh sách đã chọn":"Ẩn danh sách đã chọn",()=>{
                review.hidden=!review.hidden;
                toggle.textContent=review.hidden?"Xem danh sách đã chọn":"Ẩn danh sách đã chọn";
                toggle.setAttribute("aria-expanded",String(!review.hidden));
                if(!review.hidden){selectionReviewPage=1;renderReview();}
            },false,{"aria-expanded":String(!review.hidden)});
            summary.append(el("strong",{},selected.size+" "+(config.groupMode?"thành viên":"khách mời")+" đã chọn"),
            actions(toggle,!config.groupMode?button("＋ Tạo nhóm",()=>groupDialog(null,()=>{tab="mine";group=null;page=1;load();})):null));
            coordinator.changed();
        }
        function setId(id,on){if(on)selected.add(id);else selected.delete(id);}
        function makeBar(){
            clear(bar);
            const model=config.groupMode?(config.groupId?[["existing","Thành viên hiện có"],["all","Tất cả người quan tâm OA"]]:[["all","Tất cả người quan tâm OA"]]):
                [["all","Tất cả người quan tâm OA"],["mine","Nhóm của tôi"],["shared","Nhóm dùng chung"]];
            bar.append(tabs(model,tab,k=>{tab=k;group=null;search="";page=1;load();}));
            if(group)bar.append(actions(button("← Danh sách nhóm",()=>{group=null;search="";page=1;load();}),
                el("strong",{},group.title),button("Chọn hoặc bỏ toàn bộ thành viên đủ điều kiện của nhóm",()=>bulkGroup(group),false,{"data-bulk-pick":"1",disabled:coordinator.busy()})));
            const q=input("picker_search",search,{maxlength:120,placeholder:group?"Tìm thành viên":tab==="all"||tab==="existing"?"Tìm họ tên, tên Zalo, đơn vị, phòng ban":"Tìm nhóm"});
            const b=button("Tìm kiếm",()=>{search=q.value.trim();page=1;load();});
            q.addEventListener("keydown",e=>{if(e.key==="Enter"){e.preventDefault();b.click()}});
            bar.append(el("div",{class:"ev-filter"},field("Tìm kiếm",q),actions(b)));if(group||["all","existing"].includes(tab))bar.append(org.node);
        }
        async function bulkGroup(g){
            if(coordinator.busy())return;
            await coordinator.exclusive(async()=>{
                setBulkDisabled(true);U.localStatus(error,"Đang đối chiếu thành viên…");
                try{
                    const r=await U.call("group_selection",{group_id:g.id});
                    if(!root.isConnected)return;
                    if(!Array.isArray(r.available_members))throw new Error("Không thể tải nhóm.");
                    const ids=r.available_members,remove=ids.every(id=>selected.has(id));
                    ids.forEach(id=>setId(id,!remove));groupCache.set(g.id,r);
                    note();await load();U.localStatus(error,"Đã cập nhật lựa chọn.");
                }catch(e){if(root.isConnected)U.localStatus(error,e.message,true);}
                finally{setBulkDisabled(false);}
            });
        }
        async function load(){
            const epoch=++seq;
            makeBar();note();body.setAttribute("aria-busy","true");clear(body);body.append(empty("Đang tải…"));clear(bottom);
            try{
                const groupsView=(!config.groupMode&&["mine","shared"].includes(tab)&&!group);
                let r;
                if(groupsView)r=await U.call("groups",{tab,search,page,page_size:pickSize});
                else if(group)r=await U.call("group_members",{group_id:group.id,search,page,page_size:pickSize,...org.params()});
                else if(tab==="existing")r=await U.call("group_members",{group_id:config.groupId,search,page,page_size:pickSize,...org.params()});
                else r=await U.call("directory",{search,page,page_size:pickSize,...org.params()});
                if(epoch!==seq||!root.isConnected)return;
                page=r.page;clear(body);
                if(groupsView){
                    if(!r.items.length)body.append(empty("Chưa tìm thấy nhóm khách mời."));
                    for(const g of r.items)body.append(el("div",{class:"ev-card"},el("strong",{},g.title),
                        el("p",{class:"ev-subtle"},[groupNames[g.visibility],g.member_count+" thành viên",g.owner_name].filter(Boolean).join(" · ")),
                        actions(button("Xem thành viên",()=>{group=g;search="";page=1;load()}),
                            button("Chọn hoặc bỏ thành viên nhóm",()=>bulkGroup(g),false,{"data-bulk-pick":"1",disabled:coordinator.busy()}))));
                }else{
                    const people=r.items;
                    people.forEach(p=>{known.set(p.id,p);p.available===false?unavailable.add(p.id):unavailable.delete(p.id);});
                    const eligible=people.filter(p=>p.available!==false), whole=eligible.length>0&&eligible.every(p=>selected.has(p.id));
                    const all=check("Chọn tất cả khách mời đủ điều kiện trên trang hiện tại",whole,e=>{if(coordinator.busy())return;eligible.forEach(p=>setId(p.id,e.target.checked));note();redrawPeople();});
                    function redrawPeople(){
                        clear(body);body.append(all);const allControl=lockControl(all.querySelector("input"),eligible.length===0);allControl.checked=eligible.length>0&&eligible.every(p=>selected.has(p.id));
                        if(!people.length)body.append(empty("Không tìm thấy khách mời."));
                        for(const p of people){
                            const disabled=p.available===false&&!(config.groupMode&&selected.has(p.id));
                            const row=personLine(p,selected.has(p.id),e=>{if(coordinator.busy())return;setId(p.id,e.target.checked);note();allControl.checked=eligible.every(x=>selected.has(x.id));},disabled);
                            lockControl(row.querySelector("input"),disabled);body.append(row);
                        }
                    }
                    redrawPeople();
                }
                bottom.append(pager(r,v=>{page=v;load();},n=>{pickSize=n;page=1;load();}));
            }catch(e){if(epoch===seq&&root.isConnected){clear(body);body.append(info(e.message),button("Thử lại",load));}}
            finally{if(epoch===seq)body.removeAttribute("aria-busy")}
        }
        let reviewSeq=0;
        async function renderReview(){
            const rid=++reviewSeq, ids=[...selected], max=Math.max(1,Math.ceil(ids.length/reviewSize));selectionReviewPage=Math.max(1,Math.min(selectionReviewPage,max));
            const slice=ids.slice((selectionReviewPage-1)*reviewSize,selectionReviewPage*reviewSize);
            clear(review);review.append(el("h3",{},"Danh sách đã chọn"),empty("Đang đối chiếu thông tin…"));
            try{
                const unknown=slice.filter(id=>!known.has(id));
                if(unknown.length){
                    const r=await write("selection_people",{guest_ids:unknown});
                    for(const p of r.items||[])known.set(p.id,p);
                    for(const id of r.unavailable_ids||[])unavailable.add(id);
                }
                if(rid!==reviewSeq||!root.isConnected)return;
                clear(review);review.append(el("h3",{},"Danh sách đã chọn · "+selected.size+" người"));
                for(const id of slice){
                    const p=known.get(id);
                    if(!p){
                        review.append(info(config.groupMode?"Có thành viên không còn khả dụng. Xem tab Thành viên hiện có để nhận diện và bỏ đúng người.":"Có khách mời không còn khả dụng. Kiểm tra lại lựa chọn trước khi lưu."));
                        continue;
                    }
                    review.append(el("div",{class:"ev-summary"},displayPerson(p),lockControl(button("Bỏ chọn",()=>{if(coordinator.busy())return;selected.delete(id);note();load();}))));
                }
                if(!slice.length)review.append(empty("Chưa chọn khách mời."));
                const stale=[...selected].filter(id=>unavailable.has(id)&&!known.has(id));
                if(!config.groupMode&&stale.length)review.append(lockControl(button("Bỏ "+stale.length+" khách mời không còn khả dụng",()=>{if(!coordinator.busy()&&window.confirm("Bỏ các khách mời không còn khả dụng khỏi sự kiện?")){stale.forEach(id=>selected.delete(id));note();load();}})));
                review.append(pager({page:selectionReviewPage,page_size:reviewSize,total_records:ids.length,total_pages:max,has_next:selectionReviewPage<max},n=>{selectionReviewPage=n;renderReview()},n=>{reviewSize=n;selectionReviewPage=1;renderReview()}));
            }catch(e){if(rid===reviewSeq){clear(review);review.append(info(e.message),button("Thử lại",renderReview));}}
        }
        // The initial request runs after the constructed picker is mounted.
        queueMicrotask(load);
        return {root,selected,known,unavailable,load,review:renderReview,busy:coordinator.busy};
    }
    async function groupDialog(g,refresh,viewOnly=false){
        if(g&&(!g.can_edit||viewOnly)){
            const list=el("div",{});
            const m=U.modal(g.title,el("div",{},el("p",{class:"ev-subtle"},groupNames[g.visibility]+" · "+(g.owner_name||"")),list),button("Đóng",U.closeModal));
            let gp=1,memberSize=pageSize;
            async function load(){try{const r=await U.call("group_members",{group_id:g.id,page:gp,page_size:memberSize});if(!list.isConnected)return;gp=r.page;clear(list);list.append(table("Thành viên nhóm",["Họ tên / Tên Zalo","Trạng thái"],r.items.map(p=>[displayPerson(p),badge(p.available?"Đang quan tâm":"Không còn khả dụng",p.available?"ok":"")])),pager(r,n=>{gp=n;load()},n=>{memberSize=n;gp=1;load()}));}catch(e){U.localStatus(m.errors,e.message,true);}}
            load();return;
        }
        const chosen=new Set();
        let revision=null;
        if(g){try{const r=await U.call("group_selection",{group_id:g.id});r.members.forEach(id=>chosen.add(id));revision=r.revision;}catch(e){U.status(e.message,true);return;}}
        const name=input("title",g?g.title:"",{maxlength:140,required:true});
        const visibility=select("visibility",[["Private","Dùng riêng"],["Shared","Dùng chung"]],g?g.visibility:"Private");
        const initial=JSON.stringify([...chosen].sort());
        const picked=picker({selected:chosen,groupMode:true,groupId:g?g.id:null});
        const body=el("div",{},el("div",{class:"ev-grid"},field("Tên nhóm *",name),field("Phạm vi sử dụng",visibility)),picked.root);
        const save=button("Lưu nhóm",()=>U.guarded(save,async()=>{
            if(!name.value.trim()||(!g&&!chosen.size))throw new U.RequestError("Nhập tên nhóm và chọn thành viên.",true);
            await write("save_group",{group_id:g?g.id:null,revision:g?revision:null,title:name.value.trim(),visibility:visibility.value,members:[...chosen]});
            U.closeModal(true);U.status("Đã lưu nhóm khách mời.");refresh();
        },m.errors),true);
        const m=U.modal(g?"Cập nhật nhóm":"Tạo nhóm khách mời",body,actions(button("Hủy",U.closeModal),save),{dirty:()=>name.value!==(g?g.title:"")||visibility.value!==(g?g.visibility:"Private")||JSON.stringify([...chosen].sort())!==initial});
    }
    function groupsPage(){
        const token=U.start(), area=el("section",{}), members=el("section",{id:"vpt-group-members"}),
            q=input("search",groupState.search,{maxlength:120,placeholder:"Tên nhóm"});
        const choice=el("div",{}), goFind=button("Tìm kiếm",()=>{groupState.search=q.value.trim();groupState.page=1;load();});
        q.addEventListener("keydown",e=>{if(e.key==="Enter"){e.preventDefault();goFind.click();}});
        U.show(el("div",{},title("Nhóm khách mời","",button("＋ Tạo nhóm",()=>groupDialog(null,load),true)),
            card("",choice,el("div",{class:"ev-filter"},field("Tìm tên nhóm",q),actions(goFind))),area,members));
        let seq=0,memberSeq=0,activeGroup=null,memberPage=1,memberSize=pageSize;
        const groupButtons=new Map();
        const memberOrg=orgFilter(()=>{memberPage=1;loadMembers();});
        function chooseMembers(g){
            if(!activeGroup||activeGroup.id!==g.id){memberPage=1;memberSize=pageSize;memberOrg.reset();}
            activeGroup=g;
            for(const [id,b] of groupButtons)b.setAttribute("aria-pressed",String(id===g.id));
            loadMembers();
        }
        async function loadMembers(){
            if(!activeGroup)return;
            const g=activeGroup, id=++memberSeq;
            members.setAttribute("aria-busy","true");
            clear(members);members.append(card("Thành viên · "+g.title,empty("Đang tải…")));
            try{
                const r=await U.call("group_members",{group_id:g.id,page:memberPage,page_size:memberSize,...memberOrg.params()});
                if(!U.alive(token)||id!==memberSeq||activeGroup?.id!==g.id)return;
                memberPage=r.page;
                clear(members);members.append(card("Thành viên · "+g.title,memberOrg.node,
                    table("Thành viên nhóm",["Họ tên / Tên Zalo","Trạng thái"],r.items.map(p=>[displayPerson(p),
                        badge(p.pending_link?"Chưa liên kết tài khoản":p.available?"Đang quan tâm":"Không còn khả dụng",p.available?"ok":"")])),
                    pager(r,n=>{memberPage=n;loadMembers()},n=>{memberSize=n;memberPage=1;loadMembers()})));
            }catch(e){if(U.alive(token)&&id===memberSeq){clear(members);members.append(card("Thành viên · "+g.title,info(e.message),button("Thử lại",loadMembers)));}}
            finally{if(id===memberSeq)members.removeAttribute("aria-busy")}
        }
        async function load(){
            const id=++seq;memberSeq++;members.removeAttribute("aria-busy");clear(members);clear(choice);
            choice.append(tabs([["mine","Nhóm của tôi"],["shared","Nhóm dùng chung"]],groupState.tab,k=>{groupState.tab=k;groupState.page=1;activeGroup=null;load();}));
            area.setAttribute("aria-busy","true");clear(area);area.append(empty("Đang tải…"));
            try{
                const r=await U.call("groups",groupState);
                if(!U.alive(token)||id!==seq)return;
                groupState.page=r.page;groupButtons.clear();
                clear(area);area.append(table("Nhóm khách mời",["Nhóm","Phạm vi","Người tạo","Số thành viên","Thao tác"],r.items.map(g=>{
                    const view=button("Thành viên",()=>chooseMembers(g),false,{"aria-pressed":"false","aria-controls":"vpt-group-members"});
                    groupButtons.set(g.id,view);
                    return [g.title,groupNames[g.visibility]||"—",g.owner_name||"Không ghi nhận người thực hiện",g.member_count,
                        actions(view,g.can_edit?button("Cập nhật",()=>groupDialog(g,load)):null)];
                })),pager(r,p=>{groupState.page=p;load()},n=>{groupState.page_size=n;groupState.page=1;load()}));
                const preferred=r.items.find(g=>g.id===activeGroup?.id)||r.items[0];
                if(preferred)chooseMembers(preferred);
                else {activeGroup=null;clear(members);}
            }catch(e){if(U.alive(token)&&id===seq){clear(area);area.append(info(e.message),button("Thử lại",load));}}
            finally{if(id===seq)area.removeAttribute("aria-busy")}
        }
        load();
    }
    function dateInput(name){return input(name,"",{type:"datetime-local",step:1,required:name!=="response_deadline"});}
    async function editEvent(id){
        const token=U.start();
        try{
            const data=await U.call("event_edit_data",{event_id:id});
            if(U.alive(token))createEvent(data);
        }catch(e){if(U.alive(token))U.show(el("div",{},info(e.message),button("Về chi tiết sự kiện",()=>nav("detail",id,true))));}
    }
    function createEvent(existing=null){
        if(!U.admin){nav("list",null,true);return;}
        const token=U.start();
        const editing=Boolean(existing), selected=new Set(existing?.guest_ids||[]),recipients=new Set(existing?.notify_ids||[]);
        let sendAll=editing&&selected.size>0&&recipients.size===selected.size, requestId=crypto.randomUUID(), lockedPayload=null, lockedFile=null, ambiguous=false;
        const meta={
            title:input("title","",{required:true,maxlength:140}),
            event_type:select("event_type",[["Hội nghị","Hội nghị"],["Họp","Cuộc họp"],["Tập huấn","Tập huấn"],["Khác","Khác"]],"Hội nghị"),
            organizer:input("organizer","",{required:true,maxlength:140}),
            starts_on:dateInput("starts_on"),ends_on:dateInput("ends_on"),
            summary:el("textarea",{name:"summary",maxlength:4000}),
            venue:input("venue","",{maxlength:140}),
            preparation:el("textarea",{name:"preparation",maxlength:4000}),
            contact:input("contact","",{maxlength:250})
        };
        const responseDeadline=dateInput("response_deadline");responseDeadline.required=true;const file=input("invitation","",{type:"file"});
        const attachmentAction=editing?select("attachment_action",[["keep",existing.has_attachment?"Giữ tệp giấy mời hiện có":"Không thay đổi tệp"],["replace","Thay tệp giấy mời"],["remove","Bỏ tệp giấy mời"]],"keep"):null;
        function localValue(v){return v?String(v).replace(" ","T").slice(0,19):"";}
        if(editing){
            for(const [key,node] of Object.entries(meta))node.value=["starts_on","ends_on"].includes(key)?localValue(existing.metadata[key]):String(existing.metadata[key]||"");
            responseDeadline.value=localValue(existing.response_deadline);
            file.disabled=true;
            attachmentAction.onchange=()=>{file.disabled=attachmentAction.value!=="replace";if(file.disabled)file.value="";U.setDirty(true);sync();};
        }
        const organizer=Org.create({levels:[{key:"organizer",label:"Đơn vị tổ chức *"}],getOptions:orgOptions,
            initial:{organizer:{id:existing?.organizer_agency||"",label:existing?.organizer_agency?meta.organizer.value:"",legacy:existing?.organizer_agency?"":meta.organizer.value}},
            onChange:values=>{meta.organizer.value=values.organizer.id?values.organizer.label:"";U.setDirty(true);sync();}});
        const checks=Object.fromEntries(milestones.map(([k])=>[k,el("input",{type:"checkbox",name:k,checked:editing&&Boolean(existing.milestones[k])})]));
        const chosenSummary=el("p",{class:"ev-summary"}), sendToggle=el("input",{type:"checkbox",onchange:e=>{sendAll=e.target.checked;recipients.clear();if(sendAll)selected.forEach(x=>recipients.add(x));sync();}});
        const noticeStatus=el("p",{class:"ev-subtle"}),attachmentHint=el("p",{class:"ev-note",hidden:true}),reviewStatus=el("p",{class:"ev-summary"}),formErrors=errNode();
        let mealEditor=null;
        const accompany=editing?null:el("input",{type:"checkbox",name:"with_meals"});
        const mealArea=el("div",{hidden:true});
        const pickerUI=picker({selected,groupMode:false,known:existing?.guest_items||[],changed:()=>{sync();U.setDirty(true);}});
        const eventMetadata=()=>({...Object.fromEntries(Object.entries(meta).map(([k,v])=>[k,v.value.trim()])),organizer_agency:organizer.values().organizer.id});
        async function resolveMealPeople(ids){
            U.requireSelectionReady(pickerUI.busy);
            const known=pickerUI.known;
            const missing=ids.filter(id=>!known.has(id));
            for(let i=0;i<missing.length;i+=pageSize){
                const r=await write("selection_people",{guest_ids:missing.slice(i,i+pageSize)});
                if(!U.alive(token))return [];
                for(const p of r.items||[])known.set(p.id,p);
            }
            return ids.map(id=>known.get(id)).filter(p=>p&&p.available!==false);
        }
        function loadMeals(){
            if(!accompany?.checked||mealEditor)return;
            clear(mealArea);
            try{
                if(!U.alive(token)||!mealArea.isConnected)return;
                if(!window.VPTUTQEventMeals?.mealEditor)throw new U.RequestError("Chưa tải được trình tạo bữa cơm. Vui lòng tải lại trang.",true);
                mealEditor=window.VPTUTQEventMeals.mealEditor({eventMetadata,guestIds:()=>[...selected],resolvePeople:resolveMealPeople,changed:()=>{U.setDirty(true);sync();}});
                clear(mealArea);mealArea.append(mealEditor.node);sync();
            }catch(e){if(U.alive(token)){clear(mealArea);mealArea.append(info(e.message),button("Thử lại",loadMeals));}}
        }
        if(accompany)accompany.addEventListener("change",()=>{mealArea.hidden=!accompany.checked;if(accompany.checked)loadMeals();sync();U.setDirty(true);});
        function sync(){
            for(const id of recipients)if(!selected.has(id))recipients.delete(id);
            if(sendAll)selected.forEach(id=>recipients.add(id));
            sendToggle.checked=sendAll;
            noticeStatus.textContent=recipients.size+"/"+selected.size+" khách mời được chọn nhận thông báo";
            chosenSummary.textContent=selected.size+" khách mời đã chọn";
            mealEditor?.refresh();
            reviewStatus.textContent=selected.size+" khách mời · "+recipients.size+" người nhận · "+Object.values(checks).filter(c=>c.checked).length+" mốc thông báo"+(accompany?.checked?" · "+(mealEditor?.count()||0)+" bữa cơm":"");
            attachmentHint.hidden=!(recipients.size>0&&["creation","before_24h","before_1h"].some(k=>checks[k].checked)&&!file.files?.length&&!(editing&&existing.has_attachment&&attachmentAction.value==="keep"));attachmentHint.textContent="Nếu lịch có mốc gửi giấy mời hợp lệ thì cần đính kèm tệp. Hệ thống kiểm tra mốc thực tế trước khi lưu.";
        }
        async function chooseRecipients(){
            try{U.requireSelectionReady(pickerUI.busy);}catch(e){U.localStatus(formErrors,e.message,true);return;}
            const ids=[...selected], draft=new Set(recipients);
            let page=1, seq=0,recipientSize=pageSize;
            const holder=el("div",{});
            const save=button("Xác nhận",()=>{recipients.clear();draft.forEach(id=>recipients.add(id));sendAll=recipients.size===selected.size&&selected.size>0;sync();U.closeModal(true);},true);
            const initial=JSON.stringify([...recipients].sort());
            const m=U.modal("Chọn người nhận thông báo",holder,actions(button("Hủy",U.closeModal),save),{dirty:()=>JSON.stringify([...draft].sort())!==initial});
            async function load(){
                const v=++seq,max=Math.max(1,Math.ceil(ids.length/recipientSize));page=Math.max(1,Math.min(page,max));const slice=ids.slice((page-1)*recipientSize,page*recipientSize);
                clear(holder);holder.append(empty("Đang tải danh sách…"));
                try{
                    const r=slice.length?await write("selection_people",{guest_ids:slice}):{items:[]};
                    if(v!==seq||!holder.isConnected)return;
                    clear(holder);
                    const quantity=el("p",{class:"ev-summary"},draft.size+"/"+ids.length+" người nhận");holder.append(quantity);
                    const currentPeople=new Map((r.items||[]).map(p=>[p.id,p]));
                    for(const id of slice){
                        const p=currentPeople.get(id)||pickerUI.known.get(id);
                        if(!p){holder.append(info("Một khách mời không còn khả dụng. Xem lại danh sách khách mời trước khi lưu."));continue;}
                        const available=currentPeople.has(id)&&currentPeople.get(id).available!==false;
                        holder.append(personLine({...p,available},draft.has(id),e=>{e.target.checked?draft.add(id):draft.delete(id);quantity.textContent=draft.size+"/"+ids.length+" người nhận";},!available&&!draft.has(id)));
                    }
                    if(!slice.length)holder.append(empty("Chưa chọn khách mời."));
                    holder.append(pager({page,page_size:recipientSize,total_records:ids.length,total_pages:max,has_next:page<max},n=>{page=n;load()},n=>{recipientSize=n;page=1;load()}));
                }catch(e){U.localStatus(m.errors,e.message,true);}
            }
            load();
        }
        function valid(){
            if(!organizer.values().organizer.id&&(!editing||organizer.changed().length))throw new U.RequestError("Vui lòng chọn đơn vị tổ chức trong danh mục.",true);
            Object.values(meta).forEach(e=>{if(e.reportValidity&&!e.reportValidity())throw new U.RequestError("Vui lòng kiểm tra thông tin sự kiện.",true);});
            if(!meta.starts_on.value||!meta.ends_on.value||meta.starts_on.value>=meta.ends_on.value)throw new U.RequestError("Thời gian kết thúc phải sau thời gian bắt đầu.",true);
            if(!responseDeadline.value)throw new U.RequestError("Vui lòng thiết lập hạn phản hồi.",true);
            if(responseDeadline.value>meta.ends_on.value)throw new U.RequestError("Hạn phản hồi không được sau khi sự kiện kết thúc.",true);
            if(!selected.size)throw new U.RequestError("Vui lòng chọn ít nhất một khách mời.",true);
            if(editing&&attachmentAction.value==="replace"&&!file.files?.length)throw new U.RequestError("Chọn tệp giấy mời mới.",true);
        }
        function payload(){
            U.requireSelectionReady(pickerUI.busy);valid();sync();const common={metadata:Object.fromEntries(Object.entries(meta).map(([k,v])=>[k,v.value.trim()])),
                response_deadline:responseDeadline.value,guest_ids:[...selected],notify_ids:[...recipients],
                milestones:Object.fromEntries(Object.entries(checks).map(([k,v])=>[k,Boolean(v.checked)]))};
            if(organizer.values().organizer.id)common.organizer_agency=organizer.values().organizer.id;
            if(!editing&&accompany.checked){
                if(!mealEditor)throw new U.RequestError("Vui lòng chờ tải hoặc kiểm tra danh mục bữa cơm.",true);
                common.meals=mealEditor.payload();
            }
            return editing?{...common,event_id:existing.id,revision:existing.revision,attachment_action:attachmentAction.value}:{...common,request_id:requestId};
        }
        let form;
        const save=button(editing?"Lưu thay đổi":"Lưu sự kiện",async()=>{
            if(save.disabled)return;
            if(editing&&ambiguous){U.setDirty(false);nav("detail",existing.id,true);return;}
            try{
                U.requireSelectionReady(pickerUI.busy);const body=lockedPayload||payload();
                const confirmBtn=button(lockedPayload?"Thử lại cùng yêu cầu":"Xác nhận lưu",()=>U.guarded(confirmBtn,async()=>{
                    const upload=lockedPayload?lockedFile:((!editing||attachmentAction.value==="replace")&&(file.files&&file.files[0]))||null;
                    lockedPayload=body;lockedFile=upload;
                    // Avoid ambiguous duplicate after an interrupted request: the
                    // same immutable request ID+payload is reused in this tab.
                    try{
                        const r=await write(editing?"update_event":"create_event",lockedPayload,lockedFile?{file:lockedFile}:{});
                        if(!U.alive(token))return;
                        U.closeModal(true);U.setDirty(false);lockedPayload=null;lockedFile=null;
                        U.status(editing?"Đã lưu thay đổi sự kiện.":"Đã tạo sự kiện"+(r.meal_count?" và "+r.meal_count+" bữa cơm hội nghị":"")+". Số lịch thông báo ghi nhận: "+r.notice_count+". Gửi thành công đã xác minh: "+r.sent_count+".");
                        nav("detail",r.id,true);
                    }catch(e){
                        if(e.definitive&&!ambiguous){lockedPayload=null;lockedFile=null;requestId=crypto.randomUUID();}
                        else{ambiguous=true;organizer.setDisabled(true);form.querySelectorAll("input,select,textarea,button").forEach(n=>{if(n!==save)n.disabled=true});save.textContent=editing?"Mở chi tiết để đối soát":"Kiểm tra / thử lại cùng yêu cầu";}
                        throw e;
                    }
                },m.errors),true);
                const m=U.modal("Rà soát trước khi lưu",el("div",{},deflist([["Khách mời",body.guest_ids.length],["Người nhận thông báo",body.notify_ids.length],["Mốc thông báo",Object.values(body.milestones).filter(Boolean).length],["Bữa cơm hội nghị",(body.meals||[]).length]]),
                    (body.meals||[]).map(meal=>card(meal.title||body.metadata.title,deflist([["Khách mời",meal.guest_ids.length],["Người nhận thông báo",meal.notify_ids.length],["Hạn đăng ký",date(meal.deadline)]]))),
                    editing?info("Bỏ "+existing.guest_ids.filter(id=>!selected.has(id)).length+" khách mời khỏi danh sách hiện tại. Nếu lời mời đã từng được hiển thị, lịch sử được giữ riêng. Không tự gửi thông báo rút; hệ thống kiểm tra xung đột với bữa cơm liên kết."):null,
                    editing&&attachmentAction.value==="remove"?info("Tệp giấy mời sẽ được bỏ khỏi nội dung hiện hành sau khi lưu."):null,
                    info(lockedPayload?"Yêu cầu trước chưa có kết quả xác nhận. Thử lại chỉ với đúng nội dung đã gửi.":editing?"Chỉ lịch chưa thực hiện được cập nhật theo phạm vi cho phép. Lịch sử và kết quả gửi trước được bảo toàn.":"Lịch thông báo và kết quả xử lý được ghi nhận kể cả khi OA chưa khả dụng. Chỉ đối soát qua OA mới xác định gửi thành công.")),actions(button("Quay lại",U.closeModal),confirmBtn));
            }catch(e){U.localStatus(formErrors,e.message,true);}
        },true);
        form=el("div",{},
            title(editing?"Chỉnh sửa sự kiện":"Tạo sự kiện","",button(editing?"Về chi tiết sự kiện":"Danh sách sự kiện",()=>editing?nav("detail",existing.id):nav("list"))),
            card("1. Thông tin sự kiện",el("div",{class:"ev-grid"},field("Tên sự kiện *",meta.title),field("Loại sự kiện *",meta.event_type),
                organizer.node,field("Địa điểm",meta.venue),field("Bắt đầu *",meta.starts_on),field("Kết thúc *",meta.ends_on),
                field("Hạn phản hồi *",responseDeadline,"Thiết lập hạn riêng, không sau thời điểm kết thúc sự kiện.")),field("Tóm tắt gửi khách mời",meta.summary),field("Lưu ý chuẩn bị",meta.preparation),field("Đầu mối liên hệ (nếu có)",meta.contact),editing?field("Thao tác với giấy mời",attachmentAction):null,field("Văn bản/giấy mời đính kèm",file,"Tệp được lưu riêng, chỉ người có quyền mới tải được."),attachmentHint),
            card("2. Khách mời",chosenSummary,pickerUI.root),
            card("3. Thông báo",el("label",{class:"ev-person"},sendToggle,el("span",{},"Gửi thông báo cho toàn bộ khách mời đã chọn",noticeStatus)),button("Chọn từng người nhận",chooseRecipients),
                milestones.map(([k,t])=>el("label",{class:"ev-person"},checks[k],el("span",{},t))),info("Mỗi mốc độc lập. Hệ thống ghi nhận tình trạng mốc khi lưu và gửi thông tin tổng hợp cho người tạo theo cấu hình. Mốc đã qua được thông báo rõ, không tự gửi trùng.")),
            !editing?card("4. Cơm hội nghị",el("label",{class:"ev-person"},accompany,el("span",{},"Tạo kèm cơm hội nghị")),mealArea):null,
            card(editing?"4. Rà soát":"5. Rà soát",reviewStatus,formErrors),
            el("div",{class:"ev-footer"},actions(button("Hủy",()=>editing?nav("detail",existing.id):nav("list")),save)));
        form.addEventListener("input",()=>{U.setDirty(true);sync()});
        U.show(form);sync();U.setDirty(false);
    }
    function renderPaged(method,params,token,headers,row,label,filter){
        const section=el("div",{},filter||null),area=el("div",{});
        section.append(area);
        let state={...params,page:1,page_size:pageSize}, seq=0;
        const load=async(extra={})=>{
            state={...state,...extra};
            const v=++seq;area.setAttribute("aria-busy","true");
            try{const r=await U.call(method,state);if(!U.alive(token)||v!==seq||!area.isConnected)return;state.page=r.page;clear(area);area.append(table(label,headers,r.items.map(row)),pager(r,n=>load({page:n}),n=>load({page:1,page_size:n})));}
            catch(e){if(U.alive(token)&&v===seq){clear(area);area.append(info(e.message),button("Thử lại",()=>load()));}}
            finally{if(v===seq)area.removeAttribute("aria-busy")}
        };
        queueMicrotask(()=>load());
        return {node:section,load};
    }
    async function eventDetail(id){
        const token=U.start();U.status("Đang mở thông tin sự kiện…");
        try{
            const d=await U.call("event_detail",{event_id:id});
            if(!U.alive(token))return;
            const heading=title(d.title,[d.event_code,d.event_type,d.organizer].filter(Boolean).join(" · "),
                button(U.admin?"Danh sách sự kiện":"Giấy mời của tôi",()=>nav("list")),
                U.admin&&d.can_edit_full?button("Chỉnh sửa sự kiện",()=>nav("edit",id),false):null,
                U.admin&&d.can_edit_basic&&!d.can_edit_full?button("Cập nhật thông tin cơ bản",()=>editBasic(d,()=>eventDetail(id)),false):null,
                U.admin&&d.can_edit_basic&&d.state!=="Ended"&&window.VPTUTQEventMeals?button("Tạo cơm hội nghị",()=>nav("meal-create",id),true):null);
            const details=el("div",{},heading,el("div",{},eventState(d.state,d.starts_on,d.ends_on,true)),
                deflist([["Bắt đầu",date(d.starts_on)],["Kết thúc",date(d.ends_on)],["Hạn phản hồi",date(d.effective_response_deadline)],["Địa điểm",d.venue||"—"],["Khởi tạo",date(d.creation)]]));
            const overview=()=>el("div",{},card("Thông tin sự kiện",deflist([["Đơn vị tổ chức",d.organizer],["Tóm tắt",d.summary||"—"],["Lưu ý chuẩn bị",d.preparation||"—"],["Đầu mối liên hệ",d.contact||"—"]]),
                d.attachment?button("Tải giấy mời: "+d.attachment.name,()=>downloadInvitation(d),false):null,
                d.state!=="Upcoming"&&U.admin?info("Thời gian, tập khách mời và các mốc gửi đã khóa. Chỉ cập nhật thông tin cơ bản trong phạm vi được cấp."):null),
                d.invitation?guestResponse(d):null,
                U.admin&&d.response_counts?metrics(Object.entries(d.response_counts).map(([k,n])=>[U.responseNames[k]||k,n])):null);
            if(!U.admin){
                U.show(el("div",{class:"ev-guest"},details,overview(),window.VPTUTQEventMeals?window.VPTUTQEventMeals.list(d,token,null):null));
            }else{
                const tabArea=el("div",{}), navArea=el("div",{});
                const tabList=[["overview","Tổng quan"],["guests","Khách mời & phản hồi"],["meals","Cơm hội nghị"],["notices","Thông báo"],["audit","Nhật ký"]];
                function tab(t){
                    clear(navArea);navArea.append(tabs(tabList,t,tab));
                    clear(tabArea);
                    if(t==="overview")tabArea.append(overview());
                    if(t==="guests"){
                        const search=input("search","",{maxlength:120,placeholder:"Họ tên, đơn vị, phòng ban"}),resp=select("response",states,"all");
                        const f=el("div",{class:"ev-filter"},field("Tìm khách mời",search),field("Phản hồi",resp),
                            button("Tìm kiếm",()=>list.load({search:search.value.trim(),response:resp.value,page:1}),true));
                        const personOrg=orgFilter(params=>list.load({...params,page:1}));
                    const list=renderPaged("event_guests",{event_id:id,search:"",response:"all",...personOrg.params()},token,["Khách mời","Phản hồi","Dự thay","Thời điểm","Được chọn gửi"],p=>[displayPerson(p),responseBadge(p.response_state),
                            p.substitute_name?[p.substitute_name,p.substitute_organization].filter(Boolean).join(" · "):"—",date(p.responded_on),p.notify_selected?"Có":"Không"],"Phản hồi khách mời",el("div",{},f,personOrg.node));
                        tabArea.append(metrics(Object.entries(d.response_counts||{}).map(([k,n])=>[U.responseNames[k]||k,n])),list.node,
                            info("Đăng ký tham dự không đồng nghĩa với có mặt thực tế."));
                    }
                    if(t==="meals"&&window.VPTUTQEventMeals)tabArea.append(window.VPTUTQEventMeals.list(d,token,()=>nav("meal-create",id)));
                    if(t==="notices"){
                        const h=window.VPTUTQNoticeHistory;
                        tabArea.append(h?h.createEvent({parent:id,isActive:()=>U.alive(token)}):info("Không thể tải chức năng lịch sử thông báo."));
                    }
                    if(t==="audit")tabArea.append(renderPaged("event_audit",{event_id:id},token,["Ngày giờ","Người thực hiện","Thao tác","Nội dung"],p=>[date(p.creation),actorName(p),p.action||"—",auditDetails(p.details)],"Nhật ký sự kiện").node);
                }
                U.show(el("div",{},details,navArea,tabArea));tab("overview");
            }
            U.status("");
        }catch(e){if(U.alive(token)){U.show(el("div",{},info(e.message),button("Thử lại",()=>eventDetail(id)),button("Về danh sách",()=>nav("list"))));U.status("");}}
    }
    function auditDetails(value){
        if(!value||typeof value!=="object"||Array.isArray(value))return "—";
        const labels={title:"Tên sự kiện",summary:"Tóm tắt",preparation:"Lưu ý",contact:"Đầu mối",
            response_state:"Phản hồi",substitute_name:"Tên người dự thay",substitute_organization:"Đơn vị người dự thay",
            responded_on:"Thời điểm phản hồi",guest_count:"Khách mời",notify_count:"Người nhận thông báo",
            reason:"Lý do gửi lại",attempt_count:"Số lần gửi",has_attachment:"Có giấy mời",state:"Trạng thái",source:"Nguồn tiếp nhận",response_source:"Nguồn phản hồi",venue_category:"Phân loại địa điểm",deadline:"Hạn đăng ký",open_registration:"Mở đăng ký"};
        const publicPairs=x=>Object.entries(x||{}).filter(([k,v])=>labels[k]&&(typeof v==="string"||typeof v==="number"||typeof v==="boolean"))
            .map(([k,v])=>el("div",{class:"ev-line"},el("strong",{},labels[k]+": "),k==="response_state"?(U.responseNames[v]||"Chưa xác định"):typeof v==="boolean"?(v?"Có":"Không"):String(v)));
        const before=publicPairs(value.before),after=publicPairs(value.after),rest=publicPairs(value);
        const list=el("div",{},rest,before.length?el("div",{},el("strong",{},"Trước"),before):null,after.length?el("div",{},el("strong",{},"Sau"),after):null);
        if(!list.childNodes.length)return "—";
        return el("details",{},el("summary",{},"Xem nội dung"),list);
    }
    async function downloadInvitation(d){
        try{
            const file=await U.call("download_invitation",{event_id:d.id},{download:true});
            U.saveBlob(file,d.attachment.name);U.status("Đã tải tệp giấy mời.");
        }catch(e){U.status(e.message,true);}
    }
    function editBasic(d,refresh){
        const values=Object.fromEntries(fieldsBasic.map(([k])=>[k,k==="summary"||k==="preparation"?el("textarea",{maxlength:4000},d[k]||""):
            input(k,d[k]||"",{maxlength:k==="title"?140:250,required:k==="title"})]));
        const body=el("div",{},info("Chỉ cập nhật thông tin cơ bản được cấp quyền; không thay giờ, danh sách khách mời hoặc lịch thông báo."),
            fieldsBasic.map(([k,label])=>field(label,values[k])));
        const save=button("Lưu thay đổi",()=>U.guarded(save,async()=>{
            if(!values.title.value.trim())throw new U.RequestError("Nhập tên sự kiện.",true);
            await write("update_basic",{event_id:d.id,revision:d.revision,changes:Object.fromEntries(fieldsBasic.map(([k])=>[k,values[k].value.trim()]))});
            U.closeModal(true);U.status("Đã cập nhật thông tin cơ bản và lưu nhật ký.");refresh();
        },m.errors),true);
        const m=U.modal("Cập nhật thông tin cơ bản",body,actions(button("Hủy",U.closeModal),save),{dirty:()=>fieldsBasic.some(([k])=>values[k].value!==(d[k]||""))});
    }
    function guestResponse(d){
        const inv=d.invitation;
        const body=el("div",{},responseBadge(inv.response_state),el("p",{class:"ev-subtle"},inv.responded_on?"Đã phản hồi: "+date(inv.responded_on):"Chưa phản hồi"),
            inv.response_state==="Substitute"?deflist([["Người dự thay",inv.substitute_name],["Đơn vị người dự thay",inv.substitute_organization]]):null);
        if(d.can_respond){
            body.append(el("p",{class:"ev-subtle"},"Hạn phản hồi: "+date(d.effective_response_deadline)),actions(...["Attend","Absent","Substitute"].map(v=>button(U.responseNames[v],()=>respond(d,v),v==="Attend"))));
        }else body.append(info(d.state==="Ended"?"Sự kiện đã kết thúc. Bạn chỉ có thể xem thông tin.":"Chưa mở hoặc đã hết hạn phản hồi. Bạn chỉ có thể xem thông tin."));
        const commands=U.pcResponseCommands(d);
        if(commands.length){
            body.append(el("details",{},el("summary",{},"Phản hồi bằng Zalo máy tính"),
                el("p",{class:"ev-subtle"},"Khi phản hồi bằng tin nhắn trong cuộc trò chuyện giấy mời, dùng đúng mã sự kiện và cú pháp:"),
                el("ul",{},commands.map(command=>el("li",{},command))),
                info("Dự thay cần đủ họ tên và đơn vị người thay. Chỉ phản hồi trong thời hạn của sự kiện.")));
        }
        return card("Phản hồi tham dự",body);
    }
    function respond(d,value){
        const name=input("substitute_name",d.invitation?.substitute_name||"",{maxlength:140,required:true});
        const org=input("substitute_organization",d.invitation?.substitute_organization||"",{maxlength:140,required:true});
        const body=value==="Substitute"?el("div",{},field("Họ tên người dự thay *",name),field("Đơn vị người dự thay *",org),info("Một suất tính cho một khách mời.")):
            el("p",{},"Xác nhận lựa chọn “"+U.responseNames[value]+"” cho sự kiện này?");
        const save=button("Xác nhận",()=>U.guarded(save,async()=>{
            if(value==="Substitute"&&(!name.value.trim()||!org.value.trim()))throw new U.RequestError("Nhập họ tên và đơn vị người dự thay.",true);
            await write("respond",{event_id:d.id,state:value,substitute_name:value==="Substitute"?name.value.trim():"",substitute_organization:value==="Substitute"?org.value.trim():""});
            U.closeModal(true);U.status("Đã ghi nhận phản hồi.");eventDetail(d.id);
        },m.errors),true);
        const m=U.modal("Xác nhận phản hồi",body,actions(button("Quay lại",U.closeModal),save),{dirty:()=>value==="Substitute"&&(name.value!==(d.invitation?.substitute_name||"")||org.value!==(d.invitation?.substitute_organization||""))});
    }
    if(U.page==="directory")directory();
    if(U.page==="groups")groupsPage();
    if(U.page==="events"){
        navMode=readRoute();showEventRoute();
        window.addEventListener("popstate",()=>{if(!U.allowLeave()){const q=new URLSearchParams();if(["create","meal-select"].includes(navMode.view))q.set("view",navMode.view);if(["meal-create","edit","assigned-meals"].includes(navMode.view))q.set("view",navMode.view);if(navMode.event)q.set("event",navMode.event);history.pushState(navMode,"","/su-kien"+(q.toString()?"?"+q:""));return;}U.setDirty(false);navMode=readRoute();showEventRoute();});
    }
})();
