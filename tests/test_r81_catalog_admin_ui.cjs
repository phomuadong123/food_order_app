/* R81 actual admin UI module exercised against a synthetic no-network DOM adapter. */
const assert=require("node:assert/strict"),fs=require("node:fs"),vm=require("node:vm"),path=require("node:path");
const source=fs.readFileSync(path.join(__dirname,"../food_order_app/public/js/vptutq_catalog_admin.js"),"utf8");
class Node{
 constructor(tag,a={},c=[]){this.tag=tag;this.attrs={...a};this.children=[];this.events={};this.value=a.value||"";this.disabled=!!a.disabled;this.files=[];for(const [k,v] of Object.entries(a))if(k.startsWith("on"))this.events[k.slice(2)]=v;this.append(...c);}
 append(...c){this.children.push(...c.flat(Infinity).filter(x=>x!=null));}
 setAttribute(k,v){this.attrs[k]=v;}removeAttribute(k){delete this.attrs[k];}addEventListener(k,v){this.events[k]=v;}focus(){}reportValidity(){return true;}click(){if(!this.disabled)return this.events.click?.();}
 get textContent(){return this.children.map(x=>x instanceof Node?x.textContent:String(x)).join("");}set textContent(v){this.children=[v];}
}
const el=(t,a,...c)=>new Node(t,a,c),button=(l,f,p,a)=>el("button",{onclick:f,...a},l),clear=n=>{n.children=[];};
const calls=[],saved=[],errors=[];let shown,modal,selector;
const row=k=>({kind:k,id:"QA-"+k,code:"QA-code",label:"QA label",abbreviation:"",notes:"",parent_id:["unit","department"].includes(k)?"QA-parent":"",agency_id:["unit","department"].includes(k)?"QA-parent":"",unit_id:k==="department"?"QA-unit":"",hierarchy_valid:true,ancestry:k==="unit"?"QA agency / QA label":k==="agency"?"QA label":"QA agency / QA unit / QA label",revision:"a".repeat(64),active:true,can_edit:true,can_disable:true});
const Org={create:o=>{let v=o.initial||{};const a={node:el("org",{}),values:()=>v,destroy(){},setDisabled(){},choose(x){v=x;o.onChange?.();}};selector=a;return a;}};
let previewValid=false;
const U={page:"catalog",admin:true,el,clear,button,actions:(...c)=>el("actions",{},c),title:(...c)=>el("title",{},c),card:(...c)=>el("card",{},c),field:(...c)=>el("field",{},c),
 input:(name,value,opts)=>el("input",{name,value,...opts}),select:(name,options,value)=>el("select",{name,value},options.map(x=>x[1])),badge:(...c)=>el("badge",{},c),info:(...c)=>el("info",{},c),empty:(...c)=>el("empty",{},c),table:(...c)=>el("table",{},c),pager:()=>el("pager",{}),metrics:(...c)=>el("metrics",{},c),deflist:(...c)=>el("deflist",{},c),
 start:()=>1,alive:()=>true,show:n=>shown=n,localStatus(){},status(){},RequestError:Error,guarded:async(b,f)=>{if(b.disabled)return;try{await f();}catch(e){errors.push(e);}},modal:(title,body,footer)=>{modal={title,body,footer,errors:el("errors",{})};return modal;},closeModal(){modal=null;},saveBlob:(b,n)=>saved.push(n),
 call:async(method,params,opts)=>{calls.push({method,params:JSON.parse(JSON.stringify(params)),opts});if(method==="org_manage_list"){const items=[row(params.kind)];if(params.parent_id==="QA-agency"&&params.kind==="unit")items.push({...row("unit"),id:"QA-invalid",code:"QA-invalid",label:"QA invalid",hierarchy_valid:false});return {items,page:1,total_pages:1,total_records:items.length,page_size:25};}
 if(method==="org_save_item")return {item:row(params.kind),created:!params.id};
 if(method==="org_set_item_state")return {item:{...row(params.kind),active:params.active}};
 if(method==="org_preview_import")return {rows:[],counts:{},valid:previewValid,preview_digest:"b".repeat(64)};
 if(method==="org_apply_import")return {created:1};return {}; }
};
const ctx={window:{VPTUTQEvents:U,VPTUTQOrgSelector:Org}};
const walk=(n,p)=>n instanceof Node?(p(n)?n:n.children.map(x=>walk(x,p)).find(Boolean)):undefined;
const by=(n,label)=>walk(n,x=>x.tag==="button"&&x.textContent===label);
const name=(n,k)=>walk(n,x=>x.attrs.name===k);
const tick=()=>new Promise(r=>setImmediate(r));
(async()=>{
 vm.runInNewContext(source,ctx);await tick();assert.equal(calls[0].params.kind,"agency");
 const tab=walk(shown,n=>n.attrs.id==="vpt-catalog-tab-unit");assert.ok(tab);
 tab.events.keydown({key:"ArrowRight",preventDefault(){}});await tick();assert.equal(calls.at(-1).params.kind,"department");
 selector.choose({agency:{id:"A"},unit:{id:"U"}});await tick();assert.deepEqual(calls.at(-1).params,{kind:"department",search:"",status:"all",agency_id:"A",unit_id:"U",page:1,page_size:25});
 await by(shown,"Thêm mới").click();name(modal.body,"catalog_code").value="QA-NEW";name(modal.body,"catalog_label").value="QA new";await by(modal.footer,"Lưu thông tin").click();await tick();
 let m=calls.find(x=>x.method==="org_save_item");assert.equal(m.params.parent_id,"U");assert.equal(Object.hasOwn(m.params,"agency_id"),false);assert.equal(Object.hasOwn(m.params,"unit_id"),false);assert.equal(m.params.id,"");assert.equal(m.opts.write,true);
 await by(shown,"Cập nhật").click();assert.equal(name(modal.body,"catalog_code").attrs.readonly,true);await by(modal.footer,"Lưu thông tin").click();await tick();m=calls.filter(x=>x.method==="org_save_item").at(-1);assert.equal(m.params.id,"QA-department");assert.equal(m.params.revision,"a".repeat(64));assert.equal(m.params.code,"QA-code");
 await by(shown,"Ngừng sử dụng").click();await by(modal.footer,"Xác nhận ngừng sử dụng").click();await tick();assert.equal(calls.find(x=>x.method==="org_set_item_state").params.active,false);
 await by(shown,"Xuất Excel").click();assert.equal(calls.at(-1).params.unit_id,"U");await by(shown,"Xuất tất cả").click();assert.equal(calls.at(-1).params.kind,"all");assert.equal(saved.length,2);
 await by(shown,"Nhập Excel").click();const file=name(modal.body,"catalog_file");file.files=[{synthetic:true}];await by(modal.body,"Xem trước kết quả").click();assert.equal(by(modal.body,"Xác nhận nhập").disabled,true);
 previewValid=true;await by(modal.body,"Xem trước kết quả").click();const exact=file.files[0];await by(modal.body,"Xác nhận nhập").click();await tick();m=calls.find(x=>x.method==="org_apply_import");assert.equal(m.params.preview_digest,"b".repeat(64));assert.equal(m.opts.file,exact);
 await walk(shown,n=>n.attrs.id==="vpt-catalog-tab-ethnicity").click();await tick();assert.equal(calls.at(-1).params.kind,"ethnicity");assert.equal(calls.at(-1).params.agency_id,"");
 assert.equal(errors.length,0);
 await by(shown,"Cây tổ chức").click();await tick();
 const tree=walk(shown,n=>n.attrs.class==="vpt-catalog-tree");assert.equal(tree.hidden,false);
 const rootDetails=walk(tree,n=>n.tag==="details");assert.ok(rootDetails);rootDetails.open=true;rootDetails.events.toggle();await tick();
 assert.ok(calls.some(x=>x.method==="org_manage_list"&&x.params.kind==="unit"&&x.params.parent_id==="QA-agency"));
 assert.ok(calls.some(x=>x.method==="org_manage_list"&&x.params.kind==="department"&&x.params.parent_id==="QA-agency"));
 const child=walk(rootDetails,n=>n!==rootDetails&&n.tag==="details");assert.ok(child);child.open=true;child.events.toggle();await tick();
 assert.ok(calls.some(x=>x.method==="org_manage_list"&&x.params.kind==="unit"&&x.params.parent_id==="QA-unit"));
 assert.ok(calls.some(x=>x.method==="org_manage_list"&&x.params.kind==="department"&&x.params.parent_id==="QA-unit"));
 const invalid=walk(tree,n=>n.tag==="li"&&n.children[0]?.tag==="details"&&n.children[0].children[0].textContent.includes("QA invalid"));assert.ok(invalid);assert.equal(by(invalid,"Thêm đơn vị"),undefined);const leaf=walk(tree,n=>n.tag==="li"&&n.children[0]?.tag==="span");assert.ok(leaf);assert.equal(by(leaf,"Thêm đơn vị"),undefined);
 await by(child,"Thêm đơn vị").click();assert.equal(selector.values().parent.id,"QA-unit");assert.equal(selector.values().parent.path_label,"QA agency / QA label");name(modal.body,"catalog_code").value="QA-CHILD";name(modal.body,"catalog_label").value="QA child";await by(modal.footer,"Lưu thông tin").click();await tick();
 m=calls.filter(x=>x.method==="org_save_item").at(-1);assert.equal(m.params.kind,"unit");assert.equal(m.params.parent_id,"QA-unit");assert.equal(Object.hasOwn(m.params,"agency_id"),false);
 await by(shown,"Danh sách theo loại").click();await tick();assert.equal(tree.hidden,true);
 assert.equal(errors.length,0);const pre=calls.length;U.admin=false;vm.runInNewContext(source,ctx);assert.equal(calls.length,pre);
 console.log("R81 admin five tabs, scoped filters, state, edit, export, import, deny: PASS");
})().catch(e=>{console.error(e);process.exitCode=1;});

