"""Separate ordinary active event/meal policy. Source off by default."""
from datetime import datetime,timedelta
from hashlib import sha256
from . import owner_pilot_atomic_contract as sig,government_reply_contract as g
from food_order_app import secure_oa
MODE="zalo-v2-government-active-events"
POLICY="vptutq_government_active_event_policy"
SCHEMA="vptutq-government-active-event-policy-v1"
SIGNER_PUBLIC_KEY_HEX='6831f719a708b9712f71c34ed21ab54aa7e27ebafb103e2f05460250c6588934'
FIELDS={"schema","site","origin","app_id","oa_id","credential_name","issued_on","valid_until","cutover",
        "official_free_policy_sha","exclusive_writer_evidence_sha","approval_sha","file_sequence","no_paid_fallback","no_retry"}
def validate(manifest,signature,settings,now):
    try:
        return (sig.hx(SIGNER_PUBLIC_KEY_HEX)and type(manifest)is dict and set(manifest)==FIELDS and manifest["schema"]==SCHEMA
                and (manifest["site"],manifest["origin"],manifest["app_id"],manifest["oa_id"],manifest["credential_name"])==
                    (settings.site,settings.origin,settings.app_id,settings.oa_id,settings.config_name)
                and sig.exact_time(manifest["issued_on"])<=now<sig.exact_time(manifest["valid_until"])
                and sig.exact_time(manifest["cutover"])==settings.government_cutover
                and all(sig.hx(manifest[k])for k in ("official_free_policy_sha","exclusive_writer_evidence_sha","approval_sha"))
                and manifest["file_sequence"]in ("verified_file_first","provider_accepted_ordered_after_owner_proof")
                and manifest["no_paid_fallback"]is True and manifest["no_retry"]is True
                and sig.verifies(manifest,signature,SIGNER_PUBLIC_KEY_HEX))
    except (TypeError,ValueError,KeyError,AttributeError):return False
def policy(fr,settings):
    from frappe.utils import now_datetime
    c=fr.conf
    if (getattr(fr.local,"request",None)is not None or getattr(fr.flags,"in_test",False)
            or settings.transport!=MODE or settings.government_button_mode!="oa.query.show"
            or c.get("vptutq_event_notice_provider_approved")is not True or c.get("vptutq_event_notice_transport")!=MODE
            or not secure_oa.required(c)or not secure_oa.matches(fr,settings)
            or type(c.get("vptutq_oa_follower_sync_oa_type"))is not int or c["vptutq_oa_follower_sync_oa_type"]!=4):return None
    x=c.get(POLICY)
    if type(x)is not dict or set(x)!={"manifest","signature"}or not validate(x["manifest"],x["signature"],settings,now_datetime()):return None
    # Normal transport must not overlap an active private owner reservation.
    if fr.db.sql("SELECT name FROM `tabVPTUTQ OA Owner Pilot` WHERE state IN ('Dispatching','Receiving') OR (state IN ('Reserved','Prepared','Awaiting response') AND reserved_until>%s) LIMIT 1",(now_datetime(),)):return None
    return x["manifest"]
def account_lock(account):
    if not sig.hx(account):raise g.Hold("active_event_account")
    return "vptutq-gov-active:"+account[:40]
def owns(fr,lock):
    return fr.db.sql("SELECT IS_USED_LOCK(%s)=CONNECTION_ID()",(lock,))==((1,),)



def web_conference_enabled(fr):
    # Nonsecret signed policy precheck for native authorized conference UI.
    # Actual provider worker independently enforces secure native scope.
    from types import SimpleNamespace
    from food_order_app.release_policy import production_origin
    from . import follower_membership
    from frappe.utils import now_datetime
    c=fr.conf
    try:
        origin=production_origin();site=str(getattr(fr.local,"site","")or "")
        cutover=datetime.strptime(c["vptutq_government_active_event_from"],"%Y-%m-%d %H:%M:%S")
        settings=SimpleNamespace(site=site,origin=origin,config_name=c["vptutq_event_notice_zalo_config"],app_id=c["vptutq_event_notice_zalo_app_id"],
            oa_id=c["vptutq_event_notice_zalo_oa_id"],government_cutover=cutover)
        x=c[POLICY]
        return (c.get("vptutq_event_notice_provider_approved")is True and c.get("vptutq_event_notice_transport")==MODE
            and c.get("vptutq_conference_notification_transport")==MODE and secure_oa.required(c)
            and origin=="https://"+site and c.get("vptutq_event_notice_site")==site and c.get("vptutq_event_notice_origin")==origin
            and type(c.get("vptutq_oa_follower_sync_oa_type"))is int and c["vptutq_oa_follower_sync_oa_type"]==4
            and follower_membership.account_scope()and type(x)is dict and set(x)=={"manifest","signature"}
            and validate(x["manifest"],x["signature"],settings,now_datetime())and now_datetime()>=cutover)
    except (TypeError,ValueError,KeyError,AttributeError):return False
