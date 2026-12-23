import json
from datetime import date
from hashlib import sha256
from uuid import uuid4

import frappe
from frappe.utils import get_datetime, now_datetime

from food_order_app.conference import access, notifications
from food_order_app.lunch_extensions.vote_auth import require_vote_csrf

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
PERIODS = ("Sáng", "Trưa", "Tối")
CATALOGS = {
    "agency": (AGENCY, ("agency_code", "agency_name", "abbreviation", "active", "notes")),
    "guest": (GUEST, ("guest_code", "full_name", "position", "agency", "phone", "zalo_id",
                     "zalo_verified", "oa_follow", "active", "notes", "zalo_user")),
}
CONFERENCE_FIELDS = ("conference_code", "conference_name", "organizer", "description", "starts_on",
                     "ends_on", "venue", "registration_starts_on", "deadline", "coordinator", "contact", "message", "notes")
INVITE_FIELDS = ("name", "guest", "zalo_user", "guest_name", "position", "agency_name", "agency", "delivery",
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


def _event(conf, action, details, invite=None, **values):
    return _insert(EVENT, conference=conf.name, invitation=invite, action=action,
                   actor=access.actor(), details=frappe.as_json(details), **values)


def _conference(name, lock=False):
    _check(name and frappe.db.exists(CONFERENCE, name), "Không tìm thấy hội nghị.")
    if lock:
        # get_doc(..., for_update=True) is not consistently propagated by every
        # Frappe data path.  The explicit row lock serializes a guest response
        # against closing the conference, so the closure snapshot cannot omit a
        # response that was accepted by the API.
        frappe.db.sql(f"SELECT name FROM `tab{CONFERENCE}` WHERE name = %s FOR UPDATE", (name,))
    return frappe.get_doc(CONFERENCE, name, for_update=lock)


def _state(conf):
    if conf.status == OPEN:
        now = now_datetime()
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
    return [dict(creation=row.creation, actor=_display_actor(row.actor),
                 **{key: value for key, value in _data(row.details, {}).items()
                    if key in ("before", "after", "source", "note")}) for row in rows]


def _display_actor(actor):
    if actor and actor.startswith("Zalo: "):
        return actor.removeprefix("Zalo: ").rsplit(" (", 1)[0]
    return (frappe.db.get_value("User", actor, "full_name") or "Quản trị") if actor else "—"


def _public_event(event):
    data = _data(event.details, {})
    if data.get("transport"):
        data = {key: data.get(key) for key in ("recipient", "transport", "kind")}
    elif event.action == "Lưu danh sách chốt":
        data = {"summary": data.get("summary", {})}
    return dict(event, actor=_display_actor(event.actor), details=data)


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
    totals = {"invited": len(invites), "yes": 0, "no": 0, "pending": 0, "partial": 0, "incomplete": 0}
    meal_counts = [dict(meal, quantity=0) for meal in meals]
    for invite in invites:
        answers = invite["answers"]
        totals[response_group(answers, meals)] += 1
        totals["incomplete"] += int(not all(meal["name"] in answers for meal in meals))
        for meal in meal_counts:
            meal["quantity"] += int(answers.get(meal["name"]) == "yes")
    replied = len(invites) - totals["pending"]
    return dict(totals=totals, meals=meal_counts, response_rate=round(100 * replied / len(invites), 1) if invites else 0)


@frappe.whitelist(allow_guest=True, methods=["GET"])
def capabilities():
    access.no_store()
    return access.capabilities(access.principal())


@frappe.whitelist(allow_guest=True, methods=["GET"])
def catalog(kind):
    access.no_store()
    access.check_management("office")
    _check(kind in CATALOGS, "Danh mục không hợp lệ.")
    table, fields = CATALOGS[kind]
    return frappe.get_all(table, fields=("name", *fields), order_by=f"{fields[1]} asc")


def _save_catalog(kind, values, name=None):
    _check(kind in CATALOGS, "Danh mục không hợp lệ.")
    table, fields = CATALOGS[kind]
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
def conferences():
    access.no_store()
    access.check_management("kitchen")
    rows = frappe.get_all(CONFERENCE, fields=("name", *CONFERENCE_FIELDS, "status"),
                          order_by="starts_on desc, name")
    from food_order_app.conference.demo import visible_in_presentation

    rows = [row for row in rows if visible_in_presentation(row)]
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


@frappe.whitelist(allow_guest=True, methods=["GET"])
def detail(name):
    access.no_store()
    user = access.check_management("kitchen")
    return _detail(_conference(name), access.capabilities(user)["office"])


def _detail(conf, office):
    meals = _meals(conf)
    invites = [dict(row, answers=_data(row.answers, {})) for row in _invites(conf)]
    events = frappe.get_all(EVENT, filters={"conference": conf.name},
                            fields=("action", "actor", "creation", "details", "invitation"),
                            order_by="creation desc, name") if office else []
    return dict(name=conf.name, **{field: conf.get(field) for field in CONFERENCE_FIELDS},
                status=_state(conf), invites=invites, meals=meals, summary=_summary(meals, invites),
                events=[_public_event(event) for event in events],
                can_notify=bool(office and notifications.transport_mode()),
                closure=_data(conf.closure, {}), service=_data(conf.service, {}),
                tracking_url=access.auth_path(conf.name))


def _meal_date(value):
    try:
        parsed = date.fromisoformat(str(value))
    except ValueError:
        frappe.throw("Ngày bữa ăn không hợp lệ.")
    return parsed.isoformat()


@frappe.whitelist(allow_guest=True, methods=["POST"])
def save_conference(values, name=None):
    access.check_management("office", mutation=True)
    values = frappe.parse_json(values)
    conf = _conference(name, True) if name else frappe.new_doc(CONFERENCE)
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
           dict(meals=_meals(conf), title=conf.conference_name))
    if "zalo_users" in values:
        _add_guests(conf, values["zalo_users"])
    return conf.name


def _add_guests(conf, names):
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
        invite = _insert(INVITE, conference=conf.name, zalo_user=user.name, invitation_key=key,
                guest_name=access.name_of(user), position=user.official_name, agency_name=user.department,
                delivery="Chưa gửi")
        _event(conf, "Thêm khách mời", dict(guest_name=invite.guest_name), invite.name)
        added += 1
    return added


@frappe.whitelist(allow_guest=True, methods=["GET"])
def zalo_users():
    access.no_store()
    access.check_management("office")
    from food_order_app.conference.demo import allowed_presentation_guest, visible_guest

    users = frappe.get_all(access.MAP, fields=access.PROFILE, or_filters={"is_active": 1, "oa_follower": 1},
                           order_by="real_name, full_name, name")
    return [dict(name=user.name, full_name=access.name_of(user), position=user.official_name,
                 agency_name=user.department) for user in users if access.eligible(user) and visible_guest(user)
            and (not frappe.flags.vptutq_presentation or allowed_presentation_guest(user))]


@frappe.whitelist(allow_guest=True, methods=["POST"])
def add_guests(conference, guests):
    access.check_management("office", mutation=True)
    return _add_guests(_conference(conference, True), frappe.parse_json(guests))


def _invitation(conf, name):
    _check(name and frappe.db.exists(INVITE, {"name": name, "conference": conf.name}),
           "Không tìm thấy khách mời trong hội nghị.")
    return frappe.get_doc(INVITE, name, for_update=True)


@frappe.whitelist(allow_guest=True, methods=["POST"])
def remove_guest(conference, invitation):
    access.check_management("office", mutation=True)
    conf = _conference(conference, True)
    invite = _invitation(conf, invitation)
    _check(_state(conf) in INVITABLE and invite.delivery == "Chưa gửi" and not invite.answers,
           "Chỉ xóa được khách chưa gửi thông báo và chưa phản hồi.")
    additions = frappe.get_all(EVENT, filters={"conference": conf.name, "invitation": invite.name,
                                               "action": "Thêm khách mời"}, pluck="name")
    for event in additions:
        frappe.db.set_value(EVENT, event, "invitation", None, update_modified=False)
    _event(conf, "Xóa khỏi danh sách mời", dict(guest_name=invite.guest_name))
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
    access.check_management("office")
    conf = _conference(conference)
    row = frappe.db.get_value(INVITE, {"name": invitation, "conference": conf.name},
                              ("guest_name",), as_dict=True)
    _check(row, "Không tìm thấy khách mời trong hội nghị.")
    return _message(conf, row.guest_name)


@frappe.whitelist(allow_guest=True, methods=["POST"])
def send(conference, invitations=None, mode="all", expected_count=None):
    access.check_management("office", mutation=True)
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
            conf, access.profile(invite.zalo_user), invite.guest_name,
            lambda link: _message(conf, invite.guest_name, link), invite.name, kind=mode, transport=transport,
        )
        invite.db_set("delivery", status)
        counts[status] += 1
    return counts


@frappe.whitelist(allow_guest=True, methods=["POST"])
def send_tracking(conference, expected_count=None):
    access.check_management("office", mutation=True)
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


def _save_answers(conf, invite, answers, source, note="", *, replace_answers=False):
    valid = {meal.name for meal in conf.meals}
    _check(isinstance(answers, dict) and answers and answers.keys() <= valid
           and all(value in ("yes", "no") for value in answers.values()), "Chọn xác nhận cho ít nhất một bữa ăn.")
    before = _data(invite.answers, {})
    if not replace_answers:
        answers = {**before, **answers}
    if before == answers:
        return False
    _event(conf, "Ghi nhận phản hồi", dict(before=before, after=answers,
                                          source=source, note=note, guest_name=invite.guest_name,
                                          meals=_meals(conf)), invite.name)
    invite.update(dict(answers=frappe.as_json(answers), responded_on=now_datetime(),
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
    _require(name or permissions["kitchen"])
    registration = frappe.db.get_value(INVITE, name, ("answers", "responded_on"), as_dict=True) if name else None
    status = _state(conf)
    return dict(name=conf.name, conference_name=conf.conference_name, starts_on=conf.starts_on,
                ends_on=conf.ends_on, description=conf.description, venue=conf.venue,
                organizer_name=frappe.db.get_value(AGENCY, conf.organizer, "agency_name") if conf.organizer else None,
                registration_starts_on=conf.registration_starts_on, deadline=conf.deadline,
                coordinator=conf.coordinator, contact=conf.contact,
                person=access.name_of(user) if user else _display_actor(frappe.session.user),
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
    access.check_management("office", mutation=True)
    conf = _conference(conference, True)
    _check(_state(conf) in (OPEN, EXPIRED), "Hội nghị chưa mở hoặc danh sách đã khóa.")
    _check(source in ("Điện thoại", "Văn bản", "Trực tiếp", "Khác") and str(note or "").strip(),
           "Chọn nguồn xác nhận và nhập ghi chú.")
    _save_answers(conf, _invitation(conf, invitation), frappe.parse_json(answers), source, note.strip())


@frappe.whitelist(allow_guest=True, methods=["POST"])
def transition(conference, action, note="", accept_pending=False, deadline=None):
    user = access.check_management("office", mutation=True)
    conf = _conference(conference, True)
    status = _state(conf)
    if action == "open":
        _check(status == DRAFT and get_datetime(conf.deadline) > now_datetime(),
               "Chỉ mở lấy ý kiến cho bản nháp còn hạn xác nhận.")
        conf.status = OPEN
    elif action == "close":
        _check(status in (SCHEDULED, OPEN, EXPIRED), "Hội nghị chưa ở trạng thái có thể chốt.")
        # A locking read is required after taking the conference row lock.  In
        # MariaDB's repeatable-read mode a normal select may retain the older
        # request snapshot from before a competing response committed.
        invites = [dict(row, answers=_data(row.answers, {})) for row in _invites(conf, lock=True)]
        summary = _summary(_meals(conf), invites)
        _check(str(accept_pending).lower() in ("true", "1")
               or not summary["totals"]["incomplete"],
               "Vẫn còn khách chưa phản hồi đủ. Xác nhận để tiếp tục chốt.")
        conf.status = CLOSED
        conf.closed_by = None if user else frappe.session.user
        conf.closed_by_zalo = user.name if user else None
        conf.closed_on = now_datetime()
        snapshot = dict(summary=summary, invites=invites, closed_by=access.actor(), closed_on=conf.closed_on)
        conf.closure = frappe.as_json(snapshot)
        conf.service = None
        _event(conf, "Lưu danh sách chốt", snapshot)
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
        _check(status in (*INVITABLE, EXPIRED) and str(note or "").strip(), "Nhập lý do hủy hội nghị.")
        conf.status = CANCELLED
    else:
        frappe.throw("Thao tác không hợp lệ.")
    conf.save(ignore_permissions=True)
    _event(conf, "Đổi trạng thái", dict(before=status, after=conf.status, note=note, deadline=conf.deadline))
    return _state(conf)


SERVICE_STATES = ("Chờ phục vụ", "Đang chuẩn bị", "Đã phục vụ")
STATE_LABELS = {OPEN: "Đang mở đăng ký", EXPIRED: "Đã hết hạn đăng ký", CANCELLED: "Đã hủy"}


@frappe.whitelist(allow_guest=True, methods=["GET"])
def service_plan(start=None, end=None, conference=None, period=None, venue=None, status=None, forecast=False):
    access.no_store()
    access.check_management("kitchen")
    rows = []
    forecast = str(forecast).lower() in ("true", "1")
    filters = {"status": ["in", (CLOSED, DONE, OPEN) if forecast else (CLOSED, DONE)]}
    if conference:
        filters["name"] = conference
    from food_order_app.conference.demo import visible_in_presentation

    for conf in frappe.get_all(CONFERENCE, filters=filters,
                               fields=["name", "conference_name", "coordinator", "closure", "service", "status",
                                       "deadline", "registration_starts_on", "conference_code", "notes"]):
        if not conference and not visible_in_presentation(conf):
            continue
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
    return sorted(rows, key=lambda row: (row["meal_date"], PERIODS.index(row["meal_period"])))


@frappe.whitelist(allow_guest=True, methods=["POST"])
def update_service(conference, meal, status, note=""):
    access.check_management("kitchen", mutation=True)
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
        session_filters = {}
        if frappe.flags.vptutq_presentation:
            from food_order_app.demo_fixtures import SESSION_NAMES

            session_filters["session_name"] = ["in", list(SESSION_NAMES.values())]
        sessions = {row.name: str(row.date) for row in frappe.get_all("Lunch Session", filters=session_filters,
                                                                    fields=["name", "date"])}
        orders = frappe.get_all("Lunch Order", filters={"is_active": 1, "session": ["in", list(sessions)]}, fields=["session"])
        for order in orders:
            day = sessions.get(order.session)
            if day and (not start or day >= start) and (not end or day <= end):
                key = (day, "Cơm hằng ngày" if breakdown else "")
                totals.setdefault(key, dict(daily=0, conference=0, conferences={}))["daily"] += 1
    return [dict(date=day, period=meal, **values, total=values["daily"] + values["conference"])
            for (day, meal), values in sorted(totals.items(), key=lambda item: (
                item[0][0], PERIODS.index(item[0][1]) if item[0][1] in PERIODS else -1))]
