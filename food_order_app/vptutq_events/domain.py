"""Pure Phase 2 domain rules; no Frappe, provider, wallet or transport side effects."""
from datetime import datetime, timedelta
from hashlib import sha256
import json
import re

EVENT_TYPES = ("Hội nghị", "Họp", "Tập huấn", "Khác")
VISIBILITIES = ("Private", "Shared")
RESPONSE_STATES = ("Pending", "Attend", "Absent", "Substitute")
MILESTONES = ("creation", "before_24h", "before_1h", "start", "end")
BASIC_EDIT_FIELDS = ("title", "summary", "preparation", "contact")
EVENT_FIELDS = (
    "title", "event_type", "organizer", "starts_on", "ends_on",
    "summary", "venue", "preparation", "contact",
)
MAX_SELECTION = 10000
MAX_PAGE_SIZE = 100
MAX_PAGE = 10000
_ID = re.compile(r"[^\x00-\x1f\x7f]{1,140}\Z")
_DATETIME = re.compile(r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(?::\d{2})?\Z", re.ASCII)


class Invalid(ValueError):
    """Expected, non-sensitive business validation failure."""


def require(ok, message):
    if not ok:
        raise Invalid(message)


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def digest(value):
    return sha256(canonical(value).encode("utf-8")).hexdigest()


def exact_attachment_bytes(content, expected_size, expected_sha256):
    """Frappe may decode a private file's UTF-8 bytes into a string.

    Return its original exact bytes only when the saved File size and the
    original event's attachment digest both match. Never read an alternate
    file/path, guess an encoding or accept unverified reconstructed bytes.
    """
    if type(expected_size) is not int or expected_size <= 0 or not isinstance(expected_sha256, str):
        return None
    if isinstance(content, str):
        if len(content) > expected_size:
            return None
        try:
            content = content.encode("utf-8", errors="strict")
        except UnicodeEncodeError:
            return None
    if not isinstance(content, bytes) or len(content) != expected_size:
        return None
    return content if sha256(content).hexdigest() == expected_sha256 else None


def identifier(value):
    require(isinstance(value, str) and bool(_ID.fullmatch(value)) and value == value.strip(),
            "Mã dữ liệu không hợp lệ.")
    return value


def text(value, *, maximum=140, required=False, multiline=False):
    require(isinstance(value, str), "Thông tin không hợp lệ.")
    value = value.strip()
    require(len(value) <= maximum and (not required or bool(value)), "Thông tin bắt buộc hoặc vượt độ dài.")
    require(all((ord(char) >= 32 and ord(char) != 127) or
                (multiline and char in "\n\r\t") for char in value),
            "Thông tin có ký tự không hợp lệ.")
    return value


def selected_ids(values, *, minimum=0, maximum=MAX_SELECTION):
    """A stable, globally deduplicated selection, independent of UI tabs/pages."""
    require(isinstance(values, list) and len(values) <= maximum, "Danh sách lựa chọn không hợp lệ.")
    result = tuple(dict.fromkeys(identifier(value) for value in values))
    require(len(result) >= minimum, "Chọn thêm đối tượng.")
    return result


def selection_subset(values, allowed):
    selected = selected_ids(values)
    require(set(selected).issubset(set(allowed)), "Danh sách lựa chọn nằm ngoài phạm vi cho phép.")
    return selected


def positive_int(value, *, maximum):
    if isinstance(value, str):
        require(bool(re.fullmatch(r"[1-9][0-9]{0,8}", value, re.ASCII)), "Số không hợp lệ.")
        value = int(value)
    require(type(value) is int and 1 <= value <= maximum, "Số không hợp lệ.")
    return value


def pagination(page=1, page_size=25):
    page = positive_int(page, maximum=MAX_PAGE)
    page_size = positive_int(page_size, maximum=MAX_PAGE_SIZE)
    return page, page_size, (page - 1) * page_size


def like_term(value):
    """Treat %, _, ! as literal search characters, not caller wildcards."""
    value = text(value, maximum=120)
    return "%" + value.replace("!", "!!").replace("%", "!%").replace("_", "!_") + "%"


def local_datetime(value):
    # The HTML datetime-local form and storage use the site-local clock, not
    # browser UTC or address-supplied timezone. Server owns current time.
    require(isinstance(value, str) and bool(_DATETIME.fullmatch(value)), "Thời gian không hợp lệ.")
    try:
        return datetime.fromisoformat(value.replace(" ", "T"))
    except ValueError:
        raise Invalid("Thời gian không hợp lệ.") from None


def lifecycle(starts_on, ends_on, *, now):
    require(isinstance(now, datetime) and now.tzinfo is None, "Giờ hệ thống không hợp lệ.")
    require(starts_on < ends_on, "Thời gian kết thúc phải sau thời gian bắt đầu.")
    if now < starts_on:
        return "Upcoming"
    if now < ends_on:
        return "Ongoing"
    return "Ended"


def event_metadata(values):
    require(isinstance(values, dict) and set(values) == set(EVENT_FIELDS),
            "Thông tin sự kiện không hợp lệ.")
    result = {
        "title": text(values["title"], maximum=140, required=True),
        "event_type": values["event_type"],
        "organizer": text(values["organizer"], maximum=140, required=True),
        "summary": text(values["summary"], maximum=4000, multiline=True),
        "venue": text(values["venue"], maximum=140),
        "preparation": text(values["preparation"], maximum=4000, multiline=True),
        "contact": text(values["contact"], maximum=250),
    }
    require(isinstance(result["event_type"], str) and result["event_type"] in EVENT_TYPES,
            "Loại sự kiện không hợp lệ.")
    start = local_datetime(values["starts_on"])
    end = local_datetime(values["ends_on"])
    require(start < end, "Thời gian kết thúc phải sau thời gian bắt đầu.")
    result.update(starts_on=start.isoformat(sep=" "), ends_on=end.isoformat(sep=" "))
    return result


def boolean(value):
    # Frappe JSON booleans/Check values; disallow permissive truthiness.
    require(type(value) is bool or (type(value) is int and value in (0, 1)), "Lựa chọn không hợp lệ.")
    return bool(value)


def group_metadata(title, visibility, members, *, minimum=1):
    require(isinstance(visibility, str) and visibility in VISIBILITIES, "Phạm vi nhóm không hợp lệ.")
    return {"group_title": text(title, maximum=140, required=True),
            "visibility": visibility, "members": selected_ids(members, minimum=minimum)}


def can_read_group(actor, group_owner, visibility, archived):
    return not archived and (actor == group_owner or visibility == "Shared")


def can_edit_group(actor, group_owner, archived):
    return not archived and actor == group_owner


def notice_selection(guests, recipients, flags):
    """Recipient selection and independent milestones; no dispatch decision."""
    guests = selected_ids(guests, minimum=1)
    recipients = selection_subset(recipients, guests)
    require(isinstance(flags, dict) and set(flags) == set(MILESTONES),
            "Cấu hình lịch thông báo không hợp lệ.")
    return guests, recipients, {key: boolean(flags[key]) for key in MILESTONES}


def notice_due_times(starts_on, ends_on, *, created_on):
    start, end = local_datetime(starts_on), local_datetime(ends_on)
    require(start < end and isinstance(created_on, datetime) and created_on.tzinfo is None,
            "Lịch thông báo không hợp lệ.")
    try:
        times = dict(creation=created_on, before_24h=start - timedelta(hours=24),
                     before_1h=start - timedelta(hours=1), start=start, end=end)
    except OverflowError:
        raise Invalid("Lịch thông báo không hợp lệ.") from None
    return times


def notice_plan(event_id, creator, guests, recipients, flags, starts_on, ends_on, *, created_on, response_deadline=None, assess_on=None):
    """Return durable planned milestones only. No transport or retry claims.

    Past milestones are distinct so later catch-up policy cannot accidentally
    send stale notices. The creator's digest is a distinct notice even when
    the creator is also an invited guest.
    """
    identifier(event_id)
    identifier(creator)
    _, recipients, flags = notice_selection(guests, recipients, flags)
    times = notice_due_times(starts_on, ends_on, created_on=created_on)
    cutoff=min(local_datetime(response_deadline),local_datetime(ends_on)) if response_deadline else None
    assessment=created_on if assess_on is None else assess_on
    require(isinstance(assessment,datetime) and assessment.tzinfo is None and assessment>=created_on,"Thời điểm đánh giá không hợp lệ.")
    candidates=[key for key in ("creation","before_24h","before_1h")
                if flags[key] and cutoff and assessment<=times[key]<cutoff]
    first=min(candidates,key=lambda key:(times[key],MILESTONES.index(key))) if candidates else None
    rows = []
    for milestone in MILESTONES:
        if not flags[milestone]:
            continue
        for kind, recipient in [("Guest", person) for person in recipients] + [("Creator", creator)]:
            rows.append({
                "milestone": milestone,
                "kind": kind,
                "purpose": ("Recap" if kind=="Creator" else "Invitation" if milestone==first else
                    "Reminder" if milestone in ("creation","before_24h","before_1h") else "Status"),
                "recipient": recipient,
                "notice_key": digest(["event-notice-v1", event_id, kind, recipient, milestone]),
                "due_on": times[milestone].isoformat(sep=" "),
                "state": "Needs review" if times[milestone] < assessment else "Planned",
            })
    return tuple(rows)


def include_meal_guests(event_guests, requested=None):
    """Default all event guests; each linked meal may select its own subset."""
    available = selected_ids(event_guests, minimum=1)
    if requested is None:
        return available
    result = selection_subset(requested, available)
    require(bool(result), "Chọn khách mời dùng cơm.")
    return result


def response_summary(states):
    counts = {state: 0 for state in RESPONSE_STATES}
    for state in states:
        require(isinstance(state, str) and state in counts, "Trạng thái phản hồi không hợp lệ.")
        counts[state] += 1
    # A substitute response is not automatically another headcount, or a meal.
    return counts


def optional_deadline(value):
    if value is None or value == "":
        return None
    return local_datetime(value).isoformat(sep=" ")


def effective_cutoff(deadline, ends_on):
    if deadline is None:
        return None
    return min(deadline, ends_on)


def can_respond(deadline, ends_on, now):
    cutoff = effective_cutoff(deadline, ends_on)
    return cutoff is not None and now < cutoff


def response_value(state, substitute_name="", substitute_organization=""):
    require(isinstance(state,str) and state in RESPONSE_STATES[1:], "Phản hồi không hợp lệ.")
    substitute = state == "Substitute"
    name = text(substitute_name, maximum=140, required=substitute)
    organization = text(substitute_organization, maximum=140, required=substitute)
    require(substitute or (not name and not organization), "Thông tin người dự thay không phù hợp.")
    return {"response_state":state,"substitute_name":name,"substitute_organization":organization}


def basic_changes(values):
    require(isinstance(values, dict) and bool(values) and set(values).issubset(BASIC_EDIT_FIELDS),
            "Trường thông tin không được phép chỉnh sửa.")
    result = {}
    for field,value in values.items():
        maximum = 4000 if field in ("summary","preparation") else 250 if field == "contact" else 140
        result[field] = text(value, maximum=maximum, required=field == "title", multiline=field in ("summary","preparation"))
    return result


MEAL_PERIODS = ("Sáng","Trưa","Tối")
VENUE_CATEGORIES = ("Kitchen","External")
MEAL_FIELDS = ("title","organizer_agency","meal_period","venue","venue_category",
    "meal_starts_on","meal_ends_on","registration_starts_on","deadline","guest_ids",
    "notify_ids","notify_times","open_registration")
MAX_MEALS_PER_REQUEST=20
MAX_MEAL_NOTICE_TIMES=20


def meal_fields_valid(value):
    return isinstance(value,dict) and set(value) in (set(MEAL_FIELDS),set(MEAL_FIELDS)|{"notify_on_open"})

def meal_metadata(value,event_guests):
    require(meal_fields_valid(value),"Thông tin bữa cơm không hợp lệ.")
    require(isinstance(value["meal_period"],str) and value["meal_period"] in MEAL_PERIODS,"Bữa ăn không hợp lệ.")
    require(isinstance(value["venue_category"],str) and value["venue_category"] in VENUE_CATEGORIES,"Phân loại địa điểm không hợp lệ.")
    start,end=local_datetime(value["meal_starts_on"]),local_datetime(value["meal_ends_on"])
    deadline=local_datetime(value["deadline"])
    registration=local_datetime(value["registration_starts_on"]) if value["registration_starts_on"] not in (None,"") else None
    require(start<end and deadline<=end and (registration is None or registration<deadline),
            "Kiểm tra thời gian bữa ăn và hạn đăng ký.")
    guests=include_meal_guests(event_guests,value["guest_ids"])
    recipients=selection_subset(value["notify_ids"],guests)
    times=value["notify_times"]
    require(isinstance(times,list) and len(times)<=MAX_MEAL_NOTICE_TIMES,"Lịch thông báo bữa ăn không hợp lệ.")
    parsed=tuple(dict.fromkeys(local_datetime(item) for item in times))
    require(all(item<=start and item<deadline and (registration is None or item>=registration) for item in parsed),
            "Mốc thông báo đăng ký phải từ khi mở đăng ký, trước hạn đăng ký và không sau giờ bắt đầu ăn.")
    on_open=boolean(value.get("notify_on_open",False))
    opening=boolean(value["open_registration"])
    require(not on_open or opening,"Chỉ chọn thông báo khi mở đăng ký nếu mở đăng ký bữa cơm.")
    require(bool(recipients)==bool(parsed or on_open),"Chọn đồng thời người nhận và mốc thông báo, hoặc bỏ gửi OA.")
    require(len(parsed)+int(on_open)<=MAX_MEAL_NOTICE_TIMES,"Tối đa 20 mốc thông báo cho mỗi bữa.")
    result={"title":text(value["title"],maximum=140,required=True),
        "organizer_agency":identifier(value["organizer_agency"]),"meal_period":value["meal_period"],
        "venue":text(value["venue"],maximum=140,required=True),"venue_category":value["venue_category"],
        "meal_starts_on":start.isoformat(sep=" "),"meal_ends_on":end.isoformat(sep=" "),
        "registration_starts_on":registration.isoformat(sep=" ") if registration else None,
        "deadline":deadline.isoformat(sep=" "),"guest_ids":tuple(sorted(guests)),
        "notify_ids":tuple(sorted(recipients)),"notify_times":tuple(item.isoformat(sep=" ") for item in sorted(parsed)),
        "open_registration":opening}
    # Preserve legacy normalized shape and raw request digest if flag absent.
    if "notify_on_open" in value:result["notify_on_open"]=on_open
    return result

def resolve_meal_notify_times(spec,now):
    """Resolve the explicit opening mốc on server time, never on client clocks."""
    require(isinstance(now,datetime),"Thời điểm máy chủ không hợp lệ.")
    deadline=local_datetime(spec["deadline"]);start=local_datetime(spec["meal_starts_on"])
    registration=local_datetime(spec["registration_starts_on"]) if spec.get("registration_starts_on") else None
    times={local_datetime(x) for x in spec["notify_times"]}
    if spec.get("notify_on_open",False):
        require(spec["open_registration"] and bool(spec["notify_ids"]),"Chọn người nhận và mở đăng ký trước khi gửi.")
        first=now.replace(microsecond=0)+timedelta(seconds=2)
        times.add(max(first,registration) if registration else first)
    require(bool(spec["notify_ids"])==bool(times) and len(times)<=MAX_MEAL_NOTICE_TIMES,
            "Chọn đồng thời người nhận và mốc thông báo, hoặc bỏ gửi OA.")
    require(all(now<item<=start and item<deadline and (registration is None or item>=registration) for item in times),
            "Mốc thông báo phải còn thời gian, từ khi mở đăng ký và trước hạn đăng ký.")
    return tuple(item.isoformat(sep=" ") for item in sorted(times))

def existing_meal_notice_times(values):
    require(isinstance(values,list) and 1<=len(values)<=MAX_MEAL_NOTICE_TIMES,"Chọn ít nhất một mốc thông báo.")
    return tuple(item.isoformat(sep=" ") for item in sorted(set(local_datetime(x) for x in values)))

