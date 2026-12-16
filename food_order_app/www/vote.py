def get_context(context):
    """Expose a fail-closed extension flag without risking the legacy page."""

    # The feature switch is process-scoped.  A cached page rendered by an
    # ON process must never cause the extension markup or JavaScript to leak
    # into a request served by an OFF process.
    context.no_cache = 1

    try:
        from food_order_app.lunch_extensions.feature_flags import lunch_extensions_enabled

        enabled = lunch_extensions_enabled()
    except Exception:
        enabled = False

    return {"lunch_extensions_enabled": enabled}
