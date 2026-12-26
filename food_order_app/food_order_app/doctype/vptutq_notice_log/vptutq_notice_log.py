"""Append-only notice lifecycle audit. Technical administrators read only."""
import frappe
from frappe.model.document import Document


class VPTUTQNoticeLog(Document):
    def validate(self):
        if not self.is_new():
            frappe.throw("Nhật ký thông báo chỉ được ghi bổ sung.", frappe.PermissionError)

    def on_trash(self):
        frappe.throw("Không được xóa nhật ký thông báo.", frappe.PermissionError)
