# Copyright (c) 2026, Finbyz and contributors
# For license information, please see license.txt

"""Purchase Order side of Pattern Set Transfer (PT requirements, 08-Dec-2026):

- Pattern Availability for a Purchase Order (dialog + Excel): castings, their pattern sets, where each
  set is, whether it is at the PO supplier, and the Pattern Set Transfer made for the PO
- supplier warehouses (Warehouse > Supplier) for the transfer form
- Purchase Order on_submit: a draft Pattern Set Transfer for every casting whose pattern set is not
  at the PO supplier (the "transfer pending" reminder)
The Pattern Set Transfer DocType holds the Purchase Order link and its checks.
"""

import frappe
from frappe import _
from frappe.utils import cint, get_link_to_form, now_datetime


def _links(doctype, names):
	return ", ".join(get_link_to_form(doctype, n) for n in names)


# -------------------------------------------------- supplier warehouses (form)


@frappe.whitelist()
def get_supplier_warehouses(supplier):
	"""Active, non-group warehouses linked to the supplier (Warehouse > Supplier)."""
	if not supplier:
		return []
	return frappe.get_all(
		"Warehouse",
		filters={"custom_supplier": supplier, "is_group": 0, "disabled": 0},
		pluck="name",
		order_by="name",
	)


# ------------------------------------------- Pattern Availability (PO dialog)


def _po_items(purchase_order):
	return [
		{
			"row": d.name,
			"idx": d.idx,
			"item_code": d.item_code,
			"item_name": d.item_name,
			"pattern_drawing_no": d.custom_pattern_drawing_no or "",
			"pattern_drawing_rev_no": d.custom_pattern_drawing_rev_no or "",
		}
		for d in frappe.get_all(
			"Purchase Order Item",
			filters={"parent": purchase_order, "parenttype": "Purchase Order"},
			fields=["name", "idx", "item_code", "item_name", "custom_pattern_drawing_no", "custom_pattern_drawing_rev_no"],
			order_by="idx",
		)
	]


def _set_locations(set_names):
	if not set_names:
		return {}
	return {
		r.name: r
		for r in frappe.get_all(
			"Pattern Set",
			filters={"name": ["in", list(set_names)]},
			fields=["name", "current_warehouse", "current_supplier"],
		)
	}


def _transfers_for(purchase_orders):
	"""(purchase_order, pattern_set) -> {"name", "docstatus"} of the latest draft / submitted transfer."""
	if not purchase_orders:
		return {}
	out = {}
	for m in frappe.get_all(
		"Pattern Set Transfer",
		filters={"purchase_order": ["in", list(purchase_orders)], "docstatus": ["<", 2]},
		fields=["name", "docstatus", "purchase_order", "pattern_set"],
		order_by="creation asc",
	):
		out[(m.purchase_order, m.pattern_set)] = {"name": m.name, "docstatus": m.docstatus}
	return out


def get_po_availability(purchase_order, unassigned_limit):
	"""Casting rows of the PO with their pattern set rows (same grouping as the PO Pattern Association
	view), plus for each Pattern Set: its current location, whether it is at the PO supplier, and the
	Pattern Set Transfer made for this PO."""
	from generate_item.mould_set_management.po_pattern_set_association import _get_info, _report_groups

	po = frappe.db.get_value(
		"Purchase Order", purchase_order, ["name", "supplier", "supplier_name", "transaction_date"], as_dict=True
	)
	if not po:
		frappe.throw(_("Purchase Order {0} does not exist.").format(purchase_order))

	info = _get_info(_po_items(purchase_order), purchase_order, unassigned_limit)
	groups = _report_groups(info["rows"])
	sets = {ln.get("pattern_set") for g in groups for ln in g["lines"] if ln.get("pattern_set")}
	locations = _set_locations(sets)
	transfers = _transfers_for([purchase_order])

	totals = {"castings": len(groups), "covered": 0, "pending": 0, "no_pattern": 0}
	for g in groups:
		covered = False
		has_set = False
		for ln in g["lines"]:
			ps = ln.get("pattern_set")
			if not ps:
				continue
			has_set = True
			loc = locations.get(ps) or {}
			ln["set_warehouse"] = loc.get("current_warehouse") or ""
			ln["at_supplier"] = 1 if loc.get("current_supplier") and loc.get("current_supplier") == po.supplier else 0
			mv = transfers.get((purchase_order, ps))
			ln["transfer"] = mv["name"] if mv else ""
			ln["transfer_status"] = ("Submitted" if mv["docstatus"] == 1 else "Draft") if mv else ""
			if ln["at_supplier"] or (mv and mv["docstatus"] == 1):
				covered = True
		g["covered"] = 1 if covered else 0
		if covered:
			totals["covered"] += 1
		elif has_set:
			totals["pending"] += 1
		else:
			totals["no_pattern"] += 1

	return {"purchase_order": po, "groups": groups, "totals": totals}


@frappe.whitelist()
def get_po_pattern_availability(purchase_order):
	from generate_item.mould_set_management.po_pattern_set_association import (
		MAX_UNASSIGNED_SERIALS,
		_check_permission,
	)

	_check_permission(purchase_order)
	frappe.has_permission("Pattern Set Transfer", "read", throw=True)
	return get_po_availability(purchase_order, MAX_UNASSIGNED_SERIALS)


def create_pending_transfers_for_po(doc, method=None):
	"""Purchase Order on_submit (PT meeting 08-Dec-2026): for every casting whose pattern set is not at the
	PO supplier, create a draft Pattern Set Transfer linked to the PO, as the "transfer pending"
	reminder. The person who moves patterns checks it, corrects it and submits it. Whole sets only.
	Never stops the Purchase Order: any error is logged and the PO is submitted as usual."""
	frappe.db.savepoint("pst_auto_draft")
	try:
		created = _create_pending_transfers(doc)
	except Exception:
		frappe.db.rollback(save_point="pst_auto_draft")
		frappe.log_error(title=f"Pattern Set Transfer drafts for {doc.name}", message=frappe.get_traceback())
		frappe.msgprint(
			_("Pattern Set Transfer drafts could not be created for this Purchase Order. Please create them manually. The error is in the Error Log."),
			indicator="orange",
			alert=True,
		)
		return
	if created:
		frappe.msgprint(
			_("Pattern not at supplier {0}. Draft Pattern Set Transfer(s) created: {1}").format(
				frappe.bold(doc.supplier), _links("Pattern Set Transfer", created)
			),
			title=_("Pattern Set Transfer Pending"),
			indicator="orange",
		)


def _create_pending_transfers(po):
	from generate_item.mould_set_management.po_pattern_set_association import MAX_UNASSIGNED_SERIALS

	data = get_po_availability(po.name, MAX_UNASSIGNED_SERIALS)
	supplier_whs = get_supplier_warehouses(po.supplier)
	to_warehouse = supplier_whs[0] if supplier_whs else None  # any one; the user can change it
	locations = _set_locations({ln["pattern_set"] for g in data["groups"] for ln in g["lines"] if ln.get("pattern_set")})
	done, created = set(), []

	for g in data["groups"]:
		sets = [ln for ln in g["lines"] if ln.get("pattern_set")]
		# nothing to do: no pattern set, a set is already at the supplier, or a transfer (draft or
		# submitted) already exists for this PO and one of the casting's sets
		if not sets or g["covered"] or any(ln.get("transfer") for ln in sets):
			continue
		if any(ln["pattern_set"] in done for ln in sets):
			continue  # another casting of this PO uses the same set
		ps = _pick_set(sets, locations)
		if not ps:
			continue
		created.append(_make_draft(po, ps, to_warehouse))
		done.add(ps)
	return created


def _pick_set(lines, locations):
	"""Only sets Pattern Set Transfer can move (submitted, enabled, Complete). Prefer Engineering Approved,
	then a set kept in a company warehouse, then any."""
	usable = []
	for ln in lines:
		ps = frappe.db.get_value(
			"Pattern Set",
			ln["pattern_set"],
			["name", "docstatus", "disable", "disabled", "status", "completeness_status", "engineering_status"],
			as_dict=True,
		)
		if ps and ps.docstatus == 1 and not cint(ps.disable) and not cint(ps.disabled) and ps.status == "Complete" and ps.completeness_status == "Complete":
			usable.append(ps)
	if not usable:
		return None

	def rank(ps):
		loc = locations.get(ps.name) or {}
		return (ps.engineering_status != "Approved", bool(loc.get("current_supplier")), not loc.get("current_warehouse"), ps.name)

	return sorted(usable, key=rank)[0].name


def _make_draft(po, pattern_set, to_warehouse):
	"""A reminder draft: saved as it is, even if the target warehouse is missing or the set is not yet
	Engineering Approved. All Pattern Set Transfer checks run when the user saves or submits it."""
	from frappe.contacts.doctype.address.address import get_address_display, get_default_address

	from generate_item.mould_set_management.doctype.pattern_set_transfer.pattern_set_transfer import (
		get_pattern_set_transfer_data,
	)

	data = get_pattern_set_transfer_data(pattern_set)
	now = now_datetime()
	pst = frappe.new_doc("Pattern Set Transfer")
	pst.update(
		{
			"company": po.company,
			"posting_date": now.strftime("%Y-%m-%d"),
			"pattern_set": pattern_set,
			"purpose": "Transfer",
			"purchase_order": po.name,
			"source_warehouse": data.get("source_warehouse"),
			"source_supplier": data.get("source_supplier") or "",
			"target_warehouse": to_warehouse,
			"target_supplier": po.supplier,
			"set_status": data.get("set_status"),
			"completeness_status": data.get("completeness_status"),
			"engineering_status": data.get("engineering_status"),
		}
	)
	address = get_default_address("Supplier", po.supplier)
	if address:
		pst.address = address
		pst.address_display = get_address_display(address)
	for r in data.get("items") or []:
		pst.append("items", r)
	pst.total_moving = len(pst.items)
	pst.total_qty = len(pst.items)
	pst.flags.ignore_validate = True
	pst.flags.ignore_mandatory = True
	pst.flags.ignore_permissions = True
	pst.insert()
	return pst.name


AVAILABILITY_COLUMNS = [
	# (label, excel width)
	("Sr. No.", 8),
	("Pattern Item", 24),
	("Pattern Set", 28),
	("Status", 13),
	("Serial No.", 24),
	("Warehouse", 30),
	("At Supplier", 12),
	("Pattern Set Transfer", 26),
]


@frappe.whitelist()
def download_po_pattern_availability_excel(purchase_order):
	"""Same rows as the Pattern Availability dialog: a merged, centred casting heading per casting,
	then one row per pattern set record. Every serial no is listed."""
	from io import BytesIO

	from openpyxl import Workbook
	from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
	from openpyxl.utils import get_column_letter

	from generate_item.mould_set_management.po_pattern_set_association import _check_permission

	_check_permission(purchase_order)
	frappe.has_permission("Pattern Set Transfer", "read", throw=True)
	data = get_po_availability(purchase_order, None)
	po = data["purchase_order"]

	thin = Side(style="thin", color="000000")
	border = Border(left=thin, right=thin, top=thin, bottom=thin)
	header_fill = PatternFill("solid", fgColor="D9D9D9")
	heading_fill = PatternFill("solid", fgColor="F2F2F2")
	green = Font(bold=True, color="2F9E44")
	orange = Font(bold=True, color="E8590C")
	red = Font(bold=True, color="E03131")
	n_cols = len(AVAILABILITY_COLUMNS)

	wb = Workbook()
	ws = wb.active
	ws.title = "Pattern Availability"

	ws.cell(row=1, column=1, value=_("Pattern Availability: {0}").format(po.name)).font = Font(bold=True, size=13)
	ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=n_cols)
	t = data["totals"]
	ws.cell(
		row=2,
		column=1,
		value=_("Supplier: {0}   |   Castings: {1}   |   Pattern at supplier or moved: {2}   |   Pending: {3}   |   No pattern: {4}").format(
			po.supplier_name or po.supplier, t["castings"], t["covered"], t["pending"], t["no_pattern"]
		),
	)
	ws.merge_cells(start_row=2, start_column=1, end_row=2, end_column=n_cols)

	hdr = 4
	for col, (label, width) in enumerate(AVAILABILITY_COLUMNS, start=1):
		c = ws.cell(row=hdr, column=col, value=_(label))
		c.font, c.border, c.fill = Font(bold=True), border, header_fill
		c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
		ws.column_dimensions[get_column_letter(col)].width = width
	ws.freeze_panes = ws.cell(row=hdr + 1, column=1)

	r = hdr + 1
	for g in data["groups"]:
		ws.cell(row=r, column=1, value=g["heading"]).font = Font(bold=True)
		for col in range(1, n_cols + 1):
			ws.cell(row=r, column=col).border = border
			ws.cell(row=r, column=col).fill = heading_fill
		ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=n_cols)
		ws.cell(row=r, column=1).alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
		r += 1
		for ln in g["lines"]:
			if ln["kind"] == "more":
				continue
			at = ln.get("at_supplier")
			values = [
				ln.get("sr"),
				ln.get("pattern_item") or "",
				ln.get("pattern_set") or "",
				ln.get("status") or "",
				ln.get("serial_no") or "",
				ln.get("warehouse") or "",
				(_("Yes") if at else _("No")) if ln.get("pattern_set") else "",
				" ".join(filter(None, [ln.get("transfer"), f"({ln['transfer_status']})" if ln.get("transfer_status") else ""])),
			]
			for col, value in enumerate(values, start=1):
				c = ws.cell(row=r, column=col, value=value)
				c.border = border
				c.alignment = Alignment(
					horizontal="center" if col in (1, 4, 7) else "left", vertical="center", wrap_text=True
				)
			if ln["kind"] == "complete":
				ws.cell(row=r, column=4).font = green
			elif ln["kind"] == "incomplete":
				ws.cell(row=r, column=4).font = orange
			if ln.get("pattern_set"):
				ws.cell(row=r, column=7).font = green if at else red
			r += 1

	ws.print_title_rows = f"{hdr}:{hdr}"
	ws.page_setup.orientation = "landscape"
	ws.page_setup.fitToWidth = 1
	ws.page_setup.fitToHeight = 0
	ws.sheet_properties.pageSetUpPr.fitToPage = True

	buf = BytesIO()
	wb.save(buf)
	safe = "".join(ch if ch.isalnum() or ch in "-_" else "-" for ch in po.name)
	frappe.response["filename"] = f"Pattern-Availability-{safe}.xlsx"
	frappe.response["filecontent"] = buf.getvalue()
	frappe.response["type"] = "binary"


