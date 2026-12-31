"""Private owner attestation append-only controller (deployment draft)."""
import frappe
from frappe.model.document import Document
from frappe.utils import get_datetime
import re
_FIELDS=('attestation_sha','official_certificate_sha','wire_ledger_sha','result_sha','grant_sha','account_scope','recipient_hash')
class VPTUTQOAOwnerAttestation(Document):
    def validate(self):
        if not self.is_new() or getattr(frappe.local,'request',None) is not None or frappe.session.user!='Administrator':
            frappe.throw('Không có quyền cập nhật chứng thực.',frappe.PermissionError)
        if not all(type(self.get(k)) is str and re.fullmatch('[a-f0-9]{64}',self.get(k)) for k in _FIELDS):
            frappe.throw('Thông tin chứng thực không hợp lệ.',frappe.ValidationError)
        p=frappe.db.get_value('VPTUTQ OA Membership Proof',self.membership_proof,('observation','sync_run','account_scope','membership_state','checked_at'),as_dict=True)
        run=frappe.db.get_value('VPTUTQ OA Sync Run',self.sync_run,('trigger','status','business_actor'),as_dict=True)
        if not p or not run or run.trigger!='Owner verification' or run.status!='Running' or run.business_actor!=self.owner_map or p.observation!=self.observation or p.sync_run!=self.sync_run or p.account_scope!=self.account_scope or p.membership_state!='Following' or get_datetime(p.checked_at)!=get_datetime(self.provider_observed_at):
            frappe.throw('Thông tin chứng thực không khớp.',frappe.ValidationError)
        from datetime import timedelta
        if get_datetime(self.proof_expires_at)!=get_datetime(self.provider_observed_at)+timedelta(hours=48):
            frappe.throw('Thời hạn chứng thực không hợp lệ.',frappe.ValidationError)
        from food_order_app.vptutq_events.owner_attested_membership_append import consume_targeted_sidecar
        from frappe.utils import now_datetime
        if not consume_targeted_sidecar(frappe,self,now_datetime()):
            frappe.throw('Không có chứng thực riêng hợp lệ.',frappe.PermissionError)
    def on_trash(self):
        frappe.throw('Không được xóa chứng thực.',frappe.PermissionError)
    def before_rename(self,*args,**kwargs):
        frappe.throw('Không được đổi mã chứng thực.',frappe.PermissionError)
