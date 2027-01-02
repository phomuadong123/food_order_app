"""Verified website page context for the VPTUTQ event UI (not Desk auth)."""
import frappe

from food_order_app import dashboard_auth
from food_order_app.branding import brand
from food_order_app.conference import access

PAGE_TITLES = {
    "events": "Quản lý sự kiện",
    "directory": "Danh sách khách mời",
    "groups": "Nhóm khách mời",
    "history": "Lịch sử cá nhân",
    "reports": "Báo cáo, thống kê",
    "catalog": "Danh mục dùng chung",
}


def get_page_context(context, page):
    if page not in PAGE_TITLES:
        raise frappe.DoesNotExistError
    context.no_cache = 1
    access.no_store()
    principal = dashboard_auth.current()
    request = getattr(frappe.local, "request", None)
    # A direct event link starts verified OAuth once when the browser lacks a
    # native Dashboard grant. No query identity or preauth object lookup.
    if not request:
        frappe.flags.redirect_location = "/trang-chu"
        raise frappe.Redirect(303)
    if not principal or not dashboard_auth.csrf_value(principal,request):
        if dashboard_auth.login_available():
            response=dashboard_auth.deep_entry(page)
            frappe.flags.redirect_location=response.location
            raise frappe.Redirect(response.status_code)
        frappe.flags.redirect_location="/trang-chu"
        raise frappe.Redirect(303)
    if not access.eligible(principal.user):
        frappe.flags.redirect_location = "/trang-chu"
        raise frappe.Redirect(303)
    user = principal.user
    role = access.role(user)
    if ((page in ("directory", "groups", "catalog") and role != "Admin")
            or (page == "reports" and role not in ("Admin", "Quản trị bếp"))):
        frappe.flags.redirect_location = "/trang-chu"
        raise frappe.Redirect(303)
    csrf = dashboard_auth.csrf_value(principal, request)
    if not csrf:
        frappe.flags.redirect_location = "/trang-chu"
        raise frappe.Redirect(303)
    context.brand = brand()
    context.page_key = page
    context.event_admin = role == "Admin"
    # Nonsecret UI hint only; save-time validation remains native and exact.
    from food_order_app.vptutq_events.government_active_event_policy import MODE
    context.event_oa_invitation_files = bool(page == "events" and context.event_admin and
        getattr(frappe, "conf", {}).get("vptutq_event_notice_transport") == MODE)
    context.event_kitchen = role == "Quản trị bếp"
    from food_order_app import person_names
    context.person = person_names.greeting(user)
    context.show_conference_person = True
    context.event_role_label = "Quản trị" if context.event_admin else "Quản trị bếp" if context.event_kitchen else "Đại biểu"
    context.event_dashboard_csrf = csrf
    context.event_frappe_csrf = frappe.sessions.get_csrf_token()
    context.profile_available=True
    context.profile_role_label=context.event_role_label
    context.profile_dashboard_csrf=csrf
    context.profile_frappe_csrf=context.event_frappe_csrf
    # Every verified event page now renders the narrow native logout form.
    context.native_handoff_document=access.mark_native_handoff_document()
    if page == "events" and not context.event_admin:
        context.title = "Giấy mời của tôi | " + context.brand["title"]
    else:
        context.title = PAGE_TITLES[page] + " | " + context.brand["title"]
