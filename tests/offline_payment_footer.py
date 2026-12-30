"""Offline Payment footer layout against the exact installed Frappe 15 shell.

Usage: python -B tests/offline_payment_footer.py --framework-dir DIR
DIR contains read-only cached base.html, web.html, website.bundle.css (pins).
No live page, actual cookies, credentials, external requests, or JS workflow.
"""
import argparse
import hashlib
import json
import re
from base64 import b64encode
from pathlib import Path
from types import SimpleNamespace as NS

from jinja2 import ChoiceLoader, DictLoader, Environment, FileSystemLoader
from playwright.sync_api import sync_playwright

APP=Path(__file__).resolve().parents[1]/"food_order_app"
PINS={
    "base.html":"558c5831574b7f051ca6249b0465e5d9e6e53d41914bc1a694bf81ce95f96b85",
    "web.html":"88ddf4ed0417ad28434f4f434534300982f24e88db67a8d07927052bca61b31f",
    "website.bundle.css":"493200ffb2ab55af792098074ddb8fb15f430c0cc396501eac28d13168708567",
}
COPYRIGHT="Bản quyền thuộc Văn phòng Tỉnh uỷ tỉnh Tuyên Quang"
PROVIDER="Cung cấp bởi VNPT Tuyên Quang"
UNIT="VĂN PHÒNG TỈNH UỶ TỈNH TUYÊN QUANG"
TITLE="HỆ THỐNG QUẢN LÝ HỘI NGHỊ"
LOGO="data:image/svg+xml;base64,"+b64encode(b'<svg xmlns="http://www.w3.org/2000/svg" width="320" height="160"><rect width="320" height="160" fill="#c90013"/></svg>').decode()
VIEWPORTS=((320,568),(375,667),(768,1024),(1024,600),(1440,900),(1847,795),(1847,1600))
CSS_FILES=(("/css/vote.css","www/css/vote.css"),("/css/payment.css","www/css/payment.css"),
           ("/assets/food_order_app/css/vptutq_theme.css","public/css/vptutq_theme.css"))

def read_app(path):return (APP/path).read_text("utf-8-sig")

def env_for(framework):
    static={n:(framework/n).read_bytes() for n in PINS}
    for n,b in static.items():
        assert hashlib.sha256(b).hexdigest()==PINS[n],(n,"framework pin")
    # Actual Frappe base + web wrappers. Inert stubs replace only framework
    # ancillary includes, which don't contain the Payment content wrapper.
    templates={
        "templates/base.html":static["base.html"].decode("utf8"),
        "templates/web.html":static["web.html"].decode("utf8"),
        "templates/includes/meta_block.html":"",
        "templates/includes/head.html":"<style>{{ framework_css | safe }}</style>",
        "templates/includes/breadcrumbs.html":"",
        "public/icons/timeless/icons.svg":'<svg style="display:none" aria-hidden="true"></svg>',
        "public/icons/espresso/icons.svg":'<svg style="display:none" aria-hidden="true"></svg>',
        # Negative layout control: same framework shell and Payment CSS but
        # without either Payment-specific marker.
        "other.html":'''{% extends "templates/web.html" %}{% block navbar %}<header class="vnpt-header-main">Khác</header>{% endblock %}
        {% block page_content %}<p>Trang khác</p>{% endblock %}{% block footer %}<footer class="vnpt-footer-wrapper">Footer</footer>{% endblock %}'''
    }
    env=Environment(loader=ChoiceLoader([DictLoader(templates),FileSystemLoader(str(APP))]),autoescape=True)
    env.globals["framework_css"]=static["website.bundle.css"].decode("utf8")
    env.filters.update(abs_url=lambda href:href,json=lambda value:json.dumps(value,ensure_ascii=True))
    return env

def render(env,variant,logo=""):
    ctx=dict(
        base_template_path="templates/base.html",boot={"lang":"vi","sysdefaults":{}},path="payment",
        pathname="/payment",name="payment",route="payment",dev_server=0,web_include_js=[],
        frappe=NS(session=NS(user="Guest"),socketio_port=9000,utils=NS(generate_hash=lambda n:"offline")),
        include_script=lambda _: "",payment_activation_pending=(variant=="pending"),verified_web=True,
        vptutq_brand=lambda:NS(unit="Văn phòng Tỉnh uỷ tỉnh Tuyên Quang",title="Hệ thống quản lý hội nghị",
                               logo=logo,copyright_lines=[COPYRIGHT,PROVIDER]),
    )
    if variant in ("control","control-base"):
        h=env.get_template("other.html").render(**ctx)
        return h.replace("</head>","<style>"+read_app("www/css/payment.css")+"</style></head>",1) if variant=="control" else h
    h=env.get_template("www/payment.html").render(**ctx)
    for url,path in CSS_FILES:
        pattern=r'<link rel="stylesheet" href="'+re.escape(url)+r'\?v=[^"]+">'
        h,n=re.subn(pattern,lambda _:"<style>"+read_app(path)+"</style>",h)
        assert n==1,(url,n)
    assert 'id="page-payment"' in h and 'class="page-content-wrapper"' in h and 'class="page_content"' in h
    return h

def settle(page,variant,width,height):
    page.set_viewport_size({"width":width,"height":height})
    page.evaluate("window.scrollTo(0,0)")
    if variant=="long":
        # Synthetic history only. No production data or API requests.
        page.locator("#payment-request-list").evaluate("""node=>{
            node.replaceChildren();
            for(let n=0;n<24;n++){
                const row=document.createElement('article');row.style.padding='15px';
                row.style.borderBottom='1px solid #dde2e8';
                const title=document.createElement('p');title.textContent='Yêu cầu nạp tiền '+(n+1);
                const status=document.createElement('span');status.textContent='Chờ xử lý';
                row.append(title,status);node.append(row);
            }
        }""")
    page.wait_for_timeout(20)
    info=page.evaluate("""() => {
       const rect=(e)=>{const r=e.getBoundingClientRect();return {x:r.left,y:r.top,right:r.right,bottom:r.bottom,height:r.height,width:r.width}};
       const footer=document.querySelector('body > footer.vnpt-footer-wrapper');
       const header=document.querySelector('body > .vnpt-header-main');
       const wrapper=document.querySelector('body > div[data-path]');
       const c=document.querySelector('#payment-activation-title')?document.querySelector('#payment-activation-title').closest('.payment-card'):document.querySelector('#payment-private-page');
       const button=document.querySelector('#payment-activation-title')?document.querySelector('a[href="/trang-chu"]'):document.querySelector('#generate-qr-btn');
       const doc=document.documentElement;
       return {footer:rect(footer),header:rect(header),wrapper:rect(wrapper),content:rect(c),button:rect(button),
          documentHeight:doc.scrollHeight,viewportHeight:window.innerHeight,scrollWidth:doc.scrollWidth,viewportWidth:doc.clientWidth,
          bodyDisplay:getComputedStyle(document.body).display,footerPosition:getComputedStyle(footer).position};
    }""")
    case=(variant,width,height)
    assert info["scrollWidth"]<=info["viewportWidth"]+1,(case,"no horizontal overflow",info)
    assert info["footerPosition"]=="static",(case,"footer must flow",info)
    assert info["header"]["y"]>=-1 and info["header"]["height"]>0,(case,"header",info)
    assert info["footer"]["y"]>=info["wrapper"]["bottom"]-1 and info["footer"]["y"]>=info["content"]["bottom"]-1,(case,"no content overlap",info)
    assert info["footer"]["bottom"]>=height-1,(case,"bottom of viewport",info)
    assert abs(info["footer"]["bottom"]-info["documentHeight"])<=2,(case,"last in document",info)
    for label in ("header","footer","button"):
        r=info[label]
        assert r["height"]>0 and r["width"]>0 and r["x"]>=-1 and r["right"]<=info["viewportWidth"]+1,(case,label,"visible/nonoverflow",info)
    assert info["button"]["bottom"]<=info["footer"]["y"]+1,(case,"button not hidden",info)
    if variant=="pending" and width>=375 and height>=667:
        assert abs(info["footer"]["bottom"]-height)<=2,(case,"short pending sticky bottom",info)
    if variant=="long":
        assert info["documentHeight"]>height+250,(case,"long content actually scrolls",info)
    page.locator("body > footer.vnpt-footer-wrapper").scroll_into_view_if_needed()
    assert page.locator("body > footer.vnpt-footer-wrapper").evaluate("e=>e.getBoundingClientRect().bottom<=window.innerHeight+2"),(case,"footer reachable by normal scrolling")
    page.locator("a[href='/trang-chu']" if variant=="pending" else "#generate-qr-btn").scroll_into_view_if_needed()
    assert page.locator("a[href='/trang-chu']" if variant=="pending" else "#generate-qr-btn").is_visible(),(case,"reachable button")
    assert page.locator(".text-line1").inner_text()==UNIT and page.locator(".text-line2").inner_text()==TITLE
    assert page.locator(".copyright").all_inner_texts()==[COPYRIGHT,PROVIDER]
    return info

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("--framework-dir",required=True,type=Path)
    ap.add_argument("--screenshots",type=Path)
    ap.add_argument("--red-only",action="store_true")
    args=ap.parse_args()
    env=env_for(args.framework_dir)
    cases=0; flowed=0; filled=0
    with sync_playwright() as pw:
        browser=pw.chromium.launch(headless=True,chromium_sandbox=True)
        ctx=browser.new_context(offline=True,java_script_enabled=True)
        ctx.route("**/*",lambda route:route.abort())
        page=ctx.new_page()
        if args.red_only:
            page.set_viewport_size({"width":1847,"height":795})
            page.set_content(render(env,"pending"),wait_until="load")
            settle(page,"pending",1847,795)
            raise AssertionError("R71 RED expected but current footer already at bottom")
        for variant in ("pending","active","long"):
            for width,height in VIEWPORTS:
                page.set_viewport_size({"width":width,"height":height})
                page.set_content(render(env,variant,LOGO if width==375 else ""),wait_until="load")
                info=settle(page,variant,width,height)
                cases+=1
                if abs(info["footer"]["bottom"]-height)<=2:filled+=1
                else:flowed+=1
                if args.screenshots and variant=="pending" and (width,height) in ((1847,795),(375,667)):
                    page.evaluate("window.scrollTo(0,0)")
                    page.screenshot(path=str(args.screenshots/("R72_pending_"+str(width)+"x"+str(height)+".png")))
        # Test same page after viewport change (rotation/browser resize).
        page.set_viewport_size({"width":375,"height":667})
        page.set_content(render(env,"pending",LOGO),wait_until="load")
        settle(page,"pending",375,667)
        settle(page,"pending",768,1024)
        cases+=2;filled+=2
        # Extra tall desktop with unchanged active finance controls.
        page.set_viewport_size({"width":1440,"height":1800})
        page.set_content(render(env,"active"),wait_until="load")
        info=settle(page,"active",1440,1800)
        assert abs(info["footer"]["bottom"]-1800)<=2,("short active",info)
        cases+=1;filled+=1
        selector="() => [getComputedStyle(document.body).display,getComputedStyle(document.body).flexDirection,getComputedStyle(document.body).minHeight,getComputedStyle(document.querySelector('body > div[data-path]')).flex,getComputedStyle(document.querySelector('body > footer')).marginBlockStart]"
        page.set_content(render(env,"control-base"),wait_until="load")
        baseline=page.evaluate(selector)
        page.set_content(render(env,"control"),wait_until="load")
        assert page.evaluate(selector)==baseline,"Payment layout scope leaked"
        ctx.close()
        browser.close()
    print(json.dumps(dict(status="R72_OFFLINE_LAYOUT_PASS",viewports=cases,filled_viewport=filled,
                          long_flow=flowed,negative_control=1,actual_framework_shell=True,actual_framework_css=True,
                          outbound_network=0),sort_keys=True))

if __name__=="__main__":
    main()
