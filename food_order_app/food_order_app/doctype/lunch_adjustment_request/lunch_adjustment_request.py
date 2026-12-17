import frappe
from frappe.model.document import Document

from food_order_app.lunch_extensions.feature_flags import require_lunch_extensions_enabled


class LunchAdjustmentRequest(Document):
    """Protect immutable request intent and the extension state machine."""

    _IMMUTABLE_FIELDS = (
        "source",
        "request_type",
        "idempotency_key",
        "session",
        "target_zalo_user",
        "menu_item",
        "quantity",
        "requested_identity",
        "requested_vote_auth_session",
        "requested_at",
    )

    _ALLOWED_TRANSITIONS = {
        "Pending": {"Approved", "Rejected", "Superseded"},
        "Processing": {"Approved"},
        "Approved": set(),
        "Rejected": set(),
        "Superseded": set(),
    }

    def before_insert(self):
        # Also protects a future internal caller or generic REST attempt that
        # might bypass the whitelisted workflow.
        require_lunch_extensions_enabled()

    def before_save(self):
        # A Desk or generic REST update must not change request state while the
        # whole extension is disabled.
        require_lunch_extensions_enabled()

    def on_trash(self):
        require_lunch_extensions_enabled()

    def validate(self):
        if self.is_new():
            self._validate_new_request()
            return

        previous = frappe.db.get_value(
            "Lunch Adjustment Request",
            self.name,
            list(self._IMMUTABLE_FIELDS) + ["status"],
            as_dict=True,
            for_update=True,
        )
        for fieldname in self._IMMUTABLE_FIELDS:
            if str(getattr(self, fieldname, "") or "") != str(previous.get(fieldname, "") or ""):
                frappe.throw(f"Request field {fieldname} is immutable after creation.")

        previous_status = previous.status
        if self.status == "Pending" and previous_status in ("Approved", "Rejected"):
            if self.source == "User Request" and frappe.db.exists(
                "Lunch Adjustment Undo",
                {"name": self.flags.reopen_from_undo, "adjustment_request": self.name, "original_status": previous_status},
            ):
                return
        if self.status != previous_status and self.status not in self._ALLOWED_TRANSITIONS.get(previous_status, set()):
            frappe.throw(f"Invalid lunch adjustment state transition: {previous_status} -> {self.status}.")
        if self.status == "Rejected" and not (self.rejection_reason or "").strip():
            frappe.throw("A rejection reason is required.")

    def _validate_new_request(self):
        if self.source == "User Request":
            if self.status != "Pending" or not (self.requested_identity or self.requested_vote_auth_session):
                frappe.throw("User requests must be created as Pending with a verified identity or Vote session.")
            if self.requested_vote_auth_session:
                vote_session = frappe.db.get_value(
                    "Vote Auth Session",
                    self.requested_vote_auth_session,
                    ["lunch_session", "zalo_user", "status"],
                    as_dict=True,
                )
                if (
                    not vote_session
                    or vote_session.status != "Authenticated"
                    or vote_session.lunch_session != self.session
                    or vote_session.zalo_user != self.target_zalo_user
                ):
                    frappe.throw("User request Vote session is missing, inactive, or does not match its target.")
        elif self.source == "Admin Direct":
            if self.status != "Processing":
                frappe.throw("Admin direct operations must begin in Processing state.")
        else:
            frappe.throw("Invalid lunch adjustment request source.")

        if self.request_type == "Supplement":
            if not self.menu_item or int(self.quantity or 0) < 1:
                frappe.throw("Supplement requests require a menu item and positive quantity.")
        elif self.request_type == "Cancellation":
            if not self.selected_orders:
                frappe.throw("Cancellation requests require exact selected Lunch Orders.")
        else:
            frappe.throw("Invalid lunch adjustment request type.")
