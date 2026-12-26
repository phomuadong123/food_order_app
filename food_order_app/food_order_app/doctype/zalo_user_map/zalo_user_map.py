"""Keep business authority on the existing Zalo User Map role field."""

import frappe
from frappe.model.document import Document

from food_order_app.lunch_extensions.audit import write_audit
from food_order_app.lunch_extensions.feature_flags import lunch_extensions_enabled
from food_order_app.lunch_extensions.vote_auth import revoke_map_sessions


def _can_change_map_authority():
    """Desk record maintenance does not itself grant business-role authority."""
    if frappe.session.user == "Administrator":
        return True
    if frappe.session.user == "Guest":
        return False
    return "System Manager" in frappe.get_roles(frappe.session.user)


def _authority(record):
    if not record:
        return ("User", False, False)
    return (
        (record.get("roles") or "User").strip() or "User",
        str(record.get("is_active") or "0") == "1" or record.get("is_active") is True,
        str(record.get("oa_follower") or "0") == "1" or record.get("oa_follower") is True,
    )


def _protected(record):
    return _authority(record) != ("User", False, False)


def _require_authority():
    if not _can_change_map_authority():
        frappe.throw(
            "Chỉ System Manager được thay đổi liên kết định danh, quyền hoặc trạng thái bảo vệ.",
            frappe.PermissionError,
        )


def _audit_map(document, action, details, *, link=True):
    if lunch_extensions_enabled():
        write_audit(action=action, outcome="Succeeded", target_zalo_user=document.name if link else None,
                    details=details)


class ZaloUserMap(Document):
    def validate(self):
        previous = self.get_doc_before_save()
        before, after = _authority(previous), _authority(self)
        # Verified OAuth can create a first, inactive ordinary profile. Its
        # existing Zalo identity may never be rebound as a routine Desk edit.
        rebound = bool(previous and previous.get("zalo_id") != self.get("zalo_id"))
        changed = before != after or rebound
        if changed:
            _require_authority()
        self.flags.lunch_extension_role_change = {
            "changed": changed,
            "previous_role": before[0], "role": after[0],
            "previous_is_active": before[1], "is_active": after[1],
            "previous_oa_follower": before[2], "oa_follower": after[2],
            "identity_changed": rebound,
        }

    def on_update(self):
        change = getattr(self.flags, "lunch_extension_role_change", None) or {}
        if change.get("changed"):
            # A role change, status change or rebind invalidates every scoped
            # login to this map, regardless of the optional audit feature.
            revoke_map_sessions([self.name])
            # No actual external identifier, old or new, in audit details.
            _audit_map(self, "Zalo User Map Role Changed", dict(change))

    def before_rename(self, old, new, merge=False):
        # Frappe links and the authorization session use the map document name.
        # A merge/reassignment is not ordinary profile maintenance.
        _require_authority()

    def after_rename(self, old, new, merge=False):
        # Frappe has now updated all Link fields, including session rows.
        revoke_map_sessions([old, new])
        _audit_map(self, "Zalo User Map Renamed", {"old_record": old, "merged": bool(merge)})

    def on_trash(self):
        if _protected(self):
            _require_authority()
            # Do not introduce a foreign-key link to a record being deleted.
            _audit_map(self, "Zalo User Map Deleted", {"map_record": self.name}, link=False)
        revoke_map_sessions([self.name])

    def validate_share(self, share):
        # The Frappe v15 DocShare controller calls the target document here.
        if _protected(self):
            _require_authority()
            _audit_map(self, "Zalo User Map Sharing Changed",
                       {"read": bool(share.get("read")), "write": bool(share.get("write")),
                        "share": bool(share.get("share")), "everyone": bool(share.get("everyone"))})


def guard_removed_share(doc, method=None):
    """Only apply the map lifecycle policy to shares of a Zalo User Map."""
    if doc.get("share_doctype") != "Zalo User Map":
        return
    record = frappe.get_doc("Zalo User Map", doc.get("share_name"))
    if _protected(record):
        _require_authority()
        _audit_map(record, "Zalo User Map Sharing Removed", {"removed": True})
