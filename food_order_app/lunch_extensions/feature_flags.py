"""Server-side safety gate for the isolated lunch-order extension."""

import frappe


FEATURE_FLAG = "lunch_extensions_enabled"


def lunch_extensions_enabled():
    """Return false unless trusted site configuration explicitly enables it.

    The flag is read only from Frappe site configuration. It is never derived
    from a URL, cookie, local storage, request payload, or role. A missing
    setting therefore leaves the extension safely disabled after install or
    migrate.
    """

    value = frappe.conf.get(FEATURE_FLAG, False)
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "on"}
    return bool(value)


def require_lunch_extensions_enabled():
    """Reject every extension mutation while the server-side flag is off."""

    if not lunch_extensions_enabled():
        frappe.throw("Lunch extensions are disabled by server configuration.", frappe.PermissionError)
