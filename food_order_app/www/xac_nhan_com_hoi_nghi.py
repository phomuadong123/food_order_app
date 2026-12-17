import frappe

from food_order_app.branding import brand
from food_order_app.conference import access
from food_order_app.conference.demo import conference_demo_request


def get_context(context):
    context.no_cache = 1
    access.no_store()
    context.brand = brand()
    context.title = "Vote cơm hội nghị"
    context.csrf_token = frappe.sessions.get_csrf_token()
    context.conference = frappe.form_dict.get("conference")
    context.auth_url = access.auth_path(context.conference)
    context.local_demo = conference_demo_request()
