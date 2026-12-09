# Copyright (c) 2026, Finbyz and contributors
# For license information, please see license.txt

"""BOM Release TAT (BOM Approval TAT BRD).

Batch Summary view: one row per Batch, Sales Order approval -> BOM approval.
  Stage 1  Effective start (SO approval, or hold-reset modification receipt) -> BOM creation
  Stage 2  BOM creation -> initial BOM approval
  Stage 3  Modification receipt -> modified BOM approval (latest cycle shown here)
Modification History view: one row per modification cycle.

All TAT is calendar time (24 x 7). Running TAT is measured to now and labelled.
Event timestamps come from workflow history, the Version log and the capture
DocTypes, never from a document's `modified` field.
"""

import datetime

import frappe
from frappe import _
from frappe.utils import add_days, add_months, get_datetime, getdate, now_datetime, nowdate

from generate_item.utils.bom_tat import HISTORY, HOLD, seconds_between


def format_duration(seconds):
	"""Report display: whole days only (e.g. 185 days). Seconds stay exact underneath."""
	if seconds is None:
		return None
	days = int(abs(seconds) // 86400)
	return ("-" if seconds < 0 else "") + f"{days} day" + ("" if days == 1 else "s")

RUNNING = " (running)"
STATUSES = [
	"Pending Creation",
	"On Hold",
	"Draft",
	"Approved",
	"Modification Pending",
	"Modification Completed",
]


DEFAULT_STATUSES = ["Pending Creation", "Draft"]
ALL_STATUSES = "All"


def apply_default_status(filters):
	"""Batch Summary opens on BOM not created / Draft. Choose All to see every status.
	A search by batch, Sales Order or BOM is never narrowed by the default."""
	statuses = parse_multi(filters.get("current_status"))
	if ALL_STATUSES in statuses:
		filters["current_status"] = []
	elif not statuses and not any(filters.get(k) for k in ("batch", "sales_order", "bom")):
		filters["current_status"] = list(DEFAULT_STATUSES)


def execute(filters=None):
	filters = frappe._dict(filters or {})
	resolve_dates(filters)
	if filters.get("view") != "Modification History":
		apply_default_status(filters)

	if filters.get("view") == "Modification History":
		data = get_history_data(filters)
		return get_history_columns(), data, None, None, get_history_summary(data)

	data = get_batch_data(filters)
	return get_batch_columns(), data, None, None, get_batch_summary(data)


# ---------------------------------------------------------------------------
# Columns
# ---------------------------------------------------------------------------


def col(label, fieldname, fieldtype="Data", options=None, width=120, hidden=0):
	column = {"label": _(label), "fieldname": fieldname, "fieldtype": fieldtype, "width": width}
	if options:
		column["options"] = options
	if hidden:
		column["hidden"] = 1
	return column


# Batch Summary columns hidden after the 02-12-2026 review (kept in the data and the code)
BATCH_HIDDEN = {
	"sales_order_item", "effective_start",
	"hold_status", "hold_start", "hold_release", "hold_reason", "reset_modification",
	"modification_count", "latest_modification", "cycle_number",
	"modification_reference", "modification_receipt", "bom_modification_date", "modified_bom_approval", "stage3_tat",
	"stage1_hrs", "stage2_hrs", "initial_hrs", "stage3_hrs",
}


def get_batch_columns():
	columns = [
		col("Batch", "batch", "Link", "Batch", 140),
		col("Sales Order", "sales_order", "Link", "Sales Order", 120),
		col("SO Line", "so_line", "Int", width=70),
		col("Sales Order Item Ref", "sales_order_item", width=110),
		col("Item Code", "item_code", "Link", "Item", 150),
		col("Item Name", "item_name", width=180),
		col("Branch", "branch", "Link", "Branch", 90),
		col("BOM", "bom", "Link", "BOM", 170),
		col("BOM Status", "bom_status", width=100),
		col("Current Status", "current_status", width=160),
		col("SO Approval", "so_approval", "Datetime", width=150),
		col("Effective Stage 1 Start", "effective_start", "Datetime", width=150),
		col("BOM Creation", "bom_creation", "Datetime", width=150),
		col("BOM Approval", "bom_approval", "Datetime", width=150),
		col("Pending BOM Creation", "stage1_tat", width=150),
		col("Pending BOM Approval", "stage2_tat", width=150),
		col("Total TAT", "initial_tat", width=150),
		col("Last Modification ID", "last_modification_id", "Link", "Order Modification Request", 140),
		col("Last Modification Date", "last_modification_date", "Datetime", width=150),
		col("Final TAT", "final_tat", width=160),
		col("Hold Status", "hold_status", width=90),
		col("Hold Start", "hold_start", "Datetime", width=150),
		col("Hold Release", "hold_release", "Datetime", width=150),
		col("Hold Reason", "hold_reason", "Small Text", width=180),
		col("Stage 1 Reset By", "reset_modification", "Link", "Order Modification Request", 130),
		col("Modifications", "modification_count", "Int", width=105),
		col("Latest Modification ID", "latest_modification", "Link", HISTORY, 150),
		col("Cycle No", "cycle_number", "Int", width=75),
		col("Modification Ref", "modification_reference", "Link", "Order Modification Request", 130),
		col("Modification Receipt", "modification_receipt", "Datetime", width=150),
		col("BOM Modification Date", "bom_modification_date", "Datetime", width=150),
		col("Modified BOM Approval", "modified_bom_approval", "Datetime", width=150),
		col("Latest Stage 3 TAT", "stage3_tat", width=150),
		col("Stage 1 (Hrs)", "stage1_hrs", "Float", width=95),
		col("Stage 2 (Hrs)", "stage2_hrs", "Float", width=95),
		col("Initial TAT (Hrs)", "initial_hrs", "Float", width=105),
		col("Latest Stage 3 (Hrs)", "stage3_hrs", "Float", width=115),
	]
	for c in columns:
		if c["fieldname"] in BATCH_HIDDEN:
			c["hidden"] = 1
	return columns


def get_history_columns():
	return [
		col("Modification Record ID", "name", "Link", HISTORY, 150),
		col("Batch", "batch", "Link", "Batch", 140),
		col("Sales Order", "sales_order", "Link", "Sales Order", 120),
		col("Sales Order Item Ref", "sales_order_item", width=110),
		col("Item Code", "item_code", "Link", "Item", 150),
		col("Item Name", "item_name", width=180),
		col("Cycle No", "cycle_number", "Int", width=75),
		col("Modification Ref", "order_modification_request", "Link", "Order Modification Request", 130),
		col("Modification Receipt", "modification_receipt", "Datetime", width=150),
		col("BOM", "bom", "Link", "BOM", 170),
		col("BOM Revision (BMR)", "bom_modification_request", "Link", "Bom Modification Request", 180),
		col("BOM State at Receipt", "bom_state_at_receipt", width=100),
		col("BOM Modification Date", "bom_modification_date", "Datetime", width=150),
		col("BOM Reapproval Date", "bom_reapproval_date", "Datetime", width=150),
		col("Modification TAT", "modification_tat", width=150),
		col("Modification TAT (Hrs)", "modification_hrs", "Float", width=120),
		col("Status", "status", width=95),
		col("Captured By", "source", width=95),
	]


# ---------------------------------------------------------------------------
# Batch Summary
# ---------------------------------------------------------------------------


def get_batch_data(filters):
	conditions, values = get_batch_conditions(filters)
	rows = frappe.db.sql(
		f"""
		SELECT
			b.name AS batch,
			b.item AS item_code,
			b.item_name,
			so.name AS sales_order,
			so.branch,
			soi.name AS sales_order_item,
			soi.idx AS so_line,
			soi.line_status,
			bom.name AS bom,
			bom.creation AS bom_creation,
			bom.docstatus AS bom_docstatus
		FROM `tabBatch` b
		INNER JOIN `tabSales Order` so
			ON so.name = b.reference_name AND so.docstatus = 1
		LEFT JOIN `tabSales Order Item` soi
			ON soi.name = (
				SELECT x.name FROM `tabSales Order Item` x
				WHERE x.parent = so.name AND x.parenttype = 'Sales Order' AND x.custom_batch_no = b.name
				ORDER BY x.idx LIMIT 1
			)
		LEFT JOIN `tabBOM` bom
			ON bom.name = (
				SELECT y.name FROM `tabBOM` y
				WHERE y.custom_batch_no = b.name AND y.item = b.item AND y.docstatus < 2
				ORDER BY y.creation LIMIT 1
			)
		WHERE b.reference_doctype = 'Sales Order'
			-- No BOM needed any more: order Completed or Closed, or line Cancelled, Delivered or Closed
			AND NOT (bom.name IS NULL AND (
				so.status IN ('Completed', 'Closed')
				OR IFNULL(soi.line_status, '') IN ('Cancelled', 'Delivered', 'Closed')
			))
			-- line fully delivered (order qty = delivered qty)
			AND NOT (IFNULL(soi.qty, 0) > 0 AND IFNULL(soi.delivered_qty, 0) >= soi.qty)
			{conditions}
		ORDER BY so.name DESC, soi.idx, b.name
		""",
		values,
		as_dict=True,
	)
	if not rows:
		return []

	so_approval = get_approval_times("Sales Order", {r.sales_order for r in rows})
	bom_approval = get_approval_times("BOM", {r.bom for r in rows if r.bom})
	batches = {r.batch for r in rows}
	holds = get_latest_by_batch(HOLD, batches, order_by="creation")
	resets = get_resets(batches)
	cycles, cycle_counts = get_cycles(batches)
	cycle_sums = get_cycle_sums(batches)
	now = now_datetime()

	data = []
	for r in rows:
		r.so_approval = so_approval.get(r.sales_order)
		r.bom_approval = bom_approval.get(r.bom) if r.bom else None
		r.bom_status = "Not Created" if not r.bom else ("Approved" if r.bom_docstatus == 1 else "Draft")

		# Effective Stage 1 start: the hold-reset receipt applies only if it came before BOM creation.
		reset = latest_valid_reset(resets.get(r.batch), r.bom_creation)
		r.effective_start = reset.reset_at if reset else r.so_approval
		r.reset_modification = reset.reset_modification if reset else None

		hold = holds.get(r.batch)
		if hold:
			r.hold_status = hold.hold_status
			r.hold_start = hold.hold_start
			r.hold_release = hold.hold_release
			r.hold_reason = hold.hold_reason

		set_initial_tat(r, now)

		cycle = cycles.get(r.batch)
		r.modification_count = cycle_counts.get(r.batch, 0)
		if cycle:
			r.latest_modification = cycle.name
			r.cycle_number = cycle.cycle_number
			r.modification_reference = cycle.order_modification_request
			r.modification_receipt = cycle.modification_receipt
			r.bom_modification_date = cycle.bom_modification_date
			r.modified_bom_approval = cycle.bom_reapproval_date
			r.modification_status = cycle.status
			if cycle.status == "Completed":
				r.stage3_secs = cycle.modification_tat_seconds
				r.stage3_tat = format_duration(r.stage3_secs)
			elif cycle.status == "Not Recorded":
				r.stage3_tat = _("Not recorded")
			else:
				r.stage3_secs = seconds_between(cycle.modification_receipt, now)
				r.stage3_tat = running(r.stage3_secs)
			r.stage3_hrs = to_hours(r.stage3_secs)

		r.last_modification_id = cycle.order_modification_request if cycle else None
		r.last_modification_date = cycle.modification_receipt if cycle else None
		set_final_tat(r, cycle_sums.get(r.batch), now)

		r.current_status = get_current_status(r)
		data.append(r)

	return apply_batch_filters(data, filters)


def set_initial_tat(r, now):
	stage1_running = stage2_running = False

	if r.effective_start and r.bom_creation:
		r.stage1_secs = seconds_between(r.effective_start, r.bom_creation)
	elif r.effective_start and not r.bom:
		r.stage1_secs = seconds_between(r.effective_start, now)
		stage1_running = True

	if r.bom_creation and r.bom_approval:
		r.stage2_secs = seconds_between(r.bom_creation, r.bom_approval)
	elif r.bom_creation and r.bom_docstatus == 0:
		r.stage2_secs = seconds_between(r.bom_creation, now)
		stage2_running = True

	# A BOM created before the SO approval (migrated data) gives a negative Stage 1: leave blank.
	for stage in ("stage1_secs", "stage2_secs"):
		if r.get(stage) is not None and r.get(stage) < 0:
			r[stage] = None

	r.stage1_tat = running(r.stage1_secs) if stage1_running else format_duration(r.stage1_secs)
	r.stage2_tat = running(r.stage2_secs) if stage2_running else format_duration(r.stage2_secs)
	r.stage1_hrs = to_hours(r.stage1_secs)
	r.stage2_hrs = to_hours(r.stage2_secs)

	if r.stage1_secs is not None and (r.stage2_secs is not None or stage1_running):
		r.initial_secs = r.stage1_secs + (r.stage2_secs or 0)
		is_running = stage1_running or stage2_running
		r.initial_tat = running(r.initial_secs) if is_running else format_duration(r.initial_secs)
		r.initial_hrs = to_hours(r.initial_secs)
	r.tat_running = stage1_running or stage2_running


def get_cycle_sums(batches):
	"""Per batch: all modification cycles, for Final TAT."""
	out = {}
	for chunk in chunks(list(batches)):
		for row in frappe.get_all(
			HISTORY, filters={"batch": ["in", chunk]},
			fields=["batch", "status", "modification_receipt", "modification_tat_seconds"],
		):
			out.setdefault(row.batch, []).append(row)
	return out


def set_final_tat(r, cycles, now):
	"""Final TAT = Total TAT (SO approval -> BOM approval) + each modification cycle
	(OMR approval -> BMR approval). A pending cycle counts to now and marks it running."""
	if r.get("initial_secs") is None:
		return
	running_flag = bool(r.get("tat_running"))
	periods = []
	for c in cycles or []:
		if not c.modification_receipt:
			continue
		start = get_datetime(c.modification_receipt)
		if c.status == "Completed" and c.modification_tat_seconds is not None:
			periods.append((start, start + datetime.timedelta(seconds=c.modification_tat_seconds)))
		elif c.status == "Pending":
			periods.append((start, get_datetime(now)))
			running_flag = True
	# Two changes open at the same time share those hours: count them once.
	total = r.initial_secs
	merged_end = None
	for start, end in sorted(periods):
		if merged_end and start < merged_end:
			if end > merged_end:
				total += (end - merged_end).total_seconds()
				merged_end = end
		else:
			total += max((end - start).total_seconds(), 0)
			merged_end = end
	r.final_secs = total
	r.final_tat = running(total) if running_flag else format_duration(total)


def get_current_status(r):
	if r.hold_status == "Open":
		return "On Hold"
	if r.modification_status == "Pending":
		return "Modification Pending"
	if not r.bom:
		return "Pending Creation"
	if r.bom_status == "Draft":
		return "Draft"
	if r.modification_status == "Completed":
		return "Modification Completed"
	return "Approved"


def apply_batch_filters(data, filters):
	from_dt = get_datetime(filters.from_date) if filters.get("from_date") else None
	to_dt = get_datetime(add_days(filters.to_date, 1)) if filters.get("to_date") else None
	statuses = parse_multi(filters.get("current_status"))

	def keep(r):
		if from_dt and (not r.so_approval or get_datetime(r.so_approval) < from_dt):
			return False
		if to_dt and (not r.so_approval or get_datetime(r.so_approval) >= to_dt):
			return False
		if filters.get("bom_status") and r.bom_status != filters.bom_status:
			return False
		if filters.get("modification_status"):
			if filters.modification_status == "No Modification":
				if r.modification_count:
					return False
			elif r.modification_status != filters.modification_status:
				return False
		if filters.get("hold_status"):
			hold = {"Open": "On Hold", "Released": "Released"}.get(r.hold_status, "Never Held")
			if hold != filters.hold_status:
				return False
		if statuses and r.current_status not in statuses:
			return False
		return True

	return [r for r in data if keep(r)]


def get_branch_restriction():
	"""Branches the user may see, or None when not restricted (raw SQL skips user permissions)."""
	perms = frappe.permissions.get_user_permissions(frappe.session.user).get("Branch")
	if not perms:
		return None
	return [p.get("doc") for p in perms if p.get("doc")] or [""]


def branch_clause(alias, values):
	branches = get_branch_restriction()
	if branches is None:
		return ""
	values["allowed_branches"] = tuple(branches)
	strict = frappe.db.get_single_value("System Settings", "apply_strict_user_permissions")
	empty = "" if strict else f" OR IFNULL({alias}.branch, '') = ''"
	return f"AND ({alias}.branch IN %(allowed_branches)s{empty})"


def get_batch_conditions(filters):
	conditions, values = [], {}
	for key, clause in (
		("sales_order", "so.name = %(sales_order)s"),
		("batch", "b.name = %(batch)s"),
		("item", "b.item = %(item)s"),
		("branch", "so.branch = %(branch)s"),
		("so_workflow_state", "so.workflow_state = %(so_workflow_state)s"),
		("bom", """EXISTS (SELECT 1 FROM `tabBOM` z WHERE z.name = %(bom)s
			AND z.custom_batch_no = b.name AND z.item = b.item)"""),
	):
		if filters.get(key):
			conditions.append(f"AND {clause}")
			values[key] = filters.get(key)
	conditions.append(branch_clause("so", values))
	return " ".join(conditions), values


def get_batch_summary(data):
	def avg_hours(key):
		values = [r.get(key) for r in data if r.get(key) is not None and not r.get("tat_running")]
		return round(sum(values) / len(values), 1) if values else 0

	count = lambda status: sum(1 for r in data if r.current_status == status)  # noqa: E731
	return [
		{"value": len(data), "label": _("Batches"), "datatype": "Int", "indicator": "blue"},
		{"value": count("Pending Creation"), "label": _("Pending Creation"), "datatype": "Int", "indicator": "orange"},
		{"value": count("Draft"), "label": _("BOM in Draft"), "datatype": "Int", "indicator": "orange"},
		{"value": count("On Hold"), "label": _("On Hold"), "datatype": "Int", "indicator": "red"},
		{"value": count("Modification Pending"), "label": _("Modification Pending"), "datatype": "Int", "indicator": "red"},
		{"value": avg_hours("stage1_hrs"), "label": _("Avg Stage 1 (Hrs, completed)"), "datatype": "Float", "indicator": "blue"},
		{"value": avg_hours("stage2_hrs"), "label": _("Avg Stage 2 (Hrs, completed)"), "datatype": "Float", "indicator": "blue"},
		{"value": avg_hours("initial_hrs"), "label": _("Avg Initial TAT (Hrs, completed)"), "datatype": "Float", "indicator": "green"},
	]


# ---------------------------------------------------------------------------
# Modification History
# ---------------------------------------------------------------------------


def get_history_data(filters):
	conditions, values = [], {}
	for key, clause in (
		("sales_order", "h.sales_order = %(sales_order)s"),
		("batch", "h.batch = %(batch)s"),
		("item", "h.item_code = %(item)s"),
		("bom", "h.bom = %(bom)s"),
		("branch", "so.branch = %(branch)s"),
		("from_date", "h.modification_receipt >= %(from_date)s"),
		("to_date", "h.modification_receipt < DATE_ADD(%(to_date)s, INTERVAL 1 DAY)"),
	):
		if filters.get(key):
			conditions.append(f"AND {clause}")
			values[key] = filters.get(key)
	conditions.append(branch_clause("so", values))
	if filters.get("modification_status") in ("Pending", "Completed", "Not Recorded"):
		conditions.append("AND h.status = %(modification_status)s")
		values["modification_status"] = filters.modification_status

	rows = frappe.db.sql(
		f"""
		SELECT h.*
		FROM `tab{HISTORY}` h
		LEFT JOIN `tabSales Order` so ON so.name = h.sales_order
		WHERE 1 = 1 {" ".join(conditions)}
		ORDER BY h.batch, h.cycle_number
		""",
		values,
		as_dict=True,
	)
	now = now_datetime()
	for r in rows:
		if r.status == "Not Recorded":
			secs = None
		elif r.status == "Pending":
			secs = seconds_between(r.modification_receipt, now)
			r.modification_tat = running(secs)
		else:
			secs = r.modification_tat_seconds
			r.modification_tat = format_duration(secs)
		r.modification_hrs = to_hours(secs)
	return rows


def get_history_summary(data):
	completed = [r.modification_hrs for r in data if r.status == "Completed" and r.modification_hrs is not None]
	return [
		{"value": len(data), "label": _("Modification Cycles"), "datatype": "Int", "indicator": "blue"},
		{"value": sum(1 for r in data if r.status == "Pending"), "label": _("Pending"), "datatype": "Int", "indicator": "red"},
		{"value": len(completed), "label": _("Completed"), "datatype": "Int", "indicator": "green"},
		{
			"value": round(sum(completed) / len(completed), 1) if completed else 0,
			"label": _("Avg Modification TAT (Hrs)"),
			"datatype": "Float",
			"indicator": "blue",
		},
	]


# ---------------------------------------------------------------------------
# Data helpers
# ---------------------------------------------------------------------------


def get_approval_times(doctype, names):
	"""First workflow 'Approved' entry per document, else the docstatus 0 -> 1 Version event."""
	names = list(filter(None, names))
	if not names:
		return {}
	result = {}
	for chunk in chunks(names):
		for row in frappe.db.sql(
			f"""
			SELECT s.parent, MIN(s.modification_time) AS t FROM `tabState Change Items` s
			INNER JOIN `tab{doctype}` d ON d.name = s.parent
			WHERE s.parenttype = %(dt)s AND s.workflow_state = 'Approved' AND s.parent IN %(names)s
				AND s.modification_time >= d.creation
			GROUP BY s.parent
			""",
			{"dt": doctype, "names": tuple(chunk)},
			as_dict=True,
		):
			result[row.parent] = row.t

	missing = [n for n in names if n not in result]
	for chunk in chunks(missing):
		for row in frappe.db.sql(
			"""
			SELECT docname, MIN(creation) AS t FROM `tabVersion`
			WHERE ref_doctype = %(dt)s AND docname IN %(names)s AND data LIKE %(pattern)s
			GROUP BY docname
			""",
			{"dt": doctype, "names": tuple(chunk), "pattern": '%["docstatus",0,1]%'},
			as_dict=True,
		):
			result[row.docname] = row.t
	return result


def get_latest_by_batch(doctype, batches, order_by):
	latest = {}
	for chunk in chunks(list(batches)):
		for row in frappe.get_all(doctype, filters={"batch": ["in", chunk]}, fields=["*"], order_by=f"{order_by} asc"):
			latest[row.batch] = row
	return latest


def get_resets(batches):
	resets = {}
	for chunk in chunks(list(batches)):
		for row in frappe.get_all(
			HOLD,
			filters={"batch": ["in", chunk], "reset_applied": 1},
			fields=["batch", "reset_at", "reset_modification"],
			order_by="reset_at asc",
		):
			resets.setdefault(row.batch, []).append(row)
	return resets


def latest_valid_reset(resets, bom_creation):
	valid = [
		r for r in resets or []
		if r.reset_at and (not bom_creation or get_datetime(r.reset_at) <= get_datetime(bom_creation))
	]
	return valid[-1] if valid else None


def get_cycles(batches):
	latest, counts = {}, {}
	for chunk in chunks(list(batches)):
		for row in frappe.get_all(
			HISTORY, filters={"batch": ["in", chunk]}, fields=["*"], order_by="cycle_number asc"
		):
			latest[row.batch] = row
			counts[row.batch] = counts.get(row.batch, 0) + 1
	return latest, counts


def chunks(items, size=1000):
	for i in range(0, len(items), size):
		yield items[i : i + size]


def running(seconds):
	return format_duration(seconds) + RUNNING if seconds is not None else None


def to_hours(seconds):
	return round(seconds / 3600, 2) if seconds is not None else None


def parse_multi(value):
	if not value:
		return []
	if isinstance(value, str):
		value = frappe.parse_json(value) if value.strip().startswith("[") else value.split(",")
	return [v.strip() for v in value if v and v.strip()]


def resolve_dates(filters):
	period = filters.get("period")
	if period and period != "Custom":
		p_from, p_to = resolve_period(period)
		if p_from and not filters.get("from_date"):
			filters["from_date"] = p_from
		if p_to and not filters.get("to_date"):
			filters["to_date"] = p_to


def resolve_period(period):
	import datetime

	today_date = getdate(nowdate())
	if period == "Today":
		return today_date, today_date
	if period == "This Week":
		return today_date - datetime.timedelta(days=today_date.weekday()), today_date
	if period == "Last Week":
		start = today_date - datetime.timedelta(days=today_date.weekday() + 7)
		return start, start + datetime.timedelta(days=6)
	if period == "This Month":
		return today_date.replace(day=1), today_date
	if period == "Last Month":
		last_day_prev_month = today_date.replace(day=1) - datetime.timedelta(days=1)
		return last_day_prev_month.replace(day=1), last_day_prev_month
	if period == "This Quarter":
		return add_months(today_date, -3), today_date
	if period == "Last Quarter":
		this_q_start = add_months(today_date, -3)
		return add_months(this_q_start, -3), add_days(this_q_start, -1)
	if period == "This Year":
		return today_date.replace(month=1, day=1), today_date
	if period == "Last Year":
		return (
			today_date.replace(year=today_date.year - 1, month=1, day=1),
			today_date.replace(year=today_date.year - 1, month=12, day=31),
		)
	return None, None


# ---------------------------------------------------------------------------
# Timeline dialog
# ---------------------------------------------------------------------------


@frappe.whitelist()
def get_batch_timeline(batch: str):
	if not frappe.has_permission("Batch", "read", batch):
		frappe.throw(_("You do not have permission to view Batch {0}").format(batch), frappe.PermissionError)

	rows = get_batch_data(frappe._dict(batch=batch))
	if not rows:
		return []
	r = rows[0]
	events = [
		(r.so_approval, _("Sales Order approved"), r.sales_order, None),
		(r.bom_creation, _("BOM created (Draft)"), r.bom, r.stage1_tat and _("Stage 1: {0}").format(r.stage1_tat)),
		(r.bom_approval, _("BOM approved"), r.bom, r.stage2_tat and _("Stage 2: {0}").format(r.stage2_tat)),
	]
	for hold in frappe.get_all(HOLD, filters={"batch": batch}, fields=["*"], order_by="creation asc"):
		events.append((hold.hold_start, _("Hold started"), hold.hold_source_name or hold.name, hold.hold_reason))
		if hold.reset_applied:
			events.append((hold.reset_at, _("Stage 1 reset by modification"), hold.reset_modification, None))
		if hold.hold_release:
			events.append((hold.hold_release, _("Hold released"), hold.release_source_name or hold.name, None))
	for cycle in frappe.get_all(HISTORY, filters={"batch": batch}, fields=["*"], order_by="cycle_number asc"):
		label = _("Cycle {0}").format(cycle.cycle_number)
		events.append((cycle.modification_receipt, _("{0}: modification received").format(label), cycle.order_modification_request, None))
		if cycle.bom_modification_date:
			events.append((cycle.bom_modification_date, _("{0}: BOM modified").format(label), cycle.bom_modification_request, None))
		if cycle.bom_reapproval_date:
			events.append((cycle.bom_reapproval_date, _("{0}: modified BOM approved").format(label), cycle.bom_modification_request or cycle.bom, _("Stage 3: {0}").format(cycle.modification_tat)))
		else:
			events.append((None, _("{0}: reapproval pending").format(label), cycle.bom_modification_request, None))

	timed = sorted([e for e in events if e[0]], key=lambda e: get_datetime(e[0]))
	untimed = [e for e in events if not e[0] and e[2]]
	return [
		{"event_date": e[0], "event_type": e[1], "reference": e[2], "detail": e[3]}
		for e in timed + untimed
	]
