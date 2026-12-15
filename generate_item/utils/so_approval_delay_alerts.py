# Copyright (c) 2026, Finbyz and contributors
# For license information, please see license.txt

"""Sales Order approval delay alerts (SO Requirement 10.12.2026, point 6). Recipients come from Report Email Master.

Pending days = days from the Sales Order creation date until today, for orders still not approved (docstatus 0).
This is the same "Pending Approval Days" the SO Approval TAT report shows.

  over 15 days : Level 2
  over 30 days : Level 2 and Level 3
  over 45 days : Level 2, Level 3, Engineering and Operations

Create these Report Email Master records of type Group (each needs at least one user):
  "SO Approval Delay Level 2", "SO Approval Delay Level 3", "SO Approval Delay Engineering",
  "SO Approval Delay Operations".

Once a day, each Sales Order is placed in its highest band only, and one digest email per band is sent with all
newly delayed orders. A comment on the Sales Order ("SO approval delay alert sent: over N days.") records it,
so each band is sent once per order. A band whose groups have no recipients is not marked, it is sent once
recipients exist.
"""

import frappe
from frappe import _
from frappe.utils import date_diff, get_url_to_form, getdate, nowdate

L2 = "SO Approval Delay Level 2"
L3 = "SO Approval Delay Level 3"
ENG = "SO Approval Delay Engineering"
OPS = "SO Approval Delay Operations"

# (over N days, groups), highest first
BANDS = ((45, (L2, L3, ENG, OPS)), (30, (L2, L3)), (15, (L2,)))


def _marker(days):
	return f"SO approval delay alert sent: over {days} days."


def _already_sent(so, days):
	return frappe.db.exists("Comment", {"reference_doctype": "Sales Order", "reference_name": so,
		"comment_type": "Info", "content": ["like", f"%{_marker(days)}%"]})


def _band_for(pending_days):
	for days, groups in BANDS:
		if pending_days > days:
			return days, groups
	return None, None


def get_pending_orders():
	rows = frappe.db.sql(
		"""SELECT name, customer_name, workflow_state, base_net_total, DATE(creation) AS created_on
		FROM `tabSales Order` WHERE docstatus = 0 ORDER BY creation""", as_dict=True)
	today = getdate(nowdate())
	for r in rows:
		r.pending_days = date_diff(today, getdate(r.created_on))
	return rows


def run_daily():
	try:
		send_delay_alerts()
	except Exception:
		frappe.db.rollback()
		frappe.log_error(frappe.get_traceback(), "SO approval delay alert failed")


def send_delay_alerts():
	from generate_item.utils.bank_guarantee_alerts import _group_emails, _sendmail

	by_band = {}
	for r in get_pending_orders():
		days, groups = _band_for(r.pending_days)
		if days and not _already_sent(r.name, days):
			by_band.setdefault(days, (groups, []))[1].append(r)

	for days, (groups, orders) in by_band.items():
		to, cc = [], []
		for g in groups:
			t, c = _group_emails(g)
			to += t
			cc += c
		to = list(dict.fromkeys(e for e in to if e))
		cc = [e for e in dict.fromkeys(cc) if e and e not in to]
		if not to:
			frappe.logger("so_approval_delay").warning(f"No recipients in {groups}, over {days} days digest not sent.")
			continue
		head = "".join(f"<th style='text-align:left;padding:2px 12px 2px 0'>{h}</th>" for h in (_("Sales Order"), _("Customer"), _("Workflow State"), _("Pending Days"), _("Order Value")))
		body = "".join(
			f"<tr><td style='padding:2px 12px 2px 0'><a href='{get_url_to_form('Sales Order', o.name)}'>{o.name}</a></td>"
			f"<td style='padding:2px 12px 2px 0'>{o.customer_name or ''}</td><td style='padding:2px 12px 2px 0'>{o.workflow_state or ''}</td>"
			f"<td style='padding:2px 12px 2px 0'>{o.pending_days}</td><td>{frappe.utils.fmt_money(o.base_net_total or 0)}</td></tr>"
			for o in orders
		)
		if not _sendmail(
			recipients=to, cc=cc,
			subject=_("{0} Sales Order(s) pending approval for over {1} days").format(len(orders), days),
			message=f"<p>{_('These Sales Orders are still not approved after more than {0} days.').format(days)}</p><table><tr>{head}</tr>{body}</table>",
		):
			continue  # not sent (mail not set up or failed): do not mark, try again next run
		for o in orders:
			frappe.get_doc({"doctype": "Comment", "comment_type": "Info", "reference_doctype": "Sales Order",
				"reference_name": o.name, "content": _marker(days)}).insert(ignore_permissions=True)
		frappe.db.commit()
