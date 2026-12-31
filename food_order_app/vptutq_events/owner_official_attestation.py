"""Source-only exact owner positive read attestation. No raw response intentionally retained.
Trusted, hash-pinned host/native transcript only, not a public caller Boolean.
No DB/provider/send in this module; native commit and signed pilot separately gated.
"""
import datetime,hashlib,json,re
PLAN_SHA='292eff923c0c58bb9f463800176fc964b7722ccf6c777151ad661046848f8c9b'
INTENT_SHA='1afc8e52f88d4521ed09e88d5da33e16e7aaa53ddb24363bb7bad31b73d1ae89'
WIRE_SHA='de1c9b547151bc57fc75784eb2a8271ab1100649460772ff272d1b9c87dba49a'
FINAL_SHA='e43c049761cee9f798fd6425c9b9952d51f331851b3db1dcbd377c17afd02b6b'
HOST_SHA='6c9acc4ec667fa62ce1bf531e9600eb22b2c67f207285e0e839d0a9d3f3abb4b'
NATIVE_SHA='b091c81de0dc9676182fe9e350aa0fd9f03c5eb762ab517a7a0d63365ab3a62a'
CONTEXT_SHA='adcd8269156f53e005f0d2c8b2ae3e5cd508bb55d110856c361d888daa16051e'
GEN4_CERT_SHA='a978d7e6353bedd86ee3102fcdd9fd5368ca6318f57e9fd00cd5d995f13278da'
SOURCE_CERT_SHA='509b91085913ffa06b4f530bd8310980ea9b68c1b800cfc4d593b3e81a83bd8e'
READY_SHA='d60ddefd90ed6979a83af4b44cc908230bc251bbdecef49e37ff3dc565f780fb'
SCOPE='27702da7ad33f0d67f8b0100c7aec0514972139d0b5dd7747fbd04b158c86110'
ENDPOINTS=tuple('https://openapi.zalo.me/v2.0/oa/'+x for x in ('getoa','getfollowers','getprofile'))
class Hold(RuntimeError):pass
def need(v,k):
 if not v:raise Hold(k)
def sha(v):return hashlib.sha256(v).hexdigest()
def can(v):return json.dumps(v,sort_keys=True,separators=(',',':'),ensure_ascii=True).encode()
def dig(v):return sha(can(v))
def hx(v):return type(v)is str and re.fullmatch('[0-9a-f]{64}',v) is not None
def pin(raw,h,size):
 need(type(raw)is bytes and hx(h) and len(raw)==size and sha(raw)==h,'exact_official_evidence')
 return json.loads(raw)
def dt(v):
 need(type(v)is str and re.fullmatch('[0-9T:.-]{26}',v),'exact_timestamp')
 x=datetime.datetime.fromisoformat(v);need(x.tzinfo is None and x.isoformat(timespec='microseconds')==v,'site_time');return x
def verify_receipts(rows,result):
 need(type(rows)is list and len(rows)==7 and type(result)is dict,'exact_three_read_receipts')
 seen=set();reqs=set();resps=set();receipt=[];last=None
 for i,url in enumerate(ENDPOINTS,1):
  a,b=rows[2*i-2:2*i];need(set(a)=={'endpoint','no_send','ordinal','request_id','request_sha','status'} and a['endpoint']==url and a['ordinal']==i and type(a['ordinal'])is int and a['no_send']is True and a['status']=='OWNER_OFFICIAL_RO_WIRE_INTENT','exact_wire_intent')
  need(set(b)=={'endpoint','http_status','no_native_write','no_send','normalized_sha','observed_site_ict','ordinal','provider_error','request_id','request_sha','response_sha','started_site_ict','status'} and b['status']=='OWNER_OFFICIAL_RO_WIRE_SAFE' and all(b[k]==a[k] for k in ('endpoint','ordinal','request_id','request_sha')) and type(b['http_status'])is int and b['http_status']==200 and type(b['provider_error'])is int and b['provider_error']==0 and b['no_native_write']is b['no_send']is True and all(hx(b[k]) for k in ('request_id','request_sha','response_sha','normalized_sha')),'exact_wire_success')
  need(b['request_id'] not in seen and b['request_sha'] not in reqs and b['response_sha'] not in resps,'exact_distinct_wire_evidence')
  started,observed=dt(b['started_site_ict']),dt(b['observed_site_ict']);need(started<=observed and (last is None or last<=started),'wire_ordered_time')
  if i==1:first=started
  last=observed;seen.add(b['request_id']);reqs.add(b['request_sha']);resps.add(b['response_sha']);receipt.append(dig([b['request_id'],b['request_sha'],b['response_sha'],b['normalized_sha'],b['started_site_ict'],b['observed_site_ict']]))
 need(last-first<=datetime.timedelta(seconds=90),'wire_wall_span')
 t=rows[-1];need(set(t)=={'actual_attempted_http','no_db_write','no_replay','no_send_approval','result','safe_wire_receipts','status'} and t['status']=='OWNER_OFFICIAL_RO_NATIVE_TERMINAL' and t['actual_attempted_http']==t['safe_wire_receipts']==3 and t['no_db_write']is t['no_replay']is t['no_send_approval']is True and t['result']==result,'exact_native_terminal')
 need(set(result)=={'account_key','attempted_read_calls','complete_stable_list_positive','follower_scope','list_pages','no_native_proof_write','no_send_approval','oa_account_hash','owner_app_uid_hash','owner_oa_uid_hash','same_account_app_oa_detail_positive','status','wire_receipt_digests'} and result['status']=='OWNER_OFFICIAL_RO_POSITIVE_NO_NATIVE_ROUTE_APPROVAL' and type(result['attempted_read_calls'])is int and result['attempted_read_calls']==3 and type(result['list_pages'])is int and result['list_pages']==1 and result['complete_stable_list_positive']is result['same_account_app_oa_detail_positive']is result['no_native_proof_write']is result['no_send_approval']is True and result['follower_scope']==SCOPE and all(hx(result[k]) for k in ('account_key','follower_scope','oa_account_hash','owner_app_uid_hash','owner_oa_uid_hash')) and result['wire_receipt_digests']==receipt,'exact_positive_owner_attestation')
 return last
def verify_official(blobs,now):
 p=pin(blobs['plan'],PLAN_SHA,4804);i=pin(blobs['intent'],INTENT_SHA,140);f=pin(blobs['final'],FINAL_SHA,1354)
 need(i=={'status':'OWNER_OFFICIAL_RO_CURRENT_INTENT','plan_sha':PLAN_SHA,'no_replay':True} and f['intent_sha']==INTENT_SHA and f['wire_sha']==WIRE_SHA and f['status']=='OWNER_OFFICIAL_RO_CURRENT_COMPLETE' and f['same_current_scope']is f['no_send_approval']is f['no_db_write']is f['no_replay']is True,'exact_final_and_intent')
 need(p['source_sha']==HOST_SHA and p['source_pins']['native']==NATIVE_SHA and p['source_pins']['context']==CONTEXT_SHA and p['current_auto_credential_cert_sha']==GEN4_CERT_SHA and p['prewire_ready_sha']==READY_SHA,'exact_corrected_source_and_gen4')
 raw=blobs['wire'];need(type(raw)is bytes and len(raw)==3733 and sha(raw)==WIRE_SHA,'exact_wire_bytes')
 rows=[json.loads(x) for x in raw.splitlines()];need(all(can(v)==x for v,x in zip(rows,raw.splitlines())),'exact_wire_canonical')
 n=f['native'];need(n==rows[-1],'exact_terminal_final_witness');r=n['result'];observed=verify_receipts(rows,r)
 need(isinstance(now,datetime.datetime) and now.tzinfo is None and observed<=now<observed+datetime.timedelta(hours=48),'fresh_official_observation')
 need(SOURCE_CERT_SHA is not None,'pending_independent_real_owner_read_certificate')
 c=pin(blobs['independent'],SOURCE_CERT_SHA,3029)
 need(c['status']=='OWNER_OFFICIAL_RO_AUTOGEN4_INDEPENDENT_ACTUAL_POSITIVE_CERTIFICATE' and c['native']==n and c['actual_official_get_count']==c['durable_wire_intents']==c['durable_wire_receipts']==c['official_GET_authorized_by_ACK']==3 and c['exact_order']==['getoa','getfollowers','getprofile'] and c['current_auto_credential_cert_sha']==GEN4_CERT_SHA and c['prewire_ready_sha']==READY_SHA and c['current_scope']==p['current_scope']['scope'] and c['full_container_roster_sha']==p['current_scope']['full_container_roster_sha'] and c['relay_static_sha']==p['current_scope']['relay_static_sha'] and c['whole_volume_count']==586 and c['provider_calls_by_checker']==c['docker_mutations_by_checker']==0 and all(c[k]is True for k in ('all_http_200_provider_error_0','all_isolation_zero','current_scope_exact','helper_cleanup_exact','hold_absent','independent_ro_only','no_DB_write','no_manual_refresh','no_native_route_approval','no_replay','no_send_approval','wire_receipt_digests_recomputed_exact')),'exact_independent_positive_readback')
 need(c['exact_receipts']=={'F':{'bytes':1354,'sha256':FINAL_SHA},'I':{'bytes':140,'sha256':INTENT_SHA},'P':{'bytes':4804,'sha256':PLAN_SHA},'W':{'bytes':3733,'sha256':WIRE_SHA}},'exact_independent_evidence_roster')
 result={'schema':'vptutq-owner-official-attestation-v1','official_certificate_sha':SOURCE_CERT_SHA,'source_plan_sha':PLAN_SHA,'wire_ledger_sha':WIRE_SHA,'result_sha':dig(r),'account_key':r['account_key'],'follower_scope':r['follower_scope'],'oa_account_hash':r['oa_account_hash'],'owner_app_uid_hash':r['owner_app_uid_hash'],'owner_oa_uid_hash':r['owner_oa_uid_hash'],'provider_observed_site_ict':observed.isoformat(timespec='microseconds'),'proof_expiry_site_ict':(observed+datetime.timedelta(hours=48)).isoformat(timespec='microseconds'),'raw_response_retained':False,'trusted_native_digest_attestation':True,'native_write_approved':False,'pilot_send_approved':False}
 return {**result,'attestation_sha':dig(result)}
