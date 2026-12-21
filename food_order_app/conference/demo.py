import os
import re
from datetime import timedelta
from urllib.parse import urlencode

import frappe
from frappe.utils import now_datetime

from food_order_app.branding import SHORT, TITLE
from food_order_app.conference import access, api, notifications
from food_order_app.lunch_extensions import vote_auth

OFFICE_USER = "vanphong@vptutq.example"
KITCHEN_USER = "bep@vptutq.example"
GUEST_USER = "daibieu@vptutq.example"
DAILY_USERS = [f"datcom{index}@vptutq.example" for index in range(1, 4)]
DEMO_IDENTITIES = {
    "admin": "vptutq-demo-vanphong",
    "kitchen": "vptutq-demo-bep",
    "guest": "demo-verified-KM01",
    "uninvited": "vptutq-demo-datcom3",
}
DEMO_CODE = "HN05"
TEST_NOTE = "vptutq-conference-e2e"
DEMO_ACCOUNTS = {"admin": OFFICE_USER, "kitchen": KITCHEN_USER,
                 "guest": GUEST_USER, "uninvited": DAILY_USERS[-1]}
PRESENTATION_NAMES = {
    DEMO_IDENTITIES["admin"]: "Cán bộ Văn phòng",
    DEMO_IDENTITIES["kitchen"]: "Phụ trách nhà ăn",
    DEMO_IDENTITIES["guest"]: "Đại biểu Văn phòng",
}
PRESENTATION_GUESTS = (
    ("vptutq-tn-phuong", "Nguyễn Thanh Phương", "Chuyên viên", "Phòng Tổng hợp"),
    ("vptutq-tn-minh", "Trần Đức Minh", "Chuyên viên", "Phòng Hành chính"),
    ("vptutq-tn-linh", "Lê Thùy Linh", "Chuyên viên", "Phòng Quản trị"),
)


def demo_site():
    return frappe.local.site == "vptutq.localhost" and frappe.conf.get("vptutq_demo") is True


def conference_demo_request():
    request = getattr(frappe.local, "request", None)
    return bool(
        demo_site() and os.environ.get("VPTUTQ_LOCAL_CONFERENCE_DEMO") == "1"
        and frappe.conf.get("host_name") == notifications.MOCK_ORIGIN
        and request and request.host.lower() in {"localhost", "127.0.0.1", "localhost:8085", "127.0.0.1:8085"}
    )


def visible_in_presentation(row):
    if not demo_site():
        return True
    if row.notes == TEST_NOTE:
        return False
    if frappe.flags.vptutq_presentation:
        from food_order_app.demo_access import CONFERENCE_CODES

        return row.conference_code in CONFERENCE_CODES or row.conference_code.startswith("TN-")
    code = row.conference_code or ""
    return not (re.fullmatch(r"HN0[1-6]", code) or
                re.fullmatch(r"SMOKE-ZALO-[0-9a-f]{8}|SMOKE-(?:REOPEN-)?[0-9]{12}", code))


def presentation_name(user):
    if demo_site():
        return PRESENTATION_NAMES.get(user.zalo_id)


def visible_guest(user):
    if not demo_site() or user.zalo_id in PRESENTATION_NAMES:
        return True
    return not user.zalo_id.startswith(("demo-verified-KM", "demo-fail-KM", "vptutq-demo-datcom"))


def allowed_presentation_guest(user):
    return user.zalo_id in PRESENTATION_NAMES or user.zalo_id in {row[0] for row in PRESENTATION_GUESTS}


@frappe.whitelist(methods=["GET"])
def open_conference(identity=None, page=None, conference=None):
    if not conference_demo_request():
        frappe.throw("Đường dẫn chỉ có trên site demo localhost.", frappe.PermissionError)
    if identity is None:
        identity = next((key for key, account in DEMO_ACCOUNTS.items() if account == frappe.session.user), None)
    api._require(identity in DEMO_ACCOUNTS and frappe.session.user == DEMO_ACCOUNTS[identity])
    zalo_id = DEMO_IDENTITIES[identity]
    user = frappe.db.get_value(access.MAP, {"zalo_id": zalo_id}, "name") if zalo_id else None
    api._require(access.eligible(access.profile(user)))
    if page == "vote" and not conference:
        conference = frappe.db.get_value(api.CONFERENCE, {"conference_code": DEMO_CODE}, "name")
    if page == "vote":
        api._check(conference, "Chưa có phiên Vote mẫu.")
    vote_auth.establish_from_legacy_callback(None, user, conference=True, local_demo=True)
    return access.redirect(access.target(conference, page))


@frappe.whitelist(allow_guest=True, methods=["POST"])
def redeem_message(ticket):
    access.no_store()
    if not conference_demo_request():
        api._require(False)
    notifications.require_mock()
    user, conference = notifications.ticket_recipient(ticket)
    api._require(user)
    vote_auth.establish_from_legacy_callback(None, user.name, conference=True, local_demo=True)
    return access.target(conference)


def _ensure(doctype, filters, **values):
    name = frappe.db.exists(doctype, filters)
    if name:
        return frappe.get_doc(doctype, name)
    return api._insert(doctype, **values)


def _remove_e2e_conferences():
    names = frappe.get_all(api.CONFERENCE, filters={"notes": TEST_NOTE}, pluck="name")
    for name in names:
        for event in frappe.get_all(api.EVENT, filters={"conference": name}, pluck="name"):
            frappe.delete_doc(api.EVENT, event, ignore_permissions=True)
        for invite in frappe.get_all(api.INVITE, filters={"conference": name}, pluck="name"):
            frappe.delete_doc(api.INVITE, invite, ignore_permissions=True)
        frappe.delete_doc(api.CONFERENCE, name, ignore_permissions=True)
    return {"removed": len(names)}


@frappe.whitelist(allow_guest=True, methods=["POST"])
def cleanup_e2e():
    """Delete only local browser-test conferences, never presentation fixtures."""
    if not conference_demo_request() or frappe.session.user != OFFICE_USER:
        api._require(False)
    vote_auth.require_vote_csrf()
    principal = vote_auth.get_current_vote_principal(required=True, conference=True)
    api._require(access.role(access.profile(principal.zalo_user)) == "Admin")
    return _remove_e2e_conferences()


def cleanup_e2e_records():
    """Bench-only recovery for an interrupted local conference browser test."""
    if not demo_site() or frappe.session.user != "Administrator" or getattr(frappe.local, "request", None):
        api._require(False)
    return _remove_e2e_conferences()


def install_roles():
    for role in (api.OFFICE, api.KITCHEN):
        _ensure("Role", role, role_name=role, desk_access=1)


def _seed_users(password):
    accounts = [
        (OFFICE_USER, "Cán bộ Văn phòng Demo", (api.OFFICE,)),
        (KITCHEN_USER, "Quản trị bếp Demo", (api.KITCHEN, "Lunch Management")),
        (GUEST_USER, "Đại biểu hội nghị", ()),
        *[(email, f"Người đặt cơm Demo {index}", ()) for index, email in enumerate(DAILY_USERS, 1)],
    ]
    for email, full_name, roles in accounts:
        _ensure("User", email, email=email, first_name=full_name,
                user_type="System User" if roles else "Website User",
                send_welcome_email=0, new_password=password, enabled=1,
                roles=[dict(role=role) for role in roles])


def _seed_daily(today):
    meals = [
        _ensure("Lunch Menu Item", {"item_name": name}, item_name=name, price=price, active=1).name
        for name, price in (("Cơm gà và rau luộc", 30000), ("Cơm cá kho và canh", 32000), ("Cơm đậu sốt cà chua", 25000))
    ]
    mappings = []
    for email, role in [(OFFICE_USER, "Admin"), (KITCHEN_USER, "Quản trị bếp"),
                        *[(email, "User") for email in DAILY_USERS]]:
        identity = f"vptutq-demo-{email.split('@')[0]}"
        person = frappe.db.get_value("User", email, "first_name")
        mapping = _ensure("Zalo User Map", {"zalo_id": identity}, zalo_id=identity, roles=role,
                          full_name=person, real_name=person, is_active=1)
        _ensure("Lunch Wallet", {"zalo_user": mapping.name}, zalo_user=mapping.name,
                full_name_zalo=person, real_name=person, balance=180000)
        mappings.append(mapping)
    for label, start, end in (("Phiên cơm đang mở Demo", -1, 4), ("Phiên cơm đã đóng Demo", -3, -1)):
        date = today + timedelta(hours=end)
        session = _ensure("Lunch Session", {"session_name": label}, session_name=label, date=date.date(),
                          start_date=today + timedelta(hours=start), end_date=date,
                          menu_items=[dict(menu_item=name) for name in meals])
        mapping = mappings[-1]
        _ensure("Lunch Order", {"session": session.name, "zalo_user": mapping.name, "menu_item": meals[0]},
                session=session.name, session_name=label, session_date=session.date,
                zalo_user=mapping.name, full_name_zalo=mapping.full_name, menu_item=meals[0],
                name_menu="Cơm gà và rau luộc", is_active=1, created_at=today)


def _seed_legacy_catalog():
    agencies = [_ensure(api.AGENCY, {"agency_code": f"CQ{index:02}"}, agency_code=f"CQ{index:02}",
                        agency_name=f"Đơn vị mô phỏng {index:02}", abbreviation=f"ĐV{index:02}", active=1).name
                for index in range(1, 7)]
    for index in range(1, 25):
        code = f"KM{index:02}"
        zalo_id = None if index == 2 else f"demo-fail-{code}" if index == 3 else f"demo-verified-{code}"
        _ensure(api.GUEST, {"guest_code": code}, guest_code=code,
                full_name=f"Khách mời Demo {index:02}", position="Đại biểu mô phỏng",
                agency=agencies[(index - 1) % len(agencies)], zalo_id=zalo_id,
                zalo_verified=int(bool(zalo_id)), active=1)
    return agencies


def prepare_conference_demo():
    from food_order_app.conference.migrate import link_legacy_invitations

    if not demo_site():
        frappe.throw("Dữ liệu mẫu chỉ chạy trên site vptutq.localhost.")
    frappe.set_user("Administrator")
    agencies = _seed_legacy_catalog()
    for guest in frappe.get_all(api.GUEST, filters={"guest_code": ["in", [f"KM{i:02}" for i in range(1, 25)]],
                                                  "zalo_verified": 1},
                                fields=["guest_code", "full_name", "position", "agency", "zalo_id"]):
        if guest.zalo_id and guest.zalo_id in (f"demo-verified-{guest.guest_code}", f"demo-fail-{guest.guest_code}"):
            _ensure(access.MAP, {"zalo_id": guest.zalo_id}, zalo_id=guest.zalo_id,
                    full_name=guest.full_name, official_name=guest.position, roles="User",
                    department=frappe.db.get_value(api.AGENCY, guest.agency, "agency_name"),
                    oa_follower=1, is_active=0)
    link_legacy_invitations()

    guests = [frappe.db.get_value(access.MAP, {"zalo_id": zalo_id}, "name") for zalo_id in (
        "demo-verified-KM01", "demo-fail-KM03", "demo-verified-KM04", "demo-verified-KM05",
        DEMO_IDENTITIES["admin"],
    )]
    guests = [name for name in guests if name]
    now = now_datetime()
    starts = now + timedelta(days=2)
    for code, label, periods, desired in (
        ("HN01", "Họp điều phối công tác phục vụ", ("Trưa",), api.DRAFT),
        ("HN03", "Hội nghị tổng kết công tác", ("Trưa", "Tối"), api.CLOSED),
        (DEMO_CODE, "Hội nghị triển khai nhiệm vụ quý", ("Trưa", "Tối", "Sáng"), api.OPEN),
        ("HN06", "Hội nghị giao ban đã hết hạn", ("Trưa",), api.EXPIRED),
    ):
        if frappe.db.exists(api.CONFERENCE, {"conference_code": code}):
            continue
        name = api.save_conference(dict(
            conference_code=code, conference_name=label, organizer=agencies[0],
            starts_on=starts.replace(hour=8, minute=0), ends_on=starts + timedelta(days=1),
            venue="Hội trường mô phỏng", deadline=now + timedelta(days=1),
            registration_starts_on=now - timedelta(hours=1),
            coordinator="Điều phối viên Demo", contact="vanphong@vptutq.example",
            meals=[dict(meal_date=(starts + timedelta(days=int(index == 2))).date(),
                        meal_period=period, venue="Nhà ăn mô phỏng") for index, period in enumerate(periods)],
        ))
        conf = api._conference(name, True)
        api._add_guests(conf, guests)
        if desired == api.DRAFT:
            continue
        api.transition(name, "open")
        conf = api._conference(name, True)
        for index, row in enumerate(api._invites(conf), 1):
            if index % 3:
                answers = {meal.name: "yes" if index % 3 == 1 else "no" for meal in conf.meals}
                api.record_response(name, row.name, answers, "Điện thoại", "Ghi nhận mẫu")
        if desired == api.CLOSED:
            api.transition(name, "close", accept_pending=True)
        elif desired == api.EXPIRED:
            conf.db_set("registration_starts_on", now - timedelta(days=2))
            conf.db_set("deadline", now - timedelta(days=1))


def seed():
    if not demo_site():
        frappe.throw("Dữ liệu mẫu chỉ chạy trên site vptutq.localhost được bật chế độ demo.")
    password = os.environ.get("VPTUTQ_DEMO_PASSWORD")
    if not password:
        frappe.throw("Thiếu VPTUTQ_DEMO_PASSWORD.")
    frappe.set_user("Administrator")
    install_roles()
    system = frappe.get_single("System Settings")
    system.update(dict(time_zone="Asia/Ho_Chi_Minh", language="vi"))
    system.save(ignore_permissions=True)
    settings = frappe.get_single("Website Settings")
    settings.update(dict(app_name=SHORT, title_prefix=SHORT, brand_html=SHORT, home_page="com-hoi-nghi",
                         footer_powered="", disable_signup=1, app_logo=None))
    settings.save(ignore_permissions=True)
    _seed_users(password)
    today = now_datetime()
    _seed_daily(today)
    prepare_conference_demo()


def demo_vote(session=None):
    from food_order_app.lunch_extensions.feature_flags import require_lunch_extensions_enabled

    require_lunch_extensions_enabled()
    email = frappe.session.user
    if email not in (OFFICE_USER, KITCHEN_USER, *DAILY_USERS):
        frappe.local.response.update(type="redirect", location="/login?redirect-to=/dat-com-demo")
        return
    identity = f"vptutq-demo-{email.split('@')[0]}"
    user = frappe.db.get_value("Zalo User Map", {"zalo_id": identity, "is_active": 1}, "name")
    if not session:
        session = frappe.db.get_value("Lunch Session", {"session_name": "Phiên cơm đang mở Demo"}, "name")
    vote_auth.establish_from_legacy_callback(session, user)
    frappe.local.response.update(type="redirect", location=f"/vote?{urlencode(dict(session=session, zalo_id=identity))}")


@frappe.whitelist(allow_guest=True, methods=["GET"])
def sample_links():
    access.no_store()
    access.check_management("office")
    notifications.require_mock()
    return {row.conference_code: access.target(row.name) for row in frappe.get_all(
        api.CONFERENCE, filters={"conference_code": ["in", ("TN01", "TN02", "TN03", "TN04", "TN05")]},
        fields=["conference_code", "name"],
    )}


def prepare_acceptance():
    if not demo_site():
        frappe.throw("Dữ liệu mẫu chỉ chạy trên site vptutq.localhost.")
    frappe.set_user("Administrator")
    if not frappe.db.exists("User", GUEST_USER):
        password = os.environ.get("VPTUTQ_DEMO_PASSWORD")
        api._check(password, "Thiếu VPTUTQ_DEMO_PASSWORD cho tài khoản đại biểu.")
        _ensure("User", GUEST_USER, email=GUEST_USER, first_name="Đại biểu hội nghị",
                user_type="Website User", send_welcome_email=0, new_password=password, enabled=1)
    guest = frappe.db.get_value(access.MAP, {"zalo_id": DEMO_IDENTITIES["guest"]}, "name")
    admin = frappe.db.get_value(access.MAP, {"zalo_id": DEMO_IDENTITIES["admin"]}, "name")
    kitchen = frappe.db.get_value(access.MAP, {"zalo_id": DEMO_IDENTITIES["kitchen"]}, "name")
    agency = _ensure(api.AGENCY, {"agency_code": "CQ-VP"}, agency_code="CQ-VP",
                     agency_name="Văn phòng Tỉnh uỷ", active=1)
    for identifier, name, position, department in PRESENTATION_GUESTS:
        _ensure(access.MAP, {"zalo_id": identifier}, zalo_id=identifier, full_name=name,
                official_name=position, department=department, roles="User", oa_follower=1)
    now = now_datetime()
    starts = (now + timedelta(days=3)).replace(hour=8, minute=0)
    result = {}
    for code, title, periods, scenario in (
        ("TN01", "Họp giao ban công tác văn phòng", ("Trưa",), "pending"),
        ("TN02", "Hội nghị phối hợp công tác quý", ("Trưa", "Tối", "Sáng"), "yes"),
        ("TN03", "Hội nghị triển khai kế hoạch năm", ("Trưa",), "no"),
        ("TN04", "Hội nghị tổng kết công tác phục vụ", ("Trưa", "Tối"), "closed"),
        ("TN05", "Họp chuyên đề công tác hành chính", ("Trưa",), "done"),
        ("TN06", "Họp chuẩn bị chương trình công tác", ("Trưa", "Tối"), "draft"),
        ("TN07", "Hội nghị giao ban chuyên đề", ("Trưa",), "expired"),
        ("TN08", "Họp điều phối lịch làm việc", ("Trưa",), "cancelled"),
        ("TN09", "Hội nghị phối hợp phục vụ tháng tới", ("Trưa", "Tối"), "service"),
    ):
        name = frappe.db.get_value(api.CONFERENCE, {"conference_code": code}, "name")
        if not name:
            name = api.save_conference(dict(
                conference_code=code, conference_name=title, organizer=agency.name,
                starts_on=starts, ends_on=starts + timedelta(days=1), venue="Hội trường Văn phòng",
                deadline=now + timedelta(days=30), registration_starts_on=now - timedelta(hours=1),
                coordinator="Bộ phận tổng hợp",
                meals=[dict(meal_date=(starts + timedelta(days=int(index == 2))).date(),
                            meal_period=period, venue="Nhà ăn Văn phòng") for index, period in enumerate(periods)],
                zalo_users=[guest, admin, kitchen],
            ))
            if scenario == "draft":
                result[code] = access.target(name)
                continue
            api.transition(name, "open")
            conf = api._conference(name, True)
            if scenario != "pending":
                invite = api._own_invite(conf, access.profile(guest))
                answers = {meal.name: "no" if scenario == "no" or index == 1 else "yes"
                           for index, meal in enumerate(conf.meals)}
                api.record_response(name, invite, answers, "Điện thoại",
                                    "Đại biểu xác nhận lịch tham dự với bộ phận tổng hợp.")
                if scenario in ("closed", "done", "service"):
                    api.transition(name, "close", accept_pending=True)
                    if scenario == "done":
                        for meal in conf.meals:
                            api.update_service(name, meal.name, "Đã phục vụ")
                        api.transition(name, "complete")
                    if scenario == "service":
                        api.update_service(name, conf.meals[0].name, "Đang chuẩn bị")
                if scenario == "expired":
                    conf.db_set({"registration_starts_on": now - timedelta(days=2), "deadline": now - timedelta(days=1)})
                if scenario == "cancelled":
                    api.transition(name, "cancel", note="Điều chỉnh lịch làm việc của Văn phòng.")
        result[code] = access.target(name)
    return result
