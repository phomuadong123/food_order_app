"""Event-to-meal orchestration; one new linked meal = one native session.

All native registration/closing/correction/service rules remain in the
existing conference module. New object grants limit only linked sessions.
"""
import frappe
from frappe.utils import get_datetime, now_datetime

from food_order_app.conference import api as native
from food_order_app import person_names, organization_catalog as org

from . import api as a
from . import domain as d
from . import notice_audit as notice_logs
from . import event_service as events
from . import identity
from . import linked_scope
from . import follower_membership

MEAL_NOTICE="VPTUTQ Meal Notice"


def _guests(event,*,lock=False):
    # Current locking reads after the event lock prevent a stale selected roster.
    rows=frappe.db.sql("""
        SELECT zalo_user,guest_name,guest_name_source,position,organization,unit,department,agency_ref,unit_ref,department_ref,job_title_ref FROM `tabVPTUTQ Event Guest`
        WHERE event=%s AND is_current=1 ORDER BY zalo_user LIMIT %s
    """+(" FOR UPDATE" if lock else ""),(event,d.MAX_SELECTION+1),as_dict=True)
    if len(rows)>d.MAX_SELECTION or len({row.zalo_user for row in rows})!=len(rows):
        a.fail("Danh sách khách mời cần được đối soát.")
    return {row.zalo_user:row for row in rows}


def meal_agencies():
    identity.read_user(admin_only=True)
    rows=frappe.get_all(native.AGENCY,filters={"active":1},fields=("name","agency_name"),
                        order_by="agency_name,name",limit_page_length=10001)
    if len(rows)>10000:
        a.fail("Danh mục đơn vị cần được lọc.")
    return [{"id":row.name,"name":row.agency_name} for row in rows]


def event_meal_candidates(event_id,search="",page=None,page_size=25,agency_id="",unit_id="",department_id="",position_id="",metadata_status="all"):
    user=identity.read_user(admin_only=True)
    doc=events._event(event_id)
    if not events._edit_allowed(doc,user):
        identity.deny()
    filters=org.filters(agency_id,unit_id,department_id,position_id,metadata_status)
    if page is None and (search or org.filtered(filters)):a.fail("Vui lòng chọn trang danh sách.")
    if page is None:
        guests=_guests(doc.name);pager={}
    else:
        page,size,_=a.checked(d.pagination,page,page_size)
        needle=a.checked(d.like_term,search)
        scope,params=org.append_filters(filters,alias="eg")
        rows,pager=a.sql_page("""SELECT eg.zalo_user,eg.guest_name,eg.guest_name_source,eg.position,eg.organization,eg.unit,eg.department,
            eg.agency_ref,eg.unit_ref,eg.department_ref,eg.job_title_ref
            FROM `tabVPTUTQ Event Guest` eg LEFT JOIN `tabZalo User Map` u ON u.name=eg.zalo_user
            WHERE eg.event=%s AND eg.is_current=1 AND (COALESCE(eg.guest_name,'') LIKE %s ESCAPE '!' OR
            COALESCE(u.real_name,'') LIKE %s ESCAPE '!' OR COALESCE(u.full_name,'') LIKE %s ESCAPE '!' OR
            COALESCE(eg.organization,'') LIKE %s ESCAPE '!' OR COALESCE(eg.unit,'') LIKE %s ESCAPE '!' OR
            COALESCE(eg.department,'') LIKE %s ESCAPE '!' OR COALESCE(eg.position,'') LIKE %s ESCAPE '!')"""+scope+" ORDER BY eg.guest_name,eg.name",
            (doc.name,*([needle]*7),*params),page,size)
        guests={row.zalo_user:row for row in rows}
    current=a._people(tuple(guests),require_all=False)
    return dict(pager,items=[{"id":row.zalo_user,"full_name":row.guest_name,
           **person_names.snapshot(row,{"real_name":current[row.zalo_user].get("real_name"),
                                      "full_name":current[row.zalo_user].get("zalo_name")} if row.zalo_user in current else None),
           **org.public_bits(row)}
           for row in guests.values()])


def _created_rows(rows,*,repeated):
    return {"items":[{"id":r.name,"conference_id":r.conference,"venue_category":r.venue_category,
                      "meal_starts_on":str(r.meal_starts_on),"meal_ends_on":str(r.meal_ends_on)}
                     for r in rows],"repeated":repeated}


def _batch_rows(batch_key):
    return frappe.db.sql("""
        SELECT name,conference,event,venue_category,meal_starts_on,meal_ends_on,payload_digest,batch_position
        FROM `tabVPTUTQ Event Meal` WHERE batch_key=%s ORDER BY batch_position LIMIT %s FOR UPDATE
    """,(batch_key,d.MAX_MEALS_PER_REQUEST+1),as_dict=True)


def request_specs(specs, *, optional=False):
    if not isinstance(specs,list) or not (0 if optional else 1)<=len(specs)<=d.MAX_MEALS_PER_REQUEST:
        a.fail("Số bữa ăn trong yêu cầu không hợp lệ.")
    if any(not d.meal_fields_valid(item) for item in specs):
        a.fail("Thông tin bữa cơm không hợp lệ.")
    return specs


def prepare_specs(specs,event,allowed):
    """Validate independent meal details; inherit only exact existing metadata."""
    result=[]
    for raw in request_specs(specs):
        value=dict(raw)
        if value["title"] in (None,""):
            value["title"]=event.get("title")
        if value["venue"] in (None,""):
            value["venue"]=event.get("venue")
        if value["organizer_agency"] in (None,"") and event.get("organizer_agency"):
            value["organizer_agency"]=event.get("organizer_agency")
        if value["organizer_agency"] in (None,""):
            agencies=frappe.db.sql("""
                SELECT name FROM `tabConference Agency` WHERE active=1
                AND BINARY agency_name=BINARY %s ORDER BY name LIMIT 2
            """,(event.get("organizer") or "",),as_dict=True)
            if len(agencies)!=1:
                a.fail("Chọn đơn vị tổ chức bữa cơm trong danh mục đang hoạt động.")
            value["organizer_agency"]=agencies[0].name
        result.append(a.checked(d.meal_metadata,value,allowed))
    return result


def create_meals():
    user,body=a.post_payload()
    a.checked_keys(body,{"event_id","request_id","meals"})
    doc=events._event(body["event_id"],lock=True)
    return _create_meals_for_event(user,doc,body["request_id"],body["meals"])


def _create_meals_for_event(user,doc,request_id,specs,*,prepared=None,expected_guests=None,replay_only=False):
    # Internal caller is an already verified write principal, with the event
    # row locked or inserted in the same transaction. Never commit here.
    if not events._edit_allowed(doc,user,lock=True):
        identity.deny()
    request_id=events.canonical_request_id(request_id)
    specs=request_specs(specs)
    batch_key=d.digest(["event-meals-v1",doc.name,user.name,request_id])
    # Bind the exact input before resolving the event's current guest snapshot.
    # A retry with guest_ids:null must reuse the previously stored roster even
    # if the event has changed; never select new guests or recreate a meal.
    payload_digest=d.digest(specs)
    existing=_batch_rows(batch_key)
    if existing:
        if (len(existing)!=len(specs) or any(row.event!=doc.name or row.payload_digest!=payload_digest
                or int(row.batch_position)!=index for index,row in enumerate(existing,1))):
            a.fail("Mã yêu cầu đã được dùng cho danh sách bữa khác.")
        return _created_rows(existing,repeated=True)
    if replay_only:
        a.fail("Không tìm thấy danh sách bữa cơm đã lưu. Cần đối soát yêu cầu.")
    snapshot=_guests(doc.name,lock=True)
    allowed=list(snapshot)
    if prepared is not None:
        # A compound event create prevalidated the exact new guest roster;
        # it must be the same current snapshot just inserted in this request.
        if expected_guests is None or set(allowed)!=set(expected_guests) or len(prepared)!=len(specs):
            a.fail("Danh sách khách mời bữa cơm không khớp sự kiện.")
        specs=prepared
    else:
        specs=prepare_specs(specs,doc,allowed)
    now=now_datetime()
    specs=[{**spec,"notify_times":a.checked(d.resolve_meal_notify_times,spec,now)} for spec in specs]
    if sum(len(spec["guest_ids"]) for spec in specs)>d.MAX_SELECTION or sum(
            len(spec["notify_ids"])*len(spec["notify_times"]) for spec in specs)>50000:
        a.fail("Yêu cầu có quá nhiều danh sách. Vui lòng chia thành các nhóm bữa nhỏ hơn.")
    if get_datetime(doc.ends_on)<=now:
        a.fail("Sự kiện đã kết thúc. Chỉ được cập nhật thông tin được phép.")
    # Validate complete batch before any native writes.
    for spec in specs:
        org.organizer(spec["organizer_agency"],lock=True)
        if spec["open_registration"] and get_datetime(spec["deadline"])<=now:
            a.fail("Hạn đăng ký phải còn hiệu lực để mở đăng ký.")
        # Non-following or inactive guests cannot be newly forced into a native
        # meal. Native _add_guests also checks the exact current map.
    selected=sorted({name for spec in specs for name in spec["guest_ids"]})
    for start in range(0,len(selected),250):
        chunk=selected[start:start+250]
        marks=", ".join(["%s"]*len(chunk))
        follower,params=follower_membership.predicate()
        eligible=frappe.db.sql(f"""
            SELECT u.name FROM `tabZalo User Map` u WHERE u.name IN ({marks})
            AND COALESCE(u.zalo_id,'')<>'' AND (u.is_active=1 OR ({follower}))
        """,(*chunk,*params),as_dict=True)
        if {row.name for row in eligible}!=set(chunk):
            a.fail("Có khách mời không còn đủ điều kiện nhận đăng ký cơm.")
    actor=f"Zalo: {identity.name_of(user)} ({user.name})"
    created=[]
    for position,spec in enumerate(specs,1):
        start=get_datetime(spec["meal_starts_on"])
        native_values={"conference_name":spec["title"],"organizer":spec["organizer_agency"],
            "description":doc.summary,"starts_on":spec["meal_starts_on"],"ends_on":spec["meal_ends_on"],
            "venue":spec["venue"],"registration_starts_on":spec["registration_starts_on"],"deadline":spec["deadline"],
            "coordinator":identity.name_of(user),"contact":doc.contact,"message":"","notes":"",
            "meals":[{"meal_date":start.date().isoformat(),"meal_period":spec["meal_period"],"venue":spec["venue"]}],
            "zalo_users":list(spec["guest_ids"])}
        conf_id=native._save_conference(native_values,actor=actor,guest_snapshots=snapshot)
        row=a.insert(a.EVENT_MEAL,{"event":doc.name,"conference":conf_id,"creator_zalo":user.name,
            "venue_category":spec["venue_category"],"meal_starts_on":spec["meal_starts_on"],
            "meal_ends_on":spec["meal_ends_on"],"batch_key":batch_key,"creation_key":d.digest([batch_key,position]),
            "payload_digest":payload_digest,"batch_position":position,"revision":1})
        native_invites=frappe.db.sql("""
            SELECT name,zalo_user FROM `tabConference Invitation` WHERE conference=%s ORDER BY zalo_user FOR UPDATE
        """,(conf_id,),as_dict=True)
        invites={x.zalo_user:x.name for x in native_invites}
        if set(invites)!=set(spec["guest_ids"]) or len(invites)!=len(native_invites):
            a.fail("Danh sách khách mời cơm không khớp lựa chọn.")
        for time in spec["notify_times"]:
            for recipient in spec["notify_ids"]:
                a.insert(MEAL_NOTICE,{"event_meal":row.name,"invitation":invites[recipient],"recipient_zalo":recipient,
                    "notice_key":d.digest(["event-meal-notice-v1",row.name,recipient,time]),"due_on":time,
                    "state":"Needs review" if get_datetime(time)<now else "Planned"})
        if spec["open_registration"]:
            native._transition(conf_id,"open",zalo_user=user,actor=actor)
        events._audit(doc.name,user,"Tạo cơm hội nghị",{"meal_id":row.name,"title":spec["title"],
            "venue_category":spec["venue_category"],"guest_count":len(spec["guest_ids"]),
            "deadline":spec["deadline"],"open_registration":spec["open_registration"],
            "notify_count":len(spec["notify_ids"]),"notice_count":len(spec["notify_ids"])*len(spec["notify_times"]),
            "notify_on_open":bool(spec.get("notify_on_open",False))})
        created.append(row)
    return _created_rows(created,repeated=False)


def event_meals(event_id,page=1,page_size=25):
    user=identity.read_user()
    doc=events._event(event_id)
    page,size,offset=a.checked(d.pagination,page,page_size)
    admin=identity.admin(user)
    role=identity.role(user)
    params=[doc.name]
    scope=""
    if not admin:
        # Ordinary guests see their own native invitation. Assigned kitchen
        # staff can see just the meals assigned to them, not the event roster.
        has_event_invite=events._invite(doc.name,user.name)
        assigned=False
        if role=="Quản trị bếp":
            assigned=bool(frappe.db.sql("""
                SELECT 1 FROM `tabVPTUTQ Meal Assignment` a JOIN `tabVPTUTQ Event Meal` m ON m.name=a.event_meal
                WHERE m.event=%s AND a.zalo_user=%s AND a.enabled=1 LIMIT 1
            """,(doc.name,user.name)))
        if not has_event_invite and not assigned:
            identity.deny()
        own="(c.status<>%s AND EXISTS (SELECT 1 FROM `tabConference Invitation` i WHERE i.conference=m.conference AND i.zalo_user=%s))"
        params.extend((native.DRAFT,user.name))
        if assigned:
            own+=" OR EXISTS (SELECT 1 FROM `tabVPTUTQ Meal Assignment` a WHERE a.event_meal=m.name AND a.zalo_user=%s AND a.enabled=1)"
            params.append(user.name)
        scope=" AND ("+own+")"
    rows,pager=a.sql_page("""
        SELECT m.name,m.conference,m.venue_category,m.meal_starts_on,m.meal_ends_on,m.revision,m.ended_on,
               c.conference_name,c.deadline,c.registration_starts_on,c.status,c.coordinator,c.contact,c.notes,cm.name AS native_meal_id,cm.meal_period,cm.venue,
               (SELECT COUNT(*) FROM `tabConference Invitation` i WHERE i.conference=m.conference) AS invited_count
        FROM `tabVPTUTQ Event Meal` m JOIN `tabMeal Conference` c ON c.name=m.conference
        JOIN `tabConference Meal` cm ON cm.parent=c.name AND cm.parenttype='Meal Conference' AND cm.parentfield='meals'
        WHERE m.event=%s
    """+scope+" ORDER BY m.meal_starts_on,m.name",params,page,size)
    results=[]
    for row in rows:
        permissions=linked_scope.permissions(user,row.conference)
        results.append({"id":row.name,"conference_id":row.conference,"title":row.conference_name,
            **({"meal_id":row.native_meal_id} if admin else {}),
            "venue_category":row.venue_category,"venue":row.venue,"meal_period":row.meal_period,
            "meal_starts_on":str(row.meal_starts_on),"meal_ends_on":str(row.meal_ends_on),
            "deadline":str(row.deadline),"registration_starts_on":str(row.registration_starts_on or ""),
            "state":native._state(row),"can_manage":permissions["edit"],"can_service":permissions["service"],
            "ended":get_datetime(row.meal_ends_on)<=now_datetime(),"ended_on":str(row.ended_on or ""),
            "revision":int(row.revision),"can_edit_basic":bool(permissions["edit"] or permissions["service"]),"can_view_notices":bool(permissions["read"]),
            "basic":({"conference_name":row.conference_name,"coordinator":row.coordinator or "","contact":row.contact or "",
                      "notes":row.notes or ""} if permissions["edit"] else
                     {"notes":row.notes or ""} if permissions["service"] else {}),
            "invited_count":int(row.invited_count) if permissions["read"] else None})
    return dict(pager,items=results)


def _link_row(event_meal_id,*,lock=False):
    value=a.checked(d.identifier,event_meal_id)
    row=frappe.db.get_value(a.EVENT_MEAL,value,("name","event","conference","revision","meal_ends_on",
        "ended_on","venue_category"),as_dict=True,for_update=lock)
    if not row:
        identity.deny()
    return row


def meal_notice_candidates(event_meal_id):
    """Only exact linked meal invitation roster, current authorized event editor."""
    user=identity.read_user(admin_only=True)
    row=_link_row(event_meal_id)
    scope=linked_scope.permissions(user,row.conference)
    if not scope["linked"] or not scope["edit"]:identity.deny()
    conf=native._conference(row.conference)
    follower,params=follower_membership.predicate()
    invitations=frappe.db.sql(f"""SELECT ci.zalo_user,ci.guest_name,ci.guest_name_source,ci.position,
        ci.agency_name AS organization,ci.unit_name AS unit,ci.department_name AS department,
        ci.agency_ref,ci.unit_ref,ci.department_ref,ci.job_title_ref,
        CASE WHEN COALESCE(u.zalo_id,'')<>'' AND ({follower}) THEN 1 ELSE 0 END AS eligible
        FROM `tabConference Invitation` ci LEFT JOIN `tabZalo User Map` u ON u.name=ci.zalo_user
        WHERE ci.conference=%s ORDER BY ci.guest_name,ci.name LIMIT %s""",(*params,conf.name,d.MAX_SELECTION+1),as_dict=True)
    if len(invitations)>d.MAX_SELECTION or len({x.zalo_user for x in invitations})!=len(invitations):
        a.fail("Danh sách khách mời cần được đối soát.")
    current=a._people(tuple(x.zalo_user for x in invitations),require_all=False)
    now=now_datetime()
    return {"id":row.name,"revision":int(row.revision),"can_schedule":bool(not row.ended_on and
        native._state(conf,now)==native.OPEN and now<get_datetime(conf.deadline) and now<get_datetime(conf.starts_on)),
        "server_now":str(now.replace(microsecond=0)),"deadline":str(conf.deadline),
        "meal_starts_on":str(conf.starts_on),"registration_starts_on":str(conf.registration_starts_on) if conf.registration_starts_on else None,
        "items":[{"id":x.zalo_user,"full_name":x.guest_name,"eligible":bool(x.eligible),
            **person_names.snapshot(x,{"real_name":current[x.zalo_user].get("real_name"),
                "full_name":current[x.zalo_user].get("zalo_name")} if x.zalo_user in current else None),
            **org.public_bits(x)} for x in invitations]}

def schedule_meal_notices():
    """Explicit new future mốc for an existing linked meal; no historical reset."""
    user,body=a.post_payload()
    a.checked_keys(body,{"event_meal_id","revision","notify_ids","notify_times"})
    row=_link_row(body["event_meal_id"],lock=True)
    scope=linked_scope.permissions(user,row.conference,mutation=True)
    if not scope["linked"] or not scope["edit"]:identity.deny()
    if a.checked(d.positive_int,body["revision"],maximum=2147483646)!=int(row.revision):
        a.fail("Bữa cơm đã thay đổi. Vui lòng tải lại.")
    conf=native._conference(row.conference,True)
    if row.ended_on or get_datetime(row.meal_ends_on)<=now_datetime():
        a.fail("Bữa cơm đã kết thúc.")
    invites=frappe.db.sql("""SELECT name,zalo_user FROM `tabConference Invitation`
      WHERE conference=%s ORDER BY zalo_user FOR UPDATE""",(conf.name,),as_dict=True)
    by_user={x.zalo_user:x.name for x in invites}
    if len(by_user)!=len(invites):a.fail("Danh sách khách mời không khớp.")
    recipients=a.checked(d.selection_subset,body["notify_ids"],list(by_user))
    times=a.checked(d.existing_meal_notice_times,body["notify_times"])
    if not recipients or len(recipients)*len(times)>50000:a.fail("Chọn người nhận và mốc thông báo hợp lệ.")
    now=now_datetime();deadline=get_datetime(conf.deadline);start=get_datetime(conf.starts_on)
    registration=get_datetime(conf.registration_starts_on) if conf.registration_starts_on else None
    pending=[];reused=0
    for when in times:
        due=get_datetime(when)
        for recipient in sorted(recipients):
            key=d.digest(["event-meal-notice-v1",row.name,recipient,when])
            existing=frappe.db.sql("""SELECT event_meal,invitation,recipient_zalo,due_on FROM `tabVPTUTQ Meal Notice`
              WHERE BINARY notice_key=BINARY %s LIMIT 2 FOR UPDATE""",(key,),as_dict=True)
            if existing:
                if len(existing)!=1 or (existing[0].event_meal,existing[0].invitation,existing[0].recipient_zalo,get_datetime(existing[0].due_on))!=(row.name,by_user[recipient],recipient,due):
                    a.fail("Mốc thông báo không khớp với yêu cầu đã lưu.")
                reused+=1;continue
            if native._state(conf,now)!=native.OPEN or not now<due<=start or due>=deadline or registration and due<registration:
                a.fail("Chỉ thêm mốc thông báo còn thời gian khi đăng ký đang mở, trước hạn đăng ký.")
            pending.append({"event_meal":row.name,"invitation":by_user[recipient],"recipient_zalo":recipient,
                "notice_key":key,"due_on":when,"state":"Planned"})
    # Existing keys are never replayed, even if eligibility changed since send.
    # Newly selected recipients must still have exact current Following evidence.
    new_recipients=sorted({item["recipient_zalo"] for item in pending})
    follower,params=follower_membership.predicate()
    for offset in range(0,len(new_recipients),250):
        chunk=new_recipients[offset:offset+250];marks=", ".join(["%s"]*len(chunk))
        eligible=frappe.db.sql(f"""SELECT u.name FROM `tabZalo User Map` u WHERE u.name IN ({marks})
            AND COALESCE(u.zalo_id,'')<>'' AND ({follower})""",(*chunk,*params),as_dict=True)
        if {x.name for x in eligible}!=set(chunk):a.fail("Có người nhận không còn đủ điều kiện nhận OA.")
    # Validate all exact targets before insertion; deterministic notice keys make
    # duplicate requests return existing rows without rearming prior delivery.
    for item in pending:a.insert(MEAL_NOTICE,item)
    if pending:events._audit(row.event,user,"Thêm mốc thông báo cơm hội nghị",{"meal_id":row.name,
        "recipient_count":len(recipients),"new_notice_count":len(pending),"existing_notice_count":reused})
    return {"id":row.name,"revision":int(row.revision),"new_notice_count":len(pending),"existing_notice_count":reused}

def update_meal_basic():
    user,body=a.post_payload(admin_only=False)
    a.checked_keys(body,{"event_meal_id","revision","changes"})
    row=_link_row(body["event_meal_id"],lock=True)
    scope=linked_scope.permissions(user,row.conference,mutation=True)
    allowed={"conference_name","coordinator","contact","notes"} if scope["edit"] else {"notes"} if scope["service"] else set()
    changes=body["changes"]
    if not isinstance(changes,dict) or not changes or not set(changes).issubset(allowed):
        identity.deny()
    if a.checked(d.positive_int,body["revision"],maximum=2147483646)!=int(row.revision):
        a.fail("Bữa cơm đã thay đổi. Vui lòng tải lại.")
    values={key:a.checked(d.text,val,maximum=4000 if key=="notes" else 140,
          required=key=="conference_name",multiline=key=="notes") for key,val in changes.items()}
    conf=native._conference(row.conference,True)
    before={key:conf.get(key) or "" for key in values}
    changed={key:val for key,val in values.items() if before[key]!=val}
    if changed:
        if frappe.db.sql("SELECT name FROM `tabVPTUTQ Meal Notice` WHERE event_meal=%s AND state='Sending' LIMIT 1 FOR UPDATE",
                         (row.name,)):
            a.fail("Đang xử lý thông báo bữa ăn. Vui lòng thử lại sau.")
        conf.update(changed)
        conf.save(ignore_permissions=True)
        frappe.db.set_value(a.EVENT_MEAL,row.name,"revision",int(row.revision)+1)
        actor=f"Zalo: {identity.name_of(user)} ({user.name})"
        details={"meal_id":row.name,"before":{key:before[key] for key in changed},"after":changed}
        native._event(conf,"Cập nhật thông tin cơ bản",details,actor=actor)
        events._audit(row.event,user,"Cập nhật thông tin cơ bản bữa cơm",details)
    return {"id":row.name,"revision":int(row.revision)+int(bool(changed)),"changed":bool(changed)}


def event_meal_notices(event_meal_id,page=1,page_size=25,state="all",verification_state="all",search="",start="",end="",date_basis="planned",kind="all",purpose="all"):
    # Admin all permitted linked meals; exact assigned kitchen read-only;
    # ordinary guest has no management log access.
    user=identity.read_user()
    row=_link_row(event_meal_id)
    scope=linked_scope.require(user,row.conference,"read")
    page,size,offset=a.checked(d.pagination,page,page_size)
    filter_sql,params=a.checked(notice_logs.list_filters,state,verification_state,search,start,end,
                               recipient_sql=person_names.sql_snapshot("i"),date_basis=date_basis,kind=kind,purpose=purpose,meal=True)
    rows,pager=a.sql_page(f"""
        SELECT n.name,n.due_on,n.state,n.attempt_count,n.failure_code,n.completed_on,{person_names.sql_snapshot("i")} AS recipient_name,
            n.recipient_zalo,n.evaluated_on,n.attempted_on,n.accepted_on,n.verified_on,n.verification_state,n.verification_checked_on,n.verification_attempt_count
        FROM `tabVPTUTQ Meal Notice` n JOIN `tabConference Invitation` i
        ON i.name=n.invitation AND i.conference=%s
        WHERE n.event_meal=%s{filter_sql} ORDER BY n.due_on,n.name
    """,(row.conference,row.name,*params),page,size)
    return dict(pager,items=[notice_logs.list_row(r,can_retry=scope["edit"])|{"kind":"Guest","purpose":"Meal reminder"} for r in rows])


def event_meal_notice_logs(event_meal_id,notice_id,page=1,page_size=25,step="all"):
    user=identity.read_user()
    row=_link_row(event_meal_id)
    linked_scope.require(user,row.conference,"read")
    notice_id=a.checked(d.identifier,notice_id)
    if not frappe.db.exists(MEAL_NOTICE,{"name":notice_id,"event_meal":row.name}):
        identity.deny()
    page,size,offset=a.checked(d.pagination,page,page_size)
    return a.checked(notice_logs.list_logs,{"event":row.event,"event_meal":row.name,"notice_type":"Meal","notice_id":notice_id},page,size,offset,step)


def finalize_due_meals():
    """Independent end witness, never infer actual service or reopen a vote.

    Native deadline closure still owns the authoritative registration snapshot.
    At actual configured end, record the terminal observation once. Draft or
    cancelled linked meals remain their genuine native state.
    """
    cutoff=now_datetime()
    after=None
    while True:
        cursor="" if after is None else " AND (meal_ends_on>%s OR (meal_ends_on=%s AND name>%s))"
        args=(cutoff,) if after is None else (cutoff,after[0],after[0],after[1])
        rows=frappe.db.sql("""
            SELECT name,meal_ends_on FROM `tabVPTUTQ Event Meal` WHERE meal_ends_on<=%s AND ended_on IS NULL
        """+cursor+" ORDER BY meal_ends_on,name LIMIT 100",args,as_dict=True)
        if not rows:
            return
        after=(rows[-1].meal_ends_on,rows[-1].name)
        for candidate in rows:
            try:
                row=_link_row(candidate.name,lock=True)
                if row.ended_on or get_datetime(row.meal_ends_on)>cutoff:
                    frappe.db.rollback()
                    continue
                conf=native._conference(row.conference,True)
                native._close_if_due_locked(conf)
                frappe.db.set_value(a.EVENT_MEAL,row.name,{"ended_on":now_datetime(),"ended_native_state":conf.status})
                a.insert(a.AUDIT,{"event":row.event,"action":"Ghi nhận kết thúc bữa cơm","details":d.canonical({"_actor": {"actor_name":person_names.AUTOMATIC,"actor_name_source":"automatic"},
                    "meal_id":row.name,"native_state":conf.status,"configured_end":str(row.meal_ends_on)})})
                frappe.db.commit()
            except Exception:
                frappe.db.rollback()
                frappe.logger("vptutq_event_meal").error("Không thể ghi nhận kết thúc bữa cơm; sẽ thử lại.")
        if len(rows)<100:
            return
