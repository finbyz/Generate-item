# Copyright (c) 2026, Finbyz and contributors
# For license information, please see license.txt

import frappe
from frappe.utils import add_to_date, now_datetime


def delete_abandoned_uploads(older_than_hours: int = 24) -> None:
	"""Delete PDFs attached to a SOP File form that was never saved. Runs daily.

	A file is stored as soon as it is attached, so it stays on the server if the form is closed.
	The age limit leaves forms that are still open alone.
	"""
	files = frappe.get_all(
		"File",
		filters={
			"attached_to_doctype": "SOP File",
			"creation": ["<", add_to_date(now_datetime(), hours=-older_than_hours)],
		},
		fields=["name", "attached_to_name"],
	)
	for file in files:
		if not frappe.db.exists("SOP File", file.attached_to_name):
			frappe.delete_doc("File", file.name, ignore_permissions=True, delete_permanently=True)
