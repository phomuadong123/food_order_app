import frappe

from food_order_app.branding import brand
from food_order_app.conference import access


def get_context(context):
    context.no_cache = 1
    context.brand = brand()
    context.title = "Quản lý cơm hội nghị"
    access.no_store()
    user = access.principal()
    permissions = access.capabilities(user)
    context.office = permissions["office"]
    context.kitchen = permissions["kitchen"]
    context.person = access.name_of(user) if user else None
    context.technical = permissions["office"] and not user
    context.auth_url = access.auth_path(view=frappe.form_dict.get("view"))
    from food_order_app.conference.demo import conference_demo_request

    context.local_demo = conference_demo_request()
    context.csrf_token = frappe.sessions.get_csrf_token()
