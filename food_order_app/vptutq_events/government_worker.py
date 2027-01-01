"""Production-only Government OA V2 event/linked-meal worker.

Uses the existing notice rows and durable step state machine. No network until
explicit approved secure Gov reply mode, exact context and committed claims.
"""
from datetime import datetime,timedelta
from hashlib import sha256
import json
import time
from urllib.parse import urlencode

import frappe
import requests
from frappe.utils import get_datetime,now_datetime
from food_order_app import secure_oa
from food_order_app.conference import api as native,access
from . import api as a, domain as d, event_service as events
from . import event_notifications as n, government_reply_contract as g
from . import government_bindings as b, notice_audit as audit, production_oa as prod,oa_identity
from .notice_engine import Plan,Step,Claim
from .oa_contract import Outcome,ACK,REJECTED,UNCERTAIN

def now_ms():return time.time_ns()//1_000_000

class FixedGovHttp:
    def __init__(self,session,settings,token,context=None,*,pilot=None):
        if pilot is not None and not prod._pilot_authority(pilot):raise g.Hold("gov_transport_unapproved")
        self.session=session;self.settings=settings;self.token=token;self.context=context;self.calls=0;self.pilot=pilot
    def approved(self,method=None,url=None):
        if self.pilot is not None:
            return self.pilot.wire_allowed(self.settings,self.context,account_only=method=="GET" and url==g.ACCOUNT_URL) and prod._token(self.settings,pilot=self.pilot)==self.token
        return (prod.approved_settings()==self.settings and self.settings.transport==g.MODE
                and prod._token(self.settings)==self.token)
    def __call__(self,method,url,*,json=None,files=None):
        # No external URL/redirect/provider fallback or alternate identity.
        if not (self.approved() if self.pilot is None else self.approved(method,url)) or not secure_oa.configure_session(frappe,self.session,self.settings):
            raise g.Hold("gov_transport_unapproved")
        if method=="GET" and url==g.ACCOUNT_URL and json is None and files is None:
            args={}
        elif method=="POST" and self.context and self.context.valid(now_ms()):
            if url==g.QUOTA_URL and files is None and json=={"message_id":self.context.incoming_id}:
                args={"json":json}
            elif (url==g.REPLY_URL and files is None and isinstance(json,dict) and set(json)=={"recipient","message"}
                    and json["recipient"]=={"message_id":self.context.incoming_id} and isinstance(json["message"],dict)):
                args={"json":json}
            elif (url==g.UPLOAD_URL and json is None and isinstance(files,dict) and set(files)=={"file"}
                    and isinstance(files["file"],tuple) and len(files["file"])==2 and g.valid_file(*files["file"])):
                args={"files":files}
            else:raise g.Hold("gov_transport_invalid")
        else:raise g.Hold("gov_transport_invalid")
        started=now_ms();self.calls+=1  # actual wire invocation, including unknown transport outcome
        with self.session.request(method,url,headers={"access_token":self.token},timeout=(5,15),
                verify=True,allow_redirects=False,stream=True,**args) as response:
            return prod._read_json(response),started

def _utc_ms(local):
    # Native site clock is confirmed by the current approved scheduler before
    # scanning. Vietnam local naive data is interpreted in its fixed +07 zone.
    from datetime import timezone
    from zoneinfo import ZoneInfo
    return int(local.replace(tzinfo=ZoneInfo("Asia/Ho_Chi_Minh")).astimezone(timezone.utc).timestamp()*1000)

def _prospective(ref,row,settings):
    created=frappe.db.get_value(ref[0],row.name,"creation",for_update=True)
    if not created or get_datetime(created)<settings.government_cutover:
        raise g.Hold("gov_legacy_notice")

def _event_invite(row,parent,profile):
    invite=frappe.get_doc(a.GUEST,row.invitation,for_update=True) if row.invitation else None
    if not invite or invite.event!=parent.name or invite.zalo_user!=profile.name:
        raise g.Hold("gov_recipient_scope")
    return invite

def _meal_invite(row,conf,profile):
    invite=native._invitation(conf,row.invitation)
    if invite.zalo_user!=profile.name or len(conf.meals)!=1:
        raise g.Hold("gov_recipient_scope")
    return invite,conf.meals[0]

WAIT_REASONS=("gov_no_relevant_reply","past_milestone")

def _zero_attempt(row):
    def empty_count(value):return value is None or type(value) is int and value==0
    return bool(row and empty_count(row.attempt_count) and not row.retry_requested_on
                and not row.attempted_on and not row.accepted_on and not row.verified_on
                and not row.verification_next_on and empty_count(row.verification_attempt_count))


def _scope_digest(desc):
    scope=desc["scope"]
    return d.digest(["gov-wait-v1",[str(scope.get(k) or "") for k in b.SCOPE_FIELDS],desc["purpose"],
                     str(desc["before"]),desc["title"],sha256(desc["file"][1]).hexdigest() if desc["file"] else ""])


def _waiting(row):
    if not _zero_attempt(row) or row.state!="Needs review" or row.failure_code not in WAIT_REASONS or not row.evaluated_on:return None
    try:
        raw=json.loads(row.delivery_progress or "{}")
        if set(raw)!={"gov_wait"}:return None
        marker=raw["gov_wait"]
        if not isinstance(marker,dict) or set(marker)!={"scope_digest","checked_on","first_on"}:return None
        if not g.HEX.fullmatch(marker["scope_digest"]):return None
        for key in ("checked_on","first_on"):
            t=datetime.fromisoformat(marker[key]);
            if t.tzinfo is not None:return None
        if datetime.fromisoformat(marker["checked_on"])<datetime.fromisoformat(marker["first_on"]):return None
        if str(get_datetime(row.evaluated_on))!=marker["first_on"]:return None
        return marker
    except (TypeError,ValueError,KeyError,AttributeError):return None


def _locked_description(ref,row,profile,parent,conf,settings,now,*,pilot=None):
    """Existing authoritative scope guard first, no alternate eligibility."""
    if not row or (row.state not in ("Planned","Sending") and _waiting(row) is None):raise g.Hold("gov_notice_state")
    _prospective(ref,row,settings)
    if ref[0]==a.NOTICE:
        prior=n._event_plan(row,now,profile,parent) if pilot is None else n._event_plan(row,now,profile,parent,pilot=pilot)
        if row.kind!="Guest" or row.purpose not in ("Invitation","Reminder"):
            raise g.Hold("gov_purpose_requires_related_request")
        if not d.can_respond(events._deadline(parent),get_datetime(parent.ends_on),now):
            raise g.Hold("gov_response_closed")
        invite=_event_invite(row,parent,profile)
        scope,activation=b.event_scope(account=prod.account_key(settings),recipient=prior.recipient,profile=profile,
                   notice_key=row.notice_key,event=parent,invite=invite)
        title=parent.title;purpose=row.purpose
        # A specific title command is sufficient only if it identifies one
        # current selected event for this actual recipient.
        b.unique_event_request(profile,parent,now)
        desc={"scope":scope,"activation":activation,"recipient":prior.recipient,"title":title,
                "purpose":purpose,"before":prior.send_before,"file":prior.file if purpose=="Invitation" else None,
                "start":get_datetime(parent.starts_on),"end":get_datetime(parent.ends_on),"venue":parent.venue,
                "organizer":parent.organizer,"summary":parent.summary,
                "link":settings.origin+"/su-kien?"+urlencode({"event":parent.name}),"real_name":profile.get("real_name") or ""}
        if pilot is not None:
            desc["meal_line"]=pilot.linked_meal_caption(ref,now) is True
            if not pilot.verify_desc(ref,desc,row,now):raise g.Hold("gov_scope_changed")
        return desc
    prior=n._meal_plan(row,now,profile,parent,conf) if pilot is None else n._meal_plan(row,now,profile,parent,conf,pilot=pilot)
    invite,meal=_meal_invite(row,conf,profile)
    scope,activation=b.meal_scope(account=prod.account_key(settings),recipient=prior.recipient,profile=profile,
                notice_key=row.notice_key,conf=conf,invite=invite,meal=meal,event=parent.event)
    title=conf.conference_name
    b.unique_meal_request(profile,conf,meal,title,now)
    desc={"scope":scope,"activation":activation,"recipient":prior.recipient,"title":title,
            "purpose":"Meal reminder","before":prior.send_before,"file":None,
            "start":get_datetime(parent.meal_starts_on),"end":get_datetime(parent.meal_ends_on),
            "venue":conf.venue,"organizer":"","summary":"","link":settings.origin+access.auth_path(conf.name),
            "real_name":profile.get("real_name") or "",
            "meal_label":f"{meal.meal_period} ngày {get_datetime(meal.meal_date):%d/%m/%Y}"}
    if pilot is not None and not pilot.verify_desc(ref,desc,row,now):raise g.Hold("gov_scope_changed")
    return desc

def _safe_snapshot(desc,plan):
    out=[]
    for step in plan.steps:
        if step.file_digest:
            out.append({"name":step.name,"file":{"name":desc["file"][0],"size":len(desc["file"][1]),
                         "sha256":step.file_digest,"present":True}})
        else:out.append({"name":step.name,"message":step.message})
    return {"steps":out,"source":"current_intent","transport":"government_v2_reply"}

class GovStore(n.FrappeNoticeStore):
    def __init__(self,settings,*,pilot=None):
        if pilot is None:super().__init__(account_key=prod.account_key(settings))
        else:super().__init__(account_key=prod.account_key(settings),pilot=pilot)
        self.settings=settings;self.hint=None;self.context=None;self.problem=None;self.plan=None;self.wait=None;self.recovery=False
    def _description(self,ref,row,profile,parent,conf,now):
        if self.pilot is None:return _locked_description(ref,row,profile,parent,conf,self.settings,now)
        return _locked_description(ref,row,profile,parent,conf,self.settings,now,pilot=self.pilot)

    def due(self,now,limit):
        waiting_limit=min(5,max(1,limit//4)); normal=super().due(now,max(1,limit-waiting_limit)); candidates=[]
        for table in n.TABLES:
            # The 48h provider window measures the NEW inbound request,
            # never the age of the original due milestone. Restrict native
            # waiting candidates to the exact still-open prospective object.
            join=("JOIN `tabVPTUTQ Event` e ON e.name=w.event" if table==a.NOTICE else
                  "JOIN `tabVPTUTQ Event Meal` l ON l.name=w.event_meal JOIN `tabMeal Conference` c ON c.name=l.conference")
            cutoff=("e.ends_on>%s AND e.response_deadline>%s" if table==a.NOTICE else "l.meal_ends_on>%s AND c.deadline>%s")
            rows=frappe.db.sql(f"""SELECT w.name,w.evaluated_on,w.due_on,
                CASE WHEN JSON_VALID(w.delivery_progress) THEN JSON_UNQUOTE(JSON_EXTRACT(w.delivery_progress,'$.gov_wait.checked_on')) ELSE NULL END AS checked
                FROM `tab{table}` w {join} WHERE w.state='Needs review' AND w.failure_code IN (%s,%s)
                AND COALESCE(w.attempt_count,0)=0 AND w.attempted_on IS NULL AND w.accepted_on IS NULL AND w.verified_on IS NULL
                AND w.due_on<=%s AND w.creation>=%s AND w.evaluated_on IS NOT NULL AND {cutoff}
                AND w.delivery_progress LIKE %s ORDER BY checked,w.due_on,w.name LIMIT %s""",
                (*WAIT_REASONS,now,self.settings.government_cutover,now,now,'%"gov_wait"%',waiting_limit),as_dict=True)
            for row in rows:
                try:checked=datetime.fromisoformat(row.checked)
                except (ValueError,TypeError):continue
                if checked<=now-timedelta(minutes=2):candidates.append((checked,table,row.name))
        frappe.db.rollback()
        return normal+[(table,name) for _,table,name in sorted(candidates)[:max(0,min(waiting_limit,limit-len(normal)))]]

    def eligible_begin(self,row,now):
        return super().eligible_begin(row,now) or bool(self.recovery and self.context and _waiting(row) and get_datetime(row.due_on)<=now)

    def allow_begin(self,row):
        return super().allow_begin(row) or bool(self.recovery and self.context and _waiting(row))

    def allow_late(self,row,now):
        # A fresh verified inbound request for the current exact scope is not
        # an automatic resend of a missed schedule. Zero prior claims only.
        if not (_zero_attempt(row) and self.context and self.hint and self.plan and now<self.hint["before"]
                and self.context.occurred_ms>=_utc_ms(get_datetime(row.due_on))):return False
        if row.state=="Planned":return not bool(self._progress(row))
        return bool(self.recovery and _waiting(row))

    def begin_progress(self,row):
        return {} if self.recovery and _waiting(row) and self.plan else super().begin_progress(row)

    def hold_metadata(self,row,now,reason,unconfigured):
        # Preserve original evaluation and a sealed zero-attempt scope, never
        # convert an unknown/partial/rejected transmission into waiting.
        if not unconfigured and reason in WAIT_REASONS and _zero_attempt(row) and row.state=="Planned" and self.hint and self.hint["before"]>now:
            if not self._progress(row):return {"delivery_progress":d.canonical({"gov_wait":{"scope_digest":_scope_digest(self.hint),"first_on":str(now),"checked_on":str(now)}})}
        return {}

    def touch_wait(self,ref):
        row,profile,parent,conf=self._lock_context(ref); marker=_waiting(row)
        try:
            if not marker or not self.wait or marker!=self.wait:return False
            current=self._description(ref,row,profile,parent,conf,now_datetime())
            if marker["scope_digest"]!=_scope_digest(current):
                self._write(ref,{"failure_code":"gov_scope_changed"});return False
            # Only bounded private check time changes, no new log or claim.
            marker["checked_on"]=str(now_datetime())
            self._write(ref,{"delivery_progress":d.canonical({"gov_wait":marker})});return True
        except (g.Hold,n.Hold) as exc:
            if marker and self.wait==marker:
                if str(exc) in ("gov_scope_changed","gov_response_closed","registration_window_closed","response_window_closed","event_ended","gov_recipient_scope","gov_request_ambiguous"):
                    self._write(ref,{"failure_code":"gov_scope_changed"})
                else:
                    marker["checked_on"]=str(now_datetime());self._write(ref,{"delivery_progress":d.canonical({"gov_wait":marker})})
            return False
        except Exception:return False
        finally:frappe.db.rollback()

    def describe(self,ref):
        row,profile,parent,conf=self._lock_context(ref)
        try:
            now=now_datetime(); self.wait=_waiting(row)
            if not n._eligible_due(row,now) and not self.wait:return None
            desc=self._description(ref,row,profile,parent,conf,now)
            if self.wait and (self.wait["scope_digest"]!=_scope_digest(desc) or now>=desc["before"]):raise g.Hold("gov_scope_changed")
            return desc
        finally:frappe.db.rollback()

    def prepare(self,ref):
        try:
            self.hint=self.describe(ref)
            if self.hint is None:raise g.Hold("gov_notice_state")
            desc=self.hint
            scope=desc["scope"]
            allowed=g.request_texts(desc["title"],meal=scope["scope_kind"]=="Meal")
            pages=[]
            for offset in (0,10,20):
                page=prod.conversation_page(self.settings,desc["recipient"],offset,10) if self.pilot is None else prod.conversation_page(self.settings,desc["recipient"],offset,10,pilot=self.pilot)
                pages.append(page)
                if page.get("state")!="ok" or page.get("short"):break
            self.context=g.select_reply(pages,account=self._account_key,oa=self.settings.oa_id,
                recipient=desc["recipient"],purpose_key=b.purpose_key(scope,desc["purpose"]),
                allowed_texts=allowed,after_ms=max(_utc_ms(desc["activation"]),_utc_ms(datetime.fromisoformat(self.wait["first_on"])) if self.wait else 0),now_ms=now_ms())
            if self.pilot is not None:
                try:
                    if not self.pilot.verify_context(self.context,now_ms()):raise g.Hold("gov_context_scope")
                finally:frappe.db.rollback()
            self.recovery=bool(self.wait)
        except (g.Hold,n.Hold) as exc:self.problem=str(exc)
        except Exception:self.problem="gov_context_unavailable"

    def intended(self,ref,row,profile,parent,conf,now):
        ctx,legacy=super().intended(ref,row,profile,parent,conf,now)
        if self.problem or self.hint is None or self.context is None or not self.allow_begin(row):
            return ctx,legacy
        # Do not reserve an older pre-milestone inbound token merely to hold
        # a late row. A recovery requires a new request after the due time.
        if (not row.retry_requested_on and (now-get_datetime(row.due_on)).total_seconds()>self.settings.max_lateness_seconds
                and self.context.occurred_ms<_utc_ms(get_datetime(row.due_on))):
            self.problem="gov_no_relevant_reply";return ctx,legacy
        frappe.db.savepoint("vptutq_gov_prepare")
        try:
            desc=self._description(ref,row,profile,parent,conf,now)
            if not b._same_scope(desc["scope"],self.hint["scope"]) or desc["recipient"]!=self.context.recipient:
                raise g.Hold("gov_scope_changed")
            if self.recovery:
                marker=_waiting(row)
                if not marker or marker!=self.wait or marker["scope_digest"]!=_scope_digest(desc) or now>=desc["before"]:
                    raise g.Hold("gov_scope_changed")
            if b.purpose_key(desc["scope"],desc["purpose"])!=self.context.purpose_key:
                raise g.Hold("gov_context_scope")
            b.reserve_context(desc["scope"],self.context,now)
            reference,bindings=b.ensure_bindings(desc["scope"],now)
            mode="meal" if desc["scope"]["scope_kind"]=="Meal" else "event"
            if desc["file"] and not g.valid_file(*desc["file"]):raise g.Hold("gov_file_invalid")
            text=g.render_text(title=desc["title"],start=desc["start"],end=desc["end"],cutoff=desc["before"],
                venue=desc["venue"],organizer=desc["organizer"],summary=desc["summary"],real_name=desc["real_name"],
                link=desc["link"],reference=reference,mode=mode,has_file=bool(desc["file"]),
                reminder=desc["purpose"]=="Reminder",meal_label=desc.get("meal_label"),
                file_name=desc["file"][0] if desc["file"] else None,pilot_test=self.pilot is not None,
                meal_line=desc.get("meal_line") is True)
            message=g.redacted_message(text,bindings,mode=self.settings.government_button_mode,kind=mode)
            if desc["file"]:
                fname,data=desc["file"]
                if not g.valid_file(fname,data):raise g.Hold("gov_file_invalid")
                steps=(Step("invitation_file",file_digest=sha256(data).hexdigest()),Step("confirmation",message))
            else:
                steps=(Step("meal_reminder" if mode=="meal" else "reminder",message),)
            key=d.digest(["gov-notice-v1",row.notice_key,self.context.incoming_hash])
            self.plan=Plan(key,desc["recipient"],steps,file=desc["file"],send_before=desc["before"])
            self.hint=desc
            return ctx,_safe_snapshot(desc,self.plan)
        except (g.Hold,n.Hold) as exc:
            frappe.db.rollback(save_point="vptutq_gov_prepare");self.problem=str(exc)
        except Exception:
            frappe.db.rollback(save_point="vptutq_gov_prepare");self.problem="gov_binding_invalid"
        return ctx,legacy

    def planned(self,ref,row,profile,parent,conf,now):
        if self.problem or self.plan is None:raise n.Hold(self.problem or "gov_plan_unavailable")
        return self.plan

    def check_additional_step(self,claim,row,profile,parent,conf,step,now):
        try:
            current=self._description(claim.ref,row,profile,parent,conf,now)
            if (not b._same_scope(current["scope"],self.hint["scope"]) or current["recipient"]!=claim.plan.recipient
                    or current["before"]!=claim.plan.send_before or current["file"]!=claim.plan.file):
                raise n.Hold("gov_scope_changed")
        except g.Hold as e:raise n.Hold(str(e))

    def current(self,claim):
        try:
            if self.pilot is None:
                if prod.approved_settings()!=self.settings:return False
            elif not self.pilot.settings_current(self.settings):return False
            row,profile,parent,conf=self._lock_context(claim.ref)
            if not row or row.state!="Sending" or int(row.attempt_count or 0)!=claim.attempt:return False
            progress=self._progress(row)
            if progress.get("fingerprint")!=claim.plan.fingerprint or not progress.get("active_step"):
                return False
            self.check_additional_step(claim,row,profile,parent,conf,progress["active_step"],now_datetime())
            return True
        except Exception:return False
        finally:frappe.db.rollback()

    def current_begin(self,claim):
        if self.pilot is None:return False
        try:
            if not self.pilot.settings_current(self.settings):return False
            row,profile,parent,conf=self._lock_context(claim.ref)
            if not row or row.state!="Sending" or int(row.attempt_count or 0)!=1 or claim.attempt!=1:return False
            progress=self._progress(row)
            if progress.get("fingerprint")!=claim.plan.fingerprint or progress.get("active_step") or progress.get("acknowledged") or progress.get("receipts") or progress.get("account_key")!=self._account_key:return False
            self.check_additional_step(claim,row,profile,parent,conf,claim.plan.steps[0].name,now_datetime())
            return True
        except Exception:return False
        finally:frappe.db.rollback()

    def resolve(self,claim,token_hash,choice):
        if not self.current(claim):raise g.Hold("gov_scope_changed")
        try:return b.resolve_token(self.hint["scope"],token_hash,choice)
        finally:frappe.db.rollback()

    def on_step_ack(self,claim,step,outcome,now):
        exact=next((item for item in claim.plan.steps if item.name==step),None)
        if not exact or exact.file_digest:return
        buttons=exact.message["attachment"]["payload"]["buttons"]
        choices=g.EVENT_CHOICES if self.hint["scope"]["scope_kind"]=="Event" else g.MEAL_CHOICES
        hashes={choice:button["payload"]["binding_hash"] for choice,button in zip(choices,buttons)}
        if len(hashes)!=len(choices):raise g.Hold("gov_binding_activation")
        b.activate(self.hint["scope"],hashes,outcome.message_id,outcome.message_attempted_epoch_ms,now)

    def held(self,claim,step,result):
        row,progress=self._active(claim)
        if not row:return False
        if progress.get("active_step")!=step:
            frappe.db.rollback();return False
        context,snapshot=audit.evaluation_context(progress["evaluation_log"])
        item=audit.step_snapshot(snapshot,step)
        audit.append(context,phase="Result",attempt_no=claim.attempt,step=step,observed_on=now_datetime(),
             outcome="Not attempted",reason=result.reason,content_sha=d.digest(item),upload_attempted_on=audit.site_time(result.upload_ms))
        self._blocked(context,snapshot,claim.attempt,now_datetime(),progress.get("acknowledged",()),step,"prior_step_blocked")
        progress["gov_outcome"]={"step":step,"reason":result.reason,"quota_before":result.quota_before}
        self._write(claim.ref,{"state":"Needs review","failure_code":result.reason,"verification_state":"Not attempted",
                              "delivery_progress":d.canonical(progress)})
        return True

    def stop_after_file(self,claim):
        row,progress=self._active(claim)
        if not row:return False
        context,snapshot=audit.evaluation_context(progress["evaluation_log"])
        self._blocked(context,snapshot,claim.attempt,now_datetime(),progress.get("acknowledged",()),"invitation_file","gov_file_acceptance_unverified")
        self._write(claim.ref,{"state":"Needs review","failure_code":"gov_file_acceptance_unverified",
                              "verification_state":"OA accepted unverified"})
        return True

def _verify_file(settings,store,claim,result):
    # Immediate independent exact conversation record before confirmation.
    receipt={"message_id":result.message_id,"recipient":claim.plan.recipient,
             "attempted_epoch_ms":result.attempted_ms,"expected_kind":"file",
             "account_key":store._account_key,"text_sha256":None}
    proof=prod.verify_messages(settings,claim.plan.recipient,{"invitation_file":receipt}) if store.pilot is None else prod.verify_messages(settings,claim.plan.recipient,{"invitation_file":receipt},pilot=store.pilot)
    return proof.get("invitation_file",{}).get("verified") is True

def _run_one(settings,session,token,ref,*,pilot=None):
    if pilot is not None and (not prod._pilot_authority(pilot) or pilot.ref!=ref):return "held"
    store=GovStore(settings) if pilot is None else GovStore(settings,pilot=pilot);store.prepare(ref)
    if store.wait and not store.recovery:
        store.touch_wait(ref);return "waiting_request"
    claim=store.begin(ref,now_datetime(),max_lateness_seconds=settings.max_lateness_seconds)
    if not claim:return "not_claimed"
    if pilot is not None and not pilot.bind_claim(store,claim,store.context):
        store.isolate_exception(ref);return "held"
    http=FixedGovHttp(session,settings,token,store.context) if pilot is None else FixedGovHttp(session,settings,token,store.context,pilot=pilot)
    try:result,_=http("GET",g.ACCOUNT_URL)
    except Exception:result=None
    account_ok=g.same_account(result,settings.oa_id)
    steps=claim.plan.steps
    # Read exact previous accepted outbound IDs from current durable progress.
    try:
        row=store._get(ref);progress=store._progress(row)
        ids=tuple(v["message_id"] for v in progress.get("receipts",{}).values())
    finally:frappe.db.rollback()
    if "invitation_file" in claim.acknowledged and len(claim.acknowledged)<len(steps):
        prior=progress.get("receipts",{}).get("invitation_file",{})
        if not prior.get("verified"):
            store.stop_after_file(claim);return "held"
    for index,step in enumerate(steps[len(claim.acknowledged):],start=len(claim.acknowledged)):
        if store.claim_step(claim,step.name,now_datetime()) is not True:return "held"
        if not account_ok:
            store.held(claim,step.name,g.Result("held","gov_account_unverified"));return "held"
        if claim.plan.send_before and now_datetime()>=claim.plan.send_before:
            store.held(claim,step.name,g.Result("held","gov_response_closed"));return "held"
        adapter=g.ReplyTransport(http,now_ms,store.context,lambda:store.current(claim) and http.approved())
        remaining=len(steps)-index
        try:
            if step.file_digest:
                fname,data=claim.plan.file
                if sha256(data).hexdigest()!=step.file_digest:raise g.Hold("gov_file_changed")
                result=adapter.send_file(fname,data,remaining=remaining,previous_ids=ids)
            else:
                msg=g.materialize_message(step.message,lambda h,c:store.resolve(claim,h,c),mode=settings.government_button_mode)
                result=adapter.send(msg,remaining=remaining,previous_ids=ids)
        except g.Hold as e:result=g.Result("held",str(e))
        except Exception:result=g.Result("uncertain","gov_response_unknown")
        if result.state=="held":
            store.held(claim,step.name,result);return "held"
        state={"acknowledged":ACK,"rejected":REJECTED,"uncertain":UNCERTAIN}[result.state]
        if not store.finish_outcome(claim,step.name,Outcome(state,result.message_id,result.recipient,result.attempted_ms,result.upload_ms,result.reason,result.quota_before,result.quota_after),now_datetime()):
            return "unresolved"
        if state!=ACK:return result.state
        ids+= (result.message_id,)
        if step.file_digest:
            if not _verify_file(settings,store,claim,result):
                store.stop_after_file(claim);return "partial"
    return "pending_verification"

def run_configured(settings,*,offline=None,reconcile=None):
    """No provider authorization comes from a web request or legacy mode."""
    if (prod.approved_settings()!=settings or settings.transport!=g.MODE
            or frappe.db.get_single_value("System Settings","time_zone")!="Asia/Ho_Chi_Minh"):
        frappe.db.rollback()
        return {"delivery_enabled":False,**(offline("provider_unconfigured") if callable(offline) else {})}
    try:
        token=prod._token(settings)
        if not token:raise g.Hold("gov_transport_unapproved")
        b.retire_expired();frappe.db.commit()
    except Exception:
        frappe.db.rollback()
        return {"delivery_enabled":False,**(offline("provider_configuration_unavailable") if callable(offline) else {})}
    counts={}
    with requests.Session() as session:
        # Cap due rows per tick, each existing durable row still evaluated.
        for ref in GovStore(settings).due(now_datetime(),20):
            try:value=_run_one(settings,session,token,ref)
            except Exception:
                GovStore(settings).isolate_exception(ref);value="interrupted"
            counts[value]=counts.get(value,0)+1
        from .government_conference import recover_waiting
        counts["standalone_wait_checked"]=recover_waiting(settings,session,token,limit=5)
    proof=reconcile(lambda recipient,steps:prod.verify_messages(settings,recipient,steps),account_key=prod.account_key(settings)) if callable(reconcile) else {}
    return {"delivery_enabled":True,"mode":g.MODE,"outcomes":counts,**proof}
