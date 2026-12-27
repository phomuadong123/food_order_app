import frappe
import hmac


def get_context(context):
    """Expose a fail-closed extension flag without risking the legacy page."""

    from food_order_app.verified_web import site_page, require_profile

    # The feature switch is process-scoped.  A cached page rendered by an
    # ON process must never cause the extension markup or JavaScript to leak
    # into a request served by an OFF process.
    context.no_cache = 1
    session = frappe.form_dict.get("session")
    context.verified_web = site_page("daily", "/vote", session, allow_inactive=True)
    context.native_payment_handoff = False

    try:
        from food_order_app.lunch_extensions.feature_flags import lunch_extensions_enabled

        enabled = lunch_extensions_enabled()
    except Exception:
        enabled = False

    manager = None
    if enabled:
        from food_order_app.lunch_extensions.permissions import get_current_manager_principal

        manager = get_current_manager_principal()
    presentation = bool(frappe.flags.vptutq_presentation)
    if presentation:
        from food_order_app.demo_access import canonicalize_page

        canonicalize_page()
    if context.verified_web and not presentation:
        from food_order_app import dashboard, dashboard_auth
        from food_order_app.conference import access
        from food_order_app.lunch_extensions import vote_auth

        try:
            person, daily = require_profile("daily", session, allow_inactive=True, return_row=True)
        except frappe.PermissionError:
            person = daily = None
        request = frappe.local.request
        vote_csrf = vote_auth._request_cookie(vote_auth.CSRF_COOKIE)
        if (person and dashboard._capabilities(person)["can_payment"] and vote_csrf
                and hmac.compare_digest(daily.csrf_hash or "", vote_auth._digest(vote_csrf))
                and access.mark_native_handoff_document()):
            context.native_payment_handoff = True
            context.payment_handoff_session = session
            context.payment_handoff_zalo_id = person.zalo_id
            context.payment_handoff_vote_csrf = vote_csrf
            context.payment_handoff_dashboard_csrf = dashboard_auth._cookie(request, dashboard_auth.CSRF_COOKIE) or ""
            context.payment_handoff_csrf = frappe.sessions.get_csrf_token()
    return {"lunch_extensions_enabled": enabled,
            "conference_role": manager.role if manager and not presentation else None,
            "presentation_name": (frappe.flags.vptutq_presentation or {}).get("account") if presentation else None,
            "presentation": presentation, "verified_web": context.verified_web}
