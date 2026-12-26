"""New event scopes reuse the production dashboard's verified Zalo identity."""
import frappe

from food_order_app import dashboard_auth
from food_order_app.conference import access

from . import domain


def deny():
    access.no_store()
    frappe.flags.disable_traceback = True
    frappe.throw("Bạn không có quyền thực hiện thao tác này.", frappe.PermissionError)


def role(user):
    # Do not infer any business role from a Frappe Desk session.
    return access.role(user)


def admin(user):
    return role(user) == "Admin"


def read_user(*, admin_only=False):
    access.no_store()
    principal = dashboard_auth.current()
    if not principal or not access.eligible(principal.user):
        deny()
    if admin_only and not admin(principal.user):
        deny()
    return principal.user


def write_user(csrf, *, admin_only=False):
    access.no_store()
    principal = dashboard_auth.require_post(csrf)
    if not principal or not access.eligible(principal.user):
        deny()
    if admin_only and not admin(principal.user):
        deny()
    return principal.user


def name_of(user):
    # Avoid presentation/demo-specific name helpers on production event pages.
    return user.get("real_name") or user.get("full_name") or "Người dùng"
