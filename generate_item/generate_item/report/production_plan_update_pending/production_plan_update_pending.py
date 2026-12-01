# Copyright (c) 2026, Finbyz and contributors
# For license information, please see license.txt

"""Production Plans waiting for an update, in two views.

Pending Production Plan Update
    A Sales Order Modification (OMR) or BOM Modification (BMR) is marked YES on the plan
    and Get Update has not been applied yet (Production Plan Updated unchecked).
    Get Update clears both modification fields, so the plan leaves this view.

Pending Work Order Update
    Get Update was applied (no modification left) and the plan is flagged for its
    Work Orders to be updated (Work Order Update Pending = 1, field work_order_updated). The system sets this flag on
    Get Update and clears it when "Update / Create Work Order" updates the Work Orders,
    the same flag that shows that button on the Production Plan.

Submitted Production Plans only, cancelled excluded.
"""

import frappe
from frappe import _
from frappe.utils import cint, date_diff, getdate, today

VIEW_PP = "Pending Production Plan Update"
VIEW_WO = "Pending Work Order Update"
YES = ("YES", "1", "TRUE")


def execute(filters=None):
	filters = frappe._dict(filters or {})
	view = filters.get("view") or VIEW_PP
	if not frappe.has_permission("Production Plan", "read"):
		frappe.throw(_("Not permitted to read Production Plan"), frappe.PermissionError)
	data = get_data(filters, view)
	return get_columns(view), data, None, None, get_summary(data, view)


def _is_yes(v):
	return (v or "").strip().upper() in YES


def get_data(filters, view):
	cond = ["pp.docstatus = 1"]
	values = {"yes": YES}
	mod = (
		"(UPPER(TRIM(IFNULL(pp.sales_order_modification, ''))) IN %(yes)s"
		" OR UPPER(TRIM(IFNULL(pp.bom_modification, ''))) IN %(yes)s)"
	)
	if view == VIEW_WO:
		cond += [f"NOT {mod}", "IFNULL(pp.work_order_updated, 0) = 1"]
	else:
		cond += [mod, "IFNULL(pp.production_plan_updated, 0) = 0"]

	for f in ("company", "branch", "item_code"):
		if filters.get(f):
			cond.append(f"pp.{f} = %({f})s")
			values[f] = filters.get(f)
	if filters.get("from_date"):
		cond.append("pp.posting_date >= %(from_date)s")
		values["from_date"] = filters.from_date
	if filters.get("to_date"):
		cond.append("pp.posting_date <= %(to_date)s")
		values["to_date"] = filters.to_date
	if filters.get("customer"):
		# Production Plan.customer is not filled in, so match on the linked Sales Orders' customer.
		cond.append(
			"EXISTS (SELECT 1 FROM `tabProduction Plan Sales Order` s"
			" JOIN `tabSales Order` so ON so.name = s.sales_order"
			" WHERE s.parent = pp.name AND s.parenttype = 'Production Plan' AND so.customer = %(customer)s)"
		)
		values["customer"] = filters.customer
	if filters.get("sales_order"):
		cond.append(
			"EXISTS (SELECT 1 FROM `tabProduction Plan Sales Order` s"
			" WHERE s.parent = pp.name AND s.parenttype = 'Production Plan' AND s.sales_order = %(sales_order)s)"
		)
		values["sales_order"] = filters.sales_order

	rows = frappe.db.sql(
		f"""
		SELECT pp.name AS production_plan, pp.posting_date, pp.status, pp.branch, pp.customer, pp.item_code,
			pp.sales_order_modification, pp.bom_modification,
			IFNULL(pp.production_plan_updated, 0) AS production_plan_updated,
			IFNULL(pp.work_order_updated, 0) AS work_order_updated,
			pp.modified
		FROM `tabProduction Plan` pp
		WHERE {" AND ".join(cond)}
		ORDER BY pp.posting_date DESC, pp.name DESC
		""",
		values,
		as_dict=True,
	)
	if not rows:
		return []

	names = [r.production_plan for r in rows]
	sales_orders, customers, work_orders = {}, {}, {}
	for parent, so, customer in frappe.db.sql(
		"""SELECT s.parent, s.sales_order, so.customer
		FROM `tabProduction Plan Sales Order` s
		LEFT JOIN `tabSales Order` so ON so.name = s.sales_order
		WHERE s.parenttype = 'Production Plan' AND s.parent IN %(n)s AND IFNULL(s.sales_order, '') != ''
		ORDER BY s.idx""",
		{"n": names},
	):
		sales_orders.setdefault(parent, [])
		if so not in sales_orders[parent]:
			sales_orders[parent].append(so)
		customers.setdefault(parent, [])
		if customer and customer not in customers[parent]:
			customers[parent].append(customer)
	for pp, cnt in frappe.db.sql(
		"""SELECT production_plan, COUNT(*) FROM `tabWork Order`
		WHERE production_plan IN %(n)s AND docstatus < 2 GROUP BY production_plan""",
		{"n": names},
	):
		work_orders[pp] = cint(cnt)

	t = getdate(today())
	for r in rows:
		so_mod, bom_mod = _is_yes(r.sales_order_modification), _is_yes(r.bom_modification)
		if view == VIEW_WO:
			r.pending_reason = _("Work Orders to update")
		elif so_mod and bom_mod:
			r.pending_reason = _("Sales Order and BOM modified")
		elif so_mod:
			r.pending_reason = _("Sales Order modified (OMR)")
		else:
			r.pending_reason = _("BOM modified (BMR)")
		r.sales_orders = ", ".join(sales_orders.get(r.production_plan, []))
		r.customer = r.customer or ", ".join(customers.get(r.production_plan, []))
		r.work_orders = work_orders.get(r.production_plan, 0)
		r.last_updated = getdate(r.modified)
		r.days_since_update = date_diff(t, r.last_updated)
	return rows


def get_columns(view):
	cols = [
		{"label": _("Production Plan"), "fieldname": "production_plan", "fieldtype": "Link", "options": "Production Plan", "width": 140},
		{"label": _("Pending Reason"), "fieldname": "pending_reason", "fieldtype": "Data", "width": 210},
		{"label": _("Posting Date"), "fieldname": "posting_date", "fieldtype": "Date", "width": 105},
		{"label": _("Status"), "fieldname": "status", "fieldtype": "Data", "width": 135},
		{"label": _("Branch"), "fieldname": "branch", "fieldtype": "Link", "options": "Branch", "width": 100},
		{"label": _("Customer"), "fieldname": "customer", "fieldtype": "Link", "options": "Customer", "width": 180},
		{"label": _("Item Code"), "fieldname": "item_code", "fieldtype": "Link", "options": "Item", "width": 170},
		{"label": _("Sales Order(s)"), "fieldname": "sales_orders", "fieldtype": "Data", "width": 150},
		{"label": _("Sales Order Modification"), "fieldname": "sales_order_modification", "fieldtype": "Data", "width": 110},
		{"label": _("BOM Modification"), "fieldname": "bom_modification", "fieldtype": "Data", "width": 110},
		{"label": _("Production Plan Updated"), "fieldname": "production_plan_updated", "fieldtype": "Check", "width": 110},
		{"label": _("Work Order Update Pending"), "fieldname": "work_order_updated", "fieldtype": "Check", "width": 110},
	]
	if view == VIEW_WO:
		cols.append({"label": _("Work Orders"), "fieldname": "work_orders", "fieldtype": "Int", "width": 100})
	cols += [
		{"label": _("Last Updated On"), "fieldname": "last_updated", "fieldtype": "Date", "width": 110},
		{"label": _("Days Since Update"), "fieldname": "days_since_update", "fieldtype": "Int", "width": 110},
	]
	return cols


def get_summary(data, view):
	if view == VIEW_WO:
		return [
			{"value": len(data), "label": _("Production Plans: Work Order update pending"), "datatype": "Int", "indicator": "Orange"},
			{"value": sum(cint(r.work_orders) for r in data), "label": _("Work Orders on these plans"), "datatype": "Int", "indicator": "Blue"},
		]
	# Mutually exclusive buckets, so the three cards add up to the total.
	both = so_only = bom_only = 0
	for r in data:
		so_mod, bom_mod = _is_yes(r.sales_order_modification), _is_yes(r.bom_modification)
		if so_mod and bom_mod:
			both += 1
		elif so_mod:
			so_only += 1
		elif bom_mod:
			bom_only += 1
	return [
		{"value": len(data), "label": _("Production Plans: update pending"), "datatype": "Int", "indicator": "Red"},
		{"value": so_only, "label": _("Sales Order modified only (OMR)"), "datatype": "Int", "indicator": "Orange"},
		{"value": bom_only, "label": _("BOM modified only (BMR)"), "datatype": "Int", "indicator": "Orange"},
		{"value": both, "label": _("Sales Order and BOM modified"), "datatype": "Int", "indicator": "Purple"},
	]
