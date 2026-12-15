# Copyright (c) 2026, Finbyz and contributors
# For license information, please see license.txt

"""Bank Guarantee table on Sales Order (SO Requirement 10.12.2026, points 2 to 5).

* ABG / PBG Required and their percentages come from the Commercial table (Step 2).
* One row per type in `bank_guarantee`: BG Type, BG Percentage and BG Amount are filled by the system
  (BG Amount = Sales Order basic value x BG %). Finance enters BG Status and BG Valid Till.
* Below BG_MIN_AMOUNT the BG process is not carried out: the row is marked and has no status.
* Every status change is logged in `bg_status_history` with date and user.
"""

import frappe
from frappe import _
from frappe.utils import flt, getdate, now_datetime, nowdate

BG_MIN_AMOUNT = 25000
FINANCE_ROLES = {"Accounts User", "Accounts Manager", "System Manager"}
TERMS = (("ABG", "ABG Required", "ABG Percentage"), ("PBG", "PBG Required", "PBG Percentage"))


def _commercial_value(doc, label):
	for r in doc.get("commercial") or []:
		if r.label == label:
			return str(r.value or "").strip()
	return ""


def sync_bank_guarantee(doc, method=None):
	"""Called from the Sales Order validate hook, after the ABG / PBG term checks."""
	before = doc.get_doc_before_save() if not doc.is_new() else None
	old_status = {r.bg_type: (r.bg_status or "") for r in (before.get("bank_guarantee") or [])} if before else {}
	old_valid = {r.bg_type: r.bg_valid_till for r in (before.get("bank_guarantee") or [])} if before else {}
	just_submitted = bool(before) and before.docstatus == 0 and doc.docstatus == 1

	_check_finance_only(doc, old_status, old_valid)

	rows = {r.bg_type: r for r in (doc.get("bank_guarantee") or [])}
	for bg_type, req_label, pct_label in TERMS:
		required = _commercial_value(doc, req_label).lower() == "yes"
		row = rows.get(bg_type)
		if not required:
			if row and doc.docstatus == 0 and not row.bg_status:
				doc.remove(row)
			continue
		pct = flt(_commercial_value(doc, pct_label))
		if not row:
			row = doc.append("bank_guarantee", {"bg_type": bg_type})
		row.bg_percentage = pct
		row.bg_amount = flt(flt(doc.base_net_total) * pct / 100, 2)
		row.below_threshold = 1 if row.bg_amount < BG_MIN_AMOUNT else 0
		if row.below_threshold:
			if row.bg_status or row.bg_valid_till:
				frappe.throw(
					_("{0}: BG amount is below {1}, so the BG process is not carried out. Status and Valid Till cannot be set.").format(bg_type, BG_MIN_AMOUNT),
					title=_("BG Not Applicable"),
				)
			continue
		if just_submitted and not row.bg_status:
			row.bg_status = "Form Pending"  # BG process starts when the Sales Order is approved
		if row.bg_status == "BG Approved" and not row.bg_valid_till:
			frappe.throw(_("{0}: BG Valid Till is required when BG Status is BG Approved.").format(bg_type), title=_("BG Valid Till Required"))

	_log_status_changes(doc, old_status)


def _check_finance_only(doc, old_status, old_valid):
	"""Only Finance may change BG Status / Valid Till. Runs on what the user sent, before the system
	fills or sets anything (so the Form Pending set on approval is not blocked)."""
	if FINANCE_ROLES & set(frappe.get_roles()):
		return
	for r in doc.get("bank_guarantee") or []:
		if r.bg_type not in old_status:
			continue  # new row, created by the system
		if (r.bg_status or "") != old_status[r.bg_type] or getdate(r.bg_valid_till) != getdate(old_valid.get(r.bg_type)):
			frappe.throw(_("Only the Finance team can update the Bank Guarantee status and validity."), title=_("Not Allowed"))


def _log_status_changes(doc, old_status):
	for r in doc.get("bank_guarantee") or []:
		if r.bg_status and r.bg_status != old_status.get(r.bg_type, ""):
			doc.append("bg_status_history", {
				"bg_type": r.bg_type, "bg_status": r.bg_status, "valid_till": r.bg_valid_till,
				"changed_on": now_datetime(), "changed_by": frappe.session.user,
			})


@frappe.whitelist()
def update_bank_guarantee(sales_order, bg_type, bg_status=None, bg_valid_till=None, payment_received=None):
	"""Finance updates the Bank Guarantee of an approved Sales Order without Sales Order write
	permission. Touches only the Bank Guarantee row and its status history, nothing else on the order.
	BG Status / Valid Till apply to rows where the BG process runs. Payment Received applies to
	every row (it stops the payment demand reminders)."""
	if not (FINANCE_ROLES & set(frappe.get_roles())):
		frappe.throw(_("Only the Finance team can update the Bank Guarantee."), frappe.PermissionError)
	frappe.has_permission("Sales Order", "read", sales_order, throw=True)

	doc = frappe.get_doc("Sales Order", sales_order)
	if doc.docstatus != 1:
		frappe.throw(_("The Bank Guarantee can be updated only after the Sales Order is approved."))
	row = next((r for r in doc.get("bank_guarantee") or [] if r.bg_type == bg_type), None)
	if not row:
		frappe.throw(_("{0} Bank Guarantee row not found on {1}.").format(bg_type, sales_order))

	values = {}
	if row.below_threshold:
		if bg_status or bg_valid_till:
			frappe.throw(_("{0}: BG amount is below {1}, so the BG process is not carried out. Only Payment Received can be updated.").format(bg_type, BG_MIN_AMOUNT), title=_("BG Not Applicable"))
	else:
		status = bg_status or row.bg_status
		if status not in ("Form Pending", "Form Send", "BG Approved"):
			frappe.throw(_("BG Status must be Form Pending, Form Send or BG Approved."))
		valid_till = getdate(bg_valid_till) if bg_valid_till else row.bg_valid_till
		if status == "BG Approved" and not valid_till:
			frappe.throw(_("{0}: BG Valid Till is required when BG Status is BG Approved.").format(bg_type), title=_("BG Valid Till Required"))
		values.update({"bg_status": status, "bg_valid_till": valid_till})
		if (row.bg_status or "") != status:
			frappe.get_doc({
				"doctype": "SO BG Status History", "parent": doc.name, "parenttype": "Sales Order",
				"parentfield": "bg_status_history", "idx": len(doc.get("bg_status_history") or []) + 1,
				"name": frappe.generate_hash(length=10), "bg_type": bg_type, "bg_status": status,
				"valid_till": valid_till, "changed_on": now_datetime(), "changed_by": frappe.session.user,
				"owner": frappe.session.user,
			}).db_insert()
	if payment_received is not None and payment_received != "":
		received = 1 if str(payment_received).lower() in ("1", "true", "yes") else 0
		values["payment_received"] = received
		values["payment_received_on"] = nowdate() if received and not row.payment_received else (row.payment_received_on if received else None)

	if values:
		frappe.db.set_value("SO Bank Guarantee", row.name, values, update_modified=False)
	doc.add_comment("Edit", _("{0} Bank Guarantee updated: {1}.").format(bg_type, ", ".join(f"{k}={v}" for k, v in values.items())))
	return {k: str(v) if v is not None else None for k, v in values.items()}
