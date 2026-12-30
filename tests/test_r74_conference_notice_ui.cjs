/* Focused real OA conference history renderer, no browser/provider or account. */
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const assert = require("node:assert/strict");
const src = fs.readFileSync(path.join(__dirname,"../food_order_app/public/js/conference.js"),"utf8");
const start = src.indexOf("function notificationHistory(messages)");
const end = src.indexOf("function administrationHistory",start);
assert(start >= 0 && end > start);
const fake = {
    el(tag,attrs,...children){ return {tag,attrs,children:children.flat().filter(x=>x!=null)}; },
    paginate(rows,render){ return render(rows); },
    table(headers,rows){ return {headers,rows}; },
    display(value){return "display:"+value;},
    datetime(value){return value ? "date:"+value : "-";}
};
vm.createContext(fake);
vm.runInContext(src.slice(start,end)+"\nrender=notificationHistory;",fake);
const mock={action:"mocked",creation:"t0",details:{recipient:"old-raw-a",recipient_display_name:"Guest 1",recipient_name_source:"real",transport:"mock"}};
const legacy=fake.render([mock]);
assert.equal(legacy.headers.length,3);
assert.equal(JSON.stringify(legacy.rows),JSON.stringify([["Guest 1","display:mocked","date:t0"]]));
const real={action:"legacy-sent",creation:"t1",details:{recipient:"old-raw-b",recipient_display_name:"Tên Zalo: Guest 2",recipient_name_source:"zalo",transport:"zalo",notification:{
    status:"Verified exact record",reason:"Account matched",content:"Safe invitation\n[Link hidden]",attempted_on:"t2",provider_on:"t3",checked_on:"t4",verified:true
}}};
const mixed=fake.render([mock,real]);
assert.equal(mixed.headers.length,5);
assert.equal(mixed.rows[0].length,5);
assert.equal(mixed.rows[1][0],"Tên Zalo: Guest 2");
assert(!JSON.stringify(mixed).includes("old-raw-"));
assert.equal(mixed.rows[1][1],"Verified exact record");
assert.equal(mixed.rows[1][2],"date:t1");
assert.equal(mixed.rows[1][3],"date:t2");
const body=JSON.stringify(mixed.rows[1][4]);
for(const text of ["Safe invitation","[Link hidden]","date:t3","date:t4","Account matched"])assert(body.includes(text));
assert(!body.includes("legacy-sent"));
const ack=JSON.parse(JSON.stringify(real));
ack.details.notification.status="OA accepted unverified";
ack.details.notification.provider_on=null;
ack.details.notification.verified=false;
const unverified=fake.render([ack]);
assert.equal(unverified.rows[0][1],"OA accepted unverified");
assert(!JSON.stringify(unverified.rows[0][4]).includes("date:t3"));
assert(src.includes('event.details.transport === "mock" || (["zalo","zalo-v2-government-reply"].includes(event.details.transport) && event.details.notification)'));
const gov=JSON.parse(JSON.stringify(ack)); gov.details.transport="zalo-v2-government-reply";
gov.details.notification.meals=[{period:"Lunch",meal_date:"2026-12-30",venue:"Hall",status:"Verified",provider_on:"t5"},{period:"Dinner",meal_date:"2026-12-30",venue:"Hall",status:"Held"}];
const govBody=JSON.stringify(fake.render([gov]).rows[0][4]);
for(const text of ["Lunch","Dinner","Verified","Held","date:t5"])assert(govBody.includes(text));
assert(src.includes("notificationHistory(messages)"));
console.log("R74 conference notice UI: 4/4 focused renderer checks PASS");

