"""Exact private atomic active owner file/event/meal route; source HARD HOLD.
Never uses incoming reply context, global scheduler/provider activation, raw
legacy credentials, or public routes. Existing native business rows, File,
encrypted button bindings, immutable notice logs, and signed V2 reservation.
"""
import hashlib,json,secrets
from datetime import timedelta
from urllib.parse import urlencode
from . import owner_pilot_active_contract as c,owner_pilot_atomic_contract as p
from . import owner_pilot_atomic_workflow as w,owner_pilot_atomic_native as n
from . import owner_pilot_reservation_native as reserve,government_reply_contract as g
from . import government_bindings as b,owner_pilot_active_transport as transport
from . import event_notifications as notices,notice_audit as audit,domain as d
from . import government_worker as worker,owner_pilot_receive as old_receive,production_oa as prod
from food_order_app import secure_oa
DOC="VPTUTQ OA Owner Pilot"
PILOT_FIELDS=tuple(sorted({"name","state","pilot_key","plan_sha","actor_zalo","reservation_manifest","reservation_signature","reservation_digest","reservation_verifier_pub","reservation_verifier_digest","reserved_until","valid_until"}|set(n.EMPTY_PRIMARY)))
class Hold(RuntimeError):pass
def need(ok,reason):
    if not ok:raise Hold(reason)
def now():
    from frappe.utils import now_datetime
    return now_datetime()
def _sha(text):return hashlib.sha256(text.encode("utf8")).hexdigest()
def _lock(m):return "vptutq-owner-pilot:"+m["account_key"][:40]
def _get(fr,key,lock=False):
    return fr.db.get_value(DOC,{"pilot_key":key},PILOT_FIELDS,as_dict=True,for_update=lock)
def _row(fr,r,tag):
    ref=r[tag]["notice_ref"];return fr.get_doc(ref[0],ref[1],for_update=True)
def _decode(fr,manifest,sig,t,*,fresh=False):
    need(c.ready()and reserve.private(fr)and n._owns(fr,_lock(manifest))and n._transport_off(fr),"active_private_lock_policy")
    hint=_get(fr,manifest["pilot_key"])
    need(hint and hint.state in (("Reserved",)if fresh else ("Dispatching","Awaiting response","Receiving")),"active_exact_pilot_state")
    decoded=w.decode(hint.reservation_manifest,hint.reservation_signature,t)
    need(decoded is not None,"active_exact_atomic_reservation");r,e=decoded
    need(c.primary(manifest,sig,r,e,t)and w.record_matches(hint,r,e,t),"active_exact_signed_primary")
    cfg,owner,uid=w.gate(fr,r,e,"Prepared",t)or (None,None,None)
    need(cfg and owner and uid and secure_oa.matches(fr,cfg),"active_current_owner_scope")
    zero=[]
    actual=n._project_objects(fr,r["event"]["object_id"],owner,uid,cfg,e["intent"],p.exact_time(r["reserved_at"]),t,
        phase="Reserved"if fresh else "Dispatching",zero_refs=zero)
    need(all(actual[k]==e["witness"][k]for k in actual),"active_current_native_projection")
    rows={tag:_row(fr,r,tag)for tag in ("event","meal")}
    rec=_get(fr,manifest["pilot_key"],True)
    need(rec and dict(rec)==dict(hint)and w.record_matches(rec,r,e,t),"active_current_pilot_CAS")
    if fresh:
        need(tuple(zero)==tuple(tuple(r[tag]["notice_ref"])for tag in ("event","meal"))and not any(rec.get(k)for k in n.EMPTY_PRIMARY)
             and all(p.exact_time(r[tag]["due"],micros=True)<=t for tag in ("event","meal")),"active_two_due_zero_attempts")
    else:
        need(rec.primary_manifest==p.canonical(manifest).decode()and rec.primary_signature==sig and rec.primary_digest==p.digest(manifest)
            and rec.primary_verifier_pub==c.PRIMARY_KEY and rec.primary_verifier_digest==p.digest([c.PRIMARY_KEY,p.digest(manifest),sig])
            and p.hx(rec.claim_hash)and rec.valid_until==p.exact_time(manifest["valid_until"]),"active_durable_primary")
    return r,e,cfg,owner,uid,rows,rec
def _parts(fr,r,cfg,owner,uid,rows,t):
    # Exact native projection already checked by _decode. No alternate identity
    # or fake business row. Read the same native parent/guest/meal/file.
    from . import event_service as events,api as a
    from food_order_app.conference import api as native,access
    en,mn=rows["event"],rows["meal"];ev=events._event(r["event"]["object_id"],lock=True)
    link=fr.get_doc(a.EVENT_MEAL,mn.event_meal,for_update=True);conf=native._conference(link.conference,True)
    ei=worker._event_invite(en,ev,owner);mi,meal=worker._meal_invite(mn,conf,owner)
    es,_=b.event_scope(account=r["account_key"],recipient=uid,profile=owner,notice_key=en.notice_key,event=ev,invite=ei)
    ms,_=b.meal_scope(account=r["account_key"],recipient=uid,profile=owner,notice_key=mn.notice_key,conf=conf,invite=mi,meal=meal,event=ev.name)
    file=notices._file(ev)
    need(file and g.valid_file(*file)and file[0].lower().endswith(".pdf")and file[1].startswith(b"%PDF-")and hashlib.sha256(file[1]).hexdigest()==r["file_sha"],"active_exact_pdf")
    specs={}
    for tag,scope,ref,row,parent,cf,title,start,end,venue,organizer,summary,link_url,label in (
        ("event",es,tuple(r["event"]["notice_ref"]),en,ev,None,ev.title,n._dt(ev.starts_on),n._dt(ev.ends_on),ev.venue,ev.organizer,ev.summary,cfg.origin+"/su-kien?"+urlencode({"event":ev.name}),None),
        ("meal",ms,tuple(r["meal"]["notice_ref"]),mn,link,conf,conf.conference_name,n._dt(link.meal_starts_on),n._dt(link.meal_ends_on),conf.venue,"","",cfg.origin+access.auth_path(conf.name),f"{meal.meal_period} {n._dt(meal.meal_date):%d/%m/%Y}")):
        reference,mapping=b.ensure_bindings(scope,t)
        text=g.render_text(title=title,start=start,end=end,cutoff=scope["cutoff"],real_name=owner.get("real_name")or "",
            venue=venue,summary=summary,organizer=organizer,link=link_url,reference=reference,mode=tag,
            has_file=tag=="event",meal_line=tag=="event",meal_label=label,file_name=file[0]if tag=="event"else None,pilot_test=True)
        message=g.redacted_message(text,mapping,mode="oa.query.show",kind=tag)
        step="confirmation"if tag=="event"else "meal_reminder"
        content=[{"name":step,"message":message}]
        if tag=="event":content.insert(0,{"name":"invitation_file","file":{"name":file[0],"size":len(file[1]),"sha256":r["file_sha"],"present":True}})
        ctx,_=notices._intent(ref,row,owner,parent,cf,t);ctx["recipient_uid"]=uid;ctx["account_key"]=r["account_key"]
        snapshot={"steps":content,"source":"current_intent","transport":"government_v2_active"}
        specs[tag]={"scope":scope,"mapping":mapping,"snapshot":snapshot,"context":ctx,"message":message,
            "fingerprint":p.digest(["owner-active-v1",r["pilot_key"],tag,snapshot,[(k,str(scope.get(k)or ""))for k in b.SCOPE_FIELDS]])}
    return file,specs
RECEIPT_FIELDS={"phase","state","reason","fee_alert","attempted_epoch_ms","observed_epoch_ms","observed_on","upload_epoch_ms",
    "provider_message_hash","quota_before","quota_after","fee_accounting_verified","delivery_verified","binding_hashes","claim_log","result_log"}
def _same_context(row,spec):
    return all(str(row.get(k)or "")==str(spec["context"].get(k)or "")for k in audit.CONTEXT_FIELDS)
def _log(fr,name,spec,phase,kind,*,receipt=None):
    need(isinstance(name,str)and 0<len(name)<=140,"active_exact_log_id")
    fields=audit.CONTEXT_FIELDS+("name","phase","attempt_no","step","observed_on","outcome","reason_code","content_sha256","provider_message_id",
        "provider_message_time","attempted_on","upload_attempted_on","accepted_on","verified_on","log_key","verification_basis")
    row=fr.db.get_value(audit.LOG,name,fields,as_dict=True,for_update=True)
    content_sha=d.digest(audit.step_snapshot(spec["snapshot"],phase))
    need(row and row.name==name and _same_context(row,spec)and row.phase==kind and type(row.attempt_no)is int and row.attempt_no==1
         and row.step==phase and row.content_sha256==content_sha and not row.provider_message_time and not row.verified_on,"active_exact_immutable_audit")
    if kind=="Claim":
        need(row.outcome=="Claimed"and not row.reason_code and not row.provider_message_id and not row.attempted_on and not row.accepted_on and not row.upload_attempted_on and not row.verification_basis,"active_exact_claim_audit")
    else:
        r=receipt;outcome="OA accepted unverified"if r["state"]=="accepted"else "Failed confirmed"if r["state"]=="rejected"else "Unknown"if r["attempted_epoch_ms"]else "Not attempted"
        need(row.outcome==outcome and row.reason_code==r["reason"]and row.observed_on==p.exact_time(r["observed_on"],micros=True)
             and row.verification_basis=="active_receipt_sha256:"+p.digest({k:v for k,v in r.items()if k!="result_log"})
             and row.attempted_on==audit.site_time(r["attempted_epoch_ms"])and row.upload_attempted_on==audit.site_time(r["upload_epoch_ms"])
             and (row.accepted_on==row.observed_on if r["state"]=="accepted"else not row.accepted_on)
             and (g.digest(g.mid(row.provider_message_id))==r["provider_message_hash"] if g.mid(row.provider_message_id) else r["provider_message_hash"]is None),
             "active_exact_result_audit")
    key=d.digest(["notice-log-v1",row.notice_type,row.notice_key,str(row.due_on),int(row.source_revision or 0),kind,1,phase,0,row.outcome,row.reason_code or "",content_sha,row.account_key or ""])
    need(row.log_key==key,"active_exact_log_digest")
    return row
def _receipt_exact(fr,z,spec,phase):
    need(type(z)is dict and set(z)==RECEIPT_FIELDS and z["phase"]==phase and z["state"]in ("accepted","rejected","unknown","held")
         and isinstance(z["reason"],str)and z["reason"].startswith("active_")and type(z["fee_alert"])is bool and z["fee_alert"]==("fee_marker"in z["reason"])
         and z["fee_accounting_verified"]is False and z["delivery_verified"]is False and (z["provider_message_hash"]is None or p.hx(z["provider_message_hash"]))
         and (g.epoch(z["attempted_epoch_ms"])if z["state"]!="held"else z["attempted_epoch_ms"]is None)
         and (z["observed_epoch_ms"]is None or g.epoch(z["observed_epoch_ms"]))
         and (z["upload_epoch_ms"]is None or (phase=="invitation_file"and g.epoch(z["upload_epoch_ms"])))
         and (z["binding_hashes"]==list(spec["mapping"].values())if phase!="invitation_file"else z["binding_hashes"]==[]),
         "active_exact_receipt_roster")
    for key in ("quota_before","quota_after"):
        q=z[key];need(q is None or (type(q)is list and len(q)==2 and all(type(k)is int for k in q)and 0<=q[0]<=q[1]),"active_exact_quota_observation")
    if z["attempted_epoch_ms"]is not None:
        need(z["quota_before"]is not None and z["quota_before"][0]>=c.MIN_FREE_REMAIN and (z["observed_epoch_ms"]is None or z["observed_epoch_ms"]>=z["attempted_epoch_ms"]),"active_attempt_bound_quota")
    claim=_log(fr,z["claim_log"],spec,phase,"Claim");result=_log(fr,z["result_log"],spec,phase,"Result",receipt=z)
    need(claim.name!=result.name and claim.observed_on<=result.observed_on and (not result.attempted_on or claim.observed_on-timedelta(milliseconds=1)<=result.attempted_on<=result.observed_on),"active_exact_claim_result_time")
def _progress(fr,rows,specs,r,e,claim,t):
    out={};logs=[]
    for tag,row in rows.items():
        x=json.loads(row.delivery_progress or "{}")
        phases=c.PHASES[:2]if tag=="event"else c.PHASES[2:]
        need(type(x)is dict and set(x)=={"mode","account_key","fingerprint","attempt","claim","evaluation_log","receipts","phase_claim","file_confirmation"}
             and x["mode"]=="government_v2_active"and x["account_key"]==r["account_key"]and x["fingerprint"]==specs[tag]["fingerprint"]
             and x["claim"]==claim and type(x["attempt"])is int and x["attempt"]==1 and type(row.attempt_count)is int and row.attempt_count==1 and not row.retry_requested_on
             and row.state in ("Sending","Needs review")and type(x["receipts"])is list and len(x["receipts"])<=len(phases),"active_durable_notice_claim")
        context,snapshot=audit.evaluation_context(x["evaluation_log"])
        need(snapshot==specs[tag]["snapshot"]and _same_context(context,specs[tag]),"active_immutable_notice_audit")
        logs.append(x["evaluation_log"])
        for i,z in enumerate(x["receipts"]):
            _receipt_exact(fr,z,specs[tag],phases[i]);logs.extend([z["claim_log"],z["result_log"]])
        inflight=x["phase_claim"]
        if inflight is not None:
            need(type(inflight)is dict and set(inflight)=={"phase","nonce","claim_log"}and p.hx(inflight["nonce"])and len(x["receipts"])<len(phases)
                 and inflight["phase"]==phases[len(x["receipts"])],"active_exact_inflight_claim")
            _log(fr,inflight["claim_log"],specs[tag],inflight["phase"],"Claim");logs.append(inflight["claim_log"])
        out[tag]=x
    need(len(logs)==len(set(logs))and out["meal"]["file_confirmation"]is None,"active_unique_audit_and_file_confirmation")
    fc=out["event"]["file_confirmation"];receipts=_receipts(out)
    if fc is not None:
        need(type(fc)is dict and set(fc)=={"manifest","signature"}and bool(receipts)
             and c.confirm_file(fc["manifest"],fc["signature"],r,e,receipts[0],t),"active_durable_signed_file_confirmation")
    if len(receipts)>1 or any(x["phase_claim"]and x["phase_claim"]["phase"]!="invitation_file"for x in out.values()):
        need(fc is not None,"active_file_readback_before_CTA")
    need([z["phase"]for z in receipts]==list(c.PHASES[:len(receipts)]),"active_exact_global_stage_order")
    for i,z in enumerate(receipts):
        if i:
            need(c.next_phase(receipts[:i],fc is not None)==z["phase"] and
                 p.exact_time(receipts[i-1]["observed_on"],micros=True)<=p.exact_time(z["observed_on"],micros=True),"active_exact_global_stage_chronology")
    pending=[x["phase_claim"]for x in out.values()if x["phase_claim"]is not None]
    need(len(pending)<=1 and (not pending or c.next_phase(receipts,fc is not None)==pending[0]["phase"]),"active_exact_global_inflight")
    return out
def _phase_claim_exact(progress,phase,nonce):
    q=progress.get("phase_claim")
    return type(q)is dict and set(q)=={"phase","nonce","claim_log"}and q["phase"]==phase and q["nonce"]==nonce
def _claim_both(fr,m,sig):
    t=now();r,e,cfg,owner,uid,rows,rec=_decode(fr,m,sig,t,fresh=True)
    file,specs=_parts(fr,r,cfg,owner,uid,rows,t)
    claim=secrets.token_hex(32)
    for tag,row in rows.items():
        s=specs[tag];evaluation=notices.FrappeNoticeStore._evaluation(s["context"],s["snapshot"],1,t,"Ready")
        x={"mode":"government_v2_active","account_key":r["account_key"],"fingerprint":s["fingerprint"],"attempt":1,
           "claim":claim,"evaluation_log":evaluation,"receipts":[],"phase_claim":None,"file_confirmation":None}
        fr.db.set_value(r[tag]["notice_ref"][0],row.name,{"state":"Sending","attempt_count":1,"delivery_progress":d.canonical(x),
            "evaluated_on":t,"verification_state":"Not attempted","failure_code":None,"retry_requested_on":None})
    fr.db.set_value(DOC,rec.name,{"state":"Dispatching","primary_manifest":p.canonical(m).decode(),"primary_signature":sig,
        "primary_digest":p.digest(m),"primary_verifier_pub":c.PRIMARY_KEY,"primary_verifier_digest":p.digest([c.PRIMARY_KEY,p.digest(m),sig]),
        "claim_hash":claim,"claimed_on":t,"valid_until":p.exact_time(m["valid_until"])})
    fr.db.commit()
    # Committed readback, no wire until both actual rows consumed.
    ctx=_load(fr,m,sig);need(ctx[6].claim_hash==claim and not _receipts(ctx[8]),"active_committed_two_claims")
    fr.db.rollback()
def _load(fr,m,sig):
    t=now();r,e,cfg,owner,uid,rows,rec=_decode(fr,m,sig,t)
    file,specs=_parts(fr,r,cfg,owner,uid,rows,t)
    x=_progress(fr,rows,specs,r,e,rec.claim_hash,t)
    return r,e,cfg,owner,uid,rows,rec,file,x,specs
def _receipts(x):return x["event"]["receipts"]+x["meal"]["receipts"]
def _tag(phase):return "meal"if phase=="meal_reminder"else "event"
def _claim_phase(fr,m,sig,phase,fc,fs):
    ctx=_load(fr,m,sig);r,e,cfg,owner,uid,rows,rec,file,x,specs=ctx;t=now()
    need(rec.state=="Dispatching"and all(v["phase_claim"]is None for v in x.values()),"active_no_prior_inflight")
    receipts=_receipts(x);confirmed=x["event"]["file_confirmation"]
    if phase=="confirmation":
        need(not confirmed and len(receipts)==1 and c.confirm_file(fc,fs,r,e,receipts[0],t),"active_file_readback_required")
        confirmed={"manifest":fc,"signature":fs};x["event"]["file_confirmation"]=confirmed
    elif phase=="invitation_file":
        need(fc is None and fs is None and not confirmed,"active_first_stage")
    else:need(fc is None and fs is None and confirmed is not None,"active_file_confirmation_persisted")
    need(c.next_phase(receipts,confirmed is not None)==phase,"active_exact_next_phase")
    tag=_tag(phase);s=specs[tag];progress=x[tag]
    nonce=secrets.token_hex(32)
    claim_log=audit.append(s["context"],phase="Claim",attempt_no=1,step=phase,observed_on=t,outcome="Claimed",
        content=audit.step_snapshot(s["snapshot"],phase))
    progress["phase_claim"]={"phase":phase,"nonce":nonce,"claim_log":claim_log}
    fr.db.set_value(r[tag]["notice_ref"][0],rows[tag].name,"delivery_progress",d.canonical(progress))
    fr.db.commit()
    return nonce
def _current(fr,m,sig,phase,nonce,token=None):
    try:
        ctx=_load(fr,m,sig);r,e,cfg,owner,uid,rows,rec,file,x,specs=ctx
        need(rec.state=="Dispatching" and _phase_claim_exact(x[_tag(phase)],phase,nonce)
             and all(v["phase_claim"]is None for tag,v in x.items()if tag!=_tag(phase)),"active_exact_durable_phase")
        secret=secure_oa.access_token(fr,cfg)
        need(secure_oa._secret(secret)and (token is None or token==secret)and n._owns(fr,_lock(m)),"active_exact_secure_credential")
        return ctx,secret
    finally:fr.db.rollback()
def _result(fr,m,sig,phase,nonce,ack,stamp,observed,quota_before,quota_after,upload_stamp):
    ctx=_load(fr,m,sig);r,e,cfg,owner,uid,rows,rec,file,x,specs=ctx;t=now();tag=_tag(phase);s=specs[tag];progress=x[tag]
    need(rec.state=="Dispatching"and _phase_claim_exact(progress,phase,nonce),"active_result_CAS")
    # Public result stores digest only. Provider ID if valid retained in
    # private immutable native log/activated binding, never substituted.
    receipt={"phase":phase,"state":ack.state,"reason":ack.reason,"fee_alert":ack.fee_alert,"attempted_epoch_ms":stamp,
        "observed_epoch_ms":observed,"observed_on":t.isoformat(timespec="microseconds"),"upload_epoch_ms":upload_stamp,
        "provider_message_hash":g.digest(ack.message_id)if ack.message_id else None,"quota_before":list(quota_before)if quota_before else None,
        "quota_after":list(quota_after)if quota_after else None,"fee_accounting_verified":False,"delivery_verified":False,
        "binding_hashes":list(s["mapping"].values())if phase!="invitation_file"else []}
    final=ack.state!="accepted"or ack.fee_alert;attempted=audit.site_time(stamp);accepted=t if ack.state=="accepted"else None
    outcome="OA accepted unverified"if accepted else "Failed confirmed"if ack.state=="rejected"else "Unknown"if stamp else "Not attempted"
    receipt["claim_log"]=progress["phase_claim"]["claim_log"]
    basis="active_receipt_sha256:"+p.digest(receipt)
    result_log=audit.append(s["context"],phase="Result",attempt_no=1,step=phase,observed_on=t,outcome=outcome,reason=ack.reason,
        content_sha=d.digest(audit.step_snapshot(s["snapshot"],phase)),attempted_on=attempted,upload_attempted_on=audit.site_time(upload_stamp),
        accepted_on=accepted,provider_message_id=ack.message_id,verification_basis=basis)
    receipt["result_log"]=result_log
    _receipt_exact(fr,receipt,s,phase)
    if accepted and not ack.fee_alert and phase!="invitation_file" and ack.message_id:
        b.activate(s["scope"],s["mapping"],ack.message_id,stamp,t)
    progress["phase_claim"]=None;progress["receipts"].append(receipt)
    complete=phase=="meal_reminder"and not final
    # Accepted without delivery proof uses existing distinct verification state;
    # never Failed or retryable. For claim interruption the durable in-flight
    # marker remains and forbids every later phase (no compensating resend).
    values={"delivery_progress":d.canonical(progress),"verification_state":outcome,"failure_code":ack.reason,
        "state":"Needs review"if final or phase!="invitation_file"else "Sending","retry_requested_on":None,
        "attempted_on":attempted or rows[tag].attempted_on,"accepted_on":accepted or rows[tag].accepted_on}
    fr.db.set_value(r[tag]["notice_ref"][0],rows[tag].name,values)
    if final:
        other="meal"if tag=="event"else "event"
        if rows[other].state=="Sending":
            fr.db.set_value(r[other]["notice_ref"][0],rows[other].name,{"state":"Needs review","failure_code":"active_prior_stage_held","retry_requested_on":None})
    if final or complete:
        ledger=_receipts(x);fr.db.set_value(DOC,rec.name,{"state":"Dispatch held"if final else "Awaiting response","dispatch_receipt_sha":p.digest(ledger)})
    fr.db.commit()
    actual=_row(fr,r,tag);read=json.loads(actual.delivery_progress)
    need(read["receipts"][-1]==receipt and read["phase_claim"]is None,"active_durable_result_readback")
    fr.db.rollback()
    return {"status":"PROVIDER_ACCEPTED_UNVERIFIED"if accepted else "HELD_NO_REPLAY","receipt":receipt,
        "file_confirmation_required":phase=="invitation_file"and not final,"next_phase":None if final or complete else c.PHASES[c.PHASES.index(phase)+1],
        "no_retry":True,"no_paid_fallback":True}
def dispatch_phase_private(manifest,signature,phase,*,file_confirmation=None,file_confirmation_signature=None):
    # Each invocation may perform only one bubble. First invocation claims
    # both native notices atomically; subsequent calls require prior result.
    need(c.ready()and phase in c.PHASES,"SOURCE_ONLY_HARD_HOLD")
    import frappe as fr
    need(reserve.private(fr)and type(manifest)is dict and p.hx(manifest.get("account_key")),"active_private_signed_entry")
    lock=_lock(manifest);need(fr.db.sql("SELECT GET_LOCK(%s,0)",(lock,))==((1,),),"active_account_busy")
    nonce=None;wire=None;stamp=observed=upload_stamp=None;before=after=None;ack=c.Ack("held","active_prewire_hold")
    try:
        hint=_get(fr,manifest["pilot_key"])
        if hint and hint.state=="Reserved":
            need(phase=="invitation_file","active_first_stage_only");_claim_both(fr,manifest,signature)
        nonce=_claim_phase(fr,manifest,signature,phase,file_confirmation,file_confirmation_signature)
        ctx,token=_current(fr,manifest,signature,phase,nonce);r,e,cfg,owner,uid,rows,rec,file,x,specs=ctx
        tag=_tag(phase);s=specs[tag]
        def current(secret):
            try:return _current(fr,manifest,signature,phase,nonce,secret)[1]==secret
            except Exception:return False
        with transport.Wire(fr,cfg,token,uid,phase,current)as wire:
            need(wire.check_account(),"active_exact_verified_account")
            if phase=="invitation_file":
                # Quota before upload and fresh again immediately before file
                # bubble: no paid route and no reuse of an uploaded token.
                q=wire.check_quota();need(q and q[0]>=c.MIN_FREE_REMAIN,"active_free_capacity")
                upload_token,upload_stamp=wire.upload(*file)
                need(upload_token,"active_upload_unknown_no_replay")
                payload=c.file_message(uid,upload_token);del upload_token
            else:
                # Re-read exact encrypted native binding before wire. Native
                # token never escapes process or immutable redacted snapshot.
                ctx2,_=_current(fr,manifest,signature,phase,nonce)
                payload=c.button_message(uid,s["message"],lambda h,k:b.resolve_token(s["scope"],h,k),phase)
                fr.db.rollback()
            before=wire.check_quota();need(before and before[0]>=c.MIN_FREE_REMAIN,"active_free_capacity")
            ack,stamp,observed=wire.send(payload);del payload
            # Readonly high-signal accounting observation, no fee assertion.
            try:after=wire.check_quota()
            except Exception:after=None
            if wire.fee_marker_seen:
                ack=c.Ack(ack.state,"active_explicit_fee_marker_observed",ack.message_id,True)
        del token
        return _result(fr,manifest,signature,phase,nonce,ack,stamp,observed,before,after,upload_stamp)
    except BaseException:
        fr.db.rollback()
        if nonce is not None:
            if wire is not None:
                upload_stamp=upload_stamp or wire.last_upload_attempt
                if stamp is None and wire.last_message_attempt is not None:
                    stamp=wire.last_message_attempt;ack=c.Ack("unknown","active_send_interrupted_fee_marker"if wire.fee_marker_seen else "active_send_interrupted_no_replay",fee_alert=wire.fee_marker_seen)
                elif stamp is None and wire.fee_marker_seen:
                    ack=c.Ack("held","active_explicit_fee_marker_observed",fee_alert=True)
            try:
                return _result(fr,manifest,signature,phase,nonce,ack if stamp or ack.fee_alert else c.Ack("held","active_stage_held_no_replay"),
                    stamp,observed,before,after,upload_stamp)
            except BaseException:fr.db.rollback()
        raise
    finally:
        fr.db.sql("SELECT RELEASE_LOCK(%s)",(lock,))

class ActiveReceiveAuthority:
    """Only this exact source-pinned private class accepted by native inbound.
    Accepted CTA without provider ID is not fabricated activation. Exact owner
    provider inbound containing scoped cryptographic action token/desktop code
    is separate receipt evidence, bound to actual native accepted send epoch.
    """
    def __init__(self,fr,primary,sig,grant,grant_sig,claim):
        self.fr=fr;self.primary=primary;self.sig=sig;self.grant=grant;self.grant_sig=grant_sig;self.claim=claim
    def current(self):
        ctx=_load(self.fr,self.primary,self.sig);r,e,cfg,owner,uid,rows,rec,file,x,specs=ctx;ledger=_receipts(x)
        need(rec.state=="Receiving"and rec.claim_hash==self.claim and rec.receive_manifest==p.canonical(self.grant).decode()
             and rec.receive_signature==self.grant_sig and rec.receive_digest==p.digest(self.grant)and not rec.receive_receipt_sha
             and c.receive(self.grant,self.grant_sig,r,e,rec.dispatch_receipt_sha,ledger,now())
             and rec.receive_until==p.exact_time(self.grant["receive_until"]),"active_current_signed_receive")
        return ctx
    def receive_action(self,data,parsed):
        try:
            if type(data)is not dict or type(parsed)is not dict:return None
            ctx=self.current();r,e,cfg,owner,uid,rows,rec,file,x,specs=ctx
            if (data.get("expected_actor")!=owner.name or data.get("expected_uid")!=uid or data.get("account_key")!=r["account_key"]
                or data.get("oa_id")!=cfg.oa_id or type(data.get("src"))is not int or data["src"]!=1 or data.get("from_id")!=uid or data.get("to_id")!=cfg.oa_id
                or data.get("type")!="text"or not g.epoch(data.get("time"))):return None
            binding=b.lookup_action(parsed)
            if not binding or binding.secret_retired or binding.scope_kind not in ("Event","Meal"):return None
            tag=binding.scope_kind.lower();receipt=x[tag]["receipts"][-1];spec=specs[tag]
            if (receipt["phase"]!=("confirmation"if tag=="event"else "meal_reminder")or receipt["state"]!="accepted"or receipt["fee_alert"]
                or receipt["binding_hashes"]!=list(spec["mapping"].values())or binding.token_hash not in receipt["binding_hashes"]
                or spec["mapping"].get(binding.choice)!=binding.token_hash or not b._same_scope(binding,spec["scope"])
                or not g.epoch(receipt["attempted_epoch_ms"])or data["time"]<receipt["attempted_epoch_ms"]):return None
            if receipt["provider_message_hash"] is not None:
                if not binding.activated_on or binding.provider_message_hash!=receipt["provider_message_hash"]or binding.sent_epoch_ms!=str(receipt["attempted_epoch_ms"]):return None
            elif binding.activated_on or binding.provider_message_hash or binding.sent_epoch_ms:return None
            # Without documented provider ID, exact callback itself confirms
            # receipt of its unique scope. No fake provider ID or activation.
            return owner,binding,cfg,receipt
        except (Hold,g.Hold,ValueError,TypeError,KeyError,AttributeError):return None
def receive_private(manifest,signature,receive_manifest,receive_signature):
    need(c.ready(),"SOURCE_ONLY_HARD_HOLD")
    import frappe as fr
    from . import inbound,inbound_polling
    from collections import Counter
    need(reserve.private(fr)and type(manifest)is dict and p.hx(manifest.get("account_key")),"active_private_receive")
    lock=_lock(manifest);need(fr.db.sql("SELECT GET_LOCK(%s,0)",(lock,))==((1,),),"active_account_busy")
    authority=None;counts=Counter();by_child=Counter()
    def finish(success,reason):
        ctx=authority.current();r,e,cfg,owner,uid,rows,rec,file,x,specs=ctx
        result={"reason":reason,"outcomes":dict(counts),"recorded_event":by_child["Event"],"recorded_meal":by_child["Meal"],
                "no_provider_send":True,"no_global_cursor":True,"no_replay":True}
        digest=p.digest(result);fr.db.set_value(DOC,rec.name,{"state":"Closed"if success else "Receive held","receive_receipt_sha":digest})
        fr.db.commit();return {"status":"ACTIVE_BOTH_NATIVE_RESPONSES_RECORDED"if success else "ACTIVE_RECEIVE_HELD","receive_receipt_sha":digest,**result}
    try:
        ctx=_load(fr,manifest,signature);r,e,cfg,owner,uid,rows,rec,file,x,specs=ctx;ledger=_receipts(x)
        need(rec.state=="Awaiting response"and not any(rec.get(k)for k in ("receive_manifest","receive_signature","receive_digest","receive_until","receive_receipt_sha"))
             and rec.dispatch_receipt_sha==p.digest(ledger)and c.receive(receive_manifest,receive_signature,r,e,rec.dispatch_receipt_sha,ledger,now())
             and p.exact_time(receive_manifest["receive_until"])<=p.exact_time(manifest["valid_until"]),"active_exact_receive_grant")
        need(all(v["phase_claim"]is None for v in x.values())and len(set(ledger[1]["binding_hashes"]+ledger[2]["binding_hashes"]))==5,"active_exact_five_bindings")
        claim=rec.claim_hash  # immutable send claim continues; separate signed one-use receive grant.
        fr.db.set_value(DOC,rec.name,{"state":"Receiving","receive_manifest":p.canonical(receive_manifest).decode(),"receive_signature":receive_signature,
            "receive_digest":p.digest(receive_manifest),"receive_until":p.exact_time(receive_manifest["receive_until"])})
        fr.db.commit()
        authority=ActiveReceiveAuthority(fr,manifest,signature,receive_manifest,receive_signature,claim);authority.current()
        token=secure_oa.access_token(fr,cfg);need(secure_oa._secret(token),"active_receive_credential");fr.db.rollback()
        def current(secret):
            try:
                ctx=authority.current()
                return ctx[2]==cfg and ctx[4]==uid and secure_oa.access_token(fr,cfg)==secret and n._owns(fr,lock)
            except Exception:return False
            finally:fr.db.rollback()
        floor=min(x["attempted_epoch_ms"]for x in ledger[1:]);need(g.epoch(floor),"active_receive_floor")
        with transport.Wire(fr,cfg,token,uid,"receive",current)as wire:
            need(wire.check_account(),"active_receive_account")
            pages=old_receive.collect_owner_pages(wire.page,cfg.oa_id,uid,floor)
        del token
        candidates=[]
        for row,requested,observed in pages:
            if row["src"]!=1 or row["type"]!="text":continue
            parsed=g.parse_action(row["message"])
            if parsed is None:continue
            data={"schema":"vptutq-oa-conversation-reply-v1","account_key":r["account_key"],"expected_actor":owner.name,
                "expected_uid":uid,"oa_id":cfg.oa_id,"requested_epoch_ms":requested,"observed_epoch_ms":observed,"ambiguous_time":False,**row}
            try:scoped=authority.receive_action(data,parsed)
            finally:fr.db.rollback()
            if scoped is None:continue
            binding=scoped[1];key=("Event",binding.event_invitation)if binding.scope_kind=="Event"else ("Meal",binding.conference_invitation,binding.conference_meal)
            candidates.append((data,key))
        times=Counter((v["time"],k)for v,k in candidates)
        for data,key in sorted(candidates,key=lambda z:z[0]["time"]):
            data["ambiguous_time"]=times[(data["time"],key)]>1
            result=inbound._accept_timed(data,active=authority)
            state=result.get("status");need(state in ("recorded","held","duplicate","conflict"),"active_native_callback_status")
            fr.db.commit();counts[state]+=1
            if state=="recorded":by_child[key[0]]+=1
        return finish(by_child["Event"]>0 and by_child["Meal"]>0,"complete_owner_window")
    except BaseException:
        fr.db.rollback()
        if authority:
            try:return finish(False,"active_receive_unknown_no_replay")
            except BaseException:fr.db.rollback()
        raise
    finally:fr.db.sql("SELECT RELEASE_LOCK(%s)",(lock,))

