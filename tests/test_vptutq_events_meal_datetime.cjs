/* Source-level DOM fixture for the measured meal datetime step mismatch.
 * Execute the real base input/element helpers and meal create form/submit.
 * The deterministic validity mock models the browser's measured seconds vs
 * default 60-second step; no browser/UAT or real endpoint is claimed here. */
const assert=require("node:assert/strict");
const fs=require("node:fs");
const vm=require("node:vm");
const path=require("node:path");
const {test}=require("node:test");
const folder=path.join(__dirname,"../food_order_app/public/js");
class Node {
    constructor(tag="div"){this.tagName=tag;this.attrs={};this.children=[];this.dataset={};this.events={};this.value="";this.checked=false;this.required=false;this.isConnected=true;this.disabled=false;this.classList={toggle(){}};}
    append(...nodes){this.children.push(...nodes)}
    replaceChildren(...nodes){this.children=nodes}
    remove(){this.isConnected=false;}
    setAttribute(k,v){this.attrs[k]=String(v);if(k==="required")this.required=true;if(k==="checked")this.checked=true;}
    removeAttribute(k){delete this.attrs[k]}
    addEventListener(k,fn){this.events[k]=fn}
    focus(){}
    reportValidity(){
        if(this.required&&!this.value) return false;
        if(this.attrs.type==="datetime-local"&&this.value){
            const [,sec="0"]=this.value.match(/T\d\d:\d\d(?::(\d\d))?$/)||[];
            return Number(sec)%Number(this.attrs.step||60)===0;
        }
        return true;
    }
}
function descendants(node){
    if(!(node instanceof Node)) return [];
    return [node,...node.children.flatMap(descendants)];
}
function text(node){return node instanceof Node ? node.children.map(text).join("") : String(node);}
function inputNodes(form,name){return descendants(form).filter(n=>n.attrs.name===name);}
function button(form,label){
    const matches=descendants(form).filter(n=>n.tagName==="button"&&text(n)===label);
    assert.ok(matches.length,label);
    return matches[0];
}
test("meal creation preserves required/optional fields and exact seconds before review/submit",async()=>{
    const app=new Node(),content=new Node(),live=new Node(),dialog=new Node("dialog");
    app.dataset={page:"events",admin:"1",kitchen:"0",dashboardCsrf:"synthetic-dash",frappeCsrf:"synthetic-frappe"};
    const nodes={"vpt-event-app":app,"vpt-event-content":content,"vpt-event-status":live,"vpt-event-dialog":dialog};
    const doc={cookie:"lunch_dashboard_csrf=synthetic-dash",getElementById:id=>nodes[id],createElement:t=>new Node(t),
        createTextNode:v=>String(v),body:new Node("body"),addEventListener(){},activeElement:null};
    const win={addEventListener(){},confirm:()=>true};
    const ctx={document:doc,window:win,Node,URLSearchParams,FormData,Blob,URL,setTimeout,queueMicrotask,
        clearTimeout,File:globalThis.File,console,crypto:{randomUUID:()=>"11111111-1111-4111-8111-111111111111"}};
    vm.createContext(ctx);vm.runInContext(fs.readFileSync(path.join(folder,"vptutq_events_base.js"),"utf8"),ctx);
    const real=win.VPTUTQEvents;
    let form=null,modal=null,errors=[],writes=[],saved=false;
    win.VPTUTQEvents={...real,start:()=>1,alive:()=>true,status(){},setDirty(){},
        show:n=>{form=n;},localStatus:(_node,msg)=>errors.push(msg),closeModal(){},
        modal:(heading,body,footer)=>{modal={heading,body,footer};return {errors:new Node("p")};},
        guarded:async(_btn,fn)=>fn(),call:async(name,args,opts)=>{
            if(name==="event_detail")return {id:"E",title:"Hội nghị",event_code:"SK-E",state:"Upcoming",can_edit_basic:true,organizer:"Đơn vị",organizer_agency:"AG",venue:"Nhà ăn",starts_on:"2026-12-27 08:00",ends_on:"2026-12-27 18:00"};
            if(name==="event_meal_candidates")return {items:[{id:"G1",full_name:"Khách"}]};
            if(name==="org_options")return {page:1,total_pages:1,total_records:1,items:[{id:"AG",label:"Đơn vị"}]};
            assert.equal(name,"create_meals");assert.equal(opts.write,true);writes.push(args);return {items:[{},{}]};
        }};
    vm.runInContext(fs.readFileSync(path.join(folder,"vptutq_org_selector.js"),"utf8"),ctx);
    vm.runInContext(fs.readFileSync(path.join(folder,"vptutq_events_meals.js"),"utf8"),ctx);
    await win.VPTUTQEventMeals.create("E",()=>{saved=true},()=>{});
    button(form,"＋ Thêm bữa cơm").events.click();
    const expected={meal_starts_on:true,meal_ends_on:true,registration_starts_on:false,deadline:true};
    for(const [name,required] of Object.entries(expected)){
        const controls=inputNodes(form,name);assert.equal(controls.length,2);
        for(const n of controls){
            assert.equal(n.attrs.type,"datetime-local");
            assert.equal(n.attrs.step,"1");
            assert.equal(n.required,required);
        }
    }
    button(form,"＋ Thêm mốc thông báo").events.click();
    const notice=inputNodes(form,"notify_time")[0];
    assert.equal(notice.attrs.type,"datetime-local");
    assert.equal(notice.attrs.step,"1");assert.equal(notice.required,true);
    // Required controls still block before any review or submit.
    await button(form,"Lưu các bữa cơm").events.click();
    assert.equal(modal,null);assert.equal(writes.length,0);assert.match(errors.pop(),/bắt buộc/);
    for(let i=0;i<2;i++){
        inputNodes(form,"title")[i].value="Bữa "+(i+1);inputNodes(form,"title")[i].events.input();
        assert.equal(inputNodes(form,"organizer_agency")[i].value,"AG");
        inputNodes(form,"venue")[i].value="Nhà ăn";inputNodes(form,"venue")[i].events.input();
        inputNodes(form,"meal_starts_on")[i].value="2026-12-27T12:30:17";
        inputNodes(form,"meal_ends_on")[i].value="2026-12-27T13:30:23";
        inputNodes(form,"deadline")[i].value="2026-12-27T12:20:19";
    }
    inputNodes(form,"registration_starts_on")[1].value="2026-12-27T11:45:11";
    notice.value="2026-12-27T12:10:29";
    // Measured valid whole-second values, no rounding and optional blank stays blank.
    for(const name of Object.keys(expected))for(const n of inputNodes(form,name))assert.equal(n.reportValidity(),true);
    assert.equal(notice.reportValidity(),true);
    await button(form,"Lưu các bữa cơm").events.click();
    assert.equal(modal.heading,"Rà soát các bữa cơm");assert.equal(writes.length,0);
    await button(modal.footer,"Xác nhận lưu").events.click();
    assert.equal(writes.length,1);assert.equal(saved,true);
    const meals=writes[0].meals;
    assert.equal(meals.length,2);
    for(const m of meals){
        assert.equal(m.meal_starts_on,"2026-12-27T12:30:17");
        assert.equal(m.meal_ends_on,"2026-12-27T13:30:23");
        assert.equal(m.deadline,"2026-12-27T12:20:19");
    }
    assert.equal(meals[0].registration_starts_on,null);
    assert.equal(meals[1].registration_starts_on,"2026-12-27T11:45:11");
    assert.deepEqual(Array.from(meals[0].notify_times),["2026-12-27T12:10:29"]);
});
