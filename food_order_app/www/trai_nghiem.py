import frappe

from food_order_app.branding import brand
from food_order_app.demo_access import grant


def get_context(context):
    if not grant():
        raise frappe.DoesNotExistError
    context.no_cache = 1
    context.brand = brand()
    context.title = "Trải nghiệm hệ thống bếp ăn"
