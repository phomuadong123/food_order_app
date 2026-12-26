"""R5 additive migration; preserve prior business state and historical evidence."""
import frappe


def execute():
    for table in ("VPTUTQ Event Notice","VPTUTQ Meal Notice"):
        frappe.db.sql(f"""
            UPDATE `tab{table}` SET verification_state='Legacy unverified'
            WHERE state='Sent' AND (verification_state IS NULL OR verification_state='' OR verification_state='Not evaluated')
        """)
        frappe.db.sql(f"""
            UPDATE `tab{table}` SET verification_state='Failed confirmed'
            WHERE state='Failed' AND failure_code='provider_rejected'
            AND (verification_state IS NULL OR verification_state='' OR verification_state='Not evaluated')
        """)
