/* VM source checks only; no native DB, external provider or browser acceptance. */
const {readFileSync}=require("node:fs");
const path=require("node:path");
const vm=require("node:vm");
const assert=require("node:assert/strict");
const test=require("node:test");
const app=path.resolve(__dirname,"../food_order_app");
const wrapper=readFileSync(path.join(app,"public/js/verified_web.js"),"utf8");
const payment=readFileSync(path.join(app,"www/js/payment.js"),"utf8");
const extension=readFileSync(path.join(app,"public/js/lunch_extensions_vote.js"),"utf8");
const sample="930000000000000180";
function runtime(verified, search="?zalo_id="+sample) {
    const calls=[],legacy=[];
    const window={location:{search},addEventListener(){}};
    const context=vm.createContext({window,URL,URLSearchParams,console,
        document:{getElementById:()=>({dataset:{verified:verified?"1":"0"}}),addEventListener(){},cookie:"lunch_vote_csrf=vote-test;lunch_payment_csrf=payment-test"},
        frappe:{call(options){legacy.push(options);return Promise.resolve({message:{success:true}})},ready(){},msgprint(){}},
        fetch:async(url,request)=>{calls.push({url,request});return {ok:true,json:async()=>({message:{success:true}})}}
    });
    vm.runInContext(wrapper,context);
    return {context,window,calls,legacy};
}
test("verified scoped requests carry matching assertion, never isAdmin, roster remains session only",async()=>{
    const x=runtime(true);
    const call=x.window.foodOrderWebsiteCall;
    await call({method:"food_order_app.api.get_order_status",args:{session:"s",zalo_id:sample,isAdmin:true}});
    assert.equal(new URL(x.calls[0].url,"https://vptutq.test").searchParams.get("zalo_id"),sample);
    assert.equal(new URL(x.calls[0].url,"https://vptutq.test").searchParams.has("isAdmin"),false);
    await call({method:"food_order_app.api.get_session_votes",args:{session:"s",zalo_id:sample,isAdmin:true}});
    assert.equal(x.calls[1].url,"/api/method/food_order_app.api.get_session_votes?session=s");
    await call({method:"food_order_app.api.vote",args:{session:"s",zalo_id:sample,isAdmin:true,menu_item:"m"}});
    assert.equal(x.calls[2].request.body.get("zalo_id"),sample);
    assert.equal(x.calls[2].request.body.has("isAdmin"),false);
    assert.equal(x.calls[2].request.headers["X-Lunch-Vote-CSRF"],"vote-test");
    assert.equal(x.calls[2].request.referrerPolicy,"no-referrer");
    assert.equal(x.calls[2].request.credentials,"same-origin");
});
test("actual strict payment wrapper forwards canonical matching assertion for calls without explicit ID",async()=>{
    const x=runtime(true);
    // Execute the actual payment source with Frappe.ready and DOM events dormant.
    vm.runInContext(payment,x.context);
    await vm.runInContext('paymentCall({method:"food_order_app.payment.check_zalo_admin",args:{}})',x.context);
    assert.equal(new URL(x.calls[0].url,"https://vptutq.test").searchParams.get("zalo_id"),sample);
    await vm.runInContext('paymentCall({method:"food_order_app.payment.preview_payment_request",args:{amount:17000}})',x.context);
    assert.equal(x.calls[1].request.body.get("zalo_id"),sample);
    assert.equal(x.calls[1].request.body.get("amount"),"17000");
    assert.equal(x.calls[1].request.headers["X-Lunch-Vote-CSRF"],"payment-test");
});
test("clean authenticated Payment URL keeps all GET/POST operations cookie-only",async()=>{
    const x=runtime(true,"");
    // Exact active Payment and verified transport scripts; no provider or real fetch.
    vm.runInContext(payment,x.context);
    for (const [method,args,write] of [
        ["check_zalo_admin",{},false],["get_payment_requests",{limit:20},false],
        ["preview_payment_request",{amount:17000},true],
        ["read_payment_preview",{preview_token:"fixture"},true],
        ["create_payment_request",{amount:17000,preview_token:"fixture"},true],
        ["approve_payment_request",{payment_request_id:"fixture",action:"Rejected"},true]
    ]) {
        await vm.runInContext("paymentCall("+JSON.stringify({method:"food_order_app.payment."+method,args})+")",x.context);
        const request=x.calls.at(-1);
        const url=new URL(request.url,"https://vptutq.test");
        assert.equal(url.pathname,"/api/method/food_order_app.payment."+method);
        assert.equal(url.searchParams.has("zalo_id"),false);
        assert.equal(request.request.credentials,"same-origin");
        assert.equal(request.request.cache,"no-store");
        assert.equal(request.request.referrerPolicy,"no-referrer");
        if(write){
            assert.equal(request.request.method,"POST");
            assert.equal(request.request.body.has("zalo_id"),false);
            assert.equal(request.request.headers["X-Lunch-Vote-CSRF"],"payment-test");
            for (const [key,value] of Object.entries(args)) assert.equal(request.request.body.get(key),String(value));
        }else{
            assert.equal(request.request.method,undefined);
            for(const [key,value] of Object.entries(args)) assert.equal(url.searchParams.get(key),String(value));
        }
    }
    assert.equal(x.legacy.length,0);
    assert.equal(x.calls.length,6);
});
test("legacy transport remains untouched; extension has ID only on canonical navigation",async()=>{
    const x=runtime(false);
    const options={method:"food_order_app.api.vote",args:{zalo_id:sample,isAdmin:true}};
    await x.window.foodOrderWebsiteCall(options);
    assert.equal(x.legacy[0],options);
    assert.equal(x.calls.length,0);
    const lines=extension.split("\n").filter(l=>/\bzalo_id\b/.test(l)&&!l.trim().startsWith("/*"));
    assert.equal(lines.length,4);
    assert.ok(lines[0].includes('initialVoteParams.get("zalo_id")'));
    assert.ok(lines.slice(1).every(l=>l.includes('searchParams.set("zalo_id", initialVoteZaloId)')));
    const body=extension.match(/function openMonthlyStatistics\(session\)\s*\{[\s\S]*?\n\t\}/)[0];
    const init=extension.match(/const initialVoteParams[\s\S]*?initialVoteParams\.get\("zalo_id"\);/)[0];
    const navigated=[],replaced=[];
    const win={location:{search:"?session=s&zalo_id="+sample,origin:"https://vptutq.test",assign:x=>navigated.push(x)},history:{replaceState:(_a,_b,x)=>replaced.push(x)}};
    vm.runInNewContext(init+"\n"+body+"\nopenMonthlyStatistics('s')",{URL,URLSearchParams,window:win,document:{currentScript:{dataset:{}}}});
    assert.equal(new URL(navigated[0]).searchParams.get("zalo_id"),sample);
    assert.equal(new URL(replaced[0]).pathname,"/vote");
    assert.equal(new URL(replaced[0]).searchParams.get("zalo_id"),sample);
});
