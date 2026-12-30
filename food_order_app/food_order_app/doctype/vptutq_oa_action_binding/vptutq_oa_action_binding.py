"""Private Government OA workflow; no ordinary Desk/web writes."""
import frappe
from frappe.model.document import Document

class VPTUTQOAActionBinding(Document):
    def validate(self):
        if (getattr(frappe.local,"request",None) is not None
                or not self.is_new() or not self.flags.get("vptutq_government_private")):
            frappe.throw("Bản ghi phản hồi OA chỉ được tạo bởi tiến trình xác minh.",frappe.PermissionError)
