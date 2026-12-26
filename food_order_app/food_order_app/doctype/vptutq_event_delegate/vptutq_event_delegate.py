from frappe.model.document import Document
from food_order_app.vptutq_events.grants import validate_grant


class VPTUTQEventDelegate(Document):
    def validate(self):
        validate_grant(self, target_field='event', required_role='Admin')
