import frappe

from food_order_app.branding import brand
from food_order_app.conference.api import _kitchen, _office


def get_context(context):
    context.no_cache = 1
    context.brand = brand()
    context.title = "Quản lý cơm hội nghị"
    context.office = _office()
    context.kitchen = _kitchen()
    context.guest = frappe.session.user == "Guest"
    context.csrf_token = frappe.sessions.get_csrf_token()
