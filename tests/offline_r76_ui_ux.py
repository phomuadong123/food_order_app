"""Exact R76 UI in offline Chromium with only synthetic, intercepted same-origin requests.
No live web site, OAuth, users, Docker, provider, financial or other network action.
Run from the isolated source checkout; optionally pass immutable R75 wheel for RED.
"""
import argparse,json,zipfile
from pathlib import Path
from urllib.parse import parse_qs,urlsplit
from jinja2 import ChoiceLoader,DictLoader,Environment,FileSystemLoader,select_autoescape
from playwright.sync_api import sync_playwright
APP=Path(__file__).resolve().parents[1]/"food_order_app"
ORIGIN="https://r76-ui-fixture.invalid"
DATE="Tue, 29 Dec 2026 06:30:00 GMT"
# Match Frappe's basic page wrappers without importing any native runtime.
BASE='<!doctype html><html lang="vi"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><style>*,*::before,*::after{box-sizing:border-box}body{margin:0;font:16px system-ui,sans-serif}button,input,select{font:inherit}button{cursor:pointer}a{text-decoration:none}[hidden]{display:none!important}</style></head><body>{% block navbar %}{% endblock %}{% block content %}{% endblock %}{% block footer %}{% endblock %}</body></html>'
env=Environment(loader=ChoiceLoader([DictLoader({"templates/web.html":BASE}),FileSystemLoader(str(APP))]),autoescape=select_autoescape(["html"]))
brand=dict(unit="Văn phòng Tỉnh uỷ tỉnh Tuyên Quang",title="Hệ thống quản lý hội nghị",logo="",copyright_lines=["Bản quyền thuộc Văn phòng Tỉnh uỷ tỉnh Tuyên Quang","Cung cấp bởi VNPT Tuyên Quang"])
context=dict(brand=brand,person="Khách kiểm thử",show_conference_person=True,profile_available=True,
             profile_role_label="Quản trị",profile_dashboard_csrf="mock-dashboard",profile_frappe_csrf="mock-native",
             native_handoff_document=True,event_admin=True,event_kitchen=False,event_dashboard_csrf="mock-dashboard",event_frappe_csrf="mock-native")
def person(i,name=None,zalo=None):
    return dict(id=f"fixture-person-{i}",real_name=name or "",zalo_name=zalo or "",display_name=name or ("Tên Zalo: "+zalo if zalo else "Chưa có họ tên"),
                name_source="real" if name else "zalo" if zalo else "unknown",full_name="Legacy raw name",available=True,pending_link=False,
                position="",organization="",department="")
people=[person(1,"Khách Họ Tên A","Nickname A"),person(2,None,"Nickname B"),person(3),*[person(i,f"Khách {i:02}") for i in range(4,12)]]
largePeople=[person(i,f"Khách lớn {i:04}") for i in range(1,1002)]
groups=[dict(id="fixture-group-a",title="Nhóm thứ nhất",visibility="Private",member_count=1,owner_name="Người quản trị A",can_edit=True,own=True),
        dict(id="fixture-group-b",title="Nhóm thứ hai",visibility="Shared",member_count=2,owner_name="Người quản trị B",can_edit=False,own=False)]
members={groups[0]["id"]:[people[0]],groups[1]["id"]:[people[1],people[2]]}
profile=dict(real_name="",zalo_name="Nickname hồ sơ",display_name="Tên Zalo: Nickname hồ sơ",name_source="zalo",
             position="",department="",organization="",phone="",email="",ethnicity="",gender="",date_of_birth="")
def page_result(rows,q):
    size=int(q.get("page_size",[25])[0]);page=int(q.get("page",[1])[0]);search=q.get("search",[""])[0].casefold()
    if search:
        rows=[r for r in rows if search in " ".join(str(r.get(k,"")) for k in ("display_name","zalo_name","title")).casefold()]
    last=max(1,(len(rows)+size-1)//size);page=min(last,max(page,1))
    return dict(items=rows[(page-1)*size:page*size],page=page,page_size=size,total_records=len(rows),total_pages=last,has_next=page<last)
def main():
    parser=argparse.ArgumentParser();parser.add_argument("--baseline-wheel",type=Path);parser.add_argument("--screenshots",type=Path);args=parser.parse_args()
    if args.screenshots:args.screenshots.mkdir(exist_ok=True)
    calls=[];unexpected=[];errors=[];metrics=[];checks=0;state={"large":False}
    old=None
    if args.baseline_wheel:
        with zipfile.ZipFile(args.baseline_wheel) as z:
            old=(z.read("food_order_app/public/css/conference.css").decode("utf8"),z.read("food_order_app/public/js/vptutq_ui.js").decode("utf8"))
    with sync_playwright() as p:
        browser=p.chromium.launch(headless=True,chromium_sandbox=True)
        ctx=browser.new_context(offline=True,reduced_motion="reduce",viewport=dict(width=1440,height=900))
        ctx.add_cookies([dict(name="lunch_dashboard_csrf",value="mock-dashboard",url=ORIGIN)])
        def handle(route):
            u=urlsplit(route.request.url);method=route.request.method;q=parse_qs(u.query);key=u.path.rsplit(".",1)[-1]
            if u.netloc!=urlsplit(ORIGIN).netloc:unexpected.append((u.path,method));route.abort();return
            if u.path=="/favicon.ico":route.fulfill(status=204);return
            if u.path.startswith("/assets/food_order_app/") and method=="GET":
                path=APP/"public"/u.path.removeprefix("/assets/food_order_app/")
                if path.suffix in (".css",".js") and path.is_file():
                    route.fulfill(body=path.read_text(encoding="utf8"),content_type="text/css" if path.suffix==".css" else "application/javascript");return
            if u.path in ("/khach-moi","/nhom-khach-moi","/su-kien","/thong-tin-ca-nhan","/guest-fixture") and method=="GET":
                names={"/khach-moi":("khach-moi.html","directory"),"/nhom-khach-moi":("nhom-khach-moi.html","groups"),"/su-kien":("su-kien.html","events"),"/thong-tin-ca-nhan":("thong-tin-ca-nhan.html","profile"),"/guest-fixture":("thong-tin-ca-nhan.html","profile")}
                name,page_key=names[u.path];model=dict(context,page_key=page_key)
                state["large"]=u.path=="/khach-moi" and q.get("fixture-large",[""])[0]=="1"
                if u.path=="/guest-fixture":model.update(profile_available=False,show_conference_person=False,person="")
                route.fulfill(body=env.get_template("www/"+name).render(**model),content_type="text/html");return
            if u.path=="/pager-baseline" and old and method=="GET":
                css,js=old
                html='<!doctype html><style>*{box-sizing:border-box}'+css+'</style><main class="vpt-main" id="fixture" style="width:100%;max-width:1250px;margin:auto"></main><script>'+js+'</script><script>document.getElementById("fixture").append(VPTUTQUI.pager({page:1,page_size:10,total_records:11,total_pages:2},()=>{},()=>{}));</script>'
                route.fulfill(body=html,content_type="text/html");return
            if method=="GET" and key=="directory":data=page_result(largePeople if state["large"] else people,q)
            elif method=="GET" and key=="follower_sync_history":
                data=[dict(requested_at="2026-12-29 13:18:00",trigger="Business",actor_name="Người quản trị A",actor_name_source="real",status="Completed",seen_count=11,added_count=3,pending_count=0),
                      dict(requested_at="2026-12-29 02:00:00",trigger="Nightly",actor_name="Tự động",actor_name_source="automatic",status="Completed",seen_count=8,added_count=0,pending_count=0)]
            elif method=="GET" and key=="groups":data=page_result(groups,q)
            elif method=="GET" and key=="group_members":data=page_result(members.get(q.get("group_id",[""])[0],[]),q)
            elif method=="GET" and key=="list_events":data=page_result([],q)
            elif method=="GET" and key=="profile":data=profile
            elif method=="POST" and key in ("save_guest_profile","save_profile","selection_people"):
                body=parse_qs(route.request.post_data,keep_blank_values=True);assert set(body)=={"payload","csrf_token","dashboard_csrf"}
                assert body["dashboard_csrf"]==["mock-dashboard"] and body["csrf_token"]==["mock-native"]
                payload=json.loads(body["payload"][0]);calls.append((key,payload))
                if key=="save_guest_profile":
                    assert set(payload)=={"guest_id","real_name","position","organization","department"}
                    target=next(v for v in people if v["id"]==payload["guest_id"]);target.update(real_name=payload["real_name"],display_name=payload["real_name"],name_source="real");data={}
                elif key=="save_profile":
                    assert set(payload)<={"real_name","position","department","organization","phone","email","ethnicity","gender","date_of_birth"}
                    profile.update(payload);profile.update(display_name=profile["real_name"] or "Tên Zalo: "+profile["zalo_name"],name_source="real" if profile["real_name"] else "zalo");data=profile
                else:data={"items":[v for v in people if v["id"] in payload["guest_ids"]],"unavailable_ids":[]}
                route.fulfill(headers={"content-type":"application/json","date":DATE},body=json.dumps({"message":data},ensure_ascii=False));return
            else:unexpected.append((u.path,method));route.abort();return
            calls.append((key,q));route.fulfill(headers={"content-type":"application/json","date":DATE},body=json.dumps({"message":data},ensure_ascii=False))
        ctx.route("**/*",handle)
        page=ctx.new_page();page.on("pageerror",lambda err:errors.append(str(err)))
        if old:
            page.goto(ORIGIN+"/pager-baseline")
            baseline=page.locator(".vpt-list-page-number input").evaluate("e=>({width:e.getBoundingClientRect().width,label:e.parentElement.getBoundingClientRect().height,input:e.getBoundingClientRect().height})")
            assert baseline["width"]>80 or baseline["label"]>baseline["input"]+5,baseline
            metrics.append(dict(baseline=baseline));checks+=1
        page.goto(ORIGIN+"/khach-moi");pager=page.locator(".vpt-list-pager");pager.wait_for()
        table=page.get_by_role("region",name="Khách mời OA")
        assert table.get_by_text("Khách Họ Tên A",exact=True).count()==1
        assert table.get_by_text("Tên Zalo: Nickname B",exact=True).count()==1
        assert table.get_by_text("Chưa có họ tên",exact=True).count()==1
        assert "Nickname A" not in table.inner_text() and "Legacy raw name" not in table.inner_text()
        history=page.get_by_role("region",name="Lịch sử đồng bộ");history.wait_for()
        assert history.get_by_text("Người quản trị A",exact=True).count()==1 and history.get_by_text("Lịch tự động",exact=True).count()==1
        assert "Frappe" not in page.locator("body").inner_text()
        assert table.bounding_box()["y"]<history.bounding_box()["y"]
        assert "Thông tin nghiệp vụ của tài khoản đã ghi nhận từ Zalo OA." not in page.locator("body").inner_text();checks+=1
        pager.get_by_role("combobox").select_option("10");pager.get_by_text("1–10 / 11 bản ghi",exact=True).wait_for()
        for width in (1440,768,375,360,320):
            page.set_viewport_size(dict(width=width,height=850))
            m=pager.locator(".vpt-list-page-number input").evaluate("""e=>({width:e.getBoundingClientRect().width,label:e.parentElement.getBoundingClientRect().height,input:e.getBoundingClientRect().height,display:getComputedStyle(e.parentElement).display,horizontal:document.documentElement.scrollWidth-innerWidth})""")
            assert m["width"]<=78 and m["width"]>=40 and m["label"]<=m["input"]+4 and m["display"] in ("flex","inline-flex") and m["horizontal"]<=1,(width,m)
            metrics.append(dict(viewport_width=width,**m));checks+=1
        page.set_viewport_size(dict(width=1440,height=900))
        number=pager.get_by_role("spinbutton");number.fill("999");number.press("Enter");assert number.input_value()=="1"
        number.fill("2");number.press("Enter");pager.get_by_text("11–11 / 11 bản ghi",exact=True).wait_for();assert pager.get_by_role("button",name="Cuối").is_disabled()
        pager.get_by_role("button",name="Đầu").click();pager.get_by_text("1–10 / 11 bản ghi",exact=True).wait_for();checks+=1
        table.get_by_role("row").filter(has_text="Tên Zalo: Nickname B").get_by_role("button",name="Cập nhật").click()
        modal=page.get_by_role("dialog");modal.get_by_label("Họ và tên").fill("Khách Họ Tên B")
        assert modal.get_by_label("Tên Zalo").get_attribute("readonly") is not None
        modal.get_by_role("button",name="Lưu thông tin").click();table.get_by_text("Khách Họ Tên B",exact=True).wait_for();checks+=1
        if args.screenshots:page.screenshot(path=str(args.screenshots/"r76-directory-1440.png"))
        page.goto(ORIGIN+"/khach-moi?fixture-large=1");pager.wait_for();pager.get_by_role("combobox").select_option("10")
        pager.get_by_text("1–10 / 1001 bản ghi",exact=True).wait_for()
        page.set_viewport_size(dict(width=320,height=850))
        number=pager.get_by_role("spinbutton");assert number.get_attribute("max")=="101"
        pager.get_by_role("combobox").focus();page.keyboard.press("Tab")
        assert number.evaluate("e=>document.activeElement===e && getComputedStyle(e).outlineStyle!=='none'")
        number.fill("101");number.press("Enter");pager.get_by_text("1001–1001 / 1001 bản ghi",exact=True).wait_for()
        assert number.evaluate("e=>e.getBoundingClientRect().width")<=78
        assert number.evaluate("e=>e.parentElement.getBoundingClientRect().height<=e.getBoundingClientRect().height+4")
        assert page.evaluate("document.documentElement.scrollWidth-innerWidth")<=1
        assert pager.get_by_role("button",name="Sau").is_disabled()
        number.fill("102");number.press("Enter");assert number.input_value()=="101"
        pager.get_by_role("button",name="Trước").click();pager.get_by_text("991–1000 / 1001 bản ghi",exact=True).wait_for()
        pager.get_by_role("button",name="Đầu").click();pager.get_by_text("1–10 / 1001 bản ghi",exact=True).wait_for();checks+=1
        page.set_viewport_size(dict(width=1440,height=900))
        page.goto(ORIGIN+"/nhom-khach-moi")
        page.get_by_role("heading",name="Thành viên · Nhóm thứ nhất").wait_for()
        membersPane=page.locator("#vpt-group-members");membersPane.get_by_text("Khách Họ Tên A",exact=True).wait_for();assert membersPane.get_by_text("Khách Họ Tên A",exact=True).count()==1
        page.get_by_role("row").filter(has_text="Nhóm thứ hai").get_by_role("button",name="Thành viên",exact=True).click()
        membersPane.get_by_text("Chưa có họ tên",exact=True).wait_for();assert membersPane.get_by_text("Khách Họ Tên A",exact=True).count()==0;checks+=1
        page.goto(ORIGIN+"/su-kien?view=create");page.get_by_text("Khách Họ Tên A",exact=True).wait_for()
        assert page.get_by_role("tab",name="Tất cả người quan tâm OA").get_attribute("aria-selected")=="true"
        assert page.get_by_role("button",name="Ẩn danh sách đã chọn").get_attribute("aria-expanded")=="true";checks+=1
        # Account dropdown is native, accessible and closed on Escape/outside click.
        menu=page.locator(".vpt-account-menu");summary=menu.locator("summary");summary.click()
        assert menu.get_by_role("link",name="Thông tin cá nhân").is_visible()
        summary.press("Escape");assert menu.get_attribute("open") is None and summary.evaluate("e=>document.activeElement===e")
        summary.click();page.get_by_role("heading",name="Tạo sự kiện").click();assert menu.get_attribute("open") is None
        assert page.locator(".vpt-brand .vpt-account-role").inner_text()=="Quản trị"
        logout=page.locator(".vpt-account-logout");assert logout.get_attribute("method")=="post" and logout.get_attribute("action").endswith(".logout")
        summary.click();menu.get_by_role("link",name="Thông tin cá nhân").click();page.wait_for_url(ORIGIN+"/thong-tin-ca-nhan");checks+=1
        form=page.locator("#vpt-profile-form");form.wait_for();assert form.locator('[name="real_name"]').input_value()==""
        page.get_by_label("Tên Zalo").is_visible()
        for width in (1440,768,375,360,320):
            page.set_viewport_size(dict(width=width,height=850));summary=page.locator(".vpt-account-menu summary");summary.click()
            panel=page.locator(".vpt-account-panel");box=panel.bounding_box()
            assert box and box["x"]>=0 and box["x"]+box["width"]<=width+1,(width,box)
            assert page.evaluate("document.documentElement.scrollWidth-innerWidth")<=1
            summary.press("Escape");checks+=1
        page.set_viewport_size(dict(width=1440,height=900))
        form.locator('[name="real_name"]').fill("123");form.locator('[name="phone"]').fill("invalid");form.locator('[name="email"]').fill("x@bad");form.locator('[name="date_of_birth"]').fill("1899-01-01")
        form.get_by_role("button",name="Lưu thông tin").click()
        assert page.locator("#vpt-profile-name-error").inner_text() and page.locator("#vpt-profile-phone-error").inner_text() and page.locator("#vpt-profile-email-error").inner_text() and page.locator("#vpt-profile-date-error").inner_text()
        assert not any(k=="save_profile" for k,_ in calls)
        form.locator('[name="real_name"]').fill("Khách Hồ sơ A");form.locator('[name="phone"]').fill("+84 900 123 456");form.locator('[name="email"]').fill("mail@example.test");form.locator('[name="date_of_birth"]').fill("")
        form.get_by_role("button",name="Lưu thông tin").click();page.get_by_text("Đã cập nhật thông tin cá nhân.",exact=True).wait_for()
        assert [v for k,v in calls if k=="save_profile"]==[{"real_name":"Khách Hồ sơ A","phone":"+84 900 123 456","email":"mail@example.test"}];checks+=1
        if args.screenshots:page.screenshot(path=str(args.screenshots/"r76-profile-1440.png"))
        # Guest page contains no account menu/action and no profile fetch.
        n=sum(k=="profile" for k,_ in calls);page.goto(ORIGIN+"/guest-fixture")
        assert not page.locator(".vpt-account-menu").count() and not page.locator(".vpt-account-logout").count()
        assert sum(k=="profile" for k,_ in calls)==n;checks+=1
        page.goto(ORIGIN+"/khach-moi")
        page.locator(".ev-table").first.wait_for()
        page.evaluate("""()=>{const x=window.VPTUTQTimeline.create({state:"Ongoing",prominent:true});document.body.append(x);}""")
        dot=page.locator(".vpt-timeline-dot").last
        assert dot.evaluate("e=>getComputedStyle(e).backgroundColor")=="rgb(220, 38, 38)"
        assert dot.evaluate("e=>getComputedStyle(e,'::after').animationName")=="none"
        page.emulate_media(reduced_motion="no-preference")
        assert dot.evaluate("e=>getComputedStyle(e,'::after').animationName")=="vpt-timeline-ring";checks+=1
        assert page.evaluate("""()=>{const p=window.VPTUTQTimeline.project;return [
            p(100,200,100).phase,p(100,200,200).phase,p(100,200,99).phase,
            p(86400001,90000000,0).phase,p(null,null,0,"bad").phase,
            p(100,200,150,"Ongoing","Bản nháp").phase,p(100,200,150,"Ongoing","Đã huỷ").phase,
            p(100,200,0,"Ended").phase];}""")==["ongoing","ended","soon","planned","unknown","draft","cancelled","ended"];checks+=1
        # Selection remains one set after result filtering; review is already open.
        page.goto(ORIGIN+"/su-kien?view=create");personCheck=page.get_by_label("Khách Họ Tên A",exact=True);personCheck.wait_for()
        personCheck.check();page.get_by_role("heading",name="Danh sách đã chọn · 1 người").wait_for()
        pickerSearch=page.locator('input[name="picker_search"]');pickerSearch.fill("Khách 04");pickerSearch.press("Enter")
        page.get_by_label("Khách 04",exact=True).wait_for()
        page.get_by_role("heading",name="Danh sách đã chọn · 1 người").wait_for()
        assert page.get_by_role("heading",name="Danh sách đã chọn · 1 người").count()==1
        assert page.get_by_role("button",name="Bỏ chọn",exact=True).count()==1;checks+=1
        assert not unexpected,unexpected;assert not errors,errors
        browser.close()
    print(json.dumps(dict(checks=checks,metrics=metrics,mock_calls=len(calls),actual_live_requests=0,provider=0,unexpected=len(unexpected),page_errors=len(errors)),ensure_ascii=False))
if __name__=="__main__":main()
