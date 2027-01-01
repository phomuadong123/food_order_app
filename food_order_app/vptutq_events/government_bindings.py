"""Private Gov OA reply-context and action binding transactions.

No public method. Caller owns existing actor/object locks and transaction.
Raw button payload exists only encrypted in native Password storage and RAM.
"""
from datetime import timedelta
import base64
import secrets

import frappe
from frappe.utils import get_datetime,now_datetime
from frappe.utils.password import get_decrypted_password,remove_encrypted_password
from . import domain as d
from . import government_reply_contract as g
from .notice_audit import site_time

CONTEXT="VPTUTQ OA Reply Context"
BINDING="VPTUTQ OA Action Binding"
SCOPE_FIELDS=("account_key","actor_zalo","recipient_hash","notice_key","scope_kind",
              "event","event_invitation","conference","conference_invitation","conference_meal",
              "response_epoch","cutoff")
BINDING_FIELDS=("name","binding_key","token_hash","desktop_hash","desktop_ref","choice",
                "issued_on","secret_retired","activated_on","sent_epoch_ms","provider_message_hash",
                "active_acceptance_ref","active_receipt_sha","active_attempted_epoch_ms","active_accepted_on")+SCOPE_FIELDS

def private_worker():
    if getattr(frappe.local,"request",None) is not None:
        raise g.Hold("gov_private_worker_required")

def _insert(doctype,values):
    private_worker()
    doc=frappe.get_doc({"doctype":doctype,**values})
    doc.flags.vptutq_government_private=True
    return doc.insert(ignore_permissions=True)

def _digest(values):
    return d.digest(values)

def _time(value):
    if not value:raise g.Hold("gov_time_invalid")
    converted=get_datetime(value)
    if converted.tzinfo is not None:raise g.Hold("gov_time_invalid")
    return converted

def _same_scope(row,scope):
    return all((str(row.get(k) or "") if k=="cutoff" else row.get(k) or "")==
               (str(scope.get(k) or "") if k=="cutoff" else scope.get(k) or "") for k in SCOPE_FIELDS)

def event_scope(*,account,recipient,profile,notice_key,event,invite):
    from . import event_service as events
    cutoff=d.effective_cutoff(events._deadline(event),get_datetime(event.ends_on))
    if (not cutoff or not invite or invite.event!=event.name or invite.zalo_user!=profile.name
            or not invite.is_current or not invite.guest_visible or not invite.notify_selected):
        raise g.Hold("gov_recipient_scope")
    activation=invite.get("current_invitation_since") or (invite.creation if not invite.get("withdrawn_snapshot") else None)
    if not activation:raise g.Hold("gov_invitation_time")
    epoch=_digest(["gov-event-response-v1",event.name,int(event.revision),invite.name,str(_time(activation)),
                   str(_time(event.starts_on)),str(_time(event.ends_on)),str(cutoff)])
    return {"account_key":account,"actor_zalo":profile.name,"recipient_hash":g.digest(recipient),
            "notice_key":notice_key,"scope_kind":"Event","event":event.name,"event_invitation":invite.name,
            "conference":None,"conference_invitation":None,"conference_meal":None,"response_epoch":epoch,"cutoff":cutoff},_time(activation)

def meal_scope(*,account,recipient,profile,notice_key,conf,invite,meal,event=None):
    if (not invite or invite.conference!=conf.name or invite.zalo_user!=profile.name
            or not meal or sum(1 for row in conf.meals if row.name==meal.name)!=1):
        raise g.Hold("gov_recipient_scope")
    cutoff=_time(conf.deadline)
    epoch=_digest(["gov-meal-response-v1",conf.name,invite.name,str(_time(invite.creation)),
                   str(_time(conf.starts_on)),str(_time(conf.ends_on)),str(conf.registration_starts_on or ""),
                   str(cutoff),meal.name,str(meal.meal_date),meal.meal_period,meal.venue or "",event or ""])
    return {"account_key":account,"actor_zalo":profile.name,"recipient_hash":g.digest(recipient),
            "notice_key":notice_key,"scope_kind":"Meal","event":event,"event_invitation":None,
            "conference":conf.name,"conference_invitation":invite.name,"conference_meal":meal.name,
            "response_epoch":epoch,"cutoff":cutoff},_time(invite.creation)

def unique_event_request(profile,event,now):
    rows=frappe.db.sql("""SELECT e.name,e.title FROM `tabVPTUTQ Event` e
        JOIN `tabVPTUTQ Event Guest` i ON i.event=e.name
        WHERE i.zalo_user=%s AND i.is_current=1 AND i.notify_selected=1
          AND i.guest_visible=1 AND e.ends_on>%s LIMIT 201""",(profile.name,now),as_dict=True)
    if len(rows)>200:raise g.Hold("gov_request_ambiguous")
    title=g.normalized_request(event.title)
    if not title or [row.name for row in rows if g.normalized_request(row.title)==title]!=[event.name]:
        raise g.Hold("gov_request_ambiguous")


def unique_meal_request(profile,conf,meal,title,now):
    from food_order_app.conference import api as native
    rows=frappe.db.sql("""SELECT c.name,c.conference_name,m.name AS child,m.meal_date,m.meal_period,
          EXISTS(SELECT 1 FROM `tabVPTUTQ Event Meal` l WHERE l.conference=c.name) AS linked
        FROM `tabMeal Conference` c JOIN `tabConference Invitation` i ON i.conference=c.name
        JOIN `tabConference Meal` m ON m.parent=c.name AND m.parenttype='Meal Conference' AND m.parentfield='meals'
        WHERE i.zalo_user=%s AND c.deadline>%s AND c.status IN (%s,%s) LIMIT 201""",
        (profile.name,now,native.OPEN,native.SCHEDULED),as_dict=True)
    if len(rows)>200:raise g.Hold("gov_request_ambiguous")
    wanted=g.normalized_request(title)
    def request_name(row):
        if row.linked:return row.conference_name
        when=get_datetime(row.meal_date)
        if not when:raise g.Hold("gov_request_ambiguous")
        return row.conference_name+" – "+row.meal_period+" ngày "+when.strftime("%d/%m/%Y")
    matches=[(row.name,row.child) for row in rows if g.normalized_request(request_name(row))==wanted]
    if not wanted or matches!=[(conf.name,meal.name)]:raise g.Hold("gov_request_ambiguous")


def purpose_key(scope, purpose):
    return _digest(["gov-reply-purpose-v1",scope["notice_key"],scope["actor_zalo"],scope["response_epoch"],purpose])

def reserve_context(scope,context,now):
    private_worker()
    if (context.account!=scope["account_key"] or g.digest(context.recipient)!=scope["recipient_hash"]):
        raise g.Hold("gov_context_scope")
    occurred=site_time(context.occurred_ms)
    if not occurred or now<occurred or now-occurred>timedelta(milliseconds=g.MAX_AGE_MS):
        raise g.Hold("gov_context_expired")
    key=_digest(["gov-reply-context-v1",context.account,context.incoming_hash])
    values={"context_key":key,"account_key":context.account,"incoming_hash":context.incoming_hash,
            "notice_key":scope["notice_key"],"actor_zalo":scope["actor_zalo"],"recipient_hash":scope["recipient_hash"],
            "occurred_on":occurred,"expires_on":occurred+timedelta(milliseconds=g.MAX_AGE_MS),
            "purpose_key":context.purpose_key,"binding_digest":_digest([scope["response_epoch"],scope["notice_key"],context.purpose_key])}
    prior=frappe.db.get_value(CONTEXT,{"context_key":key},tuple(values),as_dict=True,for_update=True)
    if prior:
        if any(str(prior.get(k) or "")!=str(v or "") for k,v in values.items()):
            raise g.Hold("gov_context_already_reserved")
    else:
        _insert(CONTEXT,values)
    return key

def _desktop_ref():
    return base64.b32encode(secrets.token_bytes(10)).decode("ascii").rstrip("=")

def _key(scope,choice):
    return _digest(["gov-action-binding-v1",*[str(scope.get(k) or "") for k in SCOPE_FIELDS],choice])

def ensure_bindings(scope,now):
    private_worker()
    if now>=get_datetime(scope["cutoff"]):raise g.Hold("gov_response_closed")
    choices=g.EVENT_CHOICES if scope["scope_kind"]=="Event" else g.MEAL_CHOICES if scope["scope_kind"]=="Meal" else ()
    if not choices:raise g.Hold("gov_binding_invalid")
    old={}
    for choice in choices:
        row=frappe.db.get_value(BINDING,{"binding_key":_key(scope,choice)},BINDING_FIELDS,as_dict=True,for_update=True)
        if row:
            if not _same_scope(row,scope) or row.choice!=choice or row.secret_retired:
                raise g.Hold("gov_binding_changed")
            old[choice]=row
    if old and len(old)!=len(choices):
        raise g.Hold("gov_binding_incomplete")
    reference=next(iter(old.values())).desktop_ref if old else _desktop_ref()
    if not g.REF.fullmatch(reference):raise g.Hold("gov_binding_invalid")
    mapping={}
    for choice in choices:
        row=old.get(choice)
        if row:
            if row.desktop_ref!=reference or row.desktop_hash!=g.desktop_hash(reference,choice):
                raise g.Hold("gov_binding_changed")
            mapping[choice]=row.token_hash
        else:
            token="#VPT1."+secrets.token_urlsafe(32)
            token_hash=g.action_hash(token)
            _insert(BINDING,scope|{"binding_key":_key(scope,choice),"desktop_ref":reference,
                "desktop_hash":g.desktop_hash(reference,choice),"token_hash":token_hash,"choice":choice,
                "action_token":token,"issued_on":now,"secret_retired":0})
            mapping[choice]=token_hash
    if len(set(mapping.values()))!=len(choices):raise g.Hold("gov_binding_invalid")
    return reference,mapping

def resolve_token(scope,token_hash,choice):
    private_worker()
    now=now_datetime()
    row=frappe.db.get_value(BINDING,{"token_hash":token_hash},BINDING_FIELDS,as_dict=True,for_update=True)
    if (not row or not _same_scope(row,scope) or row.choice!=choice or row.secret_retired
            or now>=get_datetime(row.cutoff)):
        raise g.Hold("gov_binding_invalid")
    value=get_decrypted_password(BINDING,row.name,"action_token",raise_exception=False)
    if not isinstance(value,str) or g.action_hash(value)!=row.token_hash:
        raise g.Hold("gov_binding_unavailable")
    return value

def lookup_action(parsed):
    private_worker()
    field="token_hash" if parsed.get("token_hash") else "desktop_hash"
    value=parsed.get(field)
    if not isinstance(value,str) or not g.HEX.fullmatch(value):return None
    row=frappe.db.get_value(BINDING,{field:value},BINDING_FIELDS,as_dict=True,for_update=True)
    if row and parsed.get("choice") and parsed["choice"]!=row.choice:return None
    return row

def activate(scope,hashes,message_id,attempted_ms,now):
    """Activate only on a strict matching successful confirmation ACK."""
    private_worker()
    if not g.mid(message_id) or not g.epoch(attempted_ms) or not hashes:
        raise g.Hold("gov_binding_activation")
    for choice,token_hash in hashes.items():
        row=frappe.db.get_value(BINDING,{"token_hash":token_hash},BINDING_FIELDS,as_dict=True,for_update=True)
        if not row or not _same_scope(row,scope) or row.choice!=choice or row.secret_retired or any(row.get(k)for k in ("active_acceptance_ref","active_receipt_sha","active_attempted_epoch_ms","active_accepted_on")):
            raise g.Hold("gov_binding_activation")
        if row.activated_on:
            if row.provider_message_hash!=g.digest(message_id) or row.sent_epoch_ms!=str(attempted_ms):
                raise g.Hold("gov_binding_activation")
        else:
            frappe.db.set_value(BINDING,row.name,{"activated_on":now,"sent_epoch_ms":str(attempted_ms),
                "provider_message_hash":g.digest(message_id)},update_modified=False)

def activate_active(scope,hashes,receipt,acceptance_ref,now):
    """Ordinary active accepted CTA; independent of legacy provider-ID activation.
    Caller owns actual native step audit/notice transaction. No fake ID.
    """
    private_worker()
    stamp=receipt.get("attempted_epoch_ms") if type(receipt)is dict else None
    choices=g.EVENT_CHOICES if scope["scope_kind"]=="Event"else g.MEAL_CHOICES if scope["scope_kind"]=="Meal"else ()
    if (type(receipt)is not dict or not choices or tuple(hashes)!=choices or receipt.get("state")!="accepted"or receipt.get("fee_alert")is not False
        or not g.epoch(stamp)or not isinstance(acceptance_ref,str)or not acceptance_ref or len(acceptance_ref)>140
        or receipt.get("binding_hashes")!=list(hashes.values())or not now<_time(scope["cutoff"])):
        raise g.Hold("active_event_binding_acceptance")
    digest=_digest(receipt)
    for choice,token_hash in hashes.items():
        row=frappe.db.get_value(BINDING,{"token_hash":token_hash},BINDING_FIELDS,as_dict=True,for_update=True)
        if (not row or not _same_scope(row,scope)or row.choice!=choice or row.secret_retired
            or row.activated_on or row.provider_message_hash or row.sent_epoch_ms):
            raise g.Hold("active_event_binding_scope")
        values={"active_acceptance_ref":acceptance_ref,"active_receipt_sha":digest,"active_attempted_epoch_ms":str(stamp),"active_accepted_on":now}
        if any(row.get(k)for k in values):
            if any(str(row.get(k)or "")!=str(v)for k,v in values.items()):raise g.Hold("active_event_binding_changed")
        else:frappe.db.set_value(BINDING,row.name,values,update_modified=False)

def retire_expired(limit=100):
    """Remove exact expired encrypted payloads, preserve safe immutable hash."""
    private_worker()
    if type(limit) is not int or not 1<=limit<=100:raise ValueError("limit")
    now=now_datetime()
    names=frappe.db.sql(f"""SELECT name FROM `tab{BINDING}`
        WHERE secret_retired=0 AND cutoff<=%s ORDER BY cutoff,name LIMIT %s FOR UPDATE""",(now,limit))
    for (name,) in names:
        remove_encrypted_password(BINDING,name,"action_token")
        frappe.db.set_value(BINDING,name,"secret_retired",1,update_modified=False)
    return len(names)
