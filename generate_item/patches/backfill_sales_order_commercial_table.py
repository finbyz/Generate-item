"""Copy the old Commercial T&C field values of existing Sales Orders (including
submitted ones) into the `commercial` child table (label/value rows).

Rules:
* Every Sales Order ends up with one row per label, in the order of FIELD_TO_LABEL, except
  Retention Percentage, which gets a row only when MRB Documents Required = Yes (same as the form).
* If the old field has a value, that value is copied into the row.
* If the old field is empty, the row is still created, with an empty value (same as the form).
* Safe to re-run: a row that already has a value is never changed; an existing row with an empty
  value is filled from the old field only when the old field has a value.
* Rows are written straight into the child table, so the Sales Order itself (status, modified,
  version log) is not touched.
* Never breaks `bench migrate`: any problem is logged and the patch ends normally. A Sales Order
  that fails is rolled back on its own and the others carry on.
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
	try:
		_backfill()
	except Exception:
		# A problem here must never stop bench migrate.
		try:
			frappe.db.rollback()
			frappe.log_error(title="Commercial backfill failed (migrate continued)")
		except Exception:
			pass
		print("Commercial backfill: skipped because of an error, see Error Log. Migrate is not stopped.")


def _backfill():
	# Patches run before migrate syncs fixtures, and the `commercial` field on Sales Order comes
	# from the fixtures. Try to sync them here first; if that fails, carry on and check the field.
	try:
		frappe.reload_doc("generate_item", "doctype", "commercial")
		if not frappe.get_meta("Sales Order").has_field("commercial"):
			from frappe.utils.fixtures import sync_fixtures

			sync_fixtures("generate_item")
			frappe.clear_cache(doctype="Sales Order")
	except Exception:
		try:
			frappe.db.rollback()
			frappe.log_error(title="Commercial backfill: could not sync fixtures first")
		except Exception:
			pass

	meta = frappe.get_meta("Sales Order")
	if not meta.has_field("commercial"):
		print("Commercial backfill: Sales Order has no `commercial` table field yet, nothing done.")
		return

	mapping = [(f, l) for f, l in FIELD_TO_LABEL if meta.has_field(f)]
	if not mapping:
		print("Commercial backfill: none of the old Commercial T&C fields exist on Sales Order, nothing done.")
		return

	fieldnames = [f for f, _ in mapping]
	orders = frappe.get_all("Sales Order", fields=["name", "owner", *fieldnames], limit_page_length=0)

	# existing rows per order: label -> {name, value}
	existing = {}
	for r in frappe.get_all(
		"Commercial",
		filters={"parenttype": "Sales Order", "parentfield": "commercial"},
		fields=["name", "parent", "label", "value", "idx"],
		limit_page_length=0,
	):
		d = existing.setdefault(r.parent, {"rows": {}, "max_idx": 0})
		d["rows"][r.label] = r
		d["max_idx"] = max(d["max_idx"], r.idx or 0)

	ts = now()
	added = filled = changed_orders = failed = 0
	for so in orders:
		info = existing.get(so.name, {"rows": {}, "max_idx": 0})
		idx = info["max_idx"]
		touched = False
		is_mrb_yes = (so.get("mrb_documents_required") or "").strip() == "Yes"
		savepoint = "commercial_backfill"
		try:
			frappe.db.savepoint(savepoint)
			for fieldname, label in mapping:
				value = so.get(fieldname)
				value = str(value).strip() if value is not None else ""
				# Same rule as the form: Retention row only when MRB = Yes
				if label == "Retention Percentage" and not is_mrb_yes:
					continue
				row = info["rows"].get(label)
				if row:
					# Row exists: only fill it when it is empty and the old field has a value
					if value and not (row.value or "").strip():
						frappe.db.set_value("Commercial", row.name, "value", value, update_modified=False)
						filled += 1
						touched = True
					continue
				# No row for this label yet: add it (empty value when the old field is empty)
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
				added += 1
				touched = True
			changed_orders += touched
		except Exception:
			failed += 1
			try:
				frappe.db.rollback(save_point=savepoint)
				frappe.log_error(title=f"Commercial backfill failed for Sales Order {so.name} (skipped)")
			except Exception:
				pass

	frappe.db.commit()
	print(
		f"Commercial backfill: {added} rows added, {filled} blank rows filled, "
		f"on {changed_orders} Sales Orders" + (f", {failed} Sales Orders skipped (see Error Log)" if failed else "")
	)
