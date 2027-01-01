"""Native Conference Event; ordinary active Claim/Result append-only."""
import frappe
from frappe.model.document import Document
_ACTIVE_AUDIT=("OA ghi nhận lượt gửi","OA ghi nhận kết quả gửi")
def _deny():
    frappe.throw("Bản ghi lượt gửi và kết quả OA không được sửa hoặc xóa.",frappe.PermissionError)
class ConferenceEvent(Document):
    def validate(self):
        if self.is_new():
            if self.action in _ACTIVE_AUDIT:
                from food_order_app.vptutq_events.government_active_conference import consume_audit_insert
                if not consume_audit_insert(self):_deny()
        elif self.action in _ACTIVE_AUDIT or frappe.db.get_value("Conference Event",self.name,"action",for_update=True)in _ACTIVE_AUDIT:_deny()
    def on_trash(self):
        if self.action in _ACTIVE_AUDIT or frappe.db.get_value("Conference Event",self.name,"action",for_update=True)in _ACTIVE_AUDIT:_deny()
    def before_rename(self,*a,**kw):
        if self.action in _ACTIVE_AUDIT or frappe.db.get_value("Conference Event",self.name,"action",for_update=True)in _ACTIVE_AUDIT:_deny()
