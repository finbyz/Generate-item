"""Order Modification Request: block item replacement once manufacturing has progressed.

Runs from the `validate` doc event (save and submit). It is kept apart from the OMR controller on
purpose, so the existing OMR code is not touched.

Rule B (rows with Revise Item):
  1. Find the rows where Revise Item has a value (and differs from the current item).
  2. For each row, take the batch and find the Production Plans linked to that batch.
  3. If any linked Production Plan is Completed, the Revise Item on that row is blocked.
  4. Otherwise, if any Work Order of those Production Plans has a status other than Draft or
     Not Started, the Revise Item on that row is blocked.
  5. If nothing is found, the OMR saves or submits as before.
Revise Qty, Rate and the other fields are not checked by Rule B.

Rule A (every changed line):
  1. Find the batch and the linked Production Plans of the line.
  2. If any Production Plan is Completed: only replacing the item is restricted (that is Rule B above),
     quantity and the other fields can still change.
  3. Otherwise, if any Work Order of those plans is not Draft or Not Started, every change on that line
     is restricted (item, qty, rate, delivery date and so on), except PO Line No, which can always change.
"""
from frappe.utils import flt


import frappe
from frappe import _

ALLOWED_WO_STATUS = ("Draft", "Not Started")


# (current field, revised field, is a number)
# PO Line No is not listed on purpose: it is only the customer's reference number and does not
# affect production, so it can change while a Work Order is in process.
LINE_CHANGE_FIELDS = (
	("item", "rev_item", False),
	("qty", "rev_qty", True),
	("rate", "rev_rate", True),
	("line_status", "rev_line_status", False),
	("delivery_date", "rev_delivery_date", False),
	("tag_no", "rev_tag_no", False),
	("shipping_address", "rev_shipping_address", False),
	("line_remark", "rev_line_remark", False),
	("component_of", "rev_component_of", False),
	("description", "rev_description", False),
)


def validate_revise_item_progress(doc, method=None):
	"""Entry point of the `validate` hook: Rule B first, then Rule A for the other changed lines."""
	if doc.get("type") != "Sales Order" or doc.get("modification_type") != "Order Item Change":
		return

	errors = []
	blocked_rows = set()
	for row in get_revise_item_rows(doc):
		reason = get_revise_item_block_reason(row)
		if reason:
			errors.append(reason)
			blocked_rows.add(row.idx)

	errors.extend(get_line_change_errors(doc, skip_rows=blocked_rows))

	if errors:
		frappe.throw(
			"<br><br>".join(errors),
			title=_("Revise Item Not Allowed"),
		)


def get_revise_item_rows(doc):
	"""Rows of the OMR items table where Revise Item has a value that differs from the item."""
	rows = []
	for row in doc.get("sales_order_item") or []:
		rev_item = (row.get("rev_item") or "").strip()
		if rev_item and rev_item != (row.get("item") or "").strip():
			rows.append(row)
	return rows


def get_row_batch(row):
	"""Batch of the row. If the row has none, read it from the linked Sales Order Item."""
	batch = (row.get("batch_no") or "").strip()
	if not batch and row.get("sales_order_item_name"):
		batch = frappe.db.get_value("Sales Order Item", row.sales_order_item_name, "custom_batch_no") or ""
	return batch.strip()


def get_production_plans_for_batch(batch):
	"""Production Plans (draft or submitted) with a plan item on this batch.
	Returns {plan name: {"status": ..., "items": [plan item names]}}."""
	items = frappe.get_all(
		"Production Plan Item",
		filters={"custom_batch_no": batch, "parenttype": "Production Plan"},
		fields=["name", "parent"],
	)
	if not items:
		return {}

	plans = {}
	for p in frappe.get_all(
		"Production Plan",
		filters={"name": ["in", list({i.parent for i in items})], "docstatus": ["<", 2]},
		fields=["name", "status"],
	):
		plans[p.name] = {"status": p.status, "items": []}
	for i in items:
		if i.parent in plans:
			plans[i.parent]["items"].append(i.name)
	return plans


def get_started_work_order(plans, batch):
	"""First Work Order of these plans (for this batch) whose status is not Draft or Not Started."""
	plan_item_names = [n for p in plans.values() for n in p["items"]]
	or_filters = [["custom_batch_no", "=", batch]]
	if plan_item_names:
		or_filters.append(["production_plan_item", "in", plan_item_names])

	work_orders = frappe.get_all(
		"Work Order",
		filters={"production_plan": ["in", list(plans)], "docstatus": ["<", 2]},
		or_filters=or_filters,
		fields=["name", "status", "production_plan"],
		order_by="creation asc",
	)
	for wo in work_orders:
		if wo.status not in ALLOWED_WO_STATUS:
			return wo
	return None


def get_revise_item_block_reason(row):
	"""Message naming the row, batch and Production Plan / Work Order that blocks Revise Item, else None."""
	batch = get_row_batch(row)
	if not batch:
		return None

	plans = get_production_plans_for_batch(batch)
	if not plans:
		return None

	completed = [name for name, p in plans.items() if p["status"] == "Completed"]
	if completed:
		return _(
			"Row {0}: Revise Item {1} is not allowed for batch {2}. Production Plan {3} is already Completed. "
			"You can still change Revise Qty, Rate and the other fields."
		).format(row.idx, frappe.bold(row.rev_item), frappe.bold(batch), frappe.bold(", ".join(completed)))

	wo = get_started_work_order(plans, batch)
	if wo:
		return _(
			"Row {0}: Revise Item {1} is not allowed for batch {2}. Work Order {3} of Production Plan {4} "
			"is {5}. Only Draft or Not Started Work Orders allow an item change. "
			"You can still change Revise Qty, Rate and the other fields."
		).format(
			row.idx, frappe.bold(row.rev_item), frappe.bold(batch),
			frappe.bold(wo.name), frappe.bold(wo.production_plan), frappe.bold(wo.status),
		)
	return None


def get_changed_line_rows(doc):
	"""Rows of the OMR items table where any revised value differs from the current value.
	A blank revised value means no change."""
	rows = []
	for row in doc.get("sales_order_item") or []:
		if row.get("bom_update_request"):
			rows.append(row)
			continue
		for cur, rev, is_num in LINE_CHANGE_FIELDS:
			new = row.get(rev)
			if is_num:
				changed = flt(new) > 0 and flt(new) != flt(row.get(cur))
			else:
				changed = bool(str(new or "").strip()) and str(new).strip() != str(row.get(cur) or "").strip()
			if changed:
				rows.append(row)
				break
	return rows


def get_line_change_errors(doc, skip_rows=()):
	"""Rule A: a changed line whose batch has a started Work Order (and no Completed plan) cannot change.
	A Completed plan only restricts the item replacement, which Rule B already reports."""
	errors = []
	for row in get_changed_line_rows(doc):
		if row.idx in skip_rows:
			continue
		batch = get_row_batch(row)
		if not batch:
			continue
		plans = get_production_plans_for_batch(batch)
		if not plans or any(p["status"] == "Completed" for p in plans.values()):
			continue
		wo = get_started_work_order(plans, batch)
		if wo:
			errors.append(
				_(
					"Row {0}: this line cannot be modified for batch {1}. Work Order {2} of Production Plan {3} "
					"is {4}. Only Draft or Not Started Work Orders allow a line change."
				).format(
					row.idx, frappe.bold(batch), frappe.bold(wo.name),
					frappe.bold(wo.production_plan), frappe.bold(wo.status),
				)
			)
	return errors
