# Copyright (c) 2026, Finbyz and contributors
# For license information, please see license.txt

"""Bank Guarantee alerts (SO Requirement 10.12.2026, points 3 to 5). Recipients come from Report Email Master.

Create two Report Email Master records of type Group (each needs at least one user):
  * "SO BG Finance"  - Finance team: BG process start, BG expiry and payment demand reminders.
  * "SO BG Sales"    - Sales team: small-order payment demand reminder (also sent to Finance).
A missing or empty group is logged and skipped, nothing breaks.

Alerts:
  1. ABG, on Sales Order approval (on_submit): Finance starts the ABG process.
  2. PBG, daily: Sales Order is Completed and, when MRB Documents Required = Yes, the MRB Status (SO Approval
     Remark History, set in the SO Approval TAT report) is Submitted or later. Finance starts the PBG process.
  3. Expiry, daily: BG Approved and Valid Till reached, no payment yet. Finance raises the payment demand.
     Repeats every REMINDER_EVERY_DAYS until Payment Received is ticked.
  4. Small BG (below 25,000, BG process not carried out), daily: 18 months after the last invoice date,
     Sales and Finance are told the order is eligible for payment demand. Repeats every
     REMINDER_EVERY_DAYS until Payment Received is ticked.
"""

import frappe
from frappe import _
from frappe.utils import add_months, date_diff, get_url_to_form, getdate, now_datetime, nowdate

FINANCE_GROUP = "SO BG Finance"
SALES_GROUP = "SO BG Sales"
REMINDER_EVERY_DAYS = 3  # TAT: days between repeat reminders
SMALL_BG_WAIT_MONTHS = 18

ROW_SQL = """
	SELECT bg.name AS row_name, bg.parent AS so, bg.bg_type, bg.bg_percentage, bg.bg_amount, bg.bg_status,
		bg.bg_valid_till, bg.last_reminder_on, bg.start_notified_on,
		so.customer, so.status AS so_status, (SELECT c.value FROM `tabCommercial` c WHERE c.parent = so.name AND c.parenttype = 'Sales Order'
			AND c.parentfield = 'commercial' AND c.label = 'MRB Documents Required' LIMIT 1) AS mrb_documents_required,
		so.currency
	FROM `tabSO Bank Guarantee` bg
	INNER JOIN `tabSales Order` so ON so.name = bg.parent
	WHERE bg.parenttype = 'Sales Order' AND bg.parentfield = 'bank_guarantee' AND so.docstatus = 1
"""


def _sendmail(reference_doctype=None, **kw):
	"""frappe.sendmail that never raises: a mail problem (for example no default outgoing Email Account)
	must never stop a Sales Order approval or a scheduled job. Returns True only when the mail was queued."""
	try:
		from frappe.email.doctype.email_account.email_account import EmailAccount

		if not EmailAccount.find_outgoing(match_by_doctype=reference_doctype, _raise_error=False):
			frappe.logger("bank_guarantee").warning("No default outgoing Email Account, alert mail not sent.")
			return False
		frappe.sendmail(reference_doctype=reference_doctype, **kw)
		return True
	except Exception:
		frappe.clear_messages()
		frappe.log_error(frappe.get_traceback(), "SO alert mail failed (not blocking)"[:140])
		return False


def _group_emails(group):
	if not frappe.db.exists("Report Email Master", group):
		frappe.logger("bank_guarantee").warning(f"Report Email Master group '{group}' not found, nothing sent to it.")
		return [], []
	from generate_item.utils.report_email_scheduler import resolve_recipients_for_group

	res = resolve_recipients_for_group(group)
	return res.get("to", []), res.get("cc", [])


def _send(groups, subject, intro, row):
	to, cc = [], []
	for g in groups:
		t, c = _group_emails(g)
		to += t
		cc += c
	to = list(dict.fromkeys(e for e in to if e))
	cc = [e for e in dict.fromkeys(cc) if e and e not in to]
	if not to:
		frappe.logger("bank_guarantee").warning(f"{row.so}: no recipients in {groups}, '{subject}' not sent.")
		return False
	link = get_url_to_form("Sales Order", row.so)
	details = [
		(_("Sales Order"), f"<a href='{link}'>{row.so}</a>"), (_("Customer"), row.customer or ""),
		(_("BG Type"), row.bg_type), (_("BG %"), row.bg_percentage), (_("BG Amount"), row.bg_amount),
		(_("BG Status"), row.bg_status or ""), (_("BG Valid Till"), row.bg_valid_till or ""),
	]
	table = "".join(f"<tr><td style='padding:2px 12px 2px 0'><b>{k}</b></td><td>{v}</td></tr>" for k, v in details)
	return _sendmail(
		recipients=to, cc=cc, subject=subject, message=f"<p>{intro}</p><table>{table}</table>",
		reference_doctype="Sales Order", reference_name=row.so,
	)


def _stamp(row, field):
	frappe.db.set_value("SO Bank Guarantee", row.row_name, field, now_datetime(), update_modified=False)


def _reminder_due(row):
	return not row.last_reminder_on or date_diff(nowdate(), getdate(row.last_reminder_on)) >= REMINDER_EVERY_DAYS


# 1. ABG on approval -------------------------------------------------------------------------

def on_submit_notify(doc, method=None):
	for r in doc.get("bank_guarantee") or []:
		if r.bg_type == "ABG" and not r.below_threshold and not r.start_notified_on:
			row = frappe._dict(r.as_dict(), row_name=r.name, so=doc.name, customer=doc.customer)
			if _send([FINANCE_GROUP], _("Start ABG process: Sales Order {0}").format(doc.name),
				_("Sales Order {0} is approved. Please start the Advance Bank Guarantee (ABG) process.").format(doc.name), row):
				_stamp(row, "start_notified_on")


# 2. PBG start, 3. expiry, 4. small BG ------------------------------------------------------

MRB_SUBMITTED = ("Submitted", "Commented", "Approved")  # MRB Status values that mean "submitted or later"


def mrb_submitted_on(sales_order):
	"""Date the MRB first reached Submitted (or later) in the SO Approval Remark History, else None."""
	rows = frappe.db.sql(
		"""SELECT mrb_status, modified_on FROM `tabSO Approval Remark History`
		WHERE parenttype = 'Sales Order' AND parent = %s AND IFNULL(mrb_status, '') != '' ORDER BY idx""",
		sales_order, as_dict=True)
	for r in rows:
		if r.mrb_status in MRB_SUBMITTED:
			return getdate(r.modified_on)
	return None


def pbg_start_alerts():
	rows = frappe.db.sql(ROW_SQL + " AND bg.bg_type = 'PBG' AND bg.below_threshold = 0 AND bg.start_notified_on IS NULL AND so.status = 'Completed'", as_dict=True)
	for r in rows:
		submitted = mrb_submitted_on(r.so)
		if (r.mrb_documents_required or "").strip().lower() == "yes" and not submitted:
			continue  # waiting for MRB submission
		note = _(" MRB was submitted on {0}.").format(submitted) if submitted else ""
		if _send([FINANCE_GROUP], _("Start PBG process: Sales Order {0}").format(r.so),
			_("Sales Order {0} is Complete.{1} Please start the Performance Bank Guarantee (PBG) process.").format(r.so, note), r):
			_stamp(r, "start_notified_on")
			frappe.db.commit()


def expiry_alerts():
	rows = frappe.db.sql(ROW_SQL + " AND bg.below_threshold = 0 AND bg.payment_received = 0 AND bg.bg_status = 'BG Approved' AND bg.bg_valid_till <= %s", nowdate(), as_dict=True)
	for r in rows:
		if _reminder_due(r) and _send([FINANCE_GROUP], _("BG expired, raise payment demand: Sales Order {0}").format(r.so),
			_("The {0} Bank Guarantee of Sales Order {1} expired on {2}. Please raise the payment demand. This reminder repeats every {3} days until payment is received.").format(r.bg_type, r.so, r.bg_valid_till, REMINDER_EVERY_DAYS), r):
			_stamp(r, "last_reminder_on")
			frappe.db.commit()


def last_invoice_date(sales_order):
	return frappe.db.sql(
		"""SELECT MAX(si.posting_date) FROM `tabSales Invoice` si
		INNER JOIN `tabSales Invoice Item` sii ON sii.parent = si.name
		WHERE si.docstatus = 1 AND sii.sales_order = %s""", sales_order)[0][0]


def small_bg_alerts():
	rows = frappe.db.sql(ROW_SQL + " AND bg.below_threshold = 1 AND bg.payment_received = 0", as_dict=True)
	for r in rows:
		last = last_invoice_date(r.so)
		if not last or add_months(getdate(last), SMALL_BG_WAIT_MONTHS) > getdate(nowdate()):
			continue
		if _reminder_due(r) and _send([SALES_GROUP, FINANCE_GROUP], _("Eligible for payment demand: Sales Order {0}").format(r.so),
			_("Sales Order {0} has a {1} Bank Guarantee below the minimum, so no BG was taken. {2} months have passed since the last invoice ({3}). The order is eligible for payment demand. This reminder repeats every {4} days until payment is received.").format(r.so, r.bg_type, SMALL_BG_WAIT_MONTHS, last, REMINDER_EVERY_DAYS), r):
			_stamp(r, "last_reminder_on")
			frappe.db.commit()


def run_daily():
	for fn in (pbg_start_alerts, expiry_alerts, small_bg_alerts):
		try:
			fn()
		except Exception:
			frappe.db.rollback()
			frappe.log_error(frappe.get_traceback(), f"Bank Guarantee alert failed: {fn.__name__}"[:140])
