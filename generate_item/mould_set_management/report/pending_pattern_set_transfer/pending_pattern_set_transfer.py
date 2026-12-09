# Copyright (c) 2026, Finbyz and contributors
# For license information, please see license.txt

# PT 08-Dec-2026: Pending Pattern Set Transfer, draft (docstatus 0) transfers only, with aging and checks.
# Aging is kept simple, same as Gate Pass Register / Pattern Set Location: days pending as of today.

import frappe
from frappe import _
from frappe.utils import cint, date_diff, getdate, nowdate

CLOSED_PO_STATUSES = ("Closed", "Completed", "Cancelled")

# (label, up to days). A pattern move should finish within days, so the buckets are shorter than
# the 30 / 60 / 90 of Gate Pass Register. The last bucket has no upper limit.
AGING_BUCKETS = [("0-7 Days", 7), ("8-15 Days", 15), ("16-30 Days", 30), ("30+ Days", None)]


VIEWS = ("Transfer Wise", "PO Wise", "Supplier Wise")


def execute(filters=None):
	filters = frappe._dict(filters or {})
	data = get_data(filters)
	chart, summary = get_chart(data), get_summary(data)
	if filters.get("view") == "PO Wise":
		return get_po_columns(), group_by_po(data), None, chart, summary
	if filters.get("view") == "Supplier Wise":
		return get_supplier_columns(), group_by_supplier(data), None, chart, summary
	return get_columns(), data, None, chart, summary


def get_aging_bucket(days):
	for label, upto in AGING_BUCKETS:
		if upto is None or days <= upto:
			return label


def get_columns():
	def col(label, fieldname, fieldtype="Data", options=None, width=120):
		c = {"label": _(label), "fieldname": fieldname, "fieldtype": fieldtype, "width": width}
		if options:
			c["options"] = options
		return c

	return [
		col("Pattern Set Transfer", "name", "Link", "Pattern Set Transfer", 140),
		col("Aging (Days)", "aging_days", "Int", width=100),
		col("Aging", "aging", width=100),
		col("Action Needed", "action", width=230),
		col("Created On", "created_on", "Date", width=100),
		col("Created By", "owner", "Link", "User", 150),
		col("Purpose", "purpose", width=150),
		col("Pattern Set", "pattern_set", "Link", "Pattern Set", 160),
		col("Pattern Set Name", "pattern_set_name", width=180),
		col("Transfer Type", "transfer_type", width=170),
		col("From Supplier", "source_supplier", "Link", "Supplier", 160),
		col("To Supplier", "target_supplier", "Link", "Supplier", 160),
		col("From Warehouse", "source_warehouse", "Link", "Warehouse", 170),
		col("To Warehouse", "target_warehouse", "Link", "Warehouse", 170),
		col("Set Now At Supplier", "current_supplier", "Link", "Supplier", 160),
		col("Set Now At Warehouse", "current_warehouse", "Link", "Warehouse", 170),
		col("Purchase Order", "purchase_order", "Link", "Purchase Order", 140),
		col("PO Date", "po_date", "Date", width=100),
		col("PO Required By", "po_schedule_date", "Date", width=110),
		col("PO Due In (Days)", "days_to_required", "Int", width=120),
		col("PO Status", "po_status", width=120),
		col("Items", "item_rows", "Int", width=70),
		col("Total Qty", "total_qty", "Float", width=90),
		col("Company", "company", "Link", "Company", 150),
		col("Last Updated", "modified", "Datetime", width=150),
		col("Remarks", "remarks", "Small Text", width=200),
	]


def get_conditions(filters):
	conditions = {"docstatus": 0}
	for key in ("company", "transfer_type", "purpose", "pattern_set", "purchase_order", "source_supplier", "target_supplier", "owner"):
		if filters.get(key):
			conditions[key] = filters.get(key)
	if filters.get("from_date") and filters.get("to_date"):
		conditions["creation"] = ["between", [filters.from_date, f"{filters.to_date} 23:59:59.999999"]]
	elif filters.get("from_date"):
		conditions["creation"] = [">=", filters.from_date]
	elif filters.get("to_date"):
		conditions["creation"] = ["<=", f"{filters.to_date} 23:59:59.999999"]
	return conditions


def get_data(filters):
	# get_list keeps the user's own Pattern Set Transfer permissions (company and user permissions).
	transfers = frappe.get_list(
		"Pattern Set Transfer",
		filters=get_conditions(filters),
		fields=[
			"name", "creation", "modified", "owner", "company", "purpose", "pattern_set",
			"transfer_type", "source_supplier", "target_supplier", "source_warehouse",
			"target_warehouse", "purchase_order", "total_qty", "remarks",
		],
		order_by="creation asc",
	)
	if not transfers:
		return []

	names = [m.name for m in transfers]
	sets = {m.pattern_set for m in transfers if m.pattern_set}
	pos = {m.purchase_order for m in transfers if m.purchase_order}

	set_info = {
		d.name: d
		for d in frappe.get_all(
			"Pattern Set",
			filters={"name": ["in", list(sets)]},
			fields=[
				"name", "pattern_set_name", "current_supplier", "current_warehouse", "status",
				"completeness_status", "engineering_status", "disable", "disabled",
			],
		)
	} if sets else {}
	po_info = {
		d.name: d
		for d in frappe.get_all(
			"Purchase Order",
			filters={"name": ["in", list(pos)]},
			fields=["name", "transaction_date", "schedule_date", "status", "docstatus"],
		)
	} if pos else {}
	item_totals = {
		d.parent: d
		for d in frappe.get_all(
			"Pattern Set Transfer Item",
			filters={"parent": ["in", names], "parenttype": "Pattern Set Transfer", "include": 1},
			fields=["parent", {"COUNT": "name", "as": "item_rows"}],
			group_by="parent",
		)
	}
	# Another transfer already submitted for the same PO and set makes this draft a likely duplicate.
	submitted = set()
	if pos:
		for d in frappe.get_all(
			"Pattern Set Transfer",
			filters={"docstatus": 1, "purchase_order": ["in", list(pos)]},
			fields=["purchase_order", "pattern_set"],
		):
			submitted.add((d.purchase_order, d.pattern_set))

	today = getdate(nowdate())
	data = []
	for m in transfers:
		# Aging: days since the draft was created.
		days = date_diff(today, getdate(m.creation))
		aging = get_aging_bucket(days)
		if filters.get("aging") and filters.aging != aging:
			continue
		ps = set_info.get(m.pattern_set) or frappe._dict()
		po = po_info.get(m.purchase_order) or frappe._dict()
		items = item_totals.get(m.name) or frappe._dict()
		row = frappe._dict(m)
		row.update(
			{
				"aging_days": days,
				"aging": aging,
				"created_on": getdate(m.creation),
				"pattern_set_name": ps.get("pattern_set_name"),
				"set_status": ps.get("status"),
				"set_completeness": ps.get("completeness_status"),
				"set_engineering": ps.get("engineering_status"),
				"set_disabled": cint(ps.get("disable")) or cint(ps.get("disabled")),
				"current_supplier": ps.get("current_supplier"),
				"current_warehouse": ps.get("current_warehouse"),
				"po_date": po.get("transaction_date"),
				"po_schedule_date": po.get("schedule_date"),
				"days_to_required": date_diff(po.schedule_date, today) if po.get("schedule_date") else None,
				"po_status": po.get("status"),
				"item_rows": cint(items.get("item_rows")),
				"total_qty": m.total_qty or items.get("item_rows") or 0,
			}
		)
		row.action = get_action(row, po, submitted)
		if filters.get("needs_attention") and row.action == _("Ready to submit"):
			continue
		data.append(row)
	# Oldest first.
	data.sort(key=lambda r: (-r.aging_days, r.name))
	return data


def get_action(row, po, submitted):
	"""Plain reason why the draft is stuck or what to check before submit, first match wins.
	Pattern Set Transfer fills the suppliers from the warehouses and takes the source from the set,
	so these checks follow the rules it applies when the user saves or submits."""
	if row.purchase_order and po.get("docstatus") == 2:
		return _("PO cancelled, delete this draft")
	if row.purchase_order and po.get("status") in CLOSED_PO_STATUSES:
		return _("PO {0}, check if still needed").format(_(po.status))
	if row.purchase_order and (row.purchase_order, row.pattern_set) in submitted:
		return _("Already transferred for this PO, likely duplicate")
	if not row.pattern_set:
		return _("Pattern Set missing")
	if row.set_disabled:
		return _("Pattern Set is disabled")
	if row.set_status != "Complete" or row.set_completeness != "Complete":
		return _("Pattern Set is not Complete")
	if row.purpose == "Transfer" and row.set_engineering != "Approved":
		return _("Engineering Status {0}, needs Approved").format(row.set_engineering or _("not set"))
	if row.target_supplier and row.current_supplier == row.target_supplier:
		return _("Set already at Target Supplier")
	if row.source_warehouse and row.current_warehouse and row.current_warehouse != row.source_warehouse:
		return _("Set now in {0}, reload the transfer").format(row.current_warehouse)
	if not row.target_warehouse:
		return _("Target Warehouse missing")
	if not row.item_rows:
		return _("No items, reload components")
	# Everything above is a quick comparison. Last, run the real Pattern Set Transfer checks (serials,
	# warehouses, open Engineering Change, PO rules) in memory, so "Ready to submit" can be trusted.
	problem = get_validation_problem(row.name)
	if problem:
		return problem
	if row.days_to_required is not None and row.days_to_required < 0:
		return _("PO required date passed, submit now")
	return _("Ready to submit")


def get_validation_problem(name):
	"""Run validate() of the draft in memory (nothing is saved). Returns the first error, or None.
	Notices that validate shows on screen are kept out of the report."""
	from frappe.utils import strip_html_tags

	log = list(getattr(frappe.local, "message_log", None) or [])
	try:
		doc = frappe.get_doc("Pattern Set Transfer", name)
		doc.flags.ignore_permissions = True
		doc.run_method("validate")
		return None
	except Exception as e:
		return (strip_html_tags(str(e)) or _("Validation failed")).strip()[:150]
	finally:
		frappe.local.message_log = log


def get_chart(data):
	if not data:
		return None
	labels = [label for label, _upto in AGING_BUCKETS]
	return {
		"data": {
			"labels": [_(l) for l in labels],
			"datasets": [{"name": _("Pending Transfers"), "values": [sum(1 for r in data if r.aging == l) for l in labels]}],
		},
		"type": "bar",
		"colors": ["#1f6fb2"],
		"fieldtype": "Int",
	}


def get_summary(data):
	if not data:
		return []
	ready = sum(1 for r in data if r.action == _("Ready to submit"))
	return [
		{"label": _("Pending Transfers"), "value": len(data), "indicator": "Blue", "datatype": "Int"},
		{"label": _("Ready to Submit"), "value": ready, "indicator": "Green", "datatype": "Int"},
		{"label": _("Need Attention"), "value": len(data) - ready, "indicator": "Orange", "datatype": "Int"},
		{"label": _("Pending Above 7 Days"), "value": sum(1 for r in data if r.aging_days > 7), "indicator": "Orange", "datatype": "Int"},
		{"label": _("Pending Above 30 Days"), "value": sum(1 for r in data if r.aging_days > 30), "indicator": "Red", "datatype": "Int"},
		{"label": _("Oldest (Days)"), "value": max(r.aging_days for r in data), "indicator": "Red", "datatype": "Int"},
	]


# ------------------------------------------------ PO Wise / Supplier Wise (chase view)
# One row per PO or per supplier, most urgent first: the PO due soonest (or already late),
# then the longest pending. "Aging (Days)" on a group row is its oldest pending transfer.


def _col(label, fieldname, fieldtype="Data", options=None, width=120):
	c = {"label": _(label), "fieldname": fieldname, "fieldtype": fieldtype, "width": width}
	if options:
		c["options"] = options
	return c


def get_po_columns():
	return [
		_col("Purchase Order", "purchase_order", "Link", "Purchase Order", 140),
		_col("Supplier", "target_supplier", "Link", "Supplier", 180),
		_col("PO Due In (Days)", "days_to_required", "Int", width=120),
		_col("Aging (Days)", "aging_days", "Int", width=100),
		_col("Pending Transfers", "pending", "Int", width=100),
		_col("Need Attention", "need_attention", "Int", width=100),
		_col("Action Needed", "action", width=230),
		_col("Pattern Sets", "pattern_sets", "Small Text", width=260),
		_col("Pattern Set Transfers", "transfers", "Small Text", width=220),
		_col("PO Date", "po_date", "Date", width=100),
		_col("PO Required By", "po_schedule_date", "Date", width=110),
		_col("PO Status", "po_status", width=120),
	]


def get_supplier_columns():
	return [
		_col("Supplier", "target_supplier", "Link", "Supplier", 200),
		_col("PO Due In (Days)", "days_to_required", "Int", width=120),
		_col("Aging (Days)", "aging_days", "Int", width=100),
		_col("Pending Transfers", "pending", "Int", width=100),
		_col("Late POs", "late_pos", "Int", width=90),
		_col("Need Attention", "need_attention", "Int", width=100),
		_col("Purchase Orders", "purchase_orders", "Small Text", width=220),
		_col("Pattern Sets", "pattern_sets", "Small Text", width=260),
		_col("Earliest PO Required By", "po_schedule_date", "Date", width=130),
	]


def _join(values):
	return ", ".join(sorted({v for v in values if v}))


def _group(rows):
	"""Shared figures for a PO or supplier group."""
	due = [r.days_to_required for r in rows if r.days_to_required is not None]
	attention = [r for r in rows if r.action != _("Ready to submit")]
	dates = [r.po_schedule_date for r in rows if r.po_schedule_date]
	return frappe._dict(
		{
			"days_to_required": min(due) if due else None,
			"aging_days": max(r.aging_days for r in rows),
			"pending": len(rows),
			"need_attention": len(attention),
			"action": attention[0].action if attention else _("Ready to submit"),
			"pattern_sets": _join(r.pattern_set for r in rows),
			"transfers": _join(r.name for r in rows),
			"po_schedule_date": min(dates) if dates else None,
		}
	)


def _urgent_first(row):
	# Rows without a PO date go after the ones with a date; then the longest pending first.
	due = row.days_to_required
	return (due is None, due if due is not None else 0, -row.aging_days)


def group_by_po(data):
	groups = {}
	for r in data:
		groups.setdefault(r.purchase_order or "", []).append(r)
	out = []
	for po, rows in groups.items():
		g = _group(rows)
		g.update(
			{
				"purchase_order": po or None,
				"target_supplier": _join(r.target_supplier for r in rows),
				"po_date": rows[0].po_date,
				"po_status": rows[0].po_status if po else _("No PO"),
			}
		)
		out.append(g)
	return sorted(out, key=_urgent_first)


def group_by_supplier(data):
	groups = {}
	for r in data:
		groups.setdefault(r.target_supplier or "", []).append(r)
	out = []
	for supplier, rows in groups.items():
		g = _group(rows)
		g.update(
			{
				"target_supplier": supplier or None,
				"purchase_orders": _join(r.purchase_order for r in rows),
				"late_pos": len({r.purchase_order for r in rows if r.purchase_order and (r.days_to_required or 0) < 0}),
			}
		)
		out.append(g)
	return sorted(out, key=_urgent_first)
