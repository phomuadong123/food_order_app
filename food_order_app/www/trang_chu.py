"""Website dashboard presentation; permission and handoff stay on the server."""

from frappe.utils import get_datetime, getdate

from food_order_app.branding import brand
from food_order_app.conference import access
from food_order_app.dashboard import page_context


def _date_label(value, *, clock=False):
    if not value:
        return ""
    try:
        if clock:
            return get_datetime(value).strftime("%H:%M ngày %d/%m/%Y")
        return getdate(value).strftime("%d/%m/%Y")
    except (TypeError, ValueError, OverflowError):
        return ""


def get_context(context):
    context.no_cache = 1
    access.no_store()
    context.brand = brand()
    context.title = "Trang chủ | Hệ thống quản lý Bếp ăn"
    context.show_conference_person = False
    context.person = None

    # Backend returns only the currently authenticated principal's capabilities
    # and minimal business references. Do not infer roles from request or Desk.
    model = dict(page_context())
    if model.get("authenticated"):
        session = model.get("session")
        if session:
            model["session"] = {
                **session, "date_label": _date_label(session.get("date")),
            }
        model["invites"] = [
            {**invite, "deadline_label": _date_label(invite.get("deadline"), clock=True),
             "starts_label": _date_label(invite.get("starts_on"), clock=True),
             "ends_label": _date_label(invite.get("ends_on"), clock=True)}
            for invite in model.get("invites", [])
        ]
        # A verified but non-eligible account gets guidance only.
        has_access = any(model.get(key) for key in ("can_invites", "can_manage", "invites", "can_daily", "can_payment"))
        if has_access or not model.get("notice"):
            context.show_conference_person = True
            context.person = model.get("person")
    context.dashboard = model
    # Match the actual native POST forms in this authenticated home model.
    # Login/guidance-only pages keep the stricter default referrer policy.
    context.native_handoff_document = bool(
        model.get("authenticated") and (model.get("can_manage") or model.get("invites")
            or (model.get("can_daily") and model.get("session")) or model.get("can_payment"))
        and access.mark_native_handoff_document()
    )
    return context
