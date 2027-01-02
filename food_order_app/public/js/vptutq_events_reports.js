/* Role-scoped report and personal history website screens. */
(function(){
    "use strict";
    const U=window.VPTUTQEvents;
    const Org=window.VPTUTQOrgSelector;
    const orgOptions=params=>U.call("org_options",params);
    const personOrg=p=>["agency","unit","department","position"].map(k=>Org.metadata(p,k)).filter(v=>v!=="—").join(" · ")||"—";
    function personCell(p){const name=p.display_name||window.VPTUTQUI?.personName?.(p)||"Chưa có họ tên";return p.recorded_name_if_different?el("div",{},name,el("small",{},"Tên khi mời: "+p.recorded_name_if_different)):name;}
    if(!U||!["reports","history"].includes(U.page))return;
    const {el,clear,button,actions,title,card,field,input,select,check,badge,info,empty,table,pager,metrics,date,responseBadge}=U;
    const SIZE=25;
    const EXPORTS={event:"vptutq-bao-cao-su-kien.xlsx",meal:"vptutq-bao-cao-com-hoi-nghi.xlsx",combined:"vptutq-bao-cao-tong-hop.xlsx"};
    const labels={event:"Báo cáo sự kiện",meal:"Báo cáo cơm hội nghị",combined:"Tổng hợp sự kiện và cơm hội nghị"};
    const nullText=v=>v===null||v===undefined||v===""?"—":String(v);
    const loc={Kitchen:"Tại bếp",External:"Ngoài bếp"};
    const responses=[["all","Tất cả"],["Pending","Chưa phản hồi"],["Attend","Tham dự"],["Absent","Không tham dự"],["Substitute","Dự thay"]];
    const reg={Registered:"Đã đăng ký",Declined:"Không đăng ký",Pending:"Chưa đăng ký"};
    const dateField=name=>input(name,"",{type:"date"});
    // No free-form opaque IDs, only bound selections from actual authorized lists.
    function choose(kind,currently,onSelect){
        let mode=kind==="group"?"mine":kind==="event"?"all":"";
        let q="",page=1,seq=0,size=SIZE;
        const shell=el("div",{}),area=el("div",{});
        const guestOrg=kind==="guest"?Org.filter({getOptions:orgOptions,onChange:()=>{page=1;load();}}):null;
        const search=input("query","",{maxlength:120,placeholder:kind==="group"?"Tên nhóm":kind==="event"?"Tên sự kiện hoặc đơn vị":"Họ tên, đơn vị"});
        const modeSelect=kind==="group"?select("mode",[["mine","Nhóm của tôi"],["shared","Nhóm dùng chung"]],mode):null;
        shell.append(el("div",{class:"ev-filter"},modeSelect?field("Danh mục",modeSelect):null,field("Tìm kiếm",search),button("Tìm",()=>{q=search.value.trim();page=1;mode=modeSelect?modeSelect.value:mode;load();})),guestOrg?.node,area);
        if(modeSelect)modeSelect.addEventListener("change",()=>{mode=modeSelect.value;page=1;load();});
        const m=U.modal(kind==="group"?"Chọn nhóm khách mời":kind==="event"?"Chọn sự kiện":kind==="creator"?"Chọn người tạo sự kiện":"Chọn khách mời trong lịch sử",shell,actions(button("Bỏ lựa chọn",()=>{onSelect(null);U.closeModal();}),button("Đóng",U.closeModal)));
        async function load(){
            const n=++seq;area.setAttribute("aria-busy","true");
            try{
                let result;
                if(kind==="group")result=await U.call("groups",{tab:mode,search:q,page,page_size:size});
                else if(kind==="event")result=await U.call("list_events",{owner:"all",search:q,page,page_size:size});
                else result=await U.call("filter_options",{option:kind,search:q,page,page_size:size,...(guestOrg?guestOrg.params():{})});
                if(n!==seq||!area.isConnected)return;
                page=result.page;clear(area);
                if(!result.items.length)area.append(empty());
                for(const item of result.items){
                    let name=kind==="group"||kind==="event"?item.title:item.display_name||window.VPTUTQUI?.personName?.(item)||"Chưa có họ tên";
                    const sub=kind==="group"?((item.own?"Nhóm của tôi":"Nhóm dùng chung")+" · "+item.member_count+" thành viên"):
                        kind==="event"?[item.organizer,date(item.starts_on)].filter(Boolean).join(" · "):kind==="guest"?personOrg(item):[item.position,item.organization,item.department].filter(Boolean).join(" · ");
                    area.append(el("div",{class:"ev-summary"},el("div",{},el("strong",{},name),el("p",{class:"ev-subtle"},sub)),
                        button(currently&&currently.id===item.id?"Đã chọn":"Chọn",()=>{onSelect({id:item.id,label:name});U.closeModal();},false)));
                }
                area.append(pager(result,p=>{page=p;load()},n=>{size=n;page=1;load()}));
            }catch(e){if(n===seq)U.localStatus(m.errors,e.message,true);}
            finally{if(n===seq)area.removeAttribute("aria-busy")}
        }
        load();
    }
    function reports(){
        if(!U.admin&&!U.kitchen){U.show(info("Bạn không có quyền xem báo cáo."));return;}
        let kind=U.kitchen?"meal":"event";
        const token=U.start(),tabrow=el("div",{}),results=el("section",{}),status=el("p",{role:"status","aria-live":"polite"});
        const start=dateField("start"),end=dateField("end"),search=input("search","",{maxlength:120,placeholder:"Tìm sự kiện, đơn vị hoặc khách mời"});
        const scope=select("scope",[["all","Tất cả sự kiện"],["mine","Do tôi tạo"],["others","Quản trị khác"]],"all");
        const response=select("response",responses,"all");
        const selected={creator:null,event:null,guest:null,group:null};
        function chooser(label,key,type){
            const value=el("span",{class:"ev-subtle"},"Tất cả");
            const pick=button("Chọn",()=>choose(type,selected[key],v=>{selected[key]=v;value.textContent=v?v.label:"Tất cả";}));
            return el("div",{class:"ev-field"},el("span",{},label),actions(value,pick,button("Bỏ",()=>{selected[key]=null;value.textContent="Tất cả";})));
        }
        const selectedControls=U.admin?[chooser("Người tạo","creator","creator"),chooser("Sự kiện","event","event"),chooser("Khách mời","guest","guest"),chooser("Nhóm khách mời","group","group"),field("Phản hồi",response)]:[];
        const org=U.admin?Org.filter({getOptions:orgOptions}):null;
        const doSearch=button("Xem báo cáo",()=>apply(),true);
        const filter=card("",el("div",{class:"ev-filter"},field("Từ ngày",start),field("Đến ngày",end),field("Tìm kiếm",search),
            U.admin?field("Người tạo / phạm vi",scope):null,selectedControls,actions(doSearch)),org?.node);
        U.show(el("div",{},title("Báo cáo, thống kê",""),tabrow,filter,status,results));
        let applied=null,seq=0,size=SIZE;
        function currentFilters(){
            if(start.value&&end.value&&start.value>end.value)throw new U.RequestError("Ngày kết thúc phải từ ngày bắt đầu trở đi.",true);
            return {kind,scope:U.admin?scope.value:"all",creator_id:U.admin?selected.creator?.id||"":"",
                event_id:U.admin?selected.event?.id||"":"",guest_id:U.admin?selected.guest?.id||"":"",
                group_id:U.admin?selected.group?.id||"":"",response:U.admin?response.value:"all",start:start.value,end:end.value,search:search.value.trim(),...(org?org.params():{})};
        }
        function apply(){
            try{applied=currentFilters();load(1);}catch(e){U.localStatus(status,e.message,true);}
        }
        function tab(){
            clear(tabrow);
            if(U.admin)tabrow.append(U.tabs(Object.entries(labels),kind,v=>{kind=v;tab();apply();}));
        }
        async function load(page){
            const id=++seq;results.setAttribute("aria-busy","true");
            U.localStatus(status,"Đang tổng hợp dữ liệu…");
            const used={...applied};
            try{
                const r=await U.call("report",{...used,page,page_size:size});
                if(!U.alive(token)||seq!==id)return;
                clear(results);results.append(renderReport(r,used,()=>load(1)),pager(r,n=>load(n),n=>{size=n;load(1)}));
                U.localStatus(status,"");
            }catch(e){if(U.alive(token)&&seq===id){clear(results);results.append(info(e.message),button("Thử lại",()=>load(page)));U.localStatus(status,"",false);}}
            finally{if(seq===id)results.removeAttribute("aria-busy");}
        }
        function renderReport(r,used){
            const sm=r.summary||{};
            const exportBtn=button("Xuất Excel",()=>U.guarded(exportBtn,async()=>{
                // Export exactly the applied request, never unsubmitted filter form values.
                const blob=await U.call("export_report",used,{write:true,download:true});
                U.saveBlob(blob,EXPORTS[used.kind]);U.localStatus(status,"Đã tải báo cáo Excel.");
            },status),true);
            const cards=[];
            if(used.kind!=="meal")cards.push(["Sự kiện",sm.event_count],["Khách được mời",sm.event_invited_count],["Tham dự (phản hồi)",sm.event_attend_count],
                ["Không tham dự",sm.event_absent_count],["Dự thay",sm.event_substitute_count],["Chưa phản hồi",sm.event_pending_count]);
            if(used.kind!=="event")cards.push(["Bữa cơm",sm.meal_count],["Được mời ăn",sm.meal_invited_count],["Đăng ký ăn",sm.meal_registered_count],
                ["Suất đã chốt",sm.meal_closed_count],["Suất phục vụ thực tế",sm.served_count],["Bữa tại bếp",sm.meal_kitchen_count],["Bữa ngoài bếp",sm.meal_external_count]);
            const head=title(labels[used.kind],"Số liệu theo bộ lọc đã áp dụng · "+nullText(r.total_rows)+" dòng");
            const reportEntries=used.kind==="event"?(used.event_id?[{target:{kind:"event",event_id:used.event_id},status}]:[]):r.items.filter(p=>p.conference_id&&p.meal_id).map(p=>({label:p.conference_name||"Bữa cơm hội nghị",target:{kind:"meal",conference_id:p.conference_id,meal_id:p.meal_id},status}));
            const filterSummary=el("p",{class:"ev-subtle"},"Kỳ: "+(used.start?date(used.start):"Tất cả")+" – "+(used.end?date(used.end):"Tất cả")+
                (used.search?" · Từ khóa: "+used.search:""));
            let detail;
            if(used.kind==="event")detail=table("Báo cáo sự kiện",["Sự kiện","Khách mời","Chức vụ / Đơn vị","Phản hồi","Dự thay","Thời điểm","Có mặt thực tế"],
                r.items.map(p=>[el("div",{},el("strong",{},p.title),el("small",{},p.event_code),el("small",{},date(p.starts_on))),personCell(p),
                    personOrg(p),responseBadge(p.response_state),
                    [p.substitute_name,p.substitute_organization].filter(Boolean).join(" · ")||"—",date(p.responded_on),nullText(p.actual_attendance)]));
            else {
                const combined=used.kind==="combined";
                const heads=["Sự kiện","Bữa cơm","Địa điểm / Loại","Giờ ăn","Mời","Đăng ký","Chốt","Trạng thái phục vụ","Phục vụ thực tế"];
                if(combined)heads.push("Phản hồi sự kiện");
                heads.push("Danh sách khách mời");
                detail=table(labels[used.kind],heads,r.items.map(p=>{
                    const values=[el("div",{},el("strong",{},p.title),el("small",{},p.event_code)),
                        p.conference_name||"—",[loc[p.venue_category],p.venue].filter(Boolean).join(" · ")||"—",date(p.meal_starts_on),
                        nullText(p.invited_count),nullText(p.registered_count),nullText(p.closed_count),p.service_status||"—",nullText(p.served_count)];
                    if(combined)values.push(el("div",{},el("small",{},"Mời: "+nullText(p.event_invited_count)),el("small",{},"Tham dự: "+nullText(p.event_attend_count)),el("small",{},"Không tham dự: "+nullText(p.event_absent_count)),el("small",{},"Dự thay: "+nullText(p.event_substitute_count)),el("small",{},"Chưa phản hồi: "+nullText(p.event_pending_count))));
                    values.push(p.conference_id&&p.meal_id?actions(button("Xem khách mời",()=>mealRoster(p,used)),U.kitchen&&p.event_id?U.link("Bữa được giao","/su-kien?view=assigned-meals&event="+encodeURIComponent(p.event_id)):null):"—");
                    return values;
                }));
            }
            return card("",head,filterSummary,el("section",{class:"vpt-report-export","aria-label":"Xuất Excel theo bộ lọc"},el("h3",{},"Xuất Excel theo bộ lọc"),exportBtn),U.officialReportPanel(reportEntries),U.admin?info(used.kind==="event"&&!used.event_id?"Chọn một sự kiện để xuất mẫu tổng hợp hoặc chi tiết. Xuất Excel hiện có vẫn theo bộ lọc.":"Xuất tổng hợp hoặc chi tiết theo mẫu lấy toàn bộ danh sách của sự kiện hoặc bữa được chọn, theo nhóm hiện tại có quyền xem. Xuất Excel hiện có vẫn theo bộ lọc.") :null,r.group_basis_label?el("p",{class:"ev-subtle"},r.group_basis_label):null,
                r.date_basis_label?el("p",{class:"ev-subtle"},r.date_basis_label):null,
                r.measurement_note?info(r.measurement_note):null,metrics(cards),detail,info("Dấu —: chưa có số liệu thực tế hoặc không áp dụng. Phản hồi, đăng ký và phục vụ là các dữ liệu riêng."));
        }
        tab();apply();
    }
    function mealRoster(meal,filters){
        let page=1,seq=0,size=SIZE;
        const holder=el("div",{});
        let rosterFilters={};const org=Org.filter({getOptions:orgOptions,onChange:params=>{rosterFilters=params;page=1;load();}});
        const m=U.modal("Khách mời bữa cơm: "+(meal.conference_name||"Bữa cơm hội nghị"),el("div",{},
            el("p",{class:"ev-subtle"},(meal.title||"")+" · "+date(meal.meal_starts_on)),
            info("Đăng ký hiện tại và trạng thái tại thời điểm chốt được hiển thị riêng. Trạng thái phục vụ của bữa không đồng nghĩa từng người đã ăn."),org.node,holder),button("Đóng",U.closeModal));
        async function load(){
            const id=++seq;holder.setAttribute("aria-busy","true");
            try{
                const r=await U.call("meal_guests",{...filters,...rosterFilters,conference_id:meal.conference_id,meal_id:meal.meal_id,page,page_size:size});
                if(id!==seq||!holder.isConnected)return;
                page=r.page;clear(holder);
                holder.append(table("Khách mời từng bữa",["Khách mời","Chức vụ / Đơn vị","Đăng ký hiện tại","Tại thời điểm chốt","Phản hồi lúc","Trạng thái phục vụ bữa","Phục vụ thực tế"],
                    r.items.map(p=>[personCell(p),personOrg(p),
                        reg[p.registration_state]||"—",reg[p.closed_registration_state]||"—",date(p.responded_on),p.service_status||"—",nullText(p.actual_served)])),
                    pager(r,n=>{page=n;load()},n=>{size=n;page=1;load()}));
            }catch(e){if(id===seq)U.localStatus(m.errors,e.message,true);}
            finally{if(id===seq)holder.removeAttribute("aria-busy");}
        }
        load();
    }
    function historyPage(){
        const token=U.start(),body=el("div",{}),tabrow=el("div",{}),start=dateField("start"),end=dateField("end");
        let kind="event",seq=0,size=SIZE;
        const f=card("",el("div",{class:"ev-filter"},field("Từ ngày",start),field("Đến ngày",end),button("Tìm kiếm",()=>load(1),true)));
        U.show(el("div",{class:"ev-guest"},title("Lịch sử cá nhân",""),tabrow,f,body));
        function tab(){clear(tabrow);tabrow.append(U.tabs([["event","Sự kiện"],["meal","Bữa cơm hội nghị"]],kind,v=>{kind=v;tab();load(1)}));}
        async function load(page){
            if(start.value&&end.value&&start.value>end.value){U.status("Ngày kết thúc phải từ ngày bắt đầu trở đi.",true);return;}
            const id=++seq,used=kind;body.setAttribute("aria-busy","true");
            try{
                const r=await U.call("personal_history",{kind:used,start:start.value,end:end.value,page,page_size:size});
                if(!U.alive(token)||id!==seq)return;
                clear(body);
                if(!r.items.length)body.append(empty("Chưa có lịch sử trong thời gian đã chọn."));
                for(const p of r.items){
                    if(used==="event"){
                        const href="/su-kien?event="+encodeURIComponent(p.event_id);
                        body.append(card(p.title||"Sự kiện",el("p",{class:"ev-subtle"},date(p.starts_on)+" – "+date(p.ends_on)),
                            p.withdrawn===true?badge(p.history_state||"Lời mời đã rút",""):responseBadge(p.response_state),
                            p.withdrawn===true?info("Lời mời đã được rút. Chỉ xem thông tin lịch sử."+(p.withdrawn_on?" Thời điểm: "+date(p.withdrawn_on):"")):null,
                            def(p),U.historyEventOpen(p)?actions(U.link("Xem giấy mời",href)):null));
                    }else{
                        const status=reg[p.registration_state]||"Chưa có thông tin";
                        body.append(card(p.conference_name||"Bữa cơm hội nghị",el("p",{class:"ev-subtle"},[p.meal_period,date(p.meal_starts_on||p.meal_date)].filter(Boolean).join(" · ")),badge(status,p.registration_state==="Registered"?"ok":""),
                            defMeal(p),U.historyMealTarget(p)?actions(button("Xem đăng ký cơm",()=>U.enterConference(p.conference_id,U.historyMealTarget(p)))):
                                p.conference_status==="Bản nháp"?info("Bữa cơm chưa công bố. Chỉ xem thông tin lịch sử."):null));
                    }
                }
                body.append(pager(r,n=>load(n),n=>{size=n;load(1)}));U.status("");
            }catch(e){if(U.alive(token)&&id===seq){clear(body);body.append(info(e.message),button("Thử lại",()=>load(page)));}}
            finally{if(id===seq)body.removeAttribute("aria-busy")}
        }
        const def=p=>U.deflist([["Hạn xác nhận",date(p.response_deadline)],["Phản hồi",U.responseNames[p.response_state]||"—"],["Thời điểm phản hồi",date(p.responded_on)],["Tham dự thực tế",nullText(p.actual_attendance)]]);
        const defMeal=p=>U.deflist([["Sự kiện liên quan",p.title||"—"],["Địa điểm",p.venue],["Hạn đăng ký",date(p.deadline)],["Thời điểm phản hồi",date(p.responded_on)],["Phục vụ thực tế",nullText(p.actual_served)]]);
        tab();load(1);
    }
    if(U.page==="reports")reports();
    else historyPage();
})();
