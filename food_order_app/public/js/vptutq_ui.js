/* VPTUTQ presentation-only feedback and pagination. No network or authority. */
(() => {
    "use strict";
    const entries = new Map();
    let stack, observer, nextId=0;
    const flashKey="vptutq-conference-flash-v1";
    const node=(tag,cls,text)=>{
        const n=document.createElement(tag);
        if(cls)n.className=cls;
        if(text!==undefined)n.textContent=text;
        return n;
    };
    function rehome(){
        if(!stack||!entries.size)return;
        // A modal is in the browser top layer. Keep notices inside it while
        // open, then move the *same* stack back on close/re-render.
        const dialogs=document.querySelectorAll("dialog[open]");
        const host=dialogs.length?dialogs[dialogs.length-1]:document.body;
        if(stack.parentNode!==host)host.append(stack);
    }
    function remove(id,restore=false){
        const entry=entries.get(id);
        if(!entry)return;
        clearTimeout(entry.timer);entries.delete(id);
        const focused=entry.element.contains(document.activeElement);
        entry.element.remove();
        if(!entries.size){
            observer?.disconnect();observer=null;
            stack?.remove();stack=null;
        }
        if(restore&&focused&&entry.returnFocus?.isConnected&&!entry.returnFocus.disabled)
            entry.returnFocus.focus({preventScroll:true});
    }
    function arm(entry){
        clearTimeout(entry.timer);
        if(!entry.hover&&!entry.element.contains(document.activeElement))
            entry.timer=setTimeout(()=>remove(entry.id),entry.duration);
    }
    function toast(message,tone="success"){
        const text=String(message||"").trim().slice(0,500);
        if(!text)return;
        if(!["success","error","info","warning"].includes(tone))tone="info";
        for(const entry of entries.values()){
            if(entry.text===text&&entry.tone===tone){arm(entry);return;}
        }
        // Keep feedback bounded and never auto-remove a focused close button.
        if(entries.size>=3){
            const oldest=[...entries.values()].find(e=>!e.element.contains(document.activeElement));
            if(oldest)remove(oldest.id);
        }
        if(!stack){
            stack=node("div","vpt-toast-stack");stack.setAttribute("aria-label","Thông báo");
            observer=new MutationObserver(rehome);
            observer.observe(document.body,{childList:true,subtree:true,attributes:true,attributeFilter:["open"]});
        }
        const id=++nextId, element=node("div","vpt-toast");
        element.dataset.tone=tone;
        const icon=node("span","vpt-toast-icon",tone==="success"?"✓":tone==="error"?"!":"i");
        icon.setAttribute("aria-hidden","true");
        const body=node("div","vpt-toast-message");
        body.setAttribute("role",tone==="error"?"alert":"status");
        body.setAttribute("aria-atomic","true");
        const close=node("button","vpt-toast-close","×");close.type="button";
        close.setAttribute("aria-label","Đóng thông báo");
        element.append(icon,body,close);stack.append(element);
        const entry={id,text,tone,element,returnFocus:document.activeElement,
            duration:tone==="error"||tone==="warning"?6500:4500,hover:false,timer:null};
        entries.set(id,entry);rehome();
        // Establish the live region before adding text, and use text only.
        body.textContent=text;
        close.addEventListener("click",()=>remove(id,true));
        element.addEventListener("mouseenter",()=>{entry.hover=true;clearTimeout(entry.timer);});
        element.addEventListener("mouseleave",()=>{entry.hover=false;arm(entry);});
        element.addEventListener("focusin",()=>clearTimeout(entry.timer));
        element.addEventListener("focusout",()=>queueMicrotask(()=>{if(entries.has(id))arm(entry);}));
        arm(entry);
    }
    function clear(){for(const id of [...entries.keys()])remove(id);}
    window.addEventListener("pagehide",clear);
    function flash(message){
        // One-shot, same tab, short-lived generic success after a successful
        // native create/edit navigation. No account/session/object identifiers.
        try{sessionStorage.setItem(flashKey,JSON.stringify({text:String(message).slice(0,200),expires:Date.now()+15000}));}catch(_){}
    }
    function consumeFlash(){
        try{
            const stored=sessionStorage.getItem(flashKey);sessionStorage.removeItem(flashKey);
            if(!stored||location.pathname!=="/xac-nhan-com-hoi-nghi")return;
            const value=JSON.parse(stored);
            if(value&&typeof value.text==="string"&&value.expires>=Date.now()&&value.expires<=Date.now()+15000)
                toast(value.text,"success");
        }catch(_){}
    }
    function pager(result,onPage,onSize,title="Danh sách"){
        const root=node("nav","vpt-list-pager");
        root.setAttribute("aria-label","Phân trang "+title);
        const page=Math.max(1,Number(result?.page)||1);
        const exact=Number.isSafeInteger(result?.total_records)&&result.total_records>=0&&Number.isSafeInteger(result?.total_pages)&&result.total_pages>=1;
        const total=exact?result.total_records:null,last=exact?result.total_pages:null;
        const size=Math.max(1,Number(result?.page_size)||25);
        const summary=node("span","vpt-list-summary",exact?
            (total?(page-1)*size+1:0)+"–"+Math.min(total,page*size)+" / "+total+" bản ghi":"Trang "+page);
        summary.setAttribute("role","status");root.append(summary);
        if(typeof onSize==="function"){
            const label=node("label","vpt-list-size","Hiển thị ");
            const select=node("select");select.setAttribute("aria-label","Số dòng mỗi trang "+title);
            const values=[...new Set([10,20,25,50,100,size])].filter(x=>x<=100).sort((a,b)=>a-b);
            for(const value of values){const option=node("option","",String(value));option.value=String(value);option.selected=value===size;select.append(option);}
            select.addEventListener("change",()=>onSize(Number(select.value)));
            label.append(select,document.createTextNode(" dòng"));root.append(label);
        }
        if(exact&&last<=1)return root;
        if(exact){
            const label=node("label","vpt-list-page-number","Trang ");
            const input=node("input");input.type="number";input.min="1";input.max=String(last);
            input.value=String(page);input.inputMode="numeric";input.setAttribute("aria-label","Nhập số trang "+title);
            input.addEventListener("keydown",event=>{
                if(event.key!=="Enter")return;
                event.preventDefault();
                const wanted=Number(input.value);
                if(!Number.isInteger(wanted)||wanted<1||wanted>last){input.value=String(page);return;}
                if(wanted!==page)onPage(wanted);
            });
            label.append(input,document.createTextNode(" / "+last));root.append(label);
        }
        const nav=node("div","vpt-list-navigation");
        function add(label,target,disabled){
            const button=node("button","",label);button.type="button";button.disabled=disabled;
            button.addEventListener("click",()=>{if(!button.disabled&&target!==page)onPage(target);});
            nav.append(button);
        }
        add("Đầu",1,page<=1);add("Trước",Math.max(1,page-1),page<=1);
        add("Sau",page+1,exact?page>=last:!result?.has_next);
        if(exact)add("Cuối",last,page>=last);
        root.append(nav);return root;
    }
    // Names supplied with source metadata by the server are display-only.
    // A legacy unsourced label must never be presented as a verified full name.
    function personName(p){
        if(!p || typeof p!=="object")return "Chưa có họ tên";
        const name=typeof p.display_name==="string"?p.display_name.trim():"";
        if(name)return name;
        const real=typeof p.real_name==="string"?p.real_name.trim():"";
        const zalo=typeof p.zalo_name==="string"?p.zalo_name.trim():"";
        if(real)return real;
        if(zalo)return "Tên Zalo: "+zalo;
        const old=typeof p.full_name==="string"&&p.full_name.trim()||typeof p.guest_name==="string"&&p.guest_name.trim();
        return old?"Tên ghi nhận trước đây: "+old:"Chưa có họ tên";
    }
    function actorName(p){
        if(!p || typeof p!=="object")return "Không ghi nhận người thực hiện";
        const type=p.actor_name_source;
        if(type==="automatic")return "Tự động";
        const name=typeof p.actor_name==="string"?p.actor_name.trim():"";
        return ["real","zalo","native","historical"].includes(type)&&name?name:"Không ghi nhận người thực hiện";
    }
    function validRealName(value){
        if(typeof value!=="string"||/\p{C}/u.test(value))return false;
        const name=value.normalize("NFC").trim().replace(/\s+/g," ");
        return !name||([...name].length<=140&&/\p{L}/u.test(name)&&/^[\p{L}\p{M} '’.‐‑-]+$/u.test(name));
    }
    window.VPTUTQUI=Object.freeze({toast,clear,flash,consumeFlash,pager,personName,actorName,validRealName});
})();
