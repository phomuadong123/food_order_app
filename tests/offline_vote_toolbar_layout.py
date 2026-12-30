"""Optional offline Chromium geometry check using the actual Vote template and CSS.
No site, account, authorization, mutation or network is exercised. Run with an
installed Playwright/Jinja2 and a separately provisioned headless browser:
    python tests/offline_vote_toolbar_layout.py --browser /path/to/chrome-headless-shell
"""
from argparse import ArgumentParser
from pathlib import Path
from types import SimpleNamespace
import re
from jinja2 import DictLoader, Environment
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
VIEWPORTS = [(320,480), (390,700), (768,900), (1024,768), (1280,900), (1469,900), (1920,1080)]

# A standalone approximation of the containing web framework's grid. The
# Vote card, toolbar, responsive breakpoints, colors and actions are the real
# application template and styles. Keep the test meaningful for both a capped
# desktop container and a fluid parent; actual integrated browser QA is separate.
FRAMEWORK = """
* { box-sizing: border-box; } main.container { margin: 0 auto; width: 100%; padding: 0 15px; }
@media(min-width:576px) {main.container.capped {max-width:540px}}
@media(min-width:768px) {main.container.capped {max-width:720px}}
@media(min-width:992px) {main.container.capped {max-width:960px}}
@media(min-width:1200px) {main.container.capped {max-width:1140px}}
@media(min-width:1400px) {main.container.capped {max-width:1320px}}
"""

def render(app, enabled, container):
    parent = ('<!doctype html><html><head><meta charset="utf-8">'
              '<meta name="viewport" content="width=device-width, initial-scale=1">'
              '<style>'+FRAMEWORK+'</style></head><body>{% block navbar %}{% endblock %}'
              '<main class="container '+container+'">{% block page_content %}{% endblock %}</main>'
              '{% block footer %}{% endblock %}</body></html>')
    env = Environment(loader=DictLoader({"vote.html":(app/"www/vote.html").read_text(encoding="utf-8"),
                                          "templates/web.html":parent}))
    html = env.get_template("vote.html").render(
        vptutq_brand=lambda:{"unit":"Văn phòng Tỉnh uỷ","title":"Hệ thống quản lý hội nghị",
                              "short":"Đặt cơm hằng ngày","logo":"","copyright_lines":[]},
        frappe=SimpleNamespace(utils=SimpleNamespace(generate_hash=lambda _:"fixture")),
        verified_web=True,presentation=True,presentation_name="Người sử dụng",
        lunch_extensions_enabled=enabled,
    )
    css={"/css/vote.css":app/"www/css/vote.css",
         "/assets/food_order_app/css/lunch_extensions_vote.css":app/"public/css/lunch_extensions_vote.css",
         "/assets/food_order_app/css/vptutq_theme.css":app/"public/css/vptutq_theme.css"}
    def embed(match):
        file=css[match.group(1).split("?",1)[0]]
        return "<style>"+file.read_text(encoding="utf-8")+"</style>"
    # Never load external assets or run entry point network JS for geometry.
    html=re.sub(r'<link rel="stylesheet" href="([^"]+)"\s*/?>',embed,html)
    return re.sub(r"<script\b[^>]*>.*?</script>","",html,flags=re.S|re.I)

def measure(page, width, count, enabled, container):
    page.set_content(render(measure.app,enabled,container),wait_until="domcontentloaded")
    # Reproduce only server authorized rendered host variants, not role decisions:
    # same classes/labels produced by renderUserActions in lunch_extensions_vote.js.
    page.evaluate("""count=>{
      document.getElementById('main-wallet-balance').textContent='300.000 VNĐ';
      if (count>0) {
        const host=document.getElementById('lunch-extension-action-host');
        host.hidden=false;
        const actions=document.createElement('div');
        actions.className='lunch-extension-user-actions';
        for(const label of ['Yêu cầu bổ sung','Yêu cầu hủy sau hạn'].slice(0,count)) {
          const b=document.createElement('button'); b.className='lunch-extension-action';
          b.type='button';b.textContent=label;actions.append(b);
        }
        host.append(actions);
      }
    }""",count)
    result=page.evaluate("""()=>{
      const rect=e=>{const r=e.getBoundingClientRect();return {l:r.left,r:r.right,t:r.top,b:r.bottom,w:r.width,h:r.height}};
      const row=document.querySelector('.vote-header-bottom');
      const group=document.querySelector('.vote-header-actions');
      const selectors=['#deposit-btn','#my-history-btn','#cancel-btn','#lunch-extension-action-host button'];
      const buttons=[...document.querySelectorAll(selectors.join(','))].filter(e=>e.getClientRects().length);
      return { row:rect(row), group:rect(group), buttons:buttons.map(e=>({label:e.textContent.trim(),box:rect(e)})),
        scrollWidth:document.documentElement.scrollWidth, innerWidth:innerWidth };
    }""")
    row,group=result["row"],result["group"]
    assert len(result["buttons"])==3+count,(width,count,result)
    assert result["scrollWidth"]<=result["innerWidth"]+1,(width,container,"body overflow",result)
    boxes=[b["box"] for b in result["buttons"]]
    for i,box in enumerate(boxes):
        assert box["l"]>=row["l"]-1 and box["r"]<=row["r"]+1 and box["w"]>0 and box["h"]>=30,(width,container,"clipped",result)
        for other in boxes[:i]:
            assert min(box["r"],other["r"])-max(box["l"],other["l"])<=1 or min(box["b"],other["b"])-max(box["t"],other["t"])<=1,(width,container,"overlap",result)
    # On desktop/tablet right group reaches the row's right edge whether it
    # fits the first line or naturally wraps. Phones keep full-width stack.
    assert abs(group["r"]-row["r"])<=1,(width,container,"right group not aligned",result)
    if width<=768:
        assert abs(group["l"]-row["l"])<=1,(width,container,"mobile stack is not full width",result)
        assert all(abs(b["l"]-row["l"])<=1 and abs(b["r"]-row["r"])<=1 for b in boxes),(width,container,"mobile button not full width",result)
    buttons=page.locator("#deposit-btn,#my-history-btn,#cancel-btn,#lunch-extension-action-host button")
    assert buttons.count()==3+count
    for index in range(buttons.count()):
        button=buttons.nth(index)
        button.scroll_into_view_if_needed()
        assert button.evaluate("""e=>{let r=e.getBoundingClientRect();return e.contains(document.elementFromPoint(r.x+r.width/2,r.y+r.height/2))}"""),(width,container,index,"hit target")
    return round(row["r"]-group["r"],1)

def main():
    parser=ArgumentParser(description=__doc__)
    parser.add_argument("--browser",required=True)
    parser.add_argument("--source",type=Path,default=ROOT)
    parser.add_argument("--width",type=int,choices=[w for w,_ in VIEWPORTS])
    args=parser.parse_args()
    measure.app=args.source/"food_order_app"
    with sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path=args.browser)
        try:
            for width,height in VIEWPORTS:
                if args.width and width!=args.width:
                    continue
                for container in ("capped","fluid"):
                    for enabled,count in [(False,0),(True,0),(True,1),(True,2)]:
                        ctx=browser.new_context(viewport={"width":width,"height":height},service_workers="block",offline=True)
                        try:
                            ctx.route("**/*",lambda route:route.abort())
                            page=ctx.new_page()
                            gap=measure(page,width,count,enabled,container)
                            print(f"PASS {width}x{height} {container} host={enabled} actions={count} right_gap={gap}")
                        finally:
                            ctx.close()
        finally:
            browser.close()

if __name__=="__main__":
    main()
