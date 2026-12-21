import frappe
from urllib.parse import urlencode

from food_order_app.branding import brand
from food_order_app.conference import access
from food_order_app.conference.demo import DEMO_ACCOUNTS, conference_demo_request


def get_context(context):
    if getattr(frappe.flags, "vptutq_presentation", None):
        from food_order_app.demo_access import canonicalize_page

        canonicalize_page()
    context.no_cache = 1
    access.no_store()
    context.brand = brand()
    context.title = "Đăng ký cơm hội nghị"
    context.show_conference_person = True
    context.csrf_token = frappe.sessions.get_csrf_token()
    context.conference = frappe.form_dict.get("conference")
    context.auth_url = access.auth_path(context.conference)
    context.local_demo = conference_demo_request()
    if context.local_demo and frappe.session.user in DEMO_ACCOUNTS.values():
        args = urlencode({"conference": context.conference or ""})
        context.auth_url = "/api/method/food_order_app.conference.demo.open_conference?" + args
        context.qa_signed_in = True
