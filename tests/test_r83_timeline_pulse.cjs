/* Exact shared timeline source in a synthetic DOM/monotonic clock; no browser/network. */
const assert=require("node:assert/strict"),fs=require("node:fs"),vm=require("node:vm"),path=require("node:path");
class N {
 constructor(){this.children=[];this.dataset={};this.isConnected=true;this.hidden=false;this.textContent="";this.attrs={};this.classList={add(){}};}
 append(...n){this.children.push(...n)} setAttribute(k,v){this.attrs[k]=v;} removeAttribute(k){delete this.attrs[k];}
 closest(){return null;}
}
let ms=0,next=0;const pending=[],timers=new Map(),events={};
const document={body:new N(),hidden:false,querySelector:()=>null,querySelectorAll:()=>[],createElement:()=>new N(),addEventListener:(k,v)=>events[k]=v},window={addEventListener:(k,v)=>events[k]=v};
const flush=()=>{while(pending.length)pending.shift()();};
function tick(value){ms=value;for(const [id,fn] of [...timers]){timers.delete(id);fn();}flush();}
vm.runInNewContext(fs.readFileSync(path.join(__dirname,"../food_order_app/public/js/vptutq_timeline.js"),"utf8"),{
 window,document,performance:{now:()=>ms},queueMicrotask:f=>pending.push(f),setTimeout:f=>{timers.set(++next,f);return next;},clearTimeout:id=>timers.delete(id),
 MutationObserver:class{observe(){}},location:{origin:"https://fixture.invalid"},URL,Date,Map,Set,Array,Object,Number,Math
});
const T=window.VPTUTQTimeline;
const start=T.parseTime("2026-12-31 07:00:00"),end=T.parseTime("2026-12-31 07:00:08");
const response=epoch=>({ok:true,redirected:false,url:"https://fixture.invalid/x",headers:{get:()=>new Date(epoch).toUTCString()}});
assert.equal(T.observe(response(start)),true);flush();
const badge=T.create({start:"2026-12-31 07:00:00",end:"2026-12-31 07:00:08",state:"Ongoing"});flush();
const dot=badge.children[0].children[0];assert.equal(badge.dataset.phase,"ongoing");
for(const x of [1000,2000,3000,6000]){tick(x);assert.equal(badge.dataset.phase,"ongoing");assert.equal(badge.children[0].children[0],dot);}
assert.equal(T.observe(response(start-5000)),true);flush();assert.equal(badge.dataset.phase,"ongoing"); // stale Date cannot roll back.
tick(8000);assert.equal(badge.dataset.phase,"ended");assert.equal(timers.size,0);
assert.equal(T.observe(response(start)),true);flush();assert.equal(badge.dataset.phase,"ended"); // no rewind/reopen.
for (const [status,phase] of [["Ended","ended"],["Cancelled","cancelled"],["Draft","draft"],["Completed","ended"]]){
 assert.equal(T.project(start,end,start-1,status).phase,phase);
}
assert.equal(T.project(start,end,end,"Ongoing").phase,"ended");
assert.equal(T.project(start,end,start-86400001,"Upcoming").phase,"planned");
assert.equal(T.project(start,end,null,"Ongoing").phase,"ongoing"); // existing server snapshot fallback; no invention.
assert.equal(T.project(start,end,null,"Ongoing").ticking,false);
assert.equal(T.project(start,end,null,"").phase,"unknown");
console.log("R83 shared timeline actual source stable dot, terminal/end, stale time, fallback: PASS");

