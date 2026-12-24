# Copyright (c) 2026, Finbyz and contributors
# For license information, please see license.txt

"""Manufacturing clearance, GAD and QAP checked separately (SO Requirement 10.12.2026, point 7).

Table `doc_clearance` has one row for GAD and one for QAP. Per document:
  * Customer Approval Required = No          : not required, the SO is approved and handed over.
  * Yes + "CDD cannot change"                : the SO is approved and handed over; document approval runs in
                                               parallel and Sales updates Document Status after approval.
  * Yes + "CDD starts from document approval": the SO stays Draft. Sales changes the CDD (Delivery Date) after the
                                               customer approves the document (it must differ from the CDD at approval and fall after
                                               the approval date), then the SO is approved.
Only a document that needs approval governs clearance, the other one is ignored.
"""

import frappe
from frappe import _
from frappe.utils import getdate, nowdate

DOCS = ("GAD", "QAP")
BASIS_FIXED = "CDD cannot change"
BASIS_FROM_APPROVAL = "CDD starts from document approval"


def clearance_text(row):
	if row.approval_required != "Yes":
		return _("Not required, cleared at approval")
	approved = row.document_status == "Approved"
	if row.cdd_basis == BASIS_FIXED:
		return _("Cleared at approval, document approved") if approved else _("Cleared at approval, document approval in parallel")
	return _("Document approved, SO can be approved") if approved else _("Hold: SO stays Draft until document is approved")


def validate_clearance(doc, method=None):
	before = doc.get_doc_before_save() if not doc.is_new() else None
	just_submitted = doc.docstatus == 1 and (not before or before.docstatus == 0)
	if doc.docstatus == 1 and not just_submitted and not doc.get("doc_clearance"):
		return  # order approved before this feature: leave it untouched

	# exactly one row per document, GAD first
	rows = {}
	for r in list(doc.get("doc_clearance") or []):
		if r.doc_type in DOCS and r.doc_type not in rows:
			rows[r.doc_type] = r
		else:
			doc.remove(r)
	for t in DOCS:
		if t not in rows:
			doc.append("doc_clearance", {"doc_type": t, "approval_required": "No"})
	doc.doc_clearance.sort(key=lambda r: DOCS.index(r.doc_type))
	for i, r in enumerate(doc.doc_clearance, 1):
		r.idx = i
	before_rows = {r.doc_type: r for r in (before.get("doc_clearance") or [])} if before else {}
	for r in doc.doc_clearance:
		r.approval_required = r.approval_required or "No"
		if r.approval_required == "Yes":
			if not r.cdd_basis:
				frappe.throw(_("{0}: select the CDD Basis, because customer approval is required.").format(r.doc_type), title=_("CDD Basis Required"))
			r.document_status = r.document_status or "Pending"
			if r.document_status == "Approved":
				if not r.approved_on:
					# remember the CDD as it was before this approval, Sales must change it afterwards
					r.approved_on = nowdate()
					r.cdd_at_approval = before.delivery_date if before else doc.delivery_date
			else:
				r.approved_on = r.cdd_at_approval = None
		else:
			r.cdd_basis = r.document_status = r.approved_on = r.cdd_at_approval = None
		r.clearance = clearance_text(r)

	if just_submitted:
		for r in doc.doc_clearance:
			if r.approval_required == "Yes" and r.cdd_basis == BASIS_FROM_APPROVAL:
				if r.document_status != "Approved":
					frappe.throw(_("{0}: the CDD starts from document approval. The Sales Order stays Draft until the customer approves the {0} and Sales updates the CDD.").format(r.doc_type), title=_("Document Approval Pending"))
				if not doc.delivery_date or getdate(doc.delivery_date) <= getdate(r.approved_on):
					frappe.throw(_("{0} was approved on {1}. Update the Delivery Date (CDD) to a date after the approval before approving the Sales Order.").format(r.doc_type, r.approved_on), title=_("Update CDD"))
				if r.cdd_at_approval and getdate(doc.delivery_date) == getdate(r.cdd_at_approval):
					frappe.throw(_("{0} was approved on {1}, but the Delivery Date (CDD) is still {2}, the date from before the approval. Update the CDD, then approve the Sales Order.").format(r.doc_type, r.approved_on, r.cdd_at_approval), title=_("Update CDD"))
