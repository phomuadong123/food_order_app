import frappe
from frappe.model.document import Document

from food_order_app.lunch_extensions.feature_flags import require_lunch_extensions_enabled


class LunchAdjustmentAuditLog(Document):
    """Append-only operational evidence for extension actions."""

    def validate(self):
        if not self.is_new():
            frappe.throw("Lunch Adjustment Audit Log là dữ liệu chỉ được ghi thêm.")

    def before_insert(self):
        require_lunch_extensions_enabled()

    def on_trash(self):
        frappe.throw("Không được xóa Lunch Adjustment Audit Log.")
