"""Two signed atomic creation/reservation v2 contract.
Native authenticated entry and one-use controller are separate. Default signer
keys/host remain deliberately unavailable until independent custody/QA.
The witness must originate from actual locked native rows.
"""
from datetime import datetime,timedelta
from hashlib import sha256
import json,re,uuid
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from food_order_app.vptutq_events import domain as d, government_reply_contract as g, owner_pilot_reservation as v1
INTENT_SCHEMA="vptutq-owner-oa-pilot-atomic-intent-v1"
RESERVATION_SCHEMA="vptutq-owner-oa-pilot-reservation-atomic-v2"
INTENT_SIGNER_PUBLIC_KEY_HEX=None
POST_CREATE_SIGNER_PUBLIC_KEY_HEX=None
HOST_CONTRACT_SHA=None
ENVELOPE_SCHEMA="vptutq-owner-oa-pilot-atomic-envelope-v2"
COMMON=("pilot_key","owner_name","app_uid_hash","oa_uid_hash","account_scope","account_key","oa_account_hash","membership_provenance_sha","legacy_follower_flag","observation","proof_key","proof_digest","approval_ref_sha")
INTENT_FIELDS=set(COMMON)|{"schema","request_id","body_sha","file_sha","file_name_sha","file_bytes","issued_at","intent_until","proof_expires","official_expires","approval_expires","host_contract_sha"}
V2_FIELDS=set(v1.ROOT)|{"request_id","body_sha","file_name_sha","file_bytes","intent_signature_sha","auth_session_sha","host_contract_sha","witness_sha"}
WITNESS_FIELDS={"schema","common","request_id","body_sha","file_sha","file_name_sha","file_bytes","auth_session_sha","auth_session_expires","host_contract_sha","event","meal","reserved_at","event_creation","event_notice_creation","meal_notice_creation","actual_notice_counts","proof_expires","official_expires","approval_expires"}
HEX=re.compile(r'[0-9a-f]{64}\Z',re.ASCII)
SIG=re.compile(r'[0-9a-f]{128}\Z',re.ASCII)
def canonical(value):
 return json.dumps(value,sort_keys=True,separators=(",",":"),ensure_ascii=False,allow_nan=False).encode("utf8")
def digest(value):return sha256(canonical(value)).hexdigest()
def byte_sha(value):return sha256(value).hexdigest()
def hx(value):return type(value)is str and bool(HEX.fullmatch(value))
def signature(value):return type(value)is str and bool(SIG.fullmatch(value))
def exact_time(value, *, micros=False):
 if type(value)is not str:raise ValueError('exact_site_time')
 dt=datetime.fromisoformat(value)
 if dt.tzinfo is not None or dt.isoformat(timespec='microseconds' if micros else 'seconds')!=value:raise ValueError('exact_site_time')
 return dt
def exact_uuid(value):
 if type(value)is not str:return False
 try:q=uuid.UUID(value);return q.version==4 and str(q)==value
 except ValueError:return False
def common_valid(i):
 return all(hx(i[k])for k in COMMON if k not in ("owner_name","observation","legacy_follower_flag")) and v1.name(i["owner_name"]) and v1.name(i["observation"]) and type(i["legacy_follower_flag"])is int and i["legacy_follower_flag"]==0
def semantic_body_ok(body,owner,file):
 if type(body)is not dict or set(body) not in ({"metadata","response_deadline","guest_ids","notify_ids","milestones","request_id","meals"},{"metadata","response_deadline","guest_ids","notify_ids","milestones","request_id","meals","organizer_agency"}):return False
 if not exact_uuid(body["request_id"]) or body["guest_ids"]!=[owner] or body["notify_ids"]!=[owner]:return False
 if type(body["milestones"])is not dict or set(body["milestones"])!=set(d.MILESTONES) or any(type(v)is not bool or v!=(k=="creation")for k,v in body["milestones"].items()):return False
 if type(body["meals"])is not list or len(body["meals"])!=1:return False
 meal=body["meals"][0]
 if type(meal)is not dict or set(meal)!=set(d.MEAL_FIELDS) or meal["guest_ids"]!=[owner]or meal["notify_ids"]!=[owner] or type(meal["notify_times"])is not list or len(meal["notify_times"])!=1 or meal["open_registration"]is not True:return False
 if type(file)is not tuple or len(file)!=2 or type(file[0])is not str or not file[0].lower().endswith(".pdf")or not g.valid_file(*file):return False
 # Additional restrictive pilot input check only; original event/meal native body still runs in full.
 raw=body["metadata"]
 if "organizer_agency" in body:
  if type(raw)is not dict:return False
  raw=dict(raw);raw["organizer"]=d.identifier(body["organizer_agency"])
 em=d.event_metadata(raw);mm=d.meal_metadata(meal,[owner])
 cut=d.local_datetime(body["response_deadline"]);end=d.local_datetime(em["ends_on"])
 mc=d.local_datetime(mm["deadline"]);due=d.local_datetime(mm["notify_times"][0])
 return cut<=end and due<mc and d.local_datetime(mm["meal_ends_on"])>=mc
def validate_intent(i,body,file,now):
 try:
  if type(i)is not dict or set(i)!=INTENT_FIELDS or i["schema"]!=INTENT_SCHEMA or type(now)is not datetime or now.tzinfo is not None or not common_valid(i):return False
  if not all(hx(i[k])for k in ("body_sha","file_sha","file_name_sha","host_contract_sha")) or type(i["file_bytes"])is not int or not 0<i["file_bytes"]<=g.MAX_FILE or not exact_uuid(i["request_id"]):return False
  if not semantic_body_ok(body,i["owner_name"],file)or i["request_id"]!=body["request_id"] or digest(body)!=i["body_sha"] or byte_sha(file[1])!=i["file_sha"] or byte_sha(file[0].encode("utf8"))!=i["file_name_sha"] or len(file[1])!=i["file_bytes"]:return False
  issued=exact_time(i["issued_at"]);limit=exact_time(i["intent_until"])
  cap=min(issued+timedelta(hours=2),exact_time(i["proof_expires"],micros=True),exact_time(i["official_expires"],micros=True),exact_time(i["approval_expires"],micros=True),d.local_datetime(body["response_deadline"]),d.local_datetime(body["metadata"]["ends_on"]),d.local_datetime(body["meals"][0]["deadline"]),d.local_datetime(body["meals"][0]["meal_ends_on"])).replace(microsecond=0)
  return issued<=now<limit==cap and now<d.local_datetime(body["meals"][0]["notify_times"][0])<cap
 except (TypeError,ValueError,KeyError,AttributeError,OverflowError,d.Invalid,g.Hold):return False
def verifies(value,sig,pub):
 if not hx(pub)or not signature(sig):return False
 try:Ed25519PublicKey.from_public_bytes(bytes.fromhex(pub)).verify(bytes.fromhex(sig),canonical(value));return True
 except Exception:return False
def verify_intent(i,body,file,sig,pub,now):return validate_intent(i,body,file,now) and verifies(i,sig,pub)
def valid_child(c,tag,reserved,now,until):
 table='VPTUTQ Event Notice' if tag=='event' else 'VPTUTQ Meal Notice'
 if type(c)is not dict or set(c)!=v1.CHILD or type(c["notice_ref"])is not list or len(c["notice_ref"])!=2 or c["notice_ref"][0]!=table or not v1.name(c["notice_ref"][1])or not all(v1.name(c[k])for k in ("object_id","invitation_id"))or not all(hx(c[k])for k in ("notice_key","response_epoch","purpose_key","request_text_sha")):return False
 if (tag=='event'and c["child_id"]is not None)or(tag=='meal'and not v1.name(c["child_id"])):return False
 a=exact_time(c["activation"],micros=True);due=exact_time(c["due"],micros=True);cut=exact_time(c["cutoff"])
 # V2 ONLY permits native creation due to precede actual invitation activation;
 # V1 remains unchanged. Actual equality to event.creation is checked separately.
 order=(reserved<=due<=a<cut)if tag=='event'else(reserved<=a<=due<cut)
 return order and now<cut and until<=cut
def validate_bound_manifest(i,intent_sig,r,w,body,file,now):
 """Pure consistency only; never accept caller-generated witness as native authority."""
 try:
  if not validate_intent(i,body,file,now) or not signature(intent_sig) or type(r)is not dict or set(r)!=V2_FIELDS or r["schema"]!=RESERVATION_SCHEMA or type(w)is not dict or set(w)!=WITNESS_FIELDS or w["schema"]!="vptutq-owner-atomic-locked-native-witness-v1":return False
  if not common_valid(r) or canonical(w["common"])!=canonical({k:i[k]for k in COMMON}) or any(type(r[k])is not type(i[k])or r[k]!=i[k]for k in COMMON):return False
  if r["plan_sha"]!=digest(i)or r["intent_signature_sha"]!=byte_sha(bytes.fromhex(intent_sig)):return False
  for k in ("request_id","body_sha","file_sha","file_name_sha","file_bytes"):
   if type(w[k])is not type(i[k])or type(r[k])is not type(i[k])or w[k]!=i[k]or r[k]!=i[k]:return False
  for k in ("auth_session_sha","host_contract_sha"):
   if not hx(w[k])or r[k]!=w[k]:return False
  if r["host_contract_sha"]!=i["host_contract_sha"] or r["witness_sha"]!=digest(w):return False
  for k in ("proof_expires","official_expires","approval_expires"):
   if w[k]!=i[k]:return False
  if canonical(w["actual_notice_counts"])!=canonical({"event_guest_reserved":1,"event_creator_ordinary":1,"meal_reserved":1}):return False
  reserved=exact_time(r["reserved_at"]);until=exact_time(r["valid_until"])
  if w["reserved_at"]!=r["reserved_at"]:return False
  if not exact_time(i["issued_at"])<=reserved<=now<until<=reserved+timedelta(hours=2):return False
  cap=min(exact_time(i["intent_until"]),exact_time(w["auth_session_expires"],micros=True),exact_time(r["event"]["cutoff"]),exact_time(r["meal"]["cutoff"]),reserved+timedelta(hours=2)).replace(microsecond=0)
  if until!=cap:return False
  if not all(type(w[tag])is dict and canonical(w[tag])==canonical(r[tag])and valid_child(r[tag],tag,reserved,now,until)for tag in ("event","meal")):return False
  ec=exact_time(w["event_creation"],micros=True);en=exact_time(w["event_notice_creation"],micros=True);mn=exact_time(w["meal_notice_creation"],micros=True)
  ea=exact_time(r["event"]["activation"],micros=True);ed=exact_time(r["event"]["due"],micros=True);ma=exact_time(r["meal"]["activation"],micros=True)
  if not reserved<=ec==ed<=ea<=en<=now or not reserved<=ma<=mn<=now:return False
  if r["event"]["cutoff"]!=min(d.local_datetime(body["response_deadline"]),d.local_datetime(body["metadata"]["ends_on"])).isoformat(timespec="seconds") or r["meal"]["cutoff"]!=d.local_datetime(body["meals"][0]["deadline"]).isoformat(timespec="seconds") or r["meal"]["due"]!=d.local_datetime(body["meals"][0]["notify_times"][0]).isoformat(timespec="microseconds"):return False
  for tag,title in (("event",d.event_metadata({**body["metadata"],**({"organizer":d.identifier(body["organizer_agency"])}if "organizer_agency"in body else {})})["title"]),("meal",d.meal_metadata(body["meals"][0],[i["owner_name"]])["title"])):
   req=g.request_texts(title,meal=tag=="meal")
   if len(req)!=1 or r[tag]["request_text_sha"]!=byte_sha(req[0].encode("utf8")):return False
  return all(r["event"][k]!=r["meal"][k]for k in ("notice_ref","notice_key","purpose_key","request_text_sha","invitation_id"))
 except (TypeError,ValueError,KeyError,AttributeError,OverflowError,d.Invalid,g.Hold):return False
def verify_pair(i,body,file,pre_sig,pre_pub,r,w,post_sig,post_pub,now):
 # Signers must be distinct. Public keys passed here are pure test inputs only;
 # a future native adapter MUST pin two separate trusted keys and verify custody.
 return pre_pub!=post_pub and verify_intent(i,body,file,pre_sig,pre_pub,now) and validate_bound_manifest(i,pre_sig,r,w,body,file,now) and verifies(r,post_sig,post_pub)
def signed_intent_preflight(i,sig,now):
 """Before native auth lock, only exact signed structural/expiry/host scope."""
 try:
  return (type(i)is dict and set(i)==INTENT_FIELDS and i["schema"]==INTENT_SCHEMA and common_valid(i)
   and hx(HOST_CONTRACT_SHA)and i["host_contract_sha"]==HOST_CONTRACT_SHA
   and hx(INTENT_SIGNER_PUBLIC_KEY_HEX)and hx(POST_CREATE_SIGNER_PUBLIC_KEY_HEX)
   and INTENT_SIGNER_PUBLIC_KEY_HEX!=POST_CREATE_SIGNER_PUBLIC_KEY_HEX
   and exact_time(i["issued_at"])<=now<exact_time(i["intent_until"])
   and verifies(i,sig,INTENT_SIGNER_PUBLIC_KEY_HEX))
 except (ValueError,TypeError,KeyError,AttributeError,OverflowError):return False

def build_post(i,pre_sig,w):
 """Exact post projection assembled from native witness, never guessed IDs."""
 reserved=exact_time(w["reserved_at"])
 until=min(exact_time(i["intent_until"]),exact_time(w["auth_session_expires"],micros=True),
           exact_time(w["event"]["cutoff"]),exact_time(w["meal"]["cutoff"]),reserved+timedelta(hours=2)).replace(microsecond=0)
 r={k:i[k]for k in COMMON}
 r.update(schema=RESERVATION_SCHEMA,plan_sha=digest(i),request_id=i["request_id"],body_sha=i["body_sha"],
    file_sha=i["file_sha"],file_name_sha=i["file_name_sha"],file_bytes=i["file_bytes"],intent_signature_sha=byte_sha(bytes.fromhex(pre_sig)),
    auth_session_sha=w["auth_session_sha"],host_contract_sha=w["host_contract_sha"],witness_sha=digest(w),
    event=w["event"],meal=w["meal"],reserved_at=w["reserved_at"],valid_until=until.isoformat(timespec="seconds"))
 return r

def envelope(i,pre_sig,w,r,post_sig):
 return {"schema":ENVELOPE_SCHEMA,"intent":i,"intent_signature":pre_sig,"witness":w,"manifest":r,"post_signature":post_sig}

def validate_durable(e,now,*,pre_key=None,post_key=None,host_sha=None):
 """Verify both exact stored signed projections; current native object/File
 rows are separately re-projected before any scheduler skip."""
 try:
  pre=INTENT_SIGNER_PUBLIC_KEY_HEX if pre_key is None else pre_key
  post=POST_CREATE_SIGNER_PUBLIC_KEY_HEX if post_key is None else post_key
  host=HOST_CONTRACT_SHA if host_sha is None else host_sha
  if type(e)is not dict or set(e)!={"schema","intent","intent_signature","witness","manifest","post_signature"} or e["schema"]!=ENVELOPE_SCHEMA:return None
  i=e["intent"];w=e["witness"];r=e["manifest"]
  if (not hx(pre)or not hx(post)or pre==post or not hx(host)or type(i)is not dict or set(i)!=INTENT_FIELDS or i["schema"]!=INTENT_SCHEMA
      or not common_valid(i)or i["host_contract_sha"]!=host or not verifies(i,e["intent_signature"],pre)
      or type(w)is not dict or set(w)!=WITNESS_FIELDS or w["schema"]!="vptutq-owner-atomic-locked-native-witness-v1"
      or type(r)is not dict or set(r)!=V2_FIELDS or r["schema"]!=RESERVATION_SCHEMA or not verifies(r,e["post_signature"],post)):return None
  if canonical(w["common"])!=canonical({k:i[k]for k in COMMON}) or canonical(r)!=canonical(build_post(i,e["intent_signature"],w)):return None
  if any(w[k]!=i[k]for k in ("request_id","body_sha","file_sha","file_name_sha","file_bytes","proof_expires","official_expires","approval_expires")):return None
  if not exact_uuid(i["request_id"])or not all(hx(i[k])for k in ("body_sha","file_sha","file_name_sha"))or type(i["file_bytes"])is not int or not 0<i["file_bytes"]<=g.MAX_FILE:return None
  if not hx(w["auth_session_sha"])or w["host_contract_sha"]!=host or canonical(w["actual_notice_counts"])!=canonical({"event_guest_reserved":1,"event_creator_ordinary":1,"meal_reserved":1}):return None
  reserved=exact_time(r["reserved_at"]);until=exact_time(r["valid_until"]);issued=exact_time(i["issued_at"])
  if not issued<=reserved<=now<until<=min(exact_time(i["intent_until"]),reserved+timedelta(hours=2),exact_time(w["auth_session_expires"],micros=True),*(exact_time(i[k],micros=True)for k in ("proof_expires","official_expires","approval_expires"))):return None
  if not all(valid_child(r[tag],tag,reserved,now,until)for tag in ("event","meal")):return None
  ec=exact_time(w["event_creation"],micros=True);en=exact_time(w["event_notice_creation"],micros=True);mn=exact_time(w["meal_notice_creation"],micros=True)
  ea=exact_time(r["event"]["activation"],micros=True);ed=exact_time(r["event"]["due"],micros=True);ma=exact_time(r["meal"]["activation"],micros=True)
  if not reserved<=ec==ed<=ea<=en<=now or not reserved<=ma<=mn<=now:return None
  if not all(r["event"][k]!=r["meal"][k]for k in ("notice_ref","notice_key","purpose_key","request_text_sha","invitation_id")):return None
  return r
 except (TypeError,ValueError,KeyError,AttributeError,OverflowError,d.Invalid,g.Hold):return None
