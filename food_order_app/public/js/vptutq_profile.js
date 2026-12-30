/* Own profile UI. The server validates Dashboard identity and both CSRF tokens. */
(() => {
    "use strict";
    const form=document.getElementById("vpt-profile-form"), privatePage=document.getElementById("vpt-profile-private");
    const status=document.getElementById("vpt-profile-status");
    if(!form||!privatePage||!status)return;
    const save=form.querySelector('button[type="submit"]');
    const editable=["real_name","position","department","organization","phone","email","ethnicity","gender","date_of_birth"];
    const expected=[...editable,"zalo_name","display_name","name_source"];
    const fields=Object.fromEntries([...editable,"zalo_name"].map(name=>[name,form.elements.namedItem(name)]));
    const errors={real_name:"vpt-profile-name-error",phone:"vpt-profile-phone-error",email:"vpt-profile-email-error",date_of_birth:"vpt-profile-date-error"};
    let busy=false,loaded=false,baseline={};
    const dateParts=new Intl.DateTimeFormat("en-CA",{timeZone:"Asia/Ho_Chi_Minh",year:"numeric",month:"2-digit",day:"2-digit"}).formatToParts(new Date());
    const part=k=>dateParts.find(v=>v.type===k)?.value||"";
    fields.date_of_birth.max=[part("year"),part("month"),part("day")].join("-");
    function showStatus(message,error=false){
        status.textContent=message;status.dataset.error=error?"1":"0";
    }
    function errorOn(name,message){
        const f=fields[name];
        f.setCustomValidity(message);
        if(message)f.setAttribute("aria-invalid","true");else f.removeAttribute("aria-invalid");
        if(errors[name])document.getElementById(errors[name]).textContent=message;
    }
    for(const name of editable)fields[name].addEventListener("input",()=>errorOn(name,""));
    function inputValues(){return Object.fromEntries(editable.map(name=>[name,fields[name].value.trim()]));}
    function validate(values){
        for(const name of editable)errorOn(name,"");
        const phone=values.phone;
        if(phone){
            const normalized=phone.replace(/[ ()-]/g,"");
            if(!/^\+?[0-9]{7,15}$/.test(normalized)||normalized.startsWith("+0")||!/[1-9]/.test(normalized))
                errorOn("phone","Nhập số điện thoại từ 7 đến 15 chữ số, có thể kèm mã quốc gia.");
        }
        if(values.email){
            const match=/^([A-Za-z0-9!#$%&'*+/=?^_`{|}~.-]{1,64})@([A-Za-z0-9.-]+)$/.exec(values.email);
            const local=match?.[1]||"", labels=(match?.[2]||"").split(".");
            if(!match||local.startsWith(".")||local.endsWith(".")||local.includes("..")||labels.length<2||
                labels.some(x=>!/[A-Za-z0-9]/.test(x)||!/^[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?$/.test(x))||
                !/^[A-Za-z]{2,63}$/.test(labels[labels.length-1])||fields.email.validity.typeMismatch)
                errorOn("email","Địa chỉ email không đúng định dạng.");
        }
        if(fields.date_of_birth.validity.badInput||fields.date_of_birth.validity.rangeOverflow||fields.date_of_birth.validity.rangeUnderflow)
            errorOn("date_of_birth","Ngày sinh từ 01/01/1900 đến hôm nay.");
        if(window.VPTUTQUI?.validRealName?.(values.real_name)===false)
            errorOn("real_name","Nhập họ tên thực tế, không dùng chữ số hoặc ký tự không hợp lệ.");
        for(const name of ["position","department","organization","ethnicity"])
            if(/\p{C}/u.test(values[name]))errorOn(name,"Vui lòng kiểm tra ký tự trong thông tin này.");
        return form.reportValidity();
    }
    function checkPayload(data){
        return data&&typeof data==="object"&&!Array.isArray(data)&&expected.every(k=>Object.hasOwn(data,k)&&(typeof data[k]==="string"||data[k]===null));
    }
    function populate(data){
        if(!checkPayload(data))throw new Error("unavailable");
        for(const name of [...editable,"zalo_name"])fields[name].value=data[name]||"";
        baseline=inputValues();loaded=true;form.hidden=false;
        const greeting=document.getElementById("vpt-person");
        if(greeting&&data.display_name)greeting.textContent="Xin chào, "+data.display_name;
    }
    function setBusy(value){busy=value;save.disabled=value;for(const name of editable)fields[name].disabled=value;}
    async function request(method,payload){
        const base="/api/method/food_order_app.dashboard.";
        const opts={method:method==="profile"?"GET":"POST",credentials:"same-origin",cache:"no-store",redirect:"error",headers:{Accept:"application/json"}};
        if(method==="save_profile"){
            opts.headers["Content-Type"]="application/x-www-form-urlencoded;charset=UTF-8";
            opts.headers["X-Frappe-CSRF-Token"]=form.dataset.frappeCsrf;
            opts.body=new URLSearchParams({payload:JSON.stringify(payload),dashboard_csrf:form.dataset.dashboardCsrf,csrf_token:form.dataset.frappeCsrf});
        }
        const r=await fetch(base+method,opts);
        if(!r.ok){const e=new Error("request");e.status=r.status;throw e;}
        return (await r.json()).message;
    }
    window.addEventListener("pagehide",event=>{if(event.persisted)privatePage.hidden=true;});
    window.addEventListener("pageshow",event=>{if(event.persisted){privatePage.hidden=true;location.reload();}});
    form.addEventListener("submit",async e=>{
        e.preventDefault();if(!loaded||busy)return;
        const values=inputValues();if(!validate(values))return;
        const payload=Object.fromEntries(editable.filter(name=>values[name]!==baseline[name]).map(name=>[name,values[name]]));
        if(!Object.keys(payload).length){window.VPTUTQUI?.toast("Không có thay đổi.");return;}
        setBusy(true);showStatus("Đang lưu…");
        try{
            populate(await request("save_profile",payload));showStatus("");
            window.VPTUTQUI?.toast("Đã cập nhật thông tin cá nhân.");
        }catch(err){
            const msg=err.status===401||err.status===403?"Phiên đăng nhập không còn hợp lệ. Vui lòng quay lại trang chủ.":err.status===400||err.status===417||err.status===422?"Thông tin hồ sơ không hợp lệ. Vui lòng kiểm tra lại.":"Chưa xác nhận đã lưu. Tải lại để kiểm tra trước khi thử lại.";
            showStatus(msg,true);window.VPTUTQUI?.toast(msg,"error");
        }finally{setBusy(false);}
    });
    (async()=>{
        setBusy(true);
        try{populate(await request("profile"));showStatus("");}
        catch(err){showStatus(err.status===401||err.status===403?"Phiên đăng nhập không còn hợp lệ. Vui lòng quay lại trang chủ.":"Chưa tải được hồ sơ. Vui lòng tải lại trang.",true);}
        finally{setBusy(false);}
    })();
})();
