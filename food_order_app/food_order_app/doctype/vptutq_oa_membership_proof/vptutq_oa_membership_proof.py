import frappe
from frappe.utils import now_datetime
from datetime import timedelta
from frappe.model.document import Document


class VPTUTQOAMembershipProof(Document):
    def validate(self):
        if not self.is_new():
            frappe.throw("Membership proof is immutable.",frappe.PermissionError)
        from food_order_app.vptutq_events import follower_membership as membership
        if (getattr(frappe.local,"request",None) is not None or frappe.session.user!="Administrator"
                or membership.account_scope()!=self.account_scope
                or not membership._uid(self.oa_uid) or not membership._uid(self.app_uid)
                or self.membership_state not in ("Following","Not following","Unverified")
                or frappe.db.get_value("VPTUTQ OA Sync Run",self.sync_run,"status")!="Running"):
            frappe.throw("Membership proof requires the native follower worker.",frappe.PermissionError)

        witness=frappe.db.get_value(membership.OBS,self.observation,("account_scope","oa_uid","app_uid"),as_dict=True)
        expected=membership.digest(["oa-membership-proof-v1",self.account_scope,self.sync_run,
            self.observation,self.oa_uid,self.app_uid])
        from frappe.utils import get_datetime
        checked=get_datetime(self.checked_at) if self.checked_at else None
        now=now_datetime()
        if (not witness or (witness.account_scope,witness.oa_uid,witness.app_uid)!=(self.account_scope,self.oa_uid,self.app_uid)
                or self.proof_key!=expected or checked is None):
            frappe.throw("Membership proof does not match the native observation.",frappe.PermissionError)
        trigger=frappe.db.get_value("VPTUTQ OA Sync Run",self.sync_run,"trigger")
        if trigger=="Owner verification":
            from food_order_app.vptutq_events.owner_attested_membership_append import consume_targeted_proof
            if not consume_targeted_proof(frappe,self,checked,now):
                frappe.throw("Membership proof requires exact private attestation.",frappe.PermissionError)
        elif not now-timedelta(minutes=1)<=checked<=now:
            frappe.throw("Membership proof does not match the native observation.",frappe.PermissionError)

    def on_trash(self):
        frappe.throw("Membership proof is immutable.",frappe.PermissionError)
