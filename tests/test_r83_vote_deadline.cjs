/* Source-only test of actual inline Vote presentation timer, no DOM/network. */
const assert=require("node:assert/strict"),fs=require("node:fs"),path=require("node:path"),vm=require("node:vm");
const source=fs.readFileSync(path.join(__dirname,"../food_order_app/www/vote.html"),"utf8");
const a=source.indexOf("        function createVoteBadgeDeadline()"),b=source.indexOf("        const voteBadgeDeadline = createVoteBadgeDeadline();",a);
assert.ok(a>=0&&b>a);const body=source.slice(a,b);assert.doesNotMatch(body,/\b(fetch|scopedVoteCall|frappe|foodOrderVoteServerStatus|vote-order|applyVotePermission)\b/);
let wall=10000,mono=0,id=0;const timers=new Map(),doc={hidden:false};
class LocalDate extends Date {static now(){return wall;}}
class N {constructor(open=true){this.open=open;this.isConnected=true;this.writes=0;this.value="";}querySelector(s){assert.equal(s,".vpt-session-badge.is-open");return this.open?{}:null;}set innerHTML(v){assert.ok(v.includes("is-closed"));this.open=false;this.value=v;this.writes++;}}
const c={Date:LocalDate,performance:{now:()=>mono},document:doc,setTimeout:(f,d)=>{timers.set(++id,{f,d});return id;},clearTimeout:i=>timers.delete(i)};
vm.runInNewContext(body+";globalThis.make=createVoteBadgeDeadline;",c);
const api=c.make(),end=new Date(16000).toISOString(),n=new N();
function fire(w,m){wall=w;mono=m;const list=[...timers];timers.clear();for(const [,t] of list)t.f();}
api.track(n,end);assert.equal(timers.size,1);assert.equal([...timers.values()][0].d,6001);
fire(16000,6000);assert.equal(n.open,true);assert.equal([...timers.values()][0].d,1);
fire(16001,6001);assert.equal(n.open,false);assert.equal(n.writes,1);assert.equal(timers.size,0);
api.visibility();api.resume();assert.equal(n.writes,1);
// A fresh status response can rebuild the open badge after a clock rollback.
// The same end must retain the original monotonic witness, including expiry.
wall=10000;mono=0;const retrack=new N();api.track(retrack,end);
wall=8000;mono=4000;api.track(retrack,end);assert.equal([...timers.values()][0].d,2001);
fire(8001,6001);assert.equal(retrack.open,false);assert.equal(retrack.writes,1);
retrack.open=true;wall=7000;mono=6500;api.track(retrack,end);
assert.equal(retrack.open,false);assert.equal(retrack.writes,2);assert.equal(timers.size,0);
// A closed interim server response and then a refreshed badge cannot erase the witness.
wall=10000;mono=0;const interim=new N();api.track(interim,end);
interim.open=false;wall=9000;mono=3500;api.track(interim,end);assert.equal(timers.size,0);
interim.open=true;wall=7000;mono=4000;api.track(interim,end);assert.equal([...timers.values()][0].d,2001);
fire(7001,6001);assert.equal(interim.open,false);
// A truly changed deadline is permitted to start a fresh observation on the same node.
interim.open=true;wall=10000;mono=6500;api.track(interim,new Date(20000).toISOString());
assert.equal(interim.open,true);assert.equal([...timers.values()][0].d,10001);
fire(20001,16501);assert.equal(interim.open,false);
// A forward wall clock jump observed before a later rollback is also terminal.
wall=10000;mono=0;const forward=new N();api.track(forward,end);
wall=18000;mono=100;api.track(forward,end);assert.equal(forward.open,false);
forward.open=true;wall=8000;mono=200;api.track(forward,end);assert.equal(forward.open,false);assert.equal(timers.size,0);
wall=10000;mono=0;const back=new N();api.track(back,end);fire(9000,6001);assert.equal(back.open,false);assert.equal(back.writes,1);
wall=10000;mono=0;const hidden=new N();api.track(hidden,end);doc.hidden=true;api.visibility();assert.equal(timers.size,0);
wall=18000;mono=8000;doc.hidden=false;api.visibility();assert.equal(hidden.open,false);assert.equal(hidden.writes,1);
wall=10000;mono=0;const paused=new N();api.track(paused,end);api.pause();assert.equal(timers.size,0);wall=18000;mono=8000;api.resume();assert.equal(paused.open,false);
wall=10000;mono=0;const old=new N(),fresh=new N();api.track(old,end);api.track(fresh,new Date(20000).toISOString());assert.equal(timers.size,1);fire(16001,6001);assert.equal(old.writes,0);assert.equal(fresh.open,true);fire(20001,10001);assert.equal(fresh.writes,1);
const invalid=new N();api.track(invalid,"bad");assert.equal(timers.size,0);assert.equal(invalid.writes,0);
const closed=new N(false);api.track(closed,end);assert.equal(timers.size,0);
wall=10000;mono=0;const detached=new N();api.track(detached,end);detached.isConnected=false;fire(16001,6001);assert.equal(detached.writes,0);assert.equal(timers.size,0);
assert.match(source,/voteBadgeDeadline\.track\(sessionStatusSpan, end_date\)/);
assert.match(source,/addEventListener\("visibilitychange", \(\) => voteBadgeDeadline\.visibility\(\)\)/);
console.log("R83 vote deadline presentation only: one-shot close, monotonic/stale wall, hide/resume, prior cancellation, same-end retrack/expired witness, changed deadline, invalid/closed/disconnected: PASS");

