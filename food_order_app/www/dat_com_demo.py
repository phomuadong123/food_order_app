import frappe

from food_order_app.conference.demo import demo_site, demo_vote


def get_context(context):
    context.no_cache = 1
    if not demo_site():
        raise frappe.DoesNotExistError
    demo_vote(frappe.form_dict.get("session"))
    frappe.flags.redirect_location = frappe.local.response["location"]
    raise frappe.Redirect
