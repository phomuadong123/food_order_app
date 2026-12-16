"""Authorization for Vote extensions from verified Zalo identity and map role.

The existing Zalo callback establishes the opaque Vote cookie.  The extension
then reads the current active ``Zalo User Map`` record for every operation.
There is no second Grant, Identity snapshot, Desk role, or client-supplied
``zalo_id`` authorization path.
"""

from dataclasses import dataclass

import frappe

from food_order_app.lunch_extensions.vote_auth import (
    get_current_vote_principal,
    require_vote_csrf,
)


MANAGER_ROLES = frozenset({"Admin", "Quản trị bếp"})


@dataclass(frozen=True)
class ExtensionPrincipal:
    """A currently verified Zalo user for one Vote extension request."""

    zalo_user: str
    vote_session: str
    role: str


def require_post_for_mutation():
    """Reject state-changing HTTP GET requests."""

    request = getattr(frappe.local, "request", None)
    if request is not None and request.method != "POST":
        frappe.throw("State-changing extension actions require HTTP POST.", frappe.PermissionError)


def require_extension_mutation_security(principal):
    """Require POST plus Vote-cookie CSRF for every extension mutation."""

    require_post_for_mutation()
    if principal and getattr(frappe.local, "request", None) is not None:
        require_vote_csrf()


def _current_map(zalo_user, *, for_update=False):
    if not zalo_user:
        return None
    rows = frappe.db.sql(
        """
        SELECT name, roles, is_active
        FROM `tabZalo User Map`
        WHERE name = %%s
        LIMIT 1%s
        """ % (" FOR UPDATE" if for_update else ""),
        (zalo_user,),
        as_dict=True,
    )
    return rows[0] if rows else None


def get_current_requester_principal(*, required=False):
    """Resolve only a server-issued Vote identity, never a URL identity."""

    vote = get_current_vote_principal(required=False)
    if not vote:
        if required:
            frappe.throw("Danh tính Vote hiện tại không khớp ngữ cảnh đã xác thực.", frappe.PermissionError)
        return None
    current = _current_map(vote.zalo_user)
    if not current or not current.is_active:
        if required:
            frappe.throw("Tài khoản Zalo không còn hoạt động.", frappe.PermissionError)
        return None
    return ExtensionPrincipal(
        zalo_user=current.name,
        vote_session=vote.vote_session,
        role=(current.roles or "User").strip() or "User",
    )


def get_current_manager_principal(*, for_update=False):
    """Require the current active map role on every manager read/mutation."""

    vote = get_current_vote_principal(required=False)
    if not vote:
        return None
    current = _current_map(vote.zalo_user, for_update=for_update)
    if not current or not current.is_active or (current.roles or "").strip() not in MANAGER_ROLES:
        return None
    return ExtensionPrincipal(
        zalo_user=current.name,
        vote_session=vote.vote_session,
        role=(current.roles or "").strip(),
    )


def require_lunch_manager():
    principal = get_current_manager_principal(for_update=True)
    if not principal:
        frappe.throw("Tài khoản này không có quyền Quản trị bếp hoặc Admin đang hiệu lực.", frappe.PermissionError)
    return principal


def can_manage_lunch_extensions():
    return bool(get_current_manager_principal())
