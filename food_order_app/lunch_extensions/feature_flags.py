"""Server-side safety gate for the isolated lunch-order extension."""

import os
from urllib.parse import urlsplit

import frappe


ENVIRONMENT_VARIABLE = "LUNCH_EXTENSIONS_ENABLED"
HTTP_AUTH_ENABLED_VARIABLE = "LUNCH_EXTENSIONS_HTTP_AUTH_ENABLED"
HTTP_AUTH_ORIGIN_VARIABLE = "LUNCH_EXTENSIONS_HTTP_AUTH_ORIGIN"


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


def lunch_extensions_http_auth_origin():
    """Return the explicit HTTP origin allowed to issue extension cookies.

    This is intentionally a second, fail-closed switch.  It never changes
    Frappe, ERPNext, Payment, or legacy Vote cookies.  An empty/malformed
    value, HTTPS value, credential-bearing URL, or non-root URL disables the
    HTTP handoff path.
    """

    if os.getenv(HTTP_AUTH_ENABLED_VARIABLE, "").strip().lower() != "on":
        return None

    try:
        url = urlsplit(os.getenv(HTTP_AUTH_ORIGIN_VARIABLE, "").strip())
        valid = (
            url.scheme == "http"
            and url.hostname
            and not url.username
            and not url.password
            and url.path in ("", "/")
            and not url.query
            and not url.fragment
        )
    except ValueError:
        valid = False

    if not valid:
        return None
    return f"http://{url.netloc.lower()}"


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
