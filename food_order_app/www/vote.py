import frappe


def get_context(context):
    """Expose a fail-closed extension flag without risking the legacy page."""

    from food_order_app.verified_web import site_page

    # The feature switch is process-scoped.  A cached page rendered by an
    # ON process must never cause the extension markup or JavaScript to leak
    # into a request served by an OFF process.
    context.no_cache = 1
    context.verified_web = site_page("daily", "/vote", frappe.form_dict.get("session"), allow_inactive=True)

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
    return {"lunch_extensions_enabled": enabled,
            "conference_role": manager.role if manager and not presentation else None,
            "presentation_name": (frappe.flags.vptutq_presentation or {}).get("account") if presentation else None,
            "presentation": presentation, "verified_web": context.verified_web}
