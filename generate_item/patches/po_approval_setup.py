# Copyright (c) 2026, Finbyz and contributors
# For license information, please see license.txt

"""Adds the read-only fields the PO approval rule is saved in. Safe to run again.

This patch only adds fields. It does not fill PO Approval Settings, does not create or
change any workflow and does not name one. Choose the workflow and enter the rows in
PO Approval Settings after the workflow exists on the site.
"""

import frappe
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields


def execute():
	ro = dict(read_only=1, no_copy=1, print_hide=1)
	create_custom_fields(
		{
			"Purchase Order": [
				dict(fieldname="custom_po_approval_section", fieldtype="Section Break", label="Approval Rule",
					insert_after="other_charges_calculation", collapsible=1),
				dict(fieldname="custom_po_create_roles", fieldtype="Small Text", label="Can Create (Roles)",
					insert_after="custom_po_approval_section", **ro),
				dict(fieldname="custom_po_checking_roles", fieldtype="Small Text", label="Can Check (Roles)",
					insert_after="custom_po_create_roles", **ro),
				dict(fieldname="custom_po_approver_role", fieldtype="Link", options="Role", label="Approver Role",
					insert_after="custom_po_checking_roles", **ro),
				dict(fieldname="custom_po_rule_note", fieldtype="Small Text", label="Rule Used",
					insert_after="custom_po_approver_role", **ro),
			]
		},
		update=True,
	)
