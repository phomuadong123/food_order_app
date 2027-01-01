"""Private verified OA response service; no public webhook or real verifier.

The deployment must supply an independently reviewed authenticated inbound
adapter before enabling reception. Do not trust a raw sender ID, message,
event code or verifier flag supplied by an HTTP caller.
"""
from datetime import datetime,timedelta,timezone
from hashlib import sha256
import re
import unicodedata
from zoneinfo import ZoneInfo

import frappe
from frappe.utils import get_datetime,now_datetime

from . import api as a
from . import domain as d
from . import oa_identity
from . import event_service as events
from .oa_contract import CODE,parse_command,ContractError

RECEIPT="VPTUTQ Event Inbound Receipt"


def accept_verified(envelope,verifier):
    if not callable(verifier):
        return {"status":"not_verified"}
    try:
        data=verifier(envelope)
    except (ContractError,d.Invalid,ValueError,TypeError,KeyError):
        return {"status":"not_verified"}
    if isinstance(data,dict) and data.get("schema")=="vptutq-oa-conversation-reply-v1":
        return _accept_timed(data)
    try:
        if not isinstance(data,dict) or set(data)!={"message_id","zalo_id","event_code","message","substitute_name","substitute_organization"}:
            return {"status":"not_verified"}
        message_id=d.text(data["message_id"],maximum=200,required=True)
        external_id=d.text(data["zalo_id"],maximum=140,required=True)
        code=data["event_code"]
        if not isinstance(code,str) or not CODE.fullmatch(code):
            return {"status":"not_verified"}
        parsed=parse_command(data["message"],expected_code=code)
        if parsed["needs_substitute_details"] and not (data["substitute_name"] and data["substitute_organization"]):
            return {"status":"substitute_details_required"}
        value=d.response_value(parsed["state"],data["substitute_name"],data["substitute_organization"])
    except (ContractError,d.Invalid,ValueError,TypeError,KeyError):
        return {"status":"not_verified"}
    if not oa_identity.legacy_allowed(external_id):
        return {"status":"not_verified"}
    actor=frappe.db.get_value("Zalo User Map",{"zalo_id":external_id,"oa_follower":1},
                              ("name","zalo_id"),as_dict=True,for_update=True)
    if not actor or actor.zalo_id!=external_id:
        return {"status":"not_authorized"}
    key=d.digest(["oa-event-response-v1",message_id])
    fingerprint=d.digest([actor.name,code,value])
    prior=frappe.db.get_value(RECEIPT,{"receipt_key":key},("name","payload_digest"),as_dict=True,for_update=True)
    if prior:
        return {"status":"duplicate" if prior.payload_digest==fingerprint else "not_verified"}
    event_id=frappe.db.get_value(a.EVENT,{"event_code":code},"name",for_update=True)
    if not event_id:
        return {"status":"not_authorized"}
    doc=events._event(event_id,lock=True)
    invite=events._invite(doc.name,actor.name,lock=True)
    if not invite:
        return {"status":"not_authorized"}
    now=now_datetime()
    if not d.can_respond(events._deadline(doc),get_datetime(doc.ends_on),now):
        return {"status":"closed"}
    before={key:invite.get(key) or "" for key in value}
    if before!=value:
        invite.update({**value,"responded_on":now,"response_source":"Zalo OA"})
        invite.save(ignore_permissions=True)
        events._audit(doc.name,actor,"Ghi nhận phản hồi",{"before":before,"after":value,"responded_on":str(now)},invite.name)
    a.insert(RECEIPT,{"receipt_key":key,"payload_digest":fingerprint,"event":doc.name,
                     "invitation":invite.name,"actor_zalo":actor.name,"received_on":now})
    # Actual framework-managed transaction must commit receipt and response
    # together; no duplicate external message re-applies a response.
    return {"status":"recorded"}


# Timed, private normalized OA retrieval. The existing exact R4 verified
# callback remains compatible, but receives no fabricated source timestamp.
TIMED_RECEIPT="VPTUTQ OA Inbound Receipt"
TIMED_KEYS={"schema","account_key","expected_actor","expected_uid","oa_id",
            "message_id","src","from_id","to_id","time","type","message",
            "requested_epoch_ms","observed_epoch_ms","ambiguous_time"}
HEX64=re.compile(r"[0-9a-f]{64}\Z",re.ASCII)
UID=re.compile(r"[1-9][0-9]{0,18}\Z",re.ASCII)
ZONE=ZoneInfo("Asia/Ho_Chi_Minh")
EPOCH=datetime(1970,1,1,tzinfo=timezone.utc)


def canonical_uid(value):
    return isinstance(value,str) and bool(UID.fullmatch(value)) and int(value)<=9223372036854775807


def epoch_local(value):
    # No floats or guessed seconds. Official long timestamp is milliseconds.
    if type(value) is not int or not 1000000000000<=value<=9999999999999:
        return None
    try:
        return (EPOCH+timedelta(milliseconds=value)).astimezone(ZONE).replace(tzinfo=None)
    except (ValueError,OverflowError):
        return None


def _message_id(value):
    # Provider IDs are exact strings; no trim or precision-losing conversion.
    return (isinstance(value,str) and 0<len(value)<=200 and value==value.strip()
            and all(ord(c)>=32 and ord(c)!=127 for c in value))


def _message_code(text):
    if not isinstance(text,str) or not text.strip():
        return None
    parts=text.strip().split()
    return parts[0] if CODE.fullmatch(parts[0]) else None


def _command(text,code):
    if not isinstance(text,str) or not code or len(text)>512:
        return None,None,"invalid_command"
    try:
        # Do not combine separate messages or guess from display names.
        safe=d.text(text,maximum=512,required=True)
        if any(unicodedata.category(c)=='Cc' for c in text):
            return None,None,"invalid_command"
        parsed=parse_command(safe,expected_code=code)
        if parsed["needs_substitute_details"]:
            return safe,None,"substitute_details_required"
        value=d.response_value(parsed["state"],parsed.get("substitute_name",""),
                               parsed.get("substitute_organization",""))
        return safe,value,None
    except (ContractError,d.Invalid,ValueError,TypeError,KeyError):
        return None,None,"invalid_command"


def _receipt_key(account,message_id):
    return d.digest(["oa-conversation-inbound-v1",account,message_id])


def _accept_timed(data,*,pilot=None,active=None,ordinary_active=None):
    """One source-authenticated retrieval; caller commits receipt+response.

    Only private conversation polling supplies these verified envelopes, not
    a whitelisted web/verifier flag. Invalid/scope-unknown text is never
    exposed as someone else's event log. No provider calls here.
    """
    if (set(data)!=TIMED_KEYS or not isinstance(data.get("account_key"),str)
            or not HEX64.fullmatch(data["account_key"]) or not _message_id(data.get("message_id"))
            or not canonical_uid(data.get("expected_uid")) or not canonical_uid(data.get("oa_id"))
            or not isinstance(data.get("expected_actor"),str) or type(data.get("ambiguous_time")) is not bool):
        return {"status":"not_verified","reason":"invalid_envelope"}
    try:
        d.identifier(data["expected_actor"])
        key=_receipt_key(data["account_key"],data["message_id"])
        fingerprint=d.digest([data[k] for k in ("expected_actor","expected_uid","oa_id",
                            "message_id","src","from_id","to_id","time","type","message")])
    except (d.Invalid,ValueError,TypeError,UnicodeError):
        return {"status":"not_verified","reason":"invalid_envelope"}
    occurred=epoch_local(data["time"]);requested=epoch_local(data["requested_epoch_ms"])
    fetched=epoch_local(data["observed_epoch_ms"])
    base={"receipt_key":key,"account_key":data["account_key"],
          "message_id_hash":sha256(data["message_id"].encode()).hexdigest(),"payload_digest":fingerprint,
          "provider_epoch_ms":str(data["time"]) if occurred is not None else None,
          "provider_occurred_on":occurred,"fetched_on":fetched}
    # Lock the same actor map first as website response and event editing.
    ordinary_held=None
    if ordinary_active is not None:
        from .government_active_receive import GeneralActiveReceiveAuthority
        from .government_reply_contract import parse_action as parse_ordinary_action
        if active is not None or pilot is not None or type(ordinary_active)is not GeneralActiveReceiveAuthority:return {"status":"not_verified","reason":"invalid_envelope"}
        parsed_ordinary=parse_ordinary_action(data["message"])
        scoped=ordinary_active.receive_action(data,parsed_ordinary)
        if not scoped:
            known=ordinary_active.recognized(data,parsed_ordinary)
            if not known:return {"status":"not_verified","reason":"invalid_envelope"}
            actor,binding,reason=known
            ordinary_held=(reason,{"actor_zalo":actor.name,"action_binding":binding.name,"action_choice":binding.choice})
        else:actor=scoped[0]
    elif active is not None:
        from .owner_pilot_active_native import ActiveReceiveAuthority
        from .government_reply_contract import parse_action as parse_active_action
        if pilot is not None or type(active)is not ActiveReceiveAuthority:return {"status":"not_verified","reason":"invalid_envelope"}
        parsed_active=parse_active_action(data["message"])
        scoped=active.receive_action(data,parsed_active)
        if not scoped:return {"status":"not_verified","reason":"invalid_envelope"}
        actor=scoped[0]
    elif pilot is None:
        actor=oa_identity.inbound_actor(data["expected_actor"],data["expected_uid"],account=data["account_key"],oa_id=data["oa_id"])
    else:
        # Private scoped caller only, exact signed five binding identities.
        # Reject unrelated/foreign/ordinary grammar before receipt writes.
        from . import production_oa as prod
        from .government_reply_contract import parse_action as parse_pilot_action
        if not prod._pilot_authority(pilot):return {"status":"not_verified","reason":"invalid_envelope"}
        parsed_pilot=parse_pilot_action(data["message"])
        scoped=pilot.receive_action(data,parsed_pilot)
        if not scoped:return {"status":"not_verified","reason":"invalid_envelope"}
        actor=scoped[0]
    prior=frappe.db.get_value(TIMED_RECEIPT,{"receipt_key":key},
                             ("name","payload_digest"),as_dict=True,for_update=True)
    if prior:
        if prior.payload_digest==fingerprint:
            return {"status":"duplicate","reason":"same_message","receipt_id":prior.name}
        # One immutable diagnostic per conflicting fingerprint; never change
        # the original event association, timestamp, response or receipt.
        conflict_key=d.digest(["oa-inbound-id-conflict-v1",key,fingerprint])
        collision=frappe.db.get_value(TIMED_RECEIPT,{"receipt_key":conflict_key},"name",for_update=True)
        if not collision:
            collision=a.insert(TIMED_RECEIPT,base|{"receipt_key":conflict_key,
                "evaluated_on":now_datetime(),"status":"Held","reason":"conflicting_message"}).name
        return {"status":"conflict","reason":"conflicting_message","receipt_id":collision}
    # Receipts for rejected direction, unknown event/guest or ordinary
    # conversation keep digest/time only, not unrelated raw message content.
    def hold(reason,scope=None):
        row=a.insert(TIMED_RECEIPT,base|{"evaluated_on":now_datetime(),"status":"Held","reason":reason}|(scope or {}))
        return {"status":"held","reason":reason,"receipt_id":row.name}
    if (not actor or actor.name!=data["expected_actor"] or
            type(data["src"]) is not int or data["src"]!=1 or data["from_id"]!=data["expected_uid"] or
            data["to_id"]!=data["oa_id"]):
        return hold("invalid_direction")
    if data["type"]!="text":
        return hold("unsupported_message_type")
    if ordinary_held is not None:return hold(ordinary_held[0],ordinary_held[1])
    from .government_reply_contract import parse_action
    parsed_action=parse_action(data["message"])
    if parsed_action is not None:
        # Historical event receipts used an account-independent provider-ID
        # key. A new scoped Gov action (event OR meal) cannot legitimately
        # reuse an already consumed legacy message ID. Hold before looking
        # up/actioning the binding, even across OA generations or scopes.
        old_id_key=d.digest(["oa-event-response-v1",data["message_id"]])
        if frappe.db.get_value(RECEIPT,{"receipt_key":old_id_key},"name",for_update=True):
            return hold("legacy_duplicate")
        from .government_actions import apply_verified_action
        if ordinary_active is not None:return apply_verified_action(data,actor,base,hold,parsed_action,ordinary_active=ordinary_active)
        if active is not None:return apply_verified_action(data,actor,base,hold,parsed_action,active=active)
        return apply_verified_action(data,actor,base,hold,parsed_action) if pilot is None else apply_verified_action(data,actor,base,hold,parsed_action,pilot=pilot)
    code=_message_code(data["message"])
    if code is None:
        return hold("not_event_reply")
    event_id=frappe.db.get_value(a.EVENT,{"event_code":code},"name",for_update=True)
    if not event_id:
        return hold("unknown_event")
    doc=events._event(event_id,lock=True)
    if doc.event_code!=code:
        return hold("unknown_event")
    name=frappe.db.get_value(a.GUEST,{"event":doc.name,"zalo_user":actor.name},"name",for_update=True)
    invite=frappe.get_doc(a.GUEST,name,for_update=True) if name else None
    if (not invite or invite.event!=doc.name or invite.zalo_user!=actor.name or not invite.guest_visible):
        return hold("not_invited")
    command,value,problem=_command(data["message"],code)
    scope={"actor_zalo":actor.name,"event":doc.name,"invitation":invite.name,
           "event_code":code,"guest_name":invite.guest_name,"command_text":command,
           **(value or ({"response_state":"Substitute"} if problem=="substitute_details_required" else {}))}
    return _record_timed_event(data,actor,doc,invite,scope,base,hold,value,problem,code=code,check_legacy=True)


def _record_timed_event(data,actor,doc,invite,scope,base,hold,value,problem,*,code=None,check_legacy=False):
    """Shared exact native event response; no public or caller-trusted identity."""
    occurred=epoch_local(data["time"]);requested=epoch_local(data["requested_epoch_ms"])
    fetched=epoch_local(data["observed_epoch_ms"])
    key=base["receipt_key"]
    if not invite.is_current:
        return hold("withdrawn_invitation",scope)
    # Historical reactivated rows with no actual activation timestamp: hold,
    # never reconstruct from modified/operation time or an old snapshot.
    activation=invite.get("current_invitation_since")
    if not activation and not invite.get("withdrawn_snapshot"):
        activation=invite.creation
    if not activation:
        return hold("invitation_time_unknown",scope)
    now=now_datetime()  # actual clock after current actor/event/guest locks
    if not occurred or not requested or not fetched or requested>fetched or occurred>fetched or fetched>now:
        return hold("invalid_timestamp",scope)
    if occurred<get_datetime(activation):
        return hold("before_invitation",scope)
    if problem:
        return hold(problem,scope)
    cutoff=d.effective_cutoff(events._deadline(doc),get_datetime(doc.ends_on))
    if cutoff is None:
        return hold("response_cutoff_unavailable",scope)
    if occurred>=cutoff:
        return hold("sent_after_cutoff",scope)
    if fetched>=cutoff:
        return hold("received_after_cutoff",scope)
    if now>=cutoff:
        return hold("evaluated_after_cutoff",scope)
    # A previously verified ambiguous peer at this same actual epoch and
    # invitation remains an ambiguity even when provider offset drift removes
    # it from a later page. Do not let the second message reinterpret it.
    same_time_hold=frappe.db.get_value(TIMED_RECEIPT,{"account_key":data["account_key"],
        "event":doc.name,"invitation":invite.name,"provider_epoch_ms":str(data["time"]),
        "status":"Held","reason":"ambiguous_same_time"},"name",for_update=True)
    if data["ambiguous_time"] or same_time_hold:
        return hold("ambiguous_same_time",scope)
    if check_legacy:
        legacy=frappe.db.get_value(RECEIPT,{"receipt_key":d.digest(["oa-event-response-v1",data["message_id"]])},
                                  "payload_digest",for_update=True)
        if legacy:
            expected=d.digest([actor.name,code,value])
            return hold("legacy_duplicate" if legacy==expected else "conflicting_message",scope)
    latest=get_datetime(invite.responded_on) if invite.responded_on else None
    if latest is not None and occurred<latest:
        return hold("out_of_order",scope)
    if latest is not None and occurred==latest:
        return hold("ambiguous_same_time",scope)
    now=now_datetime()
    if now>=cutoff:
        return hold("evaluated_after_cutoff",scope)
    before={k:invite.get(k) or "" for k in value}
    # Occurrence is the actual provider clock, never fabricated/backdated;
    # processing time remains separate. Same-value newer valid choice still
    # advances the verified chronology, preventing an older conflicting reply.
    row=a.insert(TIMED_RECEIPT,base|scope|{"status":"Recorded","reason":"response_recorded",
          "evaluated_on":now,"processed_on":now,
          "before_response":d.canonical(before),"after_response":d.canonical(value)})
    invite.update({**value,"responded_on":occurred,"response_source":"Zalo OA"})
    invite.save(ignore_permissions=True)
    events._audit(doc.name,actor,"Ghi nhận phản hồi",{"before":before,"after":value,
        "responded_on":str(occurred),"fetched_on":str(fetched),"processed_on":str(now),
        "oa_receipt_ref":key,"response_source":"Zalo OA"},invite.name)
    return {"status":"recorded","reason":"response_recorded","receipt_id":row.name}
