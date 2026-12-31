/* Danh mục dùng chung: only verified business Admin; no personal demographic list. */
(()=>{
"use strict";
const U=window.VPTUTQEvents,Org=window.VPTUTQOrgSelector;
if(!U||U.page!=="catalog")return;
const {el,clear,button,actions,title,card,field,input,select,badge,info,empty,table,pager,metrics,deflist}=U;
if(!U.admin||!Org){U.show(info("Bạn không có quyền quản lý danh mục."));return;}
const K=Object.freeze({agency:"Cơ quan",unit:"Đơn vị",department:"Phòng ban",position:"Chức vụ",ethnicity:"Dân tộc"});
const levels=Object.freeze([{key:"agency",label:"Cơ quan"},{key:"unit",label:"Đơn vị",parent:"agency"}]);
const statusChoices=[["all","Tất cả trạng thái"],["active","Đang sử dụng"],["inactive","Ngừng sử dụng"]];
const labels={New:"Mới",Unchanged:"Không thay đổi",Duplicate:"Trùng khớp",Conflict:"Xung đột",Invalid:"Không hợp lệ"};
const reasons={ambiguous_existing_code:"Mã hiện có chưa duy nhất",identical_duplicate:"Dòng trùng khớp trong tệp",duplicate_code_conflict:"Mã trùng nhưng nội dung khác",unknown_or_inactive_agency:"Cơ quan chưa tồn tại hoặc ngừng sử dụng",invalid_department_parent:"Đơn vị cha không hợp lệ",already_exists:"Đã có trong danh mục",existing_code_differs:"Mã hiện tại có nội dung khác",existing_name_other_code:"Tên đã tồn tại với mã khác",new:"Thêm mới",formula:"Không dùng công thức Excel"};
const options=params=>U.call("org_options",params);
const validId=v=>typeof v==="string"&&v.length>0&&v.length<=140&&!Array.from(v).some(x=>x.charCodeAt(0)<32||x.charCodeAt(0)===127);
const validItem=(r,k)=>r&&r.kind===k&&validId(r.id)&&typeof r.code==="string"&&typeof r.label==="string"&&typeof r.active==="boolean"&&typeof r.can_edit==="boolean"&&typeof r.can_disable==="boolean"&&/^[a-f0-9]{64}$/.test(r.revision||"")&&["abbreviation","notes","parent_id","agency_id","unit_id","ancestry"].every(x=>typeof r[x]==="string");
const hierarchy=k=>["unit","department"].includes(k),hasShort=k=>["agency","unit","department"].includes(k);
const makeFilters=(k,search,status,v={})=>({kind:k,search:String(search||"").trim(),status,agency_id:hierarchy(k)?v.agency?.id||"":"",unit_id:k==="department"?v.unit?.id||"":""});
const token=U.start(),root=el("div",{class:"vpt-catalog-admin"}),tabs=el("div",{class:"vpt-catalog-tabs",role:"tablist","aria-label":"Danh mục dùng chung"}),panel=el("section",{id:"vpt-catalog-panel",role:"tabpanel"}),filters=el("div",{}),rows=el("section",{}),feedback=el("p",{role:"status","aria-live":"polite",class:"ev-status"});
let kind="agency",page=1,size=25,seq=0,parents=null,applied=makeFilters(kind,"","all"),search,status,exporting=false;
const add=button("Thêm mới",()=>edit(null),true),template=button("Tải tệp Excel mẫu",()=>U.guarded(template,async()=>U.saveBlob(await U.call("org_template",{},{download:true}),"VPTUTQ_mau_danh_muc_dung_chung.xlsx"))),
    importBtn=button("Nhập Excel",importExcel),exportBtn=button("Xuất Excel",()=>exportExcel(false)),exportAll=button("Xuất tất cả",()=>exportExcel(true));
root.append(title("Danh mục dùng chung","",add,template,importBtn,exportBtn,exportAll),tabs,panel);panel.append(filters,feedback,rows);U.show(root);
function drawTabs(focus=false){
    clear(tabs);const all=Object.keys(K);
    for(const k of all){
        const b=button(K[k],()=>switchKind(k),false,{id:"vpt-catalog-tab-"+k,class:"ev-tab",role:"tab","aria-controls":"vpt-catalog-panel","aria-selected":String(k===kind),tabindex:k===kind?0:-1});
        b.addEventListener("keydown",e=>{
            let i=all.indexOf(k);
            if(e.key==="ArrowRight"||e.key==="ArrowDown")i=(i+1)%all.length;
            else if(e.key==="ArrowLeft"||e.key==="ArrowUp")i=(i+all.length-1)%all.length;
            else if(e.key==="Home")i=0;else if(e.key==="End")i=all.length-1;else return;
            e.preventDefault();switchKind(all[i],true);
        });tabs.append(b);if(focus&&k===kind)b.focus({preventScroll:true});
    }panel.setAttribute("aria-labelledby","vpt-catalog-tab-"+kind);
}
function apply(){applied=makeFilters(kind,search.value,status.value,parents?.values());page=1;void load();}
function mountFilters(){
    parents?.destroy();parents=null;clear(filters);
    search=input("catalog_search","",{type:"search",maxlength:120,placeholder:"Tìm theo mã hoặc tên"});status=select("catalog_status",statusChoices,"all");
    if(hierarchy(kind))parents=Org.create({levels:kind==="unit"?levels.slice(0,1):levels,getOptions:options,mode:"filter",onChange:apply});
    search.addEventListener("keydown",e=>{if(e.key==="Enter"){e.preventDefault();apply();}});status.addEventListener("change",apply);
    filters.append(card("",el("div",{class:"ev-filter"},field("Tìm kiếm",search),field("Trạng thái",status),actions(button("Tìm kiếm",apply,true),button("Xóa lọc",()=>{mountFilters();apply();}))),parents?.node));
}
function switchKind(k,focus=false){if(!Object.hasOwn(K,k))return;if(k===kind){if(focus)drawTabs(true);return;}kind=k;page=1;drawTabs(focus);mountFilters();apply();}
async function load(){
    const n=++seq,sent={...applied,page,page_size:size};rows.setAttribute("aria-busy","true");clear(rows);rows.append(empty("Đang tải danh mục."));U.localStatus(feedback,"");
    try{
        const r=await U.call("org_manage_list",sent);if(n!==seq||!U.alive(token))return;
        if(!r||!Array.isArray(r.items)||!r.items.every(x=>validItem(x,sent.kind))||!Number.isInteger(r.page)||!Number.isInteger(r.total_records)||!Number.isInteger(r.total_pages))throw new U.RequestError("Chưa nhận được danh sách hợp lệ.",true);
        page=r.page;clear(rows);const h=hierarchy(sent.kind),short=hasShort(sent.kind);
        rows.append(table("Danh mục "+K[sent.kind].toLowerCase(),["Mã","Tên "+K[sent.kind].toLowerCase(),...(h?["Thuộc danh mục"]:[]),...(short?["Tên viết tắt"]:[]),"Trạng thái","Thao tác"],
            r.items.map(row=>[row.code,el("strong",{},row.label),...(h?[row.ancestry||"—"]:[]),...(short?[row.abbreviation||"—"]:[]),badge(row.active?"Đang sử dụng":"Ngừng sử dụng",row.active?"ok":""),
                actions(button("Cập nhật",()=>edit(row),false,{disabled:!row.can_edit}),button(row.active?"Ngừng sử dụng":"Sử dụng lại",()=>state(row),false,{disabled:row.active?!row.can_disable:!row.can_edit,title:row.active&&!row.can_disable?"Cần ngừng sử dụng cấp trực thuộc trước.":""}))])),
            pager(r,v=>{page=v;void load();},v=>{size=v;page=1;void load();}));
    }catch(e){if(n===seq&&U.alive(token)){clear(rows);rows.append(info(e.message),button("Thử lại",load));}}
    finally{if(n===seq)rows.removeAttribute("aria-busy");}
}
async function exportExcel(all){
    if(exporting)return;const trigger=all?exportAll:exportBtn;exporting=true;exportBtn.disabled=exportAll.disabled=true;
    try{const scope=all?makeFilters("all","","all"):{...applied};const blob=await U.call("org_manage_export",scope,{download:true});
        U.saveBlob(blob,all?"VPTUTQ_danh_muc_dung_chung.xlsx":"VPTUTQ_danh_muc_"+scope.kind+".xlsx");U.status("Đã xuất danh mục.");
    }catch(e){U.status(e.message,true);}finally{exporting=false;exportBtn.disabled=exportAll.disabled=false;trigger.focus({preventScroll:true});}
}
function edit(existing){
    const k=kind;if(existing&&(!validItem(existing,k)||!existing.can_edit))return;
    const code=input("catalog_code",existing?.code||"",{maxlength:64,required:true,readonly:!!existing,pattern:"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}"}),label=input("catalog_label",existing?.label||"",{maxlength:k==="ethnicity"?80:140,required:true}),
        abbreviation=input("catalog_abbreviation",existing?.abbreviation||"",{maxlength:140}),notes=el("textarea",{name:"catalog_notes",maxlength:400},existing?.notes||"");
    const h=hierarchy(k),short=hasShort(k),parentChoice=h&&!existing?Org.create({levels:k==="unit"?levels.slice(0,1):levels,initial:parents?.values()||{},getOptions:options}):null;
    const form=el("form",{class:"vpt-catalog-form",onsubmit:e=>{e.preventDefault();save.click();}},
        el("div",{class:"ev-grid"},field("Mã *",code),field("Tên "+K[k].toLowerCase()+" *",label),short?field("Tên viết tắt",abbreviation):null),
        h?(existing?deflist([["Thuộc danh mục",existing.ancestry||"—"]]):parentChoice.node):null,field("Ghi chú",notes));
    function payload(){
        const p=parentChoice?.values()||{};
        return {kind:k,id:existing?.id||"",revision:existing?.revision||"",code:code.value.trim(),label:label.value.trim(),abbreviation:short?abbreviation.value.trim():"",notes:notes.value.trim(),
            agency_id:h?(existing?.agency_id||p.agency?.id||""):"",unit_id:k==="department"?(existing?.unit_id||p.unit?.id||""):""};
    }
    const initial=JSON.stringify(payload()),save=button("Lưu thông tin",()=>U.guarded(save,async()=>{
        if(!form.reportValidity())throw new U.RequestError("Vui lòng kiểm tra các trường bắt buộc.",true);
        const body=payload();if(!/^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$/.test(body.code)||!body.label||h&&!body.agency_id)throw new U.RequestError("Vui lòng nhập mã, tên và chọn cấp cha phù hợp.",true);
        const locked=[label,abbreviation,notes,code];for(const x of locked)x.disabled=true;parentChoice?.setDisabled(true);
        try{const r=await U.call("org_save_item",body,{write:true});if(!r||!validItem(r.item,k)||typeof r.created!=="boolean")throw new U.RequestError("Chưa xác nhận kết quả lưu. Hãy tải lại danh mục trước khi thử tiếp.");
            U.closeModal(true);U.status(existing?"Đã cập nhật danh mục.":"Đã thêm danh mục.");if(!existing)page=1;void load();
        }finally{for(const x of locked)x.disabled=false;parentChoice?.setDisabled(false);}
    },m.errors),true);
    const m=U.modal((existing?"Cập nhật ":"Thêm ")+K[k].toLowerCase(),form,actions(button("Hủy",U.closeModal),save),{dirty:()=>JSON.stringify(payload())!==initial});
}
function state(row){
    if(!validItem(row,kind)||(row.active?!row.can_disable:!row.can_edit))return;
    const next=!row.active,k=kind,confirm=button(next?"Xác nhận sử dụng lại":"Xác nhận ngừng sử dụng",()=>U.guarded(confirm,async()=>{
        const r=await U.call("org_set_item_state",{kind:k,id:row.id,revision:row.revision,active:next},{write:true});
        if(!r||!validItem(r.item,k)||r.item.active!==next)throw new U.RequestError("Chưa xác nhận thay đổi trạng thái. Hãy tải lại danh mục.");
        U.closeModal(true);U.status(next?"Đã sử dụng lại danh mục.":"Đã ngừng sử dụng danh mục.");void load();
    },m.errors),true);
    const m=U.modal(next?"Sử dụng lại danh mục":"Ngừng sử dụng danh mục",el("div",{},deflist([["Mã",row.code],["Tên",row.label]]),
        info(next?"Danh mục sẽ xuất hiện lại trong các lựa chọn hợp lệ.":"Danh mục không xuất hiện trong lựa chọn mới. Hồ sơ và lịch sử đã ghi nhận vẫn được giữ nguyên.")),actions(button("Hủy",U.closeModal),confirm));
}
function importExcel(){
    const file=input("catalog_file","",{type:"file",accept:".xlsx",required:true}),result=el("div",{});let preview=null,lockedFile=null;
    const check=button("Xem trước kết quả",()=>U.guarded(check,async()=>{
        if(!file.files?.length)throw new U.RequestError("Vui lòng chọn tệp Excel.",true);
        preview=null;lockedFile=file.files[0];clear(result);const r=await U.call("org_preview_import",{},{write:true,file:lockedFile});
        if(!Array.isArray(r.rows)||!r.counts||typeof r.valid!=="boolean"||!/^[0-9a-f]{64}$/.test(r.preview_digest))throw new U.RequestError("Chưa nhận được kết quả xem trước hợp lệ.",true);
        if(file.files?.[0]!==lockedFile)return;preview=r;let p=1,n=25;const area=el("div",{});
        function draw(){const max=Math.max(1,Math.ceil(r.rows.length/n));p=Math.min(p,max);clear(area);
            area.append(table("Đối chiếu Excel",["Bảng / Dòng","Mã","Tên","Kết quả","Ghi chú"],r.rows.slice((p-1)*n,p*n).map(x=>[[x.sheet,x.row].filter(Boolean).join(" · "),x.code||"—",x.label||"—",badge(labels[x.status]||"Không xác định",x.status==="New"?"ok":""),reasons[x.reason]||"Kiểm tra lại thông tin"])),
                pager({page:p,page_size:n,total_records:r.rows.length,total_pages:max,has_next:p<max},v=>{p=v;draw();},v=>{n=v;p=1;draw();}));
        }
        const applyBtn=button("Xác nhận nhập",()=>U.guarded(applyBtn,async()=>{
            if(!preview?.valid||file.files?.[0]!==lockedFile)throw new U.RequestError("Cần xem trước lại tệp Excel.",true);
            const body={preview_digest:preview.preview_digest},exactFile=lockedFile;preview=null;clear(result);result.append(info("Đang ghi nhận danh mục đã kiểm tra."));
            try{const appliedResult=await U.call("org_apply_import",body,{write:true,file:exactFile});if(!appliedResult||!Number.isInteger(appliedResult.created)||appliedResult.created<0)throw new U.RequestError("Chưa xác nhận kết quả nhập.");
                U.closeModal(true);U.status("Đã nhập "+appliedResult.created+" mục mới.");page=1;void load();
            }catch(e){clear(result);result.append(info("Chưa xác nhận kết quả nhập. Vui lòng xem trước lại trước khi thực hiện tiếp."));throw e;}
        },m.errors),true,{disabled:!r.valid});
        result.append(metrics(Object.entries(labels).map(([k,v])=>[v,Number(r.counts[k]||0)])),info(r.valid?"Danh sách đã kiểm tra. Chỉ thêm mục mới, không ghi đè hoặc xóa dữ liệu cũ.":"Sửa các dòng xung đột hoặc không hợp lệ rồi xem trước lại."),area,actions(applyBtn));draw();
    },m.errors),true);
    file.addEventListener("change",()=>{preview=null;lockedFile=null;clear(result);});
    const m=U.modal("Nhập danh mục từ Excel",el("div",{},info("Dùng tệp Excel mẫu gồm năm bảng: Cơ quan, Đơn vị, Phòng ban, Chức vụ, Dân tộc. Tối đa 1.000 dòng mỗi tệp. Mã cấp cha phải có sẵn hoặc trong cùng tệp. Xem trước trước khi xác nhận."),field("Tệp Excel",file),actions(check),result),button("Đóng",U.closeModal),{dirty:()=>Boolean(file.files?.length)});
}
drawTabs();mountFilters();apply();
})();
