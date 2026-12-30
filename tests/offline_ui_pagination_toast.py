"""Real offline Chromium, exact VPTUTQ UI code + synthetic scoped list responses.
No live site, network, account, capability, clipboard data, OAuth or provider.
"""
import json
import argparse
from pathlib import Path
from urllib.parse import parse_qs,urlsplit
from playwright.sync_api import sync_playwright
from offline_event_timeline_presenters import event_frame,frame,base,conference,DATE,ORIGIN
from offline_dashboard_layout import renderer as home_renderer, model as home_model, ASSETS

APP=Path(__file__).resolve().parents[1]/"food_order_app"
JS=APP/"public/js"
CSS=APP/"public/css"


def response(rows,query):
    size=int(query.get("page_size",[20])[0]); page=int(query.get("page",[1])[0]);
    search=query.get("search",[""])[0].casefold();
    filtered=[r for r in rows if search in r.get("title",r.get("conference_name","")).casefold()]
    last=max(1,(len(filtered)+size-1)//size);page=min(last,max(page,1));
    return dict(items=filtered[(page-1)*size:page*size],page=page,page_size=size,total_records=len(filtered),total_pages=last,has_next=page<last)


def main():
    records=[dict(base,id=f"event-{i}",title=f"Sự kiện {i:03}") for i in range(131,0,-1)]
    conferences=[dict(conference,name=f"conf-{i}",conference_name=f"Hội nghị {i:03}") for i in range(131,0,-1)]
    parser=argparse.ArgumentParser();parser.add_argument("--screenshots",type=Path);opts=parser.parse_args()
    if opts.screenshots:opts.screenshots.mkdir(parents=True,exist_ok=True)
    people=[dict(id=f"person-{i}",full_name=f"Nickname {i:03}",display_name=f"Khách {i:03}",name_source="real",title=f"Khách {i:03}",available=True) for i in range(1,132)]
    calls=[];unexpected=[];checks=0;render_home=home_renderer()
    with sync_playwright() as p:
        browser=p.chromium.launch(headless=True,chromium_sandbox=True)
        ctx=browser.new_context(offline=True,reduced_motion="reduce")
        ctx.add_cookies([{"name":"lunch_dashboard_csrf","value":"synthetic","url":ORIGIN}])
        def handle(route):
            u=urlsplit(route.request.url)
            if u.netloc!=urlsplit(ORIGIN).netloc or route.request.method!="GET":unexpected.append((u.path,route.request.method));route.abort();return
            if u.path in ASSETS:
                path=ASSETS[u.path];route.fulfill(body=path.read_text(encoding="utf8"),content_type="text/css" if path.suffix==".css" else "application/javascript");return
            if u.path=="/trang-chu":
                query=parse_qs(u.query);mapped={"page":query.get("invite_page",[1]),"page_size":query.get("invite_page_size",[20]),"search":query.get("invite_search",[""])}
                result=response(conferences,mapped);item=home_model("Admin");item.update(can_invites=True,invite_pager={k:v for k,v in result.items() if k!="items"},invite_search=mapped["search"][0],invite_page_sizes=[10,20,50,100],invites=[dict(name=v["name"],title=v["conference_name"],status=v["status"],deadline_label="12:00 ngày 30/12/2026") for v in result["items"]]);route.fulfill(body=render_home(item),content_type="text/html");return
            if u.path=="/favicon.ico":route.fulfill(status=204);return
            if u.path in ("/su-kien","/khach-moi"):
                markup=event_frame(True).replace('data-page="events"','data-page="directory"' if u.path=="/khach-moi" else 'data-page="events"').replace('<body>','<body><div class="vpt-events">').replace('</body>','</div></body>');route.fulfill(body=markup,content_type="text/html");return
            if u.path=="/com-hoi-nghi":
                markup=frame('<div class="vpt-conference"><button data-tab="conferences">Danh sách</button><p id="vpt-status"></p><main id="vpt-content" data-office="0"></main><dialog id="vpt-dialog"></dialog></div>');route.fulfill(body=markup,content_type="text/html");return
            if u.path=="/xac-nhan-com-hoi-nghi":route.fulfill(body=frame("<main>Đích</main>"),content_type="text/html");return
            method=u.path.rsplit(".",1)[-1];query=parse_qs(u.query)
            if method=="list_events":data=response(records,query)
            elif method=="directory":data=response(people,query)
            elif method=="follower_sync_history":data=[]
            elif method=="conferences":data=response(conferences,query)
            else:unexpected.append((method,"GET"));route.abort();return
            calls.append((method,query));route.fulfill(headers={"content-type":"application/json","date":DATE},body=json.dumps({"message":data},ensure_ascii=False))
        ctx.route("**/*",handle)
        page=ctx.new_page()
        def scripts(*files):
            for name in ("conference.css","vptutq_events.css"):page.add_style_tag(content=(CSS/name).read_text(encoding="utf8"))
            for name in ("vptutq_timeline.js","vptutq_ui.js",*files):page.add_script_tag(content=(JS/name).read_text(encoding="utf8"))
        page.goto(ORIGIN+"/trang-chu")
        home=page.locator(".vpt-home-pager");home.wait_for();assert home.get_by_text("1–20 / 131 bản ghi").count()==1;assert page.get_by_role("button",name="Xem đăng ký").count()==20
        assert "Chọn chức năng để bắt đầu" not in page.locator("body").inner_text();assert "Tối đa 100 lời mời gần đây" not in page.locator("body").inner_text();checks+=1
        home.get_by_role("link",name="Cuối").click();home.get_by_text("121–131 / 131 bản ghi",exact=True).wait_for();assert page.get_by_role("button",name="Xem đăng ký").count()==11;checks+=1
        page.get_by_label("Tìm chức năng").fill("khong co ket qua");assert page.locator("#vpt-home-invitations").is_visible();page.locator("#vpt-invite-search").fill("001");page.locator(".vpt-invite-search button").click();home.get_by_text("1–1 / 1 bản ghi",exact=True).wait_for();assert "invite_page=" not in page.url;checks+=1
        page.goto(ORIGIN+"/su-kien");scripts("vptutq_events_base.js","vptutq_events_admin.js")
        pager=page.locator(".vpt-list-pager");pager.wait_for();assert pager.get_by_text("1–25 / 131 bản ghi").count()==1
        if opts.screenshots:page.screenshot(path=str(opts.screenshots/"R73-event-pager-desktop.png"))
        assert pager.get_by_role("button",name="Đầu",exact=True).is_disabled();assert pager.get_by_role("button",name="Trước",exact=True).is_disabled();checks+=1
        pager.get_by_role("button",name="Cuối",exact=True).click();page.get_by_text("Sự kiện 001",exact=True).wait_for();assert pager.get_by_text("126–131 / 131 bản ghi").count()==1;assert pager.get_by_role("button",name="Sau",exact=True).is_disabled();checks+=1
        number=pager.get_by_role("spinbutton");number.fill("999");number.press("Enter");assert number.input_value()=="6";number.fill("2");number.press("Enter");page.get_by_text("Sự kiện 106",exact=True).wait_for();checks+=1
        pager.get_by_role("combobox").select_option("10");page.get_by_text("Sự kiện 131",exact=True).wait_for();assert pager.get_by_text("1–10 / 131 bản ghi").count()==1;checks+=1
        page.locator('input[name="search"]').fill("001");page.get_by_role("button",name="Tìm kiếm",exact=True).click();page.get_by_text("Sự kiện 001",exact=True).wait_for();assert pager.get_by_text("1–1 / 1 bản ghi").count()==1;assert calls[-1][1]["page"]==["1"];checks+=1
        assert page.locator("#vpt-event-content").evaluate("e=>{e.focus();return getComputedStyle(e).outlineStyle}")=="none"
        page.locator('input[name="search"]').focus();assert page.locator('input[name="search"]').evaluate("e=>getComputedStyle(e).outlineStyle")!="none";checks+=1
        for width,height in ((320,568),(360,640),(768,1024),(1440,900)):
            page.set_viewport_size(dict(width=width,height=height));page.evaluate("VPTUTQEvents.status('Đã cập nhật lựa chọn.')");toast=page.locator(".vpt-toast");toast.wait_for();box=toast.bounding_box();assert box and box['x']>=0 and width-(box['x']+box['width'])<=18 and height-(box['y']+box['height'])<=18,(width,height,box)
            assert page.locator("#vpt-event-status").inner_text()=="";assert toast.locator('[role="status"]').inner_text()=="Đã cập nhật lựa chọn."
            assert toast.evaluate("e=>getComputedStyle(e).animationName")=="none";
            if opts.screenshots and width in (320,1440):page.screenshot(path=str(opts.screenshots/f"R73-toast-{width}.png"))
            toast.get_by_role("button",name="Đóng thông báo").click();assert toast.count()==0;checks+=1
        page.evaluate("document.getElementById('vpt-event-dialog').showModal();VPTUTQEvents.status('Không thể lưu thông tin.',true)")
        toast=page.locator("dialog[open] .vpt-toast");toast.wait_for();assert toast.locator('[role="alert"]').inner_text()=="Không thể lưu thông tin.";toast.get_by_role("button",name="Đóng thông báo").click();assert page.locator("dialog[open]").count()==1;page.evaluate("document.getElementById('vpt-event-dialog').close()");checks+=1
        page.evaluate("VPTUTQEvents.status('Đã sao chép đường dẫn theo dõi.')");page.locator(".vpt-toast").wait_for();page.mouse.move(1,1);page.locator(".vpt-toast").wait_for(state="detached",timeout=6000);checks+=1
        page.goto(ORIGIN+"/khach-moi");scripts("vptutq_events_base.js","vptutq_events_admin.js");pager.wait_for();pager.get_by_role("combobox").select_option("10");pager.get_by_text("1–10 / 131 bản ghi",exact=True).wait_for();pager.get_by_role("button",name="Cuối",exact=True).click();page.get_by_text("Khách 131",exact=True).wait_for();page.locator('input[name="search"]').fill("001");page.get_by_role("button",name="Tìm kiếm",exact=True).click();pager.get_by_text("1–1 / 1 bản ghi",exact=True).wait_for();assert pager.get_by_role("combobox").input_value()=="10";assert [q for m,q in calls if m=="directory"][-1]["page"]==["1"];checks+=1
        page.goto(ORIGIN+"/com-hoi-nghi");scripts("conference.js");pager.wait_for();assert pager.get_by_text("1–20 / 131 bản ghi").count()==1
        pager.get_by_role("button",name="Cuối",exact=True).click();page.get_by_text("Hội nghị 001",exact=True).wait_for();assert pager.get_by_text("121–131 / 131 bản ghi").count()==1;checks+=1
        page.get_by_role("textbox",name="Tìm hội nghị").fill("001");page.get_by_text("1–1 / 1 bản ghi",exact=True).wait_for();assert calls[-1][1]["page"]==["1"];checks+=1
        page.evaluate("VPTUTQUI.flash('Đã tạo bản nháp hội nghị.')");page.goto(ORIGIN+"/xac-nhan-com-hoi-nghi");scripts();page.evaluate("VPTUTQUI.consumeFlash()");assert page.locator(".vpt-toast-message").inner_text()=="Đã tạo bản nháp hội nghị.";page.evaluate("VPTUTQUI.clear();VPTUTQUI.consumeFlash()");assert page.locator(".vpt-toast").count()==0;checks+=1
        assert not unexpected,unexpected;browser.close()
    print(json.dumps(dict(checks=checks,allowed_mock_get=len(calls),unexpected=len(unexpected),actual_live_requests=0,provider=0),ensure_ascii=False))
if __name__=="__main__":main()
