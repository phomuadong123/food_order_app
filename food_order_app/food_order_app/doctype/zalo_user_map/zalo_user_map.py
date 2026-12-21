"""Keep business authority on the existing Zalo User Map role field."""

import frappe
from frappe.model.document import Document

from food_order_app.lunch_extensions.audit import write_audit
from food_order_app.lunch_extensions.feature_flags import lunch_extensions_enabled


class ZaloUserMap(Document):
    def validate(self):
        previous = self.get_doc_before_save()
        previous_role = (previous.get("roles") if previous else "") or "User"
        previous_active = bool(previous.get("is_active")) if previous else False
        current_role = (self.get("roles") or "User").strip() or "User"
        current_active = bool(self.get("is_active"))
        changed = previous_role != current_role or previous_active != current_active
        self.flags.lunch_extension_role_change = {
            "changed": changed,
            "previous_role": previous_role,
            "previous_active": previous_active,
        }
        # Lunch Management owned this full Desk operation before Req38--42.
        # The extension reads the current map server-side for each request;
        # enabling it must not remove the established business authority.

    def on_update(self):
        if not lunch_extensions_enabled():
            return
        change = getattr(self.flags, "lunch_extension_role_change", None) or {}
        if not change.get("changed"):
            return
        # The audit is append-only, while the active role itself remains the
        # only authority source. No Grant/Identity snapshot is created.
        write_audit(
            action="Zalo User Map Role Changed",
            outcome="Succeeded",
            target_zalo_user=self.name,
            details={
                "previous_role": change.get("previous_role") or "User",
                "role": (self.roles or "User").strip() or "User",
                "previous_is_active": bool(change.get("previous_active")),
                "is_active": bool(self.is_active),
            },
        )
