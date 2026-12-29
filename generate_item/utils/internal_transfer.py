# Copyright (c) 2026, Finbyz and contributors
# For license information, please see license.txt

"""Internal transfer between branches: Delivery Note > Good In Transit > Purchase Receipt (TASK43285)."""

import frappe
from frappe import _
from frappe.utils import cint, get_link_to_form

from generate_item.utils.sales_invoice import BRANCH_COMPANY_ADDRESS

TRANSIT_WAREHOUSE_FIELD = "custom_transit_warehouse"
AUTO_RECEIPT_FIELD = "custom_auto_create_internal_purchase_receipt"

# Same series as set_pr_naming_series in public/js/purchase_receipt.js
BRANCH_RECEIPT_SERIES = {
	"Sanand": "OPRS.fiscal.####",
	"Rabale": "OPRR.fiscal.####",
	"Nandikoor": "OPRN.fiscal.####",
}


@frappe.whitelist()
def get_transit_warehouse():
	"""For the Delivery Note form: most of its users cannot read Stock Settings."""
	return frappe.db.get_single_value("Stock Settings", TRANSIT_WAREHOUSE_FIELD)


def is_outgoing_internal_transfer(doc):
	# A return goes back through the warehouse of the original Delivery Note, ERPNext handles that
	return doc.is_internal_transfer() and not cint(doc.is_return)


def set_target_warehouse(doc, method=None):
	"""Delivery Note, before_validate. Runs before ERPNext checks the Target Warehouse of the rows."""
	if not is_outgoing_internal_transfer(doc):
		return

	transit_warehouse = get_transit_warehouse()
	if doc.docstatus == 1:
		validate_target_warehouse(doc, transit_warehouse)
		return

	if not doc.set_target_warehouse and not any(row.target_warehouse for row in doc.items):
		doc.set_target_warehouse = transit_warehouse

	for row in doc.items:
		if not row.target_warehouse:
			row.target_warehouse = doc.set_target_warehouse or transit_warehouse


def validate_target_warehouse(doc, transit_warehouse):
	if not transit_warehouse:
		frappe.throw(
			_("Transit Warehouse is not set in {0}. Set it before submitting an internal Delivery Note.").format(
				get_link_to_form("Stock Settings", "Stock Settings", _("Stock Settings"))
			),
			title=_("Transit Warehouse Missing"),
		)

	empty_rows = [str(row.idx) for row in doc.items if not row.target_warehouse]
	if empty_rows:
		frappe.throw(
			_("Target Warehouse is empty in row {0}. It is needed on an internal Delivery Note.").format(
				", ".join(empty_rows)
			),
			title=_("Target Warehouse Missing"),
		)


def create_internal_purchase_receipt(doc, method=None):
	"""Delivery Note, on_submit. Same method as the Create > Internal Purchase Receipt button."""
	if (
		not cint(doc.get(AUTO_RECEIPT_FIELD))
		or not is_outgoing_internal_transfer(doc)
		or doc.inter_company_reference
	):
		return

	try:
		receipt, branch = make_draft_receipt(doc)
	except frappe.ValidationError as e:
		frappe.clear_last_message()
		frappe.throw(
			_(
				"The Internal Purchase Receipt cannot be created: {0}<br><br>Correct this, or untick {1} to submit without it."
			).format(e, frappe.bold(_("Auto Create Internal Purchase Receipt"))),
			title=_("Internal Purchase Receipt Not Created"),
		)

	frappe.msgprint(
		_("Draft Purchase Receipt {0} created for {1}.").format(
			get_link_to_form("Purchase Receipt", receipt.name), frappe.bold(branch)
		),
		alert=True,
		indicator="green",
	)


def make_draft_receipt(doc):
	from erpnext.accounts.doctype.payment_request.payment_request import run_as_administrator
	from erpnext.stock.doctype.delivery_note.delivery_note import make_inter_company_purchase_receipt

	branch = get_receiving_branch(doc)
	sender = frappe.session.user

	# Mostly sales users submit Delivery Notes. They cannot create receipts or read the purchase tax
	# templates, and have no access to the receiving branch. Only this draft is made with full access.
	with run_as_administrator():
		receipt = make_inter_company_purchase_receipt(doc.name)
		set_receiving_branch(receipt, branch)
		set_gst_details(receipt, supplier_gstin=doc.company_gstin)
		receipt.insert()
		receipt.db_set({"owner": sender, "modified_by": sender}, update_modified=False)

	return receipt, branch


def get_receiving_branch(doc):
	"""The branch whose company address has the GSTIN the Delivery Note is billed to."""
	gstin = doc.get("billing_address_gstin") or frappe.db.get_value("Customer", doc.customer, "gstin")
	if gstin:
		for branch, address in BRANCH_COMPANY_ADDRESS.items():
			if frappe.db.get_value("Address", address, "gstin") == gstin:
				return branch

	frappe.throw(
		_("No branch has the customer GSTIN {0}, so the receiving branch is not known.").format(
			frappe.bold(gstin or _("(empty)"))
		)
	)


def set_receiving_branch(receipt, branch):
	"""The mapped receipt has the branch of the sender and no Accepted Warehouse, and cannot be saved like that."""
	from erpnext.accounts.doctype.sales_invoice.sales_invoice import update_address

	warehouse = frappe.db.get_value(
		"Warehouse", {"branch": branch, "store_warehouse": 1, "disabled": 0, "is_group": 0}
	)
	if not warehouse:
		frappe.throw(_("No store warehouse found for branch {0}.").format(frappe.bold(branch)))

	receipt.branch = branch
	receipt.naming_series = BRANCH_RECEIPT_SERIES[branch]
	receipt.set_warehouse = warehouse
	for row in receipt.items:
		row.branch = branch
		row.warehouse = warehouse

	address = BRANCH_COMPANY_ADDRESS[branch]
	update_address(receipt, "billing_address", "billing_address_display", address)
	update_address(receipt, "shipping_address", "shipping_address_display", address)


def set_gst_details(receipt, supplier_gstin):
	"""The mapped supplier address, place of supply and taxes are of default addresses, not of the two branches."""
	from erpnext.accounts.doctype.sales_invoice.sales_invoice import update_address
	from india_compliance.gst_india.overrides.transaction import get_gst_details

	supplier_address = frappe.get_all(
		"Address",
		filters=[
			["Dynamic Link", "link_doctype", "=", "Supplier"],
			["Dynamic Link", "link_name", "=", receipt.supplier],
			["gstin", "=", supplier_gstin],
			["disabled", "=", 0],
		],
		pluck="name",
		limit=1,
	)
	if supplier_address:
		update_address(receipt, "supplier_address", "address_display", supplier_address[0])

	receipt.update(
		get_gst_details(receipt.as_dict(), receipt.doctype, receipt.company, update_place_of_supply=True)
	)
	# The tax templates have charge rows with a placeholder amount of 1, users set them to 0 or the real charge
	for tax in receipt.taxes:
		if tax.charge_type == "Actual":
			tax.tax_amount = 0
	receipt.calculate_taxes_and_totals()
