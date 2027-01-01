"""Version-aware private atomic V2 workflow, using the existing V1 native
provider workers only after separate signed qualification/primary/receive
authority. No public endpoint, no provider in this module.
"""
from datetime import datetime,timedelta
from hashlib import sha256
import json
from . import owner_pilot_atomic_contract as p,owner_pilot_reservation as v1
QUALIFY_HOST_CONTRACT_SHA=None
QUALIFY_READ_SIGNER_PUBLIC_KEY_HEX=None
QUALIFY_RECEIPT_SIGNER_PUBLIC_KEY_HEX=None
READ_SCHEMA="vptutq-owner-atomic-qualification-read-v2"
QUALIFIED_SCHEMA="vptutq-owner-atomic-qualified-contexts-v2"
READ_FIELDS={"schema","pilot_key","plan_sha","reservation_digest","account_key","owner_name_hash","recipient_hash","proof_digest",
             "event_ref","meal_ref","read_until","host_contract_sha","approval_ref_sha","read_nonce"}
QUAL_FIELDS={"schema","pilot_key","plan_sha","reservation_digest","account_key","owner_name_hash","recipient_hash","proof_digest",
             "qualification_grant_sha","host_contract_sha","qualified_until","contexts","wire_ledger_sha","wire_reads","no_native_write","no_send"}

def atomic_ready():
    return (p.hx(p.HOST_CONTRACT_SHA)and p.hx(p.INTENT_SIGNER_PUBLIC_KEY_HEX)and p.hx(p.POST_CREATE_SIGNER_PUBLIC_KEY_HEX)
            and p.INTENT_SIGNER_PUBLIC_KEY_HEX!=p.POST_CREATE_SIGNER_PUBLIC_KEY_HEX)
def qualifies_ready():
    keys=(p.INTENT_SIGNER_PUBLIC_KEY_HEX,p.POST_CREATE_SIGNER_PUBLIC_KEY_HEX,QUALIFY_READ_SIGNER_PUBLIC_KEY_HEX,QUALIFY_RECEIPT_SIGNER_PUBLIC_KEY_HEX)
    return atomic_ready()and p.hx(QUALIFY_HOST_CONTRACT_SHA)and all(p.hx(k)for k in keys)and len(set(keys))==4
def decode(value,signature,now):
    """Only V2 envelopes accepted here; V1 native callers remain exact."""
    if not atomic_ready():return None
    try:
        e=json.loads(value)
        if type(e)is not dict or e.get("schema")!=p.ENVELOPE_SCHEMA or p.canonical(e).decode("utf8")!=value or e.get("post_signature")!=signature:return None
        r=p.validate_durable(e,now)
        return (r,e)if r else None
    except (TypeError,ValueError,AttributeError):return None
def projection_valid(r,now):
    # Pure structural check only, never substitute for decode/actual native
    # envelope, owner proof and object/File preflight.
    try:
        if type(r)is not dict or set(r)!=p.V2_FIELDS or r["schema"]!=p.RESERVATION_SCHEMA or not p.common_valid(r):return False
        if not all(p.hx(r[k])for k in ("plan_sha","file_sha","body_sha","file_name_sha","intent_signature_sha","auth_session_sha","host_contract_sha","witness_sha")) or not p.exact_uuid(r["request_id"]):return False
        a=p.exact_time(r["reserved_at"]);b=p.exact_time(r["valid_until"])
        return (a<=now<b<=a+timedelta(hours=2)and all(p.valid_child(r[tag],tag,a,now,b)for tag in("event","meal"))
                and all(r["event"][k]!=r["meal"][k]for k in ("notice_ref","notice_key","purpose_key","request_text_sha","invitation_id")))
    except (TypeError,ValueError,KeyError,AttributeError,OverflowError):return False
def verifier_fields(e,r):
    from . import owner_pilot_atomic_native as n
    a=n._reservation_values(e,r)
    return {k:a[k]for k in ("reservation_verifier_pub","reservation_verifier_digest")}
def record_matches(row,r,e,now):
    """Exact durable signature+envelope+row identity; lifecycle state checked
    by the caller separately. Stored key is not a caller-supplied verifier."""
    if not row or p.validate_durable(e,now)!=r:return False
    try:
        if (row.get("reservation_manifest")!=p.canonical(e).decode()or row.get("reservation_signature")!=e["post_signature"]
           or row.get("reservation_digest")!=p.digest(e)or row.get("pilot_key")!=r["pilot_key"]or row.get("plan_sha")!=r["plan_sha"]
           or row.get("actor_zalo")!=r["owner_name"]or row.get("reserved_until")!=p.exact_time(r["valid_until"])):return False
        return all(row.get(k)==v for k,v in verifier_fields(e,r).items())
    except (TypeError,KeyError,AttributeError,ValueError):return False
def gate(fr,r,e,phase,now):
    """Exact V2 current native owner/secure account, no mutation."""
    from . import owner_pilot_atomic_native as n,owner_pilot_reservation_native as reserve
    from food_order_app import secure_oa
    if phase not in ("Reserved","Prepared")or not reserve.private(fr)or p.validate_durable(e,now)!=r:return None
    try:
        i=e["intent"];cfg=n._current_nonsecret_scope(fr,i,p.exact_time(r["reserved_at"]))
        if not secure_oa.matches(fr,cfg):return None
        owner,recipient=n._locked_owner(fr,i,now,cfg)
        return cfg,owner,recipient
    except (n.Hold,TypeError,ValueError,KeyError,AttributeError):return None
def preflight(fr,r,e,phase,now,*,dispatch_record=None):
    """Exact current V2 object/File/notice projection. For Dispatching, only
    zero-attempt refs may remain reserved under a signed current primary."""
    from . import owner_pilot_atomic_native as n,owner_pilot_reservation_native as reserve,government_reply_contract as g,event_notifications as notices
    if phase=="Dispatching":
        if not dispatch_record or not record_matches(dispatch_record,r,e,now)or not reserve._dispatch_claim_valid(dispatch_record,r,now):return ()
    elif phase not in ("Reserved","Prepared"):return ()
    current=gate(fr,r,e,"Prepared"if phase=="Dispatching"else phase,now)
    if current is None:return ()
    cfg,owner,recipient=current;zero=[]
    try:
        actual=n._project_objects(fr,r["event"]["object_id"],owner,recipient,cfg,e["intent"],p.exact_time(r["reserved_at"]),now,phase=phase,zero_refs=zero)
        if any(actual[k]!=e["witness"][k]for k in actual):return ()
        return tuple(zero)
    except (n.Hold,TypeError,ValueError,KeyError,AttributeError,g.Hold,notices.Hold):return ()
def _base(v,r,e):
    return all(v[k]==x for k,x in {
      "pilot_key":r["pilot_key"],"plan_sha":r["plan_sha"],"reservation_digest":p.digest(e),
      "account_key":r["account_key"],"owner_name_hash":sha256(r["owner_name"].encode()).hexdigest(),
      "recipient_hash":r["oa_uid_hash"],"proof_digest":r["proof_digest"]}.items())
def read_grant_valid(m,sig,r,e,now):
    try:
        return (qualifies_ready()and type(m)is dict and set(m)==READ_FIELDS and m["schema"]==READ_SCHEMA
          and m["host_contract_sha"]==QUALIFY_HOST_CONTRACT_SHA and p.hx(m["approval_ref_sha"])and p.hx(m["read_nonce"])
          and p.validate_durable(e,now)==r and _base(m,r,e)
          and m["event_ref"]==r["event"]["notice_ref"]and m["meal_ref"]==r["meal"]["notice_ref"]
          and now<p.exact_time(m["read_until"])<=min(p.exact_time(r["valid_until"]),now+timedelta(minutes=15))
          and p.verifies(m,sig,QUALIFY_READ_SIGNER_PUBLIC_KEY_HEX))
    except (ValueError,TypeError,KeyError,AttributeError):return False
def qualified_projection(m,r,e,contexts,now,*,wire_ledger_sha,wire_reads):
    until=min(p.exact_time(m["read_until"]),p.exact_time(r["valid_until"]))
    return {"schema":QUALIFIED_SCHEMA,**{k:m[k]for k in ("pilot_key","plan_sha","reservation_digest","account_key","owner_name_hash","recipient_hash","proof_digest","host_contract_sha")},
        "qualification_grant_sha":p.digest(m),"qualified_until":until.isoformat(timespec="seconds"),"contexts":contexts,"wire_ledger_sha":wire_ledger_sha,"wire_reads":wire_reads,"no_native_write":True,"no_send":True}
def contexts_match(r,primary,contexts,now):
    try:
        if not projection_valid(r,now)or type(primary)is not dict or type(contexts)is not dict or set(contexts)!={"event","meal"}:return False
        if any(primary[k]!=r[k]or type(primary[k])is not type(r[k])for k in v1.OWNER)or not now<p.exact_time(primary["valid_until"])<=p.exact_time(r["valid_until"]):return False
        chosen=[]
        for tag in ("event","meal"):
            c=r[tag];a=primary[tag];ctx=contexts[tag]
            if any(a[k]!=c[k]for k in v1.SHARED)or not p.hx(a["incoming_hash"]):return False
            required={"account_key","owner_name_hash","recipient_hash","purpose_key","incoming_hash","request_text_sha","provider_occurred","provider_observed"}
            if type(ctx)is not dict or set(ctx)!=required or any(ctx[k]!=x for k,x in {"account_key":r["account_key"],"owner_name_hash":sha256(r["owner_name"].encode()).hexdigest(),"recipient_hash":r["oa_uid_hash"],"purpose_key":c["purpose_key"],"incoming_hash":a["incoming_hash"],"request_text_sha":c["request_text_sha"]}.items()):return False
            occurred=p.exact_time(ctx["provider_occurred"],micros=True);observed=p.exact_time(ctx["provider_observed"],micros=True)
            if not max(p.exact_time(c["activation"],micros=True),p.exact_time(c["due"],micros=True))<=occurred<=observed<=now or now-occurred>timedelta(hours=48)or not occurred<p.exact_time(c["cutoff"]):return False
            chosen.append(a["incoming_hash"])
        return len(set(chosen))==2
    except (ValueError,TypeError,KeyError,AttributeError,OverflowError):return False
def qualified_receipt_valid(q,sig,r,e,primary,now):
    from . import owner_pilot_native_entry as primary_entry
    try:
        return (qualifies_ready()and p.hx(primary_entry.SIGNER_PUBLIC_KEY_HEX)
          and primary_entry.SIGNER_PUBLIC_KEY_HEX not in (p.INTENT_SIGNER_PUBLIC_KEY_HEX,p.POST_CREATE_SIGNER_PUBLIC_KEY_HEX,QUALIFY_READ_SIGNER_PUBLIC_KEY_HEX,QUALIFY_RECEIPT_SIGNER_PUBLIC_KEY_HEX)and type(q)is dict and set(q)==QUAL_FIELDS and q["schema"]==QUALIFIED_SCHEMA
          and q["host_contract_sha"]==QUALIFY_HOST_CONTRACT_SHA and p.hx(q["qualification_grant_sha"])and p.hx(q["wire_ledger_sha"])and type(q["wire_reads"])is int and 2<=q["wire_reads"]<=6
          and q["no_native_write"]is True and q["no_send"]is True and p.validate_durable(e,now)==r and _base(q,r,e)
          and now<p.exact_time(q["qualified_until"])<=p.exact_time(r["valid_until"])
          and primary["approval_ref_sha"]==p.digest(q)and p.exact_time(primary["valid_until"])<=p.exact_time(q["qualified_until"])
          and contexts_match(r,primary,q["contexts"],now)and p.verifies(q,sig,QUALIFY_RECEIPT_SIGNER_PUBLIC_KEY_HEX))
    except (ValueError,TypeError,KeyError,AttributeError):return False

