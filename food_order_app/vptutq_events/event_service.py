"""Event invitation lifecycle and role-scoped storage.

Notifications are planned durably, never dispatched by a page or create
request. No OA network adapter is active in this module.
"""
from hashlib import sha256
import json
from uuid import UUID, uuid4

import frappe
from frappe.utils import get_datetime, now_datetime
from food_order_app import person_names, organization_catalog as org

from . import api as a
from . import domain as d
from . import identity
from . import notice_audit as notice_logs

DELEGATE = "VPTUTQ Event Delegate"
MAX_FILE_BYTES = 25 * 1024 * 1024


def file_limit():
    configured = frappe.conf.get("max_file_size")
    if configured is None:
        return 10 * 1024 * 1024
    if type(configured) is not int or configured <= 0:
        a.fail("Giới hạn tệp của hệ thống không hợp lệ.")
    return min(configured, MAX_FILE_BYTES)


def request_file(file):
    """Never accept an arbitrary existing File ID/URL from a website actor."""
    name = a.checked(d.text, file.filename, maximum=140, required=True)
    if name in (".","..") or "/" in name or "\\" in name:
        a.fail("Tên tệp giấy mời không hợp lệ.")
    contents = file.stream.read(file_limit() + 1)
    if not isinstance(contents, bytes) or not contents or len(contents) > file_limit():
        a.fail("Tệp giấy mời vượt giới hạn hoặc không có nội dung.")
    return name, contents


def create_form(*, return_principal=False):
    request = getattr(frappe.local, "request", None)
    if request and request.mimetype == "application/x-www-form-urlencoded":
        if return_principal:identity.deny()
        user, body = a.post_payload()
        return user, body, None
    if (not request or request.method != "POST" or request.args
            or request.mimetype != "multipart/form-data"
            or type(request.content_length) is not int
            or not 0 < request.content_length <= a.MAX_FORM_BYTES + file_limit() + 32768):
        identity.deny()
    form = request.form.to_dict(flat=False)
    files = request.files.to_dict(flat=False)
    if set(form) not in ({"payload","dashboard_csrf"},{"payload","dashboard_csrf","csrf_token"}) or set(files) != {"invitation"}:
        identity.deny()
    if any(type(parts) is not list or len(parts) != 1 or not isinstance(parts[0],str) for parts in form.values()):
        identity.deny()
    if type(files["invitation"]) is not list or len(files["invitation"]) != 1:
        identity.deny()
    if return_principal:
        principal=identity.write_principal(form["dashboard_csrf"][0],admin_only=True)
        user=principal.user
    else:
        user=identity.write_user(form["dashboard_csrf"][0],admin_only=True)
    body=a.parse_object(form["payload"][0])
    file=request_file(files["invitation"][0])
    return (user,body,file,principal) if return_principal else (user,body,file)


def canonical_request_id(value):
    try:
        candidate = UUID(value)
        if candidate.version != 4 or str(candidate) != value:
            raise ValueError()
        return value
    except (ValueError, AttributeError, TypeError):
        a.fail("Mã yêu cầu không hợp lệ.")


def _audit(event, user, action, details, invitation=None):
    info=person_names.actor(user)
    if info["actor_name_source"]=="unknown":
        # The inbound OA worker returns a verified minimal identity projection;
        # resolve only that exact actor for the immutable human name witness.
        profile=frappe.db.get_value(a.MAP,user.name,("real_name","full_name"),as_dict=True)
        info=person_names.actor(profile)
    return a.insert(a.AUDIT, {"event":event, "actor_zalo":user.name, "action":action,
                    "details":d.canonical(dict(details, _actor=info)), "invitation":invitation})


def _event(event_id, *, lock=False):
    event_id = a.checked(d.identifier, event_id)
    exists=frappe.db.get_value(a.EVENT,event_id,"name",for_update=True) if lock else frappe.db.exists(a.EVENT,event_id)
    if not exists:
        identity.deny()
    return frappe.get_doc(a.EVENT,event_id,for_update=lock)


def _invite(event_id,user_id,*,lock=False):
    name = frappe.db.get_value(a.GUEST, {"event":event_id, "zalo_user":user_id,"is_current":1}, "name",for_update=lock)
    return frappe.get_doc(a.GUEST,name,for_update=lock) if name else None


def _edit_allowed(doc,user,*,lock=False):
    if not identity.admin(user):
        return False
    if doc.creator_zalo==user.name:
        return True
    if lock:
        return bool(frappe.db.get_value(DELEGATE,{"event":doc.name,"zalo_user":user.name,"enabled":1},"name",for_update=True))
    return bool(frappe.db.exists(DELEGATE,{"event":doc.name,"zalo_user":user.name,"enabled":1}))


def _scope(doc,user,*,guest_required=False):
    invite = _invite(doc.name,user.name)
    admin = identity.admin(user)
    if guest_required and not invite:
        identity.deny()
    if not admin and not invite:
        identity.deny()
    return admin, invite


def _deadline(doc):
    return get_datetime(doc.response_deadline) if doc.response_deadline else None


def _public_invite(invite,current=None):
    if not invite:
        return None
    return {field:invite.get(field) or "" for field in (
        "guest_name","position","organization","unit","department","response_state",
        "substitute_name","substitute_organization","response_source")} | {
        "responded_on":str(invite.responded_on or ""),**person_names.snapshot(invite,current),**org.public_bits(invite)}


def _public_event(doc,user,admin,invite):
    start,end = get_datetime(doc.starts_on),get_datetime(doc.ends_on)
    now=now_datetime()
    cutoff = d.effective_cutoff(_deadline(doc),end)
    editable=_edit_allowed(doc,user)
    values = {field:doc.get(field) or "" for field in d.EVENT_FIELDS if field not in ("starts_on","ends_on")}
    values.update(id=doc.name,event_code=doc.event_code,organizer_agency=doc.get("organizer_agency") or "",starts_on=str(start),ends_on=str(end),
        creation=str(doc.creation),response_deadline=str(doc.response_deadline or ""),
        effective_response_deadline=str(cutoff or ""),
        state=d.lifecycle(start,end,now=now),own=doc.creator_zalo==user.name,
        can_edit_basic=editable,can_edit_full=bool(editable and now<start),revision=int(doc.revision),
        can_respond=bool(invite and d.can_respond(_deadline(doc),end,now)),invitation=_public_invite(invite,user))
    if doc.invitation_file:
        filename = frappe.db.get_value("File",{"name":doc.invitation_file,"attached_to_doctype":a.EVENT,
                                                  "attached_to_name":doc.name,"is_private":1},"file_name")
        values["attachment"] = {"name":filename} if filename else None
    else:
        values["attachment"] = None
    if admin:
        values["milestones"] = json.loads(doc.milestones or "{}")
    return values


def _file_digest(file):
    return [file[0],sha256(file[1]).hexdigest()] if file else None



OA_INVITATION_FILE_ERROR = 'Tệp giấy mời gửi Zalo OA phải đúng định dạng PDF, DOC, DOCX hoặc CSV, tối đa 5 MB. Tệp PowerPoint (PPTX) cần xuất PDF rồi chọn lại.'
OA_EXISTING_INVITATION_FILE_ERROR = 'Tệp giấy mời hiện có không thể đối soát. Vui lòng chọn lại tệp PDF, DOC, DOCX hoặc CSV đúng định dạng, tối đa 5 MB.'


def _ordinary_active_invitation_file_required(plans):
    # Scope only ordinary Gov active invitations that actually have a planned
    # send. Legacy/private-only attachments and past milestones retain behavior.
    from .government_active_event_policy import MODE
    return (getattr(frappe, "conf", {}).get("vptutq_event_notice_transport") == MODE
            and any(plan["purpose"] == "Invitation" and plan["state"] == "Planned" for plan in plans))


def _check_ordinary_active_invitation_file(plans, file=None, *, existing_event=None):
    if not _ordinary_active_invitation_file_required(plans):
        return
    from . import government_reply_contract as g
    if existing_event is not None:
        # Reuse exact native private owner/attachment lock and digest/size
        # readback; never accept an arbitrary File ID or alternate path.
        from . import event_notifications as n
        try:
            file = n._file(existing_event)
        except (n.Hold, frappe.DoesNotExistError, OSError):
            a.fail(OA_EXISTING_INVITATION_FILE_ERROR)
    if type(file) is not tuple or len(file) != 2 or not g.valid_file(*file):
        a.fail(OA_INVITATION_FILE_ERROR)


def _attach(doc,file):
    if not file:
        return
    # The native v15 File controller registers filesystem rollback cleanup
    # for new blobs and protects content shared by another attachment. Passing
    # content (not a URL) keeps all existing native private-file validation.
    name,contents=file
    candidate=frappe.get_doc({"doctype":"File","file_name":name,"content":contents,
        "attached_to_doctype":a.EVENT,"attached_to_name":doc.name,"is_private":1})
    try:
        attached=candidate.insert(ignore_permissions=True)
    except frappe.DuplicateEntryError:
        # Preserve the native helper's existing same-attachment dedupe behavior.
        # The exact event/private/content checks below still apply.
        duplicate=getattr(candidate,"duplicate_entry",None)
        if not duplicate:raise
        attached=frappe.get_doc("File",duplicate)
    if (not attached or attached.attached_to_doctype!=a.EVENT or attached.attached_to_name!=doc.name
            or not attached.is_private or not attached.name):
        a.fail("Không thể lưu giấy mời riêng tư.")
    digest=sha256(contents).hexdigest()
    # Read the stored attachment, not the caller's in-memory content.
    stored=frappe.get_doc("File",attached.name)
    if d.exact_attachment_bytes(stored.get_content(),stored.get("file_size"),digest) is None:
        a.fail("Nội dung giấy mời đã lưu không khớp tệp đã chọn.")
    doc.invitation_file=attached.name
    doc.attachment_digest=digest
    doc.save(ignore_permissions=True)


def _event_metadata(body, *, resolve=True):
    raw=body["metadata"]
    selected=body.get("organizer_agency")
    if "organizer_agency" in body:
        if not isinstance(raw,dict):a.fail("Thông tin sự kiện không hợp lệ.")
        raw=dict(raw);raw["organizer"]=org.organizer(selected,lock=True) if resolve else a.checked(d.identifier,selected)
    return a.checked(d.event_metadata,raw),selected


def create_event():
    # An ordinary non-HTTP caller/older test adapter may have no request
    # object. Never change its existing form/auth path; real header is exact.
    try:request=frappe.local.request
    except (AttributeError,KeyError):request=None
    try:atomic_header=request.headers.get("X-VPTUTQ-Owner-Atomic-Intent") if request is not None else None
    except (AttributeError,KeyError):atomic_header=None
    if atomic_header is not None:
        # This exact private signed atomic path reuses the native form/body.
        # An invalid or unavailable intent never becomes an ordinary create.
        from . import owner_pilot_atomic_native as atomic
        try:return atomic.create_from_request()
        except atomic.Hold:identity.deny()
    user,body,file=create_form()
    return _create_event_body(user,body,file)


def _create_event_body(user,body,file):
    keys={"metadata","response_deadline","guest_ids","notify_ids","milestones","request_id"}
    a.checked_keys(body,keys|({"meals"} if "meals" in body else set())|({"organizer_agency"} if "organizer_agency" in body else set()))
    meal_specs=body.get("meals",[])
    if not isinstance(meal_specs,list):
        a.fail("Số bữa ăn trong yêu cầu không hợp lệ.")
    if meal_specs:
        from . import meal_service
        meal_service.request_specs(meal_specs)
    meta,organizer_link=_event_metadata(body,resolve=False)
    response_deadline=a.checked(d.optional_deadline,body["response_deadline"])
    if response_deadline is None:
        a.fail("Cần nhập hạn phản hồi tham dự, không tự đặt hạn theo giờ bắt đầu.")
    guests,recipients,flags=a.checked(d.notice_selection,body["guest_ids"],body["notify_ids"],body["milestones"])
    request_id=canonical_request_id(body["request_id"])
    creation_key=d.digest(["event-create-v1",user.name,request_id])
    payload_parts=[meta,response_deadline,sorted(guests),sorted(recipients),flags,_file_digest(file)]
    if organizer_link:payload_parts.append(["organizer-catalogue-v1",organizer_link])
    if meal_specs:
        payload_parts.append(["linked-event-meals-v1",meal_specs])
    payload_digest=d.digest(payload_parts)
    # Dashboard write principal locks the actual actor's Zalo map row first;
    # same-owner concurrent creates serialize, and the DB key is unique.
    prior=frappe.db.get_value(a.EVENT,{"creation_key":creation_key},["name","creator_zalo","payload_digest"],as_dict=True,for_update=True)
    if prior:
        if prior.creator_zalo!=user.name or prior.payload_digest!=payload_digest:
            a.fail("Mã yêu cầu đã được dùng cho nội dung khác.")
        result=_created(prior.name,repeated=True)
        if meal_specs:
            original=meal_service._create_meals_for_event(user,_event(prior.name,lock=True),request_id,
                meal_specs,replay_only=True)
            result.update(meals=original["items"],meal_count=len(original["items"]))
        return result
    if organizer_link:meta["organizer"]=org.organizer(organizer_link,lock=True)
    people=a._people(guests)
    now=now_datetime()
    preflight=a.checked(d.notice_plan,"preflight",user.name,list(guests),list(recipients),flags,
                       meta["starts_on"],meta["ends_on"],created_on=now,response_deadline=response_deadline)
    if any(row["purpose"]=="Invitation" for row in preflight) and not file:
        a.fail("Cần đính kèm tệp giấy mời khi cấu hình gửi giấy mời.")
    _check_ordinary_active_invitation_file(preflight,file)
    prepared=meal_service.prepare_specs(meal_specs,{**meta,"organizer_agency":organizer_link},list(guests)) if meal_specs else None
    doc=a.insert(a.EVENT,{**meta,**({"organizer_agency":organizer_link} if organizer_link else {}),"event_code":"SK-"+uuid4().hex[:16].upper(),
        "creator_zalo":user.name,"response_deadline":response_deadline,
        "revision":1,"milestones":d.canonical(flags),
        "creation_key":creation_key,"payload_digest":payload_digest})
    # Use event.creation from the actual saved record, not a client timestamp.
    created_on=get_datetime(doc.creation) if doc.creation else now
    invitation_ids={}
    notify=set(recipients)
    for person in guests:
        snapshot=people[person]
        row=a.insert(a.GUEST,{"event":doc.name,"zalo_user":person,
            "invite_key":d.digest(["event-invite-v1",doc.name,person]),
            **person_names.snapshot_values(snapshot),"position":snapshot["position"],
            "organization":snapshot["organization"],"department":snapshot["department"],**org.snapshot_values(snapshot),
            "notify_selected":int(person in notify),"response_state":"Pending","is_current":1,"guest_visible":1,
            "current_invitation_since":now_datetime()})
        invitation_ids[person]=row.name
    for plan in a.checked(d.notice_plan,doc.name,user.name,list(guests),list(recipients),flags,
                          meta["starts_on"],meta["ends_on"],created_on=created_on,response_deadline=response_deadline):
        a.insert(a.NOTICE,{"event":doc.name,"milestone":plan["milestone"],"notice_key":plan["notice_key"],
            "recipient_zalo":plan["recipient"],"kind":plan["kind"],"purpose":plan["purpose"],"due_on":plan["due_on"],
            "state":plan["state"],"invitation":invitation_ids[plan["recipient"]] if plan["kind"]=="Guest" else None})
    _audit(doc.name,user,"Tạo sự kiện",{"title":meta["title"],"guest_count":len(guests),
        "notify_count":len(recipients),"milestones":flags,"has_attachment":bool(file)})
    linked=meal_service._create_meals_for_event(user,doc,request_id,meal_specs,prepared=prepared,
        expected_guests=guests) if meal_specs else None
    result=_created(doc.name,repeated=False)
    if linked is not None:
        result.update(meals=linked["items"],meal_count=len(linked["items"]))
    # File is the final mutation after all meal/native rows and audit/readback
    # checks. All DB rows and the private File use Frappe's same POST transaction.
    _attach(doc,file)
    if file:
        _check_ordinary_active_invitation_file(preflight,existing_event=doc)
    return result


def _created(event_id,*,repeated):
    # An earlier auth hint can establish a stale RR snapshot before the actor
    # lock. Replay must read the actually committed event/children using
    # current locking reads, never nonlocking get_doc or aggregate snapshot.
    row=frappe.db.get_value(a.EVENT,event_id,("name","event_code","revision"),as_dict=True,for_update=True)
    if not row:
        a.fail("Không tìm được sự kiện đã lưu.")
    guests=frappe.db.sql("""
        SELECT name FROM `tabVPTUTQ Event Guest` WHERE event=%s AND is_current=1 ORDER BY name LIMIT %s FOR UPDATE
    """,(event_id,d.MAX_SELECTION+1),as_dict=True)
    max_notices=len(d.MILESTONES)*(d.MAX_SELECTION+1)
    notices=frappe.db.sql("""
        SELECT name,state,verification_state FROM `tabVPTUTQ Event Notice` WHERE event=%s ORDER BY name LIMIT %s FOR UPDATE
    """,(event_id,max_notices+1),as_dict=True)
    if len(guests)>d.MAX_SELECTION or len(notices)>max_notices:
        a.fail("Dữ liệu sự kiện cần được đối soát.")
    return {"id":event_id,"event_code":row.event_code,"revision":int(row.revision),
        "repeated":repeated,"guest_count":len(guests),"notice_count":len(notices),
        "sent_count":sum(item.state=="Sent" and item.verification_state=="Verified success" for item in notices)}


def list_events(search="",owner="all",page=1,page_size=25,meal_eligible=0):
    user=identity.read_user()
    admin=identity.admin(user)
    if type(meal_eligible) not in (int,str) or str(meal_eligible) not in ("0","1"):
        a.fail("Bộ lọc sự kiện không hợp lệ.")
    meal_eligible=str(meal_eligible)=="1"
    if meal_eligible and not admin:
        identity.deny()
    page,size,offset=a.checked(d.pagination,page,page_size)
    needle=a.checked(d.like_term,search)
    if owner not in ("all","mine","others","invited") or (not admin and owner not in ("all","invited")):
        identity.deny()
    conditions=["(e.title LIKE %s ESCAPE '!' OR e.organizer LIKE %s ESCAPE '!' OR e.event_code LIKE %s ESCAPE '!')"]
    params=[needle,needle,needle]
    if not admin or owner=="invited":
        conditions.append("EXISTS (SELECT 1 FROM `tabVPTUTQ Event Guest` i WHERE i.event=e.name AND i.zalo_user=%s AND i.is_current=1)")
        params.append(user.name)
    elif owner in ("mine","others"):
        conditions.append("e.creator_zalo"+("=%s" if owner=="mine" else "<>%s"))
        params.append(user.name)
    now=now_datetime()
    if meal_eligible:
        conditions.append("""e.ends_on>%s AND (e.creator_zalo=%s OR EXISTS (
            SELECT 1 FROM `tabVPTUTQ Event Delegate` g
            WHERE g.event=e.name AND g.zalo_user=%s AND g.enabled=1))""")
        params.extend((now,user.name,user.name))
    where=" AND ".join(conditions)
    rows,pager=a.sql_page(f"""
        SELECT e.name,e.event_code,e.title,e.organizer,e.event_type,e.starts_on,e.ends_on,e.response_deadline,e.creator_zalo,
            {person_names.sql_display('u')} AS creator_name,{person_names.sql_source('u')} AS creator_name_source
        FROM `tabVPTUTQ Event` e LEFT JOIN `tabZalo User Map` u ON u.name=e.creator_zalo
        WHERE {where} ORDER BY e.starts_on DESC,e.name
    """,params,page,size)
    result=[{"id":row.name,"event_code":row.event_code,"title":row.title,"organizer":row.organizer,
        "event_type":row.event_type,"starts_on":str(row.starts_on),"ends_on":str(row.ends_on),
        "response_deadline":str(row.response_deadline or ""),"state":d.lifecycle(get_datetime(row.starts_on),get_datetime(row.ends_on),now=now),
        "creator_name":row.creator_name,"creator_name_source":person_names.get(row,"creator_name_source","unknown"),"own":row.creator_zalo==user.name} for row in rows]
    return dict(pager,items=result)


def event_detail(event_id):
    user=identity.read_user()
    doc=_event(event_id)
    admin,invite=_scope(doc,user)
    result=_public_event(doc,user,admin,invite)
    if admin:
        counts=frappe.db.sql("""SELECT response_state,COUNT(*) AS quantity
            FROM `tabVPTUTQ Event Guest` WHERE event=%s AND is_current=1 GROUP BY response_state""",(doc.name,),as_dict=True)
        summary=dict.fromkeys(d.RESPONSE_STATES,0)
        for row in counts:
            if row.response_state not in summary:
                a.fail("Dữ liệu phản hồi cần được đối soát.")
            summary[row.response_state]=int(row.quantity)
        result["response_counts"]=summary
        result["meal_count"]=frappe.db.count(a.EVENT_MEAL,{"event":doc.name})
    return result


def event_guests(event_id,search="",response="all",page=1,page_size=25,agency_id="",unit_id="",department_id="",position_id="",metadata_status="all"):
    user=identity.read_user(admin_only=True)
    doc=_event(event_id)
    page,size,offset=a.checked(d.pagination,page,page_size)
    needle=a.checked(d.like_term,search)
    if response not in ("all",*d.RESPONSE_STATES):
        a.fail("Trạng thái phản hồi không hợp lệ.")
    filter_sql="" if response=="all" else " AND eg.response_state=%s"
    filters=org.filters(agency_id,unit_id,department_id,position_id,metadata_status)
    scope,filter_params=org.append_filters(filters,alias="eg")
    parameters=(doc.name,*([needle]*7))+( () if response=="all" else (response,) )+filter_params
    rows,pager=a.sql_page("""
        SELECT eg.name,eg.guest_name,eg.guest_name_source,eg.position,eg.organization,eg.unit,eg.department,eg.agency_ref,eg.unit_ref,eg.department_ref,eg.job_title_ref,eg.notify_selected,eg.response_state,
            eg.substitute_name,eg.substitute_organization,eg.responded_on,eg.response_source,
            u.real_name AS map_real_name,u.full_name AS map_zalo_name
        FROM `tabVPTUTQ Event Guest` eg LEFT JOIN `tabZalo User Map` u ON u.name=eg.zalo_user
        WHERE eg.event=%s AND eg.is_current=1
        AND (eg.guest_name LIKE %s ESCAPE '!' OR COALESCE(eg.position,'') LIKE %s ESCAPE '!'
             OR COALESCE(eg.organization,'') LIKE %s ESCAPE '!' OR COALESCE(eg.unit,'') LIKE %s ESCAPE '!' OR COALESCE(eg.department,'') LIKE %s ESCAPE '!'
             OR COALESCE(u.real_name,'') LIKE %s ESCAPE '!' OR COALESCE(u.full_name,'') LIKE %s ESCAPE '!')
    """+filter_sql+scope+" ORDER BY eg.guest_name,eg.name",parameters,page,size)
    return dict(pager,items=[_public_invite(row,{"real_name":row.get("map_real_name"),"full_name":row.get("map_zalo_name")})|
        {"id":row.name,"notify_selected":bool(row.notify_selected)} for row in rows])


def event_notices(event_id,page=1,page_size=25,state="all",verification_state="all",search="",start="",end="",milestone="all",date_basis="planned",kind="all",purpose="all"):
    user=identity.read_user(admin_only=True)
    doc=_event(event_id)
    page,size,offset=a.checked(d.pagination,page,page_size)
    recipient_sql=f"CASE WHEN i.name IS NOT NULL THEN {person_names.sql_snapshot('i')} ELSE {person_names.sql_display('u')} END"
    filter_sql,params=a.checked(notice_logs.list_filters,state,verification_state,search,start,end,milestone,recipient_sql=recipient_sql,date_basis=date_basis,kind=kind,purpose=purpose)
    rows,pager=a.sql_page(f"""
        SELECT n.name,n.milestone,n.due_on,n.state,n.kind,n.purpose,n.completed_on,n.failure_code,n.attempt_count,
            n.recipient_zalo,n.evaluated_on,n.attempted_on,n.accepted_on,n.verified_on,n.verification_state,n.verification_checked_on,n.verification_attempt_count,
            {recipient_sql} AS recipient_name
        FROM `tabVPTUTQ Event Notice` n LEFT JOIN `tabVPTUTQ Event Guest` i ON i.name=n.invitation AND i.event=n.event
        LEFT JOIN `tabZalo User Map` u ON u.name=n.recipient_zalo
        WHERE n.event=%s{filter_sql} ORDER BY n.due_on,n.kind,n.name
    """,(doc.name,*params),page,size)
    can_retry=_edit_allowed(doc,user)
    return dict(pager,items=[notice_logs.list_row(r,can_retry=can_retry)|{"milestone":r.milestone,"kind":r.kind,"purpose":r.purpose}
                         for r in rows])


def event_notice_logs(event_id,notice_id,page=1,page_size=25,step="all"):
    identity.read_user(admin_only=True)
    doc=_event(event_id)
    notice_id=a.checked(d.identifier,notice_id)
    if not frappe.db.exists(a.NOTICE,{"name":notice_id,"event":doc.name}):
        identity.deny()
    page,size,offset=a.checked(d.pagination,page,page_size)
    return a.checked(notice_logs.list_logs,{"event":doc.name,"notice_type":"Event","notice_id":notice_id},page,size,offset,step)


def event_audit(event_id,page=1,page_size=25):
    identity.read_user(admin_only=True)
    doc=_event(event_id)
    page,size,offset=a.checked(d.pagination,page,page_size)
    rows,pager=a.sql_page("""
        SELECT l.name,l.action,l.creation,l.details,l.actor_zalo,u.real_name,u.full_name
        FROM `tabVPTUTQ Event Audit` l LEFT JOIN `tabZalo User Map` u ON u.name=l.actor_zalo
        WHERE l.event=%s ORDER BY l.creation DESC,l.name DESC
    """,(doc.name,),page,size)
    items=[]
    for row in rows:
        try:details=json.loads(row.details or "{}")
        except (TypeError,ValueError):details={"note":"Nội dung cần đối soát"}
        marker=details.pop("_actor",None) if isinstance(details,dict) else None
        current=person_names.actor(row)
        if not row.actor_zalo and marker=={"actor_name":person_names.AUTOMATIC,"actor_name_source":"automatic"}:
            info={**marker,"actor_name_as_of":"recorded"}
        else:
            info=person_names.audit_name(marker if row.actor_zalo else None,linked=bool(row.actor_zalo),
                current_name=current["actor_name"] if row.actor_zalo else None,
                current_source=current["actor_name_source"] if row.actor_zalo else "unknown")
        items.append({"id":row.name,"action":row.action,"creation":str(row.creation),**info,"details":details})
    return dict(pager,items=items)


def update_basic():
    user,body=a.post_payload()
    a.checked_keys(body,{"event_id","revision","changes"})
    changes=a.checked(d.basic_changes,body["changes"])
    doc=_event(body["event_id"],lock=True)
    if not _edit_allowed(doc,user,lock=True):
        identity.deny()
    if a.checked(d.positive_int,body["revision"],maximum=2147483646)!=int(doc.revision):
        a.fail("Sự kiện đã thay đổi. Vui lòng tải lại.")
    before={key:doc.get(key) or "" for key in changes}
    changed={key:value for key,value in changes.items() if before[key]!=value}
    if changed:
        if frappe.db.sql("SELECT name FROM `tabVPTUTQ Event Notice` WHERE event=%s AND state='Sending' LIMIT 1 FOR UPDATE",
                         (doc.name,)):
            a.fail("Đang xử lý thông báo. Vui lòng thử lại sau khi đối soát.")
        doc.update({**changed,"revision":int(doc.revision)+1})
        doc.save(ignore_permissions=True)
        _audit(doc.name,user,"Cập nhật thông tin cơ bản",{"before":{key:before[key] for key in changed},
            "after":changed,"state":d.lifecycle(get_datetime(doc.starts_on),get_datetime(doc.ends_on),now=now_datetime())})
    return {"id":doc.name,"revision":int(doc.revision),"changed":bool(changed)}


def respond():
    user,body=a.post_payload(admin_only=False)
    a.checked_keys(body,{"event_id","state","substitute_name","substitute_organization"})
    value=a.checked(d.response_value,body["state"],body["substitute_name"],body["substitute_organization"])
    doc=_event(body["event_id"],lock=True)
    invite=_invite(doc.name,user.name,lock=True)
    if not invite:
        identity.deny()
    now=now_datetime()
    if not d.can_respond(_deadline(doc),get_datetime(doc.ends_on),now):
        a.fail("Đã hết hạn phản hồi hoặc chưa có hạn phản hồi.")
    old={key:invite.get(key) or "" for key in value}
    if old!=value:
        invite.update({**value,"responded_on":now,"response_source":"Website"})
        invite.save(ignore_permissions=True)
        _audit(doc.name,user,"Ghi nhận phản hồi",{"before":old,"after":value,"responded_on":str(now)},invite.name)
    return _public_invite(invite)


def download_invitation(event_id):
    user=identity.read_user()
    doc=_event(event_id)
    _scope(doc,user)
    if not doc.invitation_file or not doc.attachment_digest:
        a.fail("Không có tệp giấy mời.")
    file=frappe.get_doc("File",doc.invitation_file)
    if not file.is_private or file.attached_to_doctype!=a.EVENT or file.attached_to_name!=doc.name:
        identity.deny()
    filename=a.checked(d.text,file.file_name,maximum=140,required=True)
    if "/" in filename or "\\" in filename:
        identity.deny()
    content=d.exact_attachment_bytes(file.get_content(),file.get("file_size"),doc.attachment_digest)
    if content is None or len(content)>file_limit():
        a.fail("Tệp giấy mời cần được đối soát.")
    # No public URL, no HTML rendering, download only after the scope check.
    frappe.local.response.update(type="download",filename=filename,filecontent=content,display_content_as="attachment")


def _all_invites(event_id,*,lock=False):
    rows=frappe.db.sql("""
        SELECT name,zalo_user,guest_name,guest_name_source,position,organization,unit,department,agency_ref,unit_ref,department_ref,job_title_ref,response_state,
               substitute_name,substitute_organization,responded_on,notify_selected,is_current,guest_visible
        FROM `tabVPTUTQ Event Guest` WHERE event=%s ORDER BY zalo_user LIMIT %s
    """+(" FOR UPDATE" if lock else ""),(event_id,d.MAX_SELECTION+1),as_dict=True)
    if len(rows)>d.MAX_SELECTION or len({row.zalo_user for row in rows})!=len(rows):
        a.fail("Danh sách khách mời cần được đối soát.")
    return {row.zalo_user:row for row in rows}


def event_edit_data(event_id):
    user=identity.read_user(admin_only=True)
    doc=_event(event_id)
    if not _edit_allowed(doc,user) or now_datetime()>=get_datetime(doc.starts_on):
        identity.deny()
    rows={key:row for key,row in _all_invites(doc.name).items() if row.is_current}
    current=a._people(tuple(rows),require_all=False)
    return {"id":doc.name,"revision":int(doc.revision),"organizer_agency":doc.get("organizer_agency") or "","metadata":{
        key:str(doc.get(key) or "") if key in ("starts_on","ends_on") else doc.get(key) or "" for key in d.EVENT_FIELDS},
        "response_deadline":str(doc.response_deadline or ""),"guest_ids":list(rows),
        "notify_ids":[key for key,row in rows.items() if row.notify_selected],"milestones":json.loads(doc.milestones or "{}"),
        "guest_items":[{"id":key,"full_name":row.guest_name,**person_names.snapshot(row,{"real_name":current[key].get("real_name"),"full_name":current[key].get("zalo_name")} if key in current else None),"position":row.position or "",
            "organization":row.organization or "","department":row.department or "",**org.public_bits(row),"available":key in current} for key,row in rows.items()],
        "has_attachment":bool(doc.invitation_file)}


def update_event():
    """Pre-start structural edit, retaining all old delivery/response evidence.

    No auto withdrawal message, no automatic repeat of a delivered milestone,
    no rewrite of linked meal/registration. A conflicting change is held for
    explicit reconciliation rather than silently modifying dependent records.
    """
    user,body,file=create_form()
    a.checked_keys(body,{"event_id","revision","metadata","response_deadline","guest_ids",
                         "notify_ids","milestones","attachment_action"}|({"organizer_agency"} if "organizer_agency" in body else set()))
    meta,organizer_link=_event_metadata(body)
    deadline=a.checked(d.optional_deadline,body["response_deadline"])
    if deadline is None:
        a.fail("Cần nhập hạn phản hồi tham dự.")
    guests,notify,flags=a.checked(d.notice_selection,body["guest_ids"],body["notify_ids"],body["milestones"])
    attachment_action=body["attachment_action"]
    if attachment_action not in ("keep","replace","remove") or bool(file)!=(attachment_action=="replace"):
        a.fail("Lựa chọn tệp giấy mời không hợp lệ.")
    doc=_event(body["event_id"],lock=True)
    if not _edit_allowed(doc,user,lock=True):
        identity.deny()
    if "organizer_agency" not in body and doc.get("organizer_agency") and meta["organizer"]!=doc.organizer:
        a.fail("Chọn lại đơn vị tổ chức từ danh mục.")
    now=now_datetime()
    if now>=get_datetime(doc.starts_on) or now>=get_datetime(meta["starts_on"]):
        a.fail("Sự kiện đã diễn ra. Chỉ được sửa thông tin cơ bản.")
    if a.checked(d.positive_int,body["revision"],maximum=2147483646)!=int(doc.revision):
        a.fail("Sự kiện đã thay đổi. Vui lòng tải lại.")
    all_rows=_all_invites(doc.name,lock=True)
    active={key:row for key,row in all_rows.items() if row.is_current}
    removed=sorted(set(active)-set(guests))
    added=sorted(set(guests)-set(active))
    if removed:
        for start in range(0,len(removed),250):
            chunk=removed[start:start+250]
            marks=", ".join(["%s"]*len(chunk))
            conflict=frappe.db.sql(f"""
                SELECT 1 FROM `tabVPTUTQ Event Meal` m
                JOIN `tabConference Invitation` i ON i.conference=m.conference
                WHERE m.event=%s AND i.zalo_user IN ({marks}) LIMIT 1
            """,(doc.name,*chunk))
            if conflict:
                a.fail("Khách đã được mời dùng cơm. Cần đối soát danh sách bữa trước khi rút giấy mời.")
    if len(all_rows)+sum(key not in all_rows for key in added)>d.MAX_SELECTION:
        a.fail("Lịch sử danh sách khách mời vượt giới hạn xử lý.")
    people=a._people(tuple(added))
    notice_rows=frappe.db.sql("""
        SELECT name,notice_key,recipient_zalo,milestone,kind,purpose,state,attempt_count,invitation
        FROM `tabVPTUTQ Event Notice` WHERE event=%s ORDER BY name LIMIT %s FOR UPDATE
    """,(doc.name,len(d.MILESTONES)*(d.MAX_SELECTION+1)+1),as_dict=True)
    if len(notice_rows)>len(d.MILESTONES)*(d.MAX_SELECTION+1):
        a.fail("Dữ liệu thông báo cần được đối soát.")
    if any(row.state=="Sending" for row in notice_rows):
        a.fail("Đang xử lý thông báo. Vui lòng thử lại sau khi đối soát.")
    attempted={row.recipient_zalo for row in notice_rows if row.kind=="Guest" and (int(row.attempt_count or 0)>0 or row.state=="Sent")}
    for key in added:
        previous=all_rows.get(key)
        if previous and (previous.response_state!="Pending" or key in attempted):
            a.fail("Giấy mời đã có phản hồi hoặc lịch sử gửi. Cần đối soát trước khi mời lại.")
    plans=a.checked(d.notice_plan,doc.name,doc.creator_zalo,list(guests),list(notify),flags,
        meta["starts_on"],meta["ends_on"],created_on=get_datetime(doc.creation),
        assess_on=now,response_deadline=deadline)
    existing_notices={row.notice_key:row for row in notice_rows}
    previous_invitation={row.recipient_zalo for row in notice_rows if row.kind=="Guest" and
                         row.purpose=="Invitation" and (int(row.attempt_count or 0)>0 or row.state=="Sent")}
    planned=[]
    for plan in plans:
        old=existing_notices.get(plan["notice_key"])
        if old and (int(old.attempt_count or 0)>0 or old.state=="Sent"):
            continue  # Preserve the original actual delivery, never re-send it.
        if plan["purpose"]=="Invitation" and plan["recipient"] in previous_invitation:
            plan={**plan,"purpose":"Reminder"}
        planned.append(plan)
    has_file=bool(file) if attachment_action=="replace" else bool(doc.invitation_file and attachment_action=="keep")
    if any(plan["purpose"]=="Invitation" and plan["state"]=="Planned" for plan in planned) and not has_file:
        a.fail("Cần đính kèm tệp giấy mời cho lịch gửi giấy mời đã chọn.")
    _check_ordinary_active_invitation_file(planned,file,existing_event=doc if attachment_action=="keep" else None)
    before_meta={key:str(doc.get(key) or "") if key in ("starts_on","ends_on") else doc.get(key) or "" for key in d.EVENT_FIELDS}
    before={"metadata":before_meta,"response_deadline":str(doc.response_deadline),"milestones":json.loads(doc.milestones or "{}"),
        "guest_count":len(active),"notified_count":sum(bool(row.notify_selected) for row in active.values())}
    current_notify=set(notify)
    ids={}
    for key in removed:
        row=active[key]
        snapshot={"metadata":before_meta,"event_code":doc.event_code,"response_deadline":str(doc.response_deadline),
                  "guest_name":row.guest_name,"guest_name_source":row.get("guest_name_source"),"response_state":row.response_state,"substitute_name":row.substitute_name or "",
                  "substitute_organization":row.substitute_organization or "","responded_on":str(row.responded_on or "")}
        frappe.db.set_value(a.GUEST,row.name,{"is_current":0,"notify_selected":0,"withdrawn_on":now,
                                           "withdrawn_snapshot":d.canonical(snapshot)})
    for key in guests:
        previous=all_rows.get(key)
        if previous:
            values={"is_current":1,"guest_visible":1,"notify_selected":int(key in current_notify)}
            if not previous.is_current:
                profile=people[key]
                values.update(**person_names.snapshot_values(profile),position=profile["position"],
                              organization=profile["organization"],department=profile["department"],**org.snapshot_values(profile),withdrawn_on=None,
                              current_invitation_since=now_datetime())
            frappe.db.set_value(a.GUEST,previous.name,values)
            ids[key]=previous.name
        else:
            profile=people[key]
            invitation=a.insert(a.GUEST,{"event":doc.name,"zalo_user":key,
                "invite_key":d.digest(["event-invite-v1",doc.name,key]),**person_names.snapshot_values(profile),
                "position":profile["position"],"organization":profile["organization"],"department":profile["department"],**org.snapshot_values(profile),
                "notify_selected":int(key in current_notify),"response_state":"Pending","is_current":1,"guest_visible":1,
                "current_invitation_since":now_datetime()})
            ids[key]=invitation.name
    current_plan_keys={item["notice_key"] for item in planned}
    for row in notice_rows:
        if (row.notice_key not in current_plan_keys and not int(row.attempt_count or 0) and row.state!="Sent"
                and row.state!="Cancelled"):
            frappe.db.set_value(a.NOTICE,row.name,{"state":"Cancelled","failure_code":None,
                "evaluated_on":None,"verification_state":"Not evaluated"})
    for plan in planned:
        values={"due_on":plan["due_on"],"state":plan["state"],"purpose":plan["purpose"],"failure_code":None,
                "evaluated_on":None,"verification_state":"Not evaluated","verification_next_on":None}
        prior=existing_notices.get(plan["notice_key"])
        if prior:
            frappe.db.set_value(a.NOTICE,prior.name,values)
        else:
            a.insert(a.NOTICE,{**values,"event":doc.name,"milestone":plan["milestone"],"notice_key":plan["notice_key"],
                 "recipient_zalo":plan["recipient"],"kind":plan["kind"],
                 "invitation":ids[plan["recipient"]] if plan["kind"]=="Guest" else None})
    doc.update({**meta,**({"organizer_agency":organizer_link} if organizer_link else {}),"response_deadline":deadline,"milestones":d.canonical(flags),"revision":int(doc.revision)+1})
    if attachment_action=="remove":
        doc.invitation_file=None
        doc.attachment_digest=None
    doc.save(ignore_permissions=True)
    if attachment_action=="replace":
        _attach(doc,file)
        _check_ordinary_active_invitation_file(planned,existing_event=doc)
    after={"metadata":meta,"response_deadline":deadline,"milestones":flags,"guest_count":len(guests),"notified_count":len(notify)}
    _audit(doc.name,user,"Cập nhật sự kiện trước giờ bắt đầu",{"before":before,"after":after,
        "withdrawn":[person_names.snapshot(active[key])["display_name"] for key in removed],
        "added":[people[key].get("display_name") or people[key]["full_name"] for key in added],"attachment_action":attachment_action,
        "historical_deliveries_preserved":True})
    return {"id":doc.name,"revision":int(doc.revision),"guest_count":len(guests)}
