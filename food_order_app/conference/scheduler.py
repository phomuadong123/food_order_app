"""Private VPTUTQ deadline worker; no provider calls or web RPC."""

import frappe
from frappe.utils import now_datetime

from food_order_app.conference import api


def close_due_conferences():
    """Seal due conferences even if nobody visits a page.

    Scan bounded, ordered batches of eligible IDs. Commit each complete
    closure (status, snapshot, and its audit) atomically; a failed item is
    rolled back and retried next tick without starving later healthy rows.
    The normal manual and response paths take the same conference row lock.
    """
    cutoff = now_datetime()
    after = None
    while True:
        cursor_sql = ""
        values = [api.OPEN, api.EXPIRED, cutoff]
        if after is not None:
            cursor_sql = " AND (deadline > %s OR (deadline = %s AND name > %s))"
            values.extend((after[0], after[0], after[1]))
        rows = frappe.db.sql(
            """
            SELECT name, deadline FROM `tabMeal Conference`
            WHERE status IN (%s, %s) AND deadline IS NOT NULL AND deadline <= %s
            """ + cursor_sql + " ORDER BY deadline, name LIMIT 100",
            tuple(values), as_dict=True,
        )
        if not rows:
            return
        after = (rows[-1].deadline, rows[-1].name)
        for row in rows:
            try:
                conf = api._conference(row.name, lock=True)
                api._close_if_due_locked(conf)
                frappe.db.commit()
            except Exception:
                frappe.db.rollback()
                # Keep underlying private business data and provider credentials
                # out of errors; use the internal conference identifier to retry.
                frappe.logger("conference_deadline").error(
                    "Automatic conference closure failed for %s; will retry", row.name)
        if len(rows) < 100:
            return
