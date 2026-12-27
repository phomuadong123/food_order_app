"""Read-only OA address resolution for new verified follower bindings.
The inherited Zalo User Map remains keyed by the Social App identity.
Legacy direct-send helpers may not guess any newly bound OA address, even when the numeric IDs are equal.
"""
import frappe

from . import domain as d


OBS="VPTUTQ OA Follower"


def follower_scope(settings):
    if not settings:return None
    return d.digest(["vptutq-oa-followers-v1",settings.site,settings.app_id,settings.oa_id])


def legacy_allowed(uid):
    """New linked OA IDs require account scope, even when OA and App IDs are equal."""
    if isinstance(uid,bool) or uid is None:return False
    value=str(uid)
    rows=frappe.db.sql("""SELECT name FROM `tabVPTUTQ OA Follower`
        WHERE state='Linked' AND (oa_uid=%s OR app_uid=%s) LIMIT 1""",(value,value))
    return not bool(rows)


def _binding(name):
    if not name:return []
    return frappe.db.sql("""SELECT name,linked_map,account_scope,oa_uid,app_uid FROM `tabVPTUTQ OA Follower`
        WHERE linked_map=%s AND state='Linked' ORDER BY name LIMIT 2""",(name,),as_dict=True)


def recipient(profile,*,require_account=False,settings=None):
    """Verified OA UID for new linked rows, exact raw legacy fallback otherwise.
    For sends or retrieved inbound messages, new binding must match the
    separately approved event account and remain unambiguous.
    """
    if not profile or not getattr(profile,"zalo_id",None) or not getattr(profile,"oa_follower",False):return None
    name=getattr(profile,"name",None)
    raw=profile.zalo_id
    rows=_binding(name)
    if not rows:
        # A later legacy map with a raw key colliding with a newly verified
        # binding must not route to someone else's account-scoped OA identity.
        return raw if legacy_allowed(raw) else None
    if len(rows)!=1:return None
    b=rows[0]
    if b.linked_map!=name or b.app_uid!=raw or not b.oa_uid or not b.account_scope:
        return None
    if require_account:
        if settings is None:
            from .production_oa import approved_settings
            settings=approved_settings()
        if not settings or b.account_scope!=follower_scope(settings):return None
    # A collision/rebind discovered after append blocks delivery instead of
    # automatically rewriting either native identity.
    collisions=frappe.db.sql("""SELECT name FROM `tabZalo User Map`
                                  WHERE zalo_id IN %s AND name<>%s LIMIT 1""",((b.oa_uid,b.app_uid),name))
    if collisions:return None
    others=frappe.db.sql("""SELECT name FROM `tabVPTUTQ OA Follower`
        WHERE name<>%s AND state='Linked' AND (oa_uid IN %s OR app_uid IN %s) LIMIT 1""",
        (b.name,(b.oa_uid,b.app_uid),(b.oa_uid,b.app_uid)))
    return None if others else b.oa_uid


def inbound_actor(name,uid,*,account=None,oa_id=None):
    """Recheck exact persisted actor and OA namespace before any business reply."""
    actor=frappe.db.get_value("Zalo User Map",name,("name","zalo_id","oa_follower"),as_dict=True,for_update=True)
    if not actor:return None
    rows=_binding(name)
    if rows:
        from .production_oa import approved_settings,account_key
        settings=approved_settings()
        if not settings or account is not None and account_key(settings)!=account or oa_id is not None and settings.oa_id!=oa_id:
            return None
        expected=recipient(actor,require_account=True,settings=settings)
    else:
        expected=recipient(actor)
    return actor if expected==uid else None
