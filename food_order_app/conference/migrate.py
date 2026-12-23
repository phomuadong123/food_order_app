import frappe

from food_order_app.conference import access


def link_legacy_invitations():
    guests = frappe.get_all("Conference Guest", filters={"zalo_verified": 1},
                            fields=["name", "zalo_id"])
    by_guest = {}
    for guest in guests:
        if not guest.zalo_id:
            continue
        user = frappe.db.get_value(access.MAP, {"zalo_id": guest.zalo_id}, "name")
        if user:
            by_guest[guest.name] = user
            frappe.db.set_value("Conference Guest", guest.name, "zalo_user", user, update_modified=False)
    if not by_guest:
        return
    rows = frappe.get_all("Conference Invitation", fields=["name", "conference", "guest", "zalo_user"],
                          order_by="responded_on desc, creation asc, name asc")
    linked = {(row.conference, row.zalo_user) for row in rows if row.zalo_user}
    for row in rows:
        user = by_guest.get(row.guest)
        key = (row.conference, user)
        if user and not row.zalo_user and key not in linked:
            frappe.db.set_value("Conference Invitation", row.name, "zalo_user", user, update_modified=False)
            linked.add(key)


def execute():
    link_legacy_invitations()
