"""Correct `work_order_qty` on open Sales Order lines where it is too high.

Why: older ERPNext added up the Work Orders of every line having the same item in a Sales Order.
With 10 on line 3 and 9 on line 10, line 10 was stored as 19. "Get Finished Goods" then skips the
line, so an increased qty cannot be planned. ERPNext now counts per line, but old values remain.

How: this patch only finds the affected lines. The qty is calculated and saved by ERPNext's own
`WorkOrder.update_work_order_qty_in_so`, as in erpnext.patches.v13_0.set_work_order_qty_in_so_from_mr.

Rules:
* Only submitted Sales Orders that are not Closed, Completed or Stopped.
* Cancelled lines are left as they are, so that they do not come back for planning.
* A value is only ever reduced, never increased.
* Skipped: lines whose item was changed after the Work Order was made, product bundle lines, and
  lines planned through a combined Production Plan.
* Only Sales Order Item is updated. Sales Orders, Work Orders, Production Plans and stock are not.
* Old and new values are first saved in a private File, work_order_qty_correction.json. It is not
  auto-deleted, unlike Error Logs.
* All or nothing: every saved qty is checked, and on any problem all lines are rolled back.
* Never breaks `bench migrate`: the problem is logged in Error Log and migrate continues.
* Safe to re-run: a corrected line is not picked again.
"""

import frappe
from frappe.query_builder.functions import Count, IfNull, Max, Sum
from frappe.utils import flt

LOG_TITLE = "Work Order Qty correction"


def execute():
	try:
		corrected = correct_work_order_qty()
		print(f"{LOG_TITLE}: {corrected} Sales Order lines corrected")
	except Exception:
		# Frappe commits before each patch, so this undoes only the work of this patch.
		frappe.db.rollback()
		frappe.log_error(title=f"{LOG_TITLE} failed, nothing changed")
		print(f"{LOG_TITLE}: failed, nothing changed. See Error Log.")


def correct_work_order_qty():
	from erpnext.manufacturing.doctype.work_order.work_order import WorkOrder

	# Older ERPNext does not have this method and would save the same wrong qty again.
	if not hasattr(WorkOrder, "get_work_order_qty_against_sales_order"):
		frappe.throw("ERPNext v16.52.0 or later is needed. Update ERPNext, then re-run this patch.")

	changes = []
	for line in get_affected_lines():
		work_order = frappe.get_doc("Work Order", line.work_order)
		new_qty = get_correct_qty(work_order)
		if new_qty < flt(line.work_order_qty, 2):
			changes.append((line, work_order, new_qty))

	if not changes:
		return 0

	save_old_values(changes)

	for line, work_order, new_qty in changes:
		work_order.update_work_order_qty_in_so()

		saved_qty = flt(frappe.db.get_value("Sales Order Item", line.name, "work_order_qty"), 2)
		if saved_qty != new_qty:
			frappe.throw(f"Sales Order Item {line.name}: expected {new_qty}, saved {saved_qty}")

	return len(changes)


def save_old_values(changes):
	rows = [
		{
			"sales_order": line.sales_order,
			"sales_order_item": line.name,
			"item_code": line.item_code,
			"old_qty": flt(line.work_order_qty),
			"new_qty": new_qty,
		}
		for line, _work_order, new_qty in changes
	]
	frappe.get_doc(
		{
			"doctype": "File",
			"file_name": "work_order_qty_correction.json",
			"content": frappe.as_json(rows),
			"is_private": 1,
		}
	).insert(ignore_permissions=True)


def get_affected_lines():
	"""Open lines storing more than their own Work Orders, with one Work Order of each line."""
	so = frappe.qb.DocType("Sales Order")
	so_item = frappe.qb.DocType("Sales Order Item")
	wo = frappe.qb.DocType("Work Order")
	plan_reference = frappe.qb.DocType("Production Plan Item Reference")

	combined_plan_lines = (
		frappe.qb.from_(plan_reference)
		.select(plan_reference.sales_order_item)
		.where(plan_reference.sales_order_item.isnotnull())
	)

	return (
		frappe.qb.from_(so)
		.inner_join(so_item)
		.on(so_item.parent == so.name)
		.inner_join(wo)
		.on((wo.sales_order == so.name) & (wo.sales_order_item == so_item.name))
		.select(
			so_item.name,
			so_item.item_code,
			so_item.work_order_qty,
			so.name.as_("sales_order"),
			Max(wo.name).as_("work_order"),
		)
		.where(
			(so.docstatus == 1)
			& (so.status.notin(["Closed", "Completed", "Stopped"]))
			& (IfNull(so_item.line_status, "") != "Cancelled")
			& (so_item.work_order_qty > 0)
			& (wo.docstatus == 1)
			& (IfNull(wo.production_plan_sub_assembly_item, "") == "")
			& (so_item.name.notin(combined_plan_lines))
		)
		.groupby(so_item.name)
		.having(
			(so_item.work_order_qty > Sum(wo.qty))
			& (Count(wo.production_item).distinct() == 1)
			& (Max(wo.production_item) == so_item.item_code)
		)
		.orderby(so.name)
		.orderby(so_item.name)
	).run(as_dict=True)


def get_correct_qty(work_order):
	"""Qty that ERPNext's update_work_order_qty_in_so will save for this line."""
	result = work_order.get_work_order_qty_against_sales_order()
	return flt(result[0][0], 2) if result else 0.0
