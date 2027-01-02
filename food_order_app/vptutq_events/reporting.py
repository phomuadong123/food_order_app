"""Read-only Phase 2 reports, exports and personal history.

Every public request resolves the existing signed Dashboard identity, never
an actor supplied by a URL. Event report grain is one invitation; meal grain
is one native Conference Meal child. Combined rows carry event counts without
multiplying headline event totals. No attendance or actual quantity is inferred.
"""
from io import BytesIO
from datetime import datetime
from re import fullmatch

import frappe
from frappe.utils import now_datetime

from . import api as a
from . import identity
from . import report_access as r
from food_order_app.pagination import page_window
from food_order_app import person_names, organization_catalog as org

MAX_EXPORT_ROWS = 20000
MAX_MEAL_ROWS = 2000
MAX_MEAL_INVITES = 50000
MAX_EXPORT_ROSTER_ROWS = 50000
CHUNK = 200
GROUP_BASIS = "current_membership"
GROUP_LABEL = "Theo thành viên hiện tại của nhóm; lịch sử khách mời được giữ nguyên."
DATE_BASIS = {"event": "Ngày bắt đầu sự kiện", "meal": "Ngày bữa ăn",
              "combined": "Ngày bữa ăn; nếu sự kiện không có bữa, ngày bắt đầu sự kiện"}
MEASUREMENT_NOTE = "Phản hồi và đăng ký không phải là điểm danh hoặc số suất đã phục vụ thực tế."

_EVENT_SOURCE = """
    FROM `tabVPTUTQ Event` e
    INNER JOIN `tabVPTUTQ Event Guest` eg ON eg.event=e.name
    LEFT JOIN `tabZalo User Map` u ON u.name=e.creator_zalo
    LEFT JOIN `tabZalo User Map` guest_current ON guest_current.name=eg.zalo_user AND COALESCE(eg.is_current,1)=1
"""
_EVENT_COLUMNS = f"""
    e.name AS event_id,e.event_code,e.title,e.event_type,e.organizer,e.starts_on,e.ends_on,
    {person_names.sql_display('u')} AS creator_name,{person_names.sql_source('u')} AS creator_name_source,
    eg.name AS invitation_id,eg.guest_name,eg.guest_name_source,eg.position,eg.organization,eg.unit,eg.department,eg.agency_ref,eg.unit_ref,eg.department_ref,eg.job_title_ref,
     guest_current.real_name AS map_real_name,guest_current.full_name AS map_zalo_name,
    eg.response_state,eg.substitute_name,eg.substitute_organization,eg.responded_on
"""
_MEAL_SOURCE = """
    FROM `tabMeal Conference` c
    INNER JOIN `tabConference Meal` m
        ON m.parent=c.name AND m.parenttype='Meal Conference' AND m.parentfield='meals'
    LEFT JOIN `tabVPTUTQ Event Meal` l ON l.conference=c.name
    LEFT JOIN `tabVPTUTQ Event` e ON e.name=l.event
    LEFT JOIN `tabZalo User Map` u ON u.name=e.creator_zalo
"""
_COMBINED_SOURCE = """
    FROM `tabVPTUTQ Event` e
    LEFT JOIN `tabVPTUTQ Event Meal` l ON l.event=e.name
    LEFT JOIN `tabMeal Conference` c ON c.name=l.conference
    LEFT JOIN `tabConference Meal` m
        ON m.parent=c.name AND m.parenttype='Meal Conference' AND m.parentfield='meals'
    LEFT JOIN `tabZalo User Map` u ON u.name=e.creator_zalo
"""
_MEAL_META_COLUMNS = f"""
    e.name AS event_id,e.event_code,e.title,e.starts_on,e.ends_on,
    CASE WHEN e.name IS NULL THEN NULL ELSE
        {person_names.sql_display('u')} END AS creator_name,
     CASE WHEN e.name IS NULL THEN 'unknown' ELSE {person_names.sql_source('u')} END AS creator_name_source,
    c.name AS conference_id,c.conference_code,c.conference_name,c.status AS conference_status,c.deadline,c.registration_starts_on,
    m.name AS meal_id,m.meal_date,m.meal_period,m.venue,
    l.venue_category,l.meal_starts_on,l.meal_ends_on
"""
_MEAL_SORT = "ORDER BY m.meal_date DESC, m.meal_period, c.name, m.name"
_EVENT_SORT = "ORDER BY e.starts_on DESC,e.name DESC,eg.guest_name,eg.name"
_COMBINED_SORT = "ORDER BY e.starts_on DESC,e.name DESC,m.meal_date DESC,m.meal_period,c.name,m.name"


def _text(value):
    return str(value) if value is not None else ""


def _stamp(value):
    return str(value) if value is not None and value != "" else None


def _filter(user, **kwargs):
    filters = a.checked(r.filters, **kwargs)
    if not r.allowed(identity.role(user), filters):
        identity.deny()
    if filters["group_id"]:
        group = frappe.db.get_value(a.GROUP, filters["group_id"],
                        ["creator_zalo", "visibility", "archived"], as_dict=True)
        if not group or not r.d.can_read_group(user.name, group.creator_zalo, group.visibility, group.archived):
            identity.deny()
    return filters


def _summary(**kwargs):
    fields = ("event_count", "event_invited_count", "event_pending_count", "event_attend_count",
              "event_absent_count", "event_substitute_count", "meal_count", "meal_invited_count",
              "meal_registered_count", "meal_closed_count", "served_count", "meal_kitchen_count",
              "meal_external_count", "meal_unknown_venue_count")
    return dict.fromkeys(fields, None) | kwargs


def _event_public(row):
    if row["response_state"] not in r.RESPONSE_LABELS:
        a.fail("Dữ liệu phản hồi cần được đối soát.")
    substitute = row["response_state"] == "Substitute"
    return {"event_id": row["event_id"], "event_code": _text(row["event_code"]),
            "title": _text(row["title"]), "event_type": _text(row["event_type"]),
            "organizer": _text(row["organizer"]), "creator_name": _text(row["creator_name"]),"creator_name_source":row.get("creator_name_source") or "unknown",
            "starts_on": _stamp(row["starts_on"]), "ends_on": _stamp(row["ends_on"]),
            "invitation_id": row["invitation_id"], "guest_name": _text(row["guest_name"]),**person_names.snapshot(row,{"real_name":row.get("map_real_name"),"full_name":row.get("map_zalo_name")}),
            **org.public_bits(row), "response_state": row["response_state"],
            "substitute_name": _text(row["substitute_name"]) if substitute else "",
            "substitute_organization": _text(row["substitute_organization"]) if substitute else "",
            "responded_on": _stamp(row["responded_on"]), "actual_attendance": None}


def _event_where(filters, actor):
    conditions, params = r.event_conditions(filters, actor)
    more, values = r.invitation_conditions(filters, actor)
    conditions.extend(more)
    params.extend(values)
    extra,extra_params=org.conditions(filters,alias="eg");conditions.extend(extra);params.extend(extra_params)
    if filters["search"]:
        needle = r.d.like_term(filters["search"])
        conditions.append("(e.title LIKE %s ESCAPE '!' OR e.event_code LIKE %s ESCAPE '!' OR "
                          "e.organizer LIKE %s ESCAPE '!' OR eg.guest_name LIKE %s ESCAPE '!' OR "
                          "EXISTS(SELECT 1 FROM `tabZalo User Map` guest_map WHERE guest_map.name=eg.zalo_user "
                          "AND (guest_map.real_name LIKE %s ESCAPE '!' OR guest_map.full_name LIKE %s ESCAPE '!')))")
        params.extend([needle] * 6)
    return r.where_sql(conditions), tuple(params)


# The currently authorized invitation and a formerly visible withdrawn one are
# deliberately separate. A successfully sent *guest* notice, a recorded actual
# response, or same-event native meal registration evidence can retain prior
# read-only history. Planned/selected sends alone never imply exposure.
_HISTORY_VISIBLE = """(
    COALESCE(eg.is_current,1)=1 OR
    (COALESCE(eg.is_current,1)=0 AND (
        COALESCE(eg.guest_visible,0)=1 OR
        (eg.responded_on IS NOT NULL AND eg.response_state IN ('Attend','Absent','Substitute'))
        OR EXISTS (SELECT 1 FROM `tabVPTUTQ Event Notice` n
            WHERE n.event=eg.event AND n.invitation=eg.name AND n.recipient_zalo=eg.zalo_user
                AND n.kind='Guest' AND n.state='Sent' AND n.completed_on IS NOT NULL)
        OR EXISTS (SELECT 1 FROM `tabVPTUTQ Event Meal` l
            INNER JOIN `tabMeal Conference` c ON c.name=l.conference
            INNER JOIN `tabConference Invitation` ci ON ci.conference=c.name AND ci.zalo_user=eg.zalo_user
            WHERE l.event=eg.event AND c.status<>'Bản nháp' AND ci.responded_on IS NOT NULL
            AND CASE WHEN JSON_VALID(ci.answers) THEN UPPER(JSON_TYPE(ci.answers))='OBJECT'
                AND JSON_LENGTH(ci.answers)>0 ELSE 0 END)
    )))"""
# The native field is DATETIME(6); the frozen snapshot is a Python str(),
# which omits a zero fractional part. Harmonize *both* types before SQL
# sorting/filtering so equal instants use the declared stable name tie-break.
# A missing/malformed frozen start remains NULL, never the current event date.
_HISTORY_SNAPSHOT_START = "JSON_UNQUOTE(JSON_EXTRACT(eg.withdrawn_snapshot,'$.metadata.starts_on'))"
_HISTORY_START_PATTERN = (r"^[0-9]{4}-(0[1-9]|1[0-2])-(0[1-9]|[12][0-9]|3[01])[ T]"
                          r"([01][0-9]|2[0-3]):[0-5][0-9]:[0-5][0-9]([.][0-9]{1,6})?$")
# MariaDB can project an impossible CAST as NULL yet compare it as a date
# inside WHERE/derived COUNT. Validate Gregorian day-of-month *before* CAST.
_HISTORY_START = f"""CASE WHEN COALESCE(eg.is_current,1)=1 THEN CAST(e.starts_on AS DATETIME(6))
 WHEN JSON_VALID(eg.withdrawn_snapshot) THEN CASE WHEN {_HISTORY_SNAPSHOT_START} REGEXP '{_HISTORY_START_PATTERN}' THEN CASE
 WHEN SUBSTRING({_HISTORY_SNAPSHOT_START},1,4)<>'0000' AND CAST(SUBSTRING({_HISTORY_SNAPSHOT_START},9,2) AS UNSIGNED)<=DAY(LAST_DAY(CONCAT(SUBSTRING({_HISTORY_SNAPSHOT_START},1,7),'-01')))
 THEN CAST(REPLACE({_HISTORY_SNAPSHOT_START},'T',' ') AS DATETIME(6)) ELSE NULL END ELSE NULL END ELSE NULL END"""


def _snapshot_datetime(value):
    # Preserve the exact original valid representation; suppress malformed
    # historical display dates rather than exposing impossible/live dates.
    if not isinstance(value,str) or fullmatch(_HISTORY_START_PATTERN,value) is None:
        return None
    try:
        datetime.fromisoformat(value)
    except ValueError:
        return None
    return value

def _history_event_public(row):
    if int(row.get("is_current") if row.get("is_current") is not None else 1) == 1:
        return _event_public(row) | {"withdrawn":False,"can_open":True,"history_state":None,
                "withdrawn_on":None,"response_deadline":_stamp(row.get("response_deadline"))}
    saved = r.mapping(row.get("withdrawn_snapshot"))
    metadata = saved.get("metadata") if saved else None
    metadata = metadata if isinstance(metadata, dict) else {}
    # This row is a frozen invitation history, not authority to read the live
    # edited event. Missing/malformed old snapshot metadata stays unavailable
    # rather than leaking its new title, dates, organizer or creator details.
    historical = dict(row)
    for key in ("title","event_type","organizer"):
        historical[key] = metadata.get(key) if isinstance(metadata.get(key), str) else None
    for key in ("starts_on","ends_on"):
        historical[key] = _snapshot_datetime(metadata.get(key))
    historical["event_code"] = saved.get("event_code") if saved and isinstance(saved.get("event_code"),str) else ""
    historical["creator_name"] = ""
    historical["creator_name_source"]="unknown"
    historical["guest_name_source"]=None
    # Withdrawn history cannot read current identity metadata after removal.
    historical["map_real_name"]=historical["map_zalo_name"]=None
    if saved:
        for key in ("guest_name","guest_name_source","response_state","substitute_name","substitute_organization","responded_on"):
            if isinstance(saved.get(key),str):
                historical[key] = saved[key]
    result = _event_public(historical)
    result.update(withdrawn=True,can_open=False,history_state="Lời mời đã rút",
                  withdrawn_on=_stamp(row.get("withdrawn_on")),
                  response_deadline=_stamp(saved.get("response_deadline")) if saved and isinstance(saved.get("response_deadline"),str) else None)
    return result


def _personal_event_history(filters, actor, page, size, offset):
    conditions = ["eg.zalo_user=%s", _HISTORY_VISIBLE]
    params = [actor]
    # The historic filter/sort uses the original invitation's actual event
    # start, not a later edited event date. No fallback date is fabricated.
    if filters["start"]:
        conditions.append("(" + _HISTORY_START + ") >= %s")
        params.append(filters["start"].isoformat())
    if filters["end"]:
        from datetime import timedelta
        conditions.append("(" + _HISTORY_START + ") < %s")
        params.append((filters["end"] + timedelta(days=1)).isoformat())
    rows,pager = a.sql_page(f"""SELECT {_EVENT_COLUMNS},e.response_deadline,
        eg.is_current,eg.withdrawn_on,eg.withdrawn_snapshot
        {_EVENT_SOURCE} WHERE {r.where_sql(conditions)}
        ORDER BY ({_HISTORY_START}) DESC,e.name DESC,eg.guest_name,eg.name""",
        params,page,size)
    return dict(pager,items=[_history_event_public(row) for row in rows])


def _event_report(filters, actor, page, size, offset, *, export=False, own_history=False):
    if own_history:
        return _personal_event_history(filters, actor, page, size, offset)
    where, params = _event_where(filters, actor)
    # State aggregation sees the same invitation-level filters as the row read.
    groups = frappe.db.sql(f"""SELECT eg.response_state,COUNT(*) AS quantity
        {_EVENT_SOURCE} WHERE {where} GROUP BY eg.response_state""", params, as_dict=True)
    counts = a.checked(r.event_counts, [(row["response_state"], int(row["quantity"])) for row in groups])
    total = counts["event_invited_count"]
    event_count = frappe.db.sql(f"SELECT COUNT(DISTINCT e.name) {_EVENT_SOURCE} WHERE {where}", params)[0][0]
    if export and total > MAX_EXPORT_ROWS:
        a.fail("Báo cáo vượt giới hạn xuất tệp. Vui lòng thu hẹp bộ lọc.")
    if not export:
        page=page_window(total,page,size)["page"]
        offset=(page-1)*size
    limit = total + 1 if export else size
    rows = frappe.db.sql(f"SELECT {_EVENT_COLUMNS} {_EVENT_SOURCE} WHERE {where} "
                         f"{_EVENT_SORT} LIMIT %s OFFSET %s",
                         (*params, limit, 0 if export else offset), as_dict=True)
    result = [_event_public(row) for row in rows]
    if export and len(result) != total:
        a.fail("Dữ liệu báo cáo đã thay đổi. Vui lòng tải lại.")
    return result, total, _summary(event_count=int(event_count), **counts)


def _meal_where(filters, actor, role, *, personal=False):
    conditions, params = r.event_conditions(filters, actor, dates=False)
    combined = filters["kind"] == "combined"
    if combined:
        meal_dates, md = r.day_conditions(filters, "m.meal_date")
        event_dates, ed = r.day_conditions(filters, "e.starts_on", datetime_column=True)
        # Unlinked events are kept as event-only rows, and native meal rows use
        # the actual meal date rather than the invitation/event/operator date.
        conditions.append("((m.name IS NOT NULL AND " + r.where_sql(meal_dates) + ") OR "
                          "(l.name IS NULL AND " + r.where_sql(event_dates) + "))")
        params.extend((*md, *ed))
    else:
        more, values = r.day_conditions(filters, "m.meal_date")
        conditions.extend(more)
        params.extend(values)
    if filters["search"]:
        needle = r.d.like_term(filters["search"])
        conditions.append("(e.title LIKE %s ESCAPE '!' OR e.event_code LIKE %s ESCAPE '!' OR "
                          "c.conference_name LIKE %s ESCAPE '!' OR m.venue LIKE %s ESCAPE '!')")
        params.extend([needle] * 4)
    if personal:
        conditions.append("""EXISTS (SELECT 1 FROM `tabConference Invitation` mine
                        WHERE mine.conference=c.name AND mine.zalo_user=%s)""")
        params.append(actor)
        # A linked draft's invitation is staged, not published. Match the
        # dashboard/event-meal/vote boundary without changing legacy unlinked
        # conference history or published/closed/cancelled linked invitations.
        conditions.append("(l.name IS NULL OR c.status<>%s)")
        params.append("Bản nháp")
    elif role == r.KITCHEN:
        conditions.append("""EXISTS (SELECT 1 FROM `tabVPTUTQ Meal Assignment` assignment
                        WHERE assignment.event_meal=l.name AND assignment.zalo_user=%s
                        AND assignment.enabled=1)""")
        params.append(actor)
    if r.roster_filtered(filters):
        e_terms,e_params=org.conditions(filters,alias="eg")
        ci_terms,ci_params=org.conditions(filters,alias="ci",native=True)
        if r.legacy_roster_filtered(filters):
            more,values=r.invitation_conditions(filters,actor)
            # All selected roster dimensions belong to the SAME invitation;
            # event-only rows use event snapshots, meals use native invite snapshots.
            conditions.append("EXISTS (SELECT 1 FROM `tabVPTUTQ Event Guest` eg WHERE eg.event=e.name AND "+r.where_sql(more)+
                " AND ((m.name IS NULL AND "+r.where_sql(e_terms)+") OR (m.name IS NOT NULL AND EXISTS (SELECT 1 FROM `tabConference Invitation` ci WHERE ci.conference=c.name AND ci.zalo_user=eg.zalo_user AND "+r.where_sql(ci_terms)+"))))")
            params.extend((*values,*e_params,*ci_params))
        else:
            meal_term="EXISTS (SELECT 1 FROM `tabConference Invitation` ci WHERE ci.conference=c.name AND "+r.where_sql(ci_terms)+")"
            if combined:
                conditions.append("((m.name IS NOT NULL AND "+meal_term+") OR (l.name IS NULL AND EXISTS (SELECT 1 FROM `tabVPTUTQ Event Guest` eg WHERE eg.event=e.name AND COALESCE(eg.is_current,1)=1 AND "+r.where_sql(e_terms)+")))")
                params.extend((*ci_params,*e_params))
            else:
                conditions.append(meal_term);params.extend(ci_params)
    return r.where_sql(conditions), tuple(params)


def _chunks(values):
    for start in range(0, len(values), CHUNK):
        chunk = values[start:start + CHUNK]
        yield chunk, ", ".join(["%s"] * len(chunk))


def _invites(conferences, filters, actor, *, role, include_people=False, official=False):
    if official and (not include_people or role != "Admin"):
        identity.deny()
    by_conference = {name: [] for name in conferences}
    total = 0
    for chunk, marks in _chunks(conferences):
        condition, params = "", []
        if r.legacy_roster_filtered(filters):
            more, values = r.invitation_conditions(filters, actor)
            condition = """ AND EXISTS (
                SELECT 1 FROM `tabVPTUTQ Event Meal` el
                INNER JOIN `tabVPTUTQ Event Guest` eg ON eg.event=el.event AND eg.zalo_user=ci.zalo_user
                WHERE el.conference=ci.conference AND """ + r.where_sql(more) + ")"
            params.extend(values)
        extra,extra_params=org.append_filters(filters,alias="ci",native=True);condition+=extra;params.extend(extra_params)
        if role == r.KITCHEN:
            # Recheck the grant in the roster-derived count read too. No names,
            # IDs or answer JSON from other assignments leave this function.
            condition += """ AND EXISTS (SELECT 1 FROM `tabVPTUTQ Event Meal` l
                INNER JOIN `tabVPTUTQ Meal Assignment` ma ON ma.event_meal=l.name
                WHERE l.conference=ci.conference AND ma.zalo_user=%s AND ma.enabled=1)"""
            params.append(actor)
        columns = ",ci.guest_name,ci.guest_name_source,ci.position,ci.agency_name,ci.unit_name,ci.department_name,ci.agency_ref,ci.unit_ref,ci.department_ref,ci.job_title_ref,ci.responded_on,guest_current.real_name AS map_real_name,guest_current.full_name AS map_zalo_name" if include_people else ""
        if official:
            columns += ",ci.zalo_user AS report_actor,ci.response_note"
        join = " LEFT JOIN `tabZalo User Map` guest_current ON guest_current.name=ci.zalo_user" if include_people else ""
        rows = frappe.db.sql(f"""SELECT ci.conference,ci.name AS invite_id,ci.answers{columns}
            FROM `tabConference Invitation` ci{join} WHERE ci.conference IN ({marks}) {condition}
            ORDER BY ci.conference,ci.name LIMIT %s""",
            (*chunk, *params, MAX_MEAL_INVITES - total + 1), as_dict=True)
        total += len(rows)
        if total > MAX_MEAL_INVITES:
            a.fail("Báo cáo vượt giới hạn dữ liệu khách mời. Vui lòng thu hẹp bộ lọc.")
        for row in rows:
            by_conference[row["conference"]].append(row)
    return by_conference


def _seals(conferences, actor, *, role, personal=False):
    result = {}
    for chunk, marks in _chunks(conferences):
        condition, params = "", []
        if personal:
            condition = """ AND EXISTS (SELECT 1 FROM `tabConference Invitation` i
                WHERE i.conference=c.name AND i.zalo_user=%s)"""
            params.append(actor)
        elif role == r.KITCHEN:
            condition = """ AND EXISTS (SELECT 1 FROM `tabVPTUTQ Event Meal` el
                INNER JOIN `tabVPTUTQ Meal Assignment` ma ON ma.event_meal=el.name
                WHERE el.conference=c.name AND ma.zalo_user=%s AND ma.enabled=1)"""
            params.append(actor)
        columns = "c.name,c.service" if personal else "c.name,c.service,c.closure"
        rows = frappe.db.sql(f"SELECT {columns} FROM `tabMeal Conference` c "
                             f"WHERE c.name IN ({marks}) {condition}", (*chunk,*params), as_dict=True)
        result.update({row["name"]: row for row in rows})
    # If permissions or source records changed between reads, do not emit
    # partial or misleading rows (the request normally uses a DB snapshot).
    if set(result) != set(conferences):
        identity.deny()
    return result


def _event_count_map(events, filters, actor):
    # Combined event totals are computed once per event, independently of meal
    # joins (one event with two meals must not double 20 invited guests).
    grouped = {event: [] for event in events}
    for chunk, marks in _chunks(events):
        conditions, params = r.invitation_conditions(filters, actor)
        extra,extra_params=org.conditions(filters,alias="eg");conditions.extend(extra);params.extend(extra_params)
        rows = frappe.db.sql(f"""SELECT eg.event,eg.response_state,COUNT(*) AS quantity
            FROM `tabVPTUTQ Event Guest` eg WHERE eg.event IN ({marks})
            AND {r.where_sql(conditions)} GROUP BY eg.event,eg.response_state""",
            (*chunk, *params), as_dict=True)
        for row in rows:
            grouped[row["event"]].append((row["response_state"], int(row["quantity"])))
    return {event: a.checked(r.event_counts, groups) for event, groups in grouped.items()}


def _meal_public(row, now, invites, *, subset=False):
    has_meal = bool(row.get("meal_id"))
    sealed = row.get("conference_status") in ("Đã chốt", "Hoàn thành")
    category = row.get("venue_category")
    category = category if category in r.VENUE_LABELS else None
    return {"event_id": row.get("event_id"), "event_code": _text(row.get("event_code")),
            "title": _text(row.get("title")), "conference_id": row.get("conference_id"),
            "conference_code": _text(row.get("conference_code")), "conference_name": _text(row.get("conference_name")), "meal_id": row.get("meal_id"),
            "meal_date": _stamp(row.get("meal_date")), "meal_period": _text(row.get("meal_period")),
            "venue": _text(row.get("venue")), "venue_category": category,
            "meal_starts_on": _stamp(row.get("meal_starts_on")), "meal_ends_on": _stamp(row.get("meal_ends_on")),
            "deadline": _stamp(row.get("deadline")), "conference_status": r.conference_state(row, now),
            "invited_count": len(invites) if has_meal else None,
            "registered_count": r.registered_count(invites, row["meal_id"]) if has_meal else None,
            "closed_count": r.closed_count(row.get("closure"), row["meal_id"], invites, subset=subset)
                if has_meal and sealed else None,
            "service_status": r.service_status(row.get("service"), row["meal_id"]) if has_meal else None,
            # Native service records provide workflow status, never actual
            # headcount/consumption. Don't synthesize quantity from "Đã phục vụ".
            "served_count": None}


def _roster(rows, invites, seals):
    result = []
    for row in rows:
        meal_id = row.get("meal_id")
        if not meal_id:
            continue
        members = invites.get(row["conference_id"], ())
        sealed = (r.sealed_invitation_states(seals.get(row["conference_id"], {}).get("closure"), meal_id)
                  if row.get("conference_status") in ("Đã chốt", "Hoàn thành") else {})
        service = r.service_status(seals.get(row["conference_id"], {}).get("service"), meal_id)
        for invite in members:
            result.append({"event_id":row.get("event_id"),"event_code":_text(row.get("event_code")),
                "title":_text(row.get("title")),"conference_id":row["conference_id"],
                "conference_code":_text(row.get("conference_code")),"conference_name":_text(row.get("conference_name")),
                "meal_id":meal_id,"meal_date":_stamp(row.get("meal_date")),"meal_period":_text(row.get("meal_period")),
                "invitation_id":invite["invite_id"],"guest_name":_text(invite.get("guest_name")),**person_names.snapshot(invite,{"real_name":invite.get("map_real_name"),"full_name":invite.get("map_zalo_name")}),
                **org.public_bits(invite,native=True),
                "registration_state":r.answer(invite.get("answers"),meal_id),
                "closed_registration_state":sealed.get(invite["invite_id"]),
                "responded_on":_stamp(invite.get("responded_on")),"service_status":service,
                "actual_served":None})
            if len(result) > MAX_EXPORT_ROSTER_ROWS:
                a.fail("Danh sách khách dùng cơm vượt giới hạn xuất tệp. Vui lòng thu hẹp bộ lọc.")
    return result


def _meal_report(filters, actor, role, *, export=False):
    combined = filters["kind"] == "combined"
    source = _COMBINED_SOURCE if combined else _MEAL_SOURCE
    sort = _COMBINED_SORT if combined else _MEAL_SORT
    where, params = _meal_where(filters, actor, role)
    rows = frappe.db.sql(f"SELECT {_MEAL_META_COLUMNS} {source} WHERE {where} "
                         f"{sort} LIMIT %s", (*params, MAX_MEAL_ROWS + 1), as_dict=True)
    if len(rows) > MAX_MEAL_ROWS:
        a.fail("Báo cáo vượt giới hạn số bữa. Vui lòng thu hẹp bộ lọc.")
    conferences = list(dict.fromkeys(row["conference_id"] for row in rows if row.get("meal_id")))
    invites = _invites(conferences, filters, actor, role=role, include_people=export)
    seals = _seals(conferences, actor, role=role)
    events = list(dict.fromkeys(row["event_id"] for row in rows if row.get("event_id")))
    counts = _event_count_map(events, filters, actor) if combined else {}
    now = now_datetime()
    result = []
    for row in rows:
        public = _meal_public(dict(row, **{k: v for k, v in seals.get(row["conference_id"], {}).items() if k != "name"}),
                              now, invites.get(row["conference_id"], ()),
                              subset=r.roster_filtered(filters))
        if combined:
            public.update(creator_name=_text(row["creator_name"]),creator_name_source=row.get("creator_name_source") or "unknown", starts_on=_stamp(row["starts_on"]),
                          ends_on=_stamp(row["ends_on"]), actual_attendance=None,
                          **counts[row["event_id"]])
        result.append(public)
    metrics = _summary(event_count=len(events), **r.meal_summary(result))
    if combined:
        for key in r.event_counts([]):
            metrics[key] = sum(values[key] for values in counts.values())
    return result, len(result), metrics, _roster(rows, invites, seals) if export else None


def _report(filters, user, page=1, page_size=25, *, export=False):
    page, size, offset = a.checked(r.d.pagination, page, page_size)
    meal_guest_items = None
    if filters["kind"] == "event":
        rows, total, summary = _event_report(filters, user.name, page, size, offset, export=export)
        items = rows if export else rows[:size]
    else:
        # Meal answer/closure JSON belongs to each whole native conference.
        # Bound the set and aggregate exactly once, then apply stable pagination.
        rows, total, summary, meal_guest_items = _meal_report(filters, user.name, identity.role(user), export=export)
        page=page_window(total,page,size)["page"]
        offset=(page-1)*size
        items = rows if export else rows[offset:offset + size]
    pager=page_window(total,page,size)
    if export: pager["has_next"]=False
    result = {**pager, "items":items,
            "total_rows": total, "summary": summary,
            "group_basis": GROUP_BASIS if filters["group_id"] else None,
            "group_basis_label": GROUP_LABEL if filters["group_id"] else None,
            "measurement_note": MEASUREMENT_NOTE, "date_basis_label": DATE_BASIS[filters["kind"]],
            "count_basis": "within_filter" if r.roster_filtered(filters) else "all_matching_records"}
    if meal_guest_items is not None:
        result["meal_guest_items"] = meal_guest_items
    return result


@frappe.whitelist(allow_guest=True, methods=["GET"])
def report(kind="event", scope="all", creator_id="", event_id="", guest_id="", group_id="",
           response="all", start="", end="", page=1, page_size=25, search="",agency_id="",unit_id="",department_id="",position_id="",metadata_status="all"):
    user = identity.read_user()
    filters = _filter(user, kind=kind, scope=scope, creator_id=creator_id, event_id=event_id,
                      guest_id=guest_id, group_id=group_id, response=response, start=start, end=end, search=search,agency_id=agency_id,unit_id=unit_id,department_id=department_id,position_id=position_id,metadata_status=metadata_status)
    return _report(filters, user, page, page_size)


@frappe.whitelist(allow_guest=True, methods=["GET"])
def filter_options(option, search="", page=1, page_size=25,agency_id="",unit_id="",department_id="",position_id="",metadata_status="all"):
    """Scoped report filters from actual event records, not the live OA directory.

    The Admin role already has read access to these events/snapshots. No other
    role can use this as an identity directory or expand its report scope.
    Keys are the stable internal document links used by the report predicates;
    raw OA identifiers are never read or returned.
    """
    identity.read_user(admin_only=True)
    if option not in ("creator", "guest"):
        a.fail("Danh mục lọc báo cáo không hợp lệ.")
    filters=org.filters(agency_id,unit_id,department_id,position_id,metadata_status)
    if option=="creator" and org.filtered(filters):a.fail("Danh mục lọc báo cáo không hợp lệ.")
    page, size, offset = a.checked(r.d.pagination, page, page_size)
    needle = a.checked(r.d.like_term, search)
    if option == "creator":
        # A former/inactive creator retains the event linkage. Do not require
        # current follow/active flags or discard old events if their map is gone.
        rows,pager = a.sql_page(f"""
            SELECT DISTINCT e.creator_zalo AS id,
              {person_names.sql_display('u')} AS full_name,{person_names.sql_source('u')} AS name_source
            FROM `tabVPTUTQ Event` e
            LEFT JOIN `tabZalo User Map` u ON u.name=e.creator_zalo
            WHERE COALESCE(e.creator_zalo,'')<>'' AND
              (COALESCE(u.real_name,'') LIKE %s ESCAPE '!' OR COALESCE(u.full_name,'') LIKE %s ESCAPE '!'
               OR e.title LIKE %s ESCAPE '!' OR e.event_code LIKE %s ESCAPE '!')
            ORDER BY full_name,id
        """,([needle]*4),page,size)
    else:
        # Keep the newest matching snapshot and raw metadata. Only CURRENT
        # invitations may join the exact map; withdrawn records remain frozen.
        scope,values=org.append_filters(filters,alias="eg",current=False)
        rows,pager = a.sql_page(f"""
            SELECT id,full_name,guest_name_source,position,organization,unit,department,agency_ref,unit_ref,department_ref,job_title_ref,
                 current_real_name,current_zalo_name FROM (
              SELECT eg.zalo_user AS id,
                 COALESCE(NULLIF(eg.guest_name,''),'Khách mời') AS full_name,eg.guest_name_source,
                 eg.position,eg.organization,eg.unit,eg.department,eg.agency_ref,eg.unit_ref,eg.department_ref,eg.job_title_ref,
                 u.real_name AS current_real_name,u.full_name AS current_zalo_name,
                 ROW_NUMBER() OVER (PARTITION BY eg.zalo_user
                     ORDER BY e.starts_on DESC,e.name DESC,eg.name DESC) AS row_rank
              FROM `tabVPTUTQ Event Guest` eg
              INNER JOIN `tabVPTUTQ Event` e ON e.name=eg.event
              LEFT JOIN `tabZalo User Map` u ON u.name=eg.zalo_user AND COALESCE(eg.is_current,1)=1
              WHERE COALESCE(eg.zalo_user,'')<>'' AND
                (COALESCE(eg.guest_name,'') LIKE %s ESCAPE '!' OR
                 COALESCE(eg.position,'') LIKE %s ESCAPE '!' OR
                 COALESCE(eg.organization,'') LIKE %s ESCAPE '!' OR
                 COALESCE(eg.unit,'') LIKE %s ESCAPE '!' OR
                 COALESCE(eg.department,'') LIKE %s ESCAPE '!' OR
                 COALESCE(u.real_name,'') LIKE %s ESCAPE '!' OR
                 COALESCE(u.full_name,'') LIKE %s ESCAPE '!'){scope}
            ) matched WHERE row_rank=1
            ORDER BY full_name,id
        """,(*([needle]*7),*values),page,size)
    return dict(pager,items=[{"id":row["id"],"full_name":_text(row["full_name"]),
                          **({"display_name":row["full_name"],"name_source":row.get("name_source") or "unknown"} if option=="creator" else
                              person_names.snapshot({"guest_name":row["full_name"],"guest_name_source":row.get("guest_name_source")},
                                  {"real_name":row.get("current_real_name"),"full_name":row.get("current_zalo_name")})),
                          **(org.public_bits(row) if option=="guest" else {"position":"","organization":"","department":""})} for row in rows])


@frappe.whitelist(allow_guest=True, methods=["GET"])
def meal_guests(conference_id, meal_id, kind="meal", scope="all", creator_id="", event_id="",
                guest_id="", group_id="", response="all", start="", end="", search="", page=1, page_size=25,agency_id="",unit_id="",department_id="",position_id="",metadata_status="all"):
    user = identity.read_user()
    filters = _filter(user, kind=kind, scope=scope, creator_id=creator_id, event_id=event_id,
                      guest_id=guest_id, group_id=group_id, response=response, start=start, end=end, search=search,agency_id=agency_id,unit_id=unit_id,department_id=department_id,position_id=position_id,metadata_status=metadata_status)
    if kind not in ("meal", "combined"):
        identity.deny()
    conference_id = a.checked(r.d.identifier, conference_id)
    meal_id = a.checked(r.d.identifier, meal_id)
    page, size, offset = a.checked(r.d.pagination, page, page_size)
    role = identity.role(user)
    where, params = _meal_where(filters, user.name, role)
    source = _COMBINED_SOURCE if kind == "combined" else _MEAL_SOURCE
    rows = frappe.db.sql(f"SELECT {_MEAL_META_COLUMNS} {source} WHERE ({where}) "
                         "AND c.name=%s AND m.name=%s LIMIT 2",
                         (*params, conference_id, meal_id), as_dict=True)
    # Indistinguishable permission/not-found/mismatched report filters. A
    # kitchen grant is only a grant to this meal, not to its event guest list.
    if len(rows) != 1:
        identity.deny()
    invites = _invites([conference_id], filters, user.name, role=role, include_people=True)
    seals = _seals([conference_id], user.name, role=role)
    result = _roster(rows, invites, seals)
    pager=page_window(len(result),page,size)
    offset=(pager["page"]-1)*size
    return dict(pager,items=result[offset:offset+size],total_rows=len(result))


# Display labels are fixed; untrusted business strings are explicitly Excel text.
_EVENT_EXPORT = (
    ("event_code", "Mã sự kiện"), ("title", "Tên sự kiện"), ("event_type", "Loại sự kiện"),
    ("organizer", "Đơn vị tổ chức"), ("creator_name", "Người tạo"), ("starts_on", "Bắt đầu"),
    ("ends_on", "Kết thúc"), ("display_name", "Họ và tên khách mời"), ("position", "Chức vụ"),
    ("organization", "Cơ quan"), ("organization_provenance", "Nguồn thông tin cơ quan"), ("unit", "Đơn vị"), ("department", "Phòng ban"), ("response_state", "Phản hồi"),
    ("substitute_name", "Người dự thay"), ("substitute_organization", "Đơn vị người dự thay"),
    ("responded_on", "Thời gian phản hồi"), ("actual_attendance", "Điểm danh thực tế"),
    ("invitation_id", "Mã lời mời"), ("recorded_name_if_different", "Tên ghi nhận khi mời (nếu khác)"),
)
_MEAL_EXPORT = (
    ("event_code", "Mã sự kiện"), ("title", "Tên sự kiện"), ("conference_name", "Bữa hội nghị"),
    ("conference_code", "Mã hội nghị"),
    ("meal_date", "Ngày ăn"), ("meal_period", "Bữa"), ("venue_category", "Tại/ngoài bếp"),
    ("venue", "Địa điểm ăn"), ("meal_starts_on", "Giờ bắt đầu bữa"), ("meal_ends_on", "Giờ kết thúc bữa"),
    ("deadline", "Hạn đăng ký"), ("conference_status", "Trạng thái bữa"), ("invited_count", "Số khách được mời"),
    ("registered_count", "Số đăng ký ăn"), ("closed_count", "Số suất đã chốt"),
    ("service_status", "Trạng thái phục vụ"), ("served_count", "Số suất phục vụ thực tế"),
)
_COMBINED_EXPORT = _MEAL_EXPORT[:2] + (
    ("creator_name", "Người tạo"), ("starts_on", "Bắt đầu sự kiện"), ("ends_on", "Kết thúc sự kiện"),
    ("event_invited_count", "Sự kiện: số mời"), ("event_pending_count", "Sự kiện: chưa phản hồi"),
    ("event_attend_count", "Sự kiện: phản hồi tham dự"), ("event_absent_count", "Sự kiện: không tham dự"),
    ("event_substitute_count", "Sự kiện: dự thay"), ("actual_attendance", "Điểm danh thực tế"),
) + _MEAL_EXPORT[2:]
_ROSTER_EXPORT = (
    ("event_code", "Mã sự kiện"), ("title", "Tên sự kiện"), ("conference_name", "Bữa hội nghị"),
    ("conference_code", "Mã hội nghị"), ("meal_date", "Ngày ăn"), ("meal_period", "Bữa"),
    ("display_name", "Họ và tên khách mời"), ("position", "Chức vụ"), ("organization", "Cơ quan"), ("organization_provenance", "Nguồn thông tin cơ quan"), ("unit", "Đơn vị"), ("department", "Phòng ban"),
    ("registration_state", "Đăng ký ăn"), ("closed_registration_state", "Đăng ký trong danh sách chốt"),
    ("responded_on", "Thời gian phản hồi"), ("service_status", "Trạng thái phục vụ của bữa"),
    ("actual_served", "Đã phục vụ khách thực tế"), ("invitation_id", "Mã lời mời"),("recorded_name_if_different", "Tên ghi nhận khi mời (nếu khác)"),
)
_SUMMARY_EXPORT = (
    ("event_count", "Số sự kiện (không trùng)"), ("event_invited_count", "Sự kiện: số lời mời"),
    ("event_pending_count", "Chưa phản hồi"), ("event_attend_count", "Phản hồi tham dự"),
    ("event_absent_count", "Không tham dự"), ("event_substitute_count", "Dự thay"),
    ("meal_count", "Số bữa"), ("meal_invited_count", "Lời mời theo từng bữa"),
    ("meal_registered_count", "Số đăng ký theo từng bữa"), ("meal_closed_count", "Số suất đã chốt"),
    ("meal_kitchen_count", "Bữa tại bếp"), ("meal_external_count", "Bữa ngoài bếp"),
    ("meal_unknown_venue_count", "Bữa chưa phân loại địa điểm"), ("served_count", "Số suất phục vụ thực tế"),
)
_EXPORTS = {"event": ("vptutq-bao-cao-su-kien.xlsx", _EVENT_EXPORT),
            "meal": ("vptutq-bao-cao-com-hoi-nghi.xlsx", _MEAL_EXPORT),
            "combined": ("vptutq-bao-cao-tong-hop.xlsx", _COMBINED_EXPORT)}


def _display(key, value):
    if key == "response_state":
        return r.RESPONSE_LABELS.get(value, value)
    if key in ("registration_state", "closed_registration_state"):
        return {"Registered":"Đăng ký ăn", "Declined":"Không đăng ký", "Pending":"Chưa phản hồi"}.get(value, "Chưa có dữ liệu")
    if key == "conference_status":
        return r.STATE_LABELS.get(value, value)
    if key == "venue_category":
        return r.VENUE_LABELS.get(value, "Chưa phân loại")
    if key in ("served_count", "actual_attendance", "actual_served", "service_status") and value is None:
        return r.NO_DATA
    return value


def _append(sheet, values):
    # Even strings starting =,+,-,@ are literal text, not Excel formulas.
    sheet.append(values)
    for cell in sheet[sheet.max_row]:
        if isinstance(cell.value, str):
            cell.data_type = "s"


def _workbook(kind, data):
    from openpyxl import Workbook
    from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
    from openpyxl.styles import Font, PatternFill
    from openpyxl.utils import get_column_letter

    relevant = _EXPORTS[kind][1]
    book = Workbook()

    def detail_sheet(sheet, columns, rows, *, roster=False):
        header = [title for _, title in columns]
        _append(sheet, header)
        for cell in sheet[1]:
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = PatternFill("solid", fgColor="9C1420")
        for row in rows:
            row=dict(row,organization_provenance=org.organization_provenance(row))
            values = [(_display(key, row.get(key)) if row.get("meal_id") or kind == "event" or roster or
                       key not in {"venue_category", "service_status", "served_count"} else None) for key, _ in columns]
            # Legacy imported control bytes cannot be represented in XML.
            # Refuse explicitly rather than alter/truncate business names.
            if any(isinstance(value, str) and (len(value) > 32767 or ILLEGAL_CHARACTERS_RE.search(value))
                   for value in values):
                a.fail("Một dòng dữ liệu không hợp lệ để xuất Excel. Vui lòng đối soát.")
            _append(sheet, values)
        sheet.freeze_panes = "A2"
        sheet.auto_filter.ref = f"A1:{get_column_letter(len(header))}{sheet.max_row}"
        for index in range(1, len(header) + 1):
            sheet.column_dimensions[get_column_letter(index)].width = 26

    detail = book.active
    detail.title = "Danh sách"
    detail_sheet(detail, relevant, data["items"])
    if kind in ("meal", "combined"):
        detail_sheet(book.create_sheet("Khách mời từng bữa"), _ROSTER_EXPORT, data["meal_guest_items"], roster=True)
    summary = book.create_sheet("Tổng hợp")
    _append(summary, ["Chỉ tiêu", "Giá trị"])
    for key, title in _SUMMARY_EXPORT:
        value = data["summary"].get(key)
        if key == "served_count" or value is not None:
            _append(summary, [title, r.NO_DATA if value is None else value])
        elif key in ("meal_registered_count", "meal_closed_count") and kind != "event":
            _append(summary, [title, "Chưa đủ dữ liệu"])
    _append(summary, ["Số dòng trong danh sách", data["total_rows"]])
    _append(summary, ["Ngày báo cáo", data["date_basis_label"]])
    if kind in ("meal", "combined"):
        _append(summary, ["Số dòng khách mời từng bữa", len(data["meal_guest_items"])])
    _append(summary, ["Phạm vi chỉ tiêu", "Theo bộ lọc khách mời" if data["count_basis"] == "within_filter"
                      else "Tất cả bản ghi phù hợp"])
    _append(summary, ["Lưu ý", MEASUREMENT_NOTE])
    if data["group_basis_label"]:
        _append(summary, ["Nhóm", data["group_basis_label"]])
    summary.column_dimensions["A"].width = 39
    summary.column_dimensions["B"].width = 75
    summary.freeze_panes = "A2"
    output = BytesIO()
    book.save(output)
    return output.getvalue()


@frappe.whitelist(allow_guest=True, methods=["POST"])
def export_report():
    user, body = a.post_payload(admin_only=False)
    if "official_format" in body:
        from . import official_reporting
        filename, content = official_reporting.export_payload(user, body)
        frappe.response.update(filename=filename, filecontent=content, type="download")
        return
    if not set(r.FILTER_KEYS)<=set(body) or not set(body)<=set(r.FILTER_KEYS)|{"search",*r.CATALOG_KEYS}:
        a.fail("Thông tin yêu cầu không hợp lệ.")
    filters = _filter(user, **body)
    data = _report(filters, user, export=True)
    content = _workbook(filters["kind"], data)
    frappe.response.update(filename=_EXPORTS[filters["kind"]][0], filecontent=content, type="download")


@frappe.whitelist(allow_guest=True, methods=["GET"])
def personal_history(kind="event", start="", end="", page=1, page_size=25):
    user = identity.read_user()
    filters = a.checked(r.filters, kind=kind, start=start, end=end)
    if kind not in ("event", "meal"):
        identity.deny()
    page, size, offset = a.checked(r.d.pagination, page, page_size)
    if kind == "event":
        return _event_report(filters, user.name, page, size, offset, own_history=True)
    where, params = _meal_where(filters, user.name, identity.role(user), personal=True)
    # Only current actor's invitation rows are read; no other guest names,
    # raw identifiers or aggregate roster counts are returned.
    rows,pager = a.sql_page(f"""SELECT {_MEAL_META_COLUMNS},mine.answers,mine.responded_on
        {_MEAL_SOURCE}
        INNER JOIN `tabConference Invitation` mine ON mine.conference=c.name AND mine.zalo_user=%s
        WHERE {where} {_MEAL_SORT}, mine.name""",
        (user.name,*params),page,size)
    now = now_datetime()
    items = []
    seals = _seals(list(dict.fromkeys(row["conference_id"] for row in rows)), user.name,
                   role=identity.role(user), personal=True)
    for row in rows:
        item = _meal_public(dict(row, service=seals[row["conference_id"]].get("service")), now, ())
        for field in ("invited_count", "registered_count", "closed_count", "served_count"):
            del item[field]
        item.update(registration_state=r.answer(row["answers"], row["meal_id"]),
                    responded_on=_stamp(row["responded_on"]), actual_served=None)
        items.append(item)
    return dict(pager,items=items)
