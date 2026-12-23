from food_order_app.verified_web import site_page


def get_context(context):
    context.no_cache = 1
    context.verified_web = site_page("payment", "/payment")
