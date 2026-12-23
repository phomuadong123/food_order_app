from urllib.parse import urlencode

import frappe

from food_order_app.branding import brand


def get_context(context):
    if not frappe.flags.vptutq_presentation:
        raise frappe.DoesNotExistError
    from food_order_app.demo_access import canonicalize_page

    canonicalize_page()
    grant = frappe.flags.vptutq_presentation
    session = grant.get("session")
    context.back_vote_url = ("/vote?" + urlencode({"session": session})
                             if grant.get("scope") == "daily" and session else None)
    context.approve = bool(grant.get("approve"))
    context.person = grant.get("account") or "Người dùng"
    context.no_cache = 1
    context.brand = brand()
    context.title = "Tài khoản và giao dịch"
