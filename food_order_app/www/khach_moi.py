import frappe
from food_order_app.conference import access
from food_order_app.vptutq_event_pages import get_page_context


def get_context(context):
    request=getattr(frappe.local,"request",None)
    if request and request.args.to_dict(flat=False)=={"view":["organization-catalog"]}:
        context.no_cache=1
        access.no_store()
        frappe.flags.redirect_location="/danh-muc-dung-chung"
        raise frappe.Redirect(303)
    get_page_context(context, "directory")
