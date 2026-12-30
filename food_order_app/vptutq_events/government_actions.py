"""Verified native Gov OA action callback; no HTTP entrypoint.

The caller is existing authenticated conversation polling and owns the same
actor + inbound receipt transaction as legacy event response.
"""
import json
import frappe
from frappe.utils import get_datetime,now_datetime
from food_order_app.conference import api as native,access
from . import api as a,domain as d,event_service as events,inbound
from . import government_reply_contract as g,government_bindings as b,production_oa as prod

def _meal_last(conf,invite,child):
    """Exact child chronology from current native before/after audit.

    An old or malformed witness must not be guessed from another child's
    current response. Bounded history that cannot prove a current value holds.
    """
    rows=frappe.db.sql("""SELECT details,creation FROM `tabConference Event`
       WHERE conference=%s AND invitation=%s AND action=%s
       ORDER BY creation DESC,name DESC LIMIT 201 FOR UPDATE""",
       (conf.name,invite.name,"Ghi nhận phản hồi"),as_dict=True)
    latest=None
    for row in rows[:200]:
        try:
            info=json.loads(row.details)
            before=info["before"];after=info["after"]
            if not isinstance(before,dict) or not isinstance(after,dict):raise ValueError()
            if info.get("response_child")==child:
                stamp=get_datetime(info["provider_occurred_on"])
            elif before.get(child)!=after.get(child):
                stamp=get_datetime(row.creation)
            else:
                continue
            if not stamp:raise ValueError()
        except (ValueError,TypeError,KeyError,AttributeError):
            raise g.Hold("gov_meal_history_unknown")
        if latest is None or stamp>latest:latest=stamp
    current=native._data(invite.answers,{})
    if len(rows)>200:
        # An older unseen action cannot be silently compared to a newer
        # callback. Conservative explicit review on exhausted history.
        raise g.Hold("gov_meal_history_incomplete")
    if child in current and latest is None:
        if not invite.responded_on:raise g.Hold("gov_meal_history_unknown")
        latest=get_datetime(invite.responded_on)
    return latest

def _event(data,actor,profile,base,hold,parsed,binding):
    event=events._event(binding.event,lock=True)
    invite=events._invite(event.name,profile.name,lock=True)
    if not invite or invite.name!=binding.event_invitation:
        return hold("gov_recipient_scope")
    scope={"actor_zalo":profile.name,"event":event.name,"invitation":invite.name,
           "event_code":event.event_code,"guest_name":invite.guest_name,"command_text":g.CHOICES[binding.choice],
           "action_binding":binding.name,"action_choice":binding.choice}
    try:
        current,_=b.event_scope(account=data["account_key"],recipient=data["expected_uid"],profile=profile,
                  notice_key=binding.notice_key,event=event,invite=invite)
        if not b._same_scope(binding,current):return hold("gov_binding_changed",scope)
        if binding.choice not in g.EVENT_CHOICES:return hold("gov_choice_invalid",scope)
        choice={"THAMDU":"Attend","VANG":"Absent","DUTHAY":"Substitute"}[binding.choice]
        details=parsed.get("details")
        if choice=="Substitute" and not details:
            problem="substitute_details_required";value=None
        elif choice=="Substitute":
            value=d.response_value(choice,details[0],details[1]);problem=None
        else:
            if details is not None:return hold("gov_choice_invalid",scope)
            value=d.response_value(choice,"","");problem=None
        if value:scope.update(value)
        return inbound._record_timed_event(data,actor,event,invite,scope,base,hold,value,problem)
    except (g.Hold,d.Invalid) as e:
        return hold(str(e) if isinstance(e,g.Hold) else "invalid_command",scope)

def _meal(data,profile,base,hold,parsed,binding):
    if binding.choice not in g.MEAL_CHOICES or parsed.get("details") is not None:
        return hold("gov_choice_invalid")
    conf=native._conference(binding.conference,True)
    invite=native._invitation(conf,binding.conference_invitation)
    child=[row for row in conf.meals if row.name==binding.conference_meal]
    if invite.zalo_user!=profile.name or len(child)!=1:return hold("gov_recipient_scope")
    scope={"actor_zalo":profile.name,"conference":conf.name,"conference_invitation":invite.name,
           "conference_meal":binding.conference_meal,"guest_name":invite.guest_name,
           "command_text":g.CHOICES[binding.choice],"action_choice":binding.choice,"action_binding":binding.name}
    linked=frappe.db.get_value(a.EVENT_MEAL,{"conference":conf.name},"event",for_update=True)
    if (linked or None)!=(binding.event or None):return hold("gov_binding_changed",scope)
    try:
        current,activation=b.meal_scope(account=data["account_key"],recipient=data["expected_uid"],profile=profile,
                 notice_key=binding.notice_key,conf=conf,invite=invite,meal=child[0],event=linked)
        if not b._same_scope(binding,current):return hold("gov_binding_changed",scope)
        occurred=inbound.epoch_local(data["time"]);fetched=inbound.epoch_local(data["observed_epoch_ms"])
        requested=inbound.epoch_local(data["requested_epoch_ms"]);now=now_datetime()
        cutoff=get_datetime(conf.deadline)
        if not occurred or not fetched or not requested or requested>fetched or occurred>fetched or fetched>now:
            return hold("invalid_timestamp",scope)
        if occurred<activation:return hold("before_invitation",scope)
        if conf.registration_starts_on and occurred<get_datetime(conf.registration_starts_on):
            return hold("gov_registration_not_open",scope)
        if occurred>=cutoff:return hold("sent_after_cutoff",scope)
        if fetched>=cutoff:return hold("received_after_cutoff",scope)
        if now>=cutoff or native._state(conf,now)!=native.OPEN:return hold("evaluated_after_cutoff",scope)
        if data["ambiguous_time"] or frappe.db.get_value(inbound.TIMED_RECEIPT,{"account_key":data["account_key"],
                "conference_invitation":invite.name,"conference_meal":child[0].name,"provider_epoch_ms":str(data["time"]),
                "status":"Held","reason":"ambiguous_same_time"},"name",for_update=True):
            return hold("ambiguous_same_time",scope)
        latest=_meal_last(conf,invite,child[0].name)
        if latest is not None and occurred<=latest:
            return hold("out_of_order" if occurred<latest else "ambiguous_same_time",scope)
        before=native._data(invite.answers,{}).get(child[0].name,"")
        answer="yes" if binding.choice=="DONGY" else "no"
        now=now_datetime()
        if now>=cutoff or native._state(conf,now)!=native.OPEN:return hold("evaluated_after_cutoff",scope)
        receipt=a.insert(inbound.TIMED_RECEIPT,base|scope|{"status":"Recorded","reason":"response_recorded",
            "evaluated_on":now,"processed_on":now,
            "before_response":d.canonical({child[0].name:before}),"after_response":d.canonical({child[0].name:answer})})
        native._save_answers(conf,invite,{child[0].name:answer},"Zalo OA",
            oa_witness={"actor":profile,"child":child[0].name,"occurred":occurred,"fetched":fetched,"receipt":base["receipt_key"]})
        return {"status":"recorded","reason":"response_recorded","receipt_id":receipt.name}
    except g.Hold as e:return hold(str(e),scope)

def apply_verified_action(data,actor,base,hold,parsed):
    b.private_worker()
    settings=prod.approved_settings()
    if (not settings or settings.transport!=g.MODE or prod.account_key(settings)!=data["account_key"]
            or settings.oa_id!=data["oa_id"] or not actor or actor.name!=data["expected_actor"]):
        return hold("gov_transport_unapproved")
    binding=b.lookup_action(parsed)
    profile=access.profile(actor.name,lock=True)
    if (not binding or not profile or not access.eligible(profile) or binding.actor_zalo!=profile.name
            or binding.account_key!=data["account_key"] or binding.recipient_hash!=g.digest(data["expected_uid"])):
        return hold("gov_action_not_authorized")
    # No button created merely as a planned intent is usable. Activation was
    # written atomically with the matching exact accepted confirmation step.
    stamp=binding.sent_epoch_ms or ""
    if (not binding.activated_on or not isinstance(binding.provider_message_hash,str)
            or not g.HEX.fullmatch(binding.provider_message_hash) or not isinstance(stamp,str)
            or not stamp.isascii() or not stamp.isdigit() or not g.epoch(int(stamp))
            or not g.epoch(data["time"]) or data["time"]<int(stamp)):
        return hold("gov_action_not_activated")
    if binding.scope_kind=="Event":
        return _event(data,actor,profile,base,hold,parsed,binding)
    if binding.scope_kind=="Meal":
        return _meal(data,profile,base,hold,parsed,binding)
    return hold("gov_choice_invalid")
