"""Explicit object grants administered through the independently authenticated Desk.

Public Zalo role holders never self-grant, and an object grant cannot upgrade
a non-admin/non-kitchen account into a role. Grant rows remain for audit.
"""
import frappe

from .domain import digest
from food_order_app.conference import access


def validate_grant(doc, *, target_field, required_role):
    if "System Manager" not in frappe.get_roles(frappe.session.user):
        frappe.throw("Chỉ quản trị hệ thống được phân quyền.", frappe.PermissionError)
    old = doc.get_doc_before_save()
    target = doc.get(target_field)
    if old and (old.get(target_field) != target or old.zalo_user != doc.zalo_user):
        frappe.throw("Không thay đổi đối tượng phân quyền. Tắt quyền cũ và cấp quyền mới.")
    if doc.enabled:
        profile = access.profile(doc.zalo_user)
        if access.role(profile) != required_role:
            frappe.throw("Tài khoản không có vai trò nghiệp vụ phù hợp.")
    doc.grant_key = digest(["event-object-grant-v1", doc.doctype, target, doc.zalo_user])
    doc.changed_by = frappe.session.user
