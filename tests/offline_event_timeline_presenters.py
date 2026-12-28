"""Offline browser integration of actual event/conference presenter JS on synthetic API JSON."""
import json
from pathlib import Path
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright

APP=Path(__file__).resolve().parents[1]/"food_order_app"
JS=APP/"public/js"
ORIGIN="https://timeline.example.test"
DATE="Mon, 28 Dec 2026 00:00:00 GMT"
base={"id":"synthetic-event","title":"Sự kiện kiểm tra","event_code":"SK-AAAAAAAAAAAAAAAA",
      "event_type":"Hội nghị","organizer":"Đơn vị mẫu","starts_on":"2026-12-28 19:00:00",
      "ends_on":"2026-12-28 20:00:00","creation":"2026-12-27 08:00:00","state":"Upcoming",
      "effective_response_deadline":"2026-12-28 18:00:00","can_edit_full":False,"can_edit_basic":False}
meal={"id":"synthetic-meal","title":"Bữa cơm kiểm tra","conference_id":"synthetic-conf","meal_period":"Trưa",
      "meal_starts_on":"2026-12-28 21:00:00","meal_ends_on":"2026-12-28 22:00:00",
      "deadline":"2026-12-28 18:00:00","venue_category":"Kitchen","venue":"Bếp","invited_count":1,
      "state":"Đã chốt","ended":False,"can_manage":False,"can_service":False,"can_edit_basic":False}
conference={"name":"synthetic-conf","conference_name":"Hội nghị kiểm tra","starts_on":"2026-12-28 19:00:00","ends_on":"2026-12-28 20:00:00",
            "deadline":"2026-12-28 18:00:00","status":"Đã chốt","invited":1,"replied":1,"meal_count":1,
            "vote_url":"/xac-nhan-com-hoi-nghi?conference=synthetic-conf","tracking_url":"/xac-nhan-com-hoi-nghi?conference=synthetic-conf"}
def user_conf():
    return {**conference,"person":"Khách kiểm tra","invited":True,"kitchen":False,"office":False,"editable":False,
            "meals":[{"name":"m1","meal_date":"2026-12-28","meal_period":"Tối","venue":"Bếp"}],
            "answers":{"m1":"yes"},"history":[],"venue":"Hội trường"}

def frame(html):
    return '<!doctype html><html lang="vi"><meta charset="utf-8"><meta name="vpt-csrf" content="synthetic-frappe"><body>'+html+'</body></html>'

def event_frame(admin=False):
    return frame('<main id="vpt-event-app" data-page="events" data-admin="'+str(int(admin))+'" data-kitchen="0" '
                 'data-dashboard-csrf="synthetic" data-frappe-csrf="synthetic-frappe"><p id="vpt-event-status"></p>'
                 '<section id="vpt-event-content" tabindex="-1"></section><dialog id="vpt-event-dialog"></dialog></main>')

def main():
    calls=[]
    with sync_playwright() as p:
        browser=p.chromium.launch(headless=True,chromium_sandbox=True)
        ctx=browser.new_context(offline=True)
        ctx.add_cookies([{"name":"lunch_dashboard_csrf","value":"synthetic","url":ORIGIN}])
        page=ctx.new_page()
        def handler(route):
            u=urlsplit(route.request.url)
            if u.netloc!=urlsplit(ORIGIN).netloc:route.abort();return
            if u.path=="/su-kien":route.fulfill(status=200,content_type="text/html",body=event_frame("admin=1" in u.query));return
            if u.path=="/com-hoi-nghi":
                route.fulfill(status=200,content_type="text/html",body=frame('<button data-tab="conferences">Danh sách</button><p id="vpt-status"></p><main id="vpt-content" data-office="0"></main><dialog id="vpt-dialog"></dialog>'));return
            if u.path=="/xac-nhan-com-hoi-nghi":
                route.fulfill(status=200,content_type="text/html",body=frame('<span id="vpt-person"></span><p id="vpt-status"></p><div id="vpt-guest" data-conference="synthetic-conf" data-demo="0"></div><div id="vpt-registration"></div><nav id="vpt-guest-tabs"></nav><main id="vpt-content"></main><dialog id="vpt-dialog"></dialog>'));return
            if u.path=="/trang-chu":
                route.fulfill(status=200,content_type="text/html",body=frame('<section data-vpt-timeline-clock="2026-12-28 07:00:00"><span data-vpt-timeline-slot data-start="2026-12-28 19:00:00" data-end="2026-12-28 20:00:00" data-registration="Đã chốt" data-label="Lịch hội nghị"></span><span class="vpt-home-tag">Đã chốt</span></section>'));return
            calls.append((route.request.method,u.path))
            if route.request.method!="GET":route.abort();return
            name=u.path.rsplit(".",1)[-1]
            if name=="list_events":data={"items":[base],"page":1,"has_next":False}
            elif name=="event_detail":data={**base,"invitation":{"response_state":"Pending"},"can_respond":False}
            elif name=="event_meals":data={"items":[meal],"page":1,"has_next":False}
            elif name=="conferences":data={"items":[conference],"page":1,"page_size":20,"total_records":1,"total_pages":1,"has_next":False}
            elif name=="vote":data=user_conf()
            else:route.abort();return
            route.fulfill(status=200,headers={"content-type":"application/json","date":DATE},body=json.dumps({"message":data},ensure_ascii=False))
        ctx.route("**/*",handler)
        def scripts(*files):
            for f in ("vptutq_timeline.js","vptutq_ui.js",*files):page.add_script_tag(content=(JS/f).read_text(encoding="utf8"))
        def timeline(label="Sắp diễn ra",index=0):
            loc=page.locator(".vpt-timeline").nth(index)
            loc.wait_for()
            assert loc.locator(".vpt-timeline-state").inner_text()==label,(loc.inner_text(),calls)
            assert "giây" in loc.locator(".vpt-timeline-countdown").inner_text()
        for admin in (False,True):
            page.goto(ORIGIN+"/su-kien?admin="+str(int(admin)))
            scripts("vptutq_events_base.js","vptutq_events_meals.js","vptutq_events_admin.js")
            timeline()
            page.get_by_role("button",name="Xem chi tiết").click()
            page.get_by_role("heading",name=base["title"],exact=True).wait_for()
            timeline()
            if admin:page.get_by_role("tab",name="Cơm hội nghị").click()
            page.get_by_text(meal["title"],exact=True).wait_for()
            assert page.locator(".vpt-timeline").count()==2
            timeline(index=1)
            assert "Đã chốt" in page.locator(".vpt-schedule-status").inner_text()
        page.goto(ORIGIN+"/com-hoi-nghi");scripts("conference.js");timeline()
        assert "Đã chốt" in page.locator(".vpt-schedule-status").inner_text()
        page.goto(ORIGIN+"/xac-nhan-com-hoi-nghi?conference=synthetic-conf");scripts("conference.js");timeline()
        page.get_by_text("Đã đăng ký 1/1 bữa",exact=True).wait_for()
        assert "Đã chốt" in page.locator(".vpt-schedule-status").inner_text()
        page.goto(ORIGIN+"/trang-chu");scripts();timeline()
        assert page.locator(".vpt-home-tag").inner_text()=="Đã chốt"
        assert calls and all(method=="GET" for method,_ in calls)
        ctx.close();browser.close()
    print("PASS offline actual presenters: Admin + guest event list/detail/linked meals, native conference list/guest detail/registration, dashboard clock slot; no POST or network")

if __name__=="__main__":main()
