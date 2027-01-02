/* Linked event meals. Uses the existing native conference handoff after scoped creation. */
(function(){
    "use strict";
    const U=window.VPTUTQEvents;
    if(!U||U.page!=="events")return;
    const {el,clear,button,actions,title,card,field,input,select,check,badge,info,empty,table,pager,date,deflist}=U;
    const places={Kitchen:"Tại bếp",External:"Ngoài bếp"};
    const basicLabels={conference_name:"Tên bữa cơm",coordinator:"Người điều phối",contact:"Đầu mối liên hệ",notes:"Ghi chú"};
    const SIZE=25;
    function list(d,token,createAction,assignedOnly=false){
        const root=card("Cơm hội nghị liên kết",U.admin&&d.can_edit_basic&&d.state!=="Ended"&&createAction?
            actions(button("＋ Tạo cơm hội nghị",createAction,true)):null);
        const area=el("div",{});
        root.append(area);
        let seq=0,size=SIZE;
        async function load(page=1){
            const id=++seq;area.setAttribute("aria-busy","true");
            try{
                const r=await U.call("event_meals",{event_id:d.id,page,page_size:size});
                if(!U.alive(token)||id!==seq||!root.isConnected)return;
                page=r.page;clear(area);
                const items=assignedOnly?r.items.filter(v=>v.can_service===true):r.items;
                area.append(table("Bữa cơm hội nghị",["Bữa cơm","Thời gian / Hạn đăng ký","Địa điểm","Khách mời","Trạng thái","Thao tác"],items.map(v=>[
                    el("div",{},el("strong",{},v.title),el("small",{},v.meal_period||"")),
                    el("div",{},date(v.meal_starts_on),el("small",{},"Đến "+date(v.meal_ends_on)),el("small",{},"Hạn: "+date(v.deadline))),
                    el("div",{},v.venue||"—",el("small",{},places[v.venue_category]||"—")),
                    v.invited_count===null?"—":v.invited_count,el("div",{class:"vpt-schedule-status"},
                        window.VPTUTQTimeline?.create({start:v.meal_starts_on,end:v.meal_ends_on,state:v.ended?"Ended":"",registration:v.state,label:"Lịch bữa ăn"}),
                        el("div",{},el("small",{},"Đăng ký: "),badge(v.state||"—")),v.ended&&v.ended_on?el("small",{},"Kết thúc: "+date(v.ended_on)):v.ended?el("small",{},"Đã qua thời điểm kết thúc"):null),
                    actions(button(v.can_manage?"Quản lý bữa cơm":v.can_service?"Xem phục vụ":"Xem đăng ký",()=>U.enterConference(v.conference_id)),
                    v.can_edit_basic===true&&v.basic&&Object.keys(v.basic).length?button("Cập nhật thông tin",()=>editBasic(v,()=>load(page))):null,
                    U.admin&&v.can_manage===true&&!v.ended?button("Lập lịch thông báo",()=>scheduleFutureNotices(v,()=>load(page))):null,
                     (U.admin||U.kitchen)&&v.can_view_notices===true?button("Thông báo",()=>notices(v)):null)])),
                    pager(r,n=>load(n),n=>{size=n;load(1)}),U.officialReportPanel(items.filter(v=>v.meal_id&&v.conference_id).map(v=>({label:v.title||"Bữa cơm hội nghị",target:{kind:"meal",conference_id:v.conference_id,meal_id:v.meal_id}}))));
            }catch(e){if(U.alive(token)&&id===seq&&root.isConnected){clear(area);area.append(info(e.message),button("Thử lại",()=>load(page)));}}
            finally{if(id===seq)area.removeAttribute("aria-busy");}
        }
        queueMicrotask(load);
        return root;
    }
    function editBasic(meal,refresh){
        if(meal.can_edit_basic!==true)return;
        const allowed=Object.keys(meal.basic||{}).filter(k=>Object.hasOwn(basicLabels,k));
        if(!allowed.length)return;
        const fields=Object.fromEntries(allowed.map(k=>[k,k==="notes"?el("textarea",{maxlength:4000},meal.basic[k]||""):
            input(k,meal.basic[k]||"",{maxlength:140,required:k==="conference_name"})]));
        const body=el("div",{},info("Cập nhật đúng các trường được cấp phép. Giờ ăn, địa điểm, khách mời và trạng thái không thay đổi; hệ thống lưu nhật ký."),allowed.map(k=>field(basicLabels[k],fields[k])));
        const save=button("Lưu thay đổi",()=>U.guarded(save,async()=>{
            const changes=Object.fromEntries(allowed.map(k=>[k,fields[k].value.trim()]));
            if("conference_name" in changes&&!changes.conference_name)throw new U.RequestError("Nhập tên bữa cơm.",true);
            await U.call("update_meal_basic",{event_meal_id:meal.id,revision:meal.revision,changes},{write:true});
            U.closeModal(true);U.status("Đã lưu thông tin bữa cơm và nhật ký.");refresh();
        },m.errors),true);
        const m=U.modal("Cập nhật thông tin bữa cơm",body,actions(button("Hủy",U.closeModal),save),{dirty:()=>allowed.some(k=>fields[k].value!==(meal.basic[k]||""))});
    }
    function notices(meal){
        if((!U.admin&&!U.kitchen)||meal.can_view_notices!==true)return;
        const h=window.VPTUTQNoticeHistory;
        if(!h){U.status("Không thể tải lịch sử thông báo.",true);return;}
        const dlg=document.getElementById("vpt-event-dialog");
        const history=h.create({type:"meal",parent:meal.id,canView:meal.can_view_notices,isActive:()=>Boolean(dlg?.open)});
        U.modal("Lịch sử thông báo bữa cơm: "+meal.title,history,button("Đóng",U.closeModal),{dirty:()=>Boolean(history.querySelector('textarea[name="retry_reason"]')?.value.trim())});
    }
    const identityName=p=>p?.display_name||window.VPTUTQUI?.personName?.(p)||"Chưa có họ tên";
    const Org=window.VPTUTQOrgSelector;
    const orgOptions=params=>U.call("org_options",params);
    function personLabel(p){return [identityName(p),p.position,p.organization,p.unit,p.department].filter(Boolean).join(" · ");}
    async function scheduleFutureNotices(meal,refresh){
        if(!U.admin||meal.can_manage!==true||meal.ended)return;
        let r;
        try{
            r=await U.call("meal_notice_candidates",{event_meal_id:meal.id});
            if(r?.id!==meal.id||r.can_schedule!==true||!Number.isSafeInteger(r.revision)||r.revision<1||!Array.isArray(r.items))throw new U.RequestError("Bữa cơm không còn trong thời gian lập lịch thông báo.",true);
            if(new Set(r.items.map(p=>p.id)).size!==r.items.length||r.items.some(p=>typeof p.id!=="string"||typeof p.eligible!=="boolean"))throw new U.RequestError("Không thể tải danh sách người nhận.",true);
        }catch(e){U.status(e.message,true);return;}
        const local=v=>String(v||"").replace(" ","T").slice(0,19);
        const now=local(r.server_now),deadline=local(r.deadline),start=local(r.meal_starts_on),registration=local(r.registration_starts_on);
        const dateShape=v=>/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}$/.test(v);
        if(![now,deadline,start].every(dateShape)||(registration&&!dateShape(registration))){U.status("Không thể xác định thời hạn lập lịch.",true);return;}
        const people=r.items.filter(p=>p.eligible===true),selected=new Set(),source=new Map(people.map(p=>[p.id,p]));
        if(!people.length){U.status("Không có khách mời đủ điều kiện nhận thông báo Zalo.",true);return;}
        let page=1,size=SIZE,unknown=false;const times=[];
        const search=input("notice_candidate_search","",{type:"search",maxlength:120,placeholder:"Họ tên, đơn vị"}),summary=el("p",{class:"ev-summary"}),listArea=el("div",{class:"ev-select-list"}),pagerArea=el("div",{}),timeArea=el("div",{});
        const org=Org.filter({getOptions:orgOptions,onChange:()=>render(true)});
        function count(){summary.textContent=selected.size+"/"+people.length+" khách mời đủ điều kiện đã chọn";}
        function render(reset=false){
            if(reset)page=1;count();const needle=search.value.trim().toLocaleLowerCase("vi");
            const hits=people.filter(p=>Org.matchesPerson(p,org.params())&&[p.full_name,personLabel(p)].filter(Boolean).join(" ").toLocaleLowerCase("vi").includes(needle));
            const max=Math.max(1,Math.ceil(hits.length/size));page=Math.max(1,Math.min(page,max));const visible=hits.slice((page-1)*size,page*size);
            clear(listArea);const all=check("Chọn cả trang",visible.length>0&&visible.every(p=>selected.has(p.id)),e=>{if(unknown)return;visible.forEach(p=>e.target.checked?selected.add(p.id):selected.delete(p.id));render();});listArea.append(all);
            if(!visible.length)listArea.append(empty("Không tìm thấy khách mời đủ điều kiện."));
            for(const p of visible)listArea.append(check(p.full_name||identityName(p),selected.has(p.id),e=>{if(unknown)return;e.target.checked?selected.add(p.id):selected.delete(p.id);count();all.querySelector("input").checked=visible.every(x=>selected.has(x.id));},false,[p.position,p.organization,p.unit,p.department].filter(Boolean).join(" · ")));
            clear(pagerArea);pagerArea.append(pager({page,page_size:size,total_records:hits.length,total_pages:max,has_next:page<max},n=>{page=n;render()},n=>{size=n;page=1;render()}));
        }
        search.addEventListener("input",()=>render(true));
        const addAll=button("Chọn toàn bộ khách mời đủ điều kiện",()=>{if(!unknown){source.forEach((_,id)=>selected.add(id));render();}}),clearAll=button("Bỏ chọn tất cả",()=>{if(!unknown){selected.clear();render();}});
        function addTime(){
            if(unknown||times.length>=20)return;
            const n=input("future_notice_time","",{type:"datetime-local",step:1,required:true,min:now,max:deadline});
            const row=el("div",{class:"ev-actions"},field("Thời điểm gửi",n),button("Bỏ mốc",()=>{if(!unknown){times.splice(times.indexOf(n),1);row.remove();}}));times.push(n);timeArea.append(row);
        }
        const body=el("div",{class:"ev-guest-picker"},deflist([["Hạn đăng ký",date(r.deadline)],["Bắt đầu bữa ăn",date(r.meal_starts_on)]]),summary,actions(addAll,clearAll),field("Tìm khách mời",search),org.node,listArea,pagerArea,el("h3",{},"Lịch gửi mới"),timeArea,button("＋ Thêm mốc",addTime));
        const save=button("Lập lịch thông báo",()=>U.guarded(save,async()=>{
            if(unknown)return;
            const notify_ids=[...selected].filter(id=>source.has(id)),notify_times=[...new Set(times.map(n=>n.value.length===16?n.value+":00":n.value))];
            if(!notify_ids.length)throw new U.RequestError("Chọn ít nhất một người nhận.",true);
            if(!notify_times.length||notify_times.some(v=>!dateShape(v)||v<=now||v>=deadline||v>start||(registration&&v<registration)))throw new U.RequestError("Chọn mốc gửi trong tương lai, trong thời gian nhận đăng ký và trước hạn đăng ký.",true);
            try{
                const out=await U.call("schedule_meal_notices",{event_meal_id:r.id,revision:r.revision,notify_ids,notify_times},{write:true});
                if(out?.id!==r.id||!Number.isSafeInteger(out.revision)||!Number.isSafeInteger(out.new_notice_count)||!Number.isSafeInteger(out.existing_notice_count))throw new U.RequestError("Chưa xác nhận kết quả lập lịch. Xem mục Thông báo trước khi thử lại.",false);
                U.closeModal(true);U.status("Đã lập "+out.new_notice_count+" lịch gửi mới"+(out.existing_notice_count?"; "+out.existing_notice_count+" lịch đã có.":"."));refresh();
            }catch(e){if(!e.definitive){unknown=true;body.querySelectorAll("input,select,button").forEach(n=>n.disabled=true);save.textContent="Kiểm tra kết quả trong Thông báo";throw new U.RequestError("Chưa xác nhận kết quả lập lịch. Đóng và kiểm tra mục Thông báo trước khi thao tác tiếp.",false);}throw e;}
        },m.errors),true);
        const m=U.modal("Lập lịch thông báo Zalo: "+meal.title,body,actions(button("Hủy",U.closeModal),save),{dirty:()=>selected.size>0||times.some(n=>n.value)});addTime();render();
    }
    function peopleDialog(titleText,people,initial,apply){
        const source=new Map(people.filter(p=>p.available!==false).map(p=>[p.id,p]));
        const scoped=ids=>[...new Set(ids)].filter(id=>source.has(id));
        const result=new Set(scoped(initial));
        let page=1,size=SIZE,tab="mine",group=null,groupIds=null,seq=0,busy=false;
        const search=input("meal_guest_search","",{maxlength:120,placeholder:"Tìm nhóm"});
        const header=el("div",{class:"ev-summary"}),bar=el("div",{}),list=el("div",{class:"ev-select-list"}),foot=el("div",{}),error=el("p",{role:"status","aria-live":"polite"});
        const initialKey=JSON.stringify([...initial].sort());
        const org=Org.filter({getOptions:orgOptions,onChange:()=>load(true)});
        const confirm=button("Xác nhận",()=>{if(!busy){apply(new Set(result));U.closeModal(true);}},true);
        const searchButton=button("Tìm kiếm",()=>load(true));
        const holder=el("div",{class:"ev-guest-picker"},header,bar,field("Tìm kiếm",search),actions(searchButton),org.node,error,list,foot);
        U.modal(titleText,holder,actions(button("Hủy",U.closeModal),confirm),{dirty:()=>JSON.stringify([...result].sort())!==initialKey});
        function updateCount(){header.textContent=result.size+"/"+source.size+" khách mời hợp lệ đã chọn";}
        function groupView(){return tab!=="all"&&!group;}
        function resetTab(k){if(busy)return;tab=k;group=null;groupIds=null;search.value="";page=1;load();}
        function drawBar(){
            clear(bar);bar.append(U.tabs([["mine","Nhóm tôi tạo"],["shared","Nhóm công khai"],["all","Người quan tâm Zalo OA"]],tab,resetTab));
            if(group)bar.append(actions(button("← Danh sách nhóm",()=>resetTab(tab)),el("strong",{},group.title)));
            org.node.hidden=groupView();search.placeholder=groupView()?"Tìm nhóm":"Họ tên, đơn vị, phòng ban";
        }
        function lock(value){busy=value;confirm.disabled=value;holder.querySelectorAll("button,input,select").forEach(n=>{if(value){n.dataset.mealPickerWasDisabled=n.disabled?"1":"0";n.disabled=true;}else if(n.dataset.mealPickerWasDisabled!==undefined){n.disabled=n.dataset.mealPickerWasDisabled==="1";delete n.dataset.mealPickerWasDisabled;}});}
        async function selectGroup(g,mode){
            if(busy)return;const v=++seq;lock(true);U.localStatus(error,"Đang tải thành viên…");
            try{
                const r=await U.call("group_selection",{group_id:g.id});
                if(v!==seq||!holder.isConnected)return;
                if(!Array.isArray(r.available_members))throw new U.RequestError("Không thể tải nhóm.",true);
                const ids=scoped(r.available_members);
                if(mode==="view"){group=g;groupIds=new Set(ids);search.value="";page=1;}
                else if(!ids.length){U.localStatus(error,"Nhóm không có khách mời hợp lệ của sự kiện.",true);return;}
                else if(mode==="only"){result.clear();ids.forEach(id=>result.add(id));}
                else ids.forEach(id=>mode==="add"?result.add(id):result.delete(id));
                U.localStatus(error,mode==="view"?"":ids.length+" khách mời của sự kiện trong nhóm.");
                updateCount();
            }catch(e){if(holder.isConnected)U.localStatus(error,e.message,true);}
            finally{lock(false);if(v===seq&&holder.isConnected)load();}
        }
        async function load(reset=false){
            if(busy)return;if(reset)page=1;const v=++seq;
            updateCount();drawBar();clear(list);clear(foot);
            const needle=search.value.trim().toLocaleLowerCase("vi");
            if(groupView()){
                list.append(empty("Đang tải…"));list.setAttribute("aria-busy","true");
                try{
                    const r=await U.call("groups",{tab,search:search.value.trim(),page,page_size:size});
                    if(v!==seq||!holder.isConnected)return;
                    if(!Array.isArray(r.items))throw new U.RequestError("Không thể tải nhóm.",true);
                    page=r.page;clear(list);
                    if(!r.items.length)list.append(empty(needle?"Không tìm thấy nhóm phù hợp.":tab==="mine"?"Bạn chưa tạo nhóm nào.":"Chưa có nhóm công khai."),actions(button("Chọn từ danh sách khách mời",()=>resetTab("all"))));
                    for(const g of r.items)list.append(el("div",{class:"ev-card"},el("strong",{},g.title),el("p",{class:"ev-subtle"},[g.member_count+" thành viên",g.owner_name].filter(Boolean).join(" · ")),
                        actions(button("Chỉ chọn nhóm này",()=>selectGroup(g,"only"),true),button("Thêm nhóm",()=>selectGroup(g,"add")),button("Bỏ nhóm",()=>selectGroup(g,"remove")),button("Xem thành viên",()=>selectGroup(g,"view")))));
                    foot.append(pager(r,n=>{page=n;load()},n=>{size=n;page=1;load()}));
                }catch(e){if(v===seq&&holder.isConnected){clear(list);list.append(info(e.message),button("Thử lại",()=>load()));}}
                finally{if(v===seq)list.removeAttribute("aria-busy");}
                return;
            }
            list.removeAttribute("aria-busy");
            const all=[...source.values()].filter(p=>(!groupIds||groupIds.has(p.id))&&Org.matchesPerson(p,org.params())&&personLabel(p).toLocaleLowerCase("vi").includes(needle));
            const max=Math.max(1,Math.ceil(all.length/size));page=Math.max(1,Math.min(page,max));
            const visible=all.slice((page-1)*size,page*size);
            const pageAll=check("Chọn tất cả trên trang hiện tại",visible.length>0&&visible.every(p=>result.has(p.id)),e=>{visible.forEach(p=>e.target.checked?result.add(p.id):result.delete(p.id));load();});
            list.append(pageAll);
            if(!visible.length)list.append(empty("Không tìm thấy khách mời hợp lệ của sự kiện."));
            for(const p of visible)list.append(check(identityName(p),result.has(p.id),e=>{e.target.checked?result.add(p.id):result.delete(p.id);updateCount();pageAll.querySelector("input").checked=visible.every(x=>result.has(x.id));},false,[p.position,p.organization,p.unit,p.department].filter(Boolean).join(" · ")));
            foot.append(pager({page,page_size:size,total_records:all.length,total_pages:max,has_next:page<max},n=>{page=n;load()},n=>{size=n;page=1;load()}));
        }
        search.addEventListener("input",()=>{if(!groupView())load(true);});
        search.addEventListener("keydown",e=>{if(e.key==="Enter"){e.preventDefault();load(true);}});
        load();
    }
    function mealEditor({eventMetadata,guestIds,resolvePeople,changed=()=>U.setDirty(true)}){
        const entries=[];
        let currentIds=[],currentIdSet=new Set(),choosing=false;
        const area=el("div",{}), errors=el("p",{role:"status","aria-live":"polite"}), add=button("＋ Thêm bữa cơm",()=>addEntry());
        function addEntry(){
            if(entries.length>=20){U.localStatus(errors,"Tối đa 20 bữa cơm trong một lần tạo.",true);return;}
            const entry={guests:new Set(currentIds),allGuests:true,notify:new Set(currentIds),notifyAll:true,notifyEnabled:true,notifyOnOpen:true,times:[],touched:new Set()};
            const fields={
                title:input("title","",{maxlength:140,required:true}),
                organizer_agency:el("input",{name:"organizer_agency",type:"hidden"}),
                meal_period:select("meal_period",[["Sáng","Sáng"],["Trưa","Trưa"],["Tối","Tối"]],"Trưa"),
                venue:input("venue","",{maxlength:140,required:true}),
                venue_category:select("venue_category",[["Kitchen","Tại bếp"],["External","Ngoài bếp"]],"Kitchen"),
                meal_starts_on:input("meal_starts_on","",{type:"datetime-local",step:1,required:true}),
                meal_ends_on:input("meal_ends_on","",{type:"datetime-local",step:1,required:true}),
                registration_starts_on:input("registration_starts_on","",{type:"datetime-local",step:1}),
                deadline:input("deadline","",{type:"datetime-local",step:1,required:true}),
                open_registration:el("input",{type:"checkbox",name:"open_registration"})
            };
            const organizerArea=el("div",{});
            let selector, inheritedKey="";
            function updateOrganizer(id,label){
                if(entry.touched.has("organizer_agency"))return;
                const key=JSON.stringify([id,label]);
                if(key===inheritedKey)return;
                inheritedKey=key;
                selector?.destroy();
                selector=Org.create({levels:[{key:"organizer",label:"Đơn vị tổ chức *"}],getOptions:orgOptions,
                    initial:{organizer:{id,label:id?label:"",legacy:""}},
                    onChange:values=>{fields.organizer_agency.value=values.organizer.id;entry.touched.add("organizer_agency");changed();}});
                fields.organizer_agency.value=id;
                organizerArea.replaceChildren(selector.node,fields.organizer_agency);
            }
            entry.updateOrganizer=updateOrganizer;
            for(const k of ["title","organizer_agency","venue"])for(const event of ["input","change"])fields[k].addEventListener(event,()=>entry.touched.add(k));
            const number=el("h2",{}),counts=el("strong",{}),noticeCount=el("span",{class:"ev-subtle"}),noticeAll=el("input",{type:"checkbox"}),noNotice=el("input",{type:"checkbox"}),onOpen=el("input",{type:"checkbox",checked:true}),scheduleHint=el("p",{class:"ev-subtle"}),timeArea=el("div",{});
            entry.fields=fields;entry.number=number;
            function sync(){
                if(entry.allGuests)entry.guests=new Set(currentIds);
                else for(const id of entry.guests)if(!currentIdSet.has(id))entry.guests.delete(id);
                for(const id of entry.notify)if(!entry.guests.has(id))entry.notify.delete(id);
                if(entry.notifyAll)for(const id of entry.guests)entry.notify.add(id);
                counts.textContent=entry.guests.size+"/"+currentIds.length+" khách mời sự kiện";
                noticeCount.textContent=entry.notifyEnabled?entry.notify.size+"/"+entry.guests.size+" người nhận thông báo Zalo":"Không gửi thông báo Zalo";
                noNotice.checked=!entry.notifyEnabled;noticeAll.checked=entry.notifyAll;
                const opens=fields.open_registration.checked;
                onOpen.checked=entry.notifyOnOpen;onOpen.disabled=!entry.notifyEnabled||!opens;
                noticeAll.disabled=chooseNotify.disabled=addNoticeTime.disabled=!entry.notifyEnabled;
                timeArea.querySelectorAll("input,button").forEach(n=>n.disabled=!entry.notifyEnabled);
                scheduleHint.textContent=!entry.notifyEnabled?"Đã chọn không gửi thông báo.":opens&&entry.notifyOnOpen?"Khi mở đăng ký: hệ thống xác định giờ gửi; có thể thêm mốc khác.":"Chọn mốc gửi hoặc bật mở đăng ký và chọn Khi mở đăng ký.";
            }
            noticeAll.onchange=()=>{entry.notifyAll=noticeAll.checked;entry.notify.clear();sync();changed();};
            noNotice.onchange=()=>{entry.notifyEnabled=!noNotice.checked;sync();changed();};
            onOpen.onchange=()=>{entry.notifyOnOpen=onOpen.checked;sync();changed();};
            fields.open_registration.addEventListener("change",()=>{sync();changed();});
            async function choosePeople(onlyNotify){
                if(choosing||(onlyNotify&&!entry.notifyEnabled))return;
                choosing=true;
                try{
                    const before=JSON.stringify(currentIds);
                    const people=await resolvePeople([...currentIds]);
                    if(!block.isConnected||block.closest("[hidden]")||before!==JSON.stringify(currentIds))return;
                    if(people.length!==currentIds.length)throw new U.RequestError("Danh sách khách mời đã thay đổi. Vui lòng kiểm tra lại.",true);
                    peopleDialog(onlyNotify?"Chọn người nhận thông báo bữa cơm":"Điều chỉnh người mời bữa cơm",
                        onlyNotify?people.filter(p=>entry.guests.has(p.id)):people,onlyNotify?entry.notify:entry.guests,result=>{
                            if(onlyNotify){entry.notify=result;entry.notifyAll=result.size===entry.guests.size&&result.size>0;}
                            else{entry.guests=result;entry.allGuests=result.size===currentIds.length;}
                            sync();changed();
                        });
                }catch(e){if(block.isConnected)U.localStatus(errors,e.message,true);}
                finally{choosing=false;}
            }
            const selectGuests=()=>choosePeople(false),selectNotify=()=>choosePeople(true);
            const chooseNotify=button("Chọn từng người nhận",selectNotify),addNoticeTime=button("＋ Thêm mốc khác",()=>addTime());
            function addTime(){
                if(!entry.notifyEnabled)return;
                if(entry.times.length+(fields.open_registration.checked&&entry.notifyOnOpen?1:0)>=20){U.localStatus(errors,"Tối đa 20 mốc thông báo cho mỗi bữa.",true);return;}
                const n=input("notify_time","",{type:"datetime-local",step:1,required:true});
                const row=el("div",{class:"ev-actions"},field("Thời điểm gửi",n),button("Bỏ mốc",()=>{entry.times=entry.times.filter(x=>x!==n);row.remove();changed();}));
                entry.times.push(n);timeArea.append(row);sync();changed();
            }
            const block=card("",number,el("div",{class:"ev-grid"},field("Tên bữa cơm *",fields.title),organizerArea,
                field("Bữa ăn",fields.meal_period),field("Địa điểm *",fields.venue),field("Phân loại địa điểm",fields.venue_category),
                field("Bắt đầu ăn *",fields.meal_starts_on),field("Kết thúc ăn *",fields.meal_ends_on),
                field("Bắt đầu nhận đăng ký (nếu có)",fields.registration_starts_on),field("Hạn đăng ký *",fields.deadline)),
                el("div",{class:"ev-summary"},counts,button("Điều chỉnh danh sách mời",selectGuests)),
                el("label",{class:"ev-person"},fields.open_registration,el("span",{},"Mở đăng ký sau khi tạo bữa cơm","")),
                el("h3",{},"Thông báo Zalo"),el("label",{class:"ev-person"},noNotice,el("span",{},"Không gửi thông báo Zalo")),
                el("label",{class:"ev-person"},noticeAll,el("span",{},"Gửi cho toàn bộ khách mời bữa cơm",noticeCount)),chooseNotify,
                el("label",{class:"ev-person"},onOpen,el("span",{},"Khi mở đăng ký")),scheduleHint,timeArea,addNoticeTime,
                actions(button("Bỏ bữa chưa lưu",()=>{if(entries.length===1){U.localStatus(errors,"Cần ít nhất một bữa cơm.",true);return;}if(window.confirm("Bỏ bữa cơm chưa lưu này?")){entries.splice(entries.indexOf(entry),1);block.remove();renumber();changed();}})));
            entry.block=block;entry.sync=sync;
            entries.push(entry);area.append(block);renumber();refresh();if(entries.length>1)changed();
        }
        function renumber(){entries.forEach((e,i)=>e.number.textContent="Bữa cơm "+(i+1));}
        function refresh(){
            currentIdSet=new Set(guestIds());currentIds=[...currentIdSet];
            const meta=eventMetadata();
            for(const e of entries){
                if(!e.touched.has("title"))e.fields.title.value=String(meta.title||"").slice(0,140);
                if(!e.touched.has("venue"))e.fields.venue.value=String(meta.venue||"").slice(0,140);
                e.updateOrganizer(String(meta.organizer_agency||""),String(meta.organizer||""));
                e.sync();
            }
        }
        function payload(){
            if(choosing)throw new U.RequestError("Vui lòng chờ tải danh sách khách mời.",true);
            refresh();
            if(!entries.length)throw new U.RequestError("Cần ít nhất một bữa cơm.",true);
            return entries.map(e=>{
                for(const n of Object.values(e.fields))if(n.reportValidity&&!n.reportValidity())throw new U.RequestError("Kiểm tra các trường bắt buộc của bữa cơm.",true);
                const f=e.fields, val=k=>f[k].value.trim();
                if(!val("title")||!val("organizer_agency")||!val("venue")||!val("meal_starts_on")||!val("meal_ends_on")||!val("deadline")
                    ||val("meal_starts_on")>=val("meal_ends_on")||val("deadline")>val("meal_ends_on")||
                    (val("registration_starts_on")&&val("registration_starts_on")>=val("deadline")))
                    throw new U.RequestError("Kiểm tra thời gian bữa ăn và hạn đăng ký.",true);
                if(!e.guests.size)throw new U.RequestError("Chọn ít nhất một khách mời cho từng bữa.",true);
                const times=e.notifyEnabled?e.times.map(n=>n.value):[];
                const notifyIds=e.notifyEnabled?[...e.notify].filter(id=>e.guests.has(id)):[];
                const notifyOnOpen=e.notifyEnabled&&e.notifyOnOpen&&f.open_registration.checked;
                if(e.notifyEnabled&&!notifyIds.length)throw new U.RequestError("Chọn người nhận hoặc đánh dấu Không gửi thông báo Zalo.",true);
                if(e.notifyEnabled&&!notifyOnOpen&&!times.length)throw new U.RequestError("Chọn mốc gửi hoặc mở đăng ký và chọn Khi mở đăng ký; nếu không gửi, hãy đánh dấu Không gửi thông báo Zalo.",true);
                if(times.some(v=>!v||v>=val("deadline")||v>val("meal_starts_on")||(val("registration_starts_on")&&v<val("registration_starts_on"))))throw new U.RequestError("Mốc thông báo phải trong thời gian nhận đăng ký, trước hạn đăng ký và không sau giờ bắt đầu bữa ăn.",true);
                if(new Set(times).size+(notifyOnOpen?1:0)>20)throw new U.RequestError("Tối đa 20 mốc thông báo cho mỗi bữa.",true);
                return {title:val("title"),organizer_agency:val("organizer_agency"),meal_period:val("meal_period"),venue:val("venue"),venue_category:val("venue_category"),
                    meal_starts_on:val("meal_starts_on"),meal_ends_on:val("meal_ends_on"),registration_starts_on:val("registration_starts_on")||null,deadline:val("deadline"),
                    guest_ids:[...e.guests],notify_ids:notifyIds,notify_times:[...new Set(times)],notify_on_open:notifyOnOpen,open_registration:f.open_registration.checked};
            });
        }
        const node=el("div",{},area,actions(add),errors);
        node.addEventListener("input",changed);
        refresh();addEntry();
        return {node,payload,refresh,count:()=>entries.length};
    }
    async function create(eventId,onSaved,onCancel){
        if(!U.admin)return;
        const token=U.start();
        U.status("Đang tải sự kiện và danh sách khách mời…");
        let event,guests;
        try{
            [event,guests]=await Promise.all([U.call("event_detail",{event_id:eventId}),U.call("event_meal_candidates",{event_id:eventId})]);
            if(!U.alive(token))return;
            if(!event.can_edit_basic||event.state==="Ended")throw new U.RequestError("Bạn không có quyền tạo thêm bữa cơm cho sự kiện này.",true);
            if(!Array.isArray(guests.items)||!guests.items.length)throw new U.RequestError("Chưa có khách mời hợp lệ để tạo bữa cơm.",true);
        }catch(e){if(U.alive(token)){U.show(el("div",{},title("Tạo cơm hội nghị",""),info(e.message),button("Quay lại sự kiện",onCancel)));U.status("");}return;}
        const allGuests=guests.items,allIds=allGuests.map(p=>p.id);
        const editor=mealEditor({eventMetadata:()=>event,guestIds:()=>allIds,resolvePeople:async()=>allGuests});
        let requestId=crypto.randomUUID(),locked=null,ambiguous=false,form;
        const errors=el("p",{role:"status","aria-live":"polite"}),save=button("Lưu các bữa cơm",()=>submit(),true);
        async function submit(){
            try{
                const body=locked||{event_id:eventId,request_id:requestId,meals:editor.payload()};
                const confirm=button(ambiguous?"Thử lại cùng yêu cầu":"Xác nhận lưu",()=>U.guarded(confirm,async()=>{
                    locked=body;
                    try{
                        const r=await U.call("create_meals",locked,{write:true});
                        if(!U.alive(token))return;
                        locked=null;U.closeModal(true);U.setDirty(false);U.status("Đã tạo "+r.items.length+" bữa cơm hội nghị.");onSaved(eventId);
                    }catch(e){
                        if(e.definitive&&!ambiguous){locked=null;requestId=crypto.randomUUID();}
                        else{ambiguous=true;form.querySelectorAll("input,select,button").forEach(n=>{if(n!==save)n.disabled=true});save.textContent="Kiểm tra / thử lại cùng yêu cầu";}
                        throw e;
                    }
                },m.errors),true);
                const m=U.modal("Rà soát các bữa cơm",el("div",{},body.meals.map(m=>card(m.title,deflist([["Khách mời",m.guest_ids.length],["Người nhận thông báo",m.notify_ids.length],["Lịch thông báo",m.notify_on_open?"Khi mở đăng ký"+(m.notify_times.length?" + "+m.notify_times.length+" mốc khác":""):m.notify_times.length?m.notify_times.length+" mốc":"Không gửi"],["Hạn đăng ký",date(m.deadline)]]))),
                    info(ambiguous?"Yêu cầu trước chưa có kết quả xác nhận. Thử lại đúng danh sách bữa đã gửi.":"Danh sách mời của từng bữa độc lập với sự kiện. Không thay thế hoặc xóa danh sách khách mời sự kiện.")),actions(button("Quay lại",U.closeModal),confirm));
            }catch(e){U.localStatus(errors,e.message,true);}
        }
        form=el("div",{},title("Tạo cơm hội nghị","",button("Quay lại sự kiện",onCancel)),card("Sự kiện liên kết",
            el("h3",{},event.title),deflist([["Đơn vị tổ chức",event.organizer||"-"],["Địa điểm",event.venue||"-"],["Thời gian",date(event.starts_on)+" – "+date(event.ends_on)],["Khách mời sự kiện",allIds.length]]),
            info("Mặc định mời toàn bộ khách mời sự kiện; có thể chọn riêng cho từng bữa.")),editor.node,errors,el("div",{class:"ev-footer"},actions(button("Hủy",onCancel),save)));
        form.addEventListener("input",()=>U.setDirty(true));
        U.show(form);U.setDirty(false);U.status("");
    }
    function assigned(eventId){
        if(!U.kitchen)return;
        const token=U.start();
        U.show(el("div",{},title("Bữa cơm hội nghị được giao","",U.link("Báo cáo cơm hội nghị","/bao-cao-su-kien"),U.link("Cơm hội nghị","/com-hoi-nghi")),
            list({id:eventId,can_edit_basic:false},token,null,true)));
    }
    window.VPTUTQEventMeals=Object.freeze({list,create,assigned,mealEditor});
})();
