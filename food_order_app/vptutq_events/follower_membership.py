"""Read-only business membership; never changes daily activation or OA delivery."""
from datetime import timedelta
import os
import re
import frappe
from frappe.utils import now_datetime
from food_order_app.release_policy import production_origin
from .domain import digest

OBS="VPTUTQ OA Follower"
PROOF="VPTUTQ OA Membership Proof"
FRESHNESS=timedelta(hours=48)
RECHECK_INTERVAL=timedelta(hours=1)


def _uid(value):
    return (value if isinstance(value,str) and re.fullmatch(r"[1-9][0-9]{0,18}",value,re.ASCII)
            and int(value)<=9223372036854775807 else None)


def secure():
    value=frappe.conf.get("vptutq_oa_secure_enabled")
    return value is not None and value is not False


def account_scope():
    c=frappe.conf
    if c.get("vptutq_oa_secure_enabled") is not True:return None
    origin=production_origin()
    site=str(getattr(frappe.local,"site","") or "")
    app=_uid(c.get("vptutq_oa_app_id"));oa=_uid(c.get("vptutq_oa_id"))
    if (not origin or origin!="https://"+site or not app or not oa or app!=_uid(os.getenv("ZALO_APP_ID"))
            or c.get("vptutq_oa_site")!=site or c.get("vptutq_oa_origin")!=origin
            or c.get("vptutq_oa_follower_sync_site")!=site or c.get("vptutq_oa_follower_sync_origin")!=origin
            or c.get("vptutq_oa_follower_sync_app_id")!=app or c.get("vptutq_oa_follower_sync_oa_id")!=oa
            or any(c.get(k) for k in ("vptutq_disposable_test_scope","vptutq_qa_site","vptutq_production_staging","vptutq_local_acceptance_enabled"))):
        return None
    # Non-secret coordinates only: native secure credential resolver is
    # intentionally unavailable in web requests.
    return digest(["vptutq-oa-followers-v1",site,app,oa])


def _alias(alias):
    if alias not in ("u","old"):raise ValueError("Invalid native map alias")
    return alias


def shape(alias,observation):
    u=_alias(alias)
    if observation not in ("o","s"):raise ValueError("Invalid observation alias")
    o=observation
    return f"""BINARY {o}.app_uid=BINARY {u}.zalo_id
      AND {o}.app_uid REGEXP '^[1-9][0-9]{{0,18}}$' AND {o}.oa_uid REGEXP '^[1-9][0-9]{{0,18}}$'
      AND {o}.app_uid NOT REGEXP '[^0-9]' AND {o}.oa_uid NOT REGEXP '[^0-9]'
      AND (CHAR_LENGTH({o}.app_uid)<19 OR BINARY {o}.app_uid<=BINARY '9223372036854775807')
      AND (CHAR_LENGTH({o}.oa_uid)<19 OR BINARY {o}.oa_uid<=BINARY '9223372036854775807')
      AND (BINARY {o}.state=BINARY 'Linked' AND BINARY {o}.linked_map=BINARY {u}.name AND LENGTH(COALESCE({o}.hold_reason,''))=0
        OR BINARY {o}.state=BINARY 'Pending' AND BINARY {o}.hold_reason=BINARY 'existing_identity_preserved' AND LENGTH(COALESCE({o}.linked_map,''))=0
        OR BINARY {o}.state=BINARY 'Historical' AND BINARY {o}.hold_reason=BINARY 'legacy_identity_confirmed'
           AND BINARY {o}.oa_uid=BINARY {o}.app_uid AND LENGTH(COALESCE({o}.linked_map,''))=0)
      AND NOT EXISTS (SELECT 1 FROM `tabZalo User Map` other_map
        WHERE BINARY other_map.name<>BINARY {u}.name
          AND (BINARY other_map.zalo_id=BINARY {o}.app_uid OR BINARY other_map.zalo_id=BINARY {o}.oa_uid))
      AND NOT EXISTS (SELECT 1 FROM `tabVPTUTQ OA Follower` other_obs
        WHERE BINARY other_obs.name<>BINARY {o}.name AND (
          BINARY other_obs.linked_map=BINARY {u}.name OR
          BINARY other_obs.app_uid=BINARY {o}.app_uid OR BINARY other_obs.app_uid=BINARY {o}.oa_uid OR
          BINARY other_obs.oa_uid=BINARY {o}.app_uid OR BINARY other_obs.oa_uid=BINARY {o}.oa_uid))"""


def predicate(alias="u", *, now=None):
    """Same fixed SQL predicate for principal, row selection and page counts.
    Latest explicit positive/negative proof wins. Initial observation is
    positive only during freshness; listing absence is never unfollow.
    """
    u=_alias(alias)
    native=f"{u}.oa_follower=1 AND COALESCE({u}.zalo_id,'')<>''"
    if not secure():return native,()
    relation=f"""(BINARY known.linked_map=BINARY {u}.name OR
        BINARY known.app_uid=BINARY {u}.zalo_id OR BINARY known.oa_uid=BINARY {u}.zalo_id)"""
    legacy=f"""({native} AND NOT EXISTS (
        SELECT 1 FROM `tabVPTUTQ OA Follower` known WHERE {relation}))"""
    scope=account_scope()
    if not scope:return legacy,()
    now=now if now is not None else now_datetime();cutoff=now-FRESHNESS
    tracked=f"""EXISTS (SELECT 1 FROM `tabVPTUTQ OA Follower` o
        WHERE BINARY o.account_scope=BINARY %s AND {shape(u,"o")}
        AND (
          (NOT EXISTS (SELECT 1 FROM `tabVPTUTQ OA Membership Proof` ph WHERE BINARY ph.observation=BINARY o.name)
            AND o.observed_at BETWEEN %s AND %s)
          OR EXISTS (SELECT 1 FROM `tabVPTUTQ OA Membership Proof` p
            WHERE BINARY p.observation=BINARY o.name
              AND BINARY p.name=BINARY (SELECT pl.name FROM `tabVPTUTQ OA Membership Proof` pl
                WHERE BINARY pl.observation=BINARY o.name ORDER BY pl.checked_at DESC,pl.name DESC LIMIT 1)
              AND BINARY p.account_scope=BINARY o.account_scope AND BINARY p.oa_uid=BINARY o.oa_uid
              AND BINARY p.app_uid=BINARY o.app_uid AND BINARY p.membership_state=BINARY 'Following' AND p.checked_at BETWEEN %s AND %s
              AND NOT EXISTS (SELECT 1 FROM `tabVPTUTQ OA Membership Proof` conflict
                 WHERE BINARY conflict.observation=BINARY o.name AND conflict.checked_at=p.checked_at
                   AND BINARY conflict.name<>BINARY p.name
                   AND (BINARY COALESCE(conflict.membership_state,'')<>BINARY 'Following' OR NOT(BINARY conflict.account_scope<=>BINARY o.account_scope)
                     OR NOT(BINARY conflict.oa_uid<=>BINARY o.oa_uid) OR NOT(BINARY conflict.app_uid<=>BINARY o.app_uid))))))"""
    return f"({legacy} OR {tracked})",(scope,cutoff,now,cutoff,now)


def follows(user):
    if not user or not getattr(user,"zalo_id",None):return False
    if not secure():return bool(user.oa_follower)
    if not getattr(user,"name",None):return False
    sql,params=predicate()
    return bool(frappe.db.sql(f"""SELECT u.name FROM `tabZalo User Map` u
        WHERE BINARY u.name=BINARY %s AND BINARY u.zalo_id=BINARY %s AND ({sql}) LIMIT 1""",
        (user.name,user.zalo_id,*params)))


def candidates(scope,limit,*,positive_uids=None):
    if not secure() or account_scope()!=scope or type(limit) is not int or not 1<=limit<=251:return []
    # Government V2 does not report negative membership. Only current listed
    # positives are eligible for recheck, never due-but-absent observations.
    positive_filter="";params=()
    if positive_uids is not None:
        if (not isinstance(positive_uids,tuple) or not 1<=len(positive_uids)<=10000
                or any(not _uid(uid) for uid in positive_uids) or len(set(positive_uids))!=len(positive_uids)):return []
        positive_filter=" AND BINARY o.oa_uid IN %s"
        params=(positive_uids,)
    return frappe.db.sql(f"""SELECT o.name,o.oa_uid,o.app_uid
      FROM `tabVPTUTQ OA Follower` o
      INNER JOIN `tabZalo User Map` u ON BINARY u.zalo_id=BINARY o.app_uid
      WHERE BINARY o.account_scope=BINARY %s AND {shape("u","o")}{positive_filter}
        AND COALESCE((SELECT MAX(p.checked_at) FROM `tabVPTUTQ OA Membership Proof` p
          WHERE BINARY p.observation=BINARY o.name),o.observed_at)<=%s
      ORDER BY COALESCE((SELECT MAX(p.checked_at) FROM `tabVPTUTQ OA Membership Proof` p
          WHERE BINARY p.observation=BINARY o.name),o.observed_at),o.name
      LIMIT %s""",(scope,*params,now_datetime()-RECHECK_INTERVAL,limit),as_dict=True)


def append_proof(scope,run,observation,detail):
    if (getattr(frappe.local,"request",None) is not None or frappe.session.user!="Administrator"
            or account_scope()!=scope or not isinstance(detail,dict)
            or detail.get("oa_uid")!=observation.oa_uid
            or type(detail.get("is_follower")) is not bool):return False
    if not _uid(observation.oa_uid) or not _uid(observation.app_uid):return False
    matches=frappe.db.sql(f"""SELECT o.name FROM `tabVPTUTQ OA Follower` o
      INNER JOIN `tabZalo User Map` u ON BINARY u.zalo_id=BINARY o.app_uid
      WHERE BINARY o.name=BINARY %s AND BINARY o.account_scope=BINARY %s
        AND BINARY o.oa_uid=BINARY %s AND BINARY o.app_uid=BINARY %s AND {shape("u","o")}
      LIMIT 1""",(observation.name,scope,observation.oa_uid,observation.app_uid))
    if not matches:return False
    key=digest(["oa-membership-proof-v1",scope,run,observation.name,observation.oa_uid,observation.app_uid])
    if frappe.db.exists(PROOF,{"proof_key":key}):return False
    state=("Unverified" if detail.get("app_uid")!=observation.app_uid else
          "Following" if detail["is_follower"] else "Not following")
    frappe.get_doc({"doctype":PROOF,"observation":observation.name,"sync_run":run,
       "account_scope":scope,"oa_uid":observation.oa_uid,"app_uid":observation.app_uid,
       "membership_state":state,"checked_at":now_datetime(),"proof_key":key}).insert(ignore_permissions=True)
    return True
