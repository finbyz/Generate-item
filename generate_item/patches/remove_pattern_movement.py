# Copyright (c) 2026, Finbyz and contributors
# For license information, please see license.txt

"""Remove the Pattern Movement DocType and everything that hangs on it (PT, 08-Dec-2026).

Pattern Set Transfer now carries the Purchase Order functionality, so Pattern Movement is retired.

Safe to run on any site, and to run again:
- a site that never had Pattern Movement ends up unchanged
- a site that still has SUBMITTED Pattern Movements is NOT touched: nothing is deleted, a message is
  printed and logged. Cancel those movements first (their Stock Entries are cancelled with them and the
  Pattern Set location is restored), then run `bench --site <site> migrate` again.
"""

import frappe

DOCTYPES = ("Pattern Movement", "Pattern Movement Item")


def execute():
	# Leftovers (tables, Stock Entry column) are cleaned even when the DocType is already gone.
	submitted = 0
	if frappe.db.table_exists("Pattern Movement"):
		submitted = frappe.db.sql("select count(*) from `tabPattern Movement` where docstatus = 1")[0][0]
	if submitted:
		msg = (
			f"Pattern Movement was NOT removed: {submitted} submitted Pattern Movement(s) exist. "
			"Cancel them first, then run migrate again."
		)
		print(msg)
		frappe.log_error(title="Remove Pattern Movement skipped", message=msg)
		return

	# 1. The Stock Entry link to Pattern Movement
	if frappe.db.exists("Custom Field", "Stock Entry-custom_pattern_movement"):
		frappe.delete_doc("Custom Field", "Stock Entry-custom_pattern_movement", force=1, ignore_permissions=True)

	# 2. Draft and cancelled records.
	# Deleted straight from the database, not with frappe.delete_doc(): by now the app no longer has the
	# Pattern Movement code, so loading the document class fails with "Module import failed".
	if frappe.db.exists("DocType", "Pattern Movement") and frappe.db.table_exists("Pattern Movement"):
		names = frappe.get_all("Pattern Movement", pluck="name")
		if names:
			for child in ("Pattern Movement Item",):
				if frappe.db.table_exists(child):
					frappe.db.delete(child, {"parent": ["in", names]})
			frappe.db.delete("Pattern Movement", {"name": ["in", names]})
			frappe.db.delete("Version", {"ref_doctype": "Pattern Movement", "docname": ["in", names]})
			frappe.db.delete("Comment", {"reference_doctype": "Pattern Movement", "reference_name": ["in", names]})
			frappe.db.delete("DocShare", {"share_doctype": "Pattern Movement", "share_name": ["in", names]})

	# 3. Report and print formats
	for doctype, name in (
		("Report", "Pending Pattern Movement"),
		("Print Format", "Pattern Movement"),
		("Print Format", "Steelstrong Modern Pattern Movement"),
	):
		if frappe.db.exists(doctype, name):
			frappe.delete_doc(doctype, name, force=1, ignore_permissions=True)

	# 4. Customisations on the DocType
	for doctype in DOCTYPES:
		frappe.db.delete("Property Setter", {"doc_type": doctype})
		frappe.db.delete("Custom Field", {"dt": doctype})
		frappe.db.delete("Custom DocPerm", {"parent": doctype})

	# 5. The DocTypes themselves (parent first)
	for doctype in DOCTYPES:
		if frappe.db.exists("DocType", doctype):
			frappe.delete_doc("DocType", doctype, force=1, ignore_permissions=True)

	# 6. Database leftovers: the tables and the Stock Entry column
	for doctype in DOCTYPES:
		if frappe.db.table_exists(doctype):
			frappe.db.sql_ddl(f"drop table `tab{doctype}`")
	if frappe.db.has_column("Stock Entry", "custom_pattern_movement"):
		frappe.db.sql_ddl("alter table `tabStock Entry` drop column `custom_pattern_movement`")

	frappe.clear_cache()
	print("Pattern Movement removed.")
