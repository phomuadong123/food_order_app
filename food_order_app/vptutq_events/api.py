"""Scoped directory and guest-group APIs, using current Zalo dashboard session.

No arbitrary Doctype queries, Frappe Desk grant, provider credentials or sends.
All writes use the framework's request transaction, not explicit commits.
"""
import json

import frappe

from . import domain as d
from . import identity
from . import follower_membership as membership
from food_order_app.pagination import query_page
from food_order_app import person_names, organization_catalog as org

MAP = "Zalo User Map"
PROFILE = "VPTUTQ Guest Profile"
GROUP = "VPTUTQ Guest Group"
MEMBER = "VPTUTQ Group Member"
EVENT = "VPTUTQ Event"
GUEST = "VPTUTQ Event Guest"
NOTICE = "VPTUTQ Event Notice"
AUDIT = "VPTUTQ Event Audit"
EVENT_MEAL = "VPTUTQ Event Meal"
MAX_FORM_BYTES = 8 * 1024 * 1024


def fail(message):
    frappe.flags.disable_traceback = True
    frappe.throw(message)


def checked(function, *args, **kwargs):
    try:
        return function(*args, **kwargs)
    except d.Invalid as exc:
        fail(str(exc))


def checked_keys(value, keys):
    if not isinstance(value, dict) or set(value) != set(keys):
        fail("Thông tin yêu cầu không hợp lệ.")
    return value


def parse_object(value):
    def no_duplicates(pairs):
        result = {}
        for key, item in pairs:
            if key in result:
                raise ValueError("Duplicate field")
            result[key] = item
        return result
    try:
        result = json.loads(value, object_pairs_hook=no_duplicates)
        if not isinstance(result, dict):
            raise ValueError("Object required")
        return result
    except (ValueError, TypeError, RecursionError):
        fail("Thông tin yêu cầu không hợp lệ.")


def post_payload(*, admin_only=True):
    request = getattr(frappe.local, "request", None)
    if (not request or request.method != "POST" or request.args
            or request.mimetype != "application/x-www-form-urlencoded"
            or type(request.content_length) is not int
            or not 0 < request.content_length <= MAX_FORM_BYTES):
        identity.deny()
    form = request.form.to_dict(flat=False)
    if set(form) not in ({"payload", "dashboard_csrf"}, {"payload", "dashboard_csrf", "csrf_token"}):
        identity.deny()
    if any(type(parts) is not list or len(parts) != 1 or not isinstance(parts[0], str)
           for parts in form.values()):
        identity.deny()
    user = identity.write_user(form["dashboard_csrf"][0], admin_only=admin_only)
    return user, parse_object(form["payload"][0])


def insert(doctype, values):
    return frappe.get_doc({"doctype": doctype, **values}).insert(ignore_permissions=True)


def page_result(rows, page, size):
    return {"items": rows[:size], "page": page, "page_size": size, "has_next": len(rows) > size}


def sql_page(query, parameters, page, size):
    return query_page(frappe.db,query,parameters,page,size)


_DIRECTORY_COLUMNS = """
    u.name, COALESCE(NULLIF(TRIM(u.real_name),''), NULLIF(TRIM(u.full_name),''), 'Người dùng') AS full_name,
    u.real_name AS mapped_real_name,u.full_name AS mapped_zalo_name,
    COALESCE(p.name,'') AS metadata_id,
    CASE WHEN p.name IS NOT NULL THEN COALESCE(j.position_name,p.position,'') ELSE COALESCE(u.official_name,'') END AS position,
    COALESCE(oa.agency_name,p.organization,'') AS organization,
    COALESCE(ou.agency_name,p.unit,'') AS unit,
    CASE WHEN p.name IS NOT NULL THEN COALESCE(od.agency_name,p.department,'') ELSE COALESCE(u.department,'') END AS department,
    p.agency_ref,p.unit_ref,p.department_ref,p.job_title_ref,
    CASE WHEN u.oa_follower=1 AND COALESCE(u.zalo_id,'')<>'' THEN 1 ELSE 0 END AS available
"""
_DIRECTORY_JOIN = """
    LEFT JOIN `tabVPTUTQ Guest Profile` p ON p.zalo_user=u.name
    LEFT JOIN `tabConference Agency` oa ON oa.name=p.agency_ref
    LEFT JOIN `tabConference Agency` ou ON ou.name=p.unit_ref
    LEFT JOIN `tabConference Agency` od ON od.name=p.department_ref
    LEFT JOIN `tabVPTUTQ Job Title` j ON j.name=p.job_title_ref
"""
_DIRECTORY_FILTER = """(
    COALESCE(u.real_name,'') LIKE %s ESCAPE '!' OR COALESCE(u.full_name,'') LIKE %s ESCAPE '!'
    OR (CASE WHEN p.name IS NOT NULL THEN COALESCE(j.position_name,p.position,'') ELSE COALESCE(u.official_name,'') END) LIKE %s ESCAPE '!'
    OR COALESCE(oa.agency_name,p.organization,'') LIKE %s ESCAPE '!'
    OR COALESCE(ou.agency_name,p.unit,'') LIKE %s ESCAPE '!'
    OR (CASE WHEN p.name IS NOT NULL THEN COALESCE(od.agency_name,p.department,'') ELSE COALESCE(u.department,'') END) LIKE %s ESCAPE '!'
)"""
_FOLLOWER = "u.oa_follower=1 AND COALESCE(u.zalo_id,'')<>''"


def _directory_columns(follower):
    return _DIRECTORY_COLUMNS.replace(_FOLLOWER,follower)


def _directory_observation_join():
    # Keep inherited order in nonsecure sites. In the secure directory a
    # uniquely verified Pending native App map keeps its immutable append
    # sequence, and its former unlinked placeholder is omitted.
    if not membership.account_scope():
        return "o.linked_map=u.name AND o.state='Linked'"
    return """(BINARY o.linked_map=BINARY u.name AND o.state='Linked'
        OR BINARY o.app_uid=BINARY u.zalo_id AND o.state='Pending' AND o.hold_reason='existing_identity_preserved' AND COALESCE(u.oa_follower,0)<>1)"""


def _public_person(row):
    info=person_names.fields({"real_name":person_names.get(row,"mapped_real_name"),"full_name":person_names.get(row,"mapped_zalo_name")})
    result={"id":row.name,"full_name":row.full_name,**info,**org.public_bits(row),
            "available":bool(row.available)}
    if getattr(row,"pending_link",False):
        result["pending_link"]=True
    return result


def _people(names, *, require_all=True):
    """Resolve exactly the selected current OA followers in bounded batches."""
    result = {}
    for start in range(0, len(names), 250):
        chunk = names[start:start + 250]
        if not chunk:
            continue
        marks = ", ".join(["%s"] * len(chunk))
        follower,params=membership.predicate()
        rows = frappe.db.sql(f"""
            SELECT {_directory_columns(follower)} FROM `tabZalo User Map` u
            {_DIRECTORY_JOIN}
            WHERE ({follower}) AND u.name IN ({marks})
        """, (*params,*params,*chunk), as_dict=True)
        for row in rows:
            result[row.name] = _public_person(row)
    if require_all and set(result) != set(names):
        fail("Một hoặc nhiều khách mời không còn trong danh sách OA. Vui lòng cập nhật lựa chọn.")
    return result


@frappe.whitelist(allow_guest=True, methods=["GET"])
def directory(search="", page=1, page_size=25, agency_id="",unit_id="",department_id="",position_id="",metadata_status="all"):
    identity.read_user(admin_only=True)
    page, size, offset = checked(d.pagination, page, page_size)
    value = checked(d.like_term, search)
    # Original directory block retains its existing name ordering. Positively
    # discovered OA rows append in immutable observation sequence, including
    # verified but unlinked identities that cannot be selected for invitations.
    anchor=membership.now_datetime()
    follower,params=membership.predicate(now=anchor)
    old_follower,old_params=membership.predicate("old",now=anchor)
    filters=org.filters(agency_id,unit_id,department_id,position_id,metadata_status)
    scope,filter_params=org.append_filters(filters,alias="p",current=True)
    pending_scope=" AND 1=0" if any(filters[k] for k in org.REFS) or metadata_status=="legacy" else ""
    rows,pager = sql_page(f"""
        SELECT name,full_name,mapped_real_name,mapped_zalo_name,position,organization,unit,department,agency_ref,unit_ref,department_ref,job_title_ref,available,pending_link
        FROM (
            SELECT {_directory_columns(follower)}, 0 AS pending_link,
                   CASE WHEN o.name IS NULL THEN 0 ELSE 1 END AS append_block,
                   COALESCE(o.`sequence`,0) AS append_sequence
            FROM `tabZalo User Map` u
            {_DIRECTORY_JOIN}
            LEFT JOIN `tabVPTUTQ OA Follower` o ON {_directory_observation_join()}
            WHERE ({follower}) AND {_DIRECTORY_FILTER}{scope}
            UNION ALL
            SELECT CONCAT('oa-observed:',s.name),s.display_name,NULL,s.display_name,'','','','','',NULL,NULL,NULL,NULL,
                   0,1,1,s.`sequence`
            FROM `tabVPTUTQ OA Follower` s
            WHERE s.state='Pending' AND COALESCE(s.display_name,'') LIKE %s ESCAPE '!'{pending_scope}
              AND (s.hold_reason='legacy_identity_conflict' OR NOT EXISTS (
                SELECT 1 FROM `tabZalo User Map` old
                WHERE BINARY old.zalo_id=BINARY s.app_uid AND ({old_follower})
              ))
        ) directory_rows
        ORDER BY append_block,CASE WHEN append_block=0 THEN full_name ELSE '' END,
                 append_sequence,name
    """, (*params,*params,*([value]*6),*filter_params,value,*old_params), page,size)
    return dict(pager,items=[_public_person(row) for row in rows])


@frappe.whitelist(allow_guest=True, methods=["GET"])
def follower_sync_history():
    identity.read_user(admin_only=True)
    from . import follower_sync
    return follower_sync.history()


@frappe.whitelist(allow_guest=True, methods=["POST"])
def sync_followers():
    user,body=post_payload()
    checked_keys(body,set())
    from . import follower_sync
    return follower_sync.queue_business(user)


@frappe.whitelist(allow_guest=True, methods=["POST"])
def selection_people():
    """Resolve only the explicit selected IDs, never retrieve an entire OA list."""
    user,body=post_payload()
    checked_keys(body,{"guest_ids"})
    names=checked(d.selected_ids,body["guest_ids"],minimum=1,maximum=100)
    current=_people(names,require_all=False)
    return {"items":[current[name] for name in names if name in current],
            "unavailable_ids":[name for name in names if name not in current]}


@frappe.whitelist(allow_guest=True, methods=["POST"])
def save_guest_profile():
    user, body = post_payload()
    required={"guest_id", "position", "organization", "department"}
    if not required<=set(body) or not set(body)<=required|{"real_name","catalog","catalog_clear"} or ("catalog_clear" in body and "catalog" not in body):
        fail("Thông tin yêu cầu không hợp lệ.")
    guest_id = checked(d.identifier, body["guest_id"])
    _people((guest_id,))
    target=frappe.get_doc(MAP,guest_id,for_update=True)
    if not membership.follows(target):identity.deny()
    values = {name: checked(d.text, body[name], maximum=140) for name in ("position", "organization", "department")}
    existing=frappe.db.get_value(PROFILE,{"zalo_user":guest_id},("name","position","organization","department","unit",*org.REFS.values()),as_dict=True,for_update=True)
    if "catalog" in body:
        try:values=org.assignment(body["catalog"],lock=True,previous=org.current_profile_bits(target,existing),clears=body.get("catalog_clear",[]))
        except org.Invalid:fail("Chọn thông tin cơ quan, đơn vị, phòng ban và chức vụ hợp lệ.")
    elif existing and any(person_names.get(existing,x) for x in org.REFS.values()) and any(values[k]!=(person_names.get(existing,k) or "") for k in values):
        fail("Thông tin đã liên kết danh mục. Vui lòng chọn lại từ danh mục.")
    values["updated_by_zalo"] = user.name
    if "real_name" in body:
        try:real_name=person_names.validate_real_name(body["real_name"])
        except ValueError:fail("Họ và tên không hợp lệ.")
        # Lock and recheck the exact native user. Only this administrative
        # field is changed; no authority, provider nickname or wallet edits.
        previous=person_names.clean(target.get("real_name"))
        if previous!=real_name:
            frappe.db.set_value(MAP,guest_id,"real_name",real_name)
            from food_order_app.lunch_extensions.audit import write_audit
            write_audit(action="Cập nhật họ và tên",outcome="Succeeded",target_zalo_user=guest_id,
                        actor_zalo_user=user.name,details={"changed_fields":["real_name"],"_actor":person_names.actor(user)})
    # Position/organization/department remain a separate metadata overlay.
    # No authority, provider, wallet or daily-ordering fields change.
    name = person_names.get(existing,"name")
    if name:
        row = frappe.get_doc(PROFILE, name, for_update=True)
        row.update(values)
        row.save(ignore_permissions=True)
    else:
        insert(PROFILE, {"zalo_user": guest_id, **values})
    if "catalog" in body:
        frappe.db.set_value(MAP,guest_id,{"official_name":values["position"],"department":values["department"]})
        from food_order_app.lunch_extensions.audit import write_audit
        write_audit(action="Cập nhật danh mục tổ chức khách mời",outcome="Succeeded",target_zalo_user=guest_id,actor_zalo_user=user.name,details={"changed_fields":sorted(org.REFS),"_actor":person_names.actor(user)})
    return _people((guest_id,))[guest_id]


def _group_row(group_id, user, *, edit=False, lock=False):
    group_id = checked(d.identifier, group_id)
    # An earlier auth hint may already establish a REPEATABLE READ snapshot.
    # Authorize and check revision from the *locking* current row, not a
    # subsequent ordinary snapshot read after locking only the ID.
    row = frappe.db.get_value(GROUP, group_id,
          ["name", "group_title", "creator_zalo", "visibility", "archived", "revision"],
          as_dict=True, for_update=lock)
    if not row or not d.can_read_group(user.name, row.creator_zalo, row.visibility, row.archived):
        identity.deny()
    if edit and not d.can_edit_group(user.name, row.creator_zalo, row.archived):
        identity.deny()
    return row


def _public_group(row, user):
    return {"id": row.name, "title": row.group_title, "visibility": row.visibility,
            "owner_name": row.get("owner_name") or "", "owner_name_source":row.get("owner_name_source") or "unknown",
            "own": row.creator_zalo == user.name,
            "can_edit": d.can_edit_group(user.name, row.creator_zalo, row.archived),
            "revision": int(row.revision),
            "member_count": int(row.get("member_count") or 0)}


@frappe.whitelist(allow_guest=True, methods=["GET"])
def groups(tab="mine", search="", page=1, page_size=25):
    user = identity.read_user(admin_only=True)
    if tab not in ("mine", "shared"):
        fail("Danh mục nhóm không hợp lệ.")
    page, size, offset = checked(d.pagination, page, page_size)
    value = checked(d.like_term, search)
    scope = "g.creator_zalo=%s" if tab == "mine" else "g.creator_zalo<>%s AND g.visibility='Shared'"
    rows,pager = sql_page(f"""
        SELECT g.name,g.group_title,g.creator_zalo,g.visibility,g.archived,g.revision,
               {person_names.sql_display("u")} AS owner_name,{person_names.sql_source("u")} AS owner_name_source,
               (SELECT COUNT(*) FROM `tabVPTUTQ Group Member` m WHERE m.guest_group=g.name) AS member_count
        FROM `tabVPTUTQ Guest Group` g
        LEFT JOIN `tabZalo User Map` u ON u.name=g.creator_zalo
        WHERE COALESCE(g.archived,0)=0 AND ({scope}) AND g.group_title LIKE %s ESCAPE '!'
        ORDER BY g.group_title,g.name
    """, (user.name,value),page,size)
    return dict(pager,items=[_public_group(row,user) for row in rows])


@frappe.whitelist(allow_guest=True, methods=["GET"])
def group_members(group_id, search="", page=1, page_size=25, agency_id="",unit_id="",department_id="",position_id="",metadata_status="all"):
    user = identity.read_user(admin_only=True)
    group = _group_row(group_id, user)
    page, size, offset = checked(d.pagination, page, page_size)
    value = checked(d.like_term, search)
    follower,params=membership.predicate()
    filters=org.filters(agency_id,unit_id,department_id,position_id,metadata_status)
    scope,filter_params=org.append_filters(filters,alias="p",current=True)
    rows,pager = sql_page(f"""
        SELECT {_directory_columns(follower)} FROM `tabVPTUTQ Group Member` m
        INNER JOIN `tabVPTUTQ Guest Group` g ON g.name=m.guest_group
        INNER JOIN `tabZalo User Map` u ON u.name=m.zalo_user {_DIRECTORY_JOIN}
        WHERE m.guest_group=%s AND COALESCE(g.archived,0)=0
              AND (g.creator_zalo=%s OR g.visibility='Shared') AND {_DIRECTORY_FILTER}{scope}
        ORDER BY full_name,u.name
    """,(*params,group.name,user.name,*([value]*6),*filter_params),page,size)
    group.member_count = frappe.db.count(MEMBER, filters={"guest_group": group.name})
    result = dict(pager,items=[_public_person(row) for row in rows])
    result["group"] = _public_group(group, user)
    return result


@frappe.whitelist(allow_guest=True, methods=["GET"])
def group_selection(group_id):
    """Return the group's whole stable membership for selecting across pages.

    Former followers remain in group history but are never eligible for a new
    invitation. The UI can explicitly display and remove those unavailable IDs.
    """
    user = identity.read_user(admin_only=True)
    group = _group_row(group_id, user)
    follower,params=membership.predicate()
    rows = frappe.db.sql(f"""
        SELECT m.zalo_user AS id,
               CASE WHEN {follower} THEN 1 ELSE 0 END AS available
        FROM `tabVPTUTQ Group Member` m
        INNER JOIN `tabVPTUTQ Guest Group` g ON g.name=m.guest_group
        INNER JOIN `tabZalo User Map` u ON u.name=m.zalo_user
        WHERE m.guest_group=%s AND COALESCE(g.archived,0)=0
              AND (g.creator_zalo=%s OR g.visibility='Shared')
        ORDER BY m.zalo_user LIMIT %s
    """, (*params,group.name,user.name,d.MAX_SELECTION + 1), as_dict=True)
    if len(rows) > d.MAX_SELECTION:
        fail("Nhóm vượt giới hạn lựa chọn.")
    result = {"id": group.name, "revision": int(group.revision),
              "members": [row.id for row in rows],
              "available_members": [row.id for row in rows if row.available]}
    return result


def _member_rows(group_id):
    rows = frappe.db.sql("""
        SELECT name,zalo_user FROM `tabVPTUTQ Group Member` WHERE guest_group=%s
        ORDER BY zalo_user,name LIMIT %s FOR UPDATE
    """, (group_id,d.MAX_SELECTION + 1), as_dict=True)
    if len(rows) > d.MAX_SELECTION or len({row.zalo_user for row in rows}) != len(rows):
        fail("Dữ liệu nhóm cần được đối soát.")
    return {row.zalo_user: row.name for row in rows}


@frappe.whitelist(allow_guest=True, methods=["POST"])
def save_group():
    user, body = post_payload()
    checked_keys(body, {"group_id", "revision", "title", "visibility", "members"})
    group_id = body["group_id"]
    values = checked(d.group_metadata, body["title"], body["visibility"], body["members"],
                     minimum=1 if group_id is None else 0)
    members = values.pop("members")
    if group_id is None:
        if body["revision"] is not None:
            fail("Phiên bản nhóm không hợp lệ.")
        existing = {}
        _people(members)
        group = insert(GROUP, {**values, "creator_zalo": user.name, "revision": 1})
    else:
        old = _group_row(group_id, user, edit=True, lock=True)
        if checked(d.positive_int, body["revision"], maximum=2147483646) != int(old.revision):
            fail("Nhóm đã thay đổi. Vui lòng tải lại.")
        existing = _member_rows(old.name)
        # Already retained members may have left OA. Only new additions must
        # be currently eligible; removal stays an explicit operator choice.
        _people(tuple(name for name in members if name not in existing))
        group = frappe.get_doc(GROUP, old.name, for_update=True)
        group.update({**values, "revision": int(old.revision) + 1})
        group.save(ignore_permissions=True)
    selected = set(members)
    for name in members:
        if name not in existing:
            insert(MEMBER, {"guest_group": group.name, "zalo_user": name,
                            "membership_key": d.digest(["group-member-v1", group.name, name])})
    for name, member_id in existing.items():
        if name not in selected:
            frappe.delete_doc(MEMBER, member_id, ignore_permissions=True)
    return {"id": group.name, "revision": int(group.revision), "member_count": len(selected)}


@frappe.whitelist(allow_guest=True, methods=["POST"])
def archive_group():
    user, body = post_payload()
    checked_keys(body, {"group_id", "revision"})
    old = _group_row(body["group_id"], user, edit=True, lock=True)
    if checked(d.positive_int, body["revision"], maximum=2147483646) != int(old.revision):
        fail("Nhóm đã thay đổi. Vui lòng tải lại.")
    group = frappe.get_doc(GROUP, old.name, for_update=True)
    group.archived = 1
    group.revision = int(old.revision) + 1
    group.save(ignore_permissions=True)
    return {"id": group.name, "archived": True}


@frappe.whitelist(allow_guest=True, methods=["POST"])
def create_event():
    from .event_service import create_event as execute
    return execute()


@frappe.whitelist(allow_guest=True, methods=["GET"])
def list_events(search="", owner="all", page=1, page_size=25, meal_eligible=0):
    from .event_service import list_events as execute
    return execute(search, owner, page, page_size, meal_eligible)


@frappe.whitelist(allow_guest=True, methods=["GET"])
def event_detail(event_id):
    from .event_service import event_detail as execute
    return execute(event_id)


@frappe.whitelist(allow_guest=True, methods=["GET"])
def event_guests(event_id, search="", response="all", page=1, page_size=25,agency_id="",unit_id="",department_id="",position_id="",metadata_status="all"):
    from .event_service import event_guests as execute
    return execute(event_id,search,response,page,page_size,agency_id,unit_id,department_id,position_id,metadata_status)


@frappe.whitelist(allow_guest=True, methods=["GET"])
def event_notices(event_id, page=1, page_size=25,state="all",verification_state="all",search="",start="",end="",milestone="all",date_basis="planned",kind="all",purpose="all"):
    from .event_service import event_notices as execute
    return execute(event_id,page,page_size,state,verification_state,search,start,end,milestone,date_basis,kind,purpose)


@frappe.whitelist(allow_guest=True, methods=["GET"])
def event_notice_logs(event_id,notice_id,page=1,page_size=25,step="all"):
    from .event_service import event_notice_logs as execute
    return execute(event_id,notice_id,page,page_size,step)


@frappe.whitelist(allow_guest=True, methods=["GET"])
def event_audit(event_id, page=1, page_size=25):
    from .event_service import event_audit as execute
    return execute(event_id, page, page_size)


@frappe.whitelist(allow_guest=True, methods=["POST"])
def update_basic():
    from .event_service import update_basic as execute
    return execute()


@frappe.whitelist(allow_guest=True, methods=["POST"])
def respond():
    from .event_service import respond as execute
    return execute()


@frappe.whitelist(allow_guest=True, methods=["GET"])
def download_invitation(event_id):
    from .event_service import download_invitation as execute
    return execute(event_id)


@frappe.whitelist(allow_guest=True, methods=["GET"])
def meal_agencies():
    from .meal_service import meal_agencies as execute
    return execute()


@frappe.whitelist(allow_guest=True, methods=["GET"])
def event_meal_candidates(event_id,search="",page=None,page_size=25,agency_id="",unit_id="",department_id="",position_id="",metadata_status="all"):
    from .meal_service import event_meal_candidates as execute
    return execute(event_id,search,page,page_size,agency_id,unit_id,department_id,position_id,metadata_status)


@frappe.whitelist(allow_guest=True, methods=["POST"])
def create_meals():
    from .meal_service import create_meals as execute
    return execute()


@frappe.whitelist(allow_guest=True, methods=["GET"])
def meal_notice_candidates(event_meal_id):
    from .meal_service import meal_notice_candidates as execute
    return execute(event_meal_id)


@frappe.whitelist(allow_guest=True, methods=["POST"])
def schedule_meal_notices():
    from .meal_service import schedule_meal_notices as execute
    return execute()


@frappe.whitelist(allow_guest=True, methods=["GET"])
def event_meals(event_id,page=1,page_size=25):
    from .meal_service import event_meals as execute
    return execute(event_id,page,page_size)


@frappe.whitelist(allow_guest=True, methods=["POST"])
def retry_notice():
    from .event_notifications import retry_notice as execute
    return execute()


@frappe.whitelist(allow_guest=True, methods=["GET"])
def event_edit_data(event_id):
    from .event_service import event_edit_data as execute
    return execute(event_id)


@frappe.whitelist(allow_guest=True, methods=["POST"])
def update_event():
    from .event_service import update_event as execute
    return execute()


@frappe.whitelist(allow_guest=True, methods=["POST"])
def update_meal_basic():
    from .meal_service import update_meal_basic as execute
    return execute()


@frappe.whitelist(allow_guest=True, methods=["GET"])
def event_meal_notices(event_meal_id,page=1,page_size=25,state="all",verification_state="all",search="",start="",end="",date_basis="planned",kind="all",purpose="all"):
    from .meal_service import event_meal_notices as execute
    return execute(event_meal_id,page,page_size,state,verification_state,search,start,end,date_basis,kind,purpose)


@frappe.whitelist(allow_guest=True, methods=["GET"])
def event_meal_notice_logs(event_meal_id,notice_id,page=1,page_size=25,step="all"):
    from .meal_service import event_meal_notice_logs as execute
    return execute(event_meal_id,notice_id,page,page_size,step)
