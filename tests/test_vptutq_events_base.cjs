/* Scoped mock transport tests, no browser/runtime/real data. */
const assert=require("node:assert/strict");
const fs=require("node:fs");
const vm=require("node:vm");
const path=require("node:path");
const file=path.join(__dirname,"../food_order_app/public/js/vptutq_events_base.js");
function environment(){
    let submitted=null,redirected=null,fetches=[];
    class Node {
        constructor(tag="div"){this.tagName=tag;this.children=[];this.dataset={};this.attrs={};this.disabled=false;this.open=false;this.isConnected=true;}
        append(...nodes){this.children.push(...nodes)}
        replaceChildren(){this.children=[]}
        setAttribute(k,v){this.attrs[k]=String(v);if(k==="disabled")this.disabled=true}
        removeAttribute(k){delete this.attrs[k]}
        addEventListener(){}
        contains(){return false}
        focus(){}
        submit(){submitted=this}
        close(){this.open=false}
        showModal(){this.open=true}
    }
    const app=new Node(), content=new Node(), live=new Node(),dialog=new Node("dialog");
    app.dataset={page:"events",admin:"1",kitchen:"0",dashboardCsrf:"dash-secret",frappeCsrf:"frappe-secret"};
    const nodes={"vpt-event-app":app,"vpt-event-content":content,"vpt-event-status":live,"vpt-event-dialog":dialog};
    const doc={cookie:"lunch_dashboard_csrf=dash-secret",getElementById:id=>nodes[id],createElement:t=>new Node(t),createTextNode:v=>String(v),body:new Node("body"),addEventListener(){},activeElement:null};
    const win={addEventListener(){},confirm:()=>true};
    const loc={replace:v=>{redirected=v;}};
    const fetch=async (url,opts)=>{fetches.push({url,opts});return {ok:true,status:200,json:async()=>({message:{ok:true}}),headers:{get:()=>""}};};
    const ctx={document:doc,window:win,location:loc,Node,URLSearchParams,FormData,Blob,URL,setTimeout,fetch,File:globalThis.File,console};
    vm.createContext(ctx);vm.runInContext(fs.readFileSync(file,"utf8"),ctx);
    return {U:win.VPTUTQEvents,doc,app,fetches,submitted:()=>submitted,redirected:()=>redirected};
}
(async()=>{
    const e=environment(),u=e.U;
    assert.equal(e.app.dataset.dashboardCsrf,undefined);
    assert.equal(e.app.dataset.frappeCsrf,undefined);
    await u.call("directory",{search:"Nguyễn",page:2,page_size:25});
    const q=e.fetches[0];assert.match(q.url,/^\/api\/method\/food_order_app\.vptutq_events\.api\.directory\?/);
    assert.equal(q.opts.credentials,"same-origin");assert.equal(q.opts.cache,"no-store");assert.equal(q.opts.redirect,"error");
    assert.equal(q.url.includes("dash-secret"),false);
    await u.call("save_group",{group_id:null,revision:null,title:"Nhóm",visibility:"Private",members:["opaque-1"]},{write:true});
    const p=e.fetches[1];assert.equal(p.url,"/api/method/food_order_app.vptutq_events.api.save_group");
    assert.deepEqual(JSON.parse(p.opts.body.get("payload")).members,["opaque-1"]);
    assert.equal(p.opts.body.get("dashboard_csrf"),"dash-secret");assert.equal(p.opts.body.get("csrf_token"),"frappe-secret");
    assert.equal(p.opts.headers["X-Frappe-CSRF-Token"],"frappe-secret");
    await assert.rejects(()=>u.call("arbitrary_method",{}));assert.equal(e.fetches.length,2);
    await u.call("report",{kind:"meal",scope:"all"});
    assert.match(e.fetches[2].url,/vptutq_events\.reporting\.report\?/);
    await u.call("filter_options",{option:"creator",search:"Nguyễn",page:1,page_size:25});
    assert.match(e.fetches[3].url,/vptutq_events\.reporting\.filter_options\?option=creator/);
    u.enterConference("conf-001");const f=e.submitted();assert.ok(f);assert.equal(f.attrs.action,"/api/method/food_order_app.dashboard.enter");
    const fields=Object.fromEntries(f.children.map(n=>[n.attrs.name,n.value]));
    assert.deepEqual(fields,{target:"event_meal",conference_id:"conf-001",dashboard_csrf:"dash-secret",csrf_token:"frappe-secret"});
    assert.equal(u.historyMealTarget({event_id:null,conference_id:"legacy-own-101",conference_status:"Đã chốt"}),"history_conference");
    assert.equal(u.historyMealTarget({event_id:"event-1",conference_id:"linked",conference_status:"Đã chốt"}),"event_meal");
    assert.equal(u.historyMealTarget({event_id:null,conference_id:"draft",conference_status:"Bản nháp"}),null);
    assert.equal(u.historyMealTarget({event_id:"event",conference_id:"linked-draft",conference_status:"Bản nháp"}),null);
    assert.equal(u.historyEventOpen({event_id:"event",withdrawn:true,can_open:false}),false);
    assert.equal(u.historyEventOpen({event_id:"event",withdrawn:false,can_open:true}),true);
    u.enterConference("legacy-own-101","history_conference");
    const legacy=e.submitted();
    assert.deepEqual(Object.fromEntries(legacy.children.map(n=>[n.attrs.name,n.value])),{target:"history_conference",conference_id:"legacy-own-101",dashboard_csrf:"dash-secret",csrf_token:"frappe-secret"});
    u.enterConference("conf-foreign","arbitrary");
    assert.equal(e.submitted(),legacy);
    const b={disabled:false};let effects=0,release;
    const job=u.guarded(b,async()=>{effects++;await new Promise(r=>{release=r;});});
    await u.guarded(b,async()=>{effects++});assert.equal(effects,1);release();await job;
    const picked=new Set(["p1"]),changes=[];
    const coordinator=u.selectionCoordinator(picked,()=>changes.push([...picked].sort().join(",")));
    assert.equal(coordinator.changed(),false);
    // Overlap from two groups is deduplicated; bulk add and bulk remove both
    // notify the single review observer, duplicate unchanged selection does not.
    ["p1","p2","p3"].forEach(id=>picked.add(id));
    assert.equal(coordinator.changed(),true);picked.add("p3");assert.equal(coordinator.changed(),false);
    ["p1","p2"].forEach(id=>picked.delete(id));assert.equal(coordinator.changed(),true);
    assert.deepEqual(changes,["p1,p2,p3","p3"]);
    let endBulk,bulkEffects=0;
    const first=coordinator.exclusive(async()=>{bulkEffects++;await new Promise(r=>{endBulk=r;});});
    assert.equal(await coordinator.exclusive(async()=>{bulkEffects++;}),false);
    assert.throws(()=>u.requireSelectionReady(coordinator.busy),/Đang đối chiếu/);
    endBulk();assert.equal(await first,true);assert.equal(bulkEffects,1);assert.equal(coordinator.busy(),false);assert.doesNotThrow(()=>u.requireSelectionReady(coordinator.busy));
    // Actual accepted retry and pre-start edit routes, exact protected payload.
    await u.call("retry_notice",{notice_type:"event",notice_id:"notice-01",reason:"Đã đối soát lỗi gửi"},{write:true});
    const retry=e.fetches[e.fetches.length-1];assert.match(retry.url,/vptutq_events\.api\.retry_notice$/);
    assert.deepEqual(JSON.parse(retry.opts.body.get("payload")),{notice_type:"event",notice_id:"notice-01",reason:"Đã đối soát lỗi gửi"});
    await u.call("event_edit_data",{event_id:"event-1"});
    assert.match(e.fetches[e.fetches.length-1].url,/event_edit_data\?event_id=event-1$/);
    const update={event_id:"event-1",revision:2,metadata:{title:"Sự kiện"},response_deadline:"2027-01-05T08:00",guest_ids:["p1"],notify_ids:[],milestones:{creation:false},attachment_action:"replace"};
    const f2=new File(["synthetic"],"giay-moi.pdf",{type:"application/pdf"});
    await u.call("update_event",update,{write:true,file:f2});
    const req2=e.fetches[e.fetches.length-1];assert.match(req2.url,/vptutq_events\.api\.update_event$/);
    assert.deepEqual(JSON.parse(req2.opts.body.get("payload")),update);
    assert.equal(req2.opts.body.get("invitation").name,"giay-moi.pdf");assert.equal(req2.opts.headers["Content-Type"],undefined);
    const beforeConceal=e.fetches.length;
    e.doc.cookie="lunch_dashboard_csrf=another-owner";
    await assert.rejects(()=>u.call("list_events",{}));
    assert.equal(e.fetches.length,beforeConceal);assert.equal(e.app.hidden,true);assert.equal(e.redirected(),"/trang-chu");
    console.log("PASS fixed transport/role/CSRF/native handoff/in-flight/conceal + unique selection/bulk reentry checks (mock only)");
})().catch(e=>{console.error(e.message);process.exit(1);});
