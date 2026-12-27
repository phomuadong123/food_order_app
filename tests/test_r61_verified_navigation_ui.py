"""Render the exact product Vote template; no native DB or browser claim."""
from html.parser import HTMLParser
from pathlib import Path
from types import SimpleNamespace
import unittest

try:
    from jinja2 import ChoiceLoader,DictLoader,Environment,FileSystemLoader
except ImportError:
    Environment=None

APP=Path(__file__).resolve().parents[1]/"food_order_app"
BASE='<!doctype html><html><head><title>{{ title }}</title></head><body>{% block navbar %}{% endblock %}{% block page_content %}{% endblock %}{% block footer %}{% endblock %}</body></html>'
BRAND=dict(unit="Văn phòng Tỉnh ủy Tuyên Quang",logo="",title="Bếp ăn",short="Bếp ăn",copyright_lines=[])
FIELDS=dict(session='SESSION-EXAMPLE',zalo_id='930000000000000180',
            vote_csrf='test-vote-csrf',csrf_token='test-framework-csrf',dashboard_csrf='')
CONTEXT=dict(payment_handoff_session=FIELDS['session'],payment_handoff_zalo_id=FIELDS['zalo_id'],
             payment_handoff_vote_csrf=FIELDS['vote_csrf'],payment_handoff_csrf=FIELDS['csrf_token'],
             payment_handoff_dashboard_csrf=FIELDS['dashboard_csrf'])

class Page(HTMLParser):
    def __init__(self,html):
        super().__init__(convert_charrefs=True)
        self.form=None; self.inside=False; self.referrer=[]; self.text=[]; self.script=False
        self.feed(html)
    def handle_starttag(self,tag,attributes):
        a=dict(attributes)
        if tag=='meta' and a.get('name')=='referrer':self.referrer.append(a.get('content'))
        if tag=='form' and a.get('id')=='vote-payment-handoff':
            assert self.form is None
            self.form=(a,{})
            self.inside=True
        if tag=='input' and self.inside:
            assert a.get('type')=='hidden' and a['name'] not in self.form[1]
            self.form[1][a['name']]=a['value']
        if tag=='script': self.script=True
    def handle_endtag(self,tag):
        if tag=='form': self.inside=False
        if tag=='script': self.script=False
    def handle_data(self,d):
        if not self.script:self.text.append(d)

@unittest.skipIf(Environment is None,'Jinja not installed')
class VerifiedVoteNavigationUI(unittest.TestCase):
    def render(self,verified=True,handoff=True,presentation=False):
        env=Environment(loader=ChoiceLoader([DictLoader({'templates/web.html':BASE}),FileSystemLoader(str(APP))]),autoescape=True)
        html=env.get_template('www/vote.html').render(vptutq_brand=lambda:SimpleNamespace(**BRAND),
            frappe=SimpleNamespace(utils=SimpleNamespace(generate_hash=lambda n:'stub')),
            verified_web=verified,native_payment_handoff=handoff,presentation=presentation,
            lunch_extensions_enabled=True,**CONTEXT)
        return html,Page(html)

    def test_verified_native_form_and_document_policy(self):
        html,page=self.render()
        self.assertEqual(page.referrer,['same-origin'])
        attrs,fields=page.form
        self.assertEqual(attrs['method'],'post')
        self.assertEqual(attrs['action'],'/api/method/food_order_app.api.payment_from_vote')
        self.assertTrue('hidden' in attrs and 'target' not in attrs)
        self.assertEqual(fields,FIELDS)
        self.assertNotIn(FIELDS['zalo_id'],''.join(page.text))
        self.assertIn('form.requestSubmit()',html)
        self.assertIn('form.dataset.submitting === "1"',html)
        self.assertNotIn('/api/method/food_order_app.api.payment_request',html)

    def test_no_form_no_native_provider_fallback_for_strict_ineligible(self):
        html,page=self.render(handoff=False)
        self.assertEqual(page.referrer,['no-referrer'])
        self.assertIsNone(page.form)
        self.assertIn('if (!form)',html)
        self.assertNotIn('/api/method/food_order_app.api.payment_request',html)

    def test_legacy_and_presentation_never_get_native_form(self):
        legacy,page=self.render(verified=False)
        self.assertIsNone(page.form)
        self.assertEqual(page.referrer,['no-referrer'])
        self.assertIn('else if (hasVoteIdentity) window.location.href = `/payment?zalo_id=${zalo_id}`',legacy)
        qa,page=self.render(presentation=True)
        self.assertIsNone(page.form)
        self.assertEqual(page.referrer,['no-referrer'])
        self.assertIn('window.location.href = "/nap-tien-trai-nghiem"',qa)

if __name__=='__main__':unittest.main()
