"""A durable, scoped payment-review OA outbox; never performs ledger actions."""
import json
from hashlib import sha256

import frappe
from frappe.utils import now_datetime

from food_order_app import secure_oa, person_names
from food_order_app.release_policy import production_origin

TABLE = "VPTUTQ OA Payment Notice"


def queue_review(request_name):
    """Inside confirmed payment transaction; failures don't cancel that payment."""
    if not secure_oa.required(frappe.conf):
        return
    point = "vptutq_oa_payment_review"
    frappe.db.savepoint(point)
    try:
        payment = frappe.db.get_value("Payment Request", request_name, ("name","user","full_name","amount","status"), as_dict=True)
        if not payment or payment.status != "Pending":
            return
        origin = production_origin()
        actor=frappe.db.get_value("Zalo User Map",payment.user,("real_name","full_name"),as_dict=True) if payment.user else None
        name=person_names.value(actor) if actor else person_names.recorded(payment.full_name)["display_name"]
        message = ("Yêu cầu nạp tiền mới từ " + name + " - Số tiền: " + str(payment.amount) + " VND.\n"
                   "Vui lòng kiểm tra và duyệt yêu cầu tại link!\n" + (origin or "") +
                   "/api/method/food_order_app.api.payment_request")
        admins = frappe.get_all("Zalo User Map", filters={"roles":"Admin","is_active":1},
                                fields=["name","oa_follower"], order_by="name asc")
        for admin in admins or [None]:
            name = admin.name if admin else None
            key = sha256(json.dumps([request_name,name],ensure_ascii=True,separators=(",",":")).encode()).hexdigest()
            if frappe.db.get_value(TABLE, {"dedupe_key":key}, "name"):
                continue
            enabled = bool(admin and admin.oa_follower and origin and frappe.conf.get("vptutq_payment_notification_transport") == "zalo")
            row = frappe.get_doc({"doctype":TABLE,"payment_request":request_name,"recipient_map":name,"dedupe_key":key,
                                  "message_text":message,"created_on":now_datetime(),"state":"Queued" if enabled else "Held",
                                  "reason":"queued" if enabled else "recipient_or_transport_unavailable"}).insert(ignore_permissions=True)
            if enabled:
                frappe.enqueue("food_order_app.secure_oa_payment.deliver_review",queue="short",enqueue_after_commit=True,notice=row.name)
    except Exception:
        frappe.db.rollback(save_point=point)
        frappe.log_error(title="OA payment notice",message="Could not record payment review notification; payment unchanged.")


def deliver_review(notice):
    """Durable one-attempt claim; interrupted Sending is never blindly retried."""
    from food_order_app.secure_oa_text import deliver
    if (not secure_oa.required(frappe.conf) or getattr(frappe.local,"request",None) is not None):
        return {"verified":False}
    row = frappe.db.get_value(TABLE,notice,("name","payment_request","recipient_map","message_text","state"),
                              as_dict=True,for_update=True)
    if not row or row.state != "Queued":
        frappe.db.rollback()
        return {"verified":False}
    def current_recipient():
        if (frappe.conf.get("vptutq_payment_notification_transport") != "zalo"
                or frappe.db.get_value("Payment Request",row.payment_request,"status") != "Pending"):
            return None
        u = frappe.db.get_value("Zalo User Map",row.recipient_map,("zalo_id","is_active","roles","oa_follower"),as_dict=True)
        return u.zalo_id if u and u.is_active and u.oa_follower and u.roles == "Admin" else None
    uid = current_recipient()
    if not uid:
        frappe.db.set_value(TABLE,row.name,{"state":"Held","reason":"recipient_or_request_changed","finished_on":now_datetime()})
        frappe.db.commit()
        return {"verified":False}
    frappe.db.set_value(TABLE,row.name,{"state":"Sending","reason":"durable_claim","claimed_on":now_datetime()})
    frappe.db.commit()
    try:
        outcome = deliver(row.recipient_map,uid,row.message_text,current_recipient)
        state = {"verified":"Verified","rejected":"Rejected","acknowledged":"Unverified","held":"Held","unknown":"Unknown"}.get(outcome.get("state"),"Unknown")
        safe = {key:outcome[key] for key in ("state","reason","attempted","verified","attempted_epoch_ms","provider_message_id","provider_message_time","transport","fee_accounting_verified","quota_before","quota_after") if key in outcome}
        frappe.db.set_value(TABLE,row.name,{"state":state,"reason":safe.get("reason") or "transport_interrupted",
                                           "provider_result":json.dumps(safe,separators=(",",":")),"finished_on":now_datetime()})
        frappe.db.commit()
        return {"verified":state=="Verified"}
    except Exception:
        frappe.db.rollback()
        # Existing durable Sending remains as ambiguous, operator review.
        return {"verified":False}

