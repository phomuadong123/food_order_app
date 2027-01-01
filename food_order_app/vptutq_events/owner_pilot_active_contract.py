"""Private one-owner active OA V2 contract. No provider/runtime dependencies.
Exact signed native reservation is prerequisite. Separate primary and receipt/receive
signers; no production key in source. Active capacity is account-level, not a
reply-token or a billing ledger. No automatic resend, paid fallback or inferred ID.
"""
from dataclasses import dataclass
from datetime import timedelta
from . import owner_pilot_atomic_contract as p, government_reply_contract as g

PRIMARY_KEY=None
EVIDENCE_KEY=None
HOST_SHA=None
PRIMARY_SCHEMA="vptutq-owner-atomic-active-primary-v1"
FILE_SCHEMA="vptutq-owner-atomic-active-file-confirm-v1"
RECEIVE_SCHEMA="vptutq-owner-atomic-active-receive-v1"
ACCOUNT_URL="https://openapi.zalo.me/v2.0/oa/getoa"
QUOTA_URL="https://openapi.zalo.me/v2.0/oa/quota/message"
MESSAGE_URL="https://openapi.zalo.me/v2.0/oa/message"
UPLOAD_URL="https://openapi.zalo.me/v2.0/oa/upload/file"
CONVERSATION_URL="https://openapi.zalo.me/v2.0/oa/conversation"
PHASES=("invitation_file","confirmation","meal_reminder")
CHOICES={"confirmation":g.EVENT_CHOICES,"meal_reminder":g.MEAL_CHOICES}
BASE={"schema","pilot_key","reservation_digest","plan_sha","account_key","owner_name_hash","recipient_hash","proof_digest","host_sha"}
FIELDS=BASE|{"approval_sha","official_policy_sha","exclusive_writer_sha","file_sha","event_ref","meal_ref","valid_until","stages","no_paid_fallback","no_retry"}
FILE_FIELDS=BASE|{"file_sha","accepted_receipt_sha","evidence_sha","confirmed_on","valid_until","source"}
RECEIVE_FIELDS=BASE|{"dispatch_receipt_sha","accepted_receipts_sha","receive_until","approval_sha"}
# Large initial margin for the explicitly authorized own-account three-bubble test,
# not a monthly per-user cap. Recheck actual provider capacity before each bubble.
MIN_FREE_REMAIN=10
MAX_QUOTA_AGE_MS=5000
def ready():
    keys=(p.INTENT_SIGNER_PUBLIC_KEY_HEX,p.POST_CREATE_SIGNER_PUBLIC_KEY_HEX,PRIMARY_KEY,EVIDENCE_KEY)
    return p.hx(HOST_SHA)and all(p.hx(x)for x in keys) and len(set(keys))==len(keys)
def _base(m,r,e):
    return all(m[k]==v for k,v in {"pilot_key":r["pilot_key"],"reservation_digest":p.digest(e),
        "plan_sha":r["plan_sha"],"account_key":r["account_key"],"owner_name_hash":g.digest(r["owner_name"]),
        "recipient_hash":r["oa_uid_hash"],"proof_digest":r["proof_digest"],"host_sha":HOST_SHA}.items())
def _expiry(m,k,r,now):
    return now<p.exact_time(m[k])<=p.exact_time(r["valid_until"])
def primary(m,sig,r,e,now):
    try:
        return (ready() and type(m)is dict and set(m)==FIELDS and m["schema"]==PRIMARY_SCHEMA
            and p.validate_durable(e,now)==r and _base(m,r,e)and _expiry(m,"valid_until",r,now)
            and all(p.hx(m[k])for k in ("approval_sha","official_policy_sha","exclusive_writer_sha"))
            and m["file_sha"]==r["file_sha"] and m["event_ref"]==r["event"]["notice_ref"] and m["meal_ref"]==r["meal"]["notice_ref"]
            and m["stages"]==list(PHASES) and m["no_paid_fallback"]is True and m["no_retry"]is True
            and p.verifies(m,sig,PRIMARY_KEY))
    except (TypeError,ValueError,KeyError,AttributeError):return False
def confirm_file(m,sig,r,e,receipt,now):
    try:
        return (ready() and type(m)is dict and set(m)==FILE_FIELDS and m["schema"]==FILE_SCHEMA and _base(m,r,e)
            and p.validate_durable(e,now)==r and _expiry(m,"valid_until",r,now)
            and m["file_sha"]==r["file_sha"] and m["accepted_receipt_sha"]==p.digest(receipt)
            and receipt["phase"]==PHASES[0] and receipt["state"]=="accepted" and receipt["fee_alert"]is False
            and p.hx(m["evidence_sha"]) and m["source"] in ("owner_opened_exact_file","provider_exact_file_record")
            and p.exact_time(receipt["observed_on"],micros=True)<=p.exact_time(m["confirmed_on"],micros=True)<=now
            and p.verifies(m,sig,EVIDENCE_KEY))
    except (TypeError,ValueError,KeyError,AttributeError):return False
def receive(m,sig,r,e,dispatch_sha,accepted,now):
    try:
        return (ready() and type(m)is dict and set(m)==RECEIVE_FIELDS and m["schema"]==RECEIVE_SCHEMA and _base(m,r,e)
            and p.validate_durable(e,now)==r and _expiry(m,"receive_until",r,now) and m["dispatch_receipt_sha"]==dispatch_sha
            and p.hx(dispatch_sha) and m["accepted_receipts_sha"]==p.digest(accepted) and p.hx(m["approval_sha"])
            and len(accepted)==3 and all(x["phase"]==phase and x["state"]=="accepted" and x["fee_alert"]is False for x,phase in zip(accepted,PHASES))
            and p.verifies(m,sig,EVIDENCE_KEY))
    except (TypeError,ValueError,KeyError,AttributeError):return False

def _err(body):
    return body.get("error")if type(body)is dict and type(body.get("error"))is int else None
def verified_account(body,oa):
    if _err(body)!=0 or _fee_alert(body) or type(body.get("data"))is not dict:return False
    d=body["data"];ids=[g.uid(d[k])for k in ("oa_id","oaid")if k in d]
    return bool(ids)and all(i==oa for i in ids)and d.get("is_verified")is True and type(d.get("oa_type"))is int and d["oa_type"]==4
def quota(body):
    if _err(body)!=0 or _fee_alert(body) or type(body.get("data"))is not dict:return None
    d=body["data"];a,b=d.get("remain"),d.get("total")
    return (a,b)if d.get("type")=="active"and "message_id"not in d and type(a)is int and type(b)is int and 0<=a<=b else None
def file_message(uid,token):
    if g.uid(uid)!=uid or not isinstance(uid,str) or not isinstance(token,str) or not 1<=len(token)<=4096 or any(ord(c)<33 or ord(c)>126 for c in token):raise g.Hold("active_file_token")
    return {"recipient":{"user_id":uid},"message":{"attachment":{"type":"file","payload":{"token":token}}}}
def button_message(uid,message,resolve,phase):
    if not isinstance(uid,str)or g.uid(uid)!=uid or phase not in CHOICES:raise g.Hold("active_button_scope")
    actual=g.materialize_message(message,resolve,mode="oa.query.show")
    buttons=actual["attachment"]["payload"]["buttons"]
    if [x["title"]for x in buttons]!=[g.CHOICES[c]for c in CHOICES[phase]]:raise g.Hold("active_button_choice")
    return {"recipient":{"user_id":uid},"message":actual}
def upload_token(body):
    if _err(body)!=0 or _fee_alert(body) or type(body.get("data"))is not dict:return None
    token=body["data"].get("token")
    return token if isinstance(token,str)and 1<=len(token)<=4096 and all(33<=ord(x)<=126 for x in token)else None
def _fee_alert(body):
    # Unexpected explicit billing/paid/quota markers are a caution, not
    # interpreted as a charge. Even error0 must never trigger a replay.
    def check(x):
        if type(x)is dict:
            for k,v in x.items():
                if isinstance(k,str) and (k.lower()in {"fee","fees","price","cost","charge","charged","is_paid","paid","billing","balance","quota_type"} or k.lower().startswith(("billing_","charge_","paid_","fee_"))):return True
                if check(v):return True
        elif type(x)is list:return any(check(v)for v in x)
        return False
    return check(body)
@dataclass(frozen=True)
class Ack:
    state:str
    reason:str
    message_id:str|None=None
    fee_alert:bool=False
def ack(body,uid):
    # Provider accepted is independent of delivery, message ID and fee
    # accounting. Actual owner text error0 with undocumented shape delivered.
    code=_err(body);fee=_fee_alert(body)
    if code is None:return Ack("unknown","active_fee_marker_unexpected"if fee else "active_provider_outcome_unknown",fee_alert=fee)
    if code!=0:return Ack("rejected","active_fee_marker_unexpected"if fee else "active_provider_rejected",fee_alert=fee)
    d=body.get("data")
    if type(d)is dict and "user_id"in d and g.uid(d["user_id"])!=uid:
        return Ack("unknown","active_provider_recipient_conflict_fee_marker"if fee else "active_provider_recipient_conflict",fee_alert=fee)
    if "user_id"in body and g.uid(body["user_id"])!=uid:return Ack("unknown","active_provider_recipient_conflict_fee_marker"if fee else "active_provider_recipient_conflict",fee_alert=fee)
    mid=g.mid(d["message_id"])if type(d)is dict and set(d)=={"user_id","message_id"} and g.uid(d["user_id"])==uid else None
    return Ack("accepted","active_fee_marker_unexpected"if fee else "active_provider_accepted_unverified",mid,fee)
def next_phase(receipts,file_confirmed):
    # No claim on unknown, rejected, held or fee marker. Prior accepted file
    # additionally needs independent owner-open/typed exact readback.
    if type(receipts)is not list or len(receipts)>len(PHASES):return None
    for pos,receipt in enumerate(receipts):
        if type(receipt)is not dict or receipt.get("phase")!=PHASES[pos]or receipt.get("state")!="accepted"or receipt.get("fee_alert")is not False:return None
    if len(receipts)==len(PHASES)or (receipts and file_confirmed is not True):return None
    return PHASES[len(receipts)]

