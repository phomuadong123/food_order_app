"""Proposed additive private native pilot record + signed grant verifier.
No transport or broad poll. No signer is provisioned in this source draft.
Only future independently reviewed pinned public key permits a grant.
"""
from datetime import datetime,timedelta
from hashlib import sha256
import json,re
from dataclasses import asdict
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
SIGNER_PUBLIC_KEY_HEX=None  # hard HOLD until root provisions independent one-purpose signer
HEX=re.compile(r'[a-f0-9]{64}\Z',re.ASCII)
SIG=re.compile(r'[a-f0-9]{128}\Z',re.ASCII)
DOC='VPTUTQ OA Owner Pilot'
MANIFEST_KEYS={'schema','pilot_key','plan_sha','owner_name','app_uid_hash','oa_uid_hash','account_scope','account_key','oa_account_hash','membership_provenance_sha','legacy_follower_flag','observation','proof_key','proof_digest','event','meal','file_sha','valid_until','approval_ref_sha'}
CHILD_KEYS={'notice_ref','notice_key','object_id','invitation_id','response_epoch','purpose_key','incoming_hash','cutoff','child_id'}
RECEIVE_KEYS={'schema','pilot_key','plan_sha','dispatch_receipt_sha','binding_hashes','receive_until','approval_ref_sha'}
def h(v):return sha256(v).hexdigest()
def can(v):return json.dumps(v,sort_keys=True,ensure_ascii=False,separators=(',',':')).encode()
def dig(v):return h(can(v))
def _hex(x):return isinstance(x,str) and HEX.fullmatch(x) is not None
def _name(x):return isinstance(x,str) and 0<len(x)<=140 and x==x.strip() and all(ord(c)>=32 and ord(c)!=127 for c in x)
def _time(s):
 if not isinstance(s,str):raise ValueError('timestamp')
 v=datetime.fromisoformat(s)
 if v.tzinfo is not None or v.isoformat(timespec='seconds')!=s:raise ValueError('exact naive site time')
 return v

def valid_primary(m,now):
 try:
  if type(m) is not dict or set(m)!=MANIFEST_KEYS or m['schema']!='vptutq-owner-oa-pilot-dispatch-v1' or not isinstance(now,datetime) or now.tzinfo is not None:return False
  if not all(_hex(m[k]) for k in ('pilot_key','plan_sha','app_uid_hash','oa_uid_hash','account_scope','account_key','oa_account_hash','membership_provenance_sha','proof_key','proof_digest','file_sha','approval_ref_sha')) or type(m['legacy_follower_flag']) is not int or m['legacy_follower_flag'] not in (0,1) or not all(_name(m[k]) for k in ('owner_name','observation')):return False
  if not now<_time(m['valid_until'])<=now+timedelta(hours=2):return False
  for tag,table in (('event','VPTUTQ Event Notice'),('meal','VPTUTQ Meal Notice')):
   c=m[tag]
   if type(c) is not dict or set(c)!=CHILD_KEYS or type(c['notice_ref']) is not list or len(c['notice_ref'])!=2 or c['notice_ref'][0]!=table or not _name(c['notice_ref'][1]) or not all(_name(c[k]) for k in ('object_id','invitation_id')) or not all(_hex(c[k]) for k in ('notice_key','response_epoch','purpose_key','incoming_hash')) or not now<_time(c['cutoff']):return False
   if tag=='event' and c['child_id'] is not None or tag=='meal' and not _name(c['child_id']):return False
  return all(m['event'][k]!=m['meal'][k] for k in ('notice_key','purpose_key','incoming_hash'))
 except (ValueError,TypeError,KeyError,OverflowError):return False

def valid_receive(m,now):
 try:
  return type(m) is dict and set(m)==RECEIVE_KEYS and m['schema']=='vptutq-owner-oa-pilot-receive-v1' and all(_hex(m[k]) for k in ('pilot_key','plan_sha','dispatch_receipt_sha','approval_ref_sha')) and type(m['binding_hashes']) is list and len(m['binding_hashes'])==5 and all(_hex(x) for x in m['binding_hashes']) and sorted(set(m['binding_hashes']))==m['binding_hashes'] and now<_time(m['receive_until'])<=now+timedelta(hours=2)
 except (ValueError,TypeError,KeyError,OverflowError):return False

def verify_signature(manifest,sig_hex,public_key_hex,now,*,receive=False):
 """Pure primitive; native uses source-pinned key only. Test keys not accepted natively."""
 if not isinstance(public_key_hex,str) or not HEX.fullmatch(public_key_hex) or not isinstance(sig_hex,str) or not SIG.fullmatch(sig_hex) or not (valid_receive(manifest,now) if receive else valid_primary(manifest,now)):return False
 try:Ed25519PublicKey.from_public_bytes(bytes.fromhex(public_key_hex)).verify(bytes.fromhex(sig_hex),can(manifest));return True
 except (InvalidSignature,ValueError,TypeError):return False

def _private(fr):
 return getattr(fr.local,'request',None) is None and getattr(fr.session,'user',None)=='Administrator' and not getattr(fr.flags,'in_test',False) and fr.conf.get('vptutq_event_notice_provider_approved') is False and fr.conf.get('vptutq_event_notice_transport')=='disabled' and fr.conf.get('vptutq_conference_notification_transport')=='disabled' and fr.conf.get('vptutq_payment_notification_transport')=='disabled'

def route_fields(m):
 return {'pilot_key':m['pilot_key'],'owner_name':m['owner_name'],'app_uid_hash':m['app_uid_hash'],'oa_uid_hash':m['oa_uid_hash'],'account_scope':m['account_scope'],'account_key':m['account_key'],'oa_account_hash':m['oa_account_hash'],'membership_provenance_sha':m['membership_provenance_sha'],'legacy_follower_flag':m['legacy_follower_flag'],'observation':m['observation'],'proof_key':m['proof_key'],'proof_digest':m['proof_digest'],'valid_until':m['valid_until']}

def grant_projection(grant):
 x=asdict(grant);t=x.pop('valid_until');x.pop('plan_sha');x.pop('claim_hash');x.pop('phase');x['valid_until']=t.isoformat(timespec='seconds');return x

def verify_native_route_grant(fr,grant):
 """Locked native grant read. No caller callback/boolean can vouch for it."""
 if SIGNER_PUBLIC_KEY_HEX is None or not _private(fr):return False
 try:
  now=fr.utils.now_datetime();p=fr.db.get_value(DOC,{'pilot_key':grant.pilot_key},('pilot_key','plan_sha','primary_manifest','primary_signature','primary_digest','state','claim_hash','valid_until','actor_zalo'),as_dict=True,for_update=True)
  if not p or p.pilot_key!=grant.pilot_key or p.plan_sha!=grant.plan_sha or p.claim_hash!=grant.claim_hash or p.state!=grant.phase or p.state not in ('Dispatching','Receiving') or not _hex(p.claim_hash) or p.actor_zalo!=grant.owner_name or p.valid_until!=grant.valid_until or not now<grant.valid_until:return False
  m=json.loads(p.primary_manifest)
  return p.primary_digest==dig(m) and verify_signature(m,p.primary_signature,SIGNER_PUBLIC_KEY_HEX,now) and m['plan_sha']==p.plan_sha and route_fields(m)==grant_projection(grant)
 except (ValueError,TypeError,KeyError,AttributeError):return False


def verify_receive_binding_roster(fr,grant):
 """Locked exact durable receive grant and original native action rows.
    No provider retrieval or callback/receipt/cursor write occurs here.
 """
 if not verify_native_route_grant(fr,grant) or grant.phase!='Receiving':return None
 try:
  now=fr.utils.now_datetime();p=fr.db.get_value(DOC,{'pilot_key':grant.pilot_key},('primary_manifest','receive_manifest','receive_signature','receive_digest','dispatch_receipt_sha','state','claim_hash','receive_until'),as_dict=True,for_update=True)
  if not p or p.state!='Receiving' or p.claim_hash!=grant.claim_hash:return None
  m=json.loads(p.primary_manifest);q=json.loads(p.receive_manifest)
  if not verify_signature(q,p.receive_signature,SIGNER_PUBLIC_KEY_HEX,now,receive=True) or dig(q)!=p.receive_digest or q['pilot_key']!=grant.pilot_key or q['plan_sha']!=grant.plan_sha or q['dispatch_receipt_sha']!=p.dispatch_receipt_sha or _time(q['receive_until'])!=p.receive_until or p.receive_until>grant.valid_until:return None
  rows=fr.db.sql("""SELECT token_hash,choice,scope_kind,account_key,actor_zalo,recipient_hash,notice_key,event,event_invitation,conference,conference_invitation,conference_meal,response_epoch,cutoff,activated_on,sent_epoch_ms,provider_message_hash,secret_retired FROM `tabVPTUTQ OA Action Binding` WHERE BINARY token_hash IN %s FOR UPDATE""",(tuple(q['binding_hashes']),),as_dict=True)
  if len(rows)!=5 or sorted(x['token_hash'] for x in rows)!=q['binding_hashes']:return None
  choices={'Event':set(),'Meal':set()};messages={'Event':set(),'Meal':set()}
  for b in rows:
   k=b['scope_kind']
   if k not in choices or b['account_key']!=m['account_key'] or b['actor_zalo']!=m['owner_name'] or b['recipient_hash']!=m['oa_uid_hash'] or not b['activated_on'] or b['secret_retired'] or not _hex(b['provider_message_hash']) or type(b['sent_epoch_ms']) is not str or not re.fullmatch('[1-9][0-9]{12}',b['sent_epoch_ms']):return None
   child=m['event'] if k=='Event' else m['meal']
   if b['notice_key']!=child['notice_key'] or b['response_epoch']!=child['response_epoch'] or b['cutoff']!=_time(child['cutoff']) or now>=b['cutoff']:return None
   if k=='Event':
    if (b['event'],b['event_invitation'],b['conference'],b['conference_invitation'],b['conference_meal'])!=(child['object_id'],child['invitation_id'],None,None,None):return None
   else:
    if (b['event'],b['event_invitation'],b['conference'],b['conference_invitation'],b['conference_meal'])!=(m['event']['object_id'],None,child['object_id'],child['invitation_id'],child['child_id']):return None
   choices[k].add(b['choice']);messages[k].add(b['provider_message_hash'])
  if choices!={'Event':{'THAMDU','VANG','DUTHAY'},'Meal':{'DONGY','KHONGDONGY'}} or any(len(x)!=1 for x in messages.values()) or messages['Event']==messages['Meal']:return None
  return tuple(dict(b) for b in rows)
 except (ValueError,KeyError,TypeError,AttributeError):return None

def authorize_record_source_only(fr,manifest,signature):
 """Future private entry only; no caller-supplied verifier. No actual dispatch.
    This source draft stays hard HOLD until current Gate A + source/native peer
    and a root-approved signer pin. No default product path invokes it.
    Creation validates trusted signed exact owner+native refs in future adapter,
    not simply this cryptographic primitive. No record insert here yet.
 """
 if SIGNER_PUBLIC_KEY_HEX is None or not _private(fr):return None
 now=fr.utils.now_datetime()
 if not verify_signature(manifest,signature,SIGNER_PUBLIC_KEY_HEX,now):return None
 # Mandatory future exact current native event/meal/actor/proof/claim checks.
 # Hard hold, not a permission bypass.
 return None