"""Authorization helpers for the lunch-order extension APIs."""

import frappe


def require_lunch_manager():
    """Require an authenticated Desk user able to manage Lunch Orders.

    Checking the effective DocType permission in addition to the role avoids
    granting access merely because a role record happens to exist.
    """

    if frappe.session.user == "Guest":
        frappe.throw("Vui lòng đăng nhập để thực hiện thao tác quản trị.", frappe.PermissionError)

    roles = set(frappe.get_roles(frappe.session.user))
    if not ({"System Manager", "Lunch Management"} & roles):
        frappe.throw("Bạn không có quyền quản lý đăng ký bữa ăn.", frappe.PermissionError)

    if not frappe.has_permission("Lunch Order", "write"):
        frappe.throw("Tài khoản không có quyền ghi Lunch Order.", frappe.PermissionError)

    return frappe.session.user


def require_post_for_mutation():
    """Reject state-changing HTTP GET requests.

    Frappe normally verifies CSRF for authenticated unsafe requests. This
    explicit guard also prevents a browser link, image tag, or prefetch from
    invoking a financial action. Direct service tests have no request object.
    """

    request = getattr(frappe.local, "request", None)
    if request is not None and request.method != "POST":
        frappe.throw("State-changing extension actions require HTTP POST.", frappe.PermissionError)


def get_active_requester_identity():
    """Return a verified identity mapping or ``None`` without raising."""

    if frappe.session.user == "Guest":
        return None
    rows = frappe.db.sql(
        """
        SELECT identity.name, identity.zalo_user
        FROM `tabLunch Extension Identity` identity
        INNER JOIN `tabUser` user ON user.name = identity.frappe_user
        INNER JOIN `tabZalo User Map` zalo_user ON zalo_user.name = identity.zalo_user
        WHERE identity.frappe_user = %s
          AND identity.enabled = 1
          AND user.enabled = 1
          AND zalo_user.is_active = 1
        LIMIT 1
        """,
        (frappe.session.user,),
        as_dict=True,
    )
    return rows[0] if rows else None


def require_requester_identity():
    """Return the Zalo identity bound to the authenticated Frappe user.

    The legacy public pages pass ``zalo_id`` in a URL. That value is never
    accepted here because it is not an authenticated identity. A System
    Manager must create the explicit mapping before a user can submit a
    financial request through these APIs.
    """

    if frappe.session.user == "Guest":
        frappe.throw("Yêu cầu này cần phiên đăng nhập đã xác thực.", frappe.PermissionError)

    identity = get_active_requester_identity()
    if not identity or not identity.zalo_user:
        frappe.throw(
            "Tài khoản chưa được quản trị viên liên kết với người dùng Zalo; "
            "không thể xác minh chủ sở hữu yêu cầu.",
            frappe.PermissionError,
        )

    return identity
