from io import BytesIO

import frappe
from openpyxl import Workbook, load_workbook
from zipfile import BadZipFile, ZipFile
from frappe.utils import get_datetime

from food_order_app.branding import UNIT
from food_order_app import organization_catalog as org
from food_order_app.conference import access, api

AGENCY_COLUMNS = (
    ("agency_code", "Mã cơ quan"), ("agency_name", "Tên cơ quan"), ("abbreviation", "Tên viết tắt"),
    ("active", "Hoạt động"), ("notes", "Ghi chú"),
)
GUEST_COLUMNS = (
    ("guest_code", "Mã khách mời"), ("full_name", "Họ và tên"), ("position", "Chức vụ"),
    ("agency", "Mã cơ quan"), ("phone", "Điện thoại"), ("active", "Hoạt động"), ("notes", "Ghi chú"),
)
COLUMNS = {
    "agency": AGENCY_COLUMNS, "guest": GUEST_COLUMNS, "invite": (("zalo_id", "Zalo User ID"),),
    "conferences": (("conference_code", "Mã hội nghị"), ("conference_name", "Tên hội nghị"),
                    ("starts_on", "Bắt đầu"), ("ends_on", "Kết thúc"), ("venue", "Địa điểm"),
                    ("deadline", "Hạn xác nhận"), ("status", "Trạng thái")),
    "service": (("conference_name", "Hội nghị"), ("meal_date", "Ngày ăn"), ("meal_period", "Bữa ăn"),
                ("venue", "Địa điểm ăn"), ("quantity", "Số suất"), ("coordinator", "Phụ trách"),
                ("status", "Phục vụ"), ("note", "Ghi chú")),
    "daily": (("date", "Ngày"), ("daily", "Cơm hằng ngày"), ("conference", "Cơm hội nghị"),
              ("total", "Tổng số suất")),
}


def _sheet(book, title, columns, rows):
    sheet = book.create_sheet(title)
    sheet.append([UNIT])
    sheet.append([label for _, label in columns])
    for row in rows:
        sheet.append([_display(key, row.get(key)) for key, _ in columns])
        for cell in sheet[sheet.max_row]:
            if isinstance(cell.value, str):
                cell.data_type = "s"
    sheet.freeze_panes = "A3"
    sheet.auto_filter.ref = f"A2:{sheet.cell(sheet.max_row, len(columns)).coordinate}"
    for index in range(1, len(columns) + 1):
        sheet.column_dimensions[sheet.cell(2, index).column_letter].width = 24


def _display(key, value):
    if not value:
        return value
    if key in ("date", "meal_date") and value != "Tổng cộng":
        return get_datetime(value).strftime("%d/%m/%Y")
    if key in ("starts_on", "ends_on", "deadline", "responded_on"):
        return get_datetime(value).strftime("%H:%M, %d/%m/%Y")
    if key == "status":
        return api.STATE_LABELS.get(value, value)
    if key == "delivery":
        return api.notifications.delivery_label(value)
    return value


def _conference_sheets(book, detail):
    meals = detail["summary"]["meals"]
    invites = detail["invites"]
    if detail["status"] in (api.CLOSED, api.DONE) and detail["closure"]:
        meals = detail["closure"]["summary"]["meals"]
        invites = detail["closure"]["invites"]
    _sheet(book, "Hội nghị", COLUMNS["conferences"], [detail])
    _sheet(book, "Số suất từng bữa", COLUMNS["service"][:5],
           [dict(meal, conference_name=detail["conference_name"]) for meal in meals])
    columns = (("display_name", "Họ và tên"), ("position", "Chức vụ"), ("agency_name", "Cơ quan"),
               ("organization_provenance", "Nguồn thông tin cơ quan"), ("unit", "Đơn vị"), ("department", "Phòng ban"),
               ("delivery", "Gửi Zalo"), ("responded_on", "Thời gian phản hồi"),
               ("response_source", "Nguồn xác nhận"), ("response_note", "Ghi chú")) + tuple(
                   (meal["name"], f'{meal["meal_period"]} {meal["meal_date"]}') for meal in meals
               ) + (("recorded_name_if_different","Tên ghi nhận khi mời (nếu khác)"),)
    groups = {"yes": ("Tham gia", []), "no": ("Không tham gia", []),
              "pending": ("Chưa phản hồi", []), "partial": ("Phản hồi một phần", [])}
    rows = []
    for invite in invites:
        answers = invite["answers"]
        row = dict(invite, **{meal["name"]: {"yes": "Có", "no": "Không"}.get(
            answers.get(meal["name"]), "Chưa phản hồi") for meal in meals})
        row["organization_provenance"]=org.organization_provenance(invite,native=True)
        rows.append(row)
        groups[api.response_group(answers, meals)][1].append(row)
    _sheet(book, "Danh sách khách mời", columns, rows)
    for label, members in groups.values():
        _sheet(book, label, columns, members)


@frappe.whitelist(allow_guest=True, methods=["GET"])
def export_xlsx(kind, conference=None, filters=None):
    access.no_store()
    if kind in ("official_summary", "official_detail"):
        user=access.check_management("office")
        supplied=frappe.parse_json(filters) if filters else {}
        api._check(type(supplied) in (dict, frappe._dict) and set(supplied)=={"meal_id"},"Báo cáo không hợp lệ.")
        from food_order_app.vptutq_events import official_reporting
        filename,content=official_reporting.export_payload(user,{"kind":"meal","official_format":kind.removeprefix("official_"),"conference_id":conference,"meal_id":supplied["meal_id"]})
        frappe.response.update(filename=filename,filecontent=content,type="download")
        return
    access.check_management("kitchen" if kind in ("conference", "conferences", "service", "daily") else "office")
    book = Workbook()
    book.remove(book.active)
    if kind == "conference":
        _conference_sheets(book, api.detail(conference))
    elif kind in ("agency_template", "guest_template", "invite_template"):
        _sheet(book, "Mẫu nhập", COLUMNS[kind.removesuffix("_template")], [])
    else:
        api._check(kind in ("agency", "guest", "conferences", "service", "daily"), "Báo cáo không hợp lệ.")
        readers = {"agency": lambda: api.catalog("agency"), "guest": lambda: api.catalog("guest"),
                   "conferences": api.conferences, "service": api.service_plan, "daily": api.daily_totals}
        supplied = frappe.parse_json(filters) if filters else {}
        allowed = {"service": ("start", "end", "conference", "period", "venue", "status", "forecast"),
                   "daily": ("start", "end", "conference", "period", "venue", "kind", "breakdown")}
        rows = readers[kind](**{key: supplied[key] for key in allowed.get(kind, ()) if key in supplied})
        if kind == "guest":
            agencies = {row.name: row.agency_code for row in api.catalog("agency")}
            rows = [dict(row, agency=agencies.get(row.agency)) for row in rows]
        columns = COLUMNS[kind]
        if kind=="guest":
            # The separate import template still uses raw full_name.
            columns=tuple(("display_name",label) if field=="full_name" else (field,label)
                          for field,label in columns)+(("recorded_name_if_different","Tên ghi trong danh mục (nếu khác)"),)
        if kind == "daily":
            if str(supplied.get("breakdown")).lower() in ("true", "1"):
                columns = columns[:1] + (("period", "Bữa ăn"),) + columns[1:]
            _sheet(book, "Danh sách", columns, rows + [dict(date="Tổng cộng", **{
                field: sum(row[field] for row in rows) for field in ("daily", "conference", "total")
            })])
        else:
            _sheet(book, "Danh sách", columns, rows)
    output = BytesIO()
    book.save(output)
    frappe.response.update(filename=f"vptutq-{kind}.xlsx", filecontent=output.getvalue(), type="download")


def _rows(file, columns):
    raw = file.stream.read(2_000_001)
    api._check(len(raw) <= 2_000_000, "Tệp Excel vượt quá 2 MB.")
    try:
        with ZipFile(BytesIO(raw)) as archive:
            api._check(sum(item.file_size for item in archive.infolist()) <= 16_000_000,
                       "Nội dung giải nén của tệp Excel quá lớn.")
        workbook = load_workbook(BytesIO(raw), read_only=True, data_only=False, keep_links=False)
    except (BadZipFile, ValueError, KeyError, OSError):
        frappe.throw("Không đọc được tệp Excel. Hãy dùng tệp mẫu.")
    try:
        sheet = workbook.active
        api._check(sheet.max_row is None or sheet.max_row <= 1002, "Tệp Excel có quá 1.000 dòng dữ liệu.")
        headers = tuple(cell.value for cell in next(sheet.iter_rows(min_row=2, max_row=2, max_col=len(columns)), ()))
        api._check(headers == tuple(label for _, label in columns), "Tiêu đề cột không đúng theo mẫu Excel.")
        for line, cells in enumerate(sheet.iter_rows(min_row=3, max_col=len(columns)), 3):
            api._check(line <= 1002, "Tệp Excel có quá 1.000 dòng dữ liệu.")
            if not any(cell.value is not None for cell in cells):
                continue
            api._check(not any(cell.data_type == "f" for cell in cells), f"Dòng {line} có công thức Excel.")
            yield line, {key: cell.value for (key, _), cell in zip(columns, cells) if cell.value is not None}
    finally:
        workbook.close()


@frappe.whitelist(allow_guest=True, methods=["POST"])
def import_xlsx(kind, conference=None):
    user = access.check_management("office", mutation=True)
    if kind == "invite":
        api.linked_scope.require(user, conference, "structural", mutation=True)
    api._check(kind in ("agency", "guest", "invite"), "Danh mục không hợp lệ.")
    api._check(kind != "agency", "Vui lòng dùng chức năng xem trước và nhập danh mục cơ quan mới.")
    file = frappe.request.files.get("file")
    api._check(file and file.filename.lower().endswith(".xlsx"), "Hãy chọn tệp .xlsx.")
    conf = api._conference(conference, True) if kind == "invite" else None
    if conf:
        users = []
        seen = set()
        for line, row in _rows(file, COLUMNS["invite"]):
            zalo_id = str(row.get("zalo_id") or "").strip()
            user = frappe.db.get_value(access.MAP, {"zalo_id": zalo_id}, "name") if zalo_id else None
            api._check(access.eligible(access.profile(user)), f"Dòng {line} chưa khớp hồ sơ người dùng được phép.")
            api._check(user not in seen, f"Dòng {line} trùng với khách mời ở dòng trước.")
            seen.add(user)
            users.append(user)
        api._check(users, "Tệp chưa có khách mời.")
        added = api._add_guests(conf, users)
        api._event(conf, "Nhập danh sách mời", dict(added=added, existing=len(users) - added))
        return added
    table = api.CATALOGS[kind][0]
    code_field = COLUMNS[kind][0][0]
    seen = set()
    guests = []
    for line, row in _rows(file, COLUMNS[kind]):
        code = str(row.get(code_field) or "").strip()
        api._check(code and code.casefold() not in seen, f"Dòng {line} thiếu mã hoặc trùng mã trong tệp.")
        seen.add(code.casefold())
        row[code_field] = code
        existing = frappe.db.get_value(table, {code_field: code}, "name")
        if kind == "guest":
            agency_code = str(row.get("agency") or "").strip()
            row["agency"] = frappe.db.get_value(api.AGENCY, {"agency_code": agency_code}, "name")
            api._check(row["agency"], f"Dòng {line} có mã cơ quan chưa được khai báo.")
        if "active" in row:
            active = str(row["active"]).strip().lower()
            api._check(active in ("1", "0", "true", "false", "có", "không"), f"Dòng {line} có trạng thái sai.")
            row["active"] = int(active in ("1", "true", "có"))
        name = api._save_catalog(kind, row, existing)
        guests.append(name)
    return len(guests)
