# Copyright (c) 2026, Finbyz and contributors
# For license information, please see license.txt

"""Event capture for the BOM Release TAT report (BOM Approval TAT BRD).

Events captured here, each at the moment it happens:
  * Sales Order modification receipt  -> Order Modification Request approval (on_submit)
  * Modified BOM approval              -> Bom Modification Request approval (on_submit)
  * Draft-BOM modification closure     -> BOM approval (on_submit)
  * Hold start / release               -> Sales Order Item line_status moving into / out of "Hold"

SO approval, BOM creation and initial BOM approval are already recorded by the
workflow (State Change Items) and the Version log, so the report reads them from
there. Nothing here uses a document's `modified` timestamp.
"""

import json

import frappe
from frappe import _
from frappe.utils import cint, get_datetime, now_datetime

HISTORY = "BOM Modification History"
HOLD = "BOM Hold Tracking"
OMR = "Order Modification Request"
BMR = "Bom Modification Request"
HOLD_STATUS = "Hold"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def format_duration(seconds):
	"""Seconds -> '2d 4h 15m'. Calendar time, 24 x 7."""
	if seconds is None:
		return None
	seconds = int(seconds)
	sign = "-" if seconds < 0 else ""
	seconds = abs(seconds)
	days, rem = divmod(seconds, 86400)
	hours, rem = divmod(rem, 3600)
	return f"{sign}{days}d {hours}h {rem // 60}m"


def seconds_between(start, end):
	if not start or not end:
		return None
	return (get_datetime(end) - get_datetime(start)).total_seconds()


def get_submit_time_from_version(doctype, name):
	"""Timestamp of the docstatus 0 -> 1 change in the Version log."""
	rows = frappe.db.sql(
		"""
		SELECT creation, data FROM `tabVersion`
		WHERE ref_doctype = %s AND docname = %s AND data LIKE %s
		ORDER BY creation ASC
		""",
		(doctype, name, '%"docstatus"%'),
		as_dict=True,
	)
	for row in rows:
		try:
			data = json.loads(row.data)
		except Exception:
			continue
		for change in data.get("changed") or []:
			if change and change[0] == "docstatus" and change[1] == 0 and change[2] == 1:
				return row.creation
	return None


def get_approval_time(doctype, name):
	"""First workflow 'Approved' entry, else the submit event from the Version log."""
	created = frappe.db.get_value(doctype, name, "creation")
	approved = frappe.db.sql(
		"""
		SELECT MIN(modification_time) FROM `tabState Change Items`
		WHERE parenttype = %s AND parent = %s AND workflow_state = 'Approved' AND modification_time >= %s
		""",
		(doctype, name, created),
	)[0][0]
	return approved or get_submit_time_from_version(doctype, name)


def get_last_draft_edit(doctype, name, before=None):
	"""When the draft change was last recorded: last saved Version before approval,
	else the document creation."""
	conditions = ["ref_doctype = %(dt)s", "docname = %(dn)s"]
	values = {"dt": doctype, "dn": name}
	if before:
		conditions.append("creation <= %(before)s")
		values["before"] = before

	rows = frappe.db.sql(
		f"""
		SELECT creation, data FROM `tabVersion`
		WHERE {" AND ".join(conditions)}
		ORDER BY creation DESC
		LIMIT 20
		""",
		values,
		as_dict=True,
	)
	for row in rows:
		try:
			data = json.loads(row.data)
		except Exception:
			continue
		if any(c and c[0] == "docstatus" for c in data.get("changed") or []):
			continue  # the submit itself is the approval, not the modification
		return row.creation
	return frappe.db.get_value(doctype, name, "creation")


def get_main_bom(batch, item=None):
	"""The finished-item BOM of a Batch. Sub-assembly BOMs carry the same batch but a
	different item, so the item match excludes them (BRD 7, FR-08, FR-09)."""
	item = item or frappe.db.get_value("Batch", batch, "item")
	if not item:
		return None
	return frappe.db.get_value(
		"BOM",
		{"custom_batch_no": batch, "item": item, "docstatus": ["<", 2]},
		["name", "creation", "docstatus"],
		as_dict=True,
		order_by="creation asc",
	)


def get_so_approval_time(sales_order):
	return get_approval_time("Sales Order", sales_order)


def row_has_changes(row):
	"""An OMR line is a modification when any revised (rev_*) value is set."""
	return any(key.startswith("rev_") and row.get(key) for key in row)


def is_bom_change(row):
	"""Item change on the line: this is what makes the OMR create a BMR."""
	return bool(row.get("bom_update_request")) or bool(
		row.get("rev_item") and row.get("rev_item") != row.get("item")
	)


def get_omr_rows(omr_name):
	return frappe.get_all(
		"Sales Order Item For OMR",
		filters={"parent": omr_name, "parenttype": OMR},
		fields=["*"],
		order_by="idx asc",
	)


def get_open_hold(batch):
	return frappe.db.get_value(HOLD, {"batch": batch, "hold_status": "Open"}, "name", order_by="creation desc")


def _batch_refs(batch, sales_order=None, so_item=None):
	values = frappe.db.get_value("Batch", batch, ["item", "item_name", "reference_name"], as_dict=True) or {}
	return {
		"batch": batch,
		"sales_order": sales_order or values.get("reference_name"),
		"sales_order_item": so_item,
		"item_code": values.get("item"),
		"item_name": values.get("item_name"),
	}


def _safe(fn, *args, **kwargs):
	"""TAT capture must never block the business transaction. Failures are logged;
	`reconcile` and `backfill` can recover the event later."""
	try:
		fn(*args, **kwargs)
	except Exception:
		frappe.log_error(title=_("BOM TAT event capture failed"), message=frappe.get_traceback())


# ---------------------------------------------------------------------------
# Hold tracking
# ---------------------------------------------------------------------------


def open_hold(batch, at, source_doctype, source_name, reason=None, sales_order=None, so_item=None, source="Live Event"):
	doc = frappe.get_doc(
		{
			"doctype": HOLD,
			**_batch_refs(batch, sales_order, so_item),
			"hold_status": "Open",
			"hold_start": at,
			"hold_reason": reason,
			"hold_source_doctype": source_doctype if source_name else None,
			"hold_source_name": source_name,
			"source": source,
		}
	)
	doc.insert(ignore_permissions=True)
	return doc.name


def release_hold(hold_name, at, source_doctype, source_name):
	frappe.db.set_value(
		HOLD,
		hold_name,
		{
			"hold_status": "Released",
			"hold_release": at,
			"release_source_doctype": source_doctype if source_name else None,
			"release_source_name": source_name,
		},
	)


def sync_holds(sales_order, at=None, source_doctype=None, source_name=None, reason=None, reasons=None, source="Live Event"):
	"""Bring BOM Hold Tracking in line with the current Sales Order Item line_status.

	Called after every path that changes line_status (OMR approval, SO Hold/Resume,
	Update Items dialog). Those paths write with db_set/set_value, so doc events do not fire.
	"""
	at = at or now_datetime()
	reasons = reasons or {}
	items = frappe.get_all(
		"Sales Order Item",
		filters={"parent": sales_order, "parenttype": "Sales Order"},
		fields=["name", "custom_batch_no", "line_status", "line_remark"],
	)
	for item in items:
		if not item.custom_batch_no:
			continue
		open_name = get_open_hold(item.custom_batch_no)
		if item.line_status == HOLD_STATUS and not open_name:
			open_hold(
				item.custom_batch_no,
				at,
				source_doctype,
				source_name,
				reason=reasons.get(item.name) or reason or item.line_remark,
				sales_order=sales_order,
				so_item=item.name,
				source=source,
			)
		elif item.line_status != HOLD_STATUS and open_name:
			release_hold(open_name, at, source_doctype, source_name)


def apply_hold_reset(batch, omr_name, receipt, sales_order):
	"""BRD scenario C / FR-06: modification received while BOM creation is on hold and
	before the BOM exists -> Stage 1 restarts from the modification receipt.
	The caller has already checked that no BOM exists and the line is on hold."""
	hold_name = get_open_hold(batch)
	if not hold_name:
		return
	values = {"reset_applied": 1, "reset_modification": omr_name, "reset_at": receipt}
	if not frappe.db.get_value(HOLD, hold_name, "original_so_approval"):
		values["original_so_approval"] = get_so_approval_time(sales_order)
	frappe.db.set_value(HOLD, hold_name, values)


# ---------------------------------------------------------------------------
# Modification cycles
# ---------------------------------------------------------------------------


def create_cycle(row, omr_name, sales_order, receipt, bom, bom_state, source="Live Event"):
	batch = row.batch_no
	if frappe.db.exists(HISTORY, {"batch": batch, "order_modification_request": omr_name}):
		return None

	last = frappe.db.sql(
		f"SELECT MAX(cycle_number) FROM `tab{HISTORY}` WHERE batch = %s", batch
	)[0][0]
	doc = frappe.get_doc(
		{
			"doctype": HISTORY,
			**_batch_refs(batch, sales_order, row.get("sales_order_item_name")),
			"cycle_number": cint(last) + 1,
			"status": "Pending",
			"source": source,
			"order_modification_request": omr_name,
			"modification_receipt": receipt,
			"bom": bom,
			"bom_state_at_receipt": bom_state,
			"bom_modification_request": row.get("bom_update_request"),
		}
	)
	doc.insert(ignore_permissions=True)
	return doc.name


def close_cycle(name, reapproval, modification_date=None, bmr=None):
	doc = frappe.get_doc(HISTORY, name)
	if doc.status != "Pending" or not reapproval:
		return
	tat = seconds_between(doc.modification_receipt, reapproval)
	doc.bom_reapproval_date = reapproval
	doc.bom_modification_date = modification_date or doc.bom_modification_date
	if bmr and not doc.bom_modification_request:
		doc.bom_modification_request = bmr
	doc.modification_tat_seconds = tat
	doc.modification_tat = format_duration(tat)
	doc.status = "Completed"
	doc.save(ignore_permissions=True)


def process_omr(omr_name, sales_order, receipt, source="Live Event"):
	"""Turn one approved OMR into modification cycles and hold resets."""
	for row in get_omr_rows(omr_name):
		batch = row.batch_no
		if not batch or not row_has_changes(row):
			continue

		main_bom = get_main_bom(batch)
		bom_exists = main_bom and get_datetime(main_bom.creation) <= get_datetime(receipt)

		if not bom_exists:
			# The line's hold state before this OMR is its original line_status.
			if row.line_status == HOLD_STATUS and not get_open_hold(batch):
				open_hold(
					batch, None, None, None,
					reason=_("Hold existed before tracking started"),
					sales_order=sales_order, so_item=row.sales_order_item_name, source=source,
				)
			if row.line_status == HOLD_STATUS or get_open_hold(batch):
				apply_hold_reset(batch, omr_name, receipt, sales_order)
			continue

		if not is_bom_change(row):
			continue

		approved_at = get_approval_time("BOM", main_bom.name)
		bom_state = "Approved" if approved_at and get_datetime(approved_at) <= get_datetime(receipt) else "Draft"
		name = create_cycle(row, omr_name, sales_order, receipt, main_bom.name, bom_state, source=source)
		if name and bom_state == "Approved" and not row.get("bom_update_request"):
			# Approved BOM changed without a BMR: no reapproval event will follow.
			frappe.db.set_value(HISTORY, name, "status", "Not Recorded")


# ---------------------------------------------------------------------------
# Doc events
# ---------------------------------------------------------------------------


def on_omr_submit(doc, method=None):
	if doc.type != "Sales Order" or not doc.sales_order:
		return

	def run():
		receipt = now_datetime()
		process_omr(doc.name, doc.sales_order, receipt)
		reasons = {
			r.sales_order_item_name: r.rev_line_remark or r.line_remark or doc.get("reason_for_change")
			for r in doc.get("sales_order_item") or []
			if r.sales_order_item_name
		}
		sync_holds(doc.sales_order, receipt, OMR, doc.name, reasons=reasons)

	_safe(run)


def on_bmr_submit(doc, method=None):
	def run():
		approved_at = now_datetime()
		names = [doc.name]
		parent = doc.amended_from
		while parent and parent not in names:
			names.append(parent)
			parent = frappe.db.get_value(BMR, parent, "amended_from")

		modified_at = get_last_draft_edit(BMR, doc.name, before=approved_at)
		for name in frappe.get_all(
			HISTORY, filters={"status": "Pending", "bom_modification_request": ["in", names]}, pluck="name"
		):
			close_cycle(name, approved_at, modified_at, bmr=doc.name)

	_safe(run)


def on_bom_submit(doc, method=None):
	"""BRD scenario E: a modification received while the BOM was Draft closes when
	that BOM is approved."""

	def run():
		approved_at = now_datetime()
		modified_at = get_last_draft_edit("BOM", doc.name, before=approved_at)
		for name in frappe.get_all(
			HISTORY,
			filters={"status": "Pending", "bom": doc.name, "bom_state_at_receipt": "Draft"},
			pluck="name",
		):
			close_cycle(name, approved_at, modified_at)

	_safe(run)


def after_line_status_change(sales_order, source_doctype="Sales Order", source_name=None, reason=None):
	_safe(sync_holds, sales_order, now_datetime(), source_doctype, source_name or sales_order, reason=reason)


# ---------------------------------------------------------------------------
# Backfill and reconcile
# ---------------------------------------------------------------------------


def _close_from_history(cycle):
	"""Close a pending cycle from recorded events (backfill / reconcile)."""
	candidates = []
	bmr = cycle.bom_modification_request
	if bmr:
		chain = [bmr] + frappe.get_all(BMR, filters={"amended_from": bmr}, pluck="name")
		for name in chain:
			if frappe.db.get_value(BMR, name, "docstatus") in (1, 2):
				at = get_approval_time(BMR, name)
				if at:
					candidates.append((get_datetime(at), name, BMR))
	if cycle.bom_state_at_receipt == "Draft" and cycle.bom:
		at = get_approval_time("BOM", cycle.bom)
		if at:
			candidates.append((get_datetime(at), cycle.bom, "BOM"))

	candidates = [c for c in candidates if c[0] >= get_datetime(cycle.modification_receipt)]
	if not candidates:
		if closing_event_missing(cycle):
			frappe.db.set_value(HISTORY, cycle.name, "status", "Not Recorded")
		return
	at, name, doctype = min(candidates)
	close_cycle(
		cycle.name,
		at,
		get_last_draft_edit(doctype, name, before=at),
		bmr=name if doctype == BMR else None,
	)


def closing_event_missing(cycle):
	"""True when the cycle can never close from a recorded event: the BOM was already
	approved and no BMR exists, or the BMR is approved but its approval left no trace."""
	if cycle.bom_state_at_receipt != "Approved":
		return False
	if not cycle.bom_modification_request:
		return True
	return frappe.db.get_value(BMR, cycle.bom_modification_request, "docstatus") == 1


def backfill():
	"""One-time build of hold and modification history from existing OMRs, BMRs,
	workflow history and the Version log. Runs only on empty tables."""
	if frappe.db.count(HISTORY) or frappe.db.count(HOLD):
		print("BOM TAT backfill skipped: history already exists")
		return

	omrs = frappe.get_all(
		OMR,
		filters={"docstatus": 1, "type": "Sales Order"},
		fields=["name", "sales_order", "reason_for_change"],
	)
	events = []
	for omr in omrs:
		receipt = get_approval_time(OMR, omr.name)
		if receipt and omr.sales_order:
			events.append((get_datetime(receipt), omr))
	events.sort(key=lambda e: e[0])

	for receipt, omr in events:
		process_omr(omr.name, omr.sales_order, receipt, source="Backfill")
		# Replay hold transitions recorded on the OMR lines.
		for row in get_omr_rows(omr.name):
			if not row.batch_no or not row.rev_line_status:
				continue
			open_name = get_open_hold(row.batch_no)
			if row.rev_line_status == HOLD_STATUS and not open_name:
				open_hold(
					row.batch_no, receipt, OMR, omr.name,
					reason=row.rev_line_remark or row.line_remark or omr.reason_for_change,
					sales_order=omr.sales_order, so_item=row.sales_order_item_name, source="Backfill",
				)
			elif row.rev_line_status != HOLD_STATUS and open_name:
				release_hold(open_name, receipt, OMR, omr.name)

	for cycle in frappe.get_all(HISTORY, filters={"status": "Pending"}, fields=["*"]):
		_close_from_history(cycle)

	# Lines on hold today with no recorded start (held via SO status or Update Items).
	held = frappe.get_all(
		"Sales Order Item",
		filters={"docstatus": 1, "line_status": HOLD_STATUS, "custom_batch_no": ["is", "set"]},
		fields=["name", "parent", "custom_batch_no", "line_remark"],
	)
	for item in held:
		if not get_open_hold(item.custom_batch_no):
			open_hold(
				item.custom_batch_no, None, None, None,
				reason=item.line_remark or _("Hold existed before tracking started"),
				sales_order=item.parent, so_item=item.name, source="Backfill",
			)
	# Holds the replay left open but the line is no longer on hold: release time unknown.
	for hold in frappe.get_all(HOLD, filters={"hold_status": "Open"}, fields=["name", "sales_order_item"]):
		if hold.sales_order_item and frappe.db.get_value("Sales Order Item", hold.sales_order_item, "line_status") != HOLD_STATUS:
			frappe.db.set_value(HOLD, hold.name, "hold_status", "Released")

	frappe.db.commit()
	print(
		f"BOM TAT backfill: {frappe.db.count(HISTORY)} modification cycles, {frappe.db.count(HOLD)} hold records"
	)


def reconcile():
	"""Hourly safety net: close cycles whose approval event was missed and align
	holds with current line_status. Times come from recorded events where possible."""
	for cycle in frappe.get_all(HISTORY, filters={"status": "Pending"}, fields=["*"]):
		_safe(_close_from_history, cycle)

	sales_orders = set(
		frappe.get_all(
			"Sales Order Item",
			filters={"docstatus": 1, "line_status": HOLD_STATUS, "custom_batch_no": ["is", "set"]},
			pluck="parent",
		)
	)
	sales_orders.update(frappe.get_all(HOLD, filters={"hold_status": "Open"}, pluck="sales_order"))
	for so in filter(None, sales_orders):
		_safe(sync_holds, so, now_datetime(), None, None, reason=_("Detected by hourly reconcile"), source="Reconcile")


@frappe.whitelist()
def run_backfill():
	frappe.only_for("System Manager")
	backfill()
