from frappe.model.document import Document

import frappe


class LunchAdjustmentUndo(Document):
    def validate(self):
        if not self.is_new() or not self.flags.record_lunch_undo:
            frappe.throw("Bản ghi hoàn tác là dữ liệu chỉ ghi một lần.", frappe.PermissionError)

    def on_trash(self):
        frappe.throw("Không được xóa bản ghi hoàn tác.", frappe.PermissionError)
