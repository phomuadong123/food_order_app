/* Focused source-only regression. VM uses real Vote support function and real verified wrapper, not live Frappe/OA. */
const assert=require("node:assert/strict"),fs=require("node:fs"),path=require("node:path"),vm=require("node:vm");
const app=path.resolve(process.argv[2]||path.join(__dirname,"../food_order_app"));
const template=fs.readFileSync(path.join(app,"www/vote.html"),"utf8");
const wrapper=fs.readFileSync(path.join(app,"public/js/verified_web.js"),"utf8");
const scopeStart=template.indexOf("        function scopedVoteCall(method, values = {}) {");
const scopeEnd=template.indexOf("        {% endif %}",scopeStart);
const start=template.indexOf("        async function updateInactiveSupportText() {");
const end=template.indexOf("        async function showInactiveLockModal()",start);
assert.ok(scopeStart>=0&&scopeEnd>scopeStart&&start>=0&&end>start);
const code=template.slice(scopeStart,scopeEnd)+"\n"+template.slice(start,end);
const session="SYNTHETIC-DAILY",zalo_id="930000000000000180",group="https://zalo.me/g/Synthetic_Group-1";
const defaultText="Vui lòng liên hệ admin hoặc join vào nhóm zalo để được hỗ trợ";
function scenario({verifiedWeb=true,isPresentation=false,allowed=true,link=group,responseData,expectedSession=session,expectedId=zalo_id}={}){
 const fetches=[],legacy=[],logs=[],nodes=[];
 let message=defaultText;
 const msg={
  set textContent(v){message=v;nodes.length=0;},
  get textContent(){return message+nodes.map(n=>typeof n==="string"?n:n.textContent).join("");},
  set innerHTML(v){throw Error("unsafe innerHTML support rendering");},
  append(...v){nodes.push(...v);}
 };
 const response={message:{success:true,data:responseData===undefined?{group_link:link,group_id:"SHOULD-NOT-RENDER",modified:"SHOULD-NOT-RENDER"}:responseData}};
 const window={};
 const ctx=vm.createContext({session,zalo_id,isPresentation,verifiedWeb,window,URLSearchParams,
  document:{getElementById(id){if(id==="food-order-website-session")return {dataset:{verified:verifiedWeb?"1":"0"}};assert.equal(id,"inactive-lock-message");return msg;},createElement(tag){assert.equal(tag,"a");return {tag};}},
  console:{error(...args){logs.push(args);}},
  frappe:{call(options){legacy.push(JSON.parse(JSON.stringify(options)));return Promise.resolve(response);},msgprint(){throw Error("unexpected status");}},
  fetch:async(url,request)=>{
   fetches.push({url,request});
   const parsed=new URL(url,"https://vptutq.test");
   // Model the requested backend contract; matching verified native daily scope includes inactive users.
   const ok=allowed&&parsed.pathname==="/api/method/food_order_app.api.get_support_group_info"&&
       parsed.searchParams.get("session")===expectedSession&&parsed.searchParams.get("zalo_id")===expectedId;
   return {ok,json:async()=>response};
  }});
 vm.runInContext(wrapper,ctx);
 return Promise.resolve(vm.runInContext("let supportGroupLoaded=false;\n"+code+"\n(async()=>{await updateInactiveSupportText();await updateInactiveSupportText();})()",ctx)).then(()=>({msg,nodes,fetches,legacy,logs}));
}
(async()=>{
 const active=await scenario();
 assert.equal(active.fetches.length,1,"verified inactive support must use one scoped native GET instead of legacy root command");
 assert.equal(active.legacy.length,0);
 const req=active.fetches[0],url=new URL(req.url,"https://vptutq.test");
 assert.equal(url.pathname,"/api/method/food_order_app.api.get_support_group_info");
 assert.deepEqual(Object.fromEntries(url.searchParams),{session,zalo_id});
 assert.equal(req.request.method||"GET","GET");assert.equal(req.request.credentials,"same-origin");
 assert.equal(req.request.cache,"no-store");assert.equal(req.request.referrerPolicy,"no-referrer");
 assert.equal(active.nodes.length,2);assert.equal(active.nodes[0],": ");
 const anchor=active.nodes[1];
 assert.equal(anchor.href,group);assert.equal(anchor.textContent,"Tham gia nhóm Zalo");
 assert.equal(anchor.rel,"noopener noreferrer");assert.equal(anchor.target,"_blank");
 assert.equal(active.msg.textContent,defaultText+": Tham gia nhóm Zalo");
 for(const missing of [{allowed:false},{expectedSession:"OTHER"},{expectedId:"OTHER"},{responseData:null}]) {
  const r=await scenario(missing);assert.equal(r.fetches.length,1);assert.equal(r.legacy.length,0);assert.equal(r.nodes.length,0);assert.equal(r.msg.textContent,defaultText);
 }
 for(const link of ["javascript:alert(1)","http://zalo.me/g/join","https://evil.example/g/join","https://zalo.me.evil.example/g/join","https://user@zalo.me/g/join","https://zalo.me:443/g/join","https://zalo.me/g/join?token=x","https://zalo.me/g/join#extra","https://zalo.me/g/join/extra","https://zalo.me/g/","https://zalo.me/g/"+"x".repeat(129),"https://zalo.me/g/%3Cimg%3E",{}]) {
  const r=await scenario({link});assert.equal(r.nodes.length,0);assert.equal(r.msg.textContent,defaultText);
 }
 const legacy=await scenario({verifiedWeb:false});
 assert.deepEqual(legacy.legacy,[{method:"food_order_app.api.get_support_group_info"}]);assert.equal(legacy.fetches.length,0);assert.equal(legacy.nodes[1].href,group);
 const presentation=await scenario({isPresentation:true,verifiedWeb:false});assert.equal(presentation.fetches.length,0);assert.equal(presentation.legacy.length,0);assert.equal(presentation.nodes.length,0);
 assert.ok(template.includes("/assets/food_order_app/js/verified_web.js?v=4"));
 console.log("PASS actual source VM: scoped inactive support GET, denial/missing fallback, exact safe link render, legacy transport and presentation unchanged; no provider/runtime.");
})().catch(e=>{console.error(e);process.exit(1);});
