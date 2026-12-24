# Copyright (c) 2026, Finbyz and contributors
# For license information, please see license.txt

"""Pattern usage counter, driven by Purchase Receipt of Casting items (TASK42185).

Every casting received from a supplier was poured with one pattern. This module counts that
use on the pattern's Serial No (`Serial No.custom_pattern_usage_counter`).

Hooks on Purchase Receipt:
  before_submit  -> `before_submit`: find the pattern serial for every casting row and block the
                    submit with a clear message if anything is wrong or unclear.
  on_submit      -> `on_submit`: add the accepted qty to the counter.
  on_cancel      -> `on_cancel`: take the same qty back.

How the serial is found for a row (Item Group "Castings" and its sub-groups only):
  1. Casting Item -> Pattern Drawing No + Pattern Drawing Rev No (both must be filled).
  2. Pattern Set Component rows with exactly the same drawing no and rev no, in a Pattern Set that
     is submitted, enabled and has Status "Complete", and that have a Serial No.
  3. Of those serials keep the ones lying in a Warehouse of the receipt's Supplier
     (Warehouse.custom_supplier = Purchase Receipt supplier).
  4. Exactly one serial must remain. Zero or more than one blocks the submit.

The counter moves by the Accepted Qty in Stock UOM (field stock_qty on the receipt row). A return moves it back by the returned qty,
using the serial of the original receipt row. What was counted is kept on the receipt row
(`custom_pattern_usage_serial_no`, `custom_pattern_usage_qty`) so cancel always reverses exactly
what submit did, even if the Pattern Set changed in between.
"""

import frappe
from frappe import _
from frappe.utils import cint, flt
from frappe.utils.nestedset import get_descendants_of

CASTING_ITEM_GROUP = "Castings"
COUNTER_FIELD = "custom_pattern_usage_counter"
TITLE = "Pattern Usage Counter"


def _casting_groups():
	if not frappe.db.exists("Item Group", CASTING_ITEM_GROUP):
		return set()
	return {CASTING_ITEM_GROUP, *get_descendants_of("Item Group", CASTING_ITEM_GROUP)}


def _skip(doc):
	return bool(cint(doc.get("is_internal_transfer")))


def _supplier_warehouses(supplier):
	return frappe.get_all(
		"Warehouse",
		filters={"custom_supplier": supplier, "is_group": 0, "disabled": 0},
		pluck="name",
	)


def find_pattern_serial(item_code, supplier):
	"""Return (serial_no, error). Exactly one of them is None."""
	item = frappe.get_cached_value(
		"Item",
		item_code,
		["custom_pattern_drawing_no", "custom_pattern_drawing_rev_no"],
		as_dict=True,
	)
	drawing_no = ((item and item.custom_pattern_drawing_no) or "").strip()
	rev_no = ((item and item.custom_pattern_drawing_rev_no) or "").strip()
	if not drawing_no or not rev_no:
		return None, _(
			"Item {0} has no Pattern Drawing No or Pattern Drawing Rev No. Fill both on the Item."
		).format(frappe.bold(item_code))

	warehouses = _supplier_warehouses(supplier)
	if not warehouses:
		return None, _(
			"Supplier {0} has no Warehouse linked to it (Warehouse > Supplier). Link the supplier warehouse first."
		).format(frappe.bold(supplier))

	rows = frappe.db.sql(
		"""
		select c.serial_no, c.parent as pattern_set, p.status, p.docstatus,
			ifnull(p.disabled, 0) as disabled, ifnull(p.disable, 0) as disable_legacy,
			sn.warehouse, sn.status as serial_status, sn.custom_pattern_set as serial_set
		from `tabPattern Set Component` c
		inner join `tabPattern Set` p on p.name = c.parent
		left join `tabSerial No` sn on sn.name = c.serial_no
		where c.pattern_drawing_no = %(d)s and c.pattern_drawing_rev_no = %(r)s
			and ifnull(c.serial_no, '') != '' and p.docstatus != 2
		""",
		{"d": drawing_no, "r": rev_no},
		as_dict=True,
	)
	label = _("Pattern Drawing No {0}, Rev No {1}").format(frappe.bold(drawing_no), frappe.bold(rev_no))

	if not rows:
		return None, _("No Pattern Set component with a serial no found for {0} (item {1}).").format(
			label, frappe.bold(item_code)
		)

	usable = [
		r
		for r in rows
		if r.docstatus == 1 and r.status == "Complete" and not r.disabled and not r.disable_legacy
	]
	if not usable:
		return None, _("The Pattern Set for {0} is not Complete or not enabled: {1}.").format(
			label, ", ".join(frappe.bold(x) for x in sorted({r.pattern_set for r in rows}))
		)

	at_supplier = [r for r in usable if r.warehouse in warehouses]
	if not at_supplier:
		return None, _(
			"The Complete Pattern Set {0} for {1} has no serial no in a warehouse of supplier {2}."
		).format(
			", ".join(frappe.bold(x) for x in sorted({r.pattern_set for r in usable})),
			label,
			frappe.bold(supplier),
		)

	serials = sorted({r.serial_no for r in at_supplier})
	if len(serials) > 1:
		return None, _(
			"More than one pattern serial no lies at supplier {0} for {1}: {2}. Keep only one Complete Pattern Set there."
		).format(frappe.bold(supplier), label, ", ".join(frappe.bold(s) for s in serials))

	hit = at_supplier[0]
	if len({r.pattern_set for r in at_supplier}) > 1:
		return None, _("Serial No {0} is listed in more than one Pattern Set: {1}.").format(
			frappe.bold(hit.serial_no), ", ".join(frappe.bold(x) for x in sorted({r.pattern_set for r in at_supplier}))
		)
	if hit.serial_status != "Active":
		return None, _("Serial No {0} is {1}, it must be Active.").format(
			frappe.bold(hit.serial_no), frappe.bold(hit.serial_status or "-")
		)
	if hit.serial_set != hit.pattern_set:
		return None, _("Serial No {0} is linked to Pattern Set {1}, but the component belongs to {2}.").format(
			frappe.bold(hit.serial_no), frappe.bold(hit.serial_set or "-"), frappe.bold(hit.pattern_set)
		)
	return hit.serial_no, None


def before_submit(doc, method=None):
	if _skip(doc):
		return
	groups = _casting_groups()
	if not groups:
		return

	errors = []
	for row in doc.items:
		row.custom_pattern_usage_serial_no = None
		row.custom_pattern_usage_qty = 0

		item_group = frappe.get_cached_value("Item", row.item_code, "item_group")
		if item_group not in groups:
			continue

		# Accepted Qty in Stock UOM (stock_qty). It is always a whole number, so no check is made.
		qty = int(round(flt(row.stock_qty)))
		if not qty:
			continue  # nothing accepted, nothing to count

		if doc.get("is_return"):
			serial = _serial_of_original_row(doc, row)
			if serial:
				row.custom_pattern_usage_serial_no = serial
				row.custom_pattern_usage_qty = -abs(qty)
			continue  # original receipt was not counted (older receipt): nothing to take back

		serial, error = find_pattern_serial(row.item_code, doc.supplier)
		if error:
			errors.append(_("Row #{0}: {1}").format(row.idx, error))
			continue
		row.custom_pattern_usage_serial_no = serial
		row.custom_pattern_usage_qty = abs(qty)

	if errors:
		frappe.throw(
			"<br>".join(errors)
			+ "<br><br>"
			+ _("Please correct the Pattern Set data first, then submit the Purchase Receipt."),
			title=_(TITLE),
		)


def _serial_of_original_row(doc, row):
	if not row.get("purchase_receipt_item"):
		return None
	return frappe.db.get_value("Purchase Receipt Item", row.purchase_receipt_item, "custom_pattern_usage_serial_no")


def _move(doc, sign):
	moves = {}
	for row in doc.items:
		serial = row.get("custom_pattern_usage_serial_no")
		qty = cint(row.get("custom_pattern_usage_qty"))
		if serial and qty:
			moves[serial] = moves.get(serial, 0) + qty

	for serial, qty in moves.items():
		delta = sign * qty
		# one atomic statement, never below zero
		frappe.db.sql(
			f"""update `tabSerial No`
			set `{COUNTER_FIELD}` = greatest(ifnull(`{COUNTER_FIELD}`, 0) + %s, 0)
			where name = %s""",
			(delta, serial),
		)
		frappe.get_doc("Serial No", serial).add_comment(
			"Info",
			_("Pattern usage counter {0} by {1} for {2} {3}.").format(
				_("increased") if delta > 0 else _("decreased"), abs(delta), doc.doctype, doc.name
			),
		)


def on_submit(doc, method=None):
	_move(doc, 1)


def on_cancel(doc, method=None):
	_move(doc, -1)
