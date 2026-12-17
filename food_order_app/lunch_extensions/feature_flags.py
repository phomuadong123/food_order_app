"""Server-side safety gate for the isolated lunch-order extension."""

import os

import frappe


ENVIRONMENT_VARIABLE = "LUNCH_EXTENSIONS_ENABLED"


def lunch_extensions_enabled():
    """Return true only for an explicit runtime environment value of ``on``.

    This process-level switch is deliberately independent of Frappe site
    configuration.  A missing, empty, or unrecognised value is fail-closed;
    URL, cookie, local storage, request data, and legacy site-config values
    cannot enable the extension.
    """

    return os.getenv(ENVIRONMENT_VARIABLE, "").strip().lower() == "on"


def require_lunch_extensions_enabled():
    """Reject every extension mutation while the server-side flag is off."""

    if not lunch_extensions_enabled():
        frappe.throw("Lunch extensions are disabled by runtime environment configuration.", frappe.PermissionError)


def disable_vote_page_cache():
    """Prevent Frappe's shared HTML cache from crossing feature-flag workers.

    This runs before website route rendering.  It affects only the public
    ``/vote`` page and preserves every legacy Vote action; it merely ensures
    that the server-side extension markup is evaluated against this worker's
    explicit runtime switch for each response.
    """

    request = getattr(frappe.local, "request", None)
    if request and (request.path or "").rstrip("/") == "/vote":
        frappe.local.no_cache = True
