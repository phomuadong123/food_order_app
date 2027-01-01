"""Proposed private owner pilot immutable native controller."""
import frappe
from frappe.model.document import Document
from frappe.utils import now_datetime
class VPTUTQOAOwnerPilot(Document):
 def validate(self):
  from food_order_app.vptutq_events.owner_pilot_reservation_native import consume_new_reservation
  if not self.is_new():
   allowed=False
  else:
   now=now_datetime();allowed=consume_new_reservation(frappe,self,now)
   if not allowed:
    from food_order_app.vptutq_events.owner_pilot_atomic_native import consume_atomic_reservation
    allowed=consume_atomic_reservation(frappe,self,now)
  if not allowed:
   frappe.throw('Không có chứng thực giữ chỗ hợp lệ.',frappe.PermissionError)
 def on_trash(self):
  frappe.throw('Không được xoá chứng thực thông báo.',frappe.PermissionError)
 def before_rename(self,*args,**kwargs):
  frappe.throw('Không được đổi mã chứng thực thông báo.',frappe.PermissionError)
