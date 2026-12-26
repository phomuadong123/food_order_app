"""Production dashboard's narrow website routing and HTML-cache boundary."""

import frappe


def guest_dashboard_home(user):
    """Frappe website hook receives the native Frappe username."""
    # Zalo web identity is resolved independently and does not become a Desk
    # login. Preserve native Frappe Role/Portal/Website home for other users.
    return "trang-chu" if user == "Guest" else None


def disable_dashboard_page_cache():
    """Bypass shared Frappe HTML cache before personalized page rendering."""
    request = getattr(frappe.local, "request", None)
    if not request or request.method not in ("GET", "HEAD", "POST"):
        return
    # Match Frappe v15 website PathResolver's home/index and .html aliases.
    path = (request.path or "").strip("/ ")
    if path.endswith(".html"):
        path = path[:-5]
    if path not in ("", "index", "trang-chu", "su-kien", "khach-moi",
                    "nhom-khach-moi", "lich-su-ca-nhan", "bao-cao-su-kien"):
        return
    # Frappe can render a website page after a POST without an RPC command.
    # Bypass the shared cache there too; leave its truthy cmd dispatch alone,
    # especially the existing root POST cmd=get_menu.
    if request.method == "POST" and (getattr(frappe, "form_dict", None) or {}).get("cmd"):
        return
    frappe.local.no_cache = True
