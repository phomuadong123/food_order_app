"""Private verified OA response service; no public webhook or real verifier.

The deployment must supply an independently reviewed authenticated inbound
adapter before enabling reception. Do not trust a raw sender ID, message,
event code or verifier flag supplied by an HTTP caller.
"""
import frappe
from frappe.utils import get_datetime,now_datetime

from . import api as a
from . import domain as d
from . import event_service as events
from .oa_contract import CODE,parse_command,ContractError

RECEIPT="VPTUTQ Event Inbound Receipt"


def accept_verified(envelope,verifier):
    if not callable(verifier):
        return {"status":"not_verified"}
    try:
        data=verifier(envelope)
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
