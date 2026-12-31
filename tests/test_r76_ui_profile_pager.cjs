/* Synthetic source-level UI regression. No browser/provider/network/site/accounts. */
const assert=require("node:assert/strict"),fs=require("node:fs"),vm=require("node:vm"),path=require("node:path");
const js=path.join(__dirname,"../food_order_app/public/js");
const source=name=>fs.readFileSync(path.join(js,name),"utf8");
class Node {
    constructor(tag){this.tag=tag;this.children=[];this.attrs={};this.events={};this.dataset={};this.value="";this.disabled=false;this.hidden=false;this.textContent="";this.validity={};this.classList={toggle(){}};}
    append(...children){this.children.push(...children);}
    replaceChildren(...children){this.children=children;}
    focus(){}
    remove(){}
    setAttribute(k,v){this.attrs[k]=String(v);}
    removeAttribute(k){delete this.attrs[k];}
    addEventListener(k,v){this.events[k]=v;}
    setCustomValidity(s){this.custom=s;}
}
const doc={createElement:t=>new Node(t),createTextNode:t=>t};
const win={addEventListener(){}};
vm.runInNewContext(source("vptutq_ui.js"),{document:doc,window:win,Map,Set,Number});
const U=win.VPTUTQUI;
assert.equal(U.personName({real_name:"Khách Thử",zalo_name:"Nick"}),"Khách Thử");
assert.equal(U.personName({display_name:"Tên Zalo: Nick",full_name:"Old"}),"Tên Zalo: Nick");
assert.equal(U.personName({zalo_name:"Nick"}),"Tên Zalo: Nick");
assert.equal(U.personName({full_name:"Old"}),"Tên ghi nhận trước đây: Old");
assert.equal(U.personName({zalo_id:"PRIVATE-ID"}),"Chưa có họ tên");
assert.equal(U.actorName({actor_name:"Người Thực Hiện",actor_name_source:"real"}),"Người Thực Hiện");
assert.equal(U.actorName({actor_name:"Frappe",actor_name_source:"unknown"}),"Không ghi nhận người thực hiện");
assert.equal(U.actorName({actor_name:"anything",actor_name_source:"automatic"}),"Tự động");
assert.equal(U.validRealName("Nguyễn Thị Ánh"),true);
assert.equal(U.validRealName("O’Connor ‐ Nguyễn"),true);
assert.equal(U.validRealName("123"),false);
assert.equal(U.validRealName("<b>"),false);
assert.equal(U.validRealName(""),true);
let actions=[];
const nav=U.pager({page:1,page_size:10,total_records:11,total_pages:2},p=>actions.push(["page",p]),n=>actions.push(["size",n]));
const [summary,size,page,navigation]=nav.children;
assert.equal(summary.textContent,"1–10 / 11 bản ghi");
const input=page.children[0],select=size.children[0];
assert.equal(input.type,"number");assert.equal(input.min,"1");assert.equal(input.max,"2");
assert.equal(navigation.children[0].disabled,true);assert.equal(navigation.children[1].disabled,true);
input.value="999";input.events.keydown({key:"Enter",preventDefault(){}});assert.equal(input.value,"1");
input.value="2";input.events.keydown({key:"Enter",preventDefault(){}});navigation.children[3].events.click();
select.value="25";select.events.change();
assert.deepEqual(actions,[["page",2],["page",2],["size",25]]);
console.log("R76 names/actors/pager source PASS");
const names=["real_name","position","department","organization","unit","phone","email","ethnicity","gender","date_of_birth","zalo_name"];
const fields=Object.fromEntries(names.map(n=>[n,new Node("input")]));
const profile={...Object.fromEntries(names.map(n=>[n,""])),zalo_name:"Nickname",display_name:"Tên Zalo: Nickname",name_source:"zalo",ethnicity_ref:"",ethnicity_state:"missing",catalog:{agency_id:"",unit_id:"",department_id:"",position_id:""}};
const form=new Node("form"),save=new Node("button"),privatePage=new Node("main"),status=new Node("p"),greet=new Node("span");
form.hidden=true;form.dataset={dashboardCsrf:"synthetic-dashboard",frappeCsrf:"synthetic-native"};
form.querySelector=()=>save;form.elements={namedItem:n=>fields[n]};
form.reportValidity=()=>!Object.values(fields).some(f=>f.custom);
const elements={"vpt-profile-form":form,"vpt-profile-private":privatePage,"vpt-profile-status":status,"vpt-person":greet,"vpt-profile-org":new Node("div"),"vpt-profile-ethnicity":new Node("div")};
for(const id of ["vpt-profile-name-error","vpt-profile-phone-error","vpt-profile-email-error","vpt-profile-date-error"])elements[id]=new Node("small");
let calls=[],toasts=[],events={},reload=false;
const context={document:{getElementById:id=>elements[id],createElement:t=>new Node(t)},window:{addEventListener:(k,v)=>events[k]=v,VPTUTQUI:{toast:(...args)=>toasts.push(args),validRealName:U.validRealName}},
    Intl,Date,URLSearchParams,setTimeout,clearTimeout,location:{reload(){reload=true;}},fetch:async(url,opts)=>{
        calls.push({url,opts});
        if(url.includes("organization_catalog.options?")){assert.equal(new URL("https://fixture.invalid"+url).searchParams.get("kind"),"ethnicity");return {ok:true,json:async()=>({message:{items:[{id:"QA-E",label:"Dân tộc QA"}],page:1,total_pages:1,total_records:1}})};}
        let result={...profile};
        if(opts.method==="POST"){const changes=JSON.parse(opts.body.get("payload"));Object.assign(result,changes);if(Object.hasOwn(changes,"ethnicity_ref")){result.ethnicity=changes.ethnicity_ref?"Dân tộc QA":"";result.ethnicity_state=changes.ethnicity_ref?"catalog":"missing";}result.display_name=changes.real_name||"Tên Zalo: Nickname";}
        return {ok:true,json:async()=>({message:result})};
    }};
vm.runInNewContext(source("vptutq_org_selector.js"),context);
vm.runInNewContext(source("vptutq_profile.js"),context);
const tick=()=>new Promise(r=>setImmediate(r));
(async()=>{
    await tick();assert.equal(form.hidden,false);assert.equal(fields.real_name.value,"");assert.equal(fields.zalo_name.value,"Nickname");assert.equal(greet.textContent,"Xin chào, Nickname");assert.equal(calls.length,1);
    assert.equal(calls[0].url,"/api/method/food_order_app.dashboard.profile");assert.equal(calls[0].opts.cache,"no-store");
    const submit=()=>form.events.submit({preventDefault(){}});
    fields.real_name.value="123";fields.phone.value="abc";fields.email.value="not-email";fields.date_of_birth.validity.rangeUnderflow=true;
    await submit();assert.equal(calls.length,1);assert.ok(fields.real_name.custom);assert.ok(fields.phone.custom);assert.ok(fields.email.custom);assert.ok(fields.date_of_birth.custom);
    fields.phone.value="+0 900 123 456";fields.email.value="name@example.test";fields.date_of_birth.validity.rangeUnderflow=false;fields.real_name.value="Khách Kiểm thử";await submit();assert.equal(calls.length,1);assert.ok(fields.phone.custom);
    fields.phone.value="+84 900 123 456";fields.email.value="name@example.test";fields.date_of_birth.validity.rangeUnderflow=false;
    fields.real_name.value="Khách Kiểm thử";await submit();assert.equal(calls.length,2);
    const post=calls[1];assert.equal(post.url,"/api/method/food_order_app.dashboard.save_profile");assert.equal(post.opts.method,"POST");
    assert.deepEqual([...post.opts.body.keys()].sort(),["csrf_token","dashboard_csrf","payload"]);
    assert.deepEqual(JSON.parse(post.opts.body.get("payload")),{real_name:"Khách Kiểm thử",phone:"+84 900 123 456",email:"name@example.test"});
    assert.equal(post.opts.body.get("dashboard_csrf"),"synthetic-dashboard");assert.equal(post.opts.body.get("csrf_token"),"synthetic-native");
    assert.equal(greet.textContent,"Xin chào, Khách Kiểm thử");assert.equal(form.hidden,false);
    await submit();assert.equal(calls.length,2);
    fields.real_name.value="";await submit();assert.equal(calls.length,3);assert.equal(greet.textContent,"Xin chào, Nickname");
    const ethnicity=()=>elements["vpt-profile-ethnicity"].children[0].children[0].children[1];
    const detail=ethnicity();detail.open=true;detail.events.toggle();await tick();
    const picker=detail.children[1].children[2];picker.value="QA-E";picker.events.change();
    await submit();assert.deepEqual(JSON.parse(calls.at(-1).opts.body.get("payload")),{ethnicity_ref:"QA-E"});
    ethnicity().children[1].children[4].events.click();await submit();
    assert.deepEqual(JSON.parse(calls.at(-1).opts.body.get("payload")),{ethnicity_ref:"",ethnicity_clear:true});
    events.pagehide({persisted:true});assert.equal(privatePage.hidden,true);
    events.pageshow({persisted:true});assert.equal(reload,true);
    console.log("R76 own profile mock validation/POST/privacy PASS");
})().catch(e=>{console.error(e);process.exitCode=1;});
