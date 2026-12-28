"""Offline actual Chromium test of the shared schedule component; no Frappe/provider/network."""
from datetime import datetime, timezone
from pathlib import Path
from playwright.sync_api import sync_playwright

APP=Path(__file__).resolve().parents[1]/"food_order_app"
SCRIPT=(APP/"public/js/vptutq_timeline.js").read_text(encoding="utf8")
CSS=(APP/"public/css/vptutq_theme.css").read_text(encoding="utf8")
ORIGIN="https://timeline.example.test"
URL=ORIGIN+"/"
# Real private browser profile is never opened. Route fulfillment is synthetic.
HTML='<meta charset="utf8"><style>*{box-sizing:border-box}body{margin:0}section{padding:12px}'+CSS+'</style><section id="items"></section>'

CHECK=r"""
() => {
 const T=window.VPTUTQTimeline, assert=(ok,x)=>{if(!ok)throw Error(x);};
 const a=T.parseTime("2026-12-29 07:00:00"), b=T.parseTime("2026-12-29T08:00:00.000001");
 assert(a===Date.UTC(2026,11,29,0,0,0),"VN timezone parse");
 for(const bad of ["2026-12-29","2026-02-30 07:00:00","2026-13-01 00:00:00","2026-12-29 24:00:00","2026-12-29 07:60:00","2026-12-29 07:00:60","2026-12-29T07:00:00Z","2026-12-29 07:00:00+07:00","bad",null]) assert(T.parseTime(bad)===null,"malformed");
 for(const [now,phase] of [[a-86400001,"planned"],[a-86400000,"soon"],[a-1,"soon"],[a,"ongoing"],[b-1,"ongoing"],[b,"ended"],[b+1,"ended"]]){
   assert(T.project(a,b,now).phase===phase,"boundary "+phase);
 }
 assert(T.project(a,b,a-86400001).remaining===86401,"ceil future");
 assert(T.formatRemaining(90061)==="01 ngày : 01 giờ : 01 phút : 01 giây","four units");
 assert(T.project(a,a,a,"Upcoming").phase==="planned"&&!T.project(a,a,a,"Upcoming").ticking,"inverted fallback");
 assert(T.project(a,b,null,"Ongoing").phase==="ongoing"&&!T.project(a,b,null,"Ongoing").ticking,"missing clock fixed fallback");
 assert(T.project(a,b,a-1,"Ended").phase==="ended"&&!T.project(a,b,a-1,"Ended").ticking,"terminal server authoritative");
 assert(T.project(a,b,a-1,"Ongoing").phase==="ongoing","server ongoing floor");
 for(const [state,phase] of [["Bản nháp","draft"],["Đã huỷ","cancelled"],["Hoàn thành","ended"]]){
   assert(T.project(a,b,a-1,"",state).phase===phase&&!T.project(a,b,a-1,"",state).ticking,"registration override");
 }
 assert(T.project(a,b,a-1,"","Đã chốt").phase==="soon","early registration close separate");
 return true;
}
"""

def state(page):
    return page.locator("#live").get_attribute("data-phase")

def active(page):
    return page.evaluate("window.__timers.size")

def main():
    with sync_playwright() as p:
        browser=p.chromium.launch(headless=True,chromium_sandbox=True)
        context=browser.new_context(offline=True,timezone_id="America/New_York")
        def route(req):
            if req.request.url==URL: req.fulfill(status=200,content_type="text/html",body=HTML)
            else: req.abort()
        context.route("**/*",route)
        page=context.new_page()
        page.goto(URL)
        # Deliberately wrong wall clock and unrelated browser timezone.
        page.clock.install(time=datetime(2040,1,1,tzinfo=timezone.utc))
        page.evaluate("""() => {
          const s=window.setTimeout.bind(window),c=window.clearTimeout.bind(window);
          window.__timers=new Set();
          window.setTimeout=(fn,ms,...args)=>{let id=s((...rest)=>{window.__timers.delete(id);fn(...rest)},ms,...args);if(ms===1000)window.__timers.add(id);return id;};
          window.clearTimeout=id=>{window.__timers.delete(id);c(id);};
          let h=false;Object.defineProperty(document,"hidden",{get:()=>h});
          window.__hide=value=>{h=value;document.dispatchEvent(new Event("visibilitychange"));};
        }""")
        page.add_script_tag(content=SCRIPT)
        assert page.evaluate(CHECK)
        # A missing/invalid/foreign Date may show a snapshot but never ticks.
        assert page.evaluate("""() => {
          const T=VPTUTQTimeline,host=document.querySelector("#items");
          const bad=(url,date,redirected=false)=>({ok:true,url,redirected,headers:{get:()=>date}});
          if(T.observe(bad("https://foreign.test/a","Mon, 28 Dec 2026 00:00:00 GMT"))||
             T.observe(bad(location.origin+"/rpc","not a date"))||
             T.observe(bad(location.origin+"/rpc","Mon, 28 Dec 2026 00:00:00 GMT",true)))return false;
          const n=T.create({start:"2026-12-28 07:00:02",end:"2026-12-28 07:00:04",state:"Upcoming"});
          n.id="live";host.append(n);return true;
        }""")
        assert state(page)=="planned" and page.locator("#live .vpt-timeline-countdown").is_hidden()
        assert active(page)==0
        # Trusted Date anchors to server, never local wall; 2s→1s→live→ended.
        assert page.evaluate("""() => VPTUTQTimeline.observe({ok:true,url:location.origin+"/api",
          redirected:false,headers:{get:k=>k==="date"?"Mon, 28 Dec 2026 00:00:00 GMT":null}})""")
        assert state(page)=="soon" and "02 giây" in page.locator("#live .vpt-timeline-countdown").inner_text()
        assert active(page)==1
        assert page.locator("#live .vpt-timeline-badge").evaluate("(e)=>getComputedStyle(e).backgroundColor")=="rgb(255, 237, 217)"
        page.clock.run_for(1000)
        assert state(page)=="soon" and "01 giây" in page.locator("#live .vpt-timeline-countdown").inner_text()
        page.clock.run_for(1000)
        assert state(page)=="ongoing" and page.locator("#live .vpt-timeline-countdown").is_hidden()
        assert active(page)==1
        assert page.locator("#live .vpt-timeline-badge").evaluate("(e)=>getComputedStyle(e).backgroundColor")=="rgb(253, 236, 238)"
        page.emulate_media(reduced_motion="reduce")
        assert page.locator("#live .vpt-timeline-dot").evaluate("(e)=>getComputedStyle(e,'::after').animationName")=="none"
        page.emulate_media(reduced_motion="no-preference")
        assert page.locator("#live .vpt-timeline-dot").evaluate("(e)=>getComputedStyle(e,'::after').animationName")=="vpt-timeline-ring"
        page.clock.run_for(2000)
        assert state(page)=="ended" and active(page)==0
        assert page.locator("#live .vpt-timeline-badge").evaluate("(e)=>getComputedStyle(e).backgroundColor")=="rgb(237, 240, 242)"
        # A delayed earlier response must not rewind a completed schedule.
        page.evaluate('VPTUTQTimeline.observe({ok:true,url:location.origin+"/api",redirected:false,headers:{get:()=>"Sun, 27 Dec 2026 00:00:00 GMT"}})')
        assert state(page)=="ended" and active(page)==0
        # 100 items: one timer. Hidden document stops every tick; return
        # projects elapsed monotonic time immediately, detached cards stop it.
        page.evaluate("""() => {
          const host=document.querySelector("#items");host.replaceChildren();
          for(let i=0;i<100;i++) host.append(VPTUTQTimeline.create({start:"2026-12-28 07:00:10",end:"2026-12-28 07:00:12",state:"Upcoming"}));
          host.firstElementChild.id="live";
        }""")
        assert active(page)==1 and state(page)=="soon"
        page.evaluate("__hide(true)")
        assert active(page)==0
        page.clock.run_for(8000)
        assert state(page)=="soon" and active(page)==0
        page.evaluate("__hide(false)")
        assert state(page)=="ended" and active(page)==0
        page.evaluate("""() => {
          const h=document.querySelector("#items");h.replaceChildren(VPTUTQTimeline.create({start:"2026-12-30 07:00:00",end:"2026-12-30 08:00:00",state:"Upcoming",prominent:true,label:"Lịch hội nghị"}));
          h.firstElementChild.id="live";
        }""")
        assert state(page)=="planned" and active(page)==1
        assert page.locator("#live .vpt-timeline-badge").evaluate("(e)=>getComputedStyle(e).backgroundColor")=="rgb(255, 246, 217)"
        page.evaluate("document.querySelector(\"#items\").hidden=true")
        assert active(page)==0
        page.evaluate("document.querySelector(\"#items\").hidden=false")
        assert active(page)==1
        # Scope lifecycle and mobile layout: all four widths must be readable.
        for width in (320,375,768,1440):
            page.set_viewport_size({"width":width,"height":700})
            box=page.locator("#live .vpt-timeline-countdown").evaluate("""e=>({w:e.clientWidth,s:e.scrollWidth,right:e.getBoundingClientRect().right})""")
            assert box["w"]>0 and box["s"]<=box["w"]+1 and box["right"]<=width+1
        page.evaluate("window.dispatchEvent(new Event('pagehide'))")
        assert active(page)==0
        page.evaluate("window.dispatchEvent(new Event('pageshow'))")
        assert active(page)==1
        page.evaluate("document.querySelector('#items').replaceChildren()")
        assert active(page)==0
        context.close();browser.close()
    print("PASS timeline: strict Vietnam boundaries, server Date, live transitions, reduced motion, one shared timer/100 rows, hidden/pagehide cleanup, 4 widths; mock only, zero network")

if __name__=="__main__":
    main()
