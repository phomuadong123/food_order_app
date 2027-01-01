/* Focused R5 UI source/DOM mock only: no OA, real data, live site or old case replay. */
const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm'),path=require('node:path');
const js=path.join(__dirname,'../food_order_app/public/js');
const historySource=fs.readFileSync(process.argv[2]||path.join(js,'vptutq_events_notice_history.js'),'utf8');
const baseSource=fs.readFileSync(path.join(js,'vptutq_events_base.js'),'utf8');
const clean=x=>JSON.parse(JSON.stringify(x));
const ts='2026-12-26 21:00:01';
const modelRow={id:'notice-synthetic',milestone:'creation',kind:'Guest',purpose:'Invitation',recipient_name:'Người A',due_on:ts,evaluated_on:ts,attempted_on:'',accepted_on:'',verified_on:'',completed_on:'',attempt_count:0,verification_attempt_count:0,state:'Not sent',verification_state:'Unconfigured',failure_code:'provider_unconfigured',can_retry:false};
const modelLog={id:'log-one',phase:'Evaluation',step:'',recipient_name:'Người A',due_on:ts,observed_on:ts,attempted_on:'',accepted_on:'',verified_on:'',provider_occurred_on:'',upload_attempted_on:'',verification_round:0,attempt_no:0,outcome:'Unconfigured',reason_code:'provider_unconfigured',provider_message_id:'DO-NOT-SHOW-PROVIDER-ID',content_sha256:'a'.repeat(64),content:{source:'current_intent',steps:[{name:'summary',message:{text:'<b>Nội dung an toàn</b>'}},{name:'invitation_file',file:{name:'giay-moi.pdf',size:123,sha256:'b'.repeat(64),file_id:'DO-NOT-SHOW-FILE-ID',present:true}},{name:'confirmation',message:{text:'Xác nhận',attachment:{type:'template',payload:{buttons:[{title:'Tham dự',type:'oa.query.show',payload:'SK-0123456789ABCDEF THAMDU'},{title:'Bí mật',type:'oa.query.show',payload:'https://secret.example/?token=DO-NOT-SHOW-TOKEN'}]}}}}]}};
const fileEvaluation={...modelLog,id:'log-file-evaluation',step:'invitation_file',content:{source:'current_intent',steps:[modelLog.content.steps[1]]}};
const uploadOnly={...modelLog,id:'log-upload',phase:'Result',step:'invitation_file',outcome:'Failed confirmed',reason_code:'provider_rejected',attempt_no:1,content:null,attempted_on:'',upload_attempted_on:ts};
const verifyMismatch={...modelLog,id:'log-verify-mismatch',phase:'Verification',step:'confirmation',outcome:'OA accepted unverified',reason_code:'verification_recipient_mismatch',attempt_no:1,verification_round:1,content:null};
const verifyMatched={...modelLog,id:'log-verify',phase:'Verification',step:'summary',outcome:'Verified success',reason_code:'',attempt_no:1,verification_round:1,verified_on:ts,provider_occurred_on:'2026-12-26 21:00:02',verification_basis:'record_and_text',provider_reference_recorded:true,content:null};
const inbound={id:'inbound-one',guest_name:'old-name',display_name:'Người A',name_source:'real',event_code:'SK-0123456789ABCDEF',message_ref:'PRIVATE-RECEIPT-REF',provider_message_id:'DO-NOT-SHOW-PROVIDER-ID',provider_epoch_ms:'1234567890123',provider_occurred_on:ts,fetched_on:ts,evaluated_on:ts,processed_on:'',command_text:'SK-0123456789ABCDEF THAMDU',response_state:'Attend',substitute_name:'',substitute_organization:'',status:'Held',reason:'received_after_cutoff'};
class Node {
    constructor(tag='div',attrs={}){this.tag=tag;this.attrs={...attrs};this.children=[];this.hidden=!!attrs.hidden;this.disabled=!!attrs.disabled;this.value=attrs.value||'';this.dataset={};this.isConnected=true;this.listeners={};this.classList={add:()=>{}};}
    // Native Element.append accepts variadic Node-or-DOMString, not a nested
    // array. Array values stringify; only U.el below deliberately flattens.
    append(...v){v.forEach(x=>this.children.push(x instanceof Node?x:String(x)));}
    toString(){return '[object HTMLElement]';}
    replaceChildren(){this.children=[];}
    setAttribute(k,v){this.attrs[k]=String(v);if(k==='disabled')this.disabled=true;}
    removeAttribute(k){delete this.attrs[k];if(k==='disabled')this.disabled=false;}
    addEventListener(k,v){this.listeners[k]=v;}
    focus(){this.focused=true;}
    click(){if(!this.disabled)return this.listeners.click?.();}
    get textContent(){return this.children.map(x=>x instanceof Node?x.textContent:String(x)).join(' ');}
    set textContent(v){this.children=[String(v)];}
}
function find(root,pred){if(root instanceof Node&&pred(root))return root;if(!(root instanceof Node))return null;for(const n of root.children){const got=find(n,pred);if(got)return got;}return null;}
function environment(admin=true,kitchen=false,page='events',mealRow=modelRow,eventRow=modelRow){
    const calls=[];
    const el=(tag,attrs,...children)=>{const n=new Node(tag,attrs||{});const add=x=>{if(Array.isArray(x))x.forEach(add);else if(x!==null&&x!==undefined&&x!==false)n.append(x);};children.forEach(add);return n;};
    const button=(label,fn,primary=false,attrs={})=>{const n=el('button',attrs,label);n.listeners.click=fn;return n;};
    const U={page,admin,kitchen,el,clear:n=>n.replaceChildren(),button,actions:(...a)=>el('div',{},a),field:(label,node)=>el('label',{},label,node),
        input:(name,value='',attrs={})=>el('input',{...attrs,name,value}),select:(name,opts,val)=>{const n=el('select',{name,value:val});n.value=val;n.options=opts;return n;},
        badge:(label,tone)=>el('span',{tone},label),info:t=>el('p',{},t),empty:t=>el('p',{},t),table:(label,heads,rows)=>el('section',{},label,heads,rows),
        pager:()=>el('div',{},'Phân trang'),deflist:rows=>el('dl',{},rows),tabs:(items,current,onChange)=>el('nav',{},items.map(([k,v])=>button(v,()=>onChange(k)))),
        localStatus:(n,text)=>{n.textContent=text;},guarded:async(n,f)=>f(),RequestError:Error,responseNames:{Pending:'Chưa phản hồi',Attend:'Tham dự',Absent:'Không tham dự',Substitute:'Dự thay'},
        call:async(method,args,opts)=>{calls.push({method,args:clean(args),opts:opts&&clean(opts)});
            if(method==='event_notices')return {items:[eventRow],page:1,has_next:false};
            if(method==='event_meal_notices')return {items:[mealRow],page:1,has_next:false};
            if(method==='event_notice_logs'||method==='event_meal_notice_logs')return {items:[modelLog,fileEvaluation,uploadOnly,verifyMismatch,verifyMatched].filter(v=>!args.step||args.step==='all'||v.step===args.step),page:1,has_next:false};
            if(method==='event_inbound_logs')return {items:[inbound],page:1,has_next:false};
            if(method==='retry_notice')return {state:'Planned'};
            throw Error('unexpected method');
        }};
    const window={VPTUTQEvents:U};const ctx={window,queueMicrotask,console};vm.createContext(ctx);vm.runInContext(historySource,ctx);return {H:window.VPTUTQNoticeHistory,calls};
}
const flush=()=>new Promise(resolve=>setImmediate(resolve));
function byName(root,name){const n=find(root,v=>v.attrs.name===name);assert.ok(n,name);return n;}
function byButton(root,label){const n=find(root,v=>v.tag==='button'&&v.textContent===label);assert.ok(n,label);return n;}
function baseEnvironment(){
    const app=new Node('main'),content=new Node('section'),live=new Node('p'),dialog=new Node('dialog');
    app.dataset={page:'events',admin:'1',kitchen:'0',dashboardCsrf:'private-csrf',frappeCsrf:'private-frappe'};
    const doc={cookie:'lunch_dashboard_csrf=private-csrf',getElementById:id=>({'vpt-event-app':app,'vpt-event-content':content,'vpt-event-status':live,'vpt-event-dialog':dialog})[id],createElement:t=>new Node(t),createTextNode:v=>String(v),body:new Node('body'),addEventListener(){},activeElement:null};
    const calls=[],window={addEventListener(){},confirm:()=>true};
    const ctx={document:doc,window,location:{replace(){throw Error('unexpected redirect')}},Node,URLSearchParams,FormData,Blob,URL,setTimeout,fetch:async(url,opts)=>{calls.push({url,opts});return {ok:true,status:200,json:async()=>({message:{items:[]}}),headers:{get:()=>''}};},File:globalThis.File,console};
    vm.createContext(ctx);vm.runInContext(baseSource,ctx);return {U:window.VPTUTQEvents,calls};
}
(async()=>{
    const {H,calls}=environment();
    assert.equal(H.time('', 'Chưa có lần gửi'),'Chưa có lần gửi');assert.equal(H.time(ts),'26/12/2026 21:00:01');
    assert.equal(H.time('2026-12-26T14:00:01Z'),'26/12/2026 14:00:01 UTC');assert.equal(H.time('invalid'),'—');
    assert.equal(H.noticePresentation(modelRow).label,'Không gửi — OA chưa cấu hình');
    assert.notEqual(H.noticePresentation({state:'Sent',verification_state:'OA accepted unverified',accepted_on:ts}).tone,'ok');
    assert.match(H.noticePresentation({state:'Sent',verification_state:'Legacy unverified',completed_on:ts}).label,/chưa xác minh/);
    assert.notEqual(H.noticePresentation({state:'Sent',verification_state:'Verified success',verified_on:''}).tone,'ok');
    assert.equal(H.noticePresentation({state:'Sent',verification_state:'Verified success',verified_on:ts}).tone,'ok');
    assert.notEqual(H.logPresentation({phase:'Claim',outcome:'Claimed'}).tone,'ok');
    assert.notEqual(H.logPresentation({phase:'Result',outcome:'OA accepted unverified',accepted_on:ts}).tone,'ok');
    assert.notEqual(H.logPresentation({phase:'Verification',outcome:'Verified success',verified_on:ts}).tone,'ok');assert.equal(H.logPresentation({phase:'Verification',outcome:'Verified success',verified_on:ts,provider_occurred_on:ts,verification_basis:'record_and_text'}).tone,'ok');
    assert.match(H.logPresentation(verifyMismatch).label,/chưa khớp/);assert.equal(H.reasonText('verification_recipient_mismatch'),'Người nhận không khớp');assert.equal(H.reasonText('verification_unavailable'),'Chưa truy xuất được thông tin xác minh từ OA');
    assert.equal(H.canRetry({...modelRow,state:'Failed',verification_state:'Failed confirmed',failure_code:'provider_rejected',can_retry:true}),true);
    assert.equal(H.canRetry({...modelRow,state:'Failed',verification_state:'Unknown',failure_code:'provider_rejected',can_retry:true}),false);
    assert.equal(H.canRetry({...modelRow,state:'Pending verification',verification_state:'OA accepted unverified',failure_code:'provider_rejected',can_retry:true}),false);
    assert.equal(H.reasonText('DO-NOT-SHOW-PRIVATE-ERROR'),'Cần đối soát kết quả');
    assert.equal(H.safeDateRange('2026-12-27','2026-12-26'),false);assert.equal(H.safeDateRange('2026-12-26','2026-12-27'),true);
    assert.deepEqual(clean(H.safeButtons(modelLog.content.steps[2].message)),[{title:'Tham dự',command:'SK-0123456789ABCDEF THAMDU'}]);
    assert.equal(H.inboundPresentation(inbound).tone,'pending');assert.match(H.inboundReason(inbound.reason),/sau hạn/);
    assert.notEqual(H.inboundPresentation({status:'Recorded',processed_on:''}).label,'Đã ghi nhận phản hồi');
    assert.equal(H.inboundCode('TOKEN-RAW'),'—');assert.equal(H.inboundCode(inbound.event_code),inbound.event_code);
    const root=H.createEvent({parent:'event-synthetic',isActive:()=>true});await flush();
    assert.deepEqual(calls[0],{method:'event_notices',args:{event_id:'event-synthetic',state:'all',verification_state:'all',search:'',start:'',end:'',date_basis:'planned',kind:'all',purpose:'all',milestone:'all',page:1,page_size:25},opts:undefined});
    assert.match(root.textContent,/Không gửi — OA chưa cấu hình/);assert.match(root.textContent,/Chưa có lần gửi/);
    assert.deepEqual(clean(byName(root,'notice_state').options.map(x=>x[0])),['all','Planned','Needs review','Sending','Sent','Failed','Cancelled','Not sent','Pending verification']);
    assert.deepEqual(clean(byName(root,'notice_date_basis').options.map(x=>x[0])),['planned','evaluated','attempted','accepted','verified']);
    assert.deepEqual(clean(byName(root,'notice_kind').options.map(x=>x[0])),['all','Guest','Creator']);
    assert.deepEqual(clean(byName(root,'notice_purpose').options.map(x=>x[0])),['all','Invitation','Reminder','Status','Recap']);
    byName(root,'notice_search').value='Người A';byName(root,'notice_verification').value='Unconfigured';byName(root,'notice_start').value='2026-12-26';byName(root,'notice_end').value='2026-12-27';
    byName(root,'notice_date_basis').value='accepted';byName(root,'notice_kind').value='Guest';byName(root,'notice_purpose').value='Invitation';byButton(root,'Tìm kiếm').click();await flush();
    assert.deepEqual(calls[1].args,{event_id:'event-synthetic',state:'all',verification_state:'Unconfigured',search:'Người A',start:'2026-12-26',end:'2026-12-27',date_basis:'accepted',kind:'Guest',purpose:'Invitation',milestone:'all',page:1,page_size:25});
    byButton(root,'Xem chi tiết').click();await flush();
    assert.deepEqual(calls[2].args,{event_id:'event-synthetic',notice_id:'notice-synthetic',step:'all',page:1,page_size:25});assert.equal(calls[2].method,'event_notice_logs');
    const historyRegion=find(root,n=>n.attrs['aria-label']==='Các bước và lần ghi nhận');assert.ok(historyRegion);
    const actualCards=()=>historyRegion.children.filter(n=>n instanceof Node&&String(n.attrs.class||'').split(' ').includes('ev-notice-log'));
    assert.equal(actualCards().length,5,'native append must insert five actual log card nodes, never stringify their array');
    assert.doesNotMatch(historyRegion.textContent,/\[object HTMLElement\]/);assert.match(historyRegion.textContent,/Phân trang/);
    assert.match(root.textContent,/Nội dung đã được ghi nhận/);assert.match(root.textContent,/<b>Nội dung an toàn<\/b>/);assert.match(root.textContent,/giay-moi.pdf/);assert.match(root.textContent,/SK-0123456789ABCDEF THAMDU/);assert.match(root.textContent,/Thử tải tệp lên OA 26\/12\/2026 21:00:01/);assert.match(root.textContent,/Người nhận không khớp/);assert.match(root.textContent,/Đối chiếu đúng bản tin và nội dung văn bản/);assert.match(root.textContent,/26\/12\/2026 21:00:02/);
    assert.doesNotMatch(root.textContent,/DO-NOT-SHOW|PRIVATE-RECEIPT/);assert.equal(find(root,n=>n.tag==='button'&&n.textContent==='Yêu cầu gửi lại'),null);
    assert.match(root.textContent,/Có tham chiếu đã lưu trong hồ sơ/);
    assert.deepEqual(clean(byName(root,'notice_log_step').options.map(x=>x[0])),['all','summary','invitation_file','confirmation','reminder','event_status','creator_recap','meal_reminder']);
    byName(root,'notice_log_step').value='invitation_file';byButton(root,'Lọc bước').click();await flush();
    assert.deepEqual(calls.at(-1).args,{event_id:'event-synthetic',notice_id:'notice-synthetic',step:'invitation_file',page:1,page_size:25});
    assert.equal(calls.at(-1).method,'event_notice_logs');assert.match(root.textContent,/Đánh giá mốc · Tệp giấy mời/);assert.match(root.textContent,/Kết quả lần xử lý · Tệp giấy mời/);assert.match(root.textContent,/giay-moi.pdf/);assert.doesNotMatch(root.textContent,/<b>Nội dung an toàn<\/b>|Người nhận không khớp|SK-0123456789ABCDEF THAMDU/);
    assert.equal(actualCards().length,2);assert.match(historyRegion.textContent,/Phân trang/);
    byName(root,'notice_log_step').value='meal_reminder';byButton(root,'Lọc bước').click();await flush();
    assert.equal(actualCards().length,0);assert.match(historyRegion.textContent,/Chưa có lần ghi nhận chi tiết/);assert.match(historyRegion.textContent,/Phân trang/);assert.doesNotMatch(historyRegion.textContent,/\[object HTMLElement\]/);
    byButton(root,'← Về danh sách thông báo').click();byButton(root,'Xóa lọc').click();await flush();assert.deepEqual(calls.at(-1).args,calls[0].args);
    byButton(root,'Phản hồi tiếp nhận').click();await flush();
    assert.deepEqual(calls.at(-1).args,{event_id:'event-synthetic',search:'',status:'all',start:'',end:'',page:1,page_size:25});assert.equal(calls.at(-1).method,'event_inbound_logs');
    byName(root,'inbound_status').value='Held';byButton(root,'Tìm kiếm').click();await flush();assert.equal(calls.at(-1).args.status,'Held');
    assert.match(root.textContent,/Tiếp nhận sau hạn/);assert.match(root.textContent,/Chưa áp dụng/);assert.doesNotMatch(root.textContent,/DO-NOT-SHOW|PRIVATE-RECEIPT|1234567890123/);
    // Deliberate retry is only a request after confirmation; the UI never marks a send success.
    const failed={...modelRow,state:'Failed',verification_state:'Failed confirmed',failure_code:'provider_rejected',can_retry:true};
    const retry=environment(true,false,'events',modelRow,failed),retryRoot=retry.H.createEvent({parent:'event-synthetic'});await flush();
    byButton(retryRoot,'Xem chi tiết').click();await flush();byButton(retryRoot,'Yêu cầu gửi lại').click();await flush();
    assert.equal(retry.calls.filter(c=>c.method==='retry_notice').length,0);byName(retryRoot,'retry_reason').value='Đã đối soát lỗi gửi';await byButton(retryRoot,'Xác nhận yêu cầu gửi lại').click();await flush();
    const posted=retry.calls.filter(c=>c.method==='retry_notice');assert.equal(posted.length,1);assert.deepEqual(posted[0].args,{notice_type:'event',notice_id:'notice-synthetic',reason:'Đã đối soát lỗi gửi'});assert.deepEqual(posted[0].opts,{write:true});assert.match(retryRoot.textContent,/Chưa xác nhận gửi thành công/);
    const k=environment(false,true,'events',failed);
    k.H.create({type:'event',parent:'event-synthetic'});k.H.create({type:'meal',parent:'meal-synthetic',canView:false});await flush();assert.equal(k.calls.length,0);
    const kRoot=k.H.create({type:'meal',parent:'meal-synthetic',canView:true});await flush();assert.equal(k.calls[0].method,'event_meal_notices');assert.deepEqual(k.calls[0].args,{event_meal_id:'meal-synthetic',state:'all',verification_state:'all',search:'',start:'',end:'',date_basis:'planned',kind:'all',purpose:'all',page:1,page_size:25});assert.equal(find(kRoot,n=>n.attrs.name==='notice_kind'||n.attrs.name==='notice_purpose'||n.attrs.name==='notice_milestone'),null);
    byButton(kRoot,'Xem chi tiết').click();await flush();assert.equal(k.calls[1].method,'event_meal_notice_logs');assert.deepEqual(k.calls[1].args,{event_meal_id:'meal-synthetic',notice_id:'notice-synthetic',step:'all',page:1,page_size:25});assert.equal(find(kRoot,n=>n.tag==='button'&&n.textContent==='Yêu cầu gửi lại'),null);assert.equal(k.H.canRetry({...modelRow,state:'Failed',verification_state:'Failed confirmed',failure_code:'provider_rejected',can_retry:true}),false);
    assert.equal(environment(false,false).H,undefined);
    const {U,calls:baseCalls}=baseEnvironment();assert.deepEqual(clean(U.pcResponseCommands({can_respond:true,event_code:'SK-0123456789ABCDEF'})),['SK-0123456789ABCDEF THAMDU','SK-0123456789ABCDEF VANG','SK-0123456789ABCDEF DUTHAY <Họ tên> | <Đơn vị>']);
    assert.deepEqual(clean(U.pcResponseCommands({can_respond:false,event_code:'SK-0123456789ABCDEF'})),[]);assert.deepEqual(clean(U.pcResponseCommands({can_respond:true,event_code:'SK-fake'})),[]);
    await U.call('event_inbound_logs',{event_id:'event-synthetic',status:'Held'});assert.match(baseCalls[0].url,/^\/api\/method\/food_order_app\.vptutq_events\.inbound_polling\.event_inbound_logs\?/);assert.equal(baseCalls[0].opts.method,'GET');
    await U.call('event_notice_logs',{event_id:'event-synthetic',notice_id:'notice-synthetic',page:1,page_size:25});assert.match(baseCalls[1].url,/^\/api\/method\/food_order_app\.vptutq_events\.api\.event_notice_logs\?/);
    assert.equal(baseCalls.some(c=>c.opts.method==='POST'),false);
    const adminSource=fs.readFileSync(path.join(js,'vptutq_events_admin.js'),'utf8'),mealSource=fs.readFileSync(path.join(js,'vptutq_events_meals.js'),'utf8'),shell=fs.readFileSync(path.join(__dirname,'../food_order_app/templates/includes/vptutq_events_shell.html'),'utf8');
    assert.match(adminSource,/Gửi thành công đã xác minh: /);assert.doesNotMatch(adminSource,/Số thông báo đã ghi nhận gửi:/);assert.match(adminSource,/U\.pcResponseCommands\(d\)/);assert.match(mealSource,/\(U\.admin\|\|U\.kitchen\)&&v\.can_view_notices===true\?button\("Thông báo"/);const order=['vptutq_timeline.js?v=1','vptutq_ui.js?v=2','vptutq_org_selector.js?v=3','vptutq_events_base.js?v=9','vptutq_events_notice_history.js?v=6','vptutq_events_meals.js?v=7','vptutq_events_admin.js?v=10'].map(asset=>shell.indexOf(asset));assert.ok(order.every((i,j)=>i>=0&&(j===0||i>order[j-1])));assert.match(shell,/native_handoff_document/);
    console.log('PASS R5 scoped UI/mock: verification states + real/null times + snapshot steps/command safety + exact filters/details + Admin vs K + inbound audit + guest fallback syntax');
})().catch(e=>{console.error(e);process.exit(1)});
