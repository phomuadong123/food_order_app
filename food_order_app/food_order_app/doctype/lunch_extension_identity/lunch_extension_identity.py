import frappe
from frappe.model.document import Document

from food_order_app.lunch_extensions.feature_flags import require_lunch_extensions_enabled


GRANT_FIELDS = (
    "extension_manager_grant_status",
    "extension_manager_grant_frappe_user",
    "extension_manager_grant_zalo_user",
    "extension_manager_grant_zalo_id",
    "extension_manager_grant_map_creation",
    "extension_manager_granted_by",
    "extension_manager_granted_at",
    "extension_manager_revoked_by",
    "extension_manager_revoked_at",
)


class LunchExtensionIdentity(Document):
    """Explicit, administrator-owned mapping for secure requester identity."""

    def validate(self):
        require_lunch_extensions_enabled()
        self._validate_optional_frappe_user()
        self._reject_direct_grant_mutation()

    def before_insert(self):
        require_lunch_extensions_enabled()

    def before_save(self):
        require_lunch_extensions_enabled()

    def on_trash(self):
        require_lunch_extensions_enabled()

    def _reject_direct_grant_mutation(self):
        """Keep grant lifecycle exclusively behind the extension API.

        System Managers retain their existing authority to create and maintain
        identity mappings.  Grant fields are different: even a generic Desk or
        REST write must not activate or revive an extension manager grant.
        Only the server-side grant API marks this document for such a change.
        """

        if getattr(self.flags, "lunch_extension_grant_api", False):
            return

        previous = self.get_doc_before_save()
        if previous:
            changed = any(self.get(fieldname) != previous.get(fieldname) for fieldname in GRANT_FIELDS)
            if changed:
                frappe.throw("Extension manager grants can only be changed by the extension authorization API.", frappe.PermissionError)
            return

        has_initial_grant = any(
            self.get(fieldname)
            for fieldname in GRANT_FIELDS
            if fieldname != "extension_manager_grant_status"
        ) or self.get("extension_manager_grant_status") not in (None, "", "Not Granted")
        if has_initial_grant:
            frappe.throw("A new identity cannot include an extension manager grant.", frappe.PermissionError)

    def _validate_optional_frappe_user(self):
        """Keep a linked Desk user unique without requiring one for Zalo-only Vote users.

        MariaDB stores an empty optional Link as an empty string, so a DocField
        ``unique`` constraint would allow at most one Zalo-only identity.  The
        Zalo User Map remains the required, database-unique identity; this
        validation preserves the former one-to-one rule only when a System
        Manager deliberately links a Frappe user.
        """

        if not self.frappe_user:
            return
        duplicate = frappe.db.sql(
            """
            SELECT name
            FROM `tabLunch Extension Identity`
            WHERE frappe_user = %s AND name != %s
            LIMIT 1
            """,
            (self.frappe_user, self.name or ""),
        )
        if duplicate:
            frappe.throw("Frappe User is already linked to another Lunch Extension Identity.")
