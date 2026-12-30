/* Actual linked meal editor and route/compose contract, synthetic DOM only. */
const assert=require("node:assert/strict"),fs=require("node:fs"),path=require("node:path"),vm=require("node:vm");
const base=path.join(__dirname,"../food_order_app/public/js");
const source=n=>fs.readFileSync(path.join(base,n),"utf8");
class N {
  constructor(tag,attrs={},...children){this.tag=tag;this.attrs=attrs;this.value=String(attrs.value??"");this.checked=!!attrs.checked;this.required=!!attrs.required;this.hidden=!!attrs.hidden;this.events={};this.children=[];this.parent=null;this.isConnected=true;Object.assign(this,attrs);this.append(...children);}
  append(...children){for(const c of children.flat(Infinity))if(c!=null&&c!==false){this.children.push(c);if(c instanceof N)c.parent=this;}}
  addEventListener(k,fn){(this.events[k]??=[]).push(fn);}
  emit(k){for(const fn of this.events[k]||[])fn({target:this});if(typeof this["on"+k]==="function")return this["on"+k]({target:this});}
  setAttribute(k,v){this.attrs[k]=v;}
  removeAttribute(k){delete this.attrs[k];}
  closest(q){for(let n=this;n;n=n.parent)if(q==="[hidden]"&&n.hidden)return n;return null;}
  remove(){if(this.parent)this.parent.children=this.parent.children.filter(x=>x!==this);this.isConnected=false;}
  reportValidity(){return !this.required||!!this.value;}
  querySelector(q){return find(this,n=>q==="input"&&n.tag==="input");}
  querySelectorAll(q){return list(this,n=>q.split(",").includes(n.tag));}
}
const walk=(n)=>n instanceof N?[n,...n.children.flatMap(walk)]:[];
const find=(n,fn)=>walk(n).find(fn);
const list=(n,fn)=>walk(n).filter(fn);
const txt=n=>n instanceof N?(n.textContent??n.children.map(txt).join("")):String(n);
const el=(t,a={},...c)=>new N(t,a,...c);
const btn=(label,action,primary=false)=>el("button",{onclick:action},label);
const control=(n,k,i=0)=>list(n,x=>x.attrs.name===k)[i];
const click=(n,label)=>find(n,x=>x.tag==="button"&&txt(x)===label).onclick();
let modal=null,changed=0;
const U={
 page:"events",admin:true,el,button:btn,clear:n=>{n.children=[]},actions:(...c)=>el("div",{},c),card:(...c)=>el("section",{},c),field:(label,n)=>el("label",{},label,n),
 title:(...c)=>el("h1",{},c),input:(name,value="",opts={})=>el("input",{name,value,...opts}),select:(name,options,value)=>el("select",{name,value},options.map(([v,l])=>el("option",{value:v},l))),
 check:(label,selected,action,disabled=false,hint="")=>el("label",{},el("input",{checked:selected,onchange:action,disabled}),label,hint),
 badge:v=>el("span",{},v),info:v=>el("p",{},v),empty:v=>el("p",{},v),table:(label,headers,rows)=>el("table",{},headers,rows),pager:(r,next,size)=>el("nav",{next,size}),date:v=>v,deflist:r=>el("div",{},r),
 modal:(head,body,foot,opts)=>{modal=el("dialog",{},head,body,foot);return {errors:el("p")};},closeModal(){modal=null;},localStatus(n,m){n.textContent=m;},setDirty(){changed++;},
 RequestError:class extends Error{},alive:()=>true,start:()=>1,status(){},link:(t,h)=>el("a",{href:h},t)
};
const win={VPTUTQEvents:U,confirm:()=>true};
vm.runInNewContext(source("vptutq_events_meals.js"),{window:win,Set,Map,JSON,Array,Object,String,Number,Math,queueMicrotask});
let roster=["A","B"],meta={title:"Hội nghị đầu năm",venue:"Phòng họp 1",organizer:"Văn phòng"},lookups=0;
const agencies=[{id:"agency-a",name:"Văn phòng"},{id:"agency-b",name:"Đơn vị khác"}];
const guest=id=>({id,display_name:"Khách "+id});
const editor=win.VPTUTQEventMeals.mealEditor({agencies,eventMetadata:()=>meta,guestIds:()=>roster,resolvePeople:async ids=>{lookups++;return ids.map(guest);},changed:()=>changed++});
const n=editor.node,fill=(i=0)=>{
 for(const [k,v] of Object.entries({meal_starts_on:"2027-01-03T12:00:00",meal_ends_on:"2027-01-03T13:00:00",deadline:"2027-01-03T11:00:00"}))control(n,k,i).value=v;
};
assert.equal(editor.count(),1);
assert.equal(control(n,"title").value,meta.title);assert.equal(control(n,"venue").value,meta.venue);assert.equal(control(n,"organizer_agency").value,"agency-a");
assert.equal(control(n,"meal_starts_on").value,"");assert.equal(control(n,"deadline").value,"");assert.equal(control(n,"open_registration").checked,false);
assert.throws(()=>editor.payload());fill();
const plain=x=>JSON.parse(JSON.stringify(x));
let p=plain(editor.payload());assert.deepEqual(p[0].guest_ids,["A","B"]);assert.deepEqual(p[0].notify_ids,[]);assert.equal(p[0].open_registration,false);
roster=["A","B","C"];meta={...meta,title:"Hội nghị mới",venue:"Phòng 2"};editor.refresh();assert.equal(control(n,"title").value,meta.title);assert.deepEqual(plain(editor.payload())[0].guest_ids,roster);
control(n,"title").value="Bữa trưa riêng";control(n,"title").emit("input");meta.title="Không ghi đè";editor.refresh();assert.equal(control(n,"title").value,"Bữa trưa riêng");
(async()=>{
 await click(n,"Điều chỉnh danh sách mời");assert(modal);assert.equal(lookups,1);
 const row=find(modal,x=>x.tag==="label"&&txt(x)==="Khách B");assert(row);
 const box=row.querySelector("input");box.checked=false;box.emit("change");
 click(modal,"Xác nhận");assert.deepEqual(plain(editor.payload())[0].guest_ids,["A","C"]);
 roster=["B","C","D"];editor.refresh();assert.deepEqual(plain(editor.payload())[0].guest_ids,["C"]); // preserve customized intersection
 click(n,"＋ Thêm bữa cơm");fill(1);assert.equal(editor.count(),2);
 p=plain(editor.payload());assert.deepEqual(p[1].guest_ids,roster);assert.deepEqual(p[1].notify_ids,[]);assert.equal(p[1].open_registration,false);
 meta.organizer="Không trùng";editor.refresh();assert.equal(control(n,"organizer_agency",1).value,"");assert.throws(()=>editor.payload());
 control(n,"organizer_agency",0).value="agency-a";control(n,"organizer_agency",0).emit("change");
 control(n,"organizer_agency",1).value="agency-b";control(n,"organizer_agency",1).emit("change");assert.equal(plain(editor.payload())[1].organizer_agency,"agency-b");
 control(n,"deadline",1).value="2027-01-03T14:00:00";assert.throws(()=>editor.payload());fill(1);
 // Actual event chooser source executes only the scoped paged request; no raw ID labels.
 const admin=source("vptutq_events_admin.js"),begin=admin.indexOf("    function mealEventChooser(){"),end=admin.indexOf("    function textCreator",begin);
 let shown,calls=[],selected;
 const C={...U,show:x=>shown=x,call:async(method,args)=>{calls.push([method,plain(args)]);return {page:1,items:[{id:"opaque-id",title:"Hội nghị A",organizer:"Văn phòng",starts_on:"A",ends_on:"B",state:"Planned"}],total_records:1,total_pages:1};}};
 const ctx={U:C,...C,eventState:v=>el("span",{},v),nav:(view,id)=>selected=[view,id]};
 vm.createContext(ctx);vm.runInContext(admin.slice(begin,end)+"\nrun=mealEventChooser;",ctx);ctx.run();await new Promise(r=>setImmediate(r));
 assert.equal(calls[0][0],"list_events");assert.equal(calls[0][1].meal_eligible,1);assert(!txt(shown).includes("opaque-id"));assert(txt(shown).includes("Hội nghị A"));
 click(shown,"Chọn sự kiện");assert.deepEqual(selected,["meal-create","opaque-id"]);
 // Conference leaf UI offers same-tab Dashboard route and keeps standalone form.
 const conf=source("conference.js"),cs=conf.indexOf("    function conferenceCreateChoice(){"),ce=conf.indexOf("    async function conferenceForm",cs);
 let chooser,standalone=0;const confCtx={el,button:btn,modal:(h,els)=>chooser=el("div",{},h,els),dialog:{close(){}},conferenceForm:async()=>standalone++,status:()=>{}};
 vm.createContext(confCtx);vm.runInContext(conf.slice(cs,ce)+"\nrun=conferenceCreateChoice;",confCtx);confCtx.run();
 assert.equal(find(chooser,x=>x.tag==="a").attrs.href,"/su-kien?view=meal-select");assert(!find(chooser,x=>x.tag==="a").attrs.target);
 await click(chooser,"Tạo phiên độc lập");assert.equal(standalone,1);
 assert(admin.includes('if(!editing&&accompany.checked)')&&admin.includes('common.meals=mealEditor.payload()'));
 assert(admin.includes('lockedPayload=body;lockedFile=upload')&&admin.includes('create_event",lockedPayload'));
 // Actual createEvent composition and confirmation write: no-meal old payload,
 // checked optional meal with independent deadline, one atomic request, immutable retry.
 const ae=admin.indexOf("    function createEvent(existing=null){"),az=admin.indexOf("    function renderPaged",ae);
 let eventForm,pick,captured=[],uuid=0,failedOnce=false,attempts=0,eventNav;
 const CE={...U,show:node=>eventForm=node,requireSelectionReady:()=>{},guarded:async(node,fn)=>fn(),
   call:async(method,args,opts)=>{
     captured.push({method,args:plain(args),opts});
     if(method==="meal_agencies")return agencies;
     if(method==="create_event"){attempts++;if(failedOnce){failedOnce=false;throw new Error("synthetic interrupted");}return {id:"event-created",notice_count:0,sent_count:0,meal_count:args.meals?.length||0};}
     throw new Error("Unexpected method "+method);
   }};
 const evCtx={U:CE,...CE,window:{VPTUTQEventMeals:win.VPTUTQEventMeals},crypto:{randomUUID:()=>"uuid-"+(++uuid)},dateInput:k=>CE.input(k,"",{type:"datetime-local",required:true}),
   milestones:[["creation","Khi tạo"],["before_24h","Trước 24 giờ"],["before_1h","Trước 1 giờ"],["start","Bắt đầu"],["end","Kết thúc"]],
   picker:config=>{pick=config;return {root:el("div"),known:new Map([["A",guest("A")],["B",guest("B")]]),busy:()=>false};},
   errNode:()=>el("p"),write:(method,args,options={})=>CE.call(method,args,{write:true,...options}),nav:(v,id)=>eventNav=[v,id]};
 vm.createContext(evCtx);vm.runInContext(admin.slice(ae,az)+"\nrun=createEvent;",evCtx);
 const prepare=()=>{evCtx.run();for(const [k,v] of Object.entries({title:"Hội nghị thử",organizer:"Văn phòng",venue:"Phòng 1",starts_on:"2027-01-03T09:00:00",ends_on:"2027-01-03T17:00:00",response_deadline:"2027-01-02T15:00:00"}))control(eventForm,k).value=v;
   pick.selected.add("A");pick.selected.add("B");pick.changed();
 };
 prepare();assert.equal(control(eventForm,"with_meals").checked,false);await click(eventForm,"Lưu sự kiện");await click(modal,"Xác nhận lưu");
 assert.equal(attempts,1);assert(!Object.hasOwn(captured[0].args,"meals"));assert.equal(captured.length,1);
 prepare();const toggle=control(eventForm,"with_meals");toggle.checked=true;toggle.emit("change");await new Promise(r=>setImmediate(r));
 assert.equal(captured[1].method,"meal_agencies");assert.equal(control(eventForm,"title",1).value,"Hội nghị thử");assert.equal(control(eventForm,"deadline").value,"");
 for(const [k,v] of Object.entries({meal_starts_on:"2027-01-03T12:00:00",meal_ends_on:"2027-01-03T13:00:00",deadline:"2027-01-03T11:00:00"}))control(eventForm,k).value=v;
 failedOnce=true;await click(eventForm,"Lưu sự kiện");try{await click(modal,"Xác nhận lưu");}catch(e){assert.equal(e.message,"synthetic interrupted");}
 assert.equal(attempts,2);const first=captured[2].args;assert.equal(first.meals.length,1);assert.deepEqual(first.meals[0].guest_ids,["A","B"]);assert.deepEqual(first.meals[0].notify_ids,[]);assert.equal(first.meals[0].open_registration,false);assert.equal(first.meals[0].deadline,"2027-01-03T11:00:00");
 await click(eventForm,"Kiểm tra / thử lại cùng yêu cầu");await click(modal,"Thử lại cùng yêu cầu");
 assert.equal(attempts,3);assert.deepEqual(captured[3].args,first);assert.deepEqual(eventNav,["detail","event-created"]);assert(captured.every(x=>x.method!=="create_meals"));
 console.log("R76 optional meals editor + chooser + actual compose/immutable retry synthetic UI checks PASS");
})().catch(error=>{console.error(error);process.exitCode=1});
