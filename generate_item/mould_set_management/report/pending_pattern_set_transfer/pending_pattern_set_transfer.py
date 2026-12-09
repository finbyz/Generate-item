# Copyright (c) 2026, Finbyz and contributors
# For license information, please see license.txt

# PT 08-Dec-2026: Pending Pattern Set Transfer, draft (docstatus 0) transfers only, with aging and checks.
# Aging is kept simple, same as Gate Pass Register / Pattern Set Location: days pending as of today.

import frappe
from frappe import _
from frappe.utils import cint, date_diff, formatdate, getdate, nowdate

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
		col("Branch", "branch", "Link", "Branch", 110),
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
			fields=["name", "transaction_date", "schedule_date", "status", "docstatus", "branch", "owner"],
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
	# Branch User Permission of the user: Pattern Set Transfer has no Branch field, so Frappe cannot
	# apply it by itself. A user limited to some branches sees only transfers of those branches.
	allowed_branches = get_user_branches(frappe.session.user)
	data = []
	for m in transfers:
		# Aging: days since the draft was created.
		days = date_diff(today, getdate(m.creation))
		aging = get_aging_bucket(days)
		if filters.get("aging") and filters.aging != aging:
			continue
		ps = set_info.get(m.pattern_set) or frappe._dict()
		po = po_info.get(m.purchase_order) or frappe._dict()
		# Branch comes from the Purchase Order. A transfer without a PO has no branch: it is hidden
		# when a Branch is selected, and shown when the Branch filter is empty.
		if filters.get("branch") and po.get("branch") != filters.branch:
			continue
		# Same as Frappe user permissions: a record with no value (no PO or PO without branch) is not
		# limited, a record of a branch the user is not allowed is hidden.
		if allowed_branches and po.get("branch") and po.branch not in allowed_branches:
			continue
		# Without Purchase Order ticked: only transfers with no PO. Unticked: all transfers.
		if cint(filters.get("without_purchase_order")) and m.purchase_order:
			continue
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
				"branch": po.get("branch"),
				"po_owner": po.get("owner"),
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
		_col("Branch", "branch", "Link", "Branch", 110),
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
				"branch": rows[0].branch,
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


# ------------------------------------------------ Scheduled email (every 3 days, branch wise)
# Settings come from Report Email Master "Report-Pending Pattern Set Transfer": its Email Groups
# (one per branch, the group's Branch field says which) give the To and CC users.
# Branch of a transfer = branch of its Purchase Order. The PO creators of the pending transfers of a
# branch are added to the To list of that branch, so the purchaser knows what to chase.
# Transfers without a Purchase Order (or a PO without branch) have no branch, so no branch group
# receives them. They are still in the report when the Branch filter is empty.
#
# Run by its own scheduler entry in hooks.py (cron 0 9 * * *, see scheduled_email below).
# Each group has its own timer, so a group that failed is tried again the next day and a group that
# was sent is not sent again before EMAIL_EVERY_DAYS days.
#
# Manual run, on the server:
#   bench --site <site> execute generate_item.mould_set_management.report.pending_pattern_set_transfer.pending_pattern_set_transfer.send_pending_pattern_set_transfer_email --kwargs "{'force': True, 'test_email': 'you@example.com'}"
# test_email sends only to that address and does not start any timer.

REPORT_NAME = "Pending Pattern Set Transfer"
EMAIL_EVERY_DAYS = 3
LAST_SENT_KEY = "pending_pattern_set_transfer_email_last_sent"
EMAIL_PREVIEW_ROWS = 15  # same as the other report emails, the Excel file has every row
SYSTEM_USERS = ("Administrator", "Guest")

# (label, fieldname) shown in the email body. Only the ones that exist in the report are used.
# The Excel attachment has every report column.
EMAIL_COLUMNS = [
	("Pattern Set Transfer", "name"),
	("Pending Days", "aging_days"),
	("Purchase Order", "purchase_order"),
	("Branch", "branch"),
	("Pattern Set", "pattern_set"),
	("To Supplier", "target_supplier"),
	("Transfer Type", "transfer_type"),
	("Created By", "owner"),
	("Action Needed", "action"),
]


def scheduled_email():
	"""Own scheduler of this report (hooks.py, cron 0 9 * * *): every group of the Report Email Master,
	all branches. A group is emailed only when EMAIL_EVERY_DAYS days passed since its last email."""
	result = send_pending_pattern_set_transfer_email()
	frappe.logger("report_email_scheduler").info(f"{REPORT_NAME} scheduler: {result}")
	return result


def send_pending_pattern_set_transfer_email(force=False, test_email=None):
	"""Send the pending report, as Excel, to every group of the Report Email Master.
	force: ignore the 3 day timer. test_email: send only to this address (no timer is changed)."""
	from generate_item.utils.report_email_scheduler import (
		generate_report_content,
		get_all_branches,
		get_report_email_master_config,
		resolve_branch_for_group,
		resolve_recipients_for_group,
	)

	logger = frappe.logger("report_email_scheduler")
	master = get_report_email_master_config("Report", REPORT_NAME)
	if not master or not master.email_group:
		logger.warning(f"{REPORT_NAME}: no Report Email Master or no Email Groups, nothing sent.")
		return {"status": "skipped", "reason": "no_report_email_master_or_groups"}

	branches = get_all_branches()
	result = {"status": "completed", "sent": [], "skipped": [], "failed": []}
	report_cache = {}  # one report run per branch, even if two groups share a branch
	covered_branches = set()

	for row in master.email_group:
		group_name = (row.group_name or "").strip()
		if not group_name:
			continue
		timer_key = f"{LAST_SENT_KEY}:{group_name}"[:140]
		try:
			last_sent = frappe.db.get_default(timer_key)
			if not (force or test_email) and last_sent and date_diff(nowdate(), last_sent) < EMAIL_EVERY_DAYS:
				result["skipped"].append({"group": group_name, "reason": "not_due", "last_sent": last_sent})
				continue

			group = frappe.get_doc("Report Email Master", group_name)
			branch = resolve_branch_for_group(group, all_branches=branches)
			covered_branches.add(branch)

			if branch not in report_cache:
				report_cache[branch] = generate_report_content(
					REPORT_NAME, branch=branch, filters={}, supports_branch=True
				)
			columns, data = report_cache[branch]
			if not data:
				result["skipped"].append({"group": group_name, "reason": "nothing_pending"})
				continue

			recipients = resolve_recipients_for_group(group)
			creators = get_user_emails({r.get("po_owner") for r in data if r.get("po_owner")})
			# a user limited (User Permission) to other branches must not get this branch's rows
			to_emails = filter_by_branch_permission(unique_emails(recipients["to"] + creators), branch, logger)
			to_keys = {e.lower() for e in to_emails}
			cc_emails = [
				e
				for e in filter_by_branch_permission(unique_emails(recipients["cc"]), branch, logger)
				if e.lower() not in to_keys
			]
			if not to_emails:
				logger.warning(f"{REPORT_NAME}: group '{group_name}' has no valid To recipient, nothing sent.")
				result["skipped"].append({"group": group_name, "reason": "no_recipients"})
				continue

			subject = _("Pending Pattern Set Transfer{0} - {1}").format(
				f" - {branch}" if branch else "", formatdate(nowdate())
			)
			if test_email:
				subject, to_emails, cc_emails = f"[TEST] {subject}", [test_email], []

			frappe.sendmail(
				recipients=to_emails,
				cc=cc_emails,
				subject=subject,
				message=build_email_html(data, columns, branch),
				attachments=[build_excel(columns, data, branch)],
				reference_doctype="Report Email Master",
				reference_name=master.name,
				delayed=False,
			)
			if not test_email:
				# keep the timer even if a later group fails
				frappe.db.set_default(timer_key, nowdate())
				frappe.db.commit()
			result["sent"].append(
				{"group": group_name, "branch": branch, "to": to_emails, "cc": cc_emails, "rows": len(data)}
			)
		except Exception as e:
			frappe.db.rollback()
			frappe.log_error(frappe.get_traceback(), f"Pending Pattern Set Transfer email failed: {group_name}"[:140])
			result["failed"].append({"group": group_name, "error": str(e)})

	warn_unreached_transfers(covered_branches, logger)
	return result


def warn_unreached_transfers(covered_branches, logger):
	"""Pending transfers whose PO branch has no Email Group are never emailed. Make that visible."""
	rows = frappe.db.sql(
		"""
		SELECT IFNULL(po.branch, '') AS branch, COUNT(*) AS cnt
		FROM `tabPattern Set Transfer` pst
		INNER JOIN `tabPurchase Order` po ON po.name = pst.purchase_order
		WHERE pst.docstatus = 0
		GROUP BY IFNULL(po.branch, '')
		""",
		as_dict=True,
	)
	missed = [f"{r.branch or 'PO without branch'}: {r.cnt}" for r in rows if r.branch not in covered_branches]
	if missed:
		logger.warning(
			f"{REPORT_NAME}: pending transfers not emailed, no Email Group for this branch ({'; '.join(missed)})."
		)


def get_user_branches(user):
	"""Branches the user is limited to by Branch User Permissions, or None when not limited."""
	if not user or user in SYSTEM_USERS:
		return None
	from frappe.core.doctype.user_permission.user_permission import get_user_permissions

	branches = {d.get("doc") for d in (get_user_permissions(user).get("Branch") or [])}
	return branches or None


def filter_by_branch_permission(emails, branch, logger):
	"""Keep only the addresses whose user may see this branch. A user without Branch User Permissions
	sees every branch. A group without a branch (all rows) is sent only to users with no limit."""
	if not emails:
		return []
	users = {
		(u.email or "").strip().lower(): u.name
		for u in frappe.get_all("User", filters={"email": ["in", emails]}, fields=["name", "email"])
	}
	allowed, dropped = [], []
	for email in emails:
		limit = get_user_branches(users.get(email.lower()))
		if limit is None or (branch and branch in limit):
			allowed.append(email)
		else:
			dropped.append(email)
	if dropped:
		logger.warning(f"{REPORT_NAME}: not sent to {', '.join(dropped)}, no User Permission for branch '{branch or 'all'}'.")
	return allowed


def get_user_emails(users):
	"""Email of each enabled user. System users such as Administrator are skipped."""
	emails = []
	for user in sorted(u for u in users if u and u not in SYSTEM_USERS):
		info = frappe.db.get_value("User", user, ["enabled", "email"], as_dict=True)
		if info and info.enabled and info.email:
			emails.append(info.email)
	return emails


def unique_emails(emails):
	"""Valid addresses only, no duplicates (case does not matter), order kept."""
	from frappe.utils import validate_email_address

	seen, out = set(), []
	for e in emails:
		e = (e or "").strip()
		if e.lower() not in seen and validate_email_address(e, throw=False):
			seen.add(e.lower())
			out.append(e)
	return out


def build_email_html(data, columns, branch=None):
	"""Short email: first EMAIL_PREVIEW_ROWS rows, pending days in red. The Excel has every row."""
	from frappe.utils import escape_html, get_url

	available = {c["fieldname"] for c in columns}
	shown = [(label, f) for label, f in EMAIL_COLUMNS if f in available]
	th = "background:#1f3a5f;color:#fff;padding:6px 8px;text-align:left;border:1px solid #ccd"
	head = "".join(f'<th style="{th}">{escape_html(_(label))}</th>' for label, _f in shown)

	body = ""
	for r in data[:EMAIL_PREVIEW_ROWS]:
		cells = ""
		for _label, fieldname in shown:
			value = r.get(fieldname)
			style = "padding:5px 8px;border:1px solid #ccd"
			if fieldname == "aging_days":
				style += ";color:#c00000;font-weight:700"  # days pending in red
				value = _("{0} days").format(cint(value))
			cells += f'<td style="{style}">{escape_html(str(value)) if value not in (None, "") else ""}</td>'
		body += f"<tr>{cells}</tr>"

	total = len(data)
	where = f" ({escape_html(branch)})" if branch else ""
	note = ""
	if total > EMAIL_PREVIEW_ROWS:
		note = f'<p style="color:#6c757d;font-style:italic">{_("Showing {0} of {1}. The attached Excel file has all of them.").format(EMAIL_PREVIEW_ROWS, total)}</p>'
	link = f"{get_url()}/app/query-report/{frappe.utils.quote(REPORT_NAME)}"
	if branch:
		link += f"?branch={frappe.utils.quote(branch)}"
	return (
		f"<p>{_('Pending Pattern Set Transfers')}{where}: <b>{total}</b>. "
		f"{_('Please submit or delete these drafts.')} "
		f'<a href="{link}">{_("Open the report")}</a></p>'
		f'<table style="border-collapse:collapse;font-size:12px"><tr>{head}</tr>{body}</table>{note}'
	)


def build_excel(columns, data, branch=None):
	"""Excel with every report column. Pending days are in red."""
	import datetime
	from decimal import Decimal
	from io import BytesIO

	from openpyxl import Workbook
	from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
	from openpyxl.styles import Font, PatternFill

	wb = Workbook()
	ws = wb.active
	ws.title = REPORT_NAME[:31]
	fields = [c["fieldname"] for c in columns]

	ws.append([c.get("label") or c["fieldname"] for c in columns])
	for cell in ws[1]:
		cell.font = Font(bold=True, color="FFFFFF")
		cell.fill = PatternFill("solid", fgColor="1F3A5F")

	for row_idx, r in enumerate(data, start=2):
		for col, fieldname in enumerate(fields, start=1):
			value = r.get(fieldname)
			cell = ws.cell(row=row_idx, column=col)
			if value is None:
				continue
			if isinstance(value, (datetime.datetime, datetime.date)):
				cell.value = value
				cell.number_format = "DD-MM-YYYY HH:MM" if isinstance(value, datetime.datetime) else "DD-MM-YYYY"
			elif isinstance(value, (int, float, Decimal)):
				cell.value = value
			else:
				# text stays text: no formula from a remark that starts with "=", no illegal characters
				cell.value = ILLEGAL_CHARACTERS_RE.sub("", str(value))
				cell.data_type = "s"
			if fieldname == "aging_days":
				cell.font = Font(bold=True, color="C00000")

	ws.freeze_panes = "A2"
	ws.auto_filter.ref = ws.dimensions
	for i, c in enumerate(columns, start=1):
		ws.column_dimensions[ws.cell(row=1, column=i).column_letter].width = max(12, min(40, (c.get("width") or 120) // 6))

	out = BytesIO()
	wb.save(out)
	suffix = f"_{frappe.scrub(branch)}" if branch else ""
	return {"fname": f"pending_pattern_set_transfer{suffix}_{nowdate()}.xlsx", "fcontent": out.getvalue()}
