"""Render real VPTUTQ header/footer fragments in cached Chromium, strictly offline.

This checks static layout only, not Frappe routes, sessions, or live site.
No credentials, provider calls, host URLs, external assets, or browser profiles.
Run explicitly: python -B tests/offline_brand_headers.py
"""
from base64 import b64encode
from jinja2 import Environment
from playwright.sync_api import sync_playwright

from test_vptutq_brand_headers import (BRAND_HEADER,COPYRIGHT,PROVIDER,TITLE,UNIT,
    brand,fragment,read,render_header)

THEME="public/css/vptutq_theme.css"
CONFERENCE="public/css/conference.css"
VOTE="www/css/vote.css"
LOGO="data:image/svg+xml;base64,"+b64encode(
    b'<svg xmlns="http://www.w3.org/2000/svg" width="320" height="160"><rect width="320" height="160" fill="#c90013"/></svg>'
).decode()
PERSON="Nguyễn Văn An"
CASES=(
    (BRAND_HEADER,"www/trang-chu.html","vpt-shell vpt-home",(CONFERENCE,THEME,"public/css/vptutq_home.css")),
    (BRAND_HEADER,"www/com-hoi-nghi.html","vpt-shell vpt-conference",(CONFERENCE,THEME)),
    (BRAND_HEADER,"templates/includes/vptutq_events_shell.html","vpt-shell vpt-events",(CONFERENCE,"public/css/vptutq_events.css",THEME)),
    ("www/vote.html","www/vote.html","",(VOTE,"public/css/lunch_extensions_vote.css",THEME)),
    ("www/payment.html","www/payment.html","",(VOTE,"www/css/payment.css",THEME)),
    ("www/lunch_extension_statistics.html","www/lunch_extension_statistics.html","",(VOTE,"public/css/lunch_extension_statistics.css",THEME)),
)
WIDTHS=(320,375,768,1440)


def main():
    total=0
    with sync_playwright() as pw:
        # Keep Chromium's OS sandbox enabled; never alter an existing profile.
        browser=pw.chromium.launch(headless=True,chromium_sandbox=True)
        ctx=browser.new_context(offline=True,java_script_enabled=True)
        ctx.route("**/*",lambda route:route.abort())
        page=ctx.new_page()
        for head,foot,wrapper,css in CASES:
            footer=Environment(autoescape=True).from_string(
                fragment(foot,"footer","vpt-footer|vnpt-footer-wrapper")).render(brand=brand())
            for width in WIDTHS:
                page.set_viewport_size({"width":width,"height":900})
                for logo in ("",LOGO):
                    header=render_header(head,logo=logo)
                    styles="\n".join(read(path) for path in css)
                    page.set_content('<!doctype html><html lang="vi"><meta charset="utf-8">'
                        '<meta name="viewport" content="width=device-width, initial-scale=1">'
                        '<style>*{box-sizing:border-box}body{margin:0}'+styles+'</style><body><div class="'+wrapper+'">'
                        +header+footer+'</div></body></html>',wait_until="load")
                    first=page.locator(".vpt-brand-heading span,.vnpt-text-group .text-line1")
                    second=page.locator(".vpt-brand-heading strong,.vnpt-text-group .text-line2")
                    assert first.inner_text()==UNIT and second.inner_text()==TITLE, (foot,width,"heading")
                    assert page.locator(".copyright").all_inner_texts()==[COPYRIGHT,PROVIDER], (foot,width,"footer")
                    result=page.evaluate("""() => ({
                      width:document.documentElement.clientWidth, scroll:document.documentElement.scrollWidth,
                      elements:[...document.querySelectorAll('.vpt-brand-heading,.vnpt-text-group,.copyright')].map(e=>{
                        const r=e.getBoundingClientRect();return [r.left,r.right,r.height,e.scrollWidth,e.clientWidth]
                      })
                    })""")
                    assert result["scroll"]<=result["width"]+1,(foot,width,"page-overflow",result)
                    for left,right,height,scroll,client in result["elements"]:
                        assert height>0 and left>=-1 and right<=width+1 and scroll<=client+1,(foot,width,"element-overflow",result)
                    total+=1
        ctx.close()
        browser.close()
    print("PASS offline VPTUTQ headers/footers: "+str(total)+" viewports x logo variants; zero outbound network")


if __name__=="__main__":
    main()
