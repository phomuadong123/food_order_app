"""Native ordinary active acceptance callback authority. No generic public route."""
import json
from datetime import timedelta
import frappe
from frappe.utils import now_datetime,get_datetime
from food_order_app.conference import access,api as native
from . import api as a,event_notifications as n,event_service as events,government_bindings as b,government_reply_contract as g
from . import government_active_event_policy as policy,government_active_recipient as recipients,government_active_worker as worker,production_oa as prod,domain as d

class GeneralActiveReceiveAuthority:
    """Exact current accepted ordinary action only, never private owner grant."""
    def __init__(self,settings):
        self.settings=settings
    def actor(self,name,uid,account=None):
        if prod.approved_settings()!=self.settings or self.settings.transport!=policy.MODE or (account is not None and account!=prod.account_key(self.settings)):return None
        profile=access.profile(name,lock=True)
        return profile if profile and recipients.resolve(frappe,self.settings,profile,now_datetime())==uid else None
    def recognized(self,data,parsed):
        """Diagnostic only: exact current same-actor/account/recipient known
        accepted binding may produce a safe Held receipt, never a grant.
        Foreign or unrelated tokens/messages remain unlogged.
        """
        try:
            if (type(data)is not dict or type(parsed)is not dict or data.get("account_key")!=prod.account_key(self.settings)
                 or data.get("oa_id")!=self.settings.oa_id or data.get("type")!="text"or type(data.get("src"))is not int or data["src"]!=1
                 or data.get("from_id")!=data.get("expected_uid")or data.get("to_id")!=self.settings.oa_id or not g.epoch(data.get("time"))):return None
            profile=self.actor(data["expected_actor"],data["expected_uid"],data["account_key"])
            if profile is None:return None
            binding=b.lookup_action(parsed)
            if (not binding or binding.actor_zalo!=profile.name or binding.recipient_hash!=g.digest(data["expected_uid"])or binding.account_key!=data["account_key"]
                or not binding.get("active_acceptance_ref")or not binding.get("active_accepted_on")or not isinstance(binding.get("active_receipt_sha"),str)
                or not g.HEX.fullmatch(binding.active_receipt_sha)or binding.activated_on or binding.provider_message_hash or binding.sent_epoch_ms):return None
            if binding.scope_kind=="Meal"and not binding.event:
                from .government_active_conference import RESULT_ACTION
                log=frappe.db.get_value(native.EVENT,binding.active_acceptance_ref,("action","conference","invitation","recipient_zalo_user","details"),as_dict=True,for_update=True)
                if not log or log.action!=RESULT_ACTION or log.conference!=binding.conference or log.invitation!=binding.conference_invitation or log.recipient_zalo_user!=profile.name:return None
                detail=json.loads(log.details or "{}")
                if detail.get("transport")!=policy.MODE or detail.get("child")!=binding.conference_meal or detail.get("state")!="accepted":return None
            else:
                log=frappe.db.get_value("VPTUTQ Notice Log",binding.active_acceptance_ref,("phase","recipient_zalo","account_key","notice_key","outcome","verification_basis"),as_dict=True,for_update=True)
                if (not log or log.phase!="Result"or log.recipient_zalo!=profile.name or log.account_key!=data["account_key"]or log.notice_key!=binding.notice_key
                    or log.outcome!="OA accepted unverified"or not isinstance(log.verification_basis,str)or not log.verification_basis.startswith("active_event_receipt_sha256:")):return None
            stamp=binding.get("active_attempted_epoch_ms")
            reason="gov_action_not_activated"if binding.secret_retired or not isinstance(stamp,str)or not stamp.isascii()or not stamp.isdigit()or data["time"]<int(stamp)else "gov_binding_changed"
            return profile,binding,reason
        except (ValueError,TypeError,KeyError,AttributeError,g.Hold):return None
    def receive_action(self,data,parsed):
        try:
            if (type(data)is not dict or type(parsed)is not dict or data.get("account_key")!=prod.account_key(self.settings)
                or data.get("oa_id")!=self.settings.oa_id or data.get("type")!="text"or type(data.get("src"))is not int or data["src"]!=1
                or data.get("from_id")!=data.get("expected_uid")or data.get("to_id")!=self.settings.oa_id or not g.epoch(data.get("time"))):return None
            profile=self.actor(data["expected_actor"],data["expected_uid"],data["account_key"])
            if profile is None:return None
            uid=data["expected_uid"];binding=b.lookup_action(parsed)
            if (not binding or binding.secret_retired or binding.actor_zalo!=profile.name or binding.recipient_hash!=g.digest(uid)
                or binding.account_key!=data["account_key"]or not binding.get("active_acceptance_ref")or not binding.get("active_accepted_on")
                or not isinstance(binding.get("active_attempted_epoch_ms"),str)or not binding.active_attempted_epoch_ms.isascii()or not binding.active_attempted_epoch_ms.isdigit()
                or not g.epoch(int(binding.active_attempted_epoch_ms))or data["time"]<int(binding.active_attempted_epoch_ms)
                or binding.activated_on or binding.provider_message_hash or binding.sent_epoch_ms):return None
            if binding.scope_kind=="Event":
                event=events._event(binding.event,lock=True);invite=events._invite(event.name,profile.name,lock=True)
                if not invite or invite.name!=binding.event_invitation:return None
                scope,_=b.event_scope(account=data["account_key"],recipient=uid,profile=profile,notice_key=binding.notice_key,event=event,invite=invite)
                rows=frappe.db.sql("SELECT name FROM `tabVPTUTQ Event Notice` WHERE BINARY notice_key=BINARY %s AND BINARY event=BINARY %s AND BINARY recipient_zalo=BINARY %s AND BINARY invitation=BINARY %s LIMIT 2 FOR UPDATE",(binding.notice_key,event.name,profile.name,invite.name))
                table=a.NOTICE
            elif binding.scope_kind=="Meal":
                conf=native._conference(binding.conference,True);invite=native._invitation(conf,binding.conference_invitation)
                children=[x for x in conf.meals if x.name==binding.conference_meal]
                if invite.zalo_user!=profile.name or len(children)!=1:return None
                event=frappe.db.get_value(a.EVENT_MEAL,{"conference":conf.name},"event",for_update=True)
                if (event or None)!=(binding.event or None):return None
                scope,_=b.meal_scope(account=data["account_key"],recipient=uid,profile=profile,notice_key=binding.notice_key,conf=conf,invite=invite,meal=children[0],event=event)
                if event is None:
                    from . import government_active_conference as standalone
                    accepted=standalone.accepted_receipt(binding,scope)
                    if accepted is None:return None
                    return profile,binding,self.settings,accepted
                rows=frappe.db.sql("""SELECT m.name FROM `tabVPTUTQ Meal Notice` m JOIN `tabVPTUTQ Event Meal` l ON l.name=m.event_meal
                  WHERE BINARY m.notice_key=BINARY %s AND BINARY l.conference=BINARY %s AND BINARY m.recipient_zalo=BINARY %s AND BINARY m.invitation=BINARY %s LIMIT 2 FOR UPDATE""",
                  (binding.notice_key,conf.name,profile.name,invite.name));table=n.MEAL_NOTICE
            else:return None
            if len(rows)!=1 or not b._same_scope(binding,scope):return None
            ref=(table,rows[0][0]);row=frappe.get_doc(*ref,for_update=True);progress=json.loads(row.delivery_progress or "{}")
            matches=[r for r in progress.get("receipts",{}).values()if r.get("result_log")==binding.active_acceptance_ref]
            if (len(matches)!=1 or row.attempt_count!=1 or row.retry_requested_on or not worker.verify_receipt(frappe,matches[0],ref,row,scope,for_callback=True)
                or d.digest(matches[0])!=binding.active_receipt_sha or matches[0]["attempted_epoch_ms"]!=int(binding.active_attempted_epoch_ms)
                or binding.token_hash not in matches[0].get("binding_hashes",())):return None
            return profile,binding,self.settings,matches[0]
        except (g.Hold,n.Hold,d.Invalid,ValueError,TypeError,KeyError,AttributeError):return None
def candidates(settings,now,tail,limit):
    # Current strict resolver rechecks exact membership after actor lock.
    scope=recipients.member.account_scope();account=prod.account_key(settings)
    if not scope:return []
    rows=frappe.db.sql("""SELECT u.name, o.oa_uid AS zalo_id, MIN(b.active_accepted_on) AS floor,c.last_polled_on
      FROM `tabVPTUTQ OA Action Binding` b JOIN `tabZalo User Map` u ON BINARY u.name=BINARY b.actor_zalo
      JOIN `tabVPTUTQ OA Follower` o ON BINARY o.app_uid=BINARY u.zalo_id AND BINARY o.account_scope=BINARY %s
      LEFT JOIN `tabVPTUTQ OA Poll Checkpoint` c ON c.account_key=%s AND c.recipient_zalo=u.name AND c.recipient_uid_hash=SHA2(o.oa_uid,256) AND c.route_kind='Government active event'
      WHERE b.account_key=%s AND b.active_accepted_on IS NOT NULL AND b.active_acceptance_ref IS NOT NULL AND b.secret_retired=0
      AND b.cutoff>=%s AND b.recipient_hash=SHA2(o.oa_uid,256) AND (c.lease_until IS NULL OR c.lease_until<=%s)AND(c.next_poll_on IS NULL OR c.next_poll_on<=%s)
      GROUP BY u.name,o.oa_uid,c.last_polled_on ORDER BY c.last_polled_on ASC,u.name ASC LIMIT %s""",
      (scope,account,account,now-timedelta(hours=tail),now,now,limit),as_dict=True)
    frappe.db.rollback();return rows

