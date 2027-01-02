/* Scoped production notification history: planning, actual attempts and OA verification remain distinct. */
(function(){
    "use strict";
    const U=window.VPTUTQEvents;
    if(!U || U.page!=="events" || (!U.admin&&!U.kitchen))return;
    const {el,clear,button,actions,field,input,select,badge,info,empty,table,pager,deflist}=U;
    const PAGE_SIZE=25;
    const MILESTONES=[["all","Tất cả mốc"],["creation","Ngay khi tạo sự kiện"],["before_24h","Trước khi bắt đầu 24 giờ"],["before_1h","Trước khi bắt đầu 01 giờ"],["start","Khi sự kiện bắt đầu"],["end","Khi sự kiện kết thúc"]];
    const PURPOSES={Invitation:"Giấy mời",Reminder:"Nhắc xác nhận",Recap:"Tổng hợp người tạo",Status:"Thông báo trạng thái","Meal reminder":"Nhắc đăng ký bữa cơm"};
    const EVENT_KINDS=[["all","Tất cả nhóm người nhận"],["Guest","Khách mời"],["Creator","Người tạo"]];
    const EVENT_PURPOSES=[["all","Tất cả mục đích"],["Invitation",PURPOSES.Invitation],["Reminder",PURPOSES.Reminder],["Status",PURPOSES.Status],["Recap",PURPOSES.Recap]];
    const DATE_BASES=[["planned","Dự kiến gửi"],["evaluated","Đánh giá mốc"],["attempted","Thử gửi tin thực tế"],["accepted","OA tiếp nhận"],["verified","Xác minh thành công"]];
    const MILESTONE_LABELS=Object.fromEntries(MILESTONES);
    const STATES=[["all","Tất cả trạng thái"],["Planned","Chờ đến mốc"],["Needs review","Cần đối soát"],["Sending","Đang xử lý"],["Sent","Ghi nhận gửi (xem xác minh)"],["Failed","Gửi lỗi xác nhận"],["Cancelled","Đã hủy lịch gửi"],["Not sent","Không thực hiện gửi"],["Pending verification","Chờ xác minh"]];
    const VERIFICATIONS=[["all","Tất cả kết quả xác minh"],["Not evaluated","Chưa đánh giá mốc"],["Not attempted","Chưa có lần gửi"],["Unconfigured","OA chưa cấu hình / chưa khả dụng"],["Failed confirmed","Gửi lỗi xác nhận"],["Unknown","Chưa rõ kết quả — cần đối soát"],["OA accepted unverified","OA tiếp nhận — chưa xác minh"],["Verified success","Gửi thành công đã xác minh"],["Legacy unverified","Ghi nhận gửi cũ — chưa xác minh"]];
    const STATE_LABELS=Object.fromEntries(STATES),VERIFY_LABELS=Object.fromEntries(VERIFICATIONS);
    const PHASES={Evaluation:"Đánh giá mốc",Claim:"Nhận xử lý bước",Result:"Kết quả lần xử lý",Verification:"Đối soát từ OA"};
    const STEPS={summary:"Thông tin sự kiện",invitation_file:"Tệp giấy mời",confirmation:"Nút xác nhận phản hồi",reminder:"Nhắc phản hồi",event_status:"Thông báo trạng thái sự kiện",creator_recap:"Tổng hợp người tạo",meal_reminder:"Thông báo bữa cơm"};
    const STEP_OPTIONS=[["all","Tất cả bước"],...Object.entries(STEPS)];
    const VERIFICATION_BASES={record_and_text:"Đối chiếu đúng bản tin và nội dung văn bản",record_and_text_template_not_exposed:"Đối chiếu bản tin và văn bản; OA không trả chi tiết mẫu nút",record_only_template:"Đối chiếu đúng bản tin mẫu; OA không trả nội dung nút",record_only_attachment:"Đối chiếu đúng bản tin đính kèm; OA không trả dữ liệu tệp"};
    const REASONS={provider_unconfigured:"OA chưa được cấu hình",provider_configuration_unavailable:"Cấu hình OA chưa khả dụng",past_milestone:"Mốc gửi đã qua",cancelled:"Lịch gửi đã hủy",recipient_scope:"Người nhận ngoài phạm vi",recipient_unavailable:"Người nhận không còn khả dụng",provider_rejected:"OA xác nhận từ chối gửi",provider_uncertain:"Chưa xác định kết quả gửi",provider_file_limit:"Tệp vượt giới hạn của OA",provider_text_limit:"Nội dung văn bản vượt giới hạn",provider_action_payload_limit:"Nút xác nhận vượt giới hạn",provider_message_invalid:"Thông tin tin OA cần đối soát",response_window_closed:"Ngoài cửa sổ phản hồi",invalid_notice_context:"Thông tin thông báo không hợp lệ",invalid_progress:"Tiến độ gửi cần đối soát",invitation_not_verified:"Giấy mời trước đó chưa được xác minh",verification_unavailable:"Chưa truy xuất được thông tin xác minh từ OA",verification_transport_unknown:"Kết nối đối soát OA chưa rõ kết quả",verification_invalid_response:"Thông tin OA trả về không hợp lệ",verification_message_not_found:"Không tìm thấy bản tin trong cửa sổ đối soát",verification_window_incomplete:"Cửa sổ truy xuất chưa đầy đủ",verification_ambiguous:"Nhiều bản tin khớp, cần đối soát",verification_recipient_mismatch:"Người nhận không khớp",verification_time_mismatch:"Thời điểm tin không khớp",verification_content_mismatch:"Nội dung tin không khớp",verification_type_mismatch:"Loại tin không khớp"};
    const MISMATCH=new Set(["verification_recipient_mismatch","verification_time_mismatch","verification_content_mismatch","verification_type_mismatch"]);
    const scopeID=v=>typeof v==="string"&&v.length>0&&v.length<=140&&!/[\x00-\x1f\x7f]/.test(v);
    const str=v=>typeof v==="string"?v:"";
    const count=v=>Number.isInteger(v)&&v>=0?v:"—";
    const lookup=(map,key,fallback)=>Object.hasOwn(map,key)?map[key]:fallback;
    Object.assign(REASONS,{gov_no_relevant_reply:"Ch\u01b0a c\u00f3 y\u00eau c\u1ea7u ph\u00f9 h\u1ee3p t\u1eeb ng\u01b0\u1eddi nh\u1eadn",gov_quota_insufficient:"Kh\u00f4ng c\u00f2n \u0111\u1ee7 h\u1ea1n m\u1ee9c mi\u1ec5n ph\u00ed",gov_scope_changed:"Th\u00f4ng tin phi\u00ean ho\u1eb7c quy\u1ec1n ng\u01b0\u1eddi nh\u1eadn \u0111\u00e3 thay \u0111\u1ed5i",gov_request_ambiguous:"Ch\u01b0a x\u00e1c \u0111\u1ecbnh duy nh\u1ea5t phi\u00ean y\u00eau c\u1ea7u",gov_file_acceptance_unverified:"Ch\u01b0a \u0111\u1ed1i so\u00e1t \u0111\u01b0\u1ee3c t\u1ec7p \u0111\u00e3 g\u1eedi",gov_response_unknown:"Ch\u01b0a x\u00e1c nh\u1eadn k\u1ebft qu\u1ea3 g\u1eedi"});
    Object.assign(REASONS,{active_event_file_invalid:"Tệp giấy mời không đúng định dạng OA (PDF, DOC, DOCX hoặc CSV, tối đa 5 MB). PowerPoint cần xuất PDF.",active_event_current_following_required:"Người nhận chưa có xác minh quan tâm OA hiện tại",active_event_free_quota_unavailable:"Chưa xác nhận còn hạn mức miễn phí",active_event_insufficient_pair_quota:"Chưa đủ hạn mức miễn phí cho tệp và xác nhận",active_event_provider_accepted_unverified:"OA đã tiếp nhận, chưa xác nhận đã đọc",active_provider_accepted_unverified:"OA đã tiếp nhận, chưa xác nhận đã đọc",active_event_file_unverified:"OA đã tiếp nhận tệp, chưa đủ bằng chứng gửi xác nhận tiếp",active_event_explicit_fee_marker:"Cần đối soát điều kiện chi phí trước khi tiếp tục",active_event_scope_changed_after_wire:"Phạm vi đã thay đổi sau lượt gửi, không tự động gửi lại"});
    const reasonText=v=>!str(v)?"—":lookup(REASONS,v,str(v).startsWith("verification_")?"Xác minh chưa thành công hoặc cần đối soát":"Cần đối soát kết quả");
    function time(value,missing="—"){
        if(typeof value!=="string"||!value)return missing;
        const m=value.match(/^(\d{4})-(\d{2})-(\d{2})[T ](\d{2}):(\d{2})(?::(\d{2})(?:\.\d{1,6})?)?(Z|[+-]\d{2}:\d{2})?$/);
        if(!m)return missing;
        const mins=m[4]+":"+m[5]+(m[6]?":"+m[6]:"");
        return m[3]+"/"+m[2]+"/"+m[1]+" "+mins+(m[7]?" "+(m[7]==="Z"?"UTC":("UTC"+m[7])):"");
    }
    const realTime=v=>time(v,"")!=="";
    function noticePresentation(row){
        const v=row?.verification_state,s=row?.state;
        if(v==="Verified success")return s==="Sent"&&realTime(row.verified_on)?{label:"Gửi thành công đã xác minh",tone:"ok"}:{label:"Cần đối soát xác minh",tone:"pending"};
        if(v==="OA accepted unverified")return {label:MISMATCH.has(row.failure_code)?"OA tiếp nhận — xác minh chưa khớp":"OA tiếp nhận — chưa xác minh",tone:"pending"};
        if(v==="Legacy unverified"||s==="Sent"&&(!v||v==="Not evaluated"||v==="Not attempted"))return {label:"Ghi nhận gửi cũ — chưa xác minh",tone:"pending"};
        if(v==="Unconfigured")return {label:row.failure_code==="provider_configuration_unavailable"?"Không gửi — OA chưa khả dụng":"Không gửi — OA chưa cấu hình",tone:""};
        if(v==="Failed confirmed")return {label:"Gửi lỗi xác nhận",tone:"bad"};
        if(v==="Unknown")return {label:str(row.failure_code).startsWith("verification_")?"Xác minh chưa thành công — cần đối soát":"Chưa rõ kết quả — cần đối soát",tone:"pending"};
        if(!v||v==="Not evaluated"||v==="Not attempted"){
            if(s==="Planned")return {label:"Chờ đến mốc",tone:"pending"};
            if(s==="Pending"||s==="Sending")return {label:"Đang chờ / xử lý",tone:"pending"};
            if(["Cancelled","PastDue","Skipped"].includes(s))return {label:lookup(STATE_LABELS,s,"Không gửi"),tone:""};
            if(s==="Not sent"||v==="Not attempted")return {label:"Không thực hiện gửi — chưa có lần gửi",tone:""};
        }
        return {label:"Cần đối soát",tone:"pending"};
    }
    function logPresentation(row){
        const v=row?.outcome;
        if(v==="Verified success")return row.phase==="Verification"&&realTime(row.verified_on)&&realTime(row.provider_occurred_on)&&Object.hasOwn(VERIFICATION_BASES,row.verification_basis)?{label:"Bước đã xác minh đúng người / tin",tone:"ok"}:{label:"Cần đối soát xác minh",tone:"pending"};
        if(v==="Ready")return {label:"Đã đánh giá, chờ xử lý",tone:"pending"};
        if(v==="Claimed")return {label:"Đã nhận xử lý bước — chưa xác nhận gửi",tone:"pending"};
        if(row.phase==="Verification"&&["OA accepted unverified","Unknown"].includes(v))return {label:MISMATCH.has(row.reason_code)?"Xác minh chưa khớp — cần đối soát":"Chưa xác minh được từ OA",tone:"pending"};
        return {label:lookup(VERIFY_LABELS,v,"Cần đối soát"),tone:v==="Failed confirmed"?"bad":["Unknown","OA accepted unverified","Legacy unverified","Not evaluated"].includes(v)?"pending":""};
    }
    function canRetry(row){return U.admin&&row?.can_retry===true&&row.state==="Failed"&&row.failure_code==="provider_rejected"&&row.verification_state==="Failed confirmed"&&scopeID(row.id);}
    function statusBadge(row,log=false){const v=log?logPresentation(row):noticePresentation(row);return badge(v.label,v.tone);}
    function safeDateRange(start,end){return (!start||/^\d{4}-\d{2}-\d{2}$/.test(start))&&(!end||/^\d{4}-\d{2}-\d{2}$/.test(end))&&(!start||!end||start<=end);}
    function resultList(r){if(!r||!Array.isArray(r.items))throw new U.RequestError("Không thể tải danh sách lịch sử.");return r;}
    function digest(v){return typeof v==="string"&&/^[a-f0-9]{64}$/i.test(v)?v:"—";}
    function renderFile(file){
        if(!file||typeof file!=="object"||Array.isArray(file))return null;
        const rows=[["Tên tệp",str(file.name)||"Chưa ghi nhận"],["Tệp",file.present===true?"Có bản ghi nguồn":file.present===false?"Chưa có tệp nguồn":"—"],["Dung lượng",Number.isInteger(file.size)&&file.size>=0?file.size.toLocaleString("vi-VN")+" byte":"—"],["Mã phiên bản tệp",digest(file.sha256)]];
        // Never link raw file_id or a provider URL. Only display the recorded safe snapshot.
        return deflist(rows);
    }
    function safeButtons(message){
        if(!message||typeof message!=="object"||message.attachment?.type!=="template"||!Array.isArray(message.attachment.payload?.buttons))return [];
        const projected=message.attachment.payload.buttons;
        const govTitles=["Tham d\u1ef1","Kh\u00f4ng tham d\u1ef1","D\u1ef1 thay","\u0110\u1ed3ng \u00fd","Kh\u00f4ng \u0111\u1ed3ng \u00fd"];
        if(projected.length>0&&projected.every(b=>b&&b.type==="gov.native.action"&&govTitles.includes(b.title)&&Object.keys(b).length===2))return projected.map(b=>({title:b.title,command:""}));
        return projected.filter(b=>b&&b.type==="oa.query.show"&&typeof b.title==="string"&&typeof b.payload==="string"&&/^SK-[A-F0-9]{16} (?:THAMDU|VANG|DUTHAY)$/.test(b.payload))
            .map(b=>({title:b.title,command:b.payload}));
    }
    function renderStep(v,index){
        if(!v||typeof v!=="object"||Array.isArray(v))return null;
        const name=lookup(STEPS,v.name,"Bước thông báo");
        const file=renderFile(v.file),message=v.message&&typeof v.message==="object"?v.message:null,buttons=safeButtons(message);
        return el("section",{class:"ev-notice-step"},el("strong",{},index?index+". "+name:name),
            typeof message?.text==="string"&&message.text?el("div",{class:"ev-line ev-notice-content"},message.text):null,
            buttons.length?el("div",{},el("strong",{},"Nút xác nhận theo nội dung đã lập"),el("ul",{},buttons.map(b=>el("li",{},b.command?b.title+" — "+b.command:b.title)))):null,file);
    }
    function renderSnapshot(content){
        if(!content||typeof content!=="object"||Array.isArray(content))return null;
        const steps=Array.isArray(content.steps)?content.steps:[];
        const rendered=steps.map((v,i)=>renderStep(v,steps.length>1?i+1:0)).filter(Boolean);
        if(content.source==="source_unavailable")return el("div",{},info("Chưa có nguồn nội dung đầy đủ; cần đối soát."),rendered);
        if(!rendered.length)return null;
        return el("details",{open:true},el("summary",{},"Nội dung đã được ghi nhận"),rendered);
    }
    function renderLog(row){
        const p=lookup(PHASES,row.phase,"Ghi nhận lịch sử"),step=lookup(STEPS,row.step,"Bước thông báo");
        return el("section",{class:"ev-card ev-notice-log"},el("div",{class:"ev-summary"},el("strong",{},p+" · "+step),statusBadge(row,true)),
            deflist([["Người nhận dự kiến",str(row.recipient_name)||"—"],["Lần thử",count(row.attempt_no)],["Dự kiến gửi",time(row.due_on)],
                [lookup({Evaluation:"Đánh giá mốc lúc",Claim:"Nhận xử lý lúc",Result:"Ghi nhận kết quả lúc",Verification:"Kiểm tra xác minh lúc"},row.phase,"Thời điểm ghi nhận"),time(row.observed_on)],["Thử gửi tin thực tế",time(row.attempted_on,"Chưa có lần gửi")],
                ...(row.step==="invitation_file"||row.upload_attempted_on?[["Thử tải tệp lên OA",time(row.upload_attempted_on,"Chưa thử tải tệp")]]:[]),["OA tiếp nhận lúc",time(row.accepted_on)],
                ["Xác minh thành công lúc",time(row.verified_on)],["Lần đối soát",Number.isInteger(row.verification_round)&&row.verification_round>0?row.verification_round:"—"],["Thời điểm tin OA",time(row.provider_occurred_on)],["Lý do / kết quả",reasonText(row.reason_code)],
                ["Tham chiếu tin OA",row.provider_reference_recorded===true?"Có tham chiếu đã lưu trong hồ sơ":"—"],["Cơ sở đối soát",lookup(VERIFICATION_BASES,row.verification_basis,"—")],["Mã nội dung đã ghi nhận",digest(row.content_sha256)]]),
            renderSnapshot(row.content));
    }
    function create(config){
        const type=config?.type,parent=config?.parent;
        if(!scopeID(parent)||!(["event","meal"].includes(type))||(type==="event"&&!U.admin)||(type==="meal"&&config.canView!==true)||(!U.admin&&!U.kitchen))return empty("Bạn không có quyền xem lịch sử thông báo.");
        const listMethod=type==="event"?"event_notices":"event_meal_notices",logMethod=type==="event"?"event_notice_logs":"event_meal_notice_logs",key=type==="event"?"event_id":"event_meal_id";
        const parentArgs={[key]:parent};
        let listSeq=0,detailSeq=0,page=1,logPage=1,activeNotice=null,returnFocus=null,size=PAGE_SIZE,logSize=PAGE_SIZE;
        let filters={state:"all",verification_state:"all",search:"",start:"",end:"",date_basis:"planned",kind:"all",purpose:"all",...(type==="event"?{milestone:"all"}:{})};
        const root=el("section",{class:"ev-notice-history"}),listPane=el("div",{}),detailPane=el("div",{class:"ev-notice-detail",hidden:true,tabindex:"-1"});
        const listArea=el("div",{role:"region","aria-label":"Lịch sử thông báo"}),listStatus=el("p",{role:"status","aria-live":"polite"});
        const search=input("notice_search","",{maxlength:120,placeholder:"Tên người nhận"}),state=select("notice_state",STATES,"all"),verification=select("notice_verification",VERIFICATIONS,"all"),
            from=input("notice_start","",{type:"date"}),to=input("notice_end","",{type:"date"}),basis=select("notice_date_basis",DATE_BASES,"planned"),
            milestone=type==="event"?select("notice_milestone",MILESTONES,"all"):null,kind=type==="event"?select("notice_kind",EVENT_KINDS,"all"):null,purpose=type==="event"?select("notice_purpose",EVENT_PURPOSES,"all"):null;
        const active=()=>root.isConnected&&(!config.isActive||config.isActive());
        const find=button("Tìm kiếm",()=>{
            if(!safeDateRange(from.value,to.value)){U.localStatus(listStatus,"Kiểm tra khoảng thời gian theo mốc đã chọn.",true);return;}
            filters={state:state.value,verification_state:verification.value,search:search.value.trim(),start:from.value,end:to.value,date_basis:basis.value,kind:kind?.value||"all",purpose:purpose?.value||"all",...(milestone?{milestone:milestone.value}:{})};
            page=1;loadList();
        },true);
        const reset=button("Xóa lọc",()=>{search.value=from.value=to.value="";state.value=verification.value="all";basis.value="planned";if(milestone)milestone.value="all";if(kind)kind.value="all";if(purpose)purpose.value="all";find.click();});
        search.addEventListener("keydown",e=>{if(e.key==="Enter"){e.preventDefault();find.click();}});
        listPane.append(info("OA tiếp nhận chưa đồng nghĩa đã xác minh gửi thành công."),
            el("div",{class:"ev-filter"},field("Người nhận",search),field("Trạng thái",state),field("Kết quả xác minh",verification),milestone?field("Mốc thông báo",milestone):null,kind?field("Nhóm người nhận",kind):null,purpose?field("Mục đích thông báo",purpose):null,
                field("Mốc thời gian lọc",basis),field("Từ ngày",from),field("Đến ngày",to),actions(find,reset)),listStatus,listArea);
        root.append(listPane,detailPane);
        function label(row){return type==="event"?el("div",{},el("strong",{},lookup(MILESTONE_LABELS,row.milestone,"Mốc thông báo")),el("small",{},lookup(PURPOSES,row.purpose,"Thông báo")+" · "+(row.kind==="Guest"?"Khách mời":row.kind==="Creator"?"Người tạo":"—"))):el("strong",{},lookup(PURPOSES,row.purpose,"Thông báo bữa cơm"));}
        async function loadList(){
            const epoch=++listSeq;clear(listArea);listArea.append(empty("Đang tải lịch sử…"));listArea.setAttribute("aria-busy","true");U.localStatus(listStatus,"");
            try{
                const r=resultList(await U.call(listMethod,{...parentArgs,...filters,page,page_size:size}));
                if(!active()||epoch!==listSeq)return;
                page=r.page;
                clear(listArea);const rows=r.items.map(row=>{
                    const detail=button("Xem chi tiết",()=>showDetail(row,detail));detail.disabled=!scopeID(row.id);
                    return [label(row),str(row.recipient_name)||"—",time(row.due_on),time(row.evaluated_on),el("div",{},time(row.attempted_on,"Chưa có lần gửi"),el("small",{},"Lần thử ghi nhận: "+count(row.attempt_count))),
                        el("div",{},"OA tiếp nhận: "+time(row.accepted_on),el("small",{},"Xác minh thành công: "+time(row.verified_on)),realTime(row.verification_checked_on)?el("small",{},"Kiểm tra gần nhất: "+time(row.verification_checked_on)):null,el("small",{},"Lần đối soát: "+count(row.verification_attempt_count))),el("div",{},statusBadge(row),row.failure_code?el("small",{},reasonText(row.failure_code)):null),detail];
                });
                const view=table("Lịch sử thông báo",["Mốc / Nội dung","Người nhận","Dự kiến gửi","Đánh giá mốc","Thử gửi thực tế","Tiếp nhận / xác minh","Kết quả","Thao tác"],rows);
                if(view.classList)view.classList.add("ev-notice-table");listArea.append(view,pager(r,n=>{page=n;loadList()},n=>{size=n;page=1;loadList()}));
            }catch(e){if(active()&&epoch===listSeq){clear(listArea);listArea.append(info(e.message),button("Thử lại",loadList));U.localStatus(listStatus,"Không thể tải lịch sử thông báo.",true);}}
            finally{if(epoch===listSeq)listArea.removeAttribute("aria-busy");}
        }
        function back(){detailSeq+=1;activeNotice=null;clear(detailPane);detailPane.hidden=true;listPane.hidden=false;if(returnFocus?.isConnected)returnFocus.focus();else find.focus();}
        function showDetail(row,trigger){
            if(!scopeID(row.id)||!active())return;
            activeNotice=row;returnFocus=trigger;logPage=1;listPane.hidden=true;detailPane.hidden=false;clear(detailPane);
            const history=el("div",{role:"region","aria-label":"Các bước và lần ghi nhận"}),detailStatus=el("p",{role:"status","aria-live":"polite"}),retryPanel=el("div",{}),stepChoice=select("notice_log_step",STEP_OPTIONS,"all");
            let stepFilter="all";
            const applyStep=button("Lọc bước",()=>{stepFilter=stepChoice.value;logPage=1;loadLogs();});
            detailPane.append(actions(button("← Về danh sách thông báo",back)),el("h3",{},"Chi tiết thông báo"),statusBadge(row),
                deflist([["Người nhận dự kiến",str(row.recipient_name)||"—"],["Dự kiến gửi",time(row.due_on)],["Đánh giá mốc",time(row.evaluated_on)],
                    ["Thử gửi thực tế",time(row.attempted_on,"Chưa có lần gửi")],["OA tiếp nhận lúc",time(row.accepted_on)],...(realTime(row.verification_checked_on)?[["Kiểm tra xác minh gần nhất",time(row.verification_checked_on)]]:[]),["Xác minh thành công lúc",time(row.verified_on)],
                    ["Số lần thử ghi nhận",count(row.attempt_count)],["Số lần đối soát",count(row.verification_attempt_count)],["Lý do / kết quả",reasonText(row.failure_code)],
                    ...(row.verification_state==="Legacy unverified"&&row.completed_on?[["Thời điểm ghi nhận cũ (chưa xác minh)",time(row.completed_on)]]:[])]),
                info("Gửi thành công đã xác minh không đồng nghĩa đã đọc, đã tham dự hoặc đã phục vụ."),retryPanel,detailStatus,el("h3",{},"Các bước và lần ghi nhận"),el("div",{class:"ev-filter"},field("Bước thông báo",stepChoice),actions(applyStep)),history);
            if(canRetry(row)){
                const triggerRetry=button("Yêu cầu gửi lại",()=>{
                    clear(retryPanel);const reason=el("textarea",{name:"retry_reason",required:true,maxlength:500}),error=el("p",{role:"status","aria-live":"polite"});
                    const confirm=button("Xác nhận yêu cầu gửi lại",()=>U.guarded(confirm,async()=>{
                        if(!active()||activeNotice!==row||!canRetry(row))throw new U.RequestError("Thông báo không còn đủ điều kiện gửi lại.",true);
                        if(!reason.value.trim())throw new U.RequestError("Nhập lý do gửi lại thông báo.",true);
                        const r=await U.call("retry_notice",{notice_type:type,notice_id:row.id,reason:reason.value.trim()},{write:true});
                        if(r?.state!=="Planned")throw new U.RequestError("Chưa xác nhận được trạng thái yêu cầu gửi lại.");
                        back();await loadList();if(active())U.localStatus(listStatus,"Đã ghi nhận yêu cầu gửi lại. Chưa xác nhận gửi thành công.",false,"info");
                    },error),true);
                    retryPanel.append(info("Chỉ gửi lại thông báo đã bị từ chối gửi và đủ điều kiện. Hệ thống lưu lần mới, không xác nhận đã gửi thành công."),field("Lý do gửi lại *",reason),error,
                        actions(button("Hủy",()=>{clear(retryPanel);retryPanel.append(triggerRetry);}),confirm));
                    reason.focus();
                });retryPanel.append(triggerRetry);
            }
            async function loadLogs(){
                const epoch=++detailSeq;clear(history);history.append(empty("Đang tải các bước và lịch sử…"));history.setAttribute("aria-busy","true");U.localStatus(detailStatus,"");
                try{
                    const r=resultList(await U.call(logMethod,{...parentArgs,notice_id:row.id,step:stepFilter,page:logPage,page_size:logSize}));
                    if(!active()||activeNotice!==row||epoch!==detailSeq)return;
                    logPage=r.page;
                    clear(history);history.append(...(r.items.length?r.items.map(renderLog):[empty("Chưa có lần ghi nhận chi tiết.")]),pager(r,n=>{logPage=n;loadLogs()},n=>{logSize=n;logPage=1;loadLogs()}));
                }catch(e){if(active()&&activeNotice===row&&epoch===detailSeq){clear(history);history.append(info(e.message),button("Thử lại",loadLogs));U.localStatus(detailStatus,"Không thể tải lịch sử chi tiết.",true);}}
                finally{if(epoch===detailSeq)history.removeAttribute("aria-busy");}
            }
            detailPane.focus();loadLogs();
        }
        queueMicrotask(loadList);
        return root;
    }
    const INBOUND_REASONS={response_recorded:"Đã ghi nhận phản hồi hợp lệ",substitute_details_required:"Cần đủ họ tên và đơn vị người dự thay",invalid_command:"Cú pháp phản hồi chưa hợp lệ",withdrawn_invitation:"Lời mời đã rút",invitation_time_unknown:"Chưa xác định thời điểm mời",before_invitation:"Tin đến trước thời điểm mời",received_after_cutoff:"Tiếp nhận sau hạn — không thay đổi kết quả",sent_after_cutoff:"Tin phản hồi sau hạn",out_of_order:"Phản hồi cũ hơn — không ghi đè",ambiguous_same_time:"Cùng thời điểm — chưa xác định thứ tự",invalid_timestamp:"Thời điểm tin chưa xác minh",legacy_duplicate:"Trùng với dữ liệu đã ghi nhận",conflicting_message:"Tin trùng mã nhưng nội dung không khớp — cần đối soát",evaluated_after_cutoff:"Đánh giá sau hạn — không thay đổi kết quả",response_cutoff_unavailable:"Chưa có hạn phản hồi hợp lệ — chưa áp dụng"};
    function inboundPresentation(row){return row?.status==="Recorded"&&realTime(row.processed_on)?{label:"Đã ghi nhận phản hồi",tone:""}:row?.status==="Held"?{label:"Chưa áp dụng — cần đối soát",tone:"pending"}:{label:"Cần đối soát",tone:"pending"};}
    function inboundReason(v){return !str(v)?"—":lookup(INBOUND_REASONS,v,"Cần đối soát phản hồi");}
    function inboundCode(v){return typeof v==="string"&&/^SK-[A-F0-9]{16}$/.test(v)?v:"—";}
    function inboundSnapshot(value){
        if(!value||typeof value!=="object"||Array.isArray(value)||!Object.hasOwn(U.responseNames,value.response_state))return null;
        return el("div",{},lookup(U.responseNames,value.response_state,"—"),value.response_state==="Substitute"&&str(value.substitute_name)&&str(value.substitute_organization)?el("small",{},value.substitute_name+" · "+value.substitute_organization):null);
    }
    function inboundDetail(v){
        const cmd=str(v.command_text),before=inboundSnapshot(v.before_response),after=inboundSnapshot(v.after_response);
        if(!cmd&&!before&&!after)return "—";
        return el("details",{},el("summary",{},"Xem nội dung và kết quả"),cmd?el("div",{class:"ev-line ev-notice-content"},cmd):null,
            before?el("div",{},el("strong",{},"Phản hồi trước"),before):null,after?el("div",{},el("strong",{},"Phản hồi sau"),after):null);
    }
    function inboundView(config){
        if(!U.admin||!scopeID(config?.parent))return empty("Bạn không có quyền xem lịch sử tiếp nhận phản hồi.");
        const root=el("section",{class:"ev-notice-history"}),area=el("div",{role:"region","aria-label":"Lịch sử tiếp nhận phản hồi"}),status=el("p",{role:"status","aria-live":"polite"});let page=1,seq=0,size=PAGE_SIZE;
        let filters={search:"",status:"all",start:"",end:""};
        const search=input("inbound_search","",{maxlength:120,placeholder:"Tên người gửi, mã sự kiện hoặc nội dung chuẩn hóa"}),state=select("inbound_status",[["all","Tất cả kết quả"],["Recorded","Đã ghi nhận phản hồi"],["Held","Chưa áp dụng — cần đối soát"]],"all"),
            from=input("inbound_start","",{type:"date"}),to=input("inbound_end","",{type:"date"});
        const find=button("Tìm kiếm",()=>{if(!safeDateRange(from.value,to.value)){U.localStatus(status,"Kiểm tra khoảng thời gian đánh giá phản hồi.",true);return;}
            filters={search:search.value.trim(),status:state.value,start:from.value,end:to.value};page=1;load();},true);
        const reset=button("Xóa lọc",()=>{search.value=from.value=to.value="";state.value="all";find.click();});
        search.addEventListener("keydown",e=>{if(e.key==="Enter"){e.preventDefault();find.click();}});
        const active=()=>root.isConnected&&(!config.isActive||config.isActive());
        root.append(info("Tin bị từ chối hoặc quá hạn không thay đổi phản hồi hiện có. Phản hồi không đồng nghĩa đã tham dự hoặc đã phục vụ."),
            el("div",{class:"ev-filter"},field("Tìm phản hồi",search),field("Kết quả xử lý",state),field("Đánh giá từ ngày",from),field("Đánh giá đến ngày",to),actions(find,reset)),status,area);
        async function load(){
            const epoch=++seq;clear(area);area.append(empty("Đang tải lịch sử tiếp nhận…"));area.setAttribute("aria-busy","true");U.localStatus(status,"");
            try{
                const r=resultList(await U.call("event_inbound_logs",{event_id:config.parent,...filters,page,page_size:size}));
                if(!active()||epoch!==seq)return;
                page=r.page;
                clear(area);const rows=r.items.map(v=>{
                    const result=inboundPresentation(v),isSub=v.response_state==="Substitute";
                    return [v.display_name||window.VPTUTQUI?.personName?.(v)||"Chưa có họ tên",inboundCode(v.event_code),time(v.provider_occurred_on),time(v.fetched_on),time(v.evaluated_on),time(v.processed_on,"Chưa áp dụng"),
                        el("div",{},lookup(U.responseNames,v.response_state,"—"),isSub&&str(v.substitute_name)&&str(v.substitute_organization)?el("small",{},v.substitute_name+" · "+v.substitute_organization):null),
                        el("div",{},badge(result.label,result.tone),el("small",{},inboundReason(v.reason)),str(v.message_ref)?el("small",{},"Có hồ sơ tiếp nhận đã ghi nhận"):null),
                        inboundDetail(v)];
                });
                const view=table("Lịch sử tiếp nhận phản hồi",["Người gửi đã liên kết","Mã sự kiện","Thời điểm tin OA","Tiếp nhận lúc","Đánh giá lúc","Áp dụng lúc","Phản hồi chuẩn hóa","Kết quả / lý do","Nội dung"],rows);
                if(view.classList)view.classList.add("ev-notice-table");area.append(view,pager(r,n=>{page=n;load()},n=>{size=n;page=1;load()}));
            }catch(e){if(active()&&epoch===seq){clear(area);area.append(info(e.message),button("Thử lại",load));U.localStatus(status,"Không thể tải lịch sử tiếp nhận phản hồi.",true);}}
            finally{if(epoch===seq)area.removeAttribute("aria-busy");}
        }
        queueMicrotask(load);return root;
    }
    function createEvent(config){
        if(!U.admin||!scopeID(config?.parent))return empty("Bạn không có quyền xem lịch sử thông báo.");
        const root=el("section",{}),nav=el("div",{}),area=el("div",{});
        root.append(nav,area);
        function show(which){
            clear(nav);clear(area);nav.append(U.tabs([["outgoing","Lịch sử thông báo"],["inbound","Phản hồi tiếp nhận"]],which,show));
            area.append(which==="inbound"?inboundView(config):create({...config,type:"event"}));
        }
        show("outgoing");return root;
    }
    window.VPTUTQNoticeHistory=Object.freeze({create,createEvent,time,noticePresentation,logPresentation,canRetry,reasonText,safeDateRange,inboundPresentation,inboundReason,inboundCode,safeButtons});
})();
