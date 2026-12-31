"""Own verified Zalo profile. Contact/demographic fields are private.

The dedicated API never accepts an actor/map ID, never creates a grant and
never reads or edits authorization, payment, login or provider attributes.
"""
from datetime import date
import re
import unicodedata

import frappe
from frappe.utils import now_datetime

from food_order_app import dashboard_auth as auth, person_names, organization_catalog as org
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
    overlay=frappe.db.get_value(GUEST_PROFILE,{"zalo_user":actor},("name","position","organization","department","unit",*org.REFS.values()),as_dict=True,for_update=lock)
    private=frappe.db.get_value(PRIVATE,{"zalo_user":actor},("name",*PRIVATE_FIELDS,"ethnicity_ref"),as_dict=True,for_update=lock)
    return native,overlay,private


def _public(rows):
    native,overlay,private=rows
    result=person_names.fields(native)
    result.update(org.current_profile_bits(native,overlay))
    for key in PRIVATE_FIELDS:
        value=private.get(key) if private else None
        result[key]=str(value) if key=="date_of_birth" and value else person_names.clean(value)
    ref=person_names.get(private,"ethnicity_ref") or ""
    linked=org.ethnicity_record(ref) if ref else {}
    result["ethnicity_ref"]=ref
    result["ethnicity_state"]=("catalog" if linked and org._enabled(linked) else "inactive") if ref else ("legacy" if result["ethnicity"] else "missing")
    return result


def _put(table, actor, existing, values):
    if not values:return
    if existing:
        frappe.db.set_value(table,existing.name,values)
    else:
        frappe.get_doc({"doctype":table,"zalo_user":actor,**values}).insert(ignore_permissions=True)


def save(principal, payload):
    if not isinstance(payload,dict) or not payload or not set(payload)<=EDITABLE|{"catalog","catalog_clear","ethnicity_ref","ethnicity_clear"} or ("catalog_clear" in payload and "catalog" not in payload):_invalid()
    if "ethnicity_clear" in payload and ("ethnicity_ref" not in payload or payload["ethnicity_clear"] is not True):_invalid()
    regular={k:v for k,v in payload.items() if k not in ("catalog","catalog_clear","ethnicity_ref","ethnicity_clear")}
    desired=validate(regular,now_datetime().date()) if regular else {}
    actor=principal.user.name
    rows=_rows(actor,lock=True)
    native,overlay,private=rows
    before=_public(rows)
    ethnicity_change={}
    # A stale legacy client may echo the unchanged label; it cannot assign a
    # new raw demographic label or change an exact linked selection.
    if "ethnicity" in desired and desired.pop("ethnicity")!=before["ethnicity"]:_invalid()
    if "ethnicity_ref" in payload:
        ref=payload["ethnicity_ref"]
        if type(ref) is not str or not (ref=="" or re.fullmatch(r"[A-Za-z0-9_.-]{1,140}",ref,re.ASCII)):_invalid()
        if ref=="":
            if payload.get("ethnicity_clear") is not True:_invalid()
            if before["ethnicity"] or before["ethnicity_ref"]:ethnicity_change={"ethnicity":None,"ethnicity_ref":None}
        else:
            if "ethnicity_clear" in payload:_invalid()
            org.lock_catalog()
            row=org.ethnicity_record(ref,lock=True)
            if not row or not org._enabled(row):_invalid()
            label=person_names.clean(row.get("ethnicity_name"))
            if not label or len(label)>80:_invalid()
            if ref!=before["ethnicity_ref"] or label!=before["ethnicity"]:ethnicity_change={"ethnicity":label,"ethnicity_ref":ref}
    catalogue=None
    if "catalog" in payload:
        try:catalogue=org.assignment(payload["catalog"],lock=True,previous=before,clears=payload.get("catalog_clear",[]))
        except org.Invalid:_invalid()
        for k in ("position","organization","department"):desired.pop(k,None)
    elif any(before["catalog"].values()) and any(k in desired and desired[k]!=before[k] for k in ("position","organization","department")):
        _invalid()
    changes={k:v for k,v in desired.items() if before[k]!=v}
    metadata={k:v for k,v in changes.items() if k in ("position","organization","department")}
    if catalogue is not None:
        # Compare physical fields as well as the projected labels. Only an
        # explicitly submitted catalogue choice changes stored legacy labels.
        metadata={k:v for k,v in catalogue.items() if (person_names.get(overlay,k) or "")!=(v or "")}
    native_changes={MAP_FIELDS[k]:v for k,v in changes.items() if k in MAP_FIELDS}
    if catalogue is not None:
        for k in ("position","department"):
            if (person_names.get(native,MAP_FIELDS[k]) or "")!=catalogue[k]:native_changes[MAP_FIELDS[k]]=catalogue[k]
    sensitive={k:(None if k=="date_of_birth" and not v else v) for k,v in changes.items() if k in PRIVATE_FIELDS}
    sensitive.update(ethnicity_change)
    if not changes and not metadata and not native_changes and not ethnicity_change:return before
    if native_changes:frappe.db.set_value(MAP,actor,native_changes)
    if metadata:
        if not overlay:
            if catalogue is not None:metadata=dict(catalogue)
            else:metadata={k:changes.get(k,before[k]) for k in ("position","organization","department")}
        metadata["updated_by_zalo"]=actor
        _put(GUEST_PROFILE,actor,overlay,metadata)
    _put(PRIVATE,actor,private,sensitive)
    changed_fields=set(changes)|{k for k in metadata if k!="updated_by_zalo"}
    if catalogue is not None and native_changes:changed_fields.add("catalog")
    if ethnicity_change:changed_fields.add("ethnicity")
    write_audit(action="Cập nhật hồ sơ cá nhân",outcome="Succeeded",actor_zalo_user=actor,target_zalo_user=actor,
                details={"changed_fields":sorted(changed_fields),"_actor":person_names.actor(native)})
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
    context.person=person_names.greeting(principal.user)
    context.show_conference_person=True
    context.native_handoff_document=access.mark_native_handoff_document()
    return True
