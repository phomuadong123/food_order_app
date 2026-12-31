const fs=require("node:fs"),assert=require("node:assert/strict"),vm=require("node:vm"),path=require("node:path");
const source=fs.readFileSync(path.join(__dirname,"../food_order_app/public/js/vptutq_org_selector.js"),"utf8");
const app=(rel)=>fs.readFileSync(path.join(__dirname,"../food_order_app",rel),"utf8");
for(const [entry,main] of [
 ["templates/includes/vptutq_events_shell.html","vptutq_events_admin.js"],
 ["www/thong-tin-ca-nhan.html","vptutq_profile.js"],
 ["www/com-hoi-nghi.html","conference.js"],
 ["www/xac-nhan-com-hoi-nghi.html","conference.js"]
]){
 const html=app(entry);assert(html.includes("vptutq_org_selector.css?v=1"));
 assert(html.indexOf("vptutq_org_selector.js?v=3")>=0);
 assert(html.indexOf("vptutq_org_selector.js?v=3")<html.indexOf(main));
}
const admin=app("public/js/vptutq_events_admin.js"),meal=app("public/js/vptutq_events_meals.js"),conference=app("public/js/conference.js");
assert(admin.includes('organizer_agency:organizer.values().organizer.id'));
assert(meal.includes('e.updateOrganizer(String(meta.organizer_agency||"")'));
assert(!meal.includes('agencyMatches='));
assert(!meal.includes('U.call("meal_agencies"'));assert(!admin.includes('U.call("meal_agencies"'));
assert(meal.includes('Org.matchesPerson(p,org.params())'));
assert(conference.includes('kind==="agency" ? null : upload'));
assert(conference.includes('api("zalo_users",{page,page_size:size,...currentQuery()})'));
assert(conference.includes('const currentQuery=()=>({search:search.value.trim(),...filter.params()})'));
assert(conference.includes('api("invited_people",{conference:name,page:invitePage,page_size:inviteSize'));
class N{
 constructor(tag){this.tag=tag;this.children=[];this.events={};this.attrs={};this.value="";this.textContent="";this.open=false;this.classList={toggle(){}};}
 append(...children){this.children.push(...children);}
 replaceChildren(...children){this.children=children;}
 setAttribute(k,v){this.attrs[k]=v;}
 removeAttribute(k){delete this.attrs[k];}
 addEventListener(k,v){this.events[k]=v;}
 focus(){this.focused=true;}
 remove(){this.removed=true;}
 emit(k){return this.events[k]?.({target:this,preventDefault(){},key:"Escape"});}
}
const doc={createElement:t=>new N(t)},window={};
vm.runInNewContext(source,{window,document:doc,Object,Set,Map,Number,String,Array,setTimeout,clearTimeout});
const S=window.VPTUTQOrgSelector,plain=x=>JSON.parse(JSON.stringify(x));
const original=S.fromPerson({catalog:{agency_id:"a",unit_id:"",department_id:"",position_id:""},organization:"Cơ quan A",unit:"Đơn vị cũ",department:"Phòng cũ",position:"Chức vụ cũ"});
const frozen=S.fromPerson({catalog:{agency_id:"a"},catalog_state:{agency_id:"inactive"},organization:"Cơ quan cũ"});
assert.equal(frozen.agency.inactive,true);assert.equal(S.metadata({organization:"Cơ quan cũ",catalog_state:{agency_id:"inactive"}},"agency"),"Cơ quan cũ (Ngừng sử dụng)");
const inactiveUI=S.create({initial:frozen,getOptions:async()=>({items:[],page:1,total_pages:1})});
assert.equal(inactiveUI.node.children[0].children[1].children[0].children[0].textContent,"Cơ quan cũ (Ngừng sử dụng)");
assert.equal(inactiveUI.values().agency.id,"a");assert.deepEqual(plain(S.catalogPayload(inactiveUI)),{});inactiveUI.destroy();
const m=S.createModel(undefined,original);
assert.equal(m.values().unit.legacy,"Đơn vị cũ");assert.equal(m.values().department.legacy,"Phòng cũ");assert.equal(m.changed().length,0);
assert.equal(m.available("department"),true);assert.equal(m.parentLevel("department"),"agency");
assert.equal(m.set("agency",{id:"a",label:"Cơ quan A"}),false);assert.equal(m.values().department.legacy,"Phòng cũ");
m.set("department",{id:"root-d",label:"Phòng trực thuộc"});assert.equal(m.values().department.id,"root-d");
m.set("unit",{id:"u",label:"Đơn vị mới"});assert.equal(m.values().department.id,"");assert.equal(m.parentLevel("department"),"unit");assert.equal(m.values().position.legacy,"Chức vụ cũ");
m.set("department",{id:"nested-d",label:"Phòng của đơn vị"});m.set("agency",{id:"b",label:"Cơ quan B"});assert.equal(m.values().unit.id,"");assert.equal(m.values().department.id,"");assert.equal(m.values().position.legacy,"Chức vụ cũ");
assert.deepEqual(plain(S.toCatalog(m.values())),{agency_id:"b",unit_id:"",department_id:"",position_id:""});
m.set("agency",{});assert.equal(m.available("department"),false);assert.throws(()=>m.set("department",{id:"d",label:"Phòng"}));
assert.equal(m.values().position.legacy,"Chức vụ cũ");
const roster=[
 {id:"in",catalog:{agency_id:"a",unit_id:"u",department_id:"d",position_id:"p"},catalog_state:{agency_id:"catalog",unit_id:"catalog",department_id:"catalog",position_id:"catalog"}},
 {id:"legacy",catalog:{agency_id:"a",unit_id:"",department_id:"",position_id:""},catalog_state:{agency_id:"catalog",unit_id:"legacy",department_id:"missing",position_id:"missing"}},
 {id:"out",catalog:{agency_id:"b",unit_id:"x",department_id:"y",position_id:"z"},catalog_state:{agency_id:"catalog",unit_id:"catalog",department_id:"catalog",position_id:"catalog"}}
];
const selected=new Set(["in","out"]);
assert.deepEqual(roster.filter(p=>S.matchesPerson(p,{agency_id:"a",unit_id:"u",department_id:"d",position_id:"p",metadata_status:"all"})).map(p=>p.id),["in"]);
assert.deepEqual(roster.filter(p=>S.matchesPerson(p,{agency_id:"a",metadata_status:"legacy"})).map(p=>p.id),["legacy"]);
assert.deepEqual(roster.filter(p=>S.matchesPerson(p,{agency_id:"a",metadata_status:"missing"})).map(p=>p.id),["legacy"]);
assert.deepEqual([...selected],["in","out"]); // Filtering never mutates selected IDs.
const descendant={id:"nested",catalog:{agency_id:"a",unit_id:"child",department_id:"d",position_id:"p"},catalog_unit_ancestors:["u","child"]};
assert(S.matchesPerson(descendant,{agency_id:"a",unit_id:"u"}));
assert(!S.matchesPerson(descendant,{agency_id:"b",unit_id:"u"}));
assert(!S.matchesPerson({...descendant,catalog_unit_ancestors:"u"},{unit_id:"u"}));
const nested=S.createModel([{key:"parent",label:"Cấp cha"}]);nested.set("parent",{id:"u2",label:"Đơn vị con",path_label:"Cơ quan / Đơn vị / Đơn vị con"});
assert.equal(nested.values().parent.path_label,"Cơ quan / Đơn vị / Đơn vị con");
assert.equal(nested.values().parent.label,"Đơn vị con");
const calls=[],choices=[],pending=[];
const ui=S.create({initial:original,getOptions(args){calls.push(plain(args));return new Promise(resolve=>pending.push(resolve));},onChange:(v,c)=>choices.push([plain(v),plain(c)])});
const walk=n=>n instanceof N?[n,...n.children.flatMap(walk)]:[];
const details=walk(ui.node).filter(n=>n.tag==="details");
const select=(i)=>walk(details[i]).find(n=>n.tag==="select");
const summary=i=>walk(details[i]).find(n=>n.tag==="summary");
const tick=()=>new Promise(r=>setImmediate(r));
const page=(items)=>({items,page:1,page_size:25,total_pages:1,total_records:items.length,has_next:false,has_previous:false});
(async()=>{
 details[2].open=true;details[2].emit("toggle");assert.deepEqual(calls[0],{kind:"department",agency_id:"a",unit_id:"",search:"",page:1,page_size:25});
 pending.shift()(page([{id:"d",label:"Phòng trực thuộc"}]));await tick();select(2).value="d";select(2).emit("change");
 assert.equal(ui.values().department.id,"d");assert(summary(2).focused);assert.equal(choices.length,1);
 details[1].open=true;details[1].emit("toggle");assert.deepEqual(calls[1],{kind:"unit",agency_id:"a",unit_id:"",search:"",page:1,page_size:25});
 pending.shift()(page([{id:"u",label:"Đơn vị mới"}]));await tick();select(1).value="u";select(1).emit("change");assert.equal(ui.values().department.id,"");
 details[2].open=true;details[2].emit("toggle");assert.deepEqual(calls[2],{kind:"department",agency_id:"a",unit_id:"u",search:"",page:1,page_size:25});
 pending.shift()(page([{id:"d2",label:"Phòng của đơn vị"}]));await tick();select(2).value="d2";select(2).emit("change");assert.equal(ui.values().department.id,"d2");
 details[3].open=true;details[3].emit("toggle");assert.deepEqual(calls[3],{kind:"position",agency_id:"",unit_id:"",search:"",page:1,page_size:25});
 pending.shift()(page([{id:"p",label:"Chuyên viên"}]));await tick();select(3).value="p";select(3).emit("change");assert.equal(ui.values().position.id,"p");
 ui.setDisabled(true);assert.equal(select(0).disabled,true);assert.equal(select(3).disabled,true);ui.destroy();assert(ui.node.removed);
 console.log("R78 catalogue hierarchy/legacy/direct+nested department/adapter/selection source-only mock PASS");
})().catch(e=>{console.error(e);process.exitCode=1});