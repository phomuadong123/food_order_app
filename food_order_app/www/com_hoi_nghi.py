import frappe

from food_order_app.branding import brand
from food_order_app.conference import access
from urllib.parse import urlencode


def get_context(context):
    presentation = bool(getattr(frappe.flags, "vptutq_presentation", None))
    if presentation:
        from food_order_app.demo_access import canonicalize_page

        canonicalize_page()
    context.no_cache = 1
    context.brand = brand()
    context.title = "Quản lý cơm hội nghị"
    access.no_store()
    user = access.principal()
    permissions = access.capabilities(user)
    context.office = permissions["office"]
    context.full_agency_tools = context.office and not presentation
    context.kitchen = permissions["kitchen"]
    context.person = access.greeting_name_of(user) if user else None
    context.show_conference_person = True
    context.technical = permissions["office"] and not user
    context.auth_url = access.auth_path(view=frappe.form_dict.get("view"))
    from food_order_app.conference.demo import DEMO_ACCOUNTS, conference_demo_request

    context.local_demo = conference_demo_request()
    if not user and not context.local_demo and not presentation:
        request=getattr(frappe.local,"request",None)
        view=frappe.form_dict.get("view")
        if access.public_entry_origin(request) and request.path==access.MANAGE_PATH:
            if not access.valid_conference_entry(request,view=view):
                frappe.throw("Đường dẫn hội nghị không hợp lệ.",frappe.PermissionError)
            frappe.flags.redirect_location=context.auth_url
            raise frappe.Redirect(302)
    if context.local_demo and frappe.session.user in DEMO_ACCOUNTS.values():
        args = urlencode({"page": frappe.form_dict.get("view") or "conferences"})
        context.auth_url = "/api/method/food_order_app.conference.demo.open_conference?" + args
        context.qa_signed_in = True
    context.csrf_token = frappe.sessions.get_csrf_token()
    request=getattr(getattr(frappe,"local",None),"request",None)
    if user and not presentation and request and getattr(request,"cookies",None) and request.cookies.get("lunch_dashboard_token"):
        from food_order_app import personal_profile
        personal_profile.header_context(context,matching=user)
