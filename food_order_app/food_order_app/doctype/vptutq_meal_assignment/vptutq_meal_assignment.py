from frappe.model.document import Document
from food_order_app.vptutq_events.grants import validate_grant


class VPTUTQMealAssignment(Document):
    def validate(self):
        validate_grant(self, target_field='event_meal', required_role='Quản trị bếp')
