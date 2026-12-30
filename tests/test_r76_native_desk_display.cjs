// Execute the two actual native Desk page scripts with a synthetic DOM/RPC boundary.
"use strict";
const assert = require("assert");
const fs = require("fs");
const vm = require("vm");
const path = require("path");
const root = path.resolve(__dirname, "../food_order_app/food_order_app/page");
const htmlEscape = s => String(s).replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;").replace(/"/g,"&quot;");
function page(kind, replies) {
    const parts = new Map(), handlers = new Map(), calls=[];
    function part(key) {
        if (!parts.has(key)) {
            let text="",value="";
            const node={html(v){if(v===undefined)return text;text=v;return node;},val(v){if(v===undefined)return value;value=v;return node;},
                empty(){text="";return node;},find:part,on(event,sel,fn){handlers.set(event+" "+sel,fn);return node;}};
            parts.set(key,node);
        }
        return parts.get(key);
    }
    const frappe={pages:{[kind.replace(/_/g,"-")]:{}},ui:{make_app_page(){return {};}},
        utils:{escape_html:htmlEscape},datetime:{get_today:()=>"2026-12-29"},
        call(opts){calls.push({method:opts.method,args:opts.args});opts.callback({message:replies(opts.method,opts.args)});},
        msgprint(){throw Error("unexpected message");},confirm(){throw Error("No mutation should be invoked");}};
    const context={frappe,$:()=>part("wrapper"),__:x=>x,window:{crypto:{}},console};
    vm.runInNewContext(fs.readFileSync(path.join(root,kind,kind+".js"),"utf8"),context);
    frappe.pages[kind.replace(/_/g,"-")].on_page_load({});
    return {part,handlers,calls};
}
const linked={name:"MAP-ID-1",target_zalo_user:"MAP-ID-1",full_name:"Provider Nick",real_name:"Nguyễn An",
    display_name:"Nguyễn An",name_source:"real",wallet_balance:100};
const fallback={name:"MAP-ID-2",full_name:"Nickname B",real_name:"",display_name:"Tên Zalo: Nickname B",name_source:"zalo"};
const unknown={name:"MAP-ID-3",target_zalo_user:"RAW-ID-MUST-NOT-BE-LABEL"};
let legacy=false;
const adj=page("lunch_adjustments",(method,args)=>{
    if(method.endsWith("admin_get_sessions"))return [];
    if(method.endsWith("admin_search_users"))return legacy?[{name:"MAP-ID-4",real_name:"Legacy Person",full_name:"Legacy Nick"},{name:"MAP-ID-5",full_name:"Only Nick"},{name:"MAP-ID-6",real_name:"<b>Legacy</b>"}]:
        {data:[linked,fallback,unknown],pagination:{page:1,page_size:20,total_records:3,total_pages:1}};
    if(method.endsWith("admin_list_pending_adjustment_requests"))return [{...linked,name:"REQUEST1",request_type:"Supplement",quantity:2,menu_item_name:"Meal"},
        {...unknown,name:"REQUEST2",request_type:"Cancellation"}];
    throw Error("Unexpected RPC "+method);
});
const users=adj.part(".js-user").html(),pending=adj.part(".js-pending").html();
assert(users.includes('value="MAP-ID-1">Nguyễn An · balance 100'),users);
assert(users.includes("Tên Zalo: Nickname B")&&!users.includes("Tên Zalo: Tên Zalo"),users);
assert(users.includes('value="MAP-ID-3">Chưa có họ tên'),users);
assert(!users.includes("Provider Nick")&&!users.includes("RAW-ID-MUST-NOT-BE-LABEL"),users);
assert(pending.includes("<td>Nguyễn An</td>")&&pending.includes("<td>Chưa có họ tên</td>")&&!pending.includes("Provider Nick")&&!pending.includes("RAW-ID-MUST-NOT-BE-LABEL"),pending);
assert.equal(adj.calls.find(x=>x.method.endsWith("admin_search_users")).args.search_text,"");
legacy=true;adj.part(".js-user-search").val("Legacy");adj.handlers.get("change .js-user-search")();
const old=adj.part(".js-user").html();assert(old.includes("Legacy Person")&&!old.includes("Legacy Nick")&&old.includes("Tên Zalo: Only Nick")&&old.includes("&lt;b&gt;Legacy&lt;/b&gt;")&&!old.includes("<b>Legacy</b>"),old);
assert.equal(adj.calls.filter(x=>x.method.endsWith("admin_search_users")).at(-1).args.search_text,"Legacy");
const stat=page("lunch_statistics",(method,args)=>{
    assert(method.endsWith("admin_get_monthly_statistics"));assert.equal(args.month,"2026-12");
    return {success:true,daily:[{meal_date:"2026-12-29",total_servings:3,distinct_users:2,one_serving_users:1,two_or_more_serving_users:1}],
        details:[{...linked,meal_date:"2026-12-29",servings:2,sessions:["S1","S2"]},{...fallback,meal_date:"2026-12-29",servings:1,sessions:["S1"]},
            {...unknown,meal_date:"2026-12-29",servings:0,sessions:[]}]};
});
const details=stat.part(".js-details").html();
assert(details.includes("Nguyễn An")&&details.includes("Tên Zalo: Nickname B")&&details.includes("Chưa có họ tên"));
assert(!details.includes("Provider Nick")&&!details.includes("Real name")&&!details.includes("RAW-ID-MUST-NOT-BE-LABEL"));
assert(details.includes("<td>2</td><td>S1, S2</td>")&&stat.part(".js-summary").html().includes("<b>3</b>"));
console.log("PASS native Desk names: preferred/fallback/unknown, legacy array and data-page shape, same RPC/search/serving values");
