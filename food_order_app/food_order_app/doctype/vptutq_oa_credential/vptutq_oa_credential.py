"""The private commissioning path and native worker are the only writers."""
import frappe
from frappe.model.document import Document


class VPTUTQOACredential(Document):
    def validate(self):
        if (getattr(frappe.local, "request", None) is not None
                or "System Manager" not in frappe.get_roles(frappe.session.user)
                or not self.is_new() or not self.flags.get("vptutq_oa_private_install")):
            frappe.throw("Cấu hình OA chỉ được thiết lập qua quy trình quản trị riêng.", frappe.PermissionError)

