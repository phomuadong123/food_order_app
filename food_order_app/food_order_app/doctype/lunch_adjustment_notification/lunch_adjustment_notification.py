from frappe.model.document import Document

from food_order_app.lunch_extensions.feature_flags import require_lunch_extensions_enabled


class LunchAdjustmentNotification(Document):
    """Outbox record only; no external delivery happens from this DocType."""

    def before_insert(self):
        require_lunch_extensions_enabled()

    def before_save(self):
        require_lunch_extensions_enabled()

    def on_trash(self):
        require_lunch_extensions_enabled()
