# Copyright (c) 2026, Finbyz and contributors
# For license information, please see license.txt

import re

import frappe
from generate_item.utils.commercial_values import apply_commercial_values
from frappe import _
from frappe.utils import add_days, add_months, date_diff, flt, getdate, now_datetime, nowdate, today

REMARK_CHILD_DT = "SO Approval Remark History"


def execute(filters=None):
	filters = frappe._dict(filters or {})
	return get_columns(), get_data(filters)


def get_columns():
	return [
		{"label": _("Sales Order"), "fieldname": "sales_order", "fieldtype": "Link", "options": "Sales Order", "width": 140},
		{"label": _("Order Status"), "fieldname": "order_status", "fieldtype": "Data", "width": 130},
		{"label": _("Sales Person 1"), "fieldname": "sales_person_1", "fieldtype": "Data", "width": 130},
		{"label": _("Sales Person 2"), "fieldname": "sales_person_2", "fieldtype": "Data", "width": 130},
		
		{"label": _("Customer Name"), "fieldname": "customer_name", "fieldtype": "Data", "width": 220},
		{"label": _("Customer PO Number"), "fieldname": "po_no", "fieldtype": "Data", "width": 160},
		{"label": _("Customer PO Date"), "fieldname": "po_date", "fieldtype": "Date", "width": 110},
		{"label": _("Order Date"), "fieldname": "order_date", "fieldtype": "Date", "width": 100},
		{"label": _("Approved Date"), "fieldname": "approved_date", "fieldtype": "Date", "width": 110},
		{"label": _("Entry Within Days"), "fieldname": "entry_within_days", "fieldtype": "Int", "width": 120},
		{"label": _("Pending Approval Days"), "fieldname": "pending_approval_days", "fieldtype": "Int", "width": 140},
		{"label": _("Approval Within Days"), "fieldname": "approval_within_days", "fieldtype": "Int", "width": 140},
		{"label": _("Total Days"), "fieldname": "total_days", "fieldtype": "Int", "width": 100},
		{"label": _("Order Delivery Date"), "fieldname": "delivery_date", "fieldtype": "Date", "width": 120},
		{"label": _("Order Value (Excl. Tax)"), "fieldname": "order_value", "fieldtype": "Currency", "width": 150},
		# Editable from the report (see .js) - latest row of the SO Approval Remark History table
		{"label": _("Remark"), "fieldname": "remark", "fieldtype": "Small Text", "width": 280, "editable": 1},
		{"label": _("Updated On"), "fieldname": "updated_on", "fieldtype": "Date", "width": 100},
		# MRB columns (TASK42115). MRB Status / MRB Remark are editable from the report (see .js)
		{"label": _("Last Invoice Date"), "fieldname": "last_invoice_date", "fieldtype": "Date", "width": 120},
		{"label": _("MRB Documents Required"), "fieldname": "mrb_documents_required", "fieldtype": "Data", "width": 150},
		{"label": _("Amount of Final Documents"), "fieldname": "final_documents_amount", "fieldtype": "Currency", "width": 170},
		{"label": _("MRB Status"), "fieldname": "mrb_status", "fieldtype": "Data", "width": 120, "editable": 1},
		{"label": _("MRB Remark"), "fieldname": "mrb_remark", "fieldtype": "Small Text", "width": 240, "editable": 1},
	]


def get_data(filters):
	conditions, values = get_conditions(filters)

	orders = frappe.db.sql(
		f"""
		SELECT
			so.name AS sales_order,
			so.status AS order_status,
			so.workflow_state,
			so.transaction_date AS order_date,
			so.delivery_date,
			so.base_net_total AS order_value,
			so.customer_name,
			so.po_no,
			so.po_date,
			so.mrb_documents_required AS mrb_documents_required,
			so.retention_percentage AS retention_percentage,
			so.base_net_total AS net_total_for_mrb,
			DATE(so.creation) AS created_on,
			(
				SELECT DATE(MAX(sc.modification_time))
				FROM `tabState Change Items` sc
				WHERE sc.parent = so.name
					AND sc.parenttype = 'Sales Order'
					AND sc.workflow_state = 'Approved'
			) AS approved_on
		FROM `tabSales Order` so
		WHERE 1 = 1
		{conditions}
		ORDER BY so.transaction_date, so.name
		""",
		values,
		as_dict=True,
	)

	if not orders:
		return []

	apply_commercial_values(
		orders,
		{"mrb_documents_required": "MRB Documents Required", "retention_percentage": "Retention Percentage"},
		name_key="sales_order",
	)
	names = [d.sales_order for d in orders]
	sales_persons = get_top_two_sales_persons(names)
	remarks = get_latest_remarks(names)
	last_invoices = get_last_invoice_dates(names)
	mrb_rows = get_latest_mrb(names)
	today_date = getdate(today())
	data = []

	for d in orders:
		is_approved = d.workflow_state == "Approved" and d.approved_on
		approved_date = getdate(d.approved_on) if is_approved else None
		order_date = getdate(d.order_date) if d.order_date else None
		po_date = getdate(d.po_date) if d.po_date else None

		# Entry Within Days = Order Date - Customer PO Date
		entry_days = date_diff(order_date, po_date) if order_date and po_date else 0
		# Pending Approval Days = created date till today (0 once approved)
		pending_days = 0 if approved_date else date_diff(today_date, getdate(d.created_on))
		# Approval Within Days = Approved Date - Order Date
		approval_days = date_diff(approved_date, order_date) if approved_date and order_date else 0

		sp = sales_persons.get(d.sales_order, [])
		rem = remarks.get(d.sales_order, {})
		mrb = mrb_rows.get(d.sales_order, {})
		mrb_required = d.mrb_documents_required or ""

		data.append({
			"sales_order": d.sales_order,
			"order_status": d.order_status,
			"order_date": d.order_date,
			"delivery_date": d.delivery_date,
			"order_value": d.order_value or 0,
			"sales_person_1": sp[0] if len(sp) > 0 else None,
			"sales_person_2": sp[1] if len(sp) > 1 else None,
			"customer_name": d.customer_name,
			"po_no": d.po_no,
			"po_date": d.po_date,
			"approved_date": approved_date,
			"entry_within_days": entry_days,
			"pending_approval_days": pending_days,
			"approval_within_days": approval_days,
			"total_days": entry_days + approval_days,
			"remark": rem.get("remark") or "",
			"updated_on": getdate(rem["modified_on"]) if rem.get("modified_on") else None,
			"last_invoice_date": last_invoices.get(d.sales_order),
			"mrb_documents_required": mrb_required,
			"final_documents_amount": get_final_documents_amount(d.net_total_for_mrb, d.retention_percentage, mrb_required),
			"mrb_status": mrb.get("mrb_status") or "",
			"mrb_remark": mrb.get("mrb_remark") or "",
		})

	return data


def get_top_two_sales_persons(order_names):
	rows = frappe.db.sql(
		"""
		SELECT parent, sales_person
		FROM `tabSales Team`
		WHERE parenttype = 'Sales Order' AND parent IN %(names)s
		ORDER BY parent, idx
		""",
		{"names": order_names},
		as_dict=True,
	)
	result = {}
	for r in rows:
		result.setdefault(r.parent, [])
		if len(result[r.parent]) < 2:
			result[r.parent].append(r.sales_person)
	return result


def get_latest_remarks(order_names):
	"""Latest row (highest idx) of the remark history child table, per Sales Order."""
	rows = frappe.db.sql(
		f"""
		SELECT parent, remark, modified_on
		FROM `tab{REMARK_CHILD_DT}`
		WHERE parenttype = 'Sales Order' AND parent IN %(names)s
		ORDER BY parent, idx
		""",
		{"names": order_names},
		as_dict=True,
	)
	result = {}
	for r in rows:  # later rows overwrite earlier ones -> latest wins
		result[r.parent] = r
	return result


def get_last_invoice_dates(order_names):
	"""Posting date of the most recently created (non-cancelled) Sales Invoice made against each Sales Order."""
	rows = frappe.db.sql(
		"""
		SELECT sii.sales_order, si.posting_date
		FROM `tabSales Invoice Item` sii
		INNER JOIN `tabSales Invoice` si ON si.name = sii.parent
		WHERE sii.sales_order IN %(names)s AND si.docstatus < 2
		ORDER BY si.creation, si.name
		""",
		{"names": order_names},
		as_dict=True,
	)
	result = {}
	for r in rows:  # later (newer) invoices overwrite earlier ones
		result[r.sales_order] = r.posting_date
	return result


def get_final_documents_amount(net_total, retention_percentage, mrb_required):
	"""Net total x retention % / 100. Only when MRB Documents Required = Yes."""
	# The Commercial table value is typed text, so ignore case and spaces
	if str(mrb_required or "").strip().lower() != "yes":
		return 0
	percent = flt(str(retention_percentage or "").replace("%", "").strip())
	return flt(flt(net_total) * percent / 100, 2)


def get_latest_mrb(order_names):
	"""Latest MRB Status / MRB Remark per Sales Order (latest row that has either value)."""
	rows = frappe.db.sql(
		f"""
		SELECT parent, mrb_status, mrb_remark
		FROM `tab{REMARK_CHILD_DT}`
		WHERE parenttype = 'Sales Order' AND parent IN %(names)s
			AND (IFNULL(mrb_status, '') != '' OR IFNULL(mrb_remark, '') != '')
		ORDER BY parent, idx
		""",
		{"names": order_names},
		as_dict=True,
	)
	result = {}
	for r in rows:
		result[r.parent] = r
	return result


def resolve_period(period):
	import datetime

	today_date = getdate(nowdate())
	if not period or period == "Custom":
		return None, None

	if period == "Today":
		return today_date, today_date
	elif period == "This Week":
		start = today_date - datetime.timedelta(days=today_date.weekday())
		return start, today_date
	elif period == "Last Week":
		start = today_date - datetime.timedelta(days=today_date.weekday() + 7)
		end = start + datetime.timedelta(days=6)
		return start, end
	elif period == "This Month":
		start = today_date.replace(day=1)
		return start, today_date
	elif period == "Last Month":
		last_day_prev_month = today_date.replace(day=1) - datetime.timedelta(days=1)
		start = last_day_prev_month.replace(day=1)
		return start, last_day_prev_month
	elif period == "This Quarter":
		start = add_months(today_date, -3)
		return start, today_date
	elif period == "Last Quarter":
		this_q_start = add_months(today_date, -3)
		last_q_end = add_days(this_q_start, -1)
		last_q_start = add_months(this_q_start, -3)
		return last_q_start, last_q_end
	elif period == "This Year":
		start = today_date.replace(month=1, day=1)
		return start, today_date
	elif period == "Last Year":
		start = today_date.replace(year=today_date.year - 1, month=1, day=1)
		end = today_date.replace(year=today_date.year - 1, month=12, day=31)
		return start, end
	return None, None


def get_conditions(filters):
	conditions, values = [], {}

	period = filters.get("period")
	if period and period != "Custom":
		p_from, p_to = resolve_period(period)
		if p_from and not filters.get("from_date"):
			filters["from_date"] = p_from
		if p_to and not filters.get("to_date"):
			filters["to_date"] = p_to

	if filters.get("from_date"):
		conditions.append("AND so.transaction_date >= %(from_date)s")
		values["from_date"] = filters.from_date
	if filters.get("to_date"):
		conditions.append("AND so.transaction_date <= %(to_date)s")
		values["to_date"] = filters.to_date
	if filters.get("sales_order"):
		conditions.append("AND so.name = %(sales_order)s")
		values["sales_order"] = filters.sales_order
	if filters.get("customer"):
		conditions.append("AND so.customer = %(customer)s")
		values["customer"] = filters.customer
	if filters.get("branch"):
		conditions.append("AND so.branch = %(branch)s")
		values["branch"] = filters.branch
	if filters.get("owner"):
		conditions.append("AND so.owner = %(owner)s")
		values["owner"] = filters.owner

	# Status filter: default to Draft using py side if not provided
	status = filters.get("status")
	if isinstance(status, str):
		status = frappe.parse_json(status) if status.startswith("[") else [s.strip() for s in status.split(",") if s.strip()]
	if status:
		conditions.append("AND so.status IN %(status)s")
		values["status"] = tuple(status)

	return " " + " ".join(conditions), values


# ---------------------------------------------------------
# EDIT REMARK FROM REPORT
# ---------------------------------------------------------

def get_remark_parentfield():
	"""Find the Table field on Sales Order that points to SO Approval Remark History."""
	fields = frappe.get_meta("Sales Order").get("fields", {"fieldtype": "Table", "options": REMARK_CHILD_DT})
	if not fields:
		frappe.throw(_("Sales Order has no table field linked to {0}").format(REMARK_CHILD_DT))
	return fields[0].fieldname


@frappe.whitelist()
def bulk_update_remarks(changes):
	"""Save multiple remarks at once from the report's Save Changes button.
	changes: JSON string or dict of {sales_order: new_remark}"""
	if isinstance(changes, str):
		try:
			changes = frappe.parse_json(changes)
		except Exception:
			import ast
			try:
				changes = ast.literal_eval(changes)
			except Exception:
				changes = {}
	if not changes or not isinstance(changes, dict):
		return {"updated": 0}

	updated = 0
	parentfield = get_remark_parentfield()
	now = now_datetime()
	user = frappe.session.user

	for so, remark in changes.items():
		remark = (remark or "").strip()
		if not remark:
			continue
		if not frappe.has_permission("Sales Order", "write", so):
			continue

		last = frappe.db.sql(
			f"""
			SELECT remark, idx FROM `tab{REMARK_CHILD_DT}`
			WHERE parent = %s AND parenttype = 'Sales Order' AND parentfield = %s
			ORDER BY idx DESC LIMIT 1
			""",
			(so, parentfield),
			as_dict=True,
		)
		if last and (last[0].remark or "").strip() == remark:
			continue

		row = frappe.get_doc({
			"doctype": REMARK_CHILD_DT,
			"parent": so,
			"parenttype": "Sales Order",
			"parentfield": parentfield,
			"idx": (last[0].idx if last else 0) + 1,
			"modified_by1": user,
			"modified_on": now,
			"remark": remark,
		})
		row.insert(ignore_permissions=True)
		frappe.clear_document_cache("Sales Order", so)
		updated += 1

	return {"updated": updated}


MRB_STATUS_OPTIONS = ("Pending", "Submitted", "Commented", "Approved")


@frappe.whitelist()
def bulk_update_mrb(changes):
	"""Save MRB Status / MRB Remark edits from the report (Draft, Submitted and Approved orders).
	changes: JSON string or dict of {sales_order: {"mrb_status": ..., "mrb_remark": ...}}
	Each save appends a new row to the SO Approval Remark History log. The current Remark is
	copied into the new row so the existing Remark column keeps showing the same text."""
	if isinstance(changes, str):
		changes = frappe.parse_json(changes)
	if not changes or not isinstance(changes, dict):
		return {"updated": 0}

	parentfield = get_remark_parentfield()
	now = now_datetime()
	user = frappe.session.user
	updated = 0

	for so, change in changes.items():
		if not isinstance(change, dict):
			continue
		if not frappe.has_permission("Sales Order", "write", so):
			continue

		current = get_latest_mrb([so]).get(so, {})
		status = change.get("mrb_status", current.get("mrb_status") or "") or ""
		remark = change.get("mrb_remark", current.get("mrb_remark") or "") or ""
		remark = remark.strip()
		if status and status not in MRB_STATUS_OPTIONS:
			frappe.throw(_("Invalid MRB Status {0} for {1}").format(status, so))
		if status == (current.get("mrb_status") or "") and remark == (current.get("mrb_remark") or "").strip():
			continue

		last = frappe.db.sql(
			f"""
			SELECT remark, idx FROM `tab{REMARK_CHILD_DT}`
			WHERE parent = %s AND parenttype = 'Sales Order' AND parentfield = %s
			ORDER BY idx DESC LIMIT 1
			""",
			(so, parentfield),
			as_dict=True,
		)
		row = frappe.get_doc({
			"doctype": REMARK_CHILD_DT,
			"parent": so,
			"parenttype": "Sales Order",
			"parentfield": parentfield,
			"idx": (last[0].idx if last else 0) + 1,
			"modified_by1": user,
			"modified_on": now,
			"remark": last[0].remark if last else "",
			"mrb_status": status,
			"mrb_remark": remark,
		})
		# Direct child insert: the parent may be submitted, so no parent save/validation
		row.insert(ignore_permissions=True)
		frappe.clear_document_cache("Sales Order", so)
		updated += 1

	return {"updated": updated}


@frappe.whitelist()
def update_remark(sales_order, remark):
	"""Append a new row to the Sales Order's remark history (works on submitted orders too)."""
	remark = (remark or "").strip()
	if not remark:
		frappe.throw(_("Remark cannot be empty"))

	if not frappe.has_permission("Sales Order", "write", sales_order):
		frappe.throw(_("You do not have permission to update Sales Order {0}").format(sales_order), frappe.PermissionError)

	parentfield = get_remark_parentfield()

	last = frappe.db.sql(
		f"""
		SELECT remark, idx FROM `tab{REMARK_CHILD_DT}`
		WHERE parent = %s AND parenttype = 'Sales Order' AND parentfield = %s
		ORDER BY idx DESC LIMIT 1
		""",
		(sales_order, parentfield),
		as_dict=True,
	)
	if last and (last[0].remark or "").strip() == remark:
		return {"changed": False, "remark": remark}

	row = frappe.get_doc({
		"doctype": REMARK_CHILD_DT,
		"parent": sales_order,
		"parenttype": "Sales Order",
		"parentfield": parentfield,
		"idx": (last[0].idx if last else 0) + 1,
		"modified_by1": frappe.session.user,
		"modified_on": now_datetime(),
		"remark": remark,
	})
	# Insert the child row directly: the parent may be submitted, so no parent save/validation
	row.insert(ignore_permissions=True)
	frappe.clear_document_cache("Sales Order", sales_order)

	return {"changed": True, "remark": remark}


SO_APPROVAL_TAT_BRANCH_RECIPIENTS = {
	"Sanand": "dhanvant.marathe@finbyz.tech",
	"Nandikoor": ["dhanvant.marathe@finbyz.tech", "ritik.patwa@finbyz.tech"],
	"Rabale": ["dhanvant.marathe@finbyz.tech", "ritik.patwa@finbyz.tech"],
}


def normalize_email_recipients(recipients):
	"""Normalize a single address or list of addresses for frappe.sendmail."""
	if isinstance(recipients, str):
		recipients = [recipients]
	elif not isinstance(recipients, (list, tuple, set)):
		return []

	normalized = []
	seen = set()
	for recipient in recipients:
		for email in re.split(r"[,;]", str(recipient or "")):
			email = email.strip()
			if email and email.lower() not in seen:
				normalized.append(email)
				seen.add(email.lower())
	return normalized


def send_so_approval_tat_email(branch=None, filters=None):
	"""Send SO Approval TAT Draft data separately to creators and branch recipients."""
	logger = frappe.logger("report_email_scheduler")
	base_filters = dict(filters or {})
	base_filters["status"] = ["Draft"]
	target_branch = branch or base_filters.get("branch")
	base_filters.pop("branch", None)
	base_filters.pop("owner", None)

	result = {
		"status": "completed",
		"user_sent": [],
		"branch_sent": [],
		"sent": [],
		"skipped": [],
		"failed": [],
	}
	_send_creator_reports(base_filters, target_branch, result, logger)

	branches = [target_branch] if target_branch else _get_active_branches()
	_send_full_report(base_filters, result, logger)

	if result["failed"]:
		result["status"] = "completed_with_errors"
	return result


def _get_active_branches():
	if not frappe.db.table_exists("Branch"):
		return []

	meta = frappe.get_meta("Branch")
	filters = {}
	if meta.has_field("disabled"):
		filters["disabled"] = 0
	elif meta.has_field("enabled"):
		filters["enabled"] = 1

	return frappe.get_all("Branch", filters=filters, pluck="name", order_by="name asc")


def _send_creator_reports(base_filters, target_branch, result, logger):
	owners = sorted({
		owner
		for owner in frappe.get_all("Sales Order", filters={"status": "Draft"}, pluck="owner")
		if owner
	})
	# owners = ['dhanvant.marathe@finbyz.tech']
	for owner in owners:
		try:
			recipients = normalize_email_recipients(frappe.db.get_value("User", owner, "email"))
			if not recipients:
				logger.warning(f"SO Approval TAT skipped creator '{owner}': no email address is configured.")
				result["skipped"].append({"owner": owner, "reason": "no_email"})
				continue

			user_filters = dict(base_filters, owner=owner)
			if target_branch:
				user_filters["branch"] = target_branch
			columns, data = execute(filters=frappe._dict(user_filters))
			if not data:
				result["skipped"].append({"owner": owner, "reason": "no_draft_data"})
				continue
			_send_email(columns, data, recipients, owner=owner)
			result["user_sent"].append({"owner": owner, "recipients": recipients, "record_count": len(data)})
		except Exception as error:
			logger.error(f"SO Approval TAT user email failed for '{owner}': {error}")
			frappe.log_error(frappe.get_traceback(), f"SO Approval TAT email failed for creator {owner}")
			result["failed"].append({"owner": owner, "error": str(error)})


# def _send_branch_reports(base_filters, branches, result, logger):
# 	for branch_name in branches:
# 		branch_filters = dict(base_filters, branch=branch_name)
# 		try:
# 			columns, data = execute(filters=frappe._dict(branch_filters))
# 			if not data:
# 				result["skipped"].append({"branch": branch_name, "reason": "no_draft_data"})
# 				continue
# 			recipients = normalize_email_recipients(SO_APPROVAL_TAT_BRANCH_RECIPIENTS.get(branch_name))
# 			if not recipients:
# 				logger.warning(f"SO Approval TAT skipped branch '{branch_name}': no recipients are mapped.")
# 				result["skipped"].append({"branch": branch_name, "reason": "no_recipients"})
# 				continue
# 			_send_email(columns, data, recipients, branch=branch_name)
# 			result["branch_sent"].append({
# 				"branch": branch_name,
# 				"recipients": recipients,
# 				"record_count": len(data),
# 			})
# 		except Exception as error:
# 			logger.error(f"SO Approval TAT branch email failed for '{branch_name}': {error}")
# 			frappe.log_error(frappe.get_traceback(), f"SO Approval TAT email failed for branch {branch_name}")
# 			result["failed"].append({"branch": branch_name, "error": str(error)})



SO_APPROVAL_TAT_RECIPIENTS = ["sanjay.n@steelstrong.com"]
# SO_APPROVAL_TAT_RECIPIENTS = ["dhanvant.marathe@finbyz.tech"]
SO_APPROVAL_TAT_CC = ["ritik.patwa@finbyz.tech", "vishal.patel@finbyz.tech"]


def _send_full_report(base_filters, result, logger):
	try:
		filters = dict(base_filters)
		filters.pop("branch", None)

		columns, data = execute(filters=frappe._dict(filters))

		if not data:
			result.setdefault("skipped", []).append({"reason": "no_draft_data"})
			return

		recipients = normalize_email_recipients(SO_APPROVAL_TAT_RECIPIENTS)
		cc = normalize_email_recipients(SO_APPROVAL_TAT_CC)
		_send_email(columns, data, recipients, cc=cc)

		result.setdefault("sent", []).append({
			"recipients": recipients,
			"cc": cc,
			"record_count": len(data),
		})

	except Exception as error:
		logger.error(f"SO Approval TAT email failed: {error}")
		frappe.log_error(frappe.get_traceback(), "SO Approval TAT email failed")
		result.setdefault("failed", []).append({"error": str(error)})

def _send_email(columns, data, recipients, branch=None, owner=None, cc=None):
	from generate_item.utils.report_email_scheduler import (
		build_report_email_html,
		build_report_excel_attachment,
	)

	subject = "SO Approval TAT - Draft Sales Orders"
	if branch:
		subject = f"{subject} - {branch}"
	elif owner:
		subject = f"{subject} created by {owner}"

	sendmail_kwargs = {
		"recipients": recipients,
		"subject": subject,
		"message": build_report_email_html("SO Approval TAT", columns, data, branch=branch),
		"attachments": [build_report_excel_attachment("SO Approval TAT", columns, data, branch=branch)],
		"reference_doctype": "Report",
		"reference_name": "SO Approval TAT",
		"delayed": False,
	}

	if cc:
		recipient_list = normalize_email_recipients(recipients)
		recipient_seen = {r.lower() for r in recipient_list}
		normalized_cc = [
			c for c in normalize_email_recipients(cc) if c.lower() not in recipient_seen
		]
		if normalized_cc:
			sendmail_kwargs["cc"] = normalized_cc

	frappe.sendmail(**sendmail_kwargs)
