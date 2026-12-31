"""Fixed public document entry scopes; a raw Zalo ID is only an assertion.

Never issue a bearer from query identity. State contains only a digest of an
optional App ID and fixed server route coordinates, consumed by dashboard OAuth.
"""
import hashlib
import hmac
import json
import re
from urllib.parse import urlencode

import frappe
from food_order_app.conference import access
from food_order_app.vptutq_events import domain

PAGES={"home":"/trang-chu","events":"/su-kien","directory":"/khach-moi",
       "groups":"/nhom-khach-moi","history":"/lich-su-ca-nhan","reports":"/bao-cao-su-kien",
       "catalog":"/danh-muc-dung-chung"}
VIEWS=("edit","meal-create","assigned-meals")
KEYS={"page","event","view","hint"}


def _digest(value):
    return hashlib.sha256(value.encode("utf8")).hexdigest()


def _app_id(value):
    return (isinstance(value,str) and bool(re.fullmatch("[1-9][0-9]{0,18}",value,re.ASCII))
            and int(value)<=9223372036854775807)


def valid_entry(entry):
    if not isinstance(entry,dict) or set(entry)!=KEYS or entry["page"] not in PAGES:
        return False
    page,event,view,hint=(entry[k] for k in ("page","event","view","hint"))
    if page=="home":
        return event is None and view is None and isinstance(hint,str) and bool(re.fullmatch("[a-f0-9]{64}",hint))
    if hint is not None:return False
    if page!="events":return event is None and view is None
    if event is None:return view in (None,"create","meal-select")
    try:domain.identifier(event)
    except (domain.Invalid,TypeError):return False
    return view is None or view in VIEWS


def parse_request(request,page):
    if page not in PAGES or request.path!=PAGES[page]:
        raise ValueError("invalid entry")
    if (request.headers.get("Sec-Fetch-Mode") not in (None,"navigate")
            or request.headers.get("Sec-Fetch-Dest") not in (None,"document")
            or request.headers.get("Sec-Fetch-Site") not in (None,"same-origin","same-site","none","cross-site")
            or (request.headers.get("Sec-Fetch-Site")=="cross-site"
                and (request.headers.get("Sec-Fetch-Mode")!="navigate" or request.headers.get("Sec-Fetch-Dest")!="document"))):
        raise ValueError("invalid navigation")
    raw=request.args.to_dict(flat=False)
    if any(type(v) is not list or len(v)!=1 or not isinstance(v[0],str) for v in raw.values()):
        raise ValueError("invalid entry")
    values={k:v[0] for k,v in raw.items()}
    entry=dict(page=page,event=None,view=None,hint=None)
    if page=="home":
        if set(values)!={"zalo_id"} or not _app_id(values["zalo_id"]):
            raise ValueError("invalid identity hint")
        entry["hint"]=_digest(values["zalo_id"])
    elif page=="events":
        if not set(values)<={"event","view"}:raise ValueError("invalid event entry")
        entry.update(values)
    elif values:
        raise ValueError("invalid entry")
    if not valid_entry(entry):raise ValueError("invalid entry")
    return entry


def encode(entry):
    if not valid_entry(entry):raise ValueError("invalid entry")
    return b"v2:"+json.dumps(entry,sort_keys=True,ensure_ascii=True,separators=(",",":")).encode("ascii")


def decode(raw):
    if not isinstance(raw,bytes) or not raw.startswith(b"v2:") or len(raw)>2048:return None
    try:
        value=json.loads(raw[3:].decode("ascii"))
        return value if valid_entry(value) and encode(value)==raw else None
    except (ValueError,TypeError,UnicodeError):return None


def destination(user,entry):
    """After actual app OAuth or a current server grant, apply native roles
    and object authorization. Never concatenate an external next/URL.
    """
    if not valid_entry(entry) or not user or not user.zalo_id:return None
    page,event,view,hint=(entry[k] for k in ("page","event","view","hint"))
    if page=="home":
        return PAGES[page] if hmac.compare_digest(_digest(user.zalo_id),hint) else None
    if not access.eligible(user):return None
    role=access.role(user)
    if page in ("directory","groups","catalog") and role!="Admin":return None
    if page=="reports" and role not in access.MANAGER_ROLES:return None
    if page=="events":
        from food_order_app.vptutq_events import event_service as events
        if view in ("create","meal-select"):
            if role!="Admin":return None
        elif event:
            doc=events._event(event)
            if view=="assigned-meals":
                if role not in access.MANAGER_ROLES or role=="Admin" or not frappe.db.sql("""
                    SELECT 1 FROM `tabVPTUTQ Meal Assignment` a JOIN `tabVPTUTQ Event Meal` m ON m.name=a.event_meal
                    WHERE m.event=%s AND a.zalo_user=%s AND a.enabled=1 LIMIT 1
                """,(doc.name,user.name)):return None
            else:
                events._scope(doc,user)
                if view in ("edit","meal-create") and not events._edit_allowed(doc,user):return None
    params={}
    if view:params["view"]=view
    if event:params["event"]=event
    return PAGES[page]+("?" + urlencode(params) if params else "")
