# Copyright (c) 2026, Finbyz and contributors
# For license information, please see license.txt

"""One-time conversion: serial numbers for existing Pattern and Die items that already hold stock.

Problem: Pattern and Die items created before the automatic serial numbers have Has Serial No
off, and their stock has no serial numbers. ERPNext does not let Has Serial No be ticked on an
item that already has stock transactions, so these pieces cannot be used in a Pattern Set or by
the Pattern Usage Counter.

What this does, per item (each item in its own transaction):
  1. Material Issue of the current qty from every warehouse (at the warehouse valuation rate).
  2. Has Serial No is switched on directly in the database (the only way around the ERPNext rule).
  3. Material Receipt of the same qty into the same warehouse, at the same rate, with serial
     numbers `{Pattern Drawing No}-001`, `-002`, ... taken from the same counter that the Purchase
     Receipt uses (`pattern_serial._reserve_block`), so numbers never clash.
Quantity and stock value do not change. Only the serial numbers are new.

Items with no stock only get Has Serial No switched on, when `include_no_stock=1`.

Use (bench console or `bench execute`), always preview first:
    from generate_item.utils.pattern_serial_convert import run
    run(branch="Sanand")                      # preview, nothing is changed
    run(branch="Sanand", dry_run=0)           # real run
    run(branch="Sanand", items=["ITEM-1"], dry_run=0)
"""

import frappe
from frappe.utils import add_days, flt, nowdate, nowtime

from generate_item.utils.pattern_serial import (
	SERIAL_DIGITS,
	_pattern_groups,
	_reserve_block,
)


def find_items(items=None, include_no_stock=False):
	"""Pattern and Die items with Has Serial No off, with their stock per warehouse."""
	filters = {"item_group": ["in", list(_pattern_groups())], "has_serial_no": 0, "disabled": 0}
	if items:
		filters["name"] = ["in", items]
	out = []
	for it in frappe.get_all(
		"Item",
		filters=filters,
		fields=["name", "item_name", "custom_pattern_drawing_no", "has_batch_no"],
		order_by="name",
	):
		bins = frappe.db.sql(
			"""select b.warehouse, b.actual_qty, b.valuation_rate, w.company
			from `tabBin` b join `tabWarehouse` w on w.name = b.warehouse
			where b.item_code = %s and b.actual_qty != 0""",
			it.name,
			as_dict=True,
		)
		if not bins and not include_no_stock:
			continue
		it["bins"] = bins
		it["in_pattern_set"] = frappe.db.count(
			"Pattern Set Component", {"item_code": it.name, "docstatus": ["<", 2]}
		)
		out.append(it)
	return out


def check(it):
	"""Return the reasons an item cannot be converted (empty list when it is fine)."""
	errors = []
	drawing = (it.custom_pattern_drawing_no or "").strip()
	if it.bins and not drawing:
		errors.append("Pattern Drawing No is empty")
	if drawing and ("," in drawing or "\n" in drawing):
		errors.append("Pattern Drawing No has a comma or line break")
	if it.has_batch_no:
		errors.append("item uses batches")
	for b in it.bins:
		if flt(b.actual_qty) < 0:
			errors.append(f"negative stock in {b.warehouse}")
		elif abs(flt(b.actual_qty) - round(flt(b.actual_qty))) > 1e-9:
			errors.append(f"qty {b.actual_qty} in {b.warehouse} is not a whole number")
	return errors


def run(branch, items=None, dry_run=1, include_no_stock=0, posting_date=None):
	"""dry_run=1 only reports. dry_run=0 converts and commits item by item."""
	rows = find_items(items, bool(include_no_stock))
	result = {"converted": [], "skipped": [], "failed": [], "would_convert": []}
	for it in rows:
		errors = check(it)
		pieces = sum(int(round(flt(b.actual_qty))) for b in it.bins)
		label = {"item": it.name, "pieces": pieces, "warehouses": len(it.bins), "in_pattern_set": it.in_pattern_set}
		if errors:
			result["skipped"].append({**label, "why": "; ".join(errors)})
			continue
		if dry_run:
			result["would_convert"].append(label)
			continue
		try:
			label["serials"] = _convert_item(it, branch, posting_date or nowdate())
			frappe.db.commit()
			result["converted"].append(label)
		except Exception:
			frappe.db.rollback()
			result["failed"].append({**label, "why": frappe.get_traceback(with_context=False)[-300:]})
	print(
		f"{'PREVIEW' if dry_run else 'DONE'}: "
		f"{len(result['would_convert'])} would convert, {len(result['converted'])} converted, "
		f"{len(result['skipped'])} skipped, {len(result['failed'])} failed"
	)
	return result


def _convert_item(it, branch, posting_date):
	bins = [b for b in it.bins if flt(b.actual_qty) > 0]
	drawing = (it.custom_pattern_drawing_no or "").strip()
	for b in bins:  # 1. issue the old stock
		se = _stock_entry("Material Issue", it.name, b, branch, posting_date, nowtime())
		se.insert(ignore_permissions=True)
		se.submit()
	frappe.db.set_value("Item", it.name, "has_serial_no", 1)  # 2. ERPNext blocks this in the form
	frappe.clear_document_cache("Item", it.name)
	all_serials = []
	if not bins:
		return all_serials
	start = _reserve_block(drawing, sum(int(round(flt(b.actual_qty))) for b in bins))
	for b in bins:  # 3. receive it back with serial numbers
		qty = int(round(flt(b.actual_qty)))
		serials = [f"{drawing}-{str(n).zfill(SERIAL_DIGITS)}" for n in range(start, start + qty)]
		start += qty
		se = _stock_entry("Material Receipt", it.name, b, branch, posting_date, nowtime(), serials)
		se.insert(ignore_permissions=True)
		se.submit()
		all_serials += serials
	return all_serials


def _stock_entry(kind, item_code, b, branch, posting_date, posting_time, serials=None):
	qty = int(round(flt(b.actual_qty)))
	row = {"item_code": item_code, "qty": qty, "basic_rate": flt(b.valuation_rate)}
	if kind == "Material Issue":
		row["s_warehouse"] = b.warehouse
	else:
		row.update(t_warehouse=b.warehouse, use_serial_batch_fields=1, serial_no="\n".join(serials))
	return frappe.get_doc(
		{
			"doctype": "Stock Entry",
			"stock_entry_type": kind,
			"company": b.company,
			"branch": branch,
			"set_posting_time": 1,
			"posting_date": posting_date,
			"posting_time": posting_time,
			"remarks": "Pattern serial conversion: serial numbers for existing stock",
			"items": [row],
		}
	)
