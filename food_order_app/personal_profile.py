"""Own verified Zalo profile. Contact/demographic fields are private.

The dedicated API never accepts an actor/map ID, never creates a grant and
never reads or edits authorization, payment, login or provider attributes.
"""
from datetime import date
import re
import unicodedata

import frappe
from frappe.utils import now_datetime

from food_order_app import dashboard_auth as auth, person_names
from food_order_app.conference import access
from food_order_app.vptutq_events import api as event_api
from food_order_app.lunch_extensions.audit import write_audit
from food_order_app.release_policy import production_origin

MAP="Zalo User Map"
GUEST_PROFILE="VPTUTQ Guest Profile"
PRIVATE="VPTUTQ Personal Profile"
BUSINESS=("real_name","position","department","organization")
PRIVATE_FIELDS=("phone","email","ethnicity","gender","date_of_birth")
EDITABLE=frozenset((*BUSINESS,*PRIVATE_FIELDS))
MAP_FIELDS={"real_name":"real_name","position":"official_name","department":"department"}
GENDERS=("Nam","Nữ","Khác","Không muốn cung cấp")
ROLES={"Admin":"Quản trị","Quản trị bếp":"Quản trị bếp","User":"Người dùng"}


def _invalid():
    access.no_store()
    frappe.flags.disable_traceback=True
    frappe.throw("Thông tin hồ sơ không hợp lệ.")


def _text(raw,limit):
    if not isinstance(raw,str) or len(raw)>limit*3 or any(unicodedata.category(c).startswith("C") or c in "<>" for c in raw):
        _invalid()
    value=" ".join(unicodedata.normalize("NFC",raw).split())
    if len(value)>limit:_invalid()
    return value


def validate(payload, today):
    if not isinstance(payload,dict) or not payload or not set(payload)<=EDITABLE:
        _invalid()
    result={}
    for key,raw in payload.items():
        if key=="real_name":
            try:value=person_names.validate_real_name(raw)
            except ValueError:_invalid()
        else:value=_text(raw,254 if key=="email" else 140 if key in BUSINESS else 80)
        if key=="phone" and value:
            value=re.sub(r"[ ()-]","",value)
            if not re.fullmatch(r"\+?[0-9]{7,15}",value,re.ASCII) or value.startswith("+0") or not any(c in "123456789" for c in value):
                _invalid()
        elif key=="email" and value:
            if not re.fullmatch(r"[A-Za-z0-9!#$%&'*+/=?^_`{|}~.-]{1,64}@[A-Za-z0-9.-]+",value,re.ASCII):
                _invalid()
            local,domain=value.rsplit("@",1)
            labels=domain.split(".")
            if (local.startswith(".") or local.endswith(".") or ".." in local or len(labels)<2
                    or any(not re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?",x,re.ASCII) for x in labels)
                    or not re.fullmatch(r"[A-Za-z]{2,63}",labels[-1],re.ASCII)):
                _invalid()
            value=local+"@"+domain.lower()
        elif key=="gender" and value and value not in GENDERS:
            _invalid()
        elif key=="date_of_birth" and value:
            if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}",value,re.ASCII):_invalid()
            try:birth=date.fromisoformat(value)
            except ValueError:_invalid()
            if not date(1900,1,1)<=birth<=today:_invalid()
        result[key]=value
    return result


def _rows(actor, *, lock=False):
    # The principal's map document name is derived exclusively from verified
    # native Dashboard state. No ID or record key is accepted from request.
    native=frappe.db.get_value(MAP,actor,("name","real_name","full_name","official_name","department"),
                              as_dict=True,for_update=lock)
    if not native:auth._deny()
    overlay=frappe.db.get_value(GUEST_PROFILE,{"zalo_user":actor},("name","position","organization","department"),as_dict=True,for_update=lock)
    private=frappe.db.get_value(PRIVATE,{"zalo_user":actor},("name",*PRIVATE_FIELDS),as_dict=True,for_update=lock)
    return native,overlay,private


def _public(rows):
    native,overlay,private=rows
    result=person_names.fields(native)
    result.update(position=person_names.clean(overlay.position if overlay else native.official_name),
                  department=person_names.clean(overlay.department if overlay else native.department),
                  organization=person_names.clean(overlay.organization if overlay else None))
    for key in PRIVATE_FIELDS:
        value=private.get(key) if private else None
        result[key]=str(value) if key=="date_of_birth" and value else person_names.clean(value)
    return result


def _put(table, actor, existing, values):
    if not values:return
    if existing:
        frappe.db.set_value(table,existing.name,values)
    else:
        frappe.get_doc({"doctype":table,"zalo_user":actor,**values}).insert(ignore_permissions=True)


def save(principal, payload):
    desired=validate(payload,now_datetime().date())
    actor=principal.user.name
    rows=_rows(actor,lock=True)
    native,overlay,private=rows
    before=_public(rows)
    changes={k:v for k,v in desired.items() if before[k]!=v}
    if not changes:return before
    native_changes={MAP_FIELDS[k]:v for k,v in changes.items() if k in MAP_FIELDS}
    if native_changes:frappe.db.set_value(MAP,actor,native_changes)
    metadata={k:v for k,v in changes.items() if k in ("position","organization","department")}
    if metadata:
        # Existing business directory overlay stays coherent; no sensitive
        # contact/demographic fields enter it or ordinary reports.
        if not overlay:metadata={k:changes.get(k,before[k]) for k in ("position","organization","department")}
        metadata["updated_by_zalo"]=actor
        _put(GUEST_PROFILE,actor,overlay,metadata)
    sensitive={k:(None if k=="date_of_birth" and not v else v) for k,v in changes.items() if k in PRIVATE_FIELDS}
    _put(PRIVATE,actor,private,sensitive)
    # Only field *names*, no old/new contact/demographic/name values. The
    # actor's authorized map link remains immutable evidence of the action.
    write_audit(action="Cập nhật hồ sơ cá nhân",outcome="Succeeded",actor_zalo_user=actor,target_zalo_user=actor,
                details={"changed_fields":sorted(changes),"_actor":person_names.actor(native)})
    return _public(_rows(actor))


def get():
    access.no_store()
    request=getattr(frappe.local,"request",None)
    if (not request or request.method!="GET" or request.path!="/api/method/food_order_app.dashboard.profile" or request.args
            or request.headers.get("Origin") not in (None,production_origin())
            or request.headers.get("Sec-Fetch-Site") not in (None,"same-origin","none")):
        auth._deny()
    principal=auth.current()
    if not principal or not auth.csrf_value(principal,request):auth._deny()
    return _public(_rows(principal.user.name))


def post():
    access.no_store()
    request=getattr(frappe.local,"request",None)
    if (not request or request.method!="POST" or request.path!="/api/method/food_order_app.dashboard.save_profile" or request.args
            or request.mimetype!="application/x-www-form-urlencoded" or type(request.content_length) is not int
            or not 0<request.content_length<=8192):
        auth._deny()
    form=request.form.to_dict(flat=False)
    if set(form)!={"payload","dashboard_csrf","csrf_token"} or any(len(parts)!=1 or not isinstance(parts[0],str) for parts in form.values()):
        auth._deny()
    principal=auth.require_post(form["dashboard_csrf"][0])
    return save(principal,event_api.parse_object(form["payload"][0]))


def header_context(context, *, principal=None, matching=None):
    request=getattr(frappe.local,"request",None)
    principal=principal or (auth.current() if request else None)
    if not principal or (matching is not None and principal.user.name!=matching.name):
        return False
    csrf=auth.csrf_value(principal,request)
    if not csrf:return False
    context.profile_available=True
    context.profile_role_label=ROLES.get(access.role(principal.user),"Chưa được cấp quyền")
    context.profile_dashboard_csrf=csrf
    context.profile_frappe_csrf=frappe.sessions.get_csrf_token()
    context.person=person_names.value(principal.user)
    context.show_conference_person=True
    context.native_handoff_document=access.mark_native_handoff_document()
    return True
