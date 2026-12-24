"""Order Modification Request: field-wise control of each Sales Order line, based on its stage.

Runs from the `validate` doc event of the OMR (save and submit). It is kept apart from the OMR
controller on purpose. Every line is checked on its own, and the highest stage the line has reached
applies.

Stages of a line (see get_line_facts):
  1  NOT_STARTED  no Production Plan, or every Work Order is Draft / Not Started (Cancelled ignored)
  2  STARTED      a Work Order has started (any status other than Draft / Not Started)
  3  COMPLETED    a Production Plan of the line is Completed
  4  DELIVERED    the full qty of the line is delivered

What may change in each stage is the map ALLOWED_FIELDS_BY_STAGE below. Change this map to change
a rule. Only fields that really changed are checked: an empty revised field, and a revised qty or
rate of 0, mean "no change" (this is also how the OMR applies them to the Sales Order).

Rules kept outside the stage map (each one is a switch below):
  - A qty can never go below the qty already delivered.
  - A line that is already invoiced keeps its rate (LOCK_RATE_WHEN_INVOICED).

A line is traced by its Sales Order Item row and its batch, never by item code alone.
Lines are fetched with one query per DocType, not one query per row.
"""
import frappe
from frappe import _
from frappe.utils import flt

NOT_STARTED, STARTED, COMPLETED, DELIVERED = 1, 2, 3, 4

# Work Order statuses that do not count as "started"
NOT_STARTED_WO_STATUS = ("Draft", "Not Started", "Cancelled")

# ASSUMPTION, not confirmed: an invoiced line keeps its rate. Set to False to allow rate changes.
LOCK_RATE_WHEN_INVOICED = True

# Name shown for each kind of change, in the error message (the order is the order in the message)
CHANGE_LABELS = {
	"item": "Item",
	"qty_increase": "Qty increase",
	"qty_decrease": "Qty decrease",
	"rate": "Rate",
	"po_line_no": "PO Line No",
	"tag_no": "Tag No",
	"line_remark": "Line Remark",
	"delivery_date": "Delivery Date",
	"shipping_address": "Shipping Address",
	"line_status": "Line Status",
	"component_of": "Component Of",
	"description": "Description",
	"is_free_item": "Is Free Item",
}

# Fields with a rule from the task
COVERED_FIELDS = ("item", "qty_increase", "qty_decrease", "rate", "po_line_no", "tag_no", "line_remark")
# Fields the task gave no rule for. NOT CONFIRMED: they keep the behaviour the code had before
# (blocked while a Work Order is running, free otherwise), except in stage 4 where nothing can change.
UNCOVERED_FIELDS = ("delivery_date", "shipping_address", "line_status", "component_of", "description", "is_free_item")
UNCOVERED_ALLOWED_BY_STAGE = {
	NOT_STARTED: set(UNCOVERED_FIELDS),
	STARTED: {"is_free_item"},
	COMPLETED: set(UNCOVERED_FIELDS),
	DELIVERED: set(),
}

# Stage 2 and 3: item blocked, qty increase only, rate / PO line no / tag no / line remark allowed
_STARTED_COVERED = {"qty_increase", "rate", "po_line_no", "tag_no", "line_remark"}

ALLOWED_FIELDS_BY_STAGE = {
	NOT_STARTED: set(COVERED_FIELDS) | UNCOVERED_ALLOWED_BY_STAGE[NOT_STARTED],
	STARTED: _STARTED_COVERED | UNCOVERED_ALLOWED_BY_STAGE[STARTED],
	COMPLETED: _STARTED_COVERED | UNCOVERED_ALLOWED_BY_STAGE[COMPLETED],
	DELIVERED: set(),
}

# (change key, current field, revised field) for the plain text fields
TEXT_FIELDS = (
	("po_line_no", "po_line_no", "rev_po_line_no"),
	("tag_no", "tag_no", "rev_tag_no"),
	("line_remark", "line_remark", "rev_line_remark"),
	("delivery_date", "delivery_date", "rev_delivery_date"),
	("shipping_address", "shipping_address", "rev_shipping_address"),
	("component_of", "component_of", "rev_component_of"),
	("description", "description", "rev_description"),
)


# ---------------------------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------------------------
def validate_revise_item_progress(doc, method=None):
	"""Hook entry (validate): block the changes the stage of each line does not allow."""
	if doc.get("type") != "Sales Order" or doc.get("modification_type") != "Order Item Change":
		return

	errors = get_line_errors(doc)
	if errors:
		frappe.throw("<br><br>".join(errors), title=_("Line Change Not Allowed"))


def get_line_errors(doc):
	"""One message per blocked row. Rows without a changed field, and new rows, are not checked."""
	rows = [r for r in doc.get("sales_order_item") or [] if r.get("sales_order_item_name")]
	changes_by_row = {id(r): get_row_changes(r) for r in rows}
	changed_rows = [r for r in rows if changes_by_row[id(r)]]
	if not changed_rows:
		return []

	facts = get_line_facts(changed_rows)
	errors = []
	for row in changed_rows:
		message = get_row_error(row, changes_by_row[id(row)], facts.get(row.sales_order_item_name))
		if message:
			errors.append(message)
	return errors


# ---------------------------------------------------------------------------------------------
# What changed
# ---------------------------------------------------------------------------------------------
def get_row_changes(row):
	"""Set of change keys of an OMR row. Compares the revised value with the current value.
	A blank revised field, and a revised qty or rate of 0, are 'no change'."""
	changes = set()

	rev_item = (row.get("rev_item") or "").strip()
	if row.get("bom_update_request") or (rev_item and rev_item != (row.get("item") or "").strip()):
		changes.add("item")

	rev_qty = flt(row.get("rev_qty"))
	if rev_qty > 0 and rev_qty != flt(row.get("qty")):
		changes.add("qty_increase" if rev_qty > flt(row.get("qty")) else "qty_decrease")

	rev_rate = flt(row.get("rev_rate"))
	if rev_rate > 0 and rev_rate != flt(row.get("rate")):
		changes.add("rate")

	for key, current, revised in TEXT_FIELDS:
		new = str(row.get(revised) or "").strip()
		if new and new != str(row.get(current) or "").strip():
			changes.add(key)

	# Line status: "Live" is the same as blank (a live line)
	new_status = str(row.get("rev_line_status") or "").strip()
	if new_status and (("" if new_status == "Live" else new_status) != str(row.get("line_status") or "").strip()):
		changes.add("line_status")

	# Is Free Item is a checkbox, an unticked box cannot be told from "not set": only ticking counts
	if row.get("rev_is_free_item") and not row.get("is_free_item"):
		changes.add("is_free_item")

	return changes


# ---------------------------------------------------------------------------------------------
# Stage of each line
# ---------------------------------------------------------------------------------------------
def get_line_facts(rows):
	"""Stage and the cause of it, for each Sales Order Item of these OMR rows.
	One query per DocType. Returns {sales order item name: facts}."""
	names = list({r.sales_order_item_name for r in rows})
	if not names:
		return {}

	soi = {
		d.name: d
		for d in frappe.get_all(
			"Sales Order Item",
			filters={"name": ["in", names]},
			fields=["name", "qty", "delivered_qty", "billed_amt", "custom_batch_no"],
		)
	}
	batch_of = {}
	for r in rows:
		so_row = soi.get(r.sales_order_item_name)
		batch_of[r.sales_order_item_name] = (
			(r.get("batch_no") or "").strip() or (so_row.custom_batch_no if so_row else "") or ""
		).strip()
	batches = list({b for b in batch_of.values() if b})

	# Production Plan Items of these lines: by Sales Order Item, or by batch
	ppi_or = [["sales_order_item", "in", names]]
	if batches:
		ppi_or.append(["custom_batch_no", "in", batches])
	plan_items = frappe.get_all(
		"Production Plan Item",
		filters={"parenttype": "Production Plan"},
		or_filters=ppi_or,
		fields=["name", "parent", "sales_order_item", "custom_batch_no"],
	)
	plans = {}
	if plan_items:
		plans = {
			p.name: p.status
			for p in frappe.get_all(
				"Production Plan",
				filters={"name": ["in", list({i.parent for i in plan_items})], "docstatus": ["<", 2]},
				fields=["name", "status"],
			)
		}

	# Work Orders: of these plans, or made straight for the line
	wo_or = [["sales_order_item", "in", names]]
	if plans:
		wo_or.append(["production_plan", "in", list(plans)])
	if batches:
		wo_or.append(["custom_batch_no", "in", batches])
	work_orders = frappe.get_all(
		"Work Order",
		filters={"docstatus": ["<", 2], "status": ["!=", "Cancelled"]},
		or_filters=wo_or,
		fields=["name", "status", "production_plan", "production_plan_item", "sales_order_item", "custom_batch_no"],
		order_by="creation asc",
	)

	delivery_notes = {}
	if any(flt(d.delivered_qty) > 0 for d in soi.values()):
		for dn in frappe.get_all(
			"Delivery Note Item",
			filters={"so_detail": ["in", names], "docstatus": 1},
			fields=["so_detail", "parent"],
		):
			delivery_notes.setdefault(dn.so_detail, [])
			if dn.parent not in delivery_notes[dn.so_detail]:
				delivery_notes[dn.so_detail].append(dn.parent)

	facts = {}
	for name in names:
		so_row = soi.get(name)
		batch = batch_of[name]
		my_items = {
			i.name
			for i in plan_items
			if i.sales_order_item == name or (batch and i.custom_batch_no == batch)
		}
		my_plans = {i.parent for i in plan_items if i.name in my_items and i.parent in plans}
		completed = sorted(p for p in my_plans if plans[p] == "Completed")
		started_wo = next(
			(
				wo
				for wo in work_orders
				if wo.status not in NOT_STARTED_WO_STATUS
				and (
					wo.sales_order_item == name
					or wo.production_plan_item in my_items
					or (batch and wo.custom_batch_no == batch and wo.production_plan in my_plans)
				)
			),
			None,
		)

		qty = flt(so_row.qty) if so_row else 0
		delivered = flt(so_row.delivered_qty) if so_row else 0
		stage = NOT_STARTED
		if started_wo:
			stage = STARTED
		if completed:
			stage = COMPLETED
		if qty > 0 and delivered >= qty:
			stage = DELIVERED

		facts[name] = frappe._dict(
			stage=stage,
			batch=batch,
			qty=qty,
			delivered_qty=delivered,
			billed_amt=flt(so_row.billed_amt) if so_row else 0,
			completed_plans=completed,
			started_wo=started_wo,
			delivery_notes=delivery_notes.get(name, []),
		)
	return facts


def get_line_stage(sales_order_item_name, batch=None):
	"""Stage (1 to 4) of one Sales Order line."""
	row = frappe._dict(sales_order_item_name=sales_order_item_name, batch_no=batch)
	return get_line_facts([row]).get(sales_order_item_name, frappe._dict(stage=NOT_STARTED)).stage


# ---------------------------------------------------------------------------------------------
# Message of a blocked row
# ---------------------------------------------------------------------------------------------
def _num(value):
	"""50.0 -> 50, 2.5 -> 2.5"""
	return "%g" % flt(value)


def get_stage_cause(facts):
	"""Sentence naming the Production Plan, Work Order or Delivery Note that sets the stage."""
	if facts.stage == DELIVERED:
		notes = ", ".join(facts.delivery_notes)
		if notes:
			return _("Delivery Note {0} delivered the full qty ({1} of {2})").format(
				frappe.bold(notes), _num(facts.delivered_qty), _num(facts.qty)
			)
		return _("the full qty is delivered ({0} of {1})").format(_num(facts.delivered_qty), _num(facts.qty))
	if facts.stage == COMPLETED:
		return _("Production Plan {0} is Completed").format(frappe.bold(", ".join(facts.completed_plans)))
	if facts.stage == STARTED:
		wo = facts.started_wo
		return _("Work Order {0} of Production Plan {1} is {2}").format(
			frappe.bold(wo.name), frappe.bold(wo.production_plan or "-"), frappe.bold(wo.status)
		)
	return ""


def get_row_error(row, changes, facts):
	"""One message for a row, or None when every change is allowed."""
	if not facts:
		return None

	allowed = ALLOWED_FIELDS_BY_STAGE[facts.stage]
	problems = []  # (label, reason)

	for key in sorted(changes, key=list(CHANGE_LABELS).index):
		label = _(CHANGE_LABELS[key])

		# Qty can never go below the delivered qty
		if key == "qty_decrease" and flt(row.rev_qty) < flt(facts.delivered_qty):
			notes = ", ".join(facts.delivery_notes)
			problems.append(
				(
					label,
					_("the revised qty {0} is below the delivered qty {1}{2}").format(
						_num(row.rev_qty),
						_num(facts.delivered_qty),
						_(" (Delivery Note {0})").format(frappe.bold(notes)) if notes else "",
					),
				)
			)
			continue

		# An invoiced line keeps its rate
		if key == "rate" and LOCK_RATE_WHEN_INVOICED and flt(facts.billed_amt) > 0:
			problems.append((label, _("the line is already invoiced (billed amount {0})").format(_num(facts.billed_amt))))
			continue

		if key not in allowed:
			if key == "qty_decrease" and facts.stage in (STARTED, COMPLETED):
				reason = _("only a qty increase is allowed here (from {0} to {1} is a decrease): {2}").format(
					_num(row.qty), _num(row.rev_qty), get_stage_cause(facts)
				)
			else:
				reason = get_stage_cause(facts)
			problems.append((label, reason))

	if not problems:
		return None

	# One sentence per distinct reason, naming every field it blocks
	grouped = {}
	for label, reason in problems:
		grouped.setdefault(reason, []).append(label)
	parts = [
		_("{0} cannot change because {1}").format(frappe.bold(", ".join(labels)), reason)
		for reason, labels in grouped.items()
	]
	return _("Row {0}, batch {1}: {2}.").format(row.idx, frappe.bold(facts.batch or "-"), "; ".join(parts))


# ---------------------------------------------------------------------------------------------
# Used by the OMR controller after submit
# ---------------------------------------------------------------------------------------------
def get_started_line_names(doc):
	"""Sales Order Item names of this OMR whose line is already in stage 2 or above."""
	rows = [r for r in doc.get("sales_order_item") or [] if r.get("sales_order_item_name")]
	facts = get_line_facts(rows)
	return {name for name, f in facts.items() if f.stage >= STARTED}
