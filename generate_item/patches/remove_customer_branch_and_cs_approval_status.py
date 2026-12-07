import frappe

SETTINGS = "Customer Supplier Workflow Settings"
FIELDNAMES = ("branch", "cs_approval_status")


def execute():
	"""Remove the old approval fields from Customer only.

	Customer approval now runs through the standard Workflow "Customer Approval"
	(workflow_state). The old Branch and Approval Status (cs_approval_status)
	custom fields are no longer used, and cs_approval_status showed "Draft" on
	approved customers. Supplier fields and settings are not touched.

	Safe to re-run. DB columns and saved values are kept.
	"""
	# Stop the settings code from re-creating Customer fields.
	if frappe.db.exists("DocType", SETTINGS):
		frappe.db.set_single_value(SETTINGS, "enable_customer_approval", 0)

	for fieldname in FIELDNAMES:
		name = f"Customer-{fieldname}"
		if frappe.db.exists("Custom Field", name):
			# Also deletes the field's Property Setters.
			frappe.delete_doc("Custom Field", name, ignore_permissions=True, force=True)

	# Leftover Property Setters, for a field already deleted.
	for setter in frappe.get_all(
		"Property Setter",
		filters={"doc_type": "Customer", "field_name": ["in", FIELDNAMES]},
		pluck="name",
	):
		frappe.delete_doc("Property Setter", setter, ignore_permissions=True, force=True)

	frappe.clear_cache(doctype="Customer")
