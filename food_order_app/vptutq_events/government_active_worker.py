"""Normal selected recipient active Gov OA notices, separate from owner pilot.
Native notice/actor/file/response scope and durable claims retained. Provider
source HARD HOLD until independent ordinary active-event policy signer.
"""
import hashlib,json,time
from urllib.parse import urlencode
import frappe
from frappe.utils import now_datetime,get_datetime
from food_order_app import secure_oa
from food_order_app.conference import api as native,access
from . import api as a,event_service as events,domain as d,event_notifications as n,notice_audit as audit
from . import government_bindings as b,government_reply_contract as g,government_worker as old
from . import owner_pilot_active_contract as contract,government_active_event_policy as policy,government_active_recipient as recipient
from . import government_active_event_wire as wire,production_oa as prod
from .notice_engine import Plan,Step

def need(v,k):
    if not v:raise n.Hold(k)
def scope_digest(scope):
    return d.digest([str(scope.get(k)or "")for k in b.SCOPE_FIELDS])if scope else None
def _snapshot(context,steps,file):
    out=[]
    for item in steps:
        if item.file_digest:out.append({"name":item.name,"file":{"name":file[0],"size":len(file[1]),"sha256":item.file_digest,"present":True}})
        else:out.append({"name":item.name,"message":item.message})
    return {"steps":out,"source":"current_intent","transport":policy.MODE}
def _desc(ref,row,profile,parent,conf,settings,now):
    need(row and profile and parent and row.recipient_zalo==profile.name and row.state in ("Planned","Sending"),"active_event_notice_scope")
    created=frappe.db.get_value(ref[0],row.name,"creation",for_update=True)
    need(created and get_datetime(created)>=settings.government_cutover,"active_event_prospective_only")
    uid=recipient.resolve(frappe,settings,profile,now);need(uid,"active_event_current_following_required")
    account=prod.account_key(settings);file=None;scope=None;mapping={};before=None
    if ref[0]==a.NOTICE:
        if row.kind=="Creator":
            need(row.recipient_zalo==parent.creator_zalo and not row.invitation and row.purpose=="Recap","active_event_creator_scope")
            steps,before=n._event_steps(row,now,parent)
        else:
            need(row.kind=="Guest","active_event_guest_scope")
            invite=old._event_invite(row,parent,profile)
            need(invite and invite.is_current and invite.guest_visible and invite.notify_selected,"active_event_current_invited_selected")
            if row.purpose in ("Invitation","Reminder")and d.can_respond(events._deadline(parent),get_datetime(parent.ends_on),now):
                scope,activation=b.event_scope(account=account,recipient=uid,profile=profile,notice_key=row.notice_key,event=parent,invite=invite)
                before=scope["cutoff"]
                if row.purpose=="Invitation":
                    need(row.milestone in ("creation","before_24h","before_1h"),"active_event_invitation_milestone")
                    file=n._file(parent);need(file and g.valid_file(*file),"active_event_file_invalid")
                else:
                    need(row.milestone in ("creation","before_24h","before_1h"),"active_event_reminder_milestone")
                    # Existing verified invitation is accepted unchanged.
                    # Prospective ordinary active notices may use an exact
                    # immutable accepted file+CTA receipt, not mark it Sent.
                    first=frappe.db.get_value(a.NOTICE,{"event":parent.name,"invitation":row.invitation,"kind":"Guest","purpose":"Invitation"},("name","state","verification_state","notice_key","delivery_progress"),as_dict=True,for_update=True)
                    known=bool(first and first.state=="Sent"and first.verification_state=="Verified success")
                    if first and first.state=="Needs review"and first.verification_state=="OA accepted unverified":
                        initial,_=b.event_scope(account=account,recipient=uid,profile=profile,notice_key=first.notice_key,event=parent,invite=invite)
                        entries=json.loads(first.delivery_progress or "{}").get("receipts",{})
                        seq=policy.policy(frappe,settings)
                        known=bool(set(entries)=={"invitation_file","confirmation"}and all(verify_receipt(frappe,entries[k],(a.NOTICE,first.name),first,initial)for k in ("invitation_file","confirmation"))
                            and (entries["invitation_file"].get("file_verified")is True or seq and seq["file_sequence"]=="provider_accepted_ordered_after_owner_proof"))
                    need(known,"active_event_prior_invitation_unverified")
                reference,mapping=b.ensure_bindings(scope,now)
                text=g.render_text(title=parent.title,start=get_datetime(parent.starts_on),end=get_datetime(parent.ends_on),cutoff=before,
                    real_name=profile.get("real_name")or "",venue=parent.venue,summary=parent.summary,organizer=parent.organizer,
                    link=settings.origin+"/su-kien?"+urlencode({"event":parent.name}),reference=reference,mode="event",
                    has_file=bool(file),file_name=file[0]if file else None,reminder=row.purpose=="Reminder",pilot_test=False)
                msg=g.redacted_message(text,mapping,mode="oa.query.show",kind="event")
                steps=(Step("invitation_file",file_digest=hashlib.sha256(file[1]).hexdigest()),Step("confirmation",msg))if file else (Step("reminder",msg),)
            else:
                # Expired invitation must not become generic text; status and
                # deadline-independent reminder retain native existing rules.
                need(row.purpose in ("Status","Reminder"),"active_event_response_closed")
                steps,before=n._event_steps(row,now,parent)
                need(all(step.message and set(step.message)=={"text"}for step in steps),"active_event_unapproved_step")
    else:
        need(ref[0]==n.MEAL_NOTICE and conf and native._state(conf,now)in(native.OPEN,native.SCHEDULED)
             and now<get_datetime(parent.meal_ends_on),"active_event_meal_window")
        invite,child=old._meal_invite(row,conf,profile)
        # Native linked meal invitation selection and exact single child.
        need(invite.zalo_user==profile.name,"active_event_meal_invite")
        scope,_=b.meal_scope(account=account,recipient=uid,profile=profile,notice_key=row.notice_key,conf=conf,invite=invite,meal=child,event=parent.event)
        before=min(scope["cutoff"],get_datetime(parent.meal_ends_on));need(now<before,"active_event_meal_deadline")
        reference,mapping=b.ensure_bindings(scope,now)
        text=g.render_text(title=conf.conference_name,start=get_datetime(parent.meal_starts_on),end=get_datetime(parent.meal_ends_on),
            cutoff=before,venue=conf.venue,real_name=profile.get("real_name")or "",link=settings.origin+access.auth_path(conf.name),
            reference=reference,mode="meal",meal_label=f"{child.meal_period} {get_datetime(child.meal_date):%d/%m/%Y}",pilot_test=False)
        steps=(Step("meal_reminder",g.redacted_message(text,mapping,mode="oa.query.show",kind="meal")),)
    context,_=n._intent(ref,row,profile,parent,conf,now);context["recipient_uid"]=uid;context["account_key"]=account
    plan=Plan(d.digest(["active-event-notice-v1",row.notice_key,account,scope_digest(scope)]),uid,tuple(steps),file=file,send_before=before)
    return {"scope":scope,"mapping":mapping,"plan":plan,"snapshot":_snapshot(context,steps,file),"context":context}
def _phase(step):
    if step.file_digest:return "invitation_file"
    if step.message and "attachment"in step.message:return step.name
    return "reminder_text"if step.name=="reminder"else step.name

RECEIPT_FIELDS={"mode","notice_ref","notice_key","scope_digest","account_key","actor_zalo","recipient_hash","phase","state","reason","fee_alert","attempted_epoch_ms","observed_epoch_ms","observed_on","upload_epoch_ms","provider_message_hash","quota_before","quota_after","fee_accounting_verified","file_verified","binding_hashes","claim_log","result_log"}
def verify_receipt(fr,receipt,ref,row,scope,*,for_callback=False):
    """Read immutable native log digest and exact scope; no assumed provider ID."""
    try:
        if type(receipt)is not dict or set(receipt)!=RECEIPT_FIELDS or receipt.get("mode")!=policy.MODE or receipt.get("notice_ref")!=list(ref)or receipt.get("notice_key")!=row.notice_key:
            return False
        if receipt.get("scope_digest")!=scope_digest(scope)or receipt.get("account_key")!=scope["account_key"]or receipt.get("recipient_hash")!=scope["recipient_hash"]or receipt.get("actor_zalo")!=scope["actor_zalo"]:
            return False
        if (receipt["state"]!="accepted"or receipt["fee_alert"]is not False or receipt["fee_accounting_verified"]is not False
            or type(receipt["file_verified"])is not bool or not g.epoch(receipt["attempted_epoch_ms"])or not isinstance(receipt["result_log"],str)
            or not isinstance(receipt["claim_log"],str)or receipt["result_log"]==receipt["claim_log"]
            or receipt["provider_message_hash"]is not None and not g.HEX.fullmatch(receipt["provider_message_hash"])):return False
        before=receipt["quota_before"]
        if type(before)is not list or len(before)!=2 or any(type(x)is not int for x in before)or not 1<=before[0]<=before[1]:return False
        if receipt["observed_epoch_ms"]is not None and (not g.epoch(receipt["observed_epoch_ms"])or receipt["observed_epoch_ms"]<receipt["attempted_epoch_ms"]):return False
        result=fr.db.get_value(audit.LOG,receipt["result_log"],("name","notice_id","notice_key","recipient_zalo","account_key","phase","step","attempt_no","outcome","verification_basis","attempted_on","accepted_on","content_sha256","provider_message_id","observed_on"),as_dict=True,for_update=True)
        if (not result or result.notice_id!=ref[1]or result.notice_key!=row.notice_key or result.recipient_zalo!=scope["actor_zalo"]or result.account_key!=scope["account_key"]
            or result.phase!="Result"or result.step!=receipt["phase"]or type(result.attempt_no)is not int or result.attempt_no!=1 or result.outcome!="OA accepted unverified"
            or result.verification_basis!="active_event_receipt_sha256:"+d.digest({k:v for k,v in receipt.items()if k!="result_log"})
            or result.attempted_on!=audit.site_time(receipt["attempted_epoch_ms"])or not result.accepted_on
            or str(result.observed_on).replace(" ","T")!=str(get_datetime(receipt["observed_on"])).replace(" ","T")
            or (g.digest(g.mid(result.provider_message_id))if g.mid(result.provider_message_id)else None)!=receipt["provider_message_hash"]):return False
        claim=fr.db.get_value(audit.LOG,receipt["claim_log"],("notice_id","notice_key","recipient_zalo","account_key","phase","step","attempt_no","outcome","content_sha256","observed_on"),as_dict=True,for_update=True)
        if (not claim or claim.phase!="Claim"or claim.notice_id!=ref[1]or claim.notice_key!=row.notice_key or claim.recipient_zalo!=scope["actor_zalo"]
            or claim.account_key!=scope["account_key"]or claim.step!=receipt["phase"]or type(claim.attempt_no)is not int or claim.attempt_no!=1
            or claim.outcome!="Claimed"or claim.content_sha256!=result.content_sha256 or claim.observed_on>result.observed_on):return False
        if for_callback and receipt["phase"]not in ("confirmation","reminder","meal_reminder"):return False
        return True
    except (TypeError,ValueError,KeyError,AttributeError):return False

class ActiveStore(n.FrappeNoticeStore):
    def __init__(self,settings):
        super().__init__(account_key=prod.account_key(settings));self.settings=settings;self.spec=None;self.problem=None;self.lock=policy.account_lock(self._account_key)
    def due(self,now,limit):
        from . import owner_pilot_reservation_native as reserve
        reserved=frozenset(reserve.active_reserved_refs(frappe,now))
        # At most two exact owner notice refs; release native reservation locks
        # before the ordinary read scan. Overfetch backfills reserved rows so
        # unrelated users cannot be starved by holding pilot notices.
        frappe.db.rollback()
        if len(reserved)>2:raise n.Hold("invalid_owner_pilot_reservation")
        rows=[]
        for doctype in n.TABLES:
            values=frappe.db.sql(f"""
                SELECT name,due_on FROM `tab{doctype}` WHERE creation>=%s AND due_on<=%s
                 AND (state='Planned' OR (state IN ('Needs review','Cancelled')
                       AND evaluated_on IS NULL AND COALESCE(attempt_count,0)=0
                       AND COALESCE(failure_code,'')<>'notice_worker_interrupted'))
                ORDER BY due_on,name LIMIT %s
            """,(self.settings.government_cutover,now,limit+len(reserved)),as_dict=True)
            rows.extend((get_datetime(value.due_on),doctype,value.name) for value in values)
        result=[(doctype,name) for _,doctype,name in sorted(rows) if (doctype,name) not in reserved][:limit]
        # The due scan is only a hint. Never keep that older REPEATABLE READ
        # snapshot across a later atomic claim or metadata edit.
        frappe.db.rollback()
        return result
    def allow_begin(self,row):
        return row.state=="Planned"and old._zero_attempt(row)and not row.evaluated_on and not self._progress(row)
    def intended(self,ref,row,profile,parent,conf,now):
        base=n._intent(ref,row,profile,parent,conf,now)
        if not self.allow_begin(row):return base
        frappe.db.savepoint("vptutq_normal_active_prepare")
        try:
            self.spec=_desc(ref,row,profile,parent,conf,self.settings,now)
            return self.spec["context"],self.spec["snapshot"]
        except (g.Hold,n.Hold)as e:
            frappe.db.rollback(save_point="vptutq_normal_active_prepare");self.problem=str(e)
        except Exception:
            frappe.db.rollback(save_point="vptutq_normal_active_prepare");self.problem="active_event_scope_unavailable"
        return base
    def planned(self,ref,row,profile,parent,conf,now):
        if self.problem or self.spec is None:raise n.Hold(self.problem or "active_event_unavailable")
        return self.spec["plan"]
    def _check(self,claim,row,profile,parent,conf,now):
        need(prod.approved_settings()==self.settings and policy.owns(frappe,self.lock),"active_event_current_policy")
        spec=_desc(claim.ref,row,profile,parent,conf,self.settings,now)
        need(spec["plan"].fingerprint==claim.plan.fingerprint and spec["plan"].recipient==claim.plan.recipient
             and spec["snapshot"]==self.spec["snapshot"]and spec["scope"]==self.spec["scope"],"active_event_exact_scope_changed")
        progress=self._progress(row);accepted=progress.get("acknowledged",[]);names=[v.name for v in claim.plan.steps]
        need(type(accepted)is list and accepted==names[:len(accepted)]and set(progress.get("receipts",{}))==set(accepted),"active_event_exact_prior_receipts")
        for phase in accepted:
            receipt=progress["receipts"][phase]
            need(spec["scope"]is not None and receipt.get("phase")==phase and verify_receipt(frappe,receipt,claim.ref,row,spec["scope"]),"active_event_immutable_prior_receipt")
            if phase=="invitation_file":
                seq=policy.policy(frappe,self.settings)
                need(receipt.get("file_verified")is True or seq and seq["file_sequence"]=="provider_accepted_ordered_after_owner_proof","active_event_file_before_confirmation")
        return spec
    def claim_step(self,claim,step,now):
        row,profile,parent,conf=self._lock_context(claim.ref);now=now_datetime()
        try:
            need(row and row.state=="Sending"and row.attempt_count==1 and claim.attempt==1 and not row.retry_requested_on,"active_event_notice_claim")
            progress=self._progress(row);names=[x.name for x in claim.plan.steps];accepted=progress["acknowledged"]
            need(progress["fingerprint"]==claim.plan.fingerprint and progress["account_key"]==self._account_key and not progress["active_step"]
                 and names[:len(accepted)]==accepted and len(accepted)<len(names)and names[len(accepted)]==step,"active_event_one_step")
            self._check(claim,row,profile,parent,conf,now)
            context,snapshot=audit.evaluation_context(progress["evaluation_log"])
            log=audit.append(context,phase="Claim",attempt_no=1,step=step,observed_on=now,outcome="Claimed",content=audit.step_snapshot(snapshot,step))
            progress["active_step"]=step;progress["active_claim_log"]=log
            self._write(claim.ref,{"delivery_progress":d.canonical(progress)})
            return True
        except Exception:
            frappe.db.rollback();return False
    def current(self,claim,step,secret):
        try:
            row,profile,parent,conf=self._lock_context(claim.ref)
            need(row and row.state=="Sending"and row.attempt_count==1 and not row.retry_requested_on,"active_event_current_attempt")
            progress=self._progress(row);need(progress["fingerprint"]==claim.plan.fingerprint and progress["active_step"]==step and progress["account_key"]==self._account_key,"active_event_current_stage")
            self._check(claim,row,profile,parent,conf,now_datetime())
            log=frappe.db.get_value(audit.LOG,progress["active_claim_log"],("phase","notice_id","notice_key","step","attempt_no","outcome","recipient_zalo","account_key","content_sha256"),as_dict=True)
            return bool(log and log.phase=="Claim"and log.notice_id==claim.ref[1]and log.notice_key==row.notice_key and log.step==step and type(log.attempt_no)is int and log.attempt_no==1 and log.outcome=="Claimed"
                and log.recipient_zalo==row.recipient_zalo and log.account_key==self._account_key and log.content_sha256==d.digest(audit.step_snapshot(self.spec["snapshot"],step))
                and not frappe.db.exists(audit.LOG,{"notice_id":claim.ref[1],"notice_key":row.notice_key,"phase":"Result","step":step,"attempt_no":1})
                and policy.owns(frappe,self.lock)and secure_oa.access_token(frappe,self.settings)==secret)
        except Exception:return False
        finally:frappe.db.rollback()
    def halt_before_stage(self,claim,reason):
        row,progress=self._active(claim)
        if row is None:return
        if progress.get("active_step"):
            frappe.db.rollback();return  # durable in-flight stays explicit unknown
        context,snapshot=audit.evaluation_context(progress["evaluation_log"])
        self._blocked(context,snapshot,claim.attempt,now_datetime(),progress.get("acknowledged",()),None,reason)
        self._write(claim.ref,{"state":"Needs review","failure_code":reason,
            "verification_state":"OA accepted unverified"if progress.get("acknowledged")else "Not attempted","retry_requested_on":None})
    def resolve_payload(self,claim,step,secret):
        need(self.current(claim,step.name,secret),"active_event_current_before_materialization")
        try:
            mode=_phase(step)
            if step.file_digest:return None
            if mode in wire.TEXT_STEPS:return {"recipient":{"user_id":claim.plan.recipient},"message":step.message}
            return contract.button_message(claim.plan.recipient,step.message,lambda h,k:b.resolve_token(self.spec["scope"],h,k),"confirmation"if mode=="reminder"else mode)
        finally:frappe.db.rollback()
    def result(self,claim,step,outcome,stamp,observed,before,after,upload_stamp,file_verified,continue_ok):
        row,profile,parent,conf=self._lock_context(claim.ref);t=now_datetime()
        need(row and row.state=="Sending"and row.attempt_count==1 and not row.retry_requested_on and row.recipient_zalo==self.spec["context"]["recipient_zalo"] and row.notice_key==self.spec["context"]["notice_key"],"active_event_result_claim")
        x=self._progress(row);need(x["active_step"]==step.name and x["fingerprint"]==claim.plan.fingerprint,"active_event_result_CAS")
        # Revalidate current scope before binding/next stage. If the actual
        # wire returned after scope drift, persist only safe result to the
        # exact prior claimed notice, never activate binding/continue.
        try:spec=self._check(claim,row,profile,parent,conf,t);current_ok=True
        except (n.Hold,g.Hold):spec=self.spec;current_ok=False;continue_ok=False
        accepted=outcome.state=="accepted";marker=outcome.fee_alert
        scope=spec["scope"];mapping=spec["mapping"]if _phase(step)in ("confirmation","meal_reminder","reminder")else {}
        receipt={"mode":policy.MODE,"notice_ref":list(claim.ref),"notice_key":row.notice_key,"scope_digest":scope_digest(scope),
          "account_key":self._account_key,"actor_zalo":row.recipient_zalo,"recipient_hash":g.digest(claim.plan.recipient),
          "phase":step.name,"state":outcome.state,"reason":outcome.reason,"fee_alert":marker,"attempted_epoch_ms":stamp,
          "observed_epoch_ms":observed,"observed_on":t.isoformat(timespec="microseconds"),"upload_epoch_ms":upload_stamp,
          "provider_message_hash":g.digest(outcome.message_id)if outcome.message_id else None,"quota_before":list(before)if before else None,
          "quota_after":list(after)if after else None,"fee_accounting_verified":False,"file_verified":bool(file_verified),"binding_hashes":list(mapping.values()),
          "claim_log":x["active_claim_log"]}
        context,snapshot=audit.evaluation_context(x["evaluation_log"])
        status="OA accepted unverified"if accepted else "Failed confirmed"if outcome.state=="rejected"else "Unknown"if stamp else "Not attempted"
        basis="active_event_receipt_sha256:"+d.digest(receipt)
        result=audit.append(context,phase="Result",attempt_no=1,step=step.name,observed_on=t,outcome=status,reason=outcome.reason,
            content_sha=d.digest(audit.step_snapshot(snapshot,step.name)),attempted_on=audit.site_time(stamp),upload_attempted_on=audit.site_time(upload_stamp),
            accepted_on=t if accepted else None,provider_message_id=outcome.message_id,verification_basis=basis)
        receipt["result_log"]=result
        if accepted and not marker and mapping and current_ok:
            need(verify_receipt(frappe,receipt,claim.ref,row,scope,for_callback=True),"active_event_exact_accepted_receipt")
            b.activate_active(scope,mapping,receipt,result,t)
        x["receipts"][step.name]=receipt;x["active_step"]=None;x.pop("active_claim_log",None)
        if accepted and not marker:x["acknowledged"].append(step.name)
        next_ok=accepted and not marker and current_ok and continue_ok and len(x["acknowledged"])<len(claim.plan.steps)
        reason="active_event_scope_changed_after_wire"if not current_ok else outcome.reason if next_ok or not accepted or marker else (outcome.reason if outcome.reason=="active_event_postquota_unavailable"else "active_event_file_unverified"if step.file_digest and not continue_ok else "active_event_provider_accepted_unverified")
        self._write(claim.ref,{"state":"Sending"if next_ok else "Needs review","verification_state":status,"failure_code":reason,
            "delivery_progress":d.canonical(x),"retry_requested_on":None,"attempted_on":audit.site_time(stamp)or row.attempted_on,
            "accepted_on":t if accepted else row.accepted_on})
        # Durable exact readback after commit.
        afterrow=self._get(claim.ref);need(self._progress(afterrow)["receipts"][step.name]==receipt,"active_event_durable_result")
        frappe.db.rollback();return next_ok

def _run_one(settings,ref):
    store=ActiveStore(settings);lock=store.lock
    if frappe.db.sql("SELECT GET_LOCK(%s,0)",(lock,))!=((1,),):return "busy"
    try:
        claim=store.begin(ref,now_datetime(),max_lateness_seconds=settings.max_lateness_seconds)
        if not claim:return "not_claimed"
        for step in claim.plan.steps:
            if not store.claim_step(claim,step.name,now_datetime()):
                store.halt_before_stage(claim,"active_event_scope_changed_before_wire");return "held"
            before=after=stamp=observed=upload_stamp=None;verified=False;obj=None
            outcome=contract.Ack("held","active_event_prewire_hold");continue_ok=True
            try:
                secret=secure_oa.access_token(frappe,settings);frappe.db.rollback()
                need(secure_oa._secret(secret),"active_event_credential")
                phase=_phase(step)
                with wire.Wire(frappe,settings,secret,claim.plan.recipient,phase,lambda tok:store.current(claim,step.name,tok))as obj:
                    need(obj.account(),"active_event_verified_account")
                    if step.file_digest:
                        q=obj.quota_read(2);need(q and q[0]>=2,"active_event_insufficient_pair_quota")
                        upload,upload_stamp=obj.upload(claim.plan.file);need(upload,"active_event_upload_unknown")
                        payload=contract.file_message(claim.plan.recipient,upload);del upload
                    else:payload=store.resolve_payload(claim,step,secret)
                    required=2 if step.file_digest else 1
                    before=obj.quota_read(required);need(before and before[0]>=required,"active_event_free_quota_unavailable")
                    outcome,stamp,observed=obj.send(payload);del payload
                    try:after=obj.quota_read()
                    except Exception:after=None
                    if obj.fee_marker:outcome=contract.Ack(outcome.state,"active_event_explicit_fee_marker",outcome.message_id,True)
                    if step.file_digest:
                        seq=policy.policy(frappe,settings);frappe.db.rollback()
                        if outcome.state=="accepted"and not outcome.fee_alert and outcome.message_id:
                            expected={"file":{"message_id":outcome.message_id,"recipient":claim.plan.recipient,"attempted_epoch_ms":stamp,"expected_kind":"file","account_key":store._account_key}}
                            proof=prod.match_conversation_records(settings.oa_id,claim.plan.recipient,expected,obj.page).get("file",{})
                            verified=proof.get("verified")is True
                        # A readback with explicit fee marker or unknown post
                        # active quota is not an admissible continuation proof.
                        # Do not let last available free slot send a file alone.
                        if obj.fee_marker:outcome=contract.Ack(outcome.state,"active_event_explicit_fee_marker",outcome.message_id,True)
                        elif after is None and outcome.state=="accepted":
                            outcome=contract.Ack("accepted","active_event_postquota_unavailable",outcome.message_id,False)
                        continue_ok=bool(seq and after is not None and not obj.fee_marker and
                            (verified or seq["file_sequence"]=="provider_accepted_ordered_after_owner_proof"))
            except Exception:
                frappe.db.rollback()
                if obj:
                    upload_stamp=upload_stamp or obj.upload_attempt
                    if stamp is None and obj.message_attempt:
                        stamp=obj.message_attempt;outcome=contract.Ack("unknown","active_event_send_interrupted",fee_alert=obj.fee_marker)
                    if obj.fee_marker:outcome=contract.Ack(outcome.state,"active_event_explicit_fee_marker",outcome.message_id,True)
            if not store.result(claim,step,outcome,stamp,observed,before,after,upload_stamp,verified,continue_ok):
                return "accepted_unverified"if outcome.state=="accepted"and not outcome.fee_alert else "held_no_replay"
        return "accepted_unverified"
    except Exception:
        frappe.db.rollback()
        # Durable Sending/in-flight claim remains; never replay ambiguity.
        return "interrupted_no_replay"
    finally:frappe.db.sql("SELECT RELEASE_LOCK(%s)",(lock,))

def run_configured(settings,*,offline=None,reconcile=None):
    if prod.approved_settings()!=settings or not policy.policy(frappe,settings)or frappe.db.get_single_value("System Settings","time_zone")!="Asia/Ho_Chi_Minh":
        frappe.db.rollback();return {"delivery_enabled":False,"reason":"active_event_policy_unavailable","active_offline_evaluation_deferred":True,"provider_calls":0}
    frappe.db.rollback()
    from collections import Counter
    counts=Counter()
    # Operational fairness bound only, NOT a provider allowance.
    for ref in ActiveStore(settings).due(now_datetime(),20):counts[_run_one(settings,ref)]+=1
    return {"delivery_enabled":True,"mode":policy.MODE,"outcomes":dict(counts)}

