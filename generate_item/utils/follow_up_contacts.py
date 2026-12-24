# Copyright (c) 2026, FinByz Tech Pvt Ltd and contributors
# For license information, please see license.txt
"""Follow-up responsible persons on an approved Sales Order.

On an approved order the workflow lets only the SO Approval role edit the form, so Sales
updates the follow-up contacts through this method (button "Update Follow-up Contacts").
Only the follow_up_contacts table changes, nothing else on the order.
"""
import json

import frappe
from frappe import _

SALES_ROLES = {"Sales User", "Sales Manager", "System Manager"}
TRANSACTION_TYPES = ("PBG / ABG", "Drawing Approval", "QAP Approval", "MRB Document", "Payment")


@frappe.whitelist()
def update_follow_up_contacts(sales_order, contacts):
	if not (SALES_ROLES & set(frappe.get_roles())):
		frappe.throw(_("Only the Sales team can update the follow-up contacts."), frappe.PermissionError)
	frappe.has_permission("Sales Order", "read", sales_order, throw=True)
	doc = frappe.get_doc("Sales Order", sales_order)
	if doc.docstatus != 1:
		frappe.throw(_("Use this only on an approved Sales Order. On a draft, edit the Follow-up Responsible Persons table directly."))

	rows = json.loads(contacts) if isinstance(contacts, str) else (contacts or [])
	clean = []
	for i, r in enumerate(rows, 1):
		r = frappe._dict(r)
		if not (r.transaction_type or r.person_name or r.contact_no or r.email_address):
			continue
		if r.transaction_type not in TRANSACTION_TYPES:
			frappe.throw(_("Row {0}: select a valid Transaction Type.").format(i))
		if not (r.person_name or "").strip():
			frappe.throw(_("Row {0}: Person Name is required.").format(i))
		clean.append({"transaction_type": r.transaction_type, "person_name": r.person_name.strip(),
			"contact_no": (r.contact_no or "").strip(), "email_address": (r.email_address or "").strip()})

	doc.set("follow_up_contacts", clean)
	doc.save()
	doc.add_comment("Info", _("Follow-up contacts updated: {0} row(s).").format(len(clean)))
	return len(clean)
