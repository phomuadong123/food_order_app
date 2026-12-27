/* Focused regression: actual Vote UI functions in VM; no Frappe/provider/DB. */
const assert=require("node:assert/strict"),fs=require("node:fs"),path=require("node:path"),vm=require("node:vm");
const template=fs.readFileSync(process.argv[2]||path.join(__dirname,"../food_order_app/www/vote.html"),"utf8");
const start=template.indexOf("        function scopedVoteCall(method, values = {}) {");
const end=template.indexOf("        {% endif %}",start);
const permissionStart=template.indexOf("        function applyVotePermission() {");
const permissionEnd=template.indexOf("        async function loadMenu()",permissionStart);
assert.ok(start>=0&&end>start&&permissionStart>=0&&permissionEnd>permissionStart);
const code=template.slice(start,end)+"\n"+template.slice(permissionStart,permissionEnd);
const session="EXAMPLE-NATIVE-SESSION",zalo_id="930000000000000180";
async function scenario({isActive,expectedSession=session}){
 const calls=[],buttons=[{id:"order",disabled:false},{id:"deposit-btn",disabled:false},{id:"cancel-btn",disabled:false},{id:"my-history-btn",disabled:false}];
 let modal=0;
 const ctx=vm.createContext({
  session,zalo_id,isPresentation:false,console:{error(){}},
  window:{foodOrderWebsiteCall:async options=>{
   calls.push(JSON.parse(JSON.stringify(options)));
   // Model the existing strict backend: a current daily scope requires
   // the nonempty matching session and the current ID assertion.
   if(options.method!=="food_order_app.api.get_user_activation_status"||
      options.args.session!==expectedSession||options.args.zalo_id!==zalo_id)throw Error("strict scope denied");
   return {message:{success:true,is_active:isActive}};
  }},
  document:{querySelectorAll(selector){assert.equal(selector,"button.vote-btn");return buttons;}},
  showInactiveLockModal:async()=>{modal++;}
 });
 const active=await vm.runInContext("let userIsActive=true;\n"+code+
  "\n(async()=>{await checkUserActivation();applyVotePermission();return userIsActive})()",ctx);
 return {active,modal,calls,buttons};
}
(async()=>{
 const active=await scenario({isActive:true});
 assert.equal(active.active,true,"eligible activated account must remain enabled under its actual daily scope");
 assert.equal(active.modal,0);
 assert.deepEqual(active.calls,[{method:"food_order_app.api.get_user_activation_status",args:{session,zalo_id}}]);
 assert.ok(active.buttons.every(b=>!b.disabled));
 const inactive=await scenario({isActive:false});
 assert.equal(inactive.active,false);assert.equal(inactive.modal,1);
 assert.deepEqual(inactive.buttons.map(b=>b.disabled),[true,true,false,false]);
 const foreign=await scenario({isActive:true,expectedSession:"OTHER-SESSION"});
 assert.equal(foreign.active,false);assert.equal(foreign.modal,1);
 assert.deepEqual(foreign.buttons.map(b=>b.disabled),[true,true,false,false]);
 console.log("PASS actual Vote source: matching activation session leaves eligible order enabled; inactive/mismatched scope still disabled.");
})().catch(e=>{console.error(e);process.exit(1);});
