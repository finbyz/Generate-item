"""Copy the old Commercial T&C field values of existing Sales Orders (including
submitted ones) into the `commercial` child table (label/value rows).

Safe to re-run: a label that already has a row is left alone, and a row is only
added when the old field has a value. Rows are inserted straight into the child
table, so the Sales Order itself (status, modified, version log) is not touched.
"""
import frappe
from frappe.utils import now

# Same labels and order as COMMERCIAL_LABELS in public/js/sales_order.js
FIELD_TO_LABEL = [
	("custom_price_basis", "Price Basis"),
	("custom_validity", "Validity"),
	("custom_transit_insurance", "Transit Insurance"),
	("custom_tpi_agency_charges", "TPI Agency Charges"),
	("custom_legal_requirement", "Legal Requirement"),
	("custom_bank_charges", "Bank Charges"),
	("custom_packing_and_forwarding", "Packing and Forwarding"),
	("custom_painting_specification", "Painting Specification"),
	("custom_drawing_approvalqap", "Drawing Approval-QAP"),
	("custom_api_monogram", "API Monogram"),
	("custom_eway_bill", "E-Way Bill"),
	("mrb_documents_required", "MRB Documents Required"),
	("retention_percentage", "Retention Percentage"),
	("custom_mode_of_dispatch", "Mode of Dispatch"),
	("custom_freight_charges", "Freight Charges"),
	("custom_delivery", "Delivery"),
	("custom_inspection", "Inspection"),
	("custom_test_certificate", "Test Certificate"),
	("custom_liquidate_damage", "Liquidate Damage"),
	("custom_packing_type", "Packing Type"),
	("custom_qsl_no", "QSL No."),
	("custom_manufacturing_clearance", "Manufacturing Clearance"),
	("custom_ce_marking", "CE Marking"),
	("custom_repeat_order_ref", "Repeat Order Ref."),
]


def execute():
	# Patches run before migrate syncs fixtures, and the `commercial` field on Sales Order comes
	# from the fixtures. Sync them here first, otherwise this patch would find no field, do nothing
	# and still be logged as done.
	frappe.reload_doc("generate_item", "doctype", "commercial")
	if not frappe.get_meta("Sales Order").has_field("commercial"):
		from frappe.utils.fixtures import sync_fixtures

		sync_fixtures("generate_item")
		frappe.clear_cache(doctype="Sales Order")

	meta = frappe.get_meta("Sales Order")
	if not meta.has_field("commercial"):
		frappe.throw("Sales Order has no `commercial` table field, so the Commercial table cannot be backfilled.")

	mapping = [(f, l) for f, l in FIELD_TO_LABEL if meta.has_field(f)]
	if not mapping:
		frappe.throw("None of the old Commercial T&C fields exist on Sales Order.")

	fieldnames = [f for f, _ in mapping]
	orders = frappe.get_all("Sales Order", fields=["name", "owner", *fieldnames], limit_page_length=0)

	existing = {}
	for r in frappe.get_all(
		"Commercial",
		filters={"parenttype": "Sales Order", "parentfield": "commercial"},
		fields=["parent", "label", "idx"],
		limit_page_length=0,
	):
		d = existing.setdefault(r.parent, {"labels": set(), "max_idx": 0})
		d["labels"].add(r.label)
		d["max_idx"] = max(d["max_idx"], r.idx or 0)

	ts = now()
	added_rows = added_orders = 0
	for so in orders:
		info = existing.get(so.name, {"labels": set(), "max_idx": 0})
		idx = info["max_idx"]
		is_mrb_yes = (so.get("mrb_documents_required") or "").strip() == "Yes"
		touched = False
		for fieldname, label in mapping:
			value = so.get(fieldname)
			value = str(value).strip() if value is not None else ""
			if not value or label in info["labels"]:
				continue
			# Same rule as the form: Retention row only when MRB = Yes
			if label == "Retention Percentage" and not is_mrb_yes:
				continue
			idx += 1
			frappe.get_doc(
				{
					"doctype": "Commercial",
					"name": frappe.generate_hash(length=10),
					"parent": so.name,
					"parenttype": "Sales Order",
					"parentfield": "commercial",
					"idx": idx,
					"label": label,
					"value": value,
					"owner": so.owner,
					"creation": ts,
					"modified": ts,
					"modified_by": "Administrator",
				}
			).db_insert()
			added_rows += 1
			touched = True
		added_orders += touched

	frappe.db.commit()
	print(f"Commercial backfill: {added_rows} rows added on {added_orders} Sales Orders")
