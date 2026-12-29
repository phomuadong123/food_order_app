"""Chromium offline exact product Home Jinja/CSS/JS, synthetic role models.
No live site, real session, Zalo provider or database. A mocked native POST
only verifies Home handoff form shape, never grants actual authority.
"""
import argparse,json
from pathlib import Path
from urllib.parse import urlsplit,parse_qs
from playwright.sync_api import sync_playwright
from offline_dashboard_layout import renderer,model,ASSETS

ORIGIN="https://home-r75.example.test"
HOME="/trang-chu"
DEST="/api/method/food_order_app.dashboard.enter"
LOGOUT="/api/method/food_order_app.dashboard.logout"
ROUTES={"conference":"/xac-nhan-com-hoi-nghi?conference=fixture-invite","manage":"/com-hoi-nghi","create":"/com-hoi-nghi?view=create"}
MODELS={
 "Admin":({"manage","create","agency","service","conference"},["events","management","personal","invitations"]),
 "Kitchen":({"manage","service","conference"},["events","management","personal","invitations"]),
 "User":({"conference"},["events","personal","invitations"]),
 "OA":({"conference"},["events","personal","invitations"]),
 "OA-empty":(set(),["events","personal","invitations"]),
 "Unverified":(set(),[]),
 "Anonymous":(set(),[]),
}

def fixture(role):
    if role=="OA-empty":return model("OA",invited=False)
    if role=="Unverified":return {**model("OA",invited=False),"can_invites":False,"notice":"Tài khoản chưa được cấp quyền nghiệp vụ.","role":"Chưa được cấp quyền","person":"","invites":model("OA")["invites"]}
    if role=="Anonymous":return model("Guest")
    return model(role)

def main():
    ap=argparse.ArgumentParser();ap.add_argument("--screenshots",type=Path);opts=ap.parse_args()
    if opts.screenshots:opts.screenshots.mkdir(parents=True,exist_ok=True)
    html=renderer();checks=0;posts=[];unexpected=[]
    with sync_playwright() as p:
        browser=p.chromium.launch(headless=True,chromium_sandbox=True)
        def context(role,width,height,*,reduced=False,mobile=False):
            ctx=browser.new_context(offline=True,viewport=dict(width=width,height=height),reduced_motion="reduce" if reduced else "no-preference",is_mobile=mobile,has_touch=mobile)
            state=fixture(role)
            def handle(route):
                u=urlsplit(route.request.url)
                if u.netloc!=urlsplit(ORIGIN).netloc:unexpected.append("foreign");route.abort();return
                if route.request.method=="POST" and u.path==DEST:
                    args=parse_qs(route.request.post_data or "");target=args.get("target",[None])[0]
                    expected={"target","csrf_token","dashboard_csrf"}|({"conference_id"} if target=="conference" else set())
                    assert target in ROUTES and set(args)==expected and all(len(v)==1 for v in args.values())
                    assert args["csrf_token"]==["synthetic-framework-csrf"] and args["dashboard_csrf"]==["synthetic-dashboard-csrf"]
                    if target=="conference":assert args["conference_id"]==["fixture-invite"]
                    posts.append(target);route.fulfill(status=200,body="<main id='mock-target'>Synthetic POST received</main>",content_type="text/html");return
                if route.request.method!="GET":unexpected.append("method");route.abort();return
                if u.path==HOME:route.fulfill(body=html(state),content_type="text/html");return
                if u.path in ASSETS:
                    file=ASSETS[u.path];route.fulfill(body=file.read_text(encoding="utf8"),content_type="text/css" if file.suffix==".css" else "application/javascript");return
                if u.path=="/favicon.ico":route.fulfill(status=204);return
                if u.path in {urlsplit(x).path for x in ROUTES.values()}:route.fulfill(body="<main id='mock-target'>Destination</main>",content_type="text/html");return
                unexpected.append(u.path);route.abort()
            ctx.route("**/*",handle);page=ctx.new_page();page.goto(ORIGIN+HOME);return ctx,page
        def exact(page,role,groups,targets):
            found=page.locator('section[aria-labelledby^="vpt-home-"]').evaluate_all("xs=>xs.map(x=>x.getAttribute('aria-labelledby').replace('vpt-home-','').replace('-title',''))")
            assert found==groups,(role,found,groups)
            actual=set(page.locator('form[method="post"] button[name="target"]').evaluate_all("xs=>xs.map(x=>x.value)"));assert actual==targets,(role,actual)
            logout=page.locator(f'form[action="{LOGOUT}"]')
            assert logout.count()==int(role!="Anonymous")
            if logout.count():
                assert logout.get_attribute('method')=='post' and logout.get_attribute('target') is None
                assert logout.locator('input').evaluate_all("xs=>xs.map(x=>[x.name,x.value]).sort()") == [["csrf_token","synthetic-framework-csrf"],["dashboard_csrf","synthetic-dashboard-csrf"]]
                button=logout.get_by_role('button',name='Đăng xuất');box=button.bounding_box();assert box and box['height']>=44 and box['width']>=44
            assert not page.locator(f'a[href="{LOGOUT}"]').count()
            assert not page.locator('form input[name="session_id"]').count()
            text=page.locator('body').inner_text()
            for label in ("Suất ăn hằng ngày và ví","Đặt cơm hằng ngày","Nạp tiền và giao dịch","Thống kê suất ăn hằng ngày","Bữa trưa hôm nay"):
                assert label not in text,(role,label)
            if "personal" in groups:
                assert page.locator('section[aria-labelledby="vpt-home-personal-title"]').evaluate("e=>e.nextElementSibling.id")=="vpt-home-invitations"
                assert page.locator('a[href="/su-kien"]').count()==1 and page.locator('a[href="/lich-su-ca-nhan"]').count()==1
            if role not in ("Admin",):assert not page.locator('a[href="/khach-moi"],a[href="/nhom-khach-moi"]').count()
            if role not in ("Admin","Kitchen"):assert not page.locator('a[href="/bao-cao-su-kien"]').count()
            assert page.evaluate("document.documentElement.scrollWidth<=innerWidth+1"),(role,page.viewport_size)
        for role,(targets,groups) in MODELS.items():
            for w,h in ((320,640),(390,844),(768,900),(1024,768),(1440,900)):
                ctx,page=context(role,w,h);exact(page,role,groups,targets)
                if role=="Admin" and opts.screenshots and w in (390,1440):page.screenshot(path=str(opts.screenshots/f"Home-R75-{w}.png"),full_page=True)
                checks+=1;ctx.close()
        ctx,page=context("Admin",1440,900)
        card=page.locator('a.vpt-home-card[href="/su-kien"]')
        def style(locator):return locator.evaluate("e=>{const c=getComputedStyle(e);return {transform:c.transform,shadow:c.boxShadow,bg:c.backgroundColor,outline:c.outlineStyle,dur:c.transitionDuration}}")
        before=style(card);icon=card.locator('.vpt-home-card-icon');icon0=style(icon);card.hover();page.wait_for_timeout(240);after=style(card)
        assert before['shadow']!=after['shadow'] and before['bg']!=after['bg'] and after['transform']!='none' and icon0['bg']!=style(icon)['bg']
        if opts.screenshots:page.screenshot(path=str(opts.screenshots/"Home-R75-hover-desktop.png"))
        button=page.locator('button[name="target"][value="manage"]');b0=style(button);button.hover();page.wait_for_timeout(240);assert style(button)['transform']!='none' and style(button)['shadow']!=b0['shadow']
        invite=page.get_by_role('button',name='Xem đăng ký');i0=style(invite);invite.hover();page.wait_for_timeout(240);assert style(invite)['transform']!='none' and style(invite)['shadow']!=i0['shadow'] and style(invite)['bg']=='rgb(165, 0, 16)';checks+=1
        page.keyboard.press('Tab');card.focus();assert style(card)['outline']!='none';checks+=1
        logout=page.get_by_role('button',name='Đăng xuất');logout.focus();assert style(logout)['outline']!='none';checks+=1
        search=page.get_by_label('Tìm chức năng');search.fill('nạp tiền');assert page.get_by_text('Không tìm thấy chức năng phù hợp.').is_visible();assert not page.locator('.vpt-home-card:visible').count();assert page.locator('#vpt-home-invitations').is_visible();search.fill('');checks+=1
        page.locator('button[name="target"][value="create"]').click();page.locator('#mock-target').wait_for();assert len(ctx.pages)==1 and urlsplit(page.url).path==DEST;checks+=1;ctx.close()
        ctx,page=context('OA',1440,900,reduced=True);card=page.locator('a.vpt-home-card[href="/su-kien"]');before=style(card);card.hover();page.wait_for_timeout(220);after=style(card);assert after['transform']=='none' and after['dur']=='0s' and before['bg']!=after['bg'];checks+=1
        page.get_by_role('button',name='Xem đăng ký').click();page.locator('#mock-target').wait_for();assert len(ctx.pages)==1 and urlsplit(page.url).path==DEST;ctx.close();checks+=1
        ctx,page=context('OA',390,844,mobile=True);exact(page,'OA',MODELS['OA'][1],MODELS['OA'][0]);assert page.evaluate("matchMedia('(hover:hover) and (pointer:fine)').matches")==False;checks+=1;ctx.close()
        browser.close()
    assert posts==['create','conference'] and not unexpected,(posts,unexpected)
    print(json.dumps(dict(checks=checks,viewports=35,synthetic_posts=len(posts),unexpected=len(unexpected),real_site_requests=0,real_provider=0),ensure_ascii=False))

if __name__=='__main__':main()
