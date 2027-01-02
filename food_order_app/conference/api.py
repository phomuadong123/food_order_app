import json
from datetime import date,timedelta
from hashlib import sha256
from uuid import uuid4

import frappe
from frappe.utils import get_datetime, now_datetime

from food_order_app.conference import access, notifications
from food_order_app import person_names, organization_catalog as org
from food_order_app.lunch_extensions.vote_auth import require_vote_csrf
from food_order_app.vptutq_events import linked_scope
from food_order_app.vptutq_events import domain as paging_rules
from food_order_app.pagination import page_window,query_page

AGENCY = "Conference Agency"
GUEST = "Conference Guest"
CONFERENCE = "Meal Conference"
INVITE = "Conference Invitation"
EVENT = "Conference Event"
OFFICE = "Conference Office"
KITCHEN = "Conference Kitchen"
DRAFT = "Bản nháp"
OPEN = "Đang lấy ý kiến"
SCHEDULED = "Chưa đến giờ đăng ký"
EXPIRED = "Hết hạn lấy ý kiến"
CLOSED = "Đã chốt"
DONE = "Hoàn thành"
CANCELLED = "Đã huỷ"
AUTO_ACTOR = "Hệ thống (tự động)"
PERIODS = ("Sáng", "Trưa", "Tối")
CATALOGS = {
    "agency": (AGENCY, ("agency_code", "agency_name", "abbreviation", "active", "notes")),
    "guest": (GUEST, ("guest_code", "full_name", "position", "agency", "phone", "zalo_id",
                     "zalo_verified", "oa_follow", "active", "notes", "zalo_user")),
}
CONFERENCE_FIELDS = ("conference_code", "conference_name", "organizer", "description", "starts_on",
                     "ends_on", "venue", "registration_starts_on", "deadline", "coordinator", "contact", "message", "notes")
INVITE_FIELDS = ("name", "guest", "zalo_user", "guest_name", "guest_name_source", "position", "agency_name", "agency", "unit_name","department_name", "agency_ref","unit_ref","department_ref","job_title_ref", "delivery",
                 "answers", "responded_on", "response_source", "response_note")
INVITABLE = (DRAFT, SCHEDULED, OPEN)


def _require(allowed):
    if not allowed:
        frappe.throw("Bạn không có quyền thực hiện thao tác này.", frappe.PermissionError)


def _check(condition, message):
    if not condition:
        frappe.throw(message)


def _insert(doctype, **values):
    return frappe.get_doc({"doctype": doctype, **values}).insert(ignore_permissions=True)


def _data(value, default):
    return json.loads(value) if value else default


def _actor_info(raw, witness=None):
    info=person_names.recorded_actor(raw,witness)
    if info is not None:return info
    label=frappe.db.get_value("User",raw,"full_name") if raw and raw!="Guest" else None
    return person_names.native_actor(raw,label)


def _actor_witness(raw):
    # All actor strings are built server-side, never from form payload.
    if raw==AUTO_ACTOR:return "automatic"
    if isinstance(raw,str) and raw.startswith("Zalo: "):
        label,sep,ref=raw[6:].rpartition(" (")
        if sep and ref.endswith(")"):
            user=access.profile(ref[:-1])
            info=person_names.actor(user)
            if label==info["actor_name"] and info["actor_name_source"] in ("real","zalo"):
                return info["actor_name_source"]
    return None


def _event(conf, action, details, invite=None, *, actor=None, **values):
    actual=actor if actor is not None else access.actor()
    witness=_actor_witness(actual)
    if witness:details=dict(details,_actor_name_source=witness)
    # Record a source witness only when the outgoing presentation matches
    # the exact authorized invitation or the explicitly linked recipient.
    if details.get("recipient"):
        record=frappe.db.get_value(INVITE,invite,("guest_name","guest_name_source"),as_dict=True) if invite else None
        info=person_names.snapshot(record) if record else person_names.fields(access.profile(values.get("recipient_zalo_user")))
        if details["recipient"]==info["display_name"]:
            details=dict(details,_recipient_name_source=info["name_source"])
    return _insert(EVENT, conference=conf.name, invitation=invite, action=action,
                   actor=actual, details=frappe.as_json(details), **values)


def _conference(name, lock=False):
    _check(name and frappe.db.exists(CONFERENCE, name), "Không tìm thấy hội nghị.")
    if lock:
        # get_doc(..., for_update=True) is not consistently propagated by every
        # Frappe data path.  The explicit row lock serializes a guest response
        # against closing the conference, so the closure snapshot cannot omit a
        # response that was accepted by the API.
        frappe.db.sql(f"SELECT name FROM `tab{CONFERENCE}` WHERE name = %s FOR UPDATE", (name,))
    return frappe.get_doc(CONFERENCE, name, for_update=lock)


def _state(conf, now=None):
    if conf.status == OPEN:
        now = now if now is not None else now_datetime()
        if get_datetime(conf.deadline) <= now:
            return EXPIRED
        if conf.registration_starts_on and get_datetime(conf.registration_starts_on) > now:
            return SCHEDULED
    return conf.status


def _meal(row):
    return dict(name=row.name, meal_date=row.meal_date, meal_period=row.meal_period, venue=row.venue)


def _meals(conf):
    return sorted((_meal(row) for row in conf.meals),
                  key=lambda row: (row["meal_date"], PERIODS.index(row["meal_period"])))


def _response_history(conf, invitation):
    rows = frappe.get_all(EVENT, filters={"conference": conf.name, "invitation": invitation,
                                         "action": "Ghi nhận phản hồi"},
                          fields=("actor", "creation", "details"), order_by="creation desc, name")
    items=[]
    for row in rows:
        data=_data(row.details,{})
        info=_actor_info(row.actor,data.get("_actor_name_source"))
        items.append(dict(creation=row.creation,actor=info["actor_name"],**info,
               **{key:value for key,value in data.items() if key in ("before","after","source","note")}))
    return items


def _display_actor(actor):
    return _actor_info(actor)["actor_name"]


def _public_event(event, active_index=None):
    data = _data(event.details, {})
    info=_actor_info(event.actor,data.pop("_actor_name_source",None))
    guest_source=data.pop("_guest_name_source",None)
    recipient_source=data.pop("_recipient_name_source",None)
    if data.get("source")=="Zalo OA":
        data.pop("oa_receipt_ref",None)  # native-only provider receipt witness
        from food_order_app.conference.meal_history import local_time
        times=[local_time(data.get(k)) for k in ("provider_occurred_on","fetched_on","processed_on")]
        if all(times) and times[0]<=times[1]<=times[2]:
            data.update(zip(("provider_occurred_on","fetched_on","processed_on"),times))
        else:
            for k in ("provider_occurred_on","fetched_on","processed_on"):data.pop(k,None)
    if data.get("transport"):
        safe = {key: data.get(key) for key in ("recipient", "transport", "kind")}
        from food_order_app import secure_oa
        if data["transport"]=="zalo-v2-government-active-events":
            # Durable authorized native history remains visible even if sending is OFF.
            from food_order_app.conference import meal_history
            from food_order_app.vptutq_events.notice_audit import site_time
            safe["kind"] = data.get("kind") if data.get("kind") in ("all", "selected", "pending", "new", "tracking") else None
            safe.update(meal_history.active_projection(data,event.action,event,active_index or {},notifications._notice_text,site_time))
        elif data["transport"] in ("zalo","zalo-v2-government-reply") and secure_oa.required(getattr(frappe,"conf",{})):
            # Existing legacy authorized projection unchanged.
            safe["kind"] = data.get("kind") if data.get("kind") in ("all", "selected", "pending", "new", "tracking") else None
            safe.update(notifications.public_delivery_details(data,event.action))
        data=safe
    elif event.action == "Lưu danh sách chốt":
        data = {key: data[key] for key in ("summary", "note", "deadline") if key in data}
    elif event.action == "Điều chỉnh danh sách đã chốt":
        data = {key: data[key] for key in ("guest_name", "note", "source", "before", "after", "revision") if key in data}
    if "guest_name" in data:
        data.update(person_names.recorded(data["guest_name"],guest_source))
    if "recipient" in data:
        if recipient_source in ("real","zalo","historical","unknown"):
            data.update(recipient_display_name=data["recipient"],recipient_name_source=recipient_source)
        else:
            recorded=person_names.recorded(data["recipient"])
            data.update(recipient_display_name=recorded["display_name"],recipient_name_source=recorded["name_source"])
    return dict({k:event[k] for k in ("action","actor","creation","details","invitation")}, actor=info["actor_name"], details=data, **info)


def _invites(conf, lock=False):
    if lock:
        fields = ", ".join(f"`{field}`" for field in INVITE_FIELDS)
        return frappe.db.sql(
            f"SELECT {fields} FROM `tab{INVITE}` WHERE conference = %s "
            "ORDER BY agency_name, guest_name, name FOR UPDATE",
            (conf.name,), as_dict=True,
        )
    return frappe.get_all(INVITE, filters={"conference": conf.name}, fields=INVITE_FIELDS,
                          order_by="agency_name, guest_name, name")


def response_group(answers, meals):
    values = [answers.get(meal["name"]) for meal in meals]
    if "yes" in values:
        return "yes"
    if values and all(value == "no" for value in values):
        return "no"
    return "partial" if any(values) else "pending"


def _summary(meals, invites):
    totals = {"invited": 0, "yes": 0, "no": 0, "pending": 0, "partial": 0, "incomplete": 0}
    meal_counts = [dict(meal, quantity=0) for meal in meals]
    for invite in invites:
        totals["invited"] += 1
        answers = invite["answers"]
        totals[response_group(answers, meals)] += 1
        totals["incomplete"] += int(not all(meal["name"] in answers for meal in meals))
        for meal in meal_counts:
            meal["quantity"] += int(answers.get(meal["name"]) == "yes")
    replied = totals["invited"] - totals["pending"]
    return dict(totals=totals, meals=meal_counts, response_rate=round(100 * replied / totals["invited"], 1) if totals["invited"] else 0)


@frappe.whitelist(allow_guest=True, methods=["GET"])
def capabilities():
    access.no_store()
    return access.capabilities(access.principal())


@frappe.whitelist(allow_guest=True, methods=["GET"])
def catalog(kind,option_kind="organizer",agency_id="",unit_id="",search="",page=None,page_size=25):
    access.no_store()
    if kind=="organization":
        access.check_management("kitchen")
        _check(page is not None,"Vui lòng chọn trang danh mục.")
        return org._options(option_kind,agency_id,unit_id,search,page,page_size)
    access.check_management("office")
    _check(page is None and not agency_id and not unit_id and not search,"Danh mục không hợp lệ.")
    _check(kind in CATALOGS, "Danh mục không hợp lệ.")
    table, fields = CATALOGS[kind]
    rows=frappe.get_all(table,fields=("name",*fields),order_by=f"{fields[1]} asc")
    if kind!="guest":return rows
    # Preserve manually entered catalog names and only prefer a current
    # administrative name from an EXACT existing, verified link.
    keys=sorted({r.zalo_user for r in rows if r.zalo_user and r.zalo_verified==1 and r.zalo_id})
    linked={}
    for offset in range(0,len(keys),200):
        linked.update({u.name:u for u in frappe.get_all(access.MAP,
            filters={"name":["in",keys[offset:offset+200]]},fields=("name","zalo_id","real_name","full_name"))})
    result=[]
    for row in rows:
        current=linked.get(row.zalo_user) if row.zalo_verified==1 else None
        if current is not None and (not row.zalo_id or row.zalo_id!=current.zalo_id):
            current=None
        frozen=person_names.recorded(row.full_name,"real")
        # Manually entered catalog names are already business names.
        info=person_names.fields(current) if current is not None else None
        if info and info["name_source"]=="real":
            preferred={"display_name":info["display_name"],"name_source":"real"}
        elif frozen["name_source"]!="unknown":
            preferred=frozen
        else:
            preferred=info or frozen
        result.append(frappe._dict(dict(row,**preferred,recorded_name=frozen["display_name"],
            recorded_name_if_different=frozen["display_name"] if frozen["name_source"]!="unknown"
                and frozen["display_name"]!=preferred["display_name"] else "")))
    return result


def _save_catalog(kind, values, name=None):
    _check(kind in CATALOGS, "Danh mục không hợp lệ.")
    table, fields = CATALOGS[kind]
    # All shared master writes use the canonical revision/parent/state boundary.
    _check(kind!="agency","Vui lòng cập nhật tại Danh mục dùng chung.")
    doc = frappe.get_doc(table, name, for_update=True) if name else frappe.new_doc(table)
    for field in fields:
        if field in values and field != "zalo_user":
            value = values[field]
            doc.set(field, value.strip() if isinstance(value, str) else value)
    if kind == "guest":
        doc.phone = "".join(char for char in str(doc.phone or "") if char.isdecimal()) or None
        doc.zalo_id = doc.zalo_id or None
        if not doc.zalo_id:
            doc.zalo_verified = 0
            doc.oa_follow = "Chưa xác minh"
        elif not doc.zalo_verified:
            doc.oa_follow = "Chưa xác minh"
        doc.zalo_user = (frappe.db.get_value(access.MAP, {"zalo_id": doc.zalo_id}, "name")
                         if doc.zalo_verified and doc.zalo_id else None)
    for field in fields:
        if doc.meta.get_field(field).unique and doc.get(field):
            existing = frappe.db.get_value(table, {field: doc.get(field)}, "name")
            _check(not existing or existing == doc.name,
                   f"Dữ liệu trùng tại trường {doc.meta.get_field(field).label}.")
    return doc.save(ignore_permissions=True).name


@frappe.whitelist(allow_guest=True, methods=["POST"])
def save_catalog(kind, values, name=None):
    access.check_management("office", mutation=True)
    return _save_catalog(kind, frappe.parse_json(values), name)


@frappe.whitelist(allow_guest=True, methods=["GET"])
def conferences(page=None,page_size=20,search="",state="",start="",end=""):
    access.no_store()
    user = access.check_management("kitchen")
    if page is not None:
        return _conferences_page(user,page,page_size,search,state,start,end)
    # Preserve the established unpaged response for existing callers.
    rows = frappe.get_all(CONFERENCE, fields=("name", *CONFERENCE_FIELDS, "status"),
                          order_by="starts_on desc, name")
    from food_order_app.conference.demo import visible_in_presentation

    visible = linked_scope.visible_conferences(user, [row.name for row in rows])
    rows = [row for row in rows if row.name in visible and visible_in_presentation(row)]
    counts = {}
    for invite in frappe.get_all(INVITE, fields=("conference", "responded_on")):
        stats = counts.setdefault(invite.conference, [0, 0])
        stats[0] += 1
        stats[1] += bool(invite.responded_on)
    meals = {}
    for meal in frappe.get_all("Conference Meal", filters={"parenttype": CONFERENCE}, fields=("parent",)):
        meals[meal.parent] = meals.get(meal.parent, 0) + 1
    for row in rows:
        row.status = _state(row)
        row.invited, row.replied = counts.get(row.name, [0, 0])
        row.meal_count = meals.get(row.name, 0)
        row.vote_url = access.target(row.name)
        row.tracking_url = access.auth_path(row.name)
    return rows


def _conferences_page(user,page,page_size,search,state,start,end):
    """Read a bounded page with the existing conference scope, not a new grant."""
    try:
        page,size,_=paging_rules.pagination(page,page_size)
        needle=paging_rules.like_term(search)
        first=date.fromisoformat(start) if start else None
        last=date.fromisoformat(end) if end else None
        if (first and first.isoformat()!=start) or (last and last.isoformat()!=end) or (first and last and first>last):
            raise ValueError()
        after=last+timedelta(days=1) if last else None
    except (ValueError,TypeError,OverflowError):
        _check(False,"Bộ lọc hoặc số trang không hợp lệ.")
    _check(state in ("",DRAFT,OPEN,SCHEDULED,EXPIRED,CLOSED,DONE,CANCELLED),"Trạng thái hội nghị không hợp lệ.")
    from food_order_app.conference.demo import demo_site
    if demo_site():
        # Demo-only presentation rules stay unchanged. The native QA catalog
        # is intentionally complete, then filtered/paged here; never use this
        # branch for production.
        rows=[row for row in conferences()
              if (not state or row.status==state)
              and (not first or get_datetime(row.starts_on).date()>=first)
              and (not last or get_datetime(row.starts_on).date()<=last)
              and search.strip().casefold() in (row.conference_name or "").casefold()]
        pager=page_window(len(rows),page,size)
        offset=(pager["page"]-1)*size
        return dict(pager,items=rows[offset:offset+size])
    where=["COALESCE(c.conference_name,'') LIKE %s ESCAPE '!'"]
    params=[needle]
    # Identical native visible_conferences scope: Admin sees all; kitchen
    # sees unlinked or exactly assigned linked conference rows only.
    if access.role(user)!="Admin":
        where.append("""(NOT EXISTS (SELECT 1 FROM `tabVPTUTQ Event Meal` l WHERE l.conference=c.name)
            OR EXISTS (SELECT 1 FROM `tabVPTUTQ Event Meal` l
                JOIN `tabVPTUTQ Meal Assignment` a ON a.event_meal=l.name
                WHERE l.conference=c.name AND a.zalo_user=%s AND a.enabled=1))""")
        params.append(user.name)
    if first:
        where.append("c.starts_on >= %s");params.append(first.isoformat())
    if after:
        where.append("c.starts_on < %s");params.append(after.isoformat())
    now=now_datetime()
    if state:
        where.append("""(CASE WHEN c.status=%s AND COALESCE(c.deadline,%s)<=%s THEN %s
            WHEN c.status=%s AND c.registration_starts_on>%s THEN %s ELSE c.status END)=%s""")
        params.extend((OPEN,now,now,EXPIRED,OPEN,now,SCHEDULED,state))
    fields=",".join("c."+field for field in ("name",*CONFERENCE_FIELDS,"status"))
    query=f"""SELECT {fields},
        (SELECT COUNT(*) FROM `tabConference Invitation` i WHERE i.conference=c.name) AS invited,
        (SELECT COUNT(*) FROM `tabConference Invitation` i WHERE i.conference=c.name AND i.responded_on IS NOT NULL) AS replied,
        (SELECT COUNT(*) FROM `tabConference Meal` m WHERE m.parent=c.name AND m.parenttype='Meal Conference') AS meal_count
        FROM `tabMeal Conference` c WHERE {" AND ".join(where)}
        ORDER BY c.starts_on DESC,c.name"""
    rows,pager=query_page(frappe.db,query,params,page,size)
    for row in rows:
        row.status=_state(row,now)
        row.invited,row.replied,row.meal_count=int(row.invited),int(row.replied),int(row.meal_count)
        row.vote_url=access.target(row.name)
        row.tracking_url=access.auth_path(row.name)
    return dict(pager,items=rows)


@frappe.whitelist(allow_guest=True, methods=["GET"])
def detail(name,compact=0,history_page=None,history_page_size=25,history_notice=None):
    access.no_store()
    user = access.check_management("kitchen")
    scope = linked_scope.require(user, name, "read")
    _check(type(compact) in (str,int) and str(compact) in ("0","1"),"Yêu cầu không hợp lệ.")
    office=access.capabilities(user)["office"]
    if history_page is not None or history_notice is not None:
        _require(office and scope["linked"] and history_page is not None)
        from food_order_app.conference import meal_history
        return meal_history.linked_read(name,history_page,history_page_size,history_notice)
    result = _detail(_conference(name),office,compact=True) if str(compact)=="1" else _detail(_conference(name),office)
    if scope["linked"]:
        if str(compact)=="1":result.pop("invited_user_ids",None)
        result.update(linked_event_meal=True, has_linked_notice_history=bool(office), can_manage=scope["edit"], can_service=scope["service"],
                      can_notify=False, can_adjust_closed=bool(scope["edit"] and result["can_adjust_closed"]))
    return result


@frappe.whitelist(allow_guest=True,methods=["GET"])
def invited_people(conference,page=1,page_size=25,search="",agency_id="",unit_id="",department_id="",position_id="",metadata_status="all",response="all",delivery="",meal_id=""):
    access.no_store()
    user=access.check_management("kitchen")
    scope=linked_scope.require(user,conference,"read")
    conf=_conference(conference)
    meals=_meals(conf)
    from food_order_app.vptutq_events import api as events
    page,size,_=events.checked(paging_rules.pagination,page,page_size)
    needle=events.checked(paging_rules.like_term,search)
    if response=="":response="all"
    _check(response in ("all","yes","no","pending","partial"),"Bộ lọc phản hồi không hợp lệ.")
    delivery=events.checked(paging_rules.text,delivery,maximum=100)
    _check(not meal_id or meal_id in {m["name"] for m in meals},"Bữa ăn không thuộc hội nghị.")
    filt=org.filters(agency_id,unit_id,department_id,position_id,metadata_status)
    catalog_scope,params=org.append_filters(filt,alias="ci",native=True)
    terms=["ci.conference=%s","(COALESCE(ci.guest_name,'') LIKE %s ESCAPE '!' OR COALESCE(u.real_name,'') LIKE %s ESCAPE '!' OR COALESCE(u.full_name,'') LIKE %s ESCAPE '!' OR COALESCE(ci.agency_name,'') LIKE %s ESCAPE '!' OR COALESCE(ci.unit_name,'') LIKE %s ESCAPE '!' OR COALESCE(ci.department_name,'') LIKE %s ESCAPE '!' OR COALESCE(ci.position,'') LIKE %s ESCAPE '!')"]
    args=[conf.name,*([needle]*7)]
    if delivery:terms.append("BINARY ci.delivery=BINARY %s");args.append(delivery)
    answer="CASE WHEN JSON_VALID(ci.answers) THEN JSON_UNQUOTE(JSON_EXTRACT(ci.answers,CONCAT('$.',JSON_QUOTE(cm.name)))) ELSE NULL END"
    children="FROM `tabConference Meal` cm WHERE cm.parent=ci.conference AND cm.parenttype='Meal Conference' AND cm.parentfield='meals'"
    yes=f"EXISTS (SELECT 1 {children} AND ({answer})='yes')"
    allno=f"(EXISTS (SELECT 1 {children}) AND NOT EXISTS (SELECT 1 {children} AND COALESCE(({answer}),'')<>'no'))"
    any_answer=f"EXISTS (SELECT 1 {children} AND COALESCE(({answer}),'')<>'')"
    if response!="all":terms.append(f"CASE WHEN {yes} THEN 'yes' WHEN {allno} THEN 'no' WHEN {any_answer} THEN 'partial' ELSE 'pending' END=%s");args.append(response)
    if meal_id:
        terms.append("EXISTS (SELECT 1 "+children+f" AND cm.name=%s AND ({answer})='yes')");args.append(meal_id)
    # Only the exact native invite fields already exposed by an authorized
    # conference detail; no contact/demographic/provider IDs or token fields.
    fields=", ".join("ci.`"+f+"`" for f in INVITE_FIELDS)
    query=f"SELECT {fields},u.real_name AS current_real,u.full_name AS current_zalo FROM `tabConference Invitation` ci LEFT JOIN `tabZalo User Map` u ON u.name=ci.zalo_user WHERE "+" AND ".join(terms)+catalog_scope+" ORDER BY ci.agency_name,ci.guest_name,ci.name"
    rows,pager=query_page(frappe.db,query,(*args,*params),page,size)
    items=[]
    office=access.capabilities(user)["office"]
    for row in rows:
        item=dict(row);item["answers"]=_data(item.get("answers"),{})
        current={"real_name":item.pop("current_real",None),"full_name":item.pop("current_zalo",None)}
        item.update(person_names.snapshot(item,current),**org.public_bits(item,native=True))
        if not office:item.pop("response_note",None)
        items.append(item)
    return dict(pager,items=items,has_previous=pager["page"]>1)


def _compact_roster(conf, office, meals):
    # No map/profile hydration or invitation payload in compact detail. Only
    # already-authorized exact IDs for the structural office picker.
    ids=[];states=set();send={"all":0,"new":0}
    def rows():
        after=""
        while True:
            records=frappe.db.sql("SELECT name,zalo_user,answers,delivery FROM `tabConference Invitation` WHERE conference=%s AND name>%s ORDER BY name LIMIT 250",(conf.name,after),as_dict=True)
            for row in records:
                if office:
                    if row.zalo_user:ids.append(row.zalo_user)
                    _check(len(ids)<=paging_rules.MAX_SELECTION,"Danh sách khách mời vượt giới hạn lựa chọn.")
                    if row.delivery:states.add(row.delivery)
                    send["all"]+=int(not notifications.already_dispatched(row.delivery))
                    send["new"]+=int(row.delivery=="Chưa gửi")
                yield {"answers":_data(row.answers,{})}
            if len(records)<250:return
            after=records[-1].name
    result={"roster_compact":True,"summary":_summary(meals,rows())}
    if office:result.update(invited_user_ids=ids,send_counts=send,delivery_states=sorted(states))
    return result


def _detail(conf, office, *, compact=False):
    meals = _meals(conf)
    invites = [] if compact else [dict(row, answers=_data(row.answers, {})) for row in _invites(conf)]
    # Roster is current, in an already-authorized conference. Resolve the
    # exact map only for the scoped rows; immutable closure remains recorded.
    maps={}
    closure=_data(conf.closure,{})
    frozen_rows=closure.get("invites",[]) if not compact and isinstance(closure,dict) else []
    if not isinstance(frozen_rows,list):frozen_rows=[]
    keys=tuple(dict.fromkeys(i.get("zalo_user") for i in [*invites,*frozen_rows] if isinstance(i,dict) and i.get("zalo_user")))
    # Avoid an N+1 query when a large conference roster is opened.
    for start in range(0,len(keys),250):
        rows=frappe.get_all(access.MAP,filters={"name":["in",keys[start:start+250]]},
                            fields=("name","real_name","full_name"),limit_page_length=250)
        maps.update({row.name:row for row in rows})
    for invite in invites:
        invite.update(person_names.snapshot(invite,maps.get(invite.get("zalo_user"))))
        invite.update(org.public_bits(invite,native=True))
    if isinstance(closure,dict):
        closure=dict(closure)
        if "closed_by" in closure:
            closure["closed_by"]=_actor_info(closure["closed_by"],closure.pop("_closed_by_name_source",None))["actor_name"]
        if "adjusted_by" in closure:
            closure["adjusted_by"]=_actor_info(closure["adjusted_by"],closure.pop("_adjusted_by_name_source",None))["actor_name"]
        if compact:closure.pop("invites",None)
        elif isinstance(closure.get("invites"),list):
            closure["invites"]=[dict(row,**person_names.snapshot(row,maps.get(row.get("zalo_user"))),**org.public_bits(row,native=True)) for row in closure["invites"]]
    events = frappe.get_all(EVENT, filters={"conference": conf.name},
                            fields=("name","conference","recipient_zalo_user","action", "actor", "creation", "details", "invitation"),
                            order_by="creation desc, name") if office else []
    from food_order_app.conference import meal_history
    active_index={e.name:e for e in events if e.action in meal_history.INTERNAL}
    roster=_compact_roster(conf,office,meals) if compact else {}
    result=dict(name=conf.name, **{field: conf.get(field) for field in CONFERENCE_FIELDS},
                organizer_label=org.node_label(conf.organizer),status=_state(conf), invites=invites, meals=meals, summary=roster.pop("summary") if compact else _summary(meals, invites),
                events=[_public_event(event,active_index) for event in events if event.action not in meal_history.INTERNAL],
                can_notify=bool(office and notifications.transport_mode()),
                closure=closure, service=_data(conf.service, {}),
                can_adjust_closed=bool(office and _can_adjust_closed(conf)),
                tracking_url=access.auth_path(conf.name))
    if compact:
        result.pop("invites");result.update(roster)
    return result


def _meal_date(value):
    try:
        parsed = date.fromisoformat(str(value))
    except ValueError:
        frappe.throw("Ngày bữa ăn không hợp lệ.")
    return parsed.isoformat()


@frappe.whitelist(allow_guest=True, methods=["POST"])
def save_conference(values, name=None):
    user = access.check_management("office", mutation=True)
    if name:
        linked_scope.require(user, name, "structural", mutation=True)
    return _save_conference(values, name)


def _save_conference(values, name=None, *, actor=None, guest_snapshots=None):
    values = frappe.parse_json(values)
    conf = _conference(name, True) if name else frappe.new_doc(CONFERENCE)
    if not name or values.get("organizer")!=conf.organizer:
        org.organizer(values.get("organizer"),lock=True)
    _check(not name or conf.status == DRAFT, "Chỉ chỉnh sửa nội dung hội nghị ở trạng thái bản nháp.")
    _check(not name or not any(row.answers for row in _invites(conf)),
           "Hội nghị đã có phản hồi và không thể thay đổi danh sách bữa.")
    for field in CONFERENCE_FIELDS:
        conf.set(field, values.get(field) or None)
    if frappe.flags.vptutq_presentation:
        conf.conference_code = None if name else "TN-" + uuid4().hex[:12]
    conf.conference_code = conf.conference_code or (
        frappe.db.get_value(CONFERENCE, name, "conference_code") if name else "HN-" + uuid4().hex[:12]
    )
    _check(conf.starts_on and conf.ends_on and conf.deadline, "Nhập thời gian và hạn xác nhận.")
    _check(get_datetime(conf.starts_on) <= get_datetime(conf.ends_on), "Thời gian kết thúc không hợp lệ.")
    _check(not conf.registration_starts_on or get_datetime(conf.registration_starts_on) < get_datetime(conf.deadline),
           "Thời điểm bắt đầu đăng ký phải trước hạn xác nhận.")
    meals = values.get("meals") or []
    _check(bool(meals), "Thêm ít nhất một bữa ăn.")
    meal_keys = set()
    conf.set("meals", [])
    for meal in meals:
        key = (_meal_date(meal.get("meal_date")), meal.get("meal_period"))
        _check(key[0] and key[1] in PERIODS and meal.get("venue") and key not in meal_keys,
               "Kiểm tra ngày, bữa ăn, địa điểm và các dòng trùng.")
        meal_keys.add(key)
        conf.append("meals", dict(meal_date=key[0], meal_period=key[1], venue=meal.get("venue")))
    conf.save(ignore_permissions=True)
    _event(conf, "Chỉnh sửa hội nghị" if name else "Tạo hội nghị",
           dict(meals=_meals(conf), title=conf.conference_name), actor=actor)
    if "zalo_users" in values:
        _add_guests(conf, values["zalo_users"], actor=actor, guest_snapshots=guest_snapshots)
    return conf.name


def _add_guests(conf, names, *, actor=None, guest_snapshots=None):
    _check(_state(conf) in INVITABLE, "Danh sách khách mời đã khóa.")
    _check(isinstance(names, list) and all(isinstance(name, str) for name in names),
           "Danh sách người dùng Zalo không hợp lệ.")
    added = 0
    existing = {row.zalo_user for row in _invites(conf) if row.zalo_user}
    for zalo_user in dict.fromkeys(names):
        if zalo_user in existing:
            continue
        user = access.profile(zalo_user)
        _check(access.eligible(user), "Người dùng Zalo chưa được kích hoạt hoặc xác minh quan tâm OA.")
        if frappe.flags.vptutq_presentation:
            from food_order_app.conference.demo import allowed_presentation_guest

            _require(allowed_presentation_guest(user))
        key = sha256(f"{conf.name}:zalo:{user.name}".encode()).hexdigest()
        if guest_snapshots is None:
            name_snapshot=person_names.snapshot_values(person_names.fields(user))
            overlay=frappe.db.get_value(org.PROFILE,{"zalo_user":user.name},("name","position","organization","unit","department",*org.REFS.values()),as_dict=True)
            metadata=org.current_profile_bits(user,overlay)
        else:
            snapshot = guest_snapshots.get(user.name)
            _check(snapshot, "Khách mời không thuộc danh sách sự kiện.")
            name_snapshot={"guest_name":snapshot.guest_name,"guest_name_source":person_names.get(snapshot,"guest_name_source")}
            metadata=org.public_bits(snapshot)
        refs={db:metadata["catalog"][k] or None for k,db in org.REFS.items()}
        invite = _insert(INVITE, conference=conf.name, zalo_user=user.name, invitation_key=key,
                **name_snapshot, position=metadata["position"], agency_name=metadata["organization"],
                unit_name=metadata["unit"],department_name=metadata["department"],**refs,
                delivery="Chưa gửi")
        _event(conf, "Thêm khách mời", dict(guest_name=invite.guest_name,_guest_name_source=person_names.get(invite,"guest_name_source")), invite.name, actor=actor)
        added += 1
    return added


@frappe.whitelist(allow_guest=True, methods=["GET"])
def zalo_users(search="",page=None,page_size=25,agency_id="",unit_id="",department_id="",position_id="",metadata_status="all",select_all=0,selected_ids=None):
    access.no_store()
    access.check_management("office")
    filt=org.filters(agency_id,unit_id,department_id,position_id,metadata_status)
    _check(type(select_all) in (str,int) and str(select_all) in ("0","1"),"Danh sách lựa chọn không hợp lệ.")
    selected=None
    if selected_ids is not None:
        _check(not search and page is None and str(select_all)=="0" and not org.filtered(filt),"Yêu cầu danh sách không hợp lệ.")
        try:
            selected=json.loads(selected_ids) if isinstance(selected_ids,str) and len(selected_ids)<=16000 else selected_ids
        except (ValueError,TypeError):selected=None
        _check(isinstance(selected,list) and len(selected)<=100 and all(isinstance(x,str) and 0<len(x)<=140 and x==x.strip() for x in selected) and len(set(selected))==len(selected),"Danh sách lựa chọn không hợp lệ.")
        if not selected:return {"items":[],"unavailable_ids":[]}
    if page is not None or str(select_all)=="1" or selected is not None:
        from food_order_app.vptutq_events import api as events, follower_membership as membership
        from food_order_app.conference.demo import demo_site, PRESENTATION_NAMES, PRESENTATION_GUESTS
        page,size,_=events.checked(paging_rules.pagination,page or 1,page_size)
        needle=events.checked(paging_rules.like_term,search)
        follower,params=membership.predicate()
        scope,values=org.append_filters(filt,alias="p",current=True)
        local_scope="";local_params=[]
        if frappe.flags.vptutq_presentation:
            ids=sorted(set(PRESENTATION_NAMES)|{row[0] for row in PRESENTATION_GUESTS})
            local_scope=" AND BINARY u.zalo_id IN ("+",".join(["%s"]*len(ids))+")";local_params.extend(ids)
        elif demo_site():
            ids=sorted(PRESENTATION_NAMES);marks=",".join(["%s"]*len(ids))
            local_scope=" AND (BINARY u.zalo_id IN ("+marks+") OR (BINARY u.zalo_id NOT LIKE %s AND BINARY u.zalo_id NOT LIKE %s AND BINARY u.zalo_id NOT LIKE %s))"
            local_params.extend([*ids,"demo-verified-KM%","demo-fail-KM%","vptutq-demo-datcom%"])
        source=f"""FROM `tabZalo User Map` u {events._DIRECTORY_JOIN} WHERE COALESCE(u.zalo_id,'')<>''
            AND (u.is_active=1 OR ({follower})) AND {events._DIRECTORY_FILTER}{scope}{local_scope}"""
        parameters=(*params,*([needle]*6),*values,*local_params)
        if selected is not None:
            marks=",".join(["%s"]*len(selected))
            rows=frappe.db.sql(f"SELECT {events._directory_columns(follower)} "+source+f" AND BINARY u.name IN ({marks})",(*params,*parameters,*selected),as_dict=True)
            by_id={}
            for row in rows:
                item=events._public_person(row);item.update(name=row.name,available=True,agency_name=item["organization"]);by_id[row.name]=item
            return {"items":[by_id[x] for x in selected if x in by_id],"unavailable_ids":[x for x in selected if x not in by_id]}
        if str(select_all)=="1":
            rows=frappe.db.sql("SELECT u.name "+source+" ORDER BY u.real_name,u.full_name,u.name LIMIT %s",(*parameters,paging_rules.MAX_SELECTION+1),as_dict=True)
            _check(len(rows)<=paging_rules.MAX_SELECTION,"Danh sách lựa chọn vượt giới hạn. Vui lòng thu hẹp bộ lọc.")
            return {"ids":[row.name for row in rows],"total_records":len(rows)}
        rows,pager=query_page(frappe.db,f"SELECT {events._directory_columns(follower)} "+source+" ORDER BY u.real_name,u.full_name,u.name",(*params,*parameters),page,size)
        items=[]
        for row in rows:
            item=events._public_person(row);item.update(name=row.name,available=True,agency_name=item["organization"]);items.append(item)
        return dict(pager,items=items,has_previous=pager["page"]>1)
    _check(not search and not org.filtered(filt),"Vui lòng chọn trang danh sách.")
    from food_order_app.conference.demo import allowed_presentation_guest, visible_guest

    from food_order_app.vptutq_events import follower_membership as membership
    if membership.secure():
        follower,params=membership.predicate()
        fields=", ".join("u."+name for name in access.PROFILE)
        users=frappe.db.sql(f'''SELECT {fields} FROM `tabZalo User Map` u
            WHERE u.is_active=1 OR ({follower}) ORDER BY u.real_name,u.full_name,u.name''',params,as_dict=True)
    else:
        users = frappe.get_all(access.MAP, fields=access.PROFILE, or_filters={"is_active": 1, "oa_follower": 1},
                               order_by="real_name, full_name, name")
    result=[]
    for user in users:
        if not access.eligible(user) or not visible_guest(user) or (frappe.flags.vptutq_presentation and not allowed_presentation_guest(user)):continue
        overlay=frappe.db.get_value(org.PROFILE,{"zalo_user":user.name},("name","position","organization","unit","department",*org.REFS.values()),as_dict=True)
        metadata=org.current_profile_bits(user,overlay)
        result.append(dict(name=user.name,full_name=access.name_of(user),**person_names.fields(user),**metadata,agency_name=metadata["organization"]))
    return result


@frappe.whitelist(allow_guest=True, methods=["POST"])
def add_guests(conference, guests):
    user = access.check_management("office", mutation=True)
    linked_scope.require(user, conference, "structural", mutation=True)
    return _add_guests(_conference(conference, True), frappe.parse_json(guests))


def _invitation(conf, name):
    _check(name and frappe.db.exists(INVITE, {"name": name, "conference": conf.name}),
           "Không tìm thấy khách mời trong hội nghị.")
    return frappe.get_doc(INVITE, name, for_update=True)


@frappe.whitelist(allow_guest=True, methods=["POST"])
def remove_guest(conference, invitation):
    user = access.check_management("office", mutation=True)
    linked_scope.require(user, conference, "structural", mutation=True)
    conf = _conference(conference, True)
    invite = _invitation(conf, invitation)
    _check(_state(conf) in INVITABLE and invite.delivery == "Chưa gửi" and not invite.answers,
           "Chỉ xóa được khách chưa gửi thông báo và chưa phản hồi.")
    additions = frappe.get_all(EVENT, filters={"conference": conf.name, "invitation": invite.name,
                                               "action": "Thêm khách mời"}, pluck="name")
    for event in additions:
        frappe.db.set_value(EVENT, event, "invitation", None, update_modified=False)
    _event(conf, "Xóa khỏi danh sách mời", dict(guest_name=invite.guest_name,_guest_name_source=person_names.get(invite,"guest_name_source")))
    frappe.delete_doc(INVITE, invite.name, ignore_permissions=True)


def _message(conf, recipient, link=""):
    def timestamp(value):
        return get_datetime(value).strftime("%H:%M, %d/%m/%Y")

    meals = "; ".join(f"{row['meal_period']} {get_datetime(row['meal_date']):%d/%m/%Y} tại {row['venue']}"
                      for row in _meals(conf))
    body = conf.message or ("Văn phòng Tỉnh uỷ tỉnh Tuyên Quang trân trọng đề nghị Ông/Bà "
                            "xác nhận tham gia cơm hội nghị theo đường dẫn bên dưới.")
    registration = f"Đăng ký cơm hội nghị: {link}\n\n" if link else ""
    return (f"VĂN PHÒNG TỈNH UỶ TỈNH TUYÊN QUANG\n\nKính gửi Ông/Bà {recipient},\n\n{body}\n\n"
            f"Hội nghị: {conf.conference_name}\nThời gian: {timestamp(conf.starts_on)} đến {timestamp(conf.ends_on)}\n"
            f"Địa điểm: {conf.venue}\nBữa ăn: {meals}\nHạn đăng ký: {timestamp(conf.deadline)}\n\n"
            f"{registration}Trân trọng!")


@frappe.whitelist(allow_guest=True, methods=["GET"])
def preview(conference, invitation):
    access.no_store()
    user = access.check_management("office")
    linked_scope.require(user, conference, "read")
    conf = _conference(conference)
    row = frappe.db.get_value(INVITE, {"name": invitation, "conference": conf.name},
                              ("guest_name","guest_name_source"), as_dict=True)
    _check(row, "Không tìm thấy khách mời trong hội nghị.")
    return _message(conf, person_names.snapshot(row)["display_name"])


@frappe.whitelist(allow_guest=True, methods=["POST"])
def send(conference, invitations=None, mode="all", expected_count=None):
    user = access.check_management("office", mutation=True)
    # Linked meals have their own explicit recipient/time notice plans.
    linked_scope.require(user, conference, "structural", mutation=True)
    transport = notifications.require_transport()
    conf = _conference(conference, True)
    _check(_state(conf) in (OPEN, SCHEDULED), "Hội nghị chưa mở đăng ký hoặc đã hết hạn.")
    _check(mode in ("all", "selected", "pending", "new"), "Phạm vi gửi không hợp lệ.")
    selected = frappe.parse_json(invitations) or []
    _check(isinstance(selected, list) and all(isinstance(item, str) for item in selected),
           "Danh sách người nhận không hợp lệ.")
    selected = set(selected)
    counts = notifications.delivery_counts()
    meals = {meal.name for meal in conf.meals}
    rows = _invites(conf)
    if mode == "selected":
        _check(selected and selected <= {row.name for row in rows}, "Kiểm tra lại khách mời đã chọn.")
    recipients = []
    for row in rows:
        if mode == "selected" and row.name not in selected:
            continue
        if mode == "pending" and meals <= _data(row.answers, {}).keys():
            continue
        if mode == "all" and notifications.already_dispatched(row.delivery):
            continue
        if mode == "new" and row.delivery != "Chưa gửi":
            continue
        recipients.append(row)
    _check(expected_count is None or str(expected_count) == str(len(recipients)),
           "Số người nhận đã thay đổi. Hãy tải lại danh sách trước khi gửi.")
    for row in recipients:
        invite = _invitation(conf, row.name)
        status = notifications.dispatch(
            conf, access.profile(invite.zalo_user), person_names.snapshot(invite)["display_name"],
            lambda link: _message(conf, person_names.snapshot(invite)["display_name"], link), invite.name, kind=mode, transport=transport,
        )
        invite.db_set("delivery", status)
        counts[status] += 1
    return counts


@frappe.whitelist(allow_guest=True, methods=["POST"])
def send_tracking(conference, expected_count=None):
    user = access.check_management("office", mutation=True)
    linked_scope.require(user, conference, "structural", mutation=True)
    transport = notifications.require_transport()
    conf = _conference(conference, True)
    counts = notifications.delivery_counts()
    recipients = notifications.manager_recipients()
    _check(expected_count is None or str(expected_count) == str(len(recipients)),
           "Số người nhận đã thay đổi. Hãy kiểm tra lại trước khi gửi.")
    for name in recipients:
        user = access.profile(name)
        recipient = access.name_of(user) if user else name
        status = notifications.dispatch(
            conf, user, recipient, lambda link: (
                f"Kính gửi Ông/Bà {recipient},\n\nTheo dõi đăng ký cơm hội nghị: "
                f"{conf.conference_name}\n{link}"
            ), kind="tracking", transport=transport,
        )
        counts[status] += 1
    return counts


@frappe.whitelist(allow_guest=True, methods=["GET"])
def tracking_count():
    access.no_store()
    access.check_management("office")
    return len(notifications.manager_recipients())


def _save_answers(conf, invite, answers, source, note="", *, replace_answers=False, oa_witness=None):
    valid = {meal.name for meal in conf.meals}
    _check(isinstance(answers, dict) and answers and answers.keys() <= valid
           and all(value in ("yes", "no") for value in answers.values()), "Chọn xác nhận cho ít nhất một bữa ăn.")
    if oa_witness is not None:
        _require(set(answers)=={oa_witness.get("child")} and not replace_answers)
    before = _data(invite.answers, {})
    if not replace_answers:
        answers = {**before, **answers}
    if before == answers and oa_witness is None:
        return False
    details=dict(before=before, after=answers,source=source,note=note,
                 guest_name=invite.guest_name,_guest_name_source=person_names.get(invite,"guest_name_source"),meals=_meals(conf))
    actual_actor=None
    responded=now_datetime()
    if oa_witness is not None:
        # The private verified OA worker supplies an exact, already locked
        # actual actor and one child witness; no public RPC accepts this arg.
        _require(getattr(frappe.local,"request",None) is None and source=="Zalo OA")
        _require(oa_witness["actor"].name==invite.zalo_user and oa_witness["child"] in valid and _state(conf)==OPEN)
        occurred=oa_witness["occurred"];fetched=oa_witness["fetched"]
        _require(occurred is not None and fetched is not None and occurred<=fetched<=responded and responded<get_datetime(conf.deadline))
        actual_actor=f"Zalo: {access.name_of(oa_witness['actor'])} ({oa_witness['actor'].name})"
        details.update(response_child=oa_witness["child"],provider_occurred_on=str(occurred),
                       fetched_on=str(fetched),processed_on=str(responded),oa_receipt_ref=oa_witness["receipt"])
        # Independent child response must never regress the overall witness
        # if a different child was updated later. The per-child audit retains
        # the genuine provider occurrence.
        responded=max(occurred,get_datetime(invite.responded_on)) if invite.responded_on else occurred
    if actual_actor is None:
        _event(conf,"Ghi nhận phản hồi",details,invite.name)
        responded=now_datetime()
    else:
        _event(conf,"Ghi nhận phản hồi",details,invite.name,actor=actual_actor)
    invite.update(dict(answers=frappe.as_json(answers), responded_on=responded,
                       response_source=source, response_note=note))
    invite.save(ignore_permissions=True)
    return True


def _own_invite(conf, user):
    return frappe.db.get_value(INVITE, {"conference": conf.name, "zalo_user": user.name}, "name")


@frappe.whitelist(allow_guest=True, methods=["GET"])
def vote(conference):
    access.no_store()
    user = access.principal()
    permissions = access.capabilities(user)
    _require(user or permissions["kitchen"])
    conf = _conference(conference)
    name = _own_invite(conf, user) if user else None
    scope = linked_scope.permissions(user, conference)
    if scope["linked"]:
        permissions = dict(office=permissions["office"] and scope["read"], kitchen=scope["read"])
        if conf.status == DRAFT and not scope["read"]:
            _require(False)
    _require(name or permissions["kitchen"])
    registration = frappe.db.get_value(INVITE, name, ("answers", "responded_on"), as_dict=True) if name else None
    status = _state(conf)
    return dict(name=conf.name, conference_name=conf.conference_name, starts_on=conf.starts_on,
                ends_on=conf.ends_on, description=conf.description, venue=conf.venue,
                organizer_name=frappe.db.get_value(AGENCY, conf.organizer, "agency_name") if conf.organizer else None,
                registration_starts_on=conf.registration_starts_on, deadline=conf.deadline,
                coordinator=conf.coordinator, contact=conf.contact,
                person=access.greeting_name_of(user) if user else _display_actor(frappe.session.user),
                position=user.official_name if user else None, agency_name=user.department if user else None,
                meals=_meals(conf), answers=_data(registration.answers, {}) if registration else {},
                responded_on=registration.responded_on if registration else None,
                history=_response_history(conf, name) if name else [], invited=bool(name),
                editable=bool(name) and status == OPEN, status=status, **permissions)


@frappe.whitelist(allow_guest=True, methods=["POST"])
def respond(conference, answers=None, selected_meals=None, decline=False):
    access.no_store()
    user = access.principal(lock=True)
    _require(user)
    require_vote_csrf()
    conf = _conference(conference, True)
    name = _own_invite(conf, user)
    _require(name)
    _check(_state(conf) == OPEN, "Phiên hiện không nhận đăng ký.")
    if selected_meals is not None:
        selected = frappe.parse_json(selected_meals)
        valid = {meal.name for meal in conf.meals}
        _check(isinstance(selected, list) and all(isinstance(meal, str) and meal in valid for meal in selected),
               "Danh sách bữa ăn không hợp lệ.")
        _check(selected or str(decline).lower() in ("true", "1"), "Hãy chọn bữa ăn hoặc xác nhận không tham gia.")
        answers = dict.fromkeys(selected, "yes") if selected else dict.fromkeys(valid, "no")
        return _save_answers(conf, _invitation(conf, name), answers, "Khách tự xác nhận", replace_answers=True)
    return _save_answers(conf, _invitation(conf, name), frappe.parse_json(answers), "Khách tự xác nhận")


@frappe.whitelist(allow_guest=True, methods=["POST"])
def record_response(conference, invitation, answers, source, note):
    user = access.check_management("office", mutation=True)
    linked_scope.require(user, conference, "edit", mutation=True)
    return _record_response(conference, invitation, answers, source, note)


def _can_adjust_closed(conf):
    """Only correct a sealed list before any kitchen service has started."""
    if conf.status != CLOSED:
        return False
    snapshot = _data(conf.get("closure"), {})
    return (
        bool(snapshot.get("summary")) and "invites" in snapshot
        and all(item.get("status") == "Chờ phục vụ"
                for item in _data(conf.get("service"), {}).values())
    )


def _is_due(conf, now):
    # Include explicitly stored historic EXPIRED rows as well as computed expiry.
    return conf.status in (OPEN, EXPIRED) and bool(conf.deadline) and get_datetime(conf.deadline) <= now


def _snapshot(conf):
    # Use a locking read after acquiring the enclosing conference lock, not a
    # stale repeatable-read snapshot from before a competing accepted response.
    invites = [dict(row, answers=_data(row.answers, {})) for row in _invites(conf, lock=True)]
    return dict(summary=_summary(_meals(conf), invites), invites=invites)


def _finalize_locked(conf, status, *, automatic=False, accept_pending=False, zalo_user=None, note=""):
    """Create the one authoritative closure; caller holds conference row lock."""
    snapshot = _snapshot(conf)
    _check(automatic or str(accept_pending).lower() in ("true", "1")
           or not snapshot["summary"]["totals"]["incomplete"],
           "Vẫn còn khách chưa phản hồi đủ. Xác nhận để tiếp tục chốt.")
    actor = AUTO_ACTOR if automatic else access.actor()
    conf.status = CLOSED
    conf.closed_by = None if automatic or zalo_user else frappe.session.user
    conf.closed_by_zalo = zalo_user.name if zalo_user and not automatic else None
    conf.closed_on = now_datetime()
    note = "Tự động chốt khi hết hạn đăng ký." if automatic else note
    snapshot.update(closed_by=actor, closed_on=conf.closed_on, deadline=conf.deadline, revision=1)
    witness=_actor_witness(actor)
    if witness:snapshot["_closed_by_name_source"]=witness
    if automatic:
        snapshot["note"] = note
    conf.closure = frappe.as_json(snapshot)
    conf.service = None
    conf.save(ignore_permissions=True)
    _event(conf, "Lưu danh sách chốt", snapshot, actor=actor)
    _event(conf, "Đổi trạng thái", dict(before=status, after=CLOSED, note=note, deadline=conf.deadline), actor=actor)
    return CLOSED


def _close_if_due_locked(conf):
    if not _is_due(conf, now_datetime()):
        return False
    _finalize_locked(conf, EXPIRED, automatic=True)
    return True


def _record_response(conference, invitation, answers, source, note):
    conf = _conference(conference, True)
    _check(_state(conf) in (OPEN, EXPIRED, CLOSED), "Hội nghị chưa mở hoặc danh sách đã khóa.")
    _check(source in ("Điện thoại", "Văn bản", "Trực tiếp", "Khác") and str(note or "").strip(),
           "Chọn nguồn xác nhận và nhập ghi chú.")
    # Where a manager arrives before the minute worker, seal the due snapshot
    # first. It must retain its original pre-correction guest replies and counts.
    _close_if_due_locked(conf)
    closed = conf.status == CLOSED
    if closed:
        _check(_can_adjust_closed(conf), "Không thể điều chỉnh danh sách đã chốt khi bếp đã bắt đầu phục vụ.")
    else:
        _check(_state(conf) == OPEN, "Hội nghị chưa mở hoặc danh sách đã khóa.")
    invite = _invitation(conf, invitation)
    if not _save_answers(conf, invite, frappe.parse_json(answers), source, note.strip()):
        return
    if closed:
        previous = _data(conf.closure, {})
        latest = dict(previous, **_snapshot(conf))
        revision = int(previous.get("revision") or 1) + 1
        actor=access.actor()
        latest.update(revision=revision, adjusted_by=actor, adjusted_on=now_datetime())
        witness=_actor_witness(actor)
        if witness:latest["_adjusted_by_name_source"]=witness
        conf.closure = frappe.as_json(latest)
        conf.save(ignore_permissions=True)
        _event(conf, "Điều chỉnh danh sách đã chốt", dict(
            guest_name=invite.guest_name,_guest_name_source=person_names.get(invite,"guest_name_source"), source=source, note=note.strip(),
            before=previous["summary"], after=latest["summary"], revision=revision,
            snapshot=latest), invite.name)


@frappe.whitelist(allow_guest=True, methods=["POST"])
def transition(conference, action, note="", accept_pending=False, deadline=None):
    user = access.check_management("office", mutation=True)
    scope = linked_scope.require(user, conference, "edit", mutation=True)
    if scope["linked"]:
        _check(action != "reopen", "Bữa cơm liên kết đã chốt không mở lại cho khách mời.")
    return _transition(conference, action, note, accept_pending, deadline, zalo_user=user)


def _transition(conference, action, note="", accept_pending=False, deadline=None, *, zalo_user, actor=None):
    conf = _conference(conference, True)
    status = _state(conf)
    if action == "open":
        _check(status == DRAFT and get_datetime(conf.deadline) > now_datetime(),
               "Chỉ mở lấy ý kiến cho bản nháp còn hạn xác nhận.")
        conf.status = OPEN
    elif action == "close":
        # If deadline already passed, the system owns the closure, regardless of
        # whether a scheduler tick or an authorized manager is first to the row.
        if _close_if_due_locked(conf):
            return CLOSED
        _check(status in (SCHEDULED, OPEN), "Hội nghị chưa ở trạng thái có thể chốt.")
        return _finalize_locked(conf, status, accept_pending=accept_pending, zalo_user=zalo_user, note=note)
    elif action == "reopen":
        _check(status == CLOSED and str(note or "").strip(), "Nhập lý do mở lại hội nghị đã chốt.")
        _check(not any(item.get("status") != "Chờ phục vụ"
                       for item in _data(conf.service, {}).values()), "Bếp đã bắt đầu phục vụ.")
        if deadline:
            new_deadline = get_datetime(deadline)
            _check(new_deadline > now_datetime(), "Hạn xác nhận mới phải ở trong tương lai.")
            conf.deadline = new_deadline
        _check(get_datetime(conf.deadline) > now_datetime(), "Nhập hạn xác nhận mới để mở lại hội nghị.")
        conf.status = OPEN
    elif action == "complete":
        _check(status == CLOSED and all(_data(conf.service, {}).get(row.name, {}).get("status")
                                       == "Đã phục vụ" for row in conf.meals),
               "Cập nhật tất cả bữa ăn đã phục vụ trước khi hoàn thành.")
        conf.status = DONE
    elif action == "cancel":
        _check(status in INVITABLE, "Hội nghị đã hết hạn hoặc đã khóa, không thể hủy.")
        _check(str(note or "").strip(), "Nhập lý do hủy hội nghị.")
        conf.status = CANCELLED
    else:
        frappe.throw("Thao tác không hợp lệ.")
    conf.save(ignore_permissions=True)
    _event(conf, "Đổi trạng thái", dict(before=status, after=conf.status, note=note, deadline=conf.deadline), actor=actor)
    return _state(conf)


SERVICE_STATES = ("Chờ phục vụ", "Đang chuẩn bị", "Đã phục vụ")
STATE_LABELS = {OPEN: "Đang mở đăng ký", EXPIRED: "Đã hết hạn đăng ký", CANCELLED: "Đã hủy"}


@frappe.whitelist(allow_guest=True, methods=["GET"])
def service_plan(start=None, end=None, conference=None, period=None, venue=None, status=None, forecast=False):
    access.no_store()
    user = access.check_management("kitchen")
    if conference:
        linked_scope.require(user, conference, "read")
    rows = []
    forecast = str(forecast).lower() in ("true", "1")
    filters = {"status": ["in", (CLOSED, DONE, OPEN) if forecast else (CLOSED, DONE)]}
    if conference:
        filters["name"] = conference
    from food_order_app.conference.demo import visible_in_presentation

    candidates = frappe.get_all(CONFERENCE, filters=filters,
                               fields=["name", "conference_name", "coordinator", "closure", "service", "status",
                                       "deadline", "registration_starts_on", "conference_code", "notes"])
    visible = linked_scope.visible_conferences(user, [row.name for row in candidates])
    for conf in candidates:
        if conf.name not in visible or (not conference and not visible_in_presentation(conf)):
            continue
        scope = linked_scope.permissions(user, conf.name)
        predicted = conf.status == OPEN
        service = _data(conf.service, {})
        if predicted:
            doc = _conference(conf.name)
            invites = [dict(row, answers=_data(row.answers, {})) for row in _invites(doc)]
            meals = _summary(_meals(doc), invites)["meals"]
        else:
            meals = _data(conf.closure, {}).get("summary", {}).get("meals", [])
        for meal in meals:
            day = str(meal["meal_date"])
            state = "Dự kiến" if predicted else service.get(meal["name"], {}).get("status", SERVICE_STATES[0])
            if ((start and day < start) or (end and day > end)
                    or (period and meal["meal_period"] != period) or (venue and meal["venue"] != venue)
                    or (status and state != status)):
                continue
            rows.append(dict(meal, meal_date=day, conference=conf.name, conference_name=conf.conference_name,
                             coordinator=conf.coordinator, conference_status=_state(conf), status=state,
                             forecast=predicted,
                             note=service.get(meal["name"], {}).get("note", "")))
            if scope["linked"]:
                rows[-1]["can_update_service"] = scope["service"]
    return sorted(rows, key=lambda row: (row["meal_date"], PERIODS.index(row["meal_period"])))


@frappe.whitelist(allow_guest=True, methods=["POST"])
def update_service(conference, meal, status, note=""):
    user = access.check_management("kitchen", mutation=True)
    linked_scope.require(user, conference, "service", mutation=True)
    return _update_service(conference, meal, status, note)


def _update_service(conference, meal, status, note=""):
    conf = _conference(conference, True)
    _check(conf.status == CLOSED and meal in {row.name for row in conf.meals} and status in SERVICE_STATES,
           "Không thể cập nhật bữa ăn này.")
    values = _data(conf.service, {})
    before = values.get(meal, {})
    _check(SERVICE_STATES.index(status) >= SERVICE_STATES.index(before.get("status", SERVICE_STATES[0])),
           "Trạng thái phục vụ chỉ được chuyển tiến.")
    values[meal] = dict(status=status, note=note)
    if values[meal] == before:
        return
    conf.db_set("service", frappe.as_json(values))
    _event(conf, "Cập nhật phục vụ", dict(meal=_meal(next(row for row in conf.meals if row.name == meal)),
                                         before=before, after=values[meal]))


@frappe.whitelist(allow_guest=True, methods=["GET"])
def daily_totals(start=None, end=None, kind=None, conference=None, period=None, venue=None, breakdown=False):
    access.no_store()
    access.check_management("kitchen")
    totals = {}
    breakdown = str(breakdown).lower() in ("true", "1")
    if kind != "daily":
        for row in service_plan(start, end, conference, period, venue):
            key = (str(row["meal_date"]), row["meal_period"] if breakdown else "")
            bucket = totals.setdefault(key, dict(daily=0, conference=0, conferences={}))
            bucket["conference"] += row["quantity"]
            bucket["conferences"][row["conference"]] = row["conference_name"]
    if kind != "conference" and not (conference or period or venue):
        # Apply the date range in SQL and return one count per service day,
        # not every Lunch Session and active order in the entire site.
        where = ["ord.is_active = 1", "ses.date IS NOT NULL"]
        params = []
        if start:
            where.append("ses.date >= %s")
            params.append(start)
        if end:
            where.append("ses.date <= %s")
            params.append(end)
        if frappe.flags.vptutq_presentation:
            from food_order_app.demo_fixtures import SESSION_NAMES

            names = sorted(set(SESSION_NAMES.values()))
            if names:
                placeholders = ", ".join(["%s"] * len(names))
                where.append(f"ses.session_name IN ({placeholders})")
                params.extend(names)
            else:
                where.append("1 = 0")
        rows = frappe.db.sql(
            f"""
            SELECT ses.date AS meal_date, COUNT(*) AS servings
            FROM `tabLunch Session` ses
            JOIN `tabLunch Order` ord ON ord.session = ses.name
            WHERE {" AND ".join(where)}
            GROUP BY ses.date
            """,
            tuple(params), as_dict=True,
        )
        for row in rows:
            key = (str(row.meal_date), "Cơm hằng ngày" if breakdown else "")
            totals.setdefault(key, dict(daily=0, conference=0, conferences={}))["daily"] += row.servings
    return [dict(date=day, period=meal, **values, total=values["daily"] + values["conference"])
            for (day, meal), values in sorted(totals.items(), key=lambda item: (
                item[0][0], PERIODS.index(item[0][1]) if item[0][1] in PERIODS else -1))]
