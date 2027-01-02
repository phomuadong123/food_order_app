"""Website dashboard presentation; permission and handoff stay on the server."""

import frappe
from frappe.utils import get_datetime, getdate
from food_order_app import dashboard_auth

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
    request=getattr(frappe.local,"request",None)
    if request and "zalo_id" in request.args:
        current=dashboard_auth.current()
        if (dashboard_auth.login_available()
                or current and current.row.provider==dashboard_auth.PROVIDER
                and dashboard_auth.csrf_value(current,request)):
            response=dashboard_auth.deep_entry("home")
            frappe.flags.redirect_location=response.location
            raise frappe.Redirect(response.status_code)
    context.brand = brand()
    context.title = "Trang chủ | " + context.brand["title"]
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
        for key in ("invites", "event_invites"):
            model[key] = [
                {**invite, "deadline_label": _date_label(invite.get("deadline"), clock=True),
                 "starts_label": _date_label(invite.get("starts_on"), clock=True),
                 "ends_label": _date_label(invite.get("ends_on"), clock=True),
                 "meal_date_label": _date_label(invite.get("meal_date"))}
                for invite in model.get(key, [])
            ]
        # A verified but non-eligible account gets guidance only.
        has_access = any(model.get(key) for key in ("can_invites", "can_manage", "invites", "can_daily", "can_payment"))
        if has_access or not model.get("notice"):
            context.show_conference_person = True
            context.person = model.get("person")
    if model.get("authenticated") and model.get("dashboard_csrf") and model.get("csrf_token"):
        # Existing page_context already resolved the exact verified principal
        # and CSRF; no second lookup or grant is needed for this header menu.
        context.profile_available=True
        context.profile_role_label=model.get("role")
        context.profile_dashboard_csrf=model["dashboard_csrf"]
        context.profile_frappe_csrf=model["csrf_token"]
        context.person=model.get("person")
        context.show_conference_person=True
    context.dashboard = model
    # Match the actual native POST forms in this authenticated home model.
    # The logout form is available even when a verified account has no business menu.
    # Truly form-free/login pages keep the stricter default referrer policy.
    logout_form = bool(model.get("dashboard_csrf") and model.get("csrf_token"))
    context.native_handoff_document = bool(
        model.get("authenticated") and (logout_form or model.get("can_manage")
            or (model.get("can_invites") and model.get("invites")))
        and access.mark_native_handoff_document()
    )
    return context
