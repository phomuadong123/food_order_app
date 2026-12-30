"""Verified private self-profile website page."""
import frappe
from food_order_app.branding import brand
from food_order_app import personal_profile
from food_order_app.conference import access


def get_context(context):
    context.no_cache=1
    access.no_store()
    context.brand=brand()
    context.title="Thông tin cá nhân | "+context.brand["title"]
    request=getattr(frappe.local,"request",None)
    if not request or request.args or not personal_profile.header_context(context):
        frappe.flags.redirect_location="/trang-chu"
        raise frappe.Redirect(303)
    return context
