"""Private VPTUTQ OA conversation reader with durable, fail-closed pagination.

Only separately approved production OA settings can invoke the fixed provider
adapter. All candidate users are actual guest-visible invitation mappings.
Per-message receipt/business response commit before checkpoint advance.
Offset pagination has bounded coverage: offset 0..90, count 10, exact overlap.
Drift/missing prior anchor/exhausted window is review, never claimed complete.
No public webhook, provider payload logging, real send or implicit replay.
"""
from collections import Counter
from datetime import date,datetime,timedelta
from hashlib import sha256
import json
import time
from uuid import uuid4

import frappe
from frappe.utils import get_datetime,now_datetime

from . import api as a
from . import domain as d
from . import identity
from . import event_service as events
from . import inbound, oa_identity

CHECKPOINT="VPTUTQ OA Poll Checkpoint"
RECEIPT=inbound.TIMED_RECEIPT
COUNT=10
STRIDE=5
MAX_OFFSET=90
MAX_RECIPIENTS=10
MAX_PAGES=3
POLL_BUDGET_SECONDS=45
LEASE_SECONDS=120
DEFAULT_TAIL_HOURS=24
MAX_TAIL_HOURS=168
FULL_RECONCILE_HOURS=6
PAGE_KEYS={"state","items","short","requested_epoch_ms","observed_epoch_ms"}
ITEM_KEYS={"message_id","src","from_id","to_id","time","type","message"}
PENDING_KEYS={"head","head_page","offset","overlap","floor","mode","boundary","anchor_seen"}


def _hash(value):
    return sha256(value.encode("utf-8")).hexdigest()


def _account(settings):
    return d.digest(["vptutq-oa-account-v1",settings.site,settings.config_name,settings.app_id,settings.oa_id])


def _tail_hours():
    value=frappe.conf.get("vptutq_event_notice_inbound_tail_hours",DEFAULT_TAIL_HOURS)
    if type(value) is not int or not 1<=value<=MAX_TAIL_HOURS:
        return None
    return value


def _candidates(account,now,tail,scope=None):
    # Include formerly guest-visible withdrawn invites within the bounded
    # recent event tail only for diagnostic holds; not an eligibility grant.
    from food_order_app import secure_oa
    secure=secure_oa.required(getattr(frappe,"conf",{}))
    # Unverified raw App identities cannot monopolize the bounded poll batch.
    # The exact locked actor check still runs before any conversation GET.
    proof="""AND (o.name IS NOT NULL OR EXISTS (
          SELECT 1 FROM `tabVPTUTQ OA Follower` h
          WHERE h.state='Historical' AND h.account_scope=%s
            AND h.oa_uid=u.zalo_id AND h.app_uid=u.zalo_id))""" if secure else ""
    params=(account,now-timedelta(hours=tail),scope)+((scope,) if secure else ())+(now,now,MAX_RECIPIENTS)
    rows=frappe.db.sql("""
        SELECT u.name,COALESCE(o.oa_uid,u.zalo_id) AS zalo_id,MIN(COALESCE(i.current_invitation_since,i.creation)) AS floor,
               c.last_polled_on
        FROM `tabVPTUTQ Event Guest` i
        JOIN `tabVPTUTQ Event` e ON e.name=i.event
        JOIN `tabZalo User Map` u ON u.name=i.zalo_user
        LEFT JOIN `tabVPTUTQ OA Follower` o ON o.linked_map=u.name AND o.state='Linked'
        LEFT JOIN `tabVPTUTQ OA Poll Checkpoint` c
          ON c.account_key=%s AND c.recipient_zalo=u.name AND c.recipient_uid_hash=SHA2(COALESCE(o.oa_uid,u.zalo_id),256) AND COALESCE(c.route_kind,'')<>'Government active event'
        WHERE i.guest_visible=1 AND e.ends_on>=%s AND u.oa_follower=1 AND COALESCE(u.zalo_id,'')<>''
          AND (o.name IS NULL OR (o.account_scope=%s AND o.app_uid=u.zalo_id))
          """+proof+"""
          AND (c.lease_until IS NULL OR c.lease_until<=%s)
          AND (c.next_poll_on IS NULL OR c.next_poll_on<=%s)
        GROUP BY u.name,COALESCE(o.oa_uid,u.zalo_id),c.last_polled_on
        ORDER BY c.last_polled_on ASC,u.name ASC LIMIT %s
    """,params,as_dict=True)
    frappe.db.rollback()
    return rows


def _government_candidates(account,now,tail,scope):
    """Only activated, current/recent exact action bindings, not all followers."""
    rows=frappe.db.sql("""
        SELECT u.name,COALESCE(o.oa_uid,u.zalo_id) AS zalo_id,MIN(b.issued_on) AS floor,c.last_polled_on
        FROM `tabVPTUTQ OA Action Binding` b
        JOIN `tabZalo User Map` u ON u.name=b.actor_zalo
        LEFT JOIN `tabVPTUTQ OA Follower` o ON o.linked_map=u.name AND o.state='Linked'
        LEFT JOIN `tabVPTUTQ OA Poll Checkpoint` c ON c.account_key=%s AND c.recipient_zalo=u.name
          AND c.recipient_uid_hash=SHA2(COALESCE(o.oa_uid,u.zalo_id),256) AND COALESCE(c.route_kind,'')<>'Government active event'
        WHERE b.account_key=%s AND b.activated_on IS NOT NULL AND b.cutoff>=%s
          AND b.recipient_hash=SHA2(COALESCE(o.oa_uid,u.zalo_id),256)
          AND u.oa_follower=1 AND COALESCE(u.zalo_id,'')<>''
          AND (o.name IS NULL OR (o.account_scope=%s AND o.app_uid=u.zalo_id))
          AND (o.name IS NOT NULL OR EXISTS (SELECT 1 FROM `tabVPTUTQ OA Follower` h
               WHERE h.state='Historical' AND h.account_scope=%s AND h.oa_uid=u.zalo_id AND h.app_uid=u.zalo_id))
          AND (c.lease_until IS NULL OR c.lease_until<=%s)
          AND (c.next_poll_on IS NULL OR c.next_poll_on<=%s)
        GROUP BY u.name,COALESCE(o.oa_uid,u.zalo_id),c.last_polled_on
        ORDER BY c.last_polled_on ASC,u.name ASC LIMIT %s
    """,(account,account,now-timedelta(hours=tail),scope,scope,now,now,MAX_RECIPIENTS),as_dict=True)
    frappe.db.rollback()
    return rows


def _actor(name,uid,account=None):
    return oa_identity.inbound_actor(name,uid,account=account)


CHECK_FIELDS=("name","cursor_key","account_key","recipient_zalo","recipient_uid_hash","last_full_on",
              "committed_floor","committed_head","pending_state","lease_key","lease_until","next_poll_on","state")


def _claim(account,candidate,tail,*,government=False,active_settings=None):
    if not isinstance(candidate.zalo_id,str) or len(candidate.zalo_id)>200:
        return None
    if active_settings is not None:
        from .government_active_receive import GeneralActiveReceiveAuthority
        actor=GeneralActiveReceiveAuthority(active_settings).actor(candidate.name,candidate.zalo_id,account)
    else:actor=_actor(candidate.name,candidate.zalo_id,account)
    if not actor:
        frappe.db.rollback();return None
    # Recheck the actual published-invitation scope after locking the actor,
    # not just an older candidate-list hint. A scope that disappeared cannot
    # start a provider conversation call.
    now=now_datetime()
    rows=frappe.db.sql("""
        SELECT MIN(COALESCE(i.current_invitation_since,i.creation))
        FROM `tabVPTUTQ Event Guest` i JOIN `tabVPTUTQ Event` e ON e.name=i.event
        WHERE i.zalo_user=%s AND i.guest_visible=1 AND e.ends_on>=%s
    """,(actor.name,now-timedelta(hours=tail)))
    floor=rows[0][0] if len(rows)==1 else None
    if active_settings is not None:
        scopes=frappe.db.sql("""SELECT MIN(active_attempted_epoch_ms) FROM `tabVPTUTQ OA Action Binding` WHERE account_key=%s AND actor_zalo=%s AND recipient_hash=%s AND active_accepted_on IS NOT NULL AND cutoff>=%s""",(account,actor.name,_hash(candidate.zalo_id),now-timedelta(hours=tail)))
        stamp=scopes[0][0] if len(scopes)==1 else None
        floor=inbound.epoch_local(int(stamp)) if isinstance(stamp,str)and stamp.isascii()and stamp.isdigit()else None
    elif government:
        scopes=frappe.db.sql("""SELECT MIN(issued_on) FROM `tabVPTUTQ OA Action Binding`
            WHERE account_key=%s AND actor_zalo=%s AND recipient_hash=%s AND activated_on IS NOT NULL AND cutoff>=%s""",
            (account,actor.name,_hash(candidate.zalo_id),now-timedelta(hours=tail)))
        extra=scopes[0][0] if len(scopes)==1 else None
        if extra is not None:floor=min(get_datetime(floor),get_datetime(extra)) if floor is not None else extra
    if floor is None:
        frappe.db.rollback();return None
    uid_hash=_hash(candidate.zalo_id)
    key=d.digest(["oa-active-event-checkpoint-v1"if active_settings is not None else "oa-inbound-checkpoint-v1",account,candidate.name,uid_hash])
    row=frappe.db.get_value(CHECKPOINT,{"cursor_key":key},CHECK_FIELDS,as_dict=True,for_update=True)
    if not row:
        values={"cursor_key":key,"account_key":account,"recipient_zalo":candidate.name,"recipient_uid_hash":uid_hash,"state":"Pending","pending_state":"{}"}
        if active_settings is not None:values["route_kind"]="Government active event"
        doc=a.insert(CHECKPOINT,values)
        row=frappe.db.get_value(CHECKPOINT,doc.name,CHECK_FIELDS,as_dict=True,for_update=True)
    if (not row or row.account_key!=account or row.recipient_zalo!=candidate.name or
            row.recipient_uid_hash!=uid_hash):
        frappe.db.rollback();return None
    now=now_datetime()
    if ((row.lease_until and get_datetime(row.lease_until)>now) or
            (row.next_poll_on and get_datetime(row.next_poll_on)>now)):
        frappe.db.rollback();return None
    lease=uuid4().hex
    frappe.db.set_value(CHECKPOINT,row.name,{"lease_key":lease,"lease_until":now+timedelta(seconds=LEASE_SECONDS),
        "state":"Polling","reason":None,"last_polled_on":now})
    frappe.db.commit()
    value=dict(row)|{"lease_key":lease,"uid":candidate.zalo_id,"floor":get_datetime(floor)}
    if active_settings is not None:value["active_settings"]=active_settings
    return value


def _locked(claim):
    # Consistent actor-map -> checkpoint -> event/invitation/receipt lock order.
    if claim.get("active_settings")is not None:
        from .government_active_receive import GeneralActiveReceiveAuthority
        actor=GeneralActiveReceiveAuthority(claim["active_settings"]).actor(claim["recipient_zalo"],claim["uid"],claim["account_key"])
    else:actor=_actor(claim["recipient_zalo"],claim["uid"],claim["account_key"])
    row=frappe.db.get_value(CHECKPOINT,claim["name"],CHECK_FIELDS,as_dict=True,for_update=True) if actor else None
    if (not row or row.account_key!=claim["account_key"] or row.cursor_key!=claim["cursor_key"] or
            row.recipient_uid_hash!=claim["recipient_uid_hash"] or row.lease_key!=claim["lease_key"] or
            not row.lease_until or get_datetime(row.lease_until)<=now_datetime()):
        frappe.db.rollback();return None
    return row


def _save(claim,values,*,release=False):
    if not _locked(claim):
        return False
    now=now_datetime()
    fields=dict(values)
    if release:
        fields.update(lease_key=None,lease_until=None)
    else:
        fields["lease_until"]=now+timedelta(seconds=LEASE_SECONDS)
    frappe.db.set_value(CHECKPOINT,claim["name"],fields)
    frappe.db.commit()
    return True


def _finish(claim,state,reason,*,pending=None,commit=None):
    if pending and pending.get("offset",0)==0:
        pending={}
    now=now_datetime()
    values={"state":state,"reason":reason,"next_poll_on":now+timedelta(minutes=10 if state=="Needs review" else 1)}
    if pending is not None:
        values["pending_state"]=d.canonical(pending)
    if commit is not None:
        values.update(committed_head=commit["head"] or None,committed_floor=claim["floor"],
                      pending_state="{}",last_completed_on=now)
        if commit["mode"]=="full":
            values["last_full_on"]=now
    return _save(claim,values,release=True)


def _page(raw):
    # No partial page, malformed row or unproven order can advance a cursor.
    if not isinstance(raw,dict) or set(raw)!=PAGE_KEYS or raw["state"]!="ok":
        return None
    items=raw["items"]
    if not isinstance(items,list) or len(items)>COUNT or type(raw["short"]) is not bool or raw["short"]!=(len(items)<COUNT):
        return None
    requested=inbound.epoch_local(raw["requested_epoch_ms"]);observed=inbound.epoch_local(raw["observed_epoch_ms"])
    if not requested or not observed or requested>observed:
        return None
    ids=set();hashes=[];previous=None
    for row in items:
        if (not isinstance(row,dict) or set(row)!=ITEM_KEYS or not inbound._message_id(row["message_id"]) or
                row["message_id"] in ids or type(row["src"]) is not int or row["src"] not in (0,1) or
                not inbound.canonical_uid(row["from_id"]) or not inbound.canonical_uid(row["to_id"]) or
                not isinstance(row["type"],str) or row["message"] is not None and not isinstance(row["message"],str) or
                not inbound.epoch_local(row["time"])):
            return None
        if previous is not None and row["time"]>previous:
            return None
        previous=row["time"];ids.add(row["message_id"])
        try:
            hashes.append(d.digest([row[k] for k in ("message_id","src","from_id","to_id","time","type","message")]))
        except (ValueError,TypeError,UnicodeError):
            return None
    return {"items":items,"hashes":hashes,"short":raw["short"],"requested":raw["requested_epoch_ms"],
            "observed":raw["observed_epoch_ms"],"head":_hash(items[0]["message_id"]) if items else "",
            "signature":d.digest(hashes)}


def _pending(raw):
    if not raw:return {}
    try:
        row=json.loads(raw)
        if row=={}:return row
        if (not isinstance(row,dict) or set(row)!=PENDING_KEYS or row["mode"] not in ("full","incremental") or
                type(row["offset"]) is not int or row["offset"] not in range(STRIDE,MAX_OFFSET+STRIDE+1,STRIDE) or
                type(row["anchor_seen"]) is not bool or
                not isinstance(row["overlap"],list) or len(row["overlap"])!=STRIDE or
                not all(isinstance(v,str) and inbound.HEX64.fullmatch(v) for v in row["overlap"]) or
                not isinstance(row["head"],str) or not inbound.HEX64.fullmatch(row["head"]) or
                not isinstance(row["head_page"],str) or not inbound.HEX64.fullmatch(row["head_page"]) or
                not isinstance(row["boundary"],str) or row["boundary"] and not inbound.HEX64.fullmatch(row["boundary"]) or
                not isinstance(row["floor"],str)):
            return None
        datetime.fromisoformat(row["floor"])
        return row
    except (ValueError,TypeError,KeyError):
        return None


def _new_scan(claim,page,now):
    # A periodic complete reconciliation scans to actual invitation floor or
    # provider end; no silent assumption that a stable head proves all older
    # rows unchanged. The provider API itself exposes only bounded offsets.
    last=claim.get("last_full_on");old_floor=claim.get("committed_floor")
    full=(not claim.get("committed_head") or not last or now-get_datetime(last)>=timedelta(hours=FULL_RECONCILE_HOURS)
          or old_floor and claim["floor"]<get_datetime(old_floor))
    return {"head":page["head"],"head_page":page["signature"],"offset":0,"overlap":[],
            "floor":str(claim["floor"]),"mode":"full" if full else "incremental",
            "boundary":claim.get("committed_head") or "","anchor_seen":False}


def _transition(scan,page,offset,floor):
    """Pure evidence only: next overlap position or completed/held proof."""
    seen_before=scan["anchor_seen"]
    seen=seen_before or bool(scan["boundary"] and any(_hash(r["message_id"])==scan["boundary"] for r in page["items"]))
    next_scan=dict(scan,anchor_seen=seen)
    if offset and (offset!=scan["offset"] or page["hashes"][:STRIDE]!=scan["overlap"]):
        return "hold","page_overlap_changed",scan
    reached_floor=bool(page["items"] and inbound.epoch_local(page["items"][-1]["time"])<floor)
    if reached_floor:
        # The stable, ordered scan traversed the complete current invitation
        # time range. Old out-of-scope anchors are not required below floor.
        return "complete","scope_floor_complete",next_scan
    if page["short"]:
        if scan["mode"]=="incremental" and scan["boundary"] and not seen:
            return "hold","previous_anchor_missing",next_scan
        return "complete","provider_window_complete",next_scan
    if scan["mode"]=="incremental" and seen_before:
        return "complete","previous_anchor_and_overlap",next_scan
    next_scan.update(offset=offset+STRIDE,overlap=page["hashes"][-STRIDE:])
    if offset>=MAX_OFFSET:
        return "hold","provider_window_exhausted",next_scan
    return "next",None,next_scan


def _response_bucket(message):
    code=inbound._message_code(message)
    if code:return code
    from .government_reply_contract import parse_action
    # Conservative: same sender/time across any Gov actions is ambiguous,
    # including different choices, even if opaque tokens differ.
    return "GOV_ACTION" if parse_action(message) is not None else None


def _process_rows(claim,settings,page,action,reason,approved):
    # Process oldest first within each observed page; out-of-order older
    # messages discovered on subsequent pages are still explicitly held by
    # the authoritative current response timestamp. No guessed chronology.
    results=Counter()
    eligible=lambda row: row["src"]==1 and inbound.epoch_local(row["time"])>=claim["floor"]
    # For equal actual provider timestamps, there is no documented ordering
    # between distinct messages. Mark same-code same-time collisions before
    # interpreting either; full-page boundary timestamps may have unseen
    # same-time rows, so a boundary-ambiguous candidate is held, never chosen.
    times=Counter((row["time"],_response_bucket(row["message"])) for row in page["items"] if eligible(row))
    # Nonterminal full page has exact five-row lookahead; defer overlap
    # tail until next page, preventing a same-timestamp boundary selection.
    if action=="next":
        head=page["items"][:STRIDE]
        # If a proven same-code/time collision straddles the stride, hold
        # BOTH visible peers now. Otherwise the tail's next-page view might
        # lose the held head and incorrectly reinterpret it as unique.
        collisions={(r["time"],_response_bucket(r["message"])) for r in head
                    if eligible(r) and _response_bucket(r["message"]) and
                    times[(r["time"],_response_bucket(r["message"]))]>1}
        tail_peers=[r for r in page["items"][STRIDE:] if eligible(r) and
                    (r["time"],_response_bucket(r["message"])) in collisions]
        process_items=head+tail_peers
    else:
        process_items=page["items"]
    for row in reversed(process_items):
        if not eligible(row):
            continue
        code=_response_bucket(row["message"])
        boundary=(not page["short"] and reason!="scope_floor_complete"
                  and row["time"]==page["items"][-1]["time"])
        ambiguous=bool(code and (times[(row["time"],code)]>1 or boundary))
        if approved()!=settings or not _locked(claim):
            return None
        envelope={"schema":"vptutq-oa-conversation-reply-v1","account_key":claim["account_key"],
            "expected_actor":claim["recipient_zalo"],"expected_uid":claim["uid"],"oa_id":settings.oa_id,
            "requested_epoch_ms":page["requested"],"observed_epoch_ms":page["observed"],"ambiguous_time":ambiguous,**row}
        if claim.get("active_settings")is not None:
            from .government_active_receive import GeneralActiveReceiveAuthority
            from .government_reply_contract import parse_action
            authority=GeneralActiveReceiveAuthority(settings)
            parsed=parse_action(row["message"])
            if authority.receive_action(envelope,parsed)is None and authority.recognized(envelope,parsed)is None:
                frappe.db.rollback();continue  # unrelated/foreign conversation, no receipt
            result=inbound._accept_timed(envelope,ordinary_active=authority)
        else:result=inbound.accept_verified(envelope,lambda verified:verified)
        state=result.get("status")
        if state not in ("recorded","held","duplicate","conflict"):
            frappe.db.rollback();return None
        frappe.db.commit()  # atomic receipt and any response, before checkpoint
        results[state]+=1
    return results


def active_page_failure_reason(raw):
    # Never persist provider text, row values, IDs, or arbitrary state strings.
    import re
    state=raw.get("state") if isinstance(raw,dict) else None
    fixed={"active_page_transport_exception","active_page_http_invalid","active_page_provider_envelope",
           "active_page_provider_error_range","active_page_provider_data_shape","active_page_provider_row_shape",
           "active_page_fee_marker","active_page_http_body_unavailable","active_page_row_not_object",
           "active_page_row_message_id","active_page_row_src","active_page_row_endpoint","active_page_row_time",
           "active_page_row_type","active_page_row_message_text","active_page_row_message_nontext"}
    if isinstance(state,str) and (state in fixed or re.fullmatch(r"active_page_http_[1-5][0-9]{2}",state)
           or re.fullmatch(r"active_page_provider_error_-?[0-9]{1,6}",state)
           or re.fullmatch(r"active_page_row_type_(?:outgoing|incoming)_(?:missing|null|nonstring|empty|long|whitespace|control|reserved|other)",state)):
        return state
    if state=="ok":
        items=raw.get("items")
        if isinstance(items,list) and all(isinstance(row,dict) and type(row.get("time"))is int for row in items) and any(items[i]["time"]>items[i-1]["time"] for i in range(1,len(items))):
            return "active_page_order_invalid"
        return "active_page_normalized_shape"
    return "active_page_unknown_shape"

def _poll(claim,settings,fetch,budget,approved):
    if not inbound.canonical_uid(claim["uid"]):
        _finish(claim,"Needs review","invalid_recipient");return Counter(poll_held=1)
    pending=_pending(claim.get("pending_state"))
    if pending is None:
        _finish(claim,"Needs review","checkpoint_invalid");return Counter(poll_held=1)
    results=Counter()
    page_reason="page_unavailable"
    active=claim.get("active_settings")is not None
    def read(offset):
        nonlocal page_reason
        page_reason="page_unavailable"
        if time.monotonic()>=budget or approved()!=settings or offset<0 or offset>MAX_OFFSET:
            if active:page_reason="active_page_cursor_guard"
            return None
        if not _save(claim,{}):
            if active:page_reason="active_page_claim_changed"
            return None
        raw=fetch(settings,claim["uid"],offset,count=COUNT)
        if active:
            diagnostic=active_page_failure_reason(raw)
            if diagnostic:page_reason=diagnostic
        page=_page(raw)
        if page and active and any((x["from_id"],x["to_id"])!=((claim["uid"],settings.oa_id)if x["src"]==1 else (settings.oa_id,claim["uid"]))for x in page["items"]):
            page_reason="active_page_peer_mismatch";return None
        return page
    page0=read(0)
    if page0 is None:
        _finish(claim,"Needs review",page_reason,pending=pending);return Counter(poll_held=1)
    if pending and pending["head"]==page0["head"] and pending["head_page"]==page0["signature"] and pending["floor"]==str(claim["floor"]):
        scan=pending
        if scan["offset"]>MAX_OFFSET:
            _finish(claim,"Needs review","provider_window_exhausted",pending=scan);return Counter(poll_held=1)
        offset=scan["offset"];page=None;used=1
    else:
        scan=_new_scan(claim,page0,now_datetime());offset=0;page=page0;used=1
    while used<=MAX_PAGES:
        if page is None:
            if used>=MAX_PAGES or time.monotonic()>=budget:
                _finish(claim,"Pending","bounded_continuation",pending=scan);return results
            page=read(offset);used+=1
            if page is None:
                _finish(claim,"Needs review",page_reason,pending=scan);results["poll_held"]+=1;return results
        # Confirm page continuity before any business interpretation from it.
        action,reason,next_scan=_transition(scan,page,offset,claim["floor"])
        if action=="hold" and reason=="page_overlap_changed":
            _finish(claim,"Needs review",reason,pending={});results["poll_held"]+=1;return results
        if approved()!=settings:
            _finish(claim,"Needs review","provider_configuration_changed",pending=scan);results["poll_held"]+=1;return results
        observed=_process_rows(claim,settings,page,action,reason,approved)
        if observed is None:
            _finish(claim,"Needs review","receipt_not_committed",pending=scan);results["poll_held"]+=1;return results
        results.update(observed)
        if observed["conflict"]:
            _finish(claim,"Needs review","conflicting_message",pending=scan);return results
        if action=="complete":
            if _finish(claim,"Complete",reason,commit=next_scan):results["poll_complete"]+=1
            else:results["poll_held"]+=1
            return results
        if action=="hold":
            _finish(claim,"Needs review",reason,pending=next_scan);results["poll_held"]+=1;return results
        if not _save(claim,{"pending_state":d.canonical(next_scan)}):
            return results
        scan=next_scan;offset=scan["offset"];page=None
    _finish(claim,"Pending","bounded_continuation",pending=scan)
    return results


def _scheduled_active_event_inbound(settings):
    from .government_active_event_policy import policy,MODE
    from .government_active_receive import candidates,GeneralActiveReceiveAuthority
    from .government_active_event_wire import Wire
    from .production_oa import approved_settings,_token,account_key
    try:
        tail=_tail_hours()
        if settings.transport!=MODE or not policy(frappe,settings)or tail is None or frappe.db.get_single_value("System Settings","time_zone")!="Asia/Ho_Chi_Minh":
            frappe.db.rollback();return {"inbound_enabled":False,"provider_calls":0}
        budget=time.monotonic()+POLL_BUDGET_SECONDS;counts=Counter();account=account_key(settings)
        rows=candidates(settings,now_datetime(),tail,MAX_RECIPIENTS)
    except Exception:
        frappe.db.rollback();return {"inbound_enabled":False,"provider_calls":0}
    for candidate in rows:
        claim=None
        try:
            if time.monotonic()>=budget or approved_settings()!=settings:break
            claim=_claim(account,candidate,tail,active_settings=settings)
            if not claim:continue
            token=_token(settings)
            if not token:_finish(claim,"Needs review","provider_credential_unavailable");continue
            authority=GeneralActiveReceiveAuthority(settings)
            def current(secret):
                try:return bool(authority.actor(candidate.name,candidate.zalo_id,account)and _locked(claim)and _token(settings)==secret)
                except Exception:return False
                finally:frappe.db.rollback()
            with Wire(frappe,settings,token,candidate.zalo_id,"receive",current)as obj:
                if not obj.account():_finish(claim,"Needs review","provider_account_unverified");continue
                counts.update(_poll(claim,settings,lambda s,u,offset,count:obj.page(offset,count),budget,approved_settings))
        except Exception:
            frappe.db.rollback()
            if claim:
                try:_finish(claim,"Needs review","poll_interrupted")
                except Exception:frappe.db.rollback()
            counts["interrupted"]+=1
    return {"inbound_enabled":True,"mode":MODE,"outcomes":dict(counts)}

def scheduled_inbound():
    """Private scheduled VPTUTQ job; disabled before any credential/client."""
    from .production_oa import approved_settings,conversation_page
    try:settings=approved_settings()
    except Exception:
        frappe.db.rollback();return {"inbound_enabled":False,"reason":"provider_configuration_unavailable","provider_calls":0}
    if settings is None:
        return {"inbound_enabled":False,"provider_calls":0}
    if settings.transport=="zalo-v2-government-active-events":return _scheduled_active_event_inbound(settings)
    account_probe_calls=0
    try:
        tail=_tail_hours()
        if tail is None or frappe.db.get_single_value("System Settings","time_zone")!="Asia/Ho_Chi_Minh":
            frappe.db.rollback();return {"inbound_enabled":False,"reason":"poll_scope_unavailable","provider_calls":0}
        frappe.db.rollback()
        budget=time.monotonic()+POLL_BUDGET_SECONDS;counts=Counter();account=_account(settings)
        government=getattr(settings,"transport","zalo-v2")=="zalo-v2-government-reply"
        if government:
            from .government_worker import FixedGovHttp,g
            from .production_oa import _token
            import requests
            token=_token(settings)
            if not token:raise ValueError("Gov account unavailable")
            with requests.Session() as session:
                http=FixedGovHttp(session,settings,token)
                try:result,_=http("GET",g.ACCOUNT_URL)
                finally:account_probe_calls=http.calls
            if not g.same_account(result,settings.oa_id):raise ValueError("Gov account mismatch")
        candidates=_candidates(account,now_datetime(),tail,oa_identity.follower_scope(settings))
        if government:
            candidates=list(candidates)+list(_government_candidates(account,now_datetime(),tail,oa_identity.follower_scope(settings)))
            merged={}
            for row in candidates:
                # Current actor check later holds any identity collision; do
                # not select one of two different OA addresses silently.
                key=(row.name,row.zalo_id)
                merged[key]=row
            candidates=sorted(merged.values(),key=lambda r:(r.last_polled_on or datetime.min,r.name,r.zalo_id))[:MAX_RECIPIENTS]
    except Exception:
        # No conversation reads occurred yet, but the exact account probe may
        # have invoked the wire and then failed or returned a mismatch.
        frappe.db.rollback();return {"inbound_enabled":False,"reason":"poll_scope_unavailable","provider_calls":account_probe_calls}
    for candidate in candidates:
        claim=None
        try:
            if time.monotonic()>=budget or approved_settings()!=settings:
                break
            claim=_claim(account,candidate,tail,government=True) if government else _claim(account,candidate,tail)
            if claim:
                counts.update(_poll(claim,settings,conversation_page,budget,approved_settings))
        except Exception:
            # A previously committed receipt remains authoritative. Never
            # reset response/receipt or advance an unproven cursor on error.
            frappe.db.rollback()
            if claim:
                try:_finish(claim,"Needs review","poll_interrupted")
                except Exception:frappe.db.rollback()
            counts["interrupted"]+=1
    result={"inbound_enabled":True,"outcomes":dict(counts)}
    if government:result["account_probe_calls"]=account_probe_calls  # excludes later conversation-page reads
    return result


def _date_bound(value):
    if value in ("",None):return None
    if not isinstance(value,str):a.fail("Ngày lọc không hợp lệ.")
    try:
        result=date.fromisoformat(value)
        if result.isoformat()!=value:raise ValueError()
        return result
    except ValueError:a.fail("Ngày lọc không hợp lệ.")


@frappe.whitelist(allow_guest=True,methods=["GET"])
def event_inbound_logs(event_id,page=1,page_size=25,search="",status="all",start="",end=""):
    """Known event only, existing event business Admin read role, no raw OA ID."""
    identity.read_user(admin_only=True)
    doc=events._event(event_id)
    page,size,offset=a.checked(d.pagination,page,page_size)
    needle=a.checked(d.like_term,search)
    if status not in ("all","Recorded","Held"):a.fail("Trạng thái lọc không hợp lệ.")
    first,last=_date_bound(start),_date_bound(end)
    if first and last and first>last:a.fail("Khoảng thời gian lọc không hợp lệ.")
    where=["r.event=%s","r.invitation IS NOT NULL","(r.guest_name LIKE %s ESCAPE '!' OR r.event_code LIKE %s ESCAPE '!' OR COALESCE(r.command_text,'') LIKE %s ESCAPE '!')"]
    args=[doc.name,needle,needle,needle]
    if status!="all":where.append("r.status=%s");args.append(status)
    if first:where.append("r.evaluated_on>=%s");args.append(first.isoformat())
    if last:
        try:after=(last+timedelta(days=1)).isoformat()
        except OverflowError:a.fail("Ngày lọc không hợp lệ.")
        where.append("r.evaluated_on<%s");args.append(after)
    # Verify the retained event/invitation/actor relation, including withdrawn
    # historic invites. Never associate unscoped diagnostics with an event.
    rows,pager=a.sql_page("""
        SELECT r.name,r.receipt_key,r.guest_name,r.event_code,r.provider_occurred_on,
            r.provider_epoch_ms,r.fetched_on,r.evaluated_on,r.processed_on,r.command_text,
            r.response_state,r.substitute_name,r.substitute_organization,r.status,r.reason,
            r.before_response,r.after_response
        FROM `tabVPTUTQ OA Inbound Receipt` r
        JOIN `tabVPTUTQ Event Guest` i ON i.name=r.invitation AND i.event=r.event AND i.zalo_user=r.actor_zalo
        WHERE """+" AND ".join(where)+" ORDER BY r.evaluated_on DESC,r.name DESC",
        args,page,size)
    items=[{"id":r.name,"message_ref":r.receipt_key,"guest_name":r.guest_name,"event_code":r.event_code,
        "provider_occurred_on":str(r.provider_occurred_on or ""),"provider_epoch_ms":r.provider_epoch_ms or "",
        "fetched_on":str(r.fetched_on or ""),"evaluated_on":str(r.evaluated_on),"processed_on":str(r.processed_on or ""),
        "command_text":r.command_text or "","response_state":r.response_state or "",
        "substitute_name":r.substitute_name or "","substitute_organization":r.substitute_organization or "",
        "status":r.status,"reason":r.reason,"before_response":json.loads(r.before_response) if r.before_response else None,
        "after_response":json.loads(r.after_response) if r.after_response else None} for r in rows]
    return dict(pager,items=items)
