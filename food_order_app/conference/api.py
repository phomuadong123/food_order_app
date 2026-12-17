import hashlib
import json
import secrets
from datetime import timedelta

import frappe
from frappe.utils import get_datetime, get_url, now_datetime

AGENCY = "Conference Agency"
GUEST = "Conference Guest"
CONFERENCE = "Meal Conference"
INVITE = "Conference Invitation"
EVENT = "Conference Event"
OFFICE = "Conference Office"
KITCHEN = "Conference Kitchen"
DRAFT = "Bản nháp"
OPEN = "Đang lấy ý kiến"
EXPIRED = "Hết hạn lấy ý kiến"
CLOSED = "Đã chốt"
DONE = "Hoàn thành"
CANCELLED = "Đã huỷ"
PERIODS = ("Sáng", "Trưa", "Tối")
MOCKED = "Đã gửi giả lập"
UNLINKED = "Chưa liên kết"
FAILED = "Gửi giả lập thất bại"
CATALOGS = {
    "agency": (AGENCY, ("agency_code", "agency_name", "abbreviation", "active", "notes")),
    "guest": (GUEST, ("guest_code", "full_name", "position", "agency", "phone", "zalo_id",
                     "zalo_verified", "oa_follow", "active", "notes")),
}
CONFERENCE_FIELDS = ("conference_code", "conference_name", "organizer", "description", "starts_on",
                     "ends_on", "venue", "deadline", "coordinator", "contact", "message", "notes")
INVITE_FIELDS = ("name", "guest", "guest_name", "position", "agency_name", "agency", "delivery",
                 "answers", "responded_on", "response_source", "response_note")


def _office():
    return bool({OFFICE, "System Manager"} & set(frappe.get_roles()))


def _kitchen():
    return _office() or KITCHEN in frappe.get_roles()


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


def _event(conf, action, details, invite=None):
    _insert(EVENT, conference=conf.name, invitation=invite, action=action,
            actor=frappe.session.user, details=frappe.as_json(details))


def _conference(name, lock=False):
    _check(name and frappe.db.exists(CONFERENCE, name), "Không tìm thấy hội nghị.")
    return frappe.get_doc(CONFERENCE, name, for_update=lock)


def _state(conf):
    if conf.status == OPEN and get_datetime(conf.deadline) <= now_datetime():
        return EXPIRED
    return conf.status


def _meal(row):
    return dict(name=row.name, meal_date=row.meal_date, meal_period=row.meal_period, venue=row.venue)


def _invites(conf):
    return frappe.get_all(INVITE, filters={"conference": conf.name}, fields=INVITE_FIELDS,
                          order_by="agency_name, guest_name, name")


def _summary(meals, invites):
    totals = {"invited": len(invites), "yes": 0, "no": 0, "pending": 0, "partial": 0}
    meal_counts = [dict(meal, quantity=0) for meal in meals]
    for invite in invites:
        answers = invite["answers"]
        values = [answers.get(meal["name"]) for meal in meals]
        if "yes" in values:
            totals["yes"] += 1
        elif all(value == "no" for value in values):
            totals["no"] += 1
        else:
            totals["pending"] += 1
        totals["partial"] += int(any(values) and not all(values))
        for meal in meal_counts:
            meal["quantity"] += int(answers.get(meal["name"]) == "yes")
    return dict(totals=totals, meals=meal_counts)


@frappe.whitelist()
def capabilities():
    return dict(office=_office(), kitchen=_kitchen())


@frappe.whitelist()
def catalog(kind):
    _require(_office())
    _check(kind in CATALOGS, "Danh mục không hợp lệ.")
    table, fields = CATALOGS[kind]
    return frappe.get_all(table, fields=("name", *fields), order_by=f"{fields[1]} asc")


def _save_catalog(kind, values, name=None):
    _check(kind in CATALOGS, "Danh mục không hợp lệ.")
    table, fields = CATALOGS[kind]
    doc = frappe.get_doc(table, name, for_update=True) if name else frappe.new_doc(table)
    for field in fields:
        if field in values:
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
    for field in fields:
        if doc.meta.get_field(field).unique and doc.get(field):
            existing = frappe.db.get_value(table, {field: doc.get(field)}, "name")
            _check(not existing or existing == doc.name,
                   f"Dữ liệu trùng tại trường {doc.meta.get_field(field).label}.")
    return doc.save(ignore_permissions=True).name


@frappe.whitelist(methods=["POST"])
def save_catalog(kind, values, name=None):
    _require(_office())
    return _save_catalog(kind, frappe.parse_json(values), name)


@frappe.whitelist()
def conferences():
    _require(_office())
    rows = frappe.get_all(CONFERENCE, fields=("name", *CONFERENCE_FIELDS, "status"),
                          order_by="starts_on desc, name")
    for row in rows:
        row.status = _state(row)
    return rows


@frappe.whitelist()
def detail(name):
    _require(_office())
    conf = _conference(name)
    meals = [_meal(row) for row in conf.meals]
    invites = [dict(row, answers=_data(row.answers, {})) for row in _invites(conf)]
    events = frappe.get_all(EVENT, filters={"conference": conf.name},
                            fields=("action", "actor", "creation", "details", "invitation"),
                            order_by="creation desc, name")
    return dict(name=conf.name, **{field: conf.get(field) for field in CONFERENCE_FIELDS},
                status=_state(conf), invites=invites, meals=meals, summary=_summary(meals, invites),
                events=[dict(event, details=_data(event.details, {})) for event in events],
                closure=_data(conf.closure, {}))


@frappe.whitelist(methods=["POST"])
def save_conference(values, name=None):
    _require(_office())
    values = frappe.parse_json(values)
    conf = _conference(name, True) if name else frappe.new_doc(CONFERENCE)
    _check(not name or conf.status == DRAFT, "Chỉ chỉnh sửa nội dung hội nghị ở trạng thái bản nháp.")
    for field in CONFERENCE_FIELDS:
        conf.set(field, values.get(field))
    _check(conf.starts_on and conf.ends_on and conf.deadline, "Nhập thời gian và hạn xác nhận.")
    _check(get_datetime(conf.starts_on) <= get_datetime(conf.ends_on), "Thời gian kết thúc không hợp lệ.")
    meals = values.get("meals") or []
    _check(bool(meals), "Thêm ít nhất một bữa ăn.")
    meal_keys = set()
    conf.set("meals", [])
    for meal in meals:
        key = (meal.get("meal_date"), meal.get("meal_period"))
        _check(key[0] and key[1] in PERIODS and key not in meal_keys, "Kiểm tra ngày, bữa ăn và các dòng trùng.")
        meal_keys.add(key)
        conf.append("meals", dict(meal_date=key[0], meal_period=key[1], venue=meal.get("venue")))
    return conf.save(ignore_permissions=True).name


def _add_guests(conf, names):
    _check(_state(conf) in (DRAFT, OPEN), "Danh sách khách mời đã khóa.")
    added = 0
    for name in dict.fromkeys(names):
        guest = frappe.get_doc(GUEST, name)
        _check(guest.active, f"Khách mời {guest.full_name} đã ngừng sử dụng.")
        key = f"{conf.name}:{guest.name}"
        if frappe.db.exists(INVITE, {"invitation_key": key}):
            continue
        _insert(INVITE, conference=conf.name, guest=guest.name, invitation_key=key,
                guest_name=guest.full_name, position=guest.position, agency=guest.agency,
                agency_name=frappe.db.get_value(AGENCY, guest.agency, "agency_name"),
                delivery="Chưa gửi")
        added += 1
    return added


@frappe.whitelist(methods=["POST"])
def add_guests(conference, guests):
    _require(_office())
    return _add_guests(_conference(conference, True), frappe.parse_json(guests))


def _invitation(conf, name):
    _check(name and frappe.db.exists(INVITE, {"name": name, "conference": conf.name}),
           "Không tìm thấy khách mời trong hội nghị.")
    return frappe.get_doc(INVITE, name, for_update=True)


@frappe.whitelist(methods=["POST"])
def remove_guest(conference, invitation):
    _require(_office())
    conf = _conference(conference, True)
    invite = _invitation(conf, invitation)
    _check(_state(conf) in (DRAFT, OPEN) and invite.delivery == "Chưa gửi" and not invite.answers,
           "Chỉ xóa được khách chưa gửi thông báo và chưa phản hồi.")
    frappe.delete_doc(INVITE, invite.name, ignore_permissions=True)


def _message(conf, invite):
    meals = "; ".join(f"{row.meal_period} {row.meal_date} tại {row.venue}" for row in conf.meals)
    body = conf.message or ("Văn phòng Tỉnh uỷ tỉnh Tuyên Quang trân trọng đề nghị Ông/Bà "
                            "xác nhận tham gia cơm hội nghị theo đường dẫn bên dưới.")
    return (f"Kính gửi Ông/Bà {invite.guest_name},\n\n{body}\n\n"
            f"Hội nghị: {conf.conference_name}\nThời gian: {conf.starts_on} đến {conf.ends_on}\n"
            f"Địa điểm: {conf.venue}\nBữa ăn: {meals}\nHạn xác nhận: {conf.deadline}\n\nTrân trọng!")


@frappe.whitelist()
def preview(conference, invitation):
    _require(_office())
    conf = _conference(conference)
    row = frappe.db.get_value(INVITE, {"name": invitation, "conference": conf.name},
                              ("guest_name",), as_dict=True)
    _check(row, "Không tìm thấy khách mời trong hội nghị.")
    return _message(conf, row)


def _digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


@frappe.whitelist(methods=["POST"])
def send(conference, invitations=None, mode="all"):
    _require(_office())
    _check(frappe.conf.get("vptutq_demo") and frappe.local.site == "vptutq.localhost",
           "Chưa cấu hình gửi Zalo cho site này.")
    conf = _conference(conference, True)
    _check(_state(conf) == OPEN, "Hội nghị chưa mở lấy ý kiến hoặc đã hết hạn.")
    _check(mode in ("all", "selected", "pending", "new"), "Phạm vi gửi không hợp lệ.")
    selected = set(frappe.parse_json(invitations) or [])
    counts = {MOCKED: 0, UNLINKED: 0, FAILED: 0}
    for row in _invites(conf):
        if mode == "selected" and row.name not in selected:
            continue
        if mode == "pending" and len(_data(row.answers, {})) == len(conf.meals):
            continue
        if mode == "new" and row.delivery != "Chưa gửi":
            continue
        invite = _invitation(conf, row.name)
        zalo_id, verified, active = frappe.db.get_value(GUEST, invite.guest,
                                                      ("zalo_id", "zalo_verified", "active"))
        link = ""
        if not (zalo_id and verified and active):
            status = UNLINKED
        elif zalo_id.startswith("demo-fail-"):
            status = FAILED
        else:
            status = MOCKED
            previous = frappe.get_all(EVENT, filters={"invitation": invite.name, "action": MOCKED},
                                      fields=["details"], order_by="creation desc", limit=1)
            if previous and invite.token_until and get_datetime(invite.token_until) > now_datetime():
                link = _data(previous[0].details, {}).get("link", "")
            if not link:
                token = secrets.token_urlsafe(32)
                invite.token_digest = _digest(token)
                link = f"{get_url().rstrip('/')}/xac-nhan-com-hoi-nghi#{token}"
            invite.token_until = get_datetime(conf.deadline) + timedelta(days=30)
        invite.delivery = status
        invite.save(ignore_permissions=True)
        _event(conf, status, dict(recipient=invite.guest_name, message=_message(conf, invite),
                                  link=link, transport="mock"), invite.name)
        counts[status] += 1
    return counts


def _public_invite(token, lock=False):
    _check(isinstance(token, str) and len(token) == 43, "Đường dẫn xác nhận không hợp lệ.")
    digest = _digest(token)
    row = frappe.db.get_value(INVITE, {"token_digest": digest}, ("name", "conference"), as_dict=True)
    _check(row, "Đường dẫn xác nhận không hợp lệ.")
    conf = _conference(row.conference, lock)
    invite = _invitation(conf, row.name) if lock else frappe.get_doc(INVITE, row.name)
    _check(invite.token_digest == digest and invite.token_until
           and get_datetime(invite.token_until) > now_datetime(), "Đường dẫn xác nhận đã hết hiệu lực.")
    return conf, invite


def _save_answers(conf, invite, answers, source, note=""):
    valid = {meal.name for meal in conf.meals}
    _check(isinstance(answers, dict) and set(answers) == valid
           and all(value in ("yes", "no") for value in answers.values()), "Chọn xác nhận cho từng bữa ăn.")
    _event(conf, "Ghi nhận phản hồi", dict(before=_data(invite.answers, {}), after=answers,
                                          source=source, note=note), invite.name)
    invite.update(dict(answers=frappe.as_json(answers), responded_on=now_datetime(),
                       response_source=source, response_note=note))
    invite.save(ignore_permissions=True)


@frappe.whitelist(allow_guest=True, methods=["POST"])
def guest_response(token, answers=None):
    frappe.local.response["headers"] = {
        **(frappe.local.response.get("headers") or {}), "Cache-Control": "no-store"
    }
    conf, invite = _public_invite(token, lock=answers is not None)
    editable = _state(conf) == OPEN
    if answers is not None:
        _check(editable, "Hội nghị đã hết hạn xác nhận hoặc đã chốt.")
        _save_answers(conf, invite, frappe.parse_json(answers), "Khách tự xác nhận")
    return dict(conference=conf.conference_name, starts_on=conf.starts_on, ends_on=conf.ends_on,
                venue=conf.venue, deadline=conf.deadline, coordinator=conf.coordinator, contact=conf.contact,
                guest_name=invite.guest_name, position=invite.position, agency_name=invite.agency_name,
                meals=[_meal(row) for row in conf.meals], answers=_data(invite.answers, {}),
                editable=editable, status=_state(conf))


@frappe.whitelist(methods=["POST"])
def record_response(conference, invitation, answers, source, note):
    _require(_office())
    conf = _conference(conference, True)
    _check(_state(conf) in (OPEN, EXPIRED), "Hội nghị chưa mở hoặc danh sách đã khóa.")
    _check(source in ("Điện thoại", "Văn bản", "Trực tiếp", "Khác") and str(note or "").strip(),
           "Chọn nguồn xác nhận và nhập ghi chú.")
    _save_answers(conf, _invitation(conf, invitation), frappe.parse_json(answers), source, note.strip())


@frappe.whitelist(methods=["POST"])
def transition(conference, action, note="", accept_pending=False, deadline=None):
    _require(_office())
    conf = _conference(conference, True)
    status = _state(conf)
    if action == "open":
        _check(status == DRAFT and get_datetime(conf.deadline) > now_datetime(),
               "Chỉ mở lấy ý kiến cho bản nháp còn hạn xác nhận.")
        conf.status = OPEN
    elif action == "close":
        _check(status in (OPEN, EXPIRED), "Hội nghị chưa ở trạng thái có thể chốt.")
        invites = [dict(row, answers=_data(row.answers, {})) for row in _invites(conf)]
        summary = _summary([_meal(row) for row in conf.meals], invites)
        _check(str(accept_pending).lower() in ("true", "1")
               or not (summary["totals"]["pending"] or summary["totals"]["partial"]),
               "Vẫn còn khách chưa phản hồi đủ. Xác nhận để tiếp tục chốt.")
        conf.status = CLOSED
        conf.closed_by = frappe.session.user
        conf.closed_on = now_datetime()
        snapshot = dict(summary=summary, invites=invites, closed_by=conf.closed_by, closed_on=conf.closed_on)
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
            for row in _invites(conf):
                invite = _invitation(conf, row.name)
                if invite.token_until and get_datetime(invite.token_until) > now_datetime():
                    invite.db_set("token_until", new_deadline + timedelta(days=30))
        _check(get_datetime(conf.deadline) > now_datetime(), "Nhập hạn xác nhận mới để mở lại hội nghị.")
        conf.status = OPEN
    elif action == "complete":
        _check(status == CLOSED and all(_data(conf.service, {}).get(row.name, {}).get("status")
                                       == "Đã phục vụ" for row in conf.meals),
               "Cập nhật tất cả bữa ăn đã phục vụ trước khi hoàn thành.")
        conf.status = DONE
    elif action == "cancel":
        _check(status in (DRAFT, OPEN, EXPIRED) and str(note or "").strip(), "Nhập lý do hủy hội nghị.")
        conf.status = CANCELLED
    else:
        frappe.throw("Thao tác không hợp lệ.")
    conf.save(ignore_permissions=True)
    _event(conf, "Đổi trạng thái", dict(before=status, after=conf.status, note=note, deadline=conf.deadline))
    return _state(conf)


SERVICE_STATES = ("Chờ phục vụ", "Đang chuẩn bị", "Đã phục vụ")


@frappe.whitelist()
def service_plan():
    _require(_kitchen())
    rows = []
    for conf in frappe.get_all(CONFERENCE, filters={"status": ["in", (CLOSED, DONE)]},
                              fields=["name", "conference_name", "coordinator", "closure", "service", "status"]):
        service = _data(conf.service, {})
        for meal in _data(conf.closure, {}).get("summary", {}).get("meals", []):
            rows.append(dict(meal, conference=conf.name, conference_name=conf.conference_name,
                             coordinator=conf.coordinator, conference_status=conf.status,
                             status=service.get(meal["name"], {}).get("status", SERVICE_STATES[0]),
                             note=service.get(meal["name"], {}).get("note", "")))
    return sorted(rows, key=lambda row: (row["meal_date"], PERIODS.index(row["meal_period"])))


@frappe.whitelist(methods=["POST"])
def update_service(conference, meal, status, note=""):
    _require(_kitchen())
    conf = _conference(conference, True)
    _check(conf.status == CLOSED and meal in {row.name for row in conf.meals} and status in SERVICE_STATES,
           "Không thể cập nhật bữa ăn này.")
    values = _data(conf.service, {})
    before = values.get(meal, {})
    _check(SERVICE_STATES.index(status) >= SERVICE_STATES.index(before.get("status", SERVICE_STATES[0])),
           "Trạng thái phục vụ chỉ được chuyển tiến.")
    values[meal] = dict(status=status, note=note)
    conf.db_set("service", frappe.as_json(values))
    _event(conf, "Cập nhật phục vụ", dict(meal=meal, before=before, after=values[meal]))


@frappe.whitelist()
def daily_totals():
    _require(_kitchen())
    totals = {}
    for row in service_plan():
        totals.setdefault(str(row["meal_date"]), dict(daily=0, conference=0))["conference"] += row["quantity"]
    orders = frappe.get_all("Lunch Order", filters={"is_active": 1}, fields=["session"])
    sessions = {row.name: str(row.date) for row in frappe.get_all("Lunch Session", fields=["name", "date"])}
    for order in orders:
        day = sessions.get(order.session)
        if day:
            totals.setdefault(day, dict(daily=0, conference=0))["daily"] += 1
    return [dict(date=day, **values, total=values["daily"] + values["conference"])
            for day, values in sorted(totals.items())]
