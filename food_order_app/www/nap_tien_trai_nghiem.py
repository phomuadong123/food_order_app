import frappe

from food_order_app.branding import brand


def get_context(context):
    if not frappe.flags.vptutq_presentation:
        raise frappe.DoesNotExistError
    from food_order_app.demo_access import canonicalize_page

    canonicalize_page()
    context.no_cache = 1
    context.brand = brand()
    context.title = "Tài khoản và giao dịch"
