"""Pure report filter/metric contracts for the existing Event and native meals.

No framework, provider, wallet, attendance writes or arbitrary SQL input. The
repository applies these fixed predicates only to its parameterized read queries.
"""
from datetime import date, datetime, timedelta
import json
import re

from . import domain as d

KINDS = ("event", "meal", "combined")
FILTER_KEYS = ("kind", "scope", "creator_id", "event_id", "guest_id", "group_id", "response", "start", "end")
CATALOG_KEYS=("agency_id","unit_id","department_id","position_id","metadata_status")
RESPONSE_LABELS = {"Pending": "Chưa phản hồi", "Attend": "Tham dự", "Absent": "Không tham dự", "Substitute": "Dự thay"}
VENUE_LABELS = {"Kitchen": "Tại bếp", "External": "Ngoài bếp"}
STATE_LABELS = {"Chưa đến giờ đăng ký": "Chưa đến giờ đăng ký",
                "Đang lấy ý kiến": "Đang mở đăng ký", "Hết hạn lấy ý kiến": "Đã hết hạn đăng ký",
                "Đã huỷ": "Đã hủy"}
KITCHEN = "Quản trị bếp"
NO_DATA = "Chưa có dữ liệu thực tế"


def optional_identifier(value):
    return d.identifier(value) if value not in (None, "") else ""


def report_day(value):
    if value in (None, ""):
        return None
    d.require(isinstance(value, str) and bool(re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value)),
              "Ngày báo cáo không hợp lệ.")
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise d.Invalid("Ngày báo cáo không hợp lệ.") from None


def filters(kind="event", scope="all", creator_id="", event_id="", guest_id="", group_id="",
            response="all", start="", end="", search="",agency_id="",unit_id="",department_id="",position_id="",metadata_status="all"):
    d.require(isinstance(kind, str) and kind in KINDS, "Loại báo cáo không hợp lệ.")
    d.require(isinstance(scope, str) and scope in ("all", "mine", "others"), "Phạm vi báo cáo không hợp lệ.")
    d.require(isinstance(response, str) and response in ("all", *d.RESPONSE_STATES),
              "Trạng thái phản hồi không hợp lệ.")
    start, end = report_day(start), report_day(end)
    d.require(not (start and end and start > end), "Ngày kết thúc phải từ ngày bắt đầu trở đi.")
    # An inclusive date filter becomes a half-open datetime range.
    d.require(end != date.max, "Ngày kết thúc báo cáo không hợp lệ.")
    d.require(metadata_status in ("all","missing","legacy"),"Bộ lọc danh mục không hợp lệ.")
    return {"kind": kind, "scope": scope, "creator_id": optional_identifier(creator_id),
            "event_id": optional_identifier(event_id), "guest_id": optional_identifier(guest_id),
            "group_id": optional_identifier(group_id), "response": response, "start": start, "end": end,
            "search": d.text(search, maximum=120),"agency_id":optional_identifier(agency_id),"unit_id":optional_identifier(unit_id),"department_id":optional_identifier(department_id),"position_id":optional_identifier(position_id),"metadata_status":metadata_status}


def legacy_roster_filtered(f):
    return bool(f["guest_id"] or f["group_id"] or f["response"] != "all")

def catalog_filtered(f):
    return any(f.get(k) for k in CATALOG_KEYS[:-1]) or f.get("metadata_status","all")!="all"

def roster_filtered(f):
    return legacy_roster_filtered(f) or catalog_filtered(f)


def allowed(role, f):
    if role == "Admin":
        return True
    return (role == KITCHEN and f["kind"] == "meal" and f["scope"] == "all"
            and not (f["creator_id"] or roster_filtered(f)))


def event_conditions(f, actor, *, dates=True):
    """Parent event filters. Alias e is fixed in caller; no interpolation of actor input."""
    conditions, params = [], []
    if f["scope"] in ("mine", "others"):
        conditions.append("e.creator_zalo=%s" if f["scope"] == "mine" else "e.creator_zalo<>%s")
        params.append(actor)
    if f["creator_id"]:
        conditions.append("e.creator_zalo=%s")
        params.append(f["creator_id"])
    if f["event_id"]:
        conditions.append("e.name=%s")
        params.append(f["event_id"])
    if dates:
        more, values = day_conditions(f, "e.starts_on", datetime_column=True)
        conditions.extend(more)
        params.extend(values)
    return conditions, params


def day_conditions(f, column, *, datetime_column=False):
    # Only literal columns selected by code are allowed, never caller-provided SQL.
    d.require(column in ("e.starts_on", "m.meal_date"), "Bộ lọc ngày không hợp lệ.")
    conditions, params = [], []
    if f["start"]:
        conditions.append(column + ">=%s")
        params.append(f["start"].isoformat())
    if f["end"]:
        conditions.append(column + ("<%s" if datetime_column else "<=%s"))
        params.append((f["end"] + timedelta(days=1) if datetime_column else f["end"]).isoformat())
    return conditions, params


def invitation_conditions(f, actor):
    """One matching current event invite (alias eg), not different guests per filter.

    The schema defaults existing/current invites to 1, and a withdrawal is an
    explicit 0 retained for audit. Never count withdrawn rows as current RSVP.
    """
    conditions, params = ["COALESCE(eg.is_current,1)=1"], []
    if f["guest_id"]:
        conditions.append("eg.zalo_user=%s")
        params.append(f["guest_id"])
    if f["response"] != "all":
        conditions.append("eg.response_state=%s")
        params.append(f["response"])
    if f["group_id"]:
        conditions.append("""EXISTS (
            SELECT 1 FROM `tabVPTUTQ Group Member` gm
            INNER JOIN `tabVPTUTQ Guest Group` gg ON gg.name=gm.guest_group
            WHERE gm.zalo_user=eg.zalo_user AND gg.name=%s AND COALESCE(gg.archived,0)=0
            AND (gg.creator_zalo=%s OR gg.visibility='Shared'))""")
        params.extend((f["group_id"], actor))
    return conditions, params


def where_sql(conditions):
    return " AND ".join(conditions) if conditions else "1=1"


def mapping(value):
    """Blank native JSON is a legitimate absence; malformed data is not."""
    if value in (None, ""):
        return {}
    try:
        value = json.loads(value) if isinstance(value, str) else value
    except (ValueError, TypeError, RecursionError):
        return None
    return value if isinstance(value, dict) else None


def answer(answers, meal_id):
    values = mapping(answers)
    if values is None:
        return None
    if meal_id not in values:
        return "Pending"
    result = values[meal_id]
    return {"yes": "Registered", "no": "Declined"}.get(result) if isinstance(result, str) else None


def registered_count(invites, meal_id):
    states = [answer(row.get("answers"), meal_id) for row in invites]
    return None if None in states else states.count("Registered")


def closed_count(closure, meal_id, invites, *, subset):
    """The persisted revision of a sealed native list, not current time or service."""
    snapshot = mapping(closure)
    if not snapshot:
        return None
    if subset:
        rows = snapshot.get("invites")
        if not isinstance(rows, list) or any(not isinstance(i, dict) or not i.get("name") for i in rows):
            return None
        by_id = {row["name"]: row for row in rows}
        if len(by_id) != len(rows):
            return None
        selected = [row.get("invite_id") for row in invites]
        if len(set(selected)) != len(selected) or not all(key in by_id for key in selected):
            return None
        return registered_count([by_id[key] for key in selected], meal_id)
    summary = snapshot.get("summary")
    meals = summary.get("meals") if isinstance(summary, dict) else None
    if not isinstance(meals, list):
        return None
    matched = [row for row in meals if isinstance(row, dict) and row.get("name") == meal_id]
    if len(matched) != 1:
        return None
    value = matched[0].get("quantity")
    return value if type(value) is int and value >= 0 else None


def sealed_invitation_states(closure, meal_id):
    """The per-invitation state from the actual sealed revision, never inferred."""
    snapshot = mapping(closure)
    rows = snapshot.get("invites") if snapshot else None
    if not isinstance(rows, list) or any(not isinstance(row, dict) or not row.get("name") for row in rows):
        return {}
    values = {row["name"]: answer(row.get("answers"), meal_id) for row in rows}
    return values if len(values) == len(rows) else {}


def service_status(data, meal_id):
    items = mapping(data)
    value = items.get(meal_id) if items else None
    status = value.get("status") if isinstance(value, dict) else None
    return status if status in ("Chờ phục vụ", "Đang chuẩn bị", "Đã phục vụ") else None


def as_datetime(value):
    if not value:
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo is None else None
    if isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value)
        except ValueError:
            return None
        return parsed if parsed.tzinfo is None else None
    return None


def conference_state(row, now):
    status = row.get("conference_status")
    if status == "Đang lấy ý kiến":
        deadline = as_datetime(row.get("deadline"))
        begins = as_datetime(row.get("registration_starts_on"))
        if deadline and now >= deadline:
            return "Hết hạn lấy ý kiến"
        if begins and now < begins:
            return "Chưa đến giờ đăng ký"
    return status or None


def sum_known(values):
    return None if any(value is None for value in values) else sum(values)


def event_counts(counts):
    """All states distinct; corrupted unknown status fails instead of silently counting zeros."""
    result = dict.fromkeys(d.RESPONSE_STATES, 0)
    for state, quantity in counts:
        d.require(state in result and type(quantity) is int and quantity >= 0,
                  "Dữ liệu phản hồi cần được đối soát.")
        result[state] += quantity
    return {"event_invited_count": sum(result.values()), "event_pending_count": result["Pending"],
            "event_attend_count": result["Attend"], "event_absent_count": result["Absent"],
            "event_substitute_count": result["Substitute"]}


def meal_summary(rows):
    rows = [row for row in rows if row.get("meal_id")]
    return {"meal_count": len(rows),
            "meal_invited_count": sum(row["invited_count"] for row in rows),
            "meal_registered_count": sum_known([row["registered_count"] for row in rows]),
            # Open/cancelled meals have no sealed quantity; do not imply all
            # have been closed. Partial sealed totals are not a full closed total.
            "meal_closed_count": sum_known([row["closed_count"] for row in rows]),
            "meal_kitchen_count": sum(row["venue_category"] == "Kitchen" for row in rows),
            "meal_external_count": sum(row["venue_category"] == "External" for row in rows),
            "meal_unknown_venue_count": sum(not row["venue_category"] for row in rows),
            "served_count": None}
