"""Actual offline event/conference presenters plus R75 scoped styles.
Only synthetic API rows; no live site, real users or provider.
"""
import argparse,json
from pathlib import Path
from urllib.parse import parse_qs,urlsplit
from playwright.sync_api import sync_playwright
from offline_event_timeline_presenters import event_frame,frame,base,conference,DATE,ORIGIN
APP=Path(__file__).resolve().parents[1]/"food_order_app";JS=APP/"public/js";CSS=APP/"public/css"

def paged(rows,query):
    size=int(query.get("page_size",[20])[0]);page=int(query.get("page",[1])[0]);total=len(rows);last=max(1,(total+size-1)//size);page=min(last,max(1,page))
    return dict(items=rows[(page-1)*size:page*size],page=page,page_size=size,total_records=total,total_pages=last,has_next=page<last)

def main():
    ap=argparse.ArgumentParser();ap.add_argument('--screenshots',type=Path);opts=ap.parse_args()
    if opts.screenshots:opts.screenshots.mkdir(parents=True,exist_ok=True)
    events=[dict(base,id=f"synthetic-event-{i}",title=f"Hội nghị {i:03}") for i in range(55,0,-1)];meals=[dict(conference,name=f"synthetic-conf-{i}",conference_name=f"Cơm hội nghị {i:03}") for i in range(45,0,-1)]
    checks=0;unexpected=[];requests=[]
    with sync_playwright() as p:
        browser=p.chromium.launch(headless=True,chromium_sandbox=True)
        def ctx_for(reduced=False,w=1440,h=900,mobile=False):
            ctx=browser.new_context(offline=True,reduced_motion="reduce" if reduced else "no-preference",viewport=dict(width=w,height=h),is_mobile=mobile,has_touch=mobile)
            ctx.add_cookies([{"name":"lunch_dashboard_csrf","value":"synthetic","url":ORIGIN}])
            def handle(route):
                u=urlsplit(route.request.url)
                if u.netloc!=urlsplit(ORIGIN).netloc or route.request.method!="GET":unexpected.append(u.path);route.abort();return
                if u.path=="/su-kien":
                    markup=event_frame("admin=1" in u.query).replace('<body>','<body><div class="vpt-shell vpt-events">').replace('</body>','</div></body>').replace('<main id="vpt-event-app"','<main class="vpt-main" id="vpt-event-app"');route.fulfill(body=markup,content_type="text/html");return
                if u.path=="/com-hoi-nghi":
                    markup=frame('<div class="vpt-shell vpt-conference"><nav class="vpt-tabs"><button data-tab="conferences">Danh sách</button></nav><p id="vpt-status"></p><main class="vpt-main" id="vpt-content" data-office="1"></main><dialog id="vpt-dialog"></dialog></div>');route.fulfill(body=markup,content_type="text/html");return
                if u.path=="/legacy-negative":route.fulfill(body=frame('<div class="vpt-shell"><main class="vpt-main"><button id="old">Existing route</button></main></div>'),content_type="text/html");return
                name=u.path.rsplit('.',1)[-1];q=parse_qs(u.query)
                if name=="list_events":data=paged(events,q)
                elif name=="conferences":data=paged(meals,q)
                else:unexpected.append(u.path);route.abort();return
                requests.append(name);route.fulfill(headers={"content-type":"application/json","date":DATE},body=json.dumps({"message":data},ensure_ascii=False))
            ctx.route('**/*',handle);return ctx,ctx.new_page()
        def load(page,path,*files):
            page.goto(ORIGIN+path)
            for name in ("conference.css","vptutq_events.css","vptutq_theme.css"):
                page.add_style_tag(content=(CSS/name).read_text(encoding='utf8'))
            for name in ("vptutq_timeline.js","vptutq_ui.js",*files):page.add_script_tag(content=(JS/name).read_text(encoding='utf8'))
        def style(loc):return loc.evaluate("e=>{let s=getComputedStyle(e);return {transform:s.transform,shadow:s.boxShadow,background:s.backgroundColor,outline:s.outlineStyle,duration:s.transitionDuration}}")
        def hover(page,loc):
            before=style(loc);loc.hover();page.wait_for_timeout(220);after=style(loc);assert after['transform']!='none' and after['shadow']!=before['shadow'],(before,after);return after
        ctx,page=ctx_for();load(page,'/su-kien?admin=1','vptutq_events_base.js','vptutq_events_admin.js');primary=page.get_by_role('button',name='＋ Tạo sự kiện');primary.wait_for();assert hover(page,primary)['background']=='rgb(165, 0, 16)';checks+=1
        detail=page.get_by_role('button',name='Xem chi tiết').first;hover(page,detail);page.keyboard.press('Tab');detail.focus();assert style(detail)['outline']!='none';checks+=1
        pager=page.locator('.vpt-list-pager');disabled=pager.get_by_role('button',name='Đầu',exact=True);assert disabled.is_disabled();s=style(disabled);disabled.hover(force=True);page.wait_for_timeout(220);assert style(disabled)['transform']=='none' and style(disabled)['shadow']==s['shadow'];hover(page,pager.get_by_role('button',name='Sau',exact=True));checks+=1
        passive=page.locator('.ev-card').first;assert style(passive)['transform']=='none';checks+=1
        if opts.screenshots:page.screenshot(path=str(opts.screenshots/'R75-event-actions.png'))
        ctx.close()
        ctx,page=ctx_for();load(page,'/com-hoi-nghi','conference.js');action=page.get_by_role('button',name='Tạo phiên đăng ký');action.wait_for();hover(page,action);tab=page.get_by_role('button',name='Danh sách');hover(page,tab);checks+=1
        pager=page.locator('.vpt-list-pager');pager.wait_for();hover(page,pager.get_by_role('button',name='Sau',exact=True));page.keyboard.press('Tab');action.focus();assert style(action)['outline']!='none';checks+=1
        if opts.screenshots:page.screenshot(path=str(opts.screenshots/'R75-conference-actions.png'))
        ctx.close()
        ctx,page=ctx_for(reduced=True,w=768,h=900);load(page,'/su-kien','vptutq_events_base.js','vptutq_events_admin.js');button=page.get_by_role('button',name='Xem chi tiết').first;button.wait_for();before=style(button);button.hover();page.wait_for_timeout(220);after=style(button);assert after['transform']=='none' and after['duration']=='0s' and after['shadow']!=before['shadow'];checks+=1;ctx.close()
        ctx,page=ctx_for(w=390,h=844,mobile=True);load(page,'/com-hoi-nghi','conference.js');action=page.get_by_role('button',name='Tạo phiên đăng ký');action.wait_for();assert page.evaluate("!matchMedia('(hover:hover) and (pointer:fine)').matches");assert style(action)['transform']=='none';assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+1');checks+=1;ctx.close()
        ctx,page=ctx_for();load(page,'/legacy-negative');old=page.locator('#old');before=style(old);old.hover();page.wait_for_timeout(220);after=style(old);assert after['transform']=='none' and after['shadow']==before['shadow'] and after['duration']=='0s';checks+=1;ctx.close();browser.close()
    assert not unexpected,unexpected
    print(json.dumps(dict(checks=checks,synthetic_get=len(requests),unexpected=len(unexpected),real_site_requests=0,provider=0)))
if __name__=='__main__':main()
