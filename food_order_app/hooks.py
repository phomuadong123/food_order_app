app_name = "food_order_app"
from food_order_app.branding import SHORT

app_title = SHORT
app_publisher = "your name"
app_description = "Food ordering system"
app_email = "tuantigiatq@gmail.com"
app_license = "mit"

doc_events = {
    "Lunch Session": {
        "after_insert": "food_order_app.api.create_vote_link"
        # "on_update": "food_order_app.api.update_session_menu_items"
    },
    "Transaction": {
        "after_insert": "food_order_app.api.update_wallet_on_transaction"
    },
    "DocShare": {
        "on_trash": "food_order_app.food_order_app.doctype.zalo_user_map.zalo_user_map.guard_removed_share"
    },
}

# Conference deadlines are independent of the disabled legacy daily renewal
# and reminders below. Frappe's scheduler/worker must be enabled for this site.
scheduler_events = {
    "cron": {
        "* * * * *": ["food_order_app.conference.scheduler.close_due_conferences",
                      "food_order_app.vptutq_events.event_notifications.scheduled_notices",
                      "food_order_app.vptutq_events.inbound_polling.scheduled_inbound",
                      "food_order_app.vptutq_events.meal_service.finalize_due_meals",
                      "food_order_app.secure_oa.scheduled_refresh"],
        # Site timezone is explicitly checked by the new worker (ICT).
        "0 2 * * *": ["food_order_app.vptutq_events.follower_sync.nightly_sync"],
    },
}

# scheduler_events = {
#     "cron": {
#         # chạy 12h trưa mỗi ngày
#         "0 12 * * *": [
#             "food_order_app.api.check_and_renew_sessions"
#         ],

#         # chạy 9h sáng mỗi ngày
#         "0 9 * * *": [
#             "food_order_app.api.remind_vote_today"
#         ],
#     }
# }

fixtures = [
    "Workspace",
    "Role",
    "Custom Field",
    "Property Setter"
]
# Apps
# ------------------

# required_apps = []

# Each item in the list will be shown as an app in the apps page
# add_to_apps_screen = [
# 	{
# 		"name": "food_order_app",
# 		"icon": "utensils",
# 		"title": "Food Order App",
# 		"route": "/app/food_order_app",
# 		"has_permission": "food_order_app.api.permission.has_app_permission"
# 	}
# ]

# Includes in <head>
# ------------------

# include js, css files in header of desk.html
# app_include_css = "/assets/food_order_app/css/food_order_app.css"
# app_include_js = "/assets/food_order_app/js/food_order_app.js"

# include js, css files in header of web template
# web_include_css = "/assets/food_order_app/css/food_order_app.css"
# web_include_js = "/assets/food_order_app/js/food_order_app.js"

# include custom scss in every website theme (without file extension ".scss")
# website_theme_scss = "food_order_app/public/scss/website"

# include js, css files in header of web form
# webform_include_js = {"doctype": "public/js/doctype.js"}
# webform_include_css = {"doctype": "public/css/doctype.css"}

# include js in page
# page_js = {"page" : "public/js/file.js"}

# include js in doctype views
# doctype_js = {"doctype" : "public/js/doctype.js"}
# Zalo User Map uses its existing ``Quyền`` field as the single business-role
# source for the lunch extensions. No additional Desk action is attached.
doctype_js = {}
doctype_list_js = {
    "Lunch Session": "public/js/lunch_session_list.js",
    "Lunch Order": "public/js/lunch_order_list.js"
}
# doctype_tree_js = {"doctype" : "public/js/doctype_tree.js"}
# doctype_calendar_js = {"doctype" : "public/js/doctype_calendar.js"}

# Svg Icons
# ------------------
# include app icons in desk
# app_include_icons = "food_order_app/public/icons.svg"

# Home Pages
# ----------

# Website home for public Zalo users; preserve native Frappe Desk/user home.
get_website_user_home_page = "food_order_app.dashboard_web.guest_dashboard_home"
# home_page = "login"

# website user home page (by Role)
# role_home_page = {
# 	"Role": "home_page"
# }

# Generators
# ----------

# automatically create page for each record of this doctype
# website_generators = ["Web Page"]

# automatically load and sync documents of this doctype from downstream apps
# importable_doctypes = [doctype_1]

# Jinja
# ----------

# add methods and filters to jinja environment
# jinja = {
# 	"methods": "food_order_app.utils.jinja_methods",
# 	"filters": "food_order_app.utils.jinja_filters"
# }

# Installation
# ------------

# before_install = "food_order_app.install.before_install"
# after_install = "food_order_app.install.after_install"

# Uninstallation
# ------------

# before_uninstall = "food_order_app.uninstall.before_uninstall"
# after_uninstall = "food_order_app.uninstall.after_uninstall"

# Integration Setup
# ------------------
# To set up dependencies/integrations with other apps
# Name of the app being installed is passed as an argument

# before_app_install = "food_order_app.utils.before_app_install"
# after_app_install = "food_order_app.utils.after_app_install"

# Integration Cleanup
# -------------------
# To clean up dependencies/integrations with other apps
# Name of the app being uninstalled is passed as an argument

# before_app_uninstall = "food_order_app.utils.before_app_uninstall"
# after_app_uninstall = "food_order_app.utils.after_app_uninstall"

# Desk Notifications
# ------------------
# See frappe.core.notifications.get_notification_config

# notification_config = "food_order_app.notifications.get_notification_config"

# Permissions
# -----------
# Permissions evaluated in scripted ways

# permission_query_conditions = {
# 	"Event": "frappe.desk.doctype.event.event.get_permission_query_conditions",
# }
#
# has_permission = {
# 	"Event": "frappe.desk.doctype.event.event.has_permission",
# }

# Document Events
# ---------------
# Hook on document methods and events

# doc_events = {
# 	"*": {
# 		"on_update": "method",
# 		"on_cancel": "method",
# 		"on_trash": "method"
# 	}
# }

# Scheduled Tasks
# ---------------


# 	"weekly": [
# 		"food_order_app.tasks.weekly"
# 	],
# 	"monthly": [
# 		"food_order_app.tasks.monthly"
# 	],
# }

# Testing
# -------

# before_tests = "food_order_app.install.before_tests"

# Extend DocType Class
# ------------------------------
#
# Specify custom mixins to extend the standard doctype controller.
# extend_doctype_class = {
# 	"Task": "food_order_app.custom.task.CustomTaskMixin"
# }

# Overriding Methods
# ------------------------------
#
# override_whitelisted_methods = {
# 	"frappe.desk.doctype.event.event.get_events": "food_order_app.event.get_events"
# }
#
# each overriding function accepts a `data` argument;
# generated from the base implementation of the doctype dashboard,
# along with any modifications made in other Frappe apps
# override_doctype_dashboards = {
# 	"Task": "food_order_app.task.get_dashboard_data"
# }

# exempt linked doctypes from being automatically cancelled
#
# auto_cancel_exempted_doctypes = ["Auto Repeat"]

# Ignore links to specified DocTypes when deleting documents
# -----------------------------------------------------------

# ignore_links_on_delete = ["Communication", "ToDo"]

# Request Events
# ----------------
before_request = [
    "food_order_app.public_gateway.guard_request",
    "food_order_app.lunch_extensions.feature_flags.disable_vote_page_cache",
    "food_order_app.dashboard_web.disable_dashboard_page_cache",
    "food_order_app.demo_access.check_request",
]
after_request = ["food_order_app.conference.access.protect_response"]

# Job Events
# ----------
# before_job = ["food_order_app.utils.before_job"]
# after_job = ["food_order_app.utils.after_job"]

# User Data Protection
# --------------------

# user_data_fields = [
# 	{
# 		"doctype": "{doctype_1}",
# 		"filter_by": "{filter_by}",
# 		"redact_fields": ["{field_1}", "{field_2}"],
# 		"partial": 1,
# 	},
# 	{
# 		"doctype": "{doctype_2}",
# 		"filter_by": "{filter_by}",
# 		"partial": 1,
# 	},
# 	{
# 		"doctype": "{doctype_3}",
# 		"strict": False,
# 	},
# 	{
# 		"doctype": "{doctype_4}"
# 	}
# ]

# Authentication and authorization
# --------------------------------

# auth_hooks = [
# 	"food_order_app.auth.validate"
# ]

# Automatically update python controller files with type annotations for this app.
# export_python_type_annotations = True

# default_log_clearing_doctypes = {
# 	"Logging DocType Name": 30  # days to retain logs
# }

# Translation
# ------------
# List of apps whose translatable strings should be excluded from this app's translations.
# ignore_translatable_strings_from = []



jinja = {"methods": ["food_order_app.branding.vptutq_brand"]}
after_migrate = ["food_order_app.conference.demo.install_roles"]
