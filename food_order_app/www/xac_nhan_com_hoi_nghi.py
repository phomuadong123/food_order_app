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
    if not context.local_demo and not getattr(frappe.flags,"vptutq_presentation",None):
        request=getattr(frappe.local,"request",None)
        if context.conference and not access.principal() and access.public_entry_origin(request) and request.path==access.VOTE_PATH:
            if not access.valid_conference_entry(request,context.conference):
                frappe.throw("Đường dẫn hội nghị không hợp lệ.",frappe.PermissionError)
            frappe.flags.redirect_location=context.auth_url
            raise frappe.Redirect(302)
    if context.local_demo and frappe.session.user in DEMO_ACCOUNTS.values():
        args = urlencode({"conference": context.conference or ""})
        context.auth_url = "/api/method/food_order_app.conference.demo.open_conference?" + args
        context.qa_signed_in = True
    request=getattr(getattr(frappe,"local",None),"request",None)
    if not context.local_demo and not getattr(frappe.flags,"vptutq_presentation",None) and request and getattr(request,"cookies",None) and request.cookies.get("lunch_dashboard_token"):
        user=access.principal()
        if user:
            from food_order_app import personal_profile
            personal_profile.header_context(context,matching=user)
