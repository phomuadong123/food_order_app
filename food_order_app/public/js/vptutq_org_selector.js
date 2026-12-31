/* Shared organization catalogue UI with caller-scoped adapters. */
(() => {
    "use strict";
    const defaults=[
        {key:"agency",label:"Cơ quan"},
        {key:"unit",label:"Đơn vị",parent:"agency"},
        {key:"department",label:"Phòng ban",parent:"unit",fallbackParent:"agency"},
        {key:"position",label:"Chức vụ"}
    ];
    const fields={agency:"organization",unit:"unit",department:"department",position:"position"};
    function fromPerson(person={}){return Object.fromEntries(defaults.map(({key})=>{const id=person.catalog?.[key+"_id"]||"",label=typeof person[fields[key]]==="string"?person[fields[key]]:"";return [key,{id,label:id?label:"",legacy:id?"":label,...(id&&person.catalog_state?.[key+"_id"]==="inactive"?{inactive:true}:{})}];}));}
    function toCatalog(values){return Object.fromEntries(defaults.map(({key})=>[key+"_id",values[key]?.id||""]));}
    function normalized(value){
        if(!value||typeof value!=="object")return {id:"",label:"",legacy:""};
        return {id:typeof value.id==="string"?value.id:"",label:typeof value.label==="string"?value.label:"",
            legacy:typeof value.legacy==="string"?value.legacy:"",...(typeof value.path_label==="string"&&value.path_label?{path_label:value.path_label}:{})};
    }
    function copy(values){return Object.fromEntries(Object.entries(values).map(([k,v])=>[k,{...v}]));}
    function createModel(levels=defaults,initial={}){
        const keys=new Set(levels.map(l=>l.key));
        if(keys.size!==levels.length||levels.some((l,i)=>[l.parent,l.fallbackParent].filter(Boolean).some(parent=>!levels.slice(0,i).some(p=>p.key===parent))))throw new Error("Invalid hierarchy");
        const model=Object.fromEntries(levels.map(l=>[l.key,normalized(initial[l.key])]));
        const original=copy(model),touched=new Set();
        function descendants(key){return [...new Set(levels.filter(l=>l.parent===key||l.fallbackParent===key).flatMap(l=>[l.key,...descendants(l.key)]))];}
        function effectiveParent(key){const level=levels.find(l=>l.key===key);return level?.parent&&(model[level.parent].id?level.parent:level.fallbackParent||level.parent);}
        function set(key,value){
            if(!keys.has(key))throw new Error("Unknown level");
            const normalizedValue=normalized(value);
            if(normalizedValue.id&&!normalizedValue.label)throw new Error("Missing label");
            const parent=effectiveParent(key);
            if(normalizedValue.id&&parent&&!model[parent].id)throw new Error("Missing parent");
            if(model[key].id===normalizedValue.id&&model[key].label===normalizedValue.label&&model[key].legacy===normalizedValue.legacy)return false;
            const parentChanged=model[key].id!==normalizedValue.id||model[key].legacy!==normalizedValue.legacy;
            // A user selecting/clearing a parent explicitly clears descendants, but
            // initial unlinked historical labels survive load, search, and pagination.
            model[key]=normalizedValue;touched.add(key);
            if(parentChanged)for(const child of descendants(key)){model[child]=normalized({});touched.add(child);}
            return true;
        }
        return Object.freeze({set,values:()=>copy(model),original:()=>copy(original),changed:()=>[...touched],
            parentId:key=>{const parent=effectiveParent(key);return parent?model[parent].id:"";},
            parentLevel:key=>effectiveParent(key)||"",
            available:key=>{const parent=effectiveParent(key);return !parent||Boolean(model[parent].id);}});
    }
    function element(tag,attrs={},...children){
        const node=document.createElement(tag);
        for(const [k,v] of Object.entries(attrs)){
            if(k==="class")node.className=v;else if(k.startsWith("on"))node.addEventListener(k.slice(2),v);
            else if(v===true)node.setAttribute(k,"");else if(v!==false&&v!=null)node.setAttribute(k,String(v));
        }
        node.append(...children.filter(v=>v!==null&&v!==undefined));
        return node;
    }
    function create({levels=defaults,initial={},getOptions,onChange=()=>{},mode="edit",pageSize=25}={}){
        if(typeof getOptions!=="function")throw new Error("Catalogue adapter required");
        const model=createModel(levels,initial),root=element("div",{class:"vpt-org-grid"}),controls=new Map();
        const filter=mode==="filter",blank=filter?"Tất cả":"Chưa chọn";
        let disabled=false,disposed=false;
        function textFor(choice,key){return choice.id?(choice.path_label||choice.label)+(initial[key]?.inactive&&initial[key].id===choice.id&&!model.changed().includes(key)?" (Ngừng sử dụng)":""):choice.legacy?"Đã ghi: "+choice.legacy:blank;}
        function refresh(){
            const values=model.values();
            for(const level of levels){
                const c=controls.get(level.key),choice=values[level.key],available=model.available(level.key);
                c.summaryText.textContent=textFor(choice,level.key);
                c.legacy.hidden=!(choice.legacy&&!choice.id);
                c.summaryText.classList.toggle("vpt-org-placeholder",!choice.id&&!choice.legacy);
                c.clear.disabled=disabled||(!choice.id&&!choice.legacy);
                c.details.hidden=false;c.details.classList.toggle("vpt-org-inactive",!available||disabled);
                c.search.disabled=disabled||!available;
                c.list.disabled=disabled||!available;
                c.summary.setAttribute("aria-disabled",String(disabled||!available));
                if(!available||disabled){c.details.open=false;c.seq++;c.loadedParent=null;clearResults(c);}
                else if(c.loadedParent!==null&&c.loadedParent!==model.parentId(level.key)){c.seq++;c.loadedParent=null;c.page=1;c.search.value="";clearResults(c);if(c.details.open)void load(c);}
            }
        }
        function clearResults(c){c.list.replaceChildren(element("option",{value:""},blank));c.status.textContent="";c.pager.replaceChildren();}
        function notify(){refresh();onChange(model.values(),model.changed());}
        function selectChoice(c,row){
            if(disabled||!model.available(c.level.key))return;
            if(model.set(c.level.key,row)){notify();}
            c.details.open=false;c.summary.focus();
        }
        function optionRow(value,label){return element("option",{value},label);}
        function valid(r){
            return r&&Array.isArray(r.items)&&Number.isInteger(r.page)&&r.page>=1&&Number.isInteger(r.total_pages)&&r.total_pages>=1
                &&r.items.every(item=>item&&typeof item.id==="string"&&item.id&&typeof item.label==="string"&&item.label)
                &&new Set(r.items.map(item=>item.id)).size===r.items.length;
        }
        async function load(c){
            if(disposed||disabled||!model.available(c.level.key))return;
            const seq=++c.seq,parentId=model.parentId(c.level.key),parentLevel=model.parentLevel(c.level.key),query=c.search.value.trim();
            c.status.textContent="Đang tải danh sách.";c.list.setAttribute("aria-busy","true");c.list.disabled=true;c.pager.replaceChildren();
            try{
                const ids=model.values();
                const r=await getOptions({kind:c.level.key,agency_id:["unit","department"].includes(c.level.key)?ids.agency?.id||"":"",unit_id:c.level.key==="department"?ids.unit?.id||"":"",search:query,page:c.page,page_size:c.size});
                if(disposed||seq!==c.seq||parentId!==model.parentId(c.level.key)||parentLevel!==model.parentLevel(c.level.key))return;
                if(!valid(r))throw new Error("Invalid catalogue response");
                c.loadedParent=parentId;c.page=r.page;
                const selected=model.values()[c.level.key],rows=[...r.items];
                if(selected.id&&!rows.some(x=>x.id===selected.id))rows.unshift({id:selected.id,label:selected.label,path_label:selected.path_label});
                c.rows=new Map(rows.map(row=>[row.id,row]));
                c.list.replaceChildren(optionRow("",blank),...rows.map(row=>optionRow(row.id,row.path_label||row.label)));
                c.list.value=selected.id||"";
                c.status.textContent=r.items.length?"":"Không có kết quả phù hợp.";
                const P=window.VPTUTQUI?.pager;
                if(P)c.pager.append(P(r,n=>{c.page=n;void load(c);},n=>{c.size=n;c.page=1;void load(c);},c.level.label.toLowerCase()));
                else if(r.total_pages>1)c.pager.append(
                    element("button",{type:"button",disabled:r.page<=1,onclick:()=>{c.page=1;void load(c);}},"Đầu"),
                    element("button",{type:"button",disabled:r.page<=1,onclick:()=>{c.page--;void load(c);}},"Trước"),
                    element("span",{},r.page+" / "+r.total_pages),
                    element("button",{type:"button",disabled:r.page>=r.total_pages,onclick:()=>{c.page++;void load(c);}},"Sau"),
                    element("button",{type:"button",disabled:r.page>=r.total_pages,onclick:()=>{c.page=r.total_pages;void load(c);}},"Cuối"));
            }catch(error){
                if(seq!==c.seq||disposed)return;clearResults(c);
                c.status.textContent="Chưa tải được danh mục. Vui lòng thử lại.";
                c.pager.append(element("button",{type:"button",onclick:()=>void load(c)},"Thử lại"));
            }finally{if(seq===c.seq&&!disposed){c.list.removeAttribute("aria-busy");c.list.disabled=disabled||!model.available(c.level.key);}}
        }
        for(const level of levels){
            const caption=element("span",{class:"vpt-org-label"},level.label),
                summaryText=element("span",{}),summary=element("summary",{},summaryText),
                search=element("input",{type:"search",maxlength:120,placeholder:"Tìm "+level.label.toLowerCase(),"aria-label":"Tìm "+level.label.toLowerCase()}),
                status=element("p",{role:"status","aria-live":"polite",class:"vpt-org-status"}),
                list=element("select",{"aria-label":"Chọn "+level.label.toLowerCase()}),
                pager=element("div",{class:"vpt-org-pager"}),legacy=element("small",{class:"vpt-org-legacy"},"Chưa đối chiếu danh mục. Giữ nguyên nếu bạn không thay đổi."),
                clear=element("button",{type:"button",class:"vpt-org-clear","aria-label":"Bỏ chọn "+level.label.toLowerCase()},"Bỏ chọn");
            const details=element("details",{class:"vpt-org-details"},summary,element("div",{class:"vpt-org-panel"},search,status,list,pager,clear)),
                cell=element("div",{class:"vpt-org-field"},caption,details,legacy);
            const c={level,summary,summaryText,search,list,status,pager,legacy,clear,details,page:1,size:pageSize,seq:0,rows:new Map(),loadedParent:null};
            controls.set(level.key,c);root.append(cell);
            summary.addEventListener("click",e=>{if(disabled||!model.available(level.key))e.preventDefault();});
            details.addEventListener("toggle",()=>{if(!details.open)return;if(disabled||!model.available(level.key)){details.open=false;return;}for(const other of controls.values())if(other!==c)other.details.open=false;void load(c);});
            let timer=null;
            search.addEventListener("input",()=>{clearTimeout(timer);c.seq++;c.page=1;timer=setTimeout(()=>{if(details.open)void load(c);},200);});
            search.addEventListener("keydown",e=>{if(e.key==="Enter"){e.preventDefault();clearTimeout(timer);c.page=1;void load(c);}});
            list.addEventListener("change",()=>{if(!list.value){selectChoice(c,{});return;}const row=c.rows.get(list.value);if(row)selectChoice(c,{id:row.id,label:row.label,path_label:row.path_label});});
            clear.addEventListener("click",()=>selectChoice(c,{}));
            details.addEventListener("keydown",e=>{if(e.key==="Escape"&&details.open){e.preventDefault();details.open=false;summary.focus();}});
            clearResults(c);
        }
        refresh();
        return Object.freeze({node:root,values:model.values,changed:model.changed,setDisabled(value){disabled=Boolean(value);refresh();},
            destroy(){disposed=true;for(const c of controls.values())c.seq++;root.remove();}});
    }
    function filter({getOptions,onChange=()=>{}}){
        const node=element("div",{class:"vpt-org-filter"}),holder=element("div"),
            status=element("select",{"aria-label":"Tình trạng thông tin"},element("option",{value:"all"},"Tất cả thông tin"),element("option",{value:"missing"},"Chưa cập nhật"),element("option",{value:"legacy"},"Chưa phân loại"));
        status.value="all";
        let selector;
        function mount(){selector?.destroy();selector=create({getOptions,mode:"filter",onChange:()=>onChange(params())});holder.replaceChildren(selector.node);}
        function params(){return {...toCatalog(selector.values()),metadata_status:status.value||"all"};}
        node.append(holder,element("div",{class:"vpt-org-filter-status"},element("label",{},"Tình trạng thông tin",status)));
        status.addEventListener("change",()=>onChange(params()));
        mount();return Object.freeze({node,params,reset(){status.value="all";mount();},destroy(){selector.destroy();node.remove();}});
    }
    function matchesPerson(p,f){
        for(const key of ["agency_id","department_id","position_id"])if(f[key]&&p.catalog?.[key]!==f[key])return false;
        if(f.unit_id&&p.catalog?.unit_id!==f.unit_id&&!(Array.isArray(p.catalog_unit_ancestors)&&p.catalog_unit_ancestors.includes(f.unit_id)))return false;
        const values=Object.values(p.catalog_state||{});
        return f.metadata_status==="missing"?values.includes("missing"):f.metadata_status==="legacy"?values.includes("legacy"):true;
    }
    function metadata(person,key){
        const field=fields[key],value=person?.[field]||"",state=person?.catalog_state?.[key+"_id"];
        return value?(state==="legacy"?value+" (Chưa phân loại)":state==="inactive"?value+" (Ngừng sử dụng)":value):"—";
    }
    function catalogPayload(selector){
        if(!selector.changed().length)return {};
        const values=selector.values();
        return {catalog:toCatalog(values),catalog_clear:selector.changed().filter(k=>!values[k].id).map(k=>k+"_id")};
    }
    window.VPTUTQOrgSelector=Object.freeze({create,createModel,fromPerson,toCatalog,filter,metadata,matchesPerson,catalogPayload,levels:defaults});
})();