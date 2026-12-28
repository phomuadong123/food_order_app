from food_order_app.verified_web import require_profile, site_page


def get_context(context):
    context.no_cache = 1
    # OAuth may identify a new/inactive account without authorizing any
    # financial operation. Land on the pending view instead of starting
    # another OAuth round-trip. Payment APIs keep the default active gate.
    context.verified_web = site_page("payment", "/payment", allow_inactive=True)
    person, row = require_profile("payment", allow_inactive=True, return_row=True)
    context.payment_activation_pending = not (person.is_active and row.is_active)
