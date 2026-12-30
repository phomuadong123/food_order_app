const fs=require("node:fs"),assert=require("node:assert/strict"),vm=require("node:vm"),path=require("node:path");
const source=fs.readFileSync(path.join(__dirname,"../food_order_app/public/js/conference.js"),"utf8");
const start=source.indexOf("    function guestSelection("),end=source.indexOf("    async function chooseGuests",start);
assert(start>=0&&end>start);
assert(source.includes('api("detail", { name, compact:1 })')&&!source.includes("conf.invites"));
assert(source.includes("conf.send_counts?.all")&&source.includes("deliveryStates.map")&&source.includes("Array.isArray(conf.delivery_states)?conf.delivery_states:[]")&&source.includes("new Set(conf.invited_user_ids)"));
assert((source.match(/picker.ready\(\)/g)||[]).length===2);
class Node{
 constructor(tag,attrs,children){this.tag=tag;this.attrs=attrs||{};this.children=[];this.events={};this.value=this.attrs.value||"";this.checked=Boolean(this.attrs.checked);this.disabled=Boolean(this.attrs.disabled);this.isConnected=true;this.append(...children);}
 append(...children){this.children.push(...children.flat(Infinity).filter(x=>x!=null));}
 replaceChildren(...children){this.children=[];this.append(...children);}
 setAttribute(k,v){this.attrs[k]=v;}
 removeAttribute(k){delete this.attrs[k];}
 addEventListener(k,fn){this.events[k]=fn;}
 emit(k){return this.events[k]?.({target:this});}
}
const el=(tag,attrs={},...children)=>new Node(tag,attrs,children),button=(label,fn)=>{const n=el("button",{},label);n.action=fn;return n;};
const walk=n=>n instanceof Node?[n,...n.children.flatMap(walk)]:[],text=n=>n instanceof Node?n.children.map(text).join(""):String(n);
let currentAgency="A",onFilter,heldBulk,unavailableId;
const calls=[],errors=[];
const rows=[...Array.from({length:60},(_,i)=>({name:"A"+String(i).padStart(2,"0"),id:"A"+String(i).padStart(2,"0"),group:"A",display_name:"Person A "+i})),
 ...Array.from({length:30},(_,i)=>({name:"B"+String(i).padStart(2,"0"),id:"B"+String(i).padStart(2,"0"),group:"B",display_name:"Person B "+i})),
 ...Array.from({length:27},(_,i)=>({name:"C"+String(i).padStart(2,"0"),id:"C"+String(i).padStart(2,"0"),group:"C",display_name:"Person C "+i}))].map(r=>({...r,available:true}));
const Org={filter({onChange}){onFilter=onChange;return {node:el("filter"),params:()=>({agency_id:currentAgency,unit_id:"",department_id:"",position_id:"",metadata_status:"all"})};}};
async function api(method,args){
 assert.equal(method,"zalo_users");calls.push(JSON.parse(JSON.stringify(args)));
 if(args.selected_ids){
  assert(args.selected_ids.length<=25);
  const ids=args.selected_ids;
  return {items:rows.filter(r=>ids.includes(r.name)&&r.name!==unavailableId),unavailable_ids:ids.filter(id=>id===unavailableId||!rows.some(r=>r.name===id))};
 }
 const matches=rows.filter(r=>r.group===args.agency_id&&r.display_name.includes(args.search||""));
 if(args.select_all){
  const result={ids:matches.map(r=>r.name),total_records:matches.length};
  if(args.agency_id==="C")return new Promise(resolve=>{heldBulk=()=>resolve(result)});
  return result;
 }
 const {page,page_size}=args;const total_pages=Math.max(1,Math.ceil(matches.length/page_size));
 return {page,page_size,total_pages,total_records:matches.length,has_next:page<total_pages,items:matches.slice((page-1)*page_size,page*page_size)};
}
const window={VPTUTQUI:{pager(result,next,resize){let n=el("pager");n.result=result;n.next=next;n.resize=resize;return n;}}};
const context={Set,Map,Array,Number,String,JSON,Math,Error,RegExp,URLSearchParams,el,button,Org,window,api,orgOptions(){},personName:r=>r.display_name||"",orgMeta:()=>"",status:m=>errors.push(m),queueMicrotask,setTimeout,clearTimeout};
vm.runInNewContext(source.slice(start,end)+"\nthis.guestSelection=guestSelection;this.guestPicker=guestPicker;",context);
const tick=()=>new Promise(r=>setImmediate(r));const flush=async()=>{for(let i=0;i<6;i++)await tick();};
const plain=x=>JSON.parse(JSON.stringify(x));
(async()=>{
 const pure=context.guestSelection(new Set(["B00"]),3);
 pure.add(["A00","A01"]);assert.throws(()=>pure.selectAll({ids:["B01","B02"],total_records:2}));
 assert.deepEqual([...pure.picked],["A00","A01"]);
 assert.throws(()=>pure.selectAll({ids:["B01","B01"],total_records:2}));
 assert.throws(()=>pure.selectAll({ids:["B01"],total_records:2}));
 assert.deepEqual([...pure.picked],["A00","A01"]);
 const batches=plain(pure.selectedBatches(Array.from({length:60},(_,i)=>("ấ".repeat(136)+i))));
 assert(batches.length>3&&batches.flat().length===60&&batches.every(b=>b.length<=25&&new URLSearchParams({selected_ids:JSON.stringify(b)}).toString().length<=6000));
 const pick=context.guestPicker(new Set(["B00"]));await flush();
 const nodes=()=>walk(pick.node), find=(tag,label)=>nodes().find(n=>n.tag===tag&&text(n)===label),
 row=(label)=>nodes().find(n=>n.tag==="label"&&text(n).includes(label)),
 pager=()=>nodes().find(n=>n.tag==="pager"), show=()=>row("Xem người đã chọn").children.find(n=>n.tag==="input");
 function checkRow(label,checked=true){const n=row(label);assert(n,label);const c=n.children.find(n=>n.tag==="input");c.checked=checked;c.emit("change");}
 checkRow("Person A 0");assert.deepEqual([...pick.picked],["A00"]);
 pager().next(2);await flush();checkRow("Person A 25");assert.deepEqual([...pick.picked],["A00","A25"]);
 currentAgency="B";onFilter();await flush();
 find("button","Chọn tất cả kết quả").action();assert.throws(()=>pick.ready());await flush();
 assert.equal(pick.picked.size,31);assert(pick.picked.has("A00")&&pick.picked.has("A25")&&pick.picked.has("B29")&&!pick.picked.has("B00"));
 assert(calls.some(c=>c.select_all===1&&c.agency_id==="B"));
 show().checked=true;show().emit("change");await flush();assert.equal(pager().result.total_records,31);assert(calls.some(c=>c.selected_ids?.includes("A25")));
 unavailableId="B27";pager().next(2);await flush();assert.equal(pager().result.page,2);assert(pick.picked.has("B27"));assert.throws(()=>pick.ready());
 checkRow("Không còn khả dụng",false);await flush();assert(!pick.picked.has("B27"));pick.ready();
 currentAgency="C";onFilter();await flush();find("button","Chọn tất cả kết quả").action();assert.throws(()=>pick.ready());await tick();
 currentAgency="A";onFilter();await flush();heldBulk();await flush();assert(![...pick.picked].some(id=>id.startsWith("C")));
 assert(calls.filter(c=>c.selected_ids).every(c=>c.selected_ids.length<=25));pick.ready();
 console.log("R78 standalone picker exact >25 page/filter/all/selected hydration/stale race and compact source PASS");
})().catch(e=>{console.error(e);process.exitCode=1});
