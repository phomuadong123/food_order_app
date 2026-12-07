from frappe.model.document import Document

from food_order_app.lunch_extensions.feature_flags import require_lunch_extensions_enabled


class LunchExtensionIdentity(Document):
    """Explicit, administrator-owned mapping for secure requester identity."""

    def before_insert(self):
        # Do not allow a Desk or generic REST client to provision an identity
        # while the isolated extension is disabled.
        require_lunch_extensions_enabled()

    def before_save(self):
        require_lunch_extensions_enabled()

    def on_trash(self):
        require_lunch_extensions_enabled()
