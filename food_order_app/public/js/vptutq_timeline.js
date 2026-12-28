/* Read-only Vietnam event/meal timeline. Registration and permissions remain server-owned. */
(function () {
    "use strict";
    if (window.VPTUTQTimeline) return;
    const DAY = 86400000;
    const LOCAL_OFFSET = 7 * 3600000;
    const records = new Map();
    let anchor = null, timer = null, pending = false, paused = false;

    // Frappe supplies site-local, naive Vietnam timestamps. Never let the
    // browser's timezone or overflowing Date components reinterpret them.
    function parseTime(value) {
        if (typeof value !== "string") return null;
        const m = /^(\d{4})-(\d{2})-(\d{2})[ T](\d{2}):(\d{2})(?::(\d{2})(?:\.(\d{1,6}))?)?$/.exec(value);
        if (!m) return null;
        const y=+m[1], month=+m[2], day=+m[3], hour=+m[4], minute=+m[5], second=+(m[6]||0);
        const milli=+(m[7]||"").padEnd(3,"0").slice(0,3) || 0;
        if (y<1000 || month<1 || month>12 || day<1 || day>31 || hour>23 || minute>59 || second>59) return null;
        const utc=Date.UTC(y,month-1,day,hour,minute,second,milli), check=new Date(utc);
        if (check.getUTCFullYear()!==y || check.getUTCMonth()!==month-1 || check.getUTCDate()!==day) return null;
        return utc-LOCAL_OFFSET;
    }

    // Server snapshot only. No Date.now(), no clock polling, no API grants.
    function estimate() {
        return anchor ? anchor.epoch + Math.max(0,performance.now()-anchor.monotonic) : null;
    }
    function setAnchor(epoch) {
        if (!Number.isFinite(epoch)) return false;
        const previous=estimate();
        anchor={epoch:previous===null?epoch:Math.max(epoch,previous), monotonic:performance.now()};
        requestRefresh();
        return true;
    }
    function observe(response) {
        // An already authorized, successful same-origin fresh response.
        try {
            if (!response?.ok || response.redirected || !response.url ||
                new URL(response.url).origin!==location.origin) return false;
            const value=response.headers.get("date");
            if (typeof value!=="string") return false;
            const epoch=Date.parse(value);
            if (!Number.isFinite(epoch) || new Date(epoch).toUTCString()!==value) return false;
            return setAnchor(epoch);
        } catch (_) { return false; }
    }

    const labels={planned:"Chưa diễn ra",soon:"Sắp diễn ra",ongoing:"Đang diễn ra",ended:"Đã kết thúc",
        cancelled:"Đã hủy",draft:"Bản nháp",unknown:"Chưa xác định"};
    const serverStates={Upcoming:"planned",Scheduled:"planned",Ongoing:"ongoing",Ended:"ended",
        "Chưa diễn ra":"planned","Sắp diễn ra":"soon","Đang diễn ra":"ongoing","Đã kết thúc":"ended"};
    const overrides={Draft:"draft","Bản nháp":"draft",Cancelled:"cancelled",Canceled:"cancelled",
        "Đã huỷ":"cancelled","Đã hủy":"cancelled",Completed:"ended","Hoàn thành":"ended"};

    function project(start,end,now,state="",registration="") {
        const fixed=Object.hasOwn(overrides,registration)?overrides[registration]:Object.hasOwn(overrides,state)?overrides[state]:null;
        if (fixed) return {phase:fixed,remaining:null,ticking:false};
        // A terminal server snapshot cannot be reopened by a clock estimate.
        if (state==="Ended" || state==="Đã kết thúc") return {phase:"ended",remaining:null,ticking:false};
        const valid=Number.isFinite(start)&&Number.isFinite(end)&&end>start&&Number.isFinite(now);
        if (!valid) {
            const phase=Object.hasOwn(serverStates,state)?serverStates[state]:"unknown";
            return {phase,remaining:null,ticking:false};
        }
        if (now>=end) return {phase:"ended",remaining:null,ticking:false};
        if (now>=start || state==="Ongoing" || state==="Đang diễn ra") return {phase:"ongoing",remaining:null,ticking:true};
        return {phase:start-now<=DAY?"soon":"planned",remaining:Math.ceil((start-now)/1000),ticking:true};
    }

    function formatRemaining(seconds) {
        const n=Math.max(0,Math.ceil(seconds));
        const part=v=>String(v).padStart(2,"0");
        return part(Math.floor(n/86400))+" ngày : "+part(Math.floor(n%86400/3600))+" giờ : "+
            part(Math.floor(n%3600/60))+" phút : "+part(n%60)+" giây";
    }

    function span(className) {
        const node=document.createElement("span");
        node.className=className;
        return node;
    }
    function changeText(node,value) { if (node.textContent!==value) node.textContent=value; }
    function make(options) {
        const node=span("vpt-timeline"), badge=span("vpt-timeline-badge"), dot=span("vpt-timeline-dot"), label=span("vpt-timeline-state");
        dot.setAttribute("aria-hidden","true"); badge.append(dot,label);
        const caption=span("vpt-timeline-caption"), countdown=span("vpt-timeline-countdown");
        if (options.label) {caption.textContent=options.label;node.append(caption);}
        if (options.prominent) {node.classList.add("vpt-timeline-prominent");label.setAttribute("aria-live","polite");}
        countdown.setAttribute("role","timer");countdown.setAttribute("aria-live","off");countdown.hidden=true;
        node.append(badge,countdown);
        const rec={node,label,countdown,start:parseTime(options.start),end:parseTime(options.end),
            state:options.state,registration:options.registration};
        records.set(node,rec);
        render(rec,estimate());
        requestRefresh();
        return node;
    }
    function render(rec,now) {
        const view=project(rec.start,rec.end,now,rec.state,rec.registration);
        if (rec.node.dataset.phase!==view.phase) rec.node.dataset.phase=view.phase;
        changeText(rec.label,labels[view.phase]);
        const counting=view.remaining!==null;
        if (rec.countdown.hidden===counting) rec.countdown.hidden=!counting;
        changeText(rec.countdown,counting?"Bắt đầu sau "+formatRemaining(view.remaining):"");
        if ((!Number.isFinite(rec.start)||!Number.isFinite(rec.end)||rec.end<=rec.start||now===null) && view.phase==="unknown")
            rec.node.title="Chưa đủ thông tin thời gian để xác định lịch.";
        else if (rec.node.title) rec.node.removeAttribute("title");
        return view.ticking;
    }
    function stop() { if(timer!==null){clearTimeout(timer);timer=null;} }
    function requestRefresh() {
        if (pending) return;
        pending=true;
        queueMicrotask(refresh);
    }
    function mountSlots() {
        for(const slot of document.querySelectorAll("[data-vpt-timeline-slot]")) {
            slot.removeAttribute("data-vpt-timeline-slot");
            slot.replaceChildren(make({start:slot.dataset.start,end:slot.dataset.end,state:slot.dataset.state,
                registration:slot.dataset.registration,label:slot.dataset.label,prominent:false}));
        }
    }
    function refresh() {
        pending=false;stop();mountSlots();
        const hidden=paused||document.hidden;
        const now=estimate();
        let running=false;
        for (const [node,rec] of records) {
            if (!node.isConnected) {records.delete(node);continue;}
            // Removed/paginated/hidden panels do not keep timers or change DOM.
            if (hidden||node.closest("[hidden]")) continue;
            if(render(rec,now)) running=true;
        }
        if(running&&!hidden) timer=setTimeout(refresh,1000);
    }
    // Only relevant element/visibility changes trigger reconciliation;
    // countdown text nodes do not feed back into the observer.
    const relevant=node=>node.nodeType===1 && (node.matches(".vpt-timeline,[data-vpt-timeline-slot]")||
        Boolean(node.querySelector(".vpt-timeline,[data-vpt-timeline-slot]")));
    function added(records) {
        if (records.some(change=>change.type==="attributes"||Array.from(change.addedNodes).some(relevant)||
            Array.from(change.removedNodes).some(relevant))) requestRefresh();
    }
    const clock=document.querySelector("[data-vpt-timeline-clock]");
    if (clock) setAnchor(parseTime(clock.dataset.vptTimelineClock));
    new MutationObserver(added).observe(document.body,{childList:true,subtree:true,attributes:true,attributeFilter:["hidden"]});
    document.addEventListener("visibilitychange",()=>{if(document.hidden)stop();else requestRefresh();});
    window.addEventListener("pagehide",()=>{paused=true;stop();});
    window.addEventListener("pageshow",()=>{paused=false;requestRefresh();});
    window.VPTUTQTimeline=Object.freeze({parseTime,project,formatRemaining,create:make,observe});
    requestRefresh();
})();
