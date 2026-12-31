"""Source regression for picker row CSS and nested compact pager; no browser/runtime."""
from pathlib import Path
import unittest
ROOT=Path(__file__).resolve().parents[1]/"food_order_app"
class PickerPagerScope(unittest.TestCase):
    def test_row_padding_excludes_nested_pager(self):
        c=(ROOT/"public/css/conference.css").read_text(encoding="utf-8")
        self.assertNotIn(".vpt-picker-list label,",c)
        self.assertNotIn(".vpt-picker-list label + label",c)
        self.assertIn(".vpt-picker-list > div > label, .vpt-picker-list > div > p, .vpt-picker-list > p { padding: 9px 12px; }",c)
        self.assertIn(".vpt-picker-list > div > label + label { border-top:",c)
        self.assertIn('.vpt-main .vpt-list-pager .vpt-list-page-number input[type="number"]',c)
        self.assertIn('width:4.4rem; min-width:0; max-width:100%',c)
        self.assertIn('white-space:nowrap',c)
    def test_actual_picker_rows_and_pager_are_siblings(self):
        j=(ROOT/"public/js/conference.js").read_text(encoding="utf-8")
        self.assertIn('list.replaceChildren(el("div",{},rows.length?rows.map(row=>{',j)
        self.assertIn('return el("label",{},box,',j)
        self.assertIn('list.append(window.VPTUTQUI.pager(result',j)
    def test_picker_navigation_words_do_not_wrap(self):
        c=(ROOT/"public/css/conference.css").read_text(encoding="utf-8")
        self.assertIn('@media(max-width:480px) { .vpt-picker-list > .vpt-list-pager .vpt-list-navigation > :is(button,a) { white-space:nowrap; overflow-wrap:normal; word-break:normal; padding-inline:8px; min-height:44px; } }',c)
        self.assertIn('.vpt-list-navigation { display:flex; flex-wrap:wrap;',c)
        self.assertIn('.vpt-list-navigation :is(button,a) { min-width:56px; text-align:center; }',c)
    def test_shared_cache_version(self):
        for n in ("templates/includes/vptutq_events_shell.html","www/com-hoi-nghi.html","www/xac-nhan-com-hoi-nghi.html","www/thong-tin-ca-nhan.html","www/trai-nghiem.html","www/trang-chu.html"):
            s=(ROOT/n).read_text(encoding="utf-8")
            self.assertEqual(s.count("conference.css?v=9"),1); self.assertNotIn("conference.css?v=7",s)
            self.assertNotIn("conference.css?v=6",s)
if __name__=="__main__":unittest.main()
