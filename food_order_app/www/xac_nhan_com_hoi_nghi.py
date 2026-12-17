import frappe

from food_order_app.branding import brand


def get_context(context):
    context.no_cache = 1
    context.brand = brand()
    context.title = "Xác nhận tham gia cơm hội nghị"
    context.csrf_token = frappe.sessions.get_csrf_token()
