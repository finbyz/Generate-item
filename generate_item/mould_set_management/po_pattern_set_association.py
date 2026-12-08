# Copyright (c) 2026, Finbyz and contributors
# For license information, please see license.txt

"""Pattern association for Purchase Order lines (view-only, TASK40942).

For every Purchase Order Item row that has a pattern drawing no:

1. Take the row's  custom_pattern_drawing_no  and  custom_pattern_drawing_rev_no.
2. In the Item master, find the "Patterns and Die" items with the SAME drawing no AND the
   SAME revision (compared after trimming spaces, ignoring case; drawing no alone is not a
   match).
3. Leave out every item that is on the Purchase Order itself (those are the casting
   items). The items that remain are the "different items".
4. For each different item, find its Serial Nos.
5. For each Serial No, find the Pattern Set that contains it (Pattern Set Component.serial_no,
   falling back to Serial No.custom_pattern_set), and report the Pattern Set name,
   completeness status (Complete / Incomplete), Pattern Set status, the serial no and the
   warehouse of the serial no.

Only submitted, enabled Pattern Sets are reported. Nothing is saved.
"""

import json

import frappe
from frappe import _
from frappe.utils import cint, cstr
from frappe.utils.nestedset import get_descendants_of

PATTERN_ITEM_GROUP = "Patterns and Die"
CASTING_ITEM_GROUP = "Castings"  # only Purchase Order rows of this item group (and sub-groups) are shown
MAX_ITEMS = 2000
MAX_UNASSIGNED_SERIALS = 200  # per item; the count is always exact


@frappe.whitelist()
def get_pattern_set_info(items=None, purchase_order=None):
	"""Return, per Purchase Order row, the different items and their pattern sets / serial nos.

	:param items: list (or JSON) of {"row", "idx", "item_code", "pattern_drawing_no",
	        "pattern_drawing_rev_no"}, taken from the Purchase Order Item rows
	:param purchase_order: saved PO name, for document-level permission
	:return: {"purchase_order": name, "rows": [...]}, one entry per Castings item group row that has a
	        pattern drawing no
	"""
	_check_permission(purchase_order)
	out = _get_info(items, purchase_order, MAX_UNASSIGNED_SERIALS)
	out["groups"] = _report_groups(out["rows"])  # flat, grouped rows for the dialog (same as Excel)
	return out


def _get_info(items, purchase_order, unassigned_limit):
	out = {"purchase_order": purchase_order, "rows": []}

	rows = _parse_items(items)
	if not rows:
		return out

	po_items = {r["item_code"] for r in rows}  # excluded: these are the casting items
	casting_codes = _get_casting_item_codes(po_items)  # rows of any other item group are not shown
	keyed_rows = [r for r in rows if r["key"] and r["item_code"] in casting_codes]
	keys = {r["key"] for r in keyed_rows}
	candidates_by_key = _get_matching_items(keys, exclude=po_items)

	item_codes = {i.name for lst in candidates_by_key.values() for i in lst}
	serials_by_item = _get_serials(item_codes)
	sets_by_name = _get_pattern_sets(_set_names_for(serials_by_item))

	item_info_cache = {}
	for r in keyed_rows:
		matched = []
		for item in candidates_by_key.get(r["key"], []):
			if item.name not in item_info_cache:
				item_info_cache[item.name] = _build_item(
					item, serials_by_item.get(item.name, []), sets_by_name, unassigned_limit
				)
			matched.append(item_info_cache[item.name])

		out["rows"].append(
			{
				"row": r["row"],
				"idx": r["idx"],
				"item_code": r["item_code"],
				"item_name": r["item_name"],
				"pattern_drawing_no": r["drawing_no"],
				"pattern_drawing_rev_no": r["rev_no"],
				"items": matched,
			}
		)
	return out


# ---------------------------------------------------------------- report rows (screen + excel)

# Same six columns, same order, on screen and in Excel.
REPORT_COLUMNS = [
	# (label, excel width)
	("Sr. No.", 8),
	("Pattern Item", 26),
	("Pattern Set", 30),
	("Status", 14),
	("Serial No.", 26),
	("Warehouse", 34),
]
STATUS_NOT_MATCHED = "Not Matched"
STATUS_NOT_IN_SET = "Not in a Set"


def _heading(r):
	"""Casting heading text: item code, drawing no and revision (whichever are set)."""
	parts = [r["item_code"]]
	if r["pattern_drawing_no"]:
		parts.append(f"Drg {r['pattern_drawing_no']}")
	if r["pattern_drawing_rev_no"]:
		parts.append(f"Rev {r['pattern_drawing_rev_no']}")
	return " – ".join(parts)


def _report_groups(rows):
	"""One group per casting row: a heading and its detail lines, numbered 1..n within the group.
	Used by the Pattern Association dialog AND the Excel file, so both show the same rows.

	line kind: complete | incomplete | noset (serial / item not in a Pattern Set) | nomatch
	"""
	groups = []
	for r in rows:
		lines = []
		if not r["items"]:
			lines.append({"kind": "nomatch", "status": STATUS_NOT_MATCHED})
		for item in r["items"]:
			base = {"pattern_item": item["item_code"], "pattern_item_name": item["item_name"]}
			n = 0
			for ps in item["sets"]:
				kind = "complete" if ps["completeness_status"] == "Complete" else "incomplete"
				for s in ps["serials"]:
					lines.append(
						dict(
							base,
							kind=kind,
							pattern_set=ps["pattern_set"],
							status=ps["completeness_status"] or ps["status"],
							serial_no=s["serial_no"],
							warehouse=s["warehouse"],
						)
					)
					n += 1
			for s in item["unassigned_serials"]:
				lines.append(dict(base, kind="noset", status=STATUS_NOT_IN_SET, serial_no=s["serial_no"], warehouse=s["warehouse"]))
				n += 1
			if not n:
				lines.append(dict(base, kind="noset", status=STATUS_NOT_IN_SET))
			hidden = item["serials_without_set"] - len(item["unassigned_serials"])
			if hidden > 0:  # screen only: unassigned serials are capped there, never in Excel
				lines.append(dict(base, kind="more", hidden=hidden))

		sr = 0
		for ln in lines:
			if ln["kind"] != "more":
				sr += 1
				ln["sr"] = sr
		groups.append(
			{
				"row": r["row"],
				"idx": r["idx"],
				"item_code": r["item_code"],
				"item_name": r["item_name"],
				"pattern_drawing_no": r["pattern_drawing_no"],
				"pattern_drawing_rev_no": r["pattern_drawing_rev_no"],
				"heading": _heading(r),
				"lines": lines,
			}
		)
	return groups


# ---------------------------------------------------------------- excel export


@frappe.whitelist()
def download_pattern_association_excel(items=None, purchase_order=None):
	"""Pattern association of the Purchase Order as an .xlsx file, laid out like the dialog:
	per casting a merged and centred heading row across the six columns, then its detail rows.
	A Summary sheet carries the same counts as the dialog's summary cards. Every serial no is
	listed (no display cap)."""
	_check_permission(purchase_order)
	data = _get_info(items, purchase_order, None)
	groups = _report_groups(data["rows"])

	from io import BytesIO

	from openpyxl import Workbook
	from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
	from openpyxl.utils import get_column_letter

	thin = Side(style="thin", color="000000")
	border = Border(left=thin, right=thin, top=thin, bottom=thin)
	status_font = {
		"complete": Font(bold=True, color="2F9E44"),  # green
		"incomplete": Font(bold=True, color="E8590C"),  # orange
	}
	n_cols = len(REPORT_COLUMNS)
	header_fill = PatternFill("solid", fgColor="D9D9D9")  # column header row (same as the dialog)
	heading_fill = PatternFill("solid", fgColor="F2F2F2")  # casting heading rows (same as the dialog)

	wb = Workbook()

	# ---- Summary sheet (same counts as the dialog's summary cards)
	ws = wb.active
	ws.title = "Summary"
	po_label = purchase_order or _("New Purchase Order")
	ws["A1"] = _("Pattern Association: {0}").format(po_label)
	ws["A1"].font = Font(bold=True, size=14)

	info = []
	if purchase_order and frappe.db.exists("Purchase Order", purchase_order):
		po = frappe.db.get_value(
			"Purchase Order", purchase_order, ["supplier", "supplier_name", "transaction_date"], as_dict=True
		)
		info += [
			(_("Supplier"), po.supplier_name or po.supplier),
			(_("PO Date"), frappe.utils.formatdate(po.transaction_date)),
		]
	info.append((_("Generated On"), frappe.utils.format_datetime(frappe.utils.now_datetime())))
	info.append((_("Generated By"), frappe.utils.get_fullname(frappe.session.user)))

	totals = _excel_totals(data["rows"])
	info += [
		("", ""),
		(_("Castings"), totals["castings"]),
		(_("Castings Matched"), totals["matched"]),
		(_("Not Matched"), totals["castings"] - totals["matched"]),
		(_("Complete Sets"), totals["complete"]),
		(_("Incomplete Sets"), totals["incomplete"]),
		(_("Not in a Set (serial nos)"), totals["without_set"]),
	]
	for i, (label, value) in enumerate(info, start=3):
		ws.cell(row=i, column=1, value=label).font = Font(bold=True)
		c = ws.cell(row=i, column=2, value=value)
		c.alignment = Alignment(horizontal="left")
	ws.column_dimensions["A"].width = 30
	ws.column_dimensions["B"].width = 40

	# ---- Pattern Association sheet
	ws = wb.create_sheet("Pattern Association")
	for col, (label, width) in enumerate(REPORT_COLUMNS, start=1):
		c = ws.cell(row=1, column=col, value=_(label))
		c.font, c.border, c.fill = Font(bold=True), border, header_fill
		c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
		ws.column_dimensions[get_column_letter(col)].width = width
	ws.row_dimensions[1].height = 22
	ws.freeze_panes = "A2"

	r = 2
	for g in groups:
		# casting heading: real merged cell across all six columns, centred both ways
		ws.cell(row=r, column=1, value=g["heading"]).font = Font(bold=True)
		for col in range(1, n_cols + 1):
			ws.cell(row=r, column=col).border = border
			ws.cell(row=r, column=col).fill = heading_fill
		ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=n_cols)
		ws.cell(row=r, column=1).alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
		ws.row_dimensions[r].height = 22
		r += 1

		for ln in g["lines"]:
			if ln["kind"] == "more":
				continue  # cannot happen here (no cap), kept for safety
			values = [
				ln.get("sr"),
				ln.get("pattern_item") or "",
				ln.get("pattern_set") or "",
				ln.get("status") or "",
				ln.get("serial_no") or "",
				ln.get("warehouse") or "",
			]
			for col, value in enumerate(values, start=1):
				c = ws.cell(row=r, column=col, value=value)
				c.border = border
				c.alignment = Alignment(
					horizontal="center" if col in (1, 4) else "left", vertical="center", wrap_text=True
				)
			if ln["kind"] in status_font:
				ws.cell(row=r, column=4).font = status_font[ln["kind"]]
			r += 1

	ws.print_title_rows = "1:1"
	ws.page_setup.orientation = "landscape"
	ws.page_setup.fitToWidth = 1
	ws.page_setup.fitToHeight = 0
	ws.sheet_properties.pageSetUpPr.fitToPage = True
	wb.active = 1  # open on the Pattern Association sheet

	buf = BytesIO()
	wb.save(buf)
	safe = "".join(ch if ch.isalnum() or ch in "-_" else "-" for ch in po_label)
	frappe.response["filename"] = f"Pattern-Association-{safe}.xlsx"
	frappe.response["filecontent"] = buf.getvalue()
	frappe.response["type"] = "binary"


def _excel_totals(rows):
	t = {"castings": len(rows), "matched": 0, "items": 0, "complete": 0, "incomplete": 0, "without_set": 0}
	for r in rows:
		if r["items"]:
			t["matched"] += 1
		for item in r["items"]:
			t["items"] += 1
			t["without_set"] += item["serials_without_set"]
			for ps in item["sets"]:
				if ps["completeness_status"] == "Complete":
					t["complete"] += 1
				else:
					t["incomplete"] += 1
	return t


# ---------------------------------------------------------------------- queries


def _norm(value):
	value = cstr(value).strip()
	return value.upper() if value else None


def _pattern_groups():
	return [PATTERN_ITEM_GROUP] + (get_descendants_of("Item Group", PATTERN_ITEM_GROUP) or [])


def _get_casting_item_codes(item_codes):
	"""The given items that belong to the Castings item group (or a sub-group of it)."""
	if not item_codes:
		return set()
	groups = [CASTING_ITEM_GROUP] + (get_descendants_of("Item Group", CASTING_ITEM_GROUP) or [])
	return set(
		frappe.get_all("Item", filters={"name": ["in", list(item_codes)], "item_group": ["in", groups]}, pluck="name")
	)


def _get_matching_items(keys, exclude):
	"""(drawing_no, rev_no) -> [enabled Patterns and Die items with the same pair, not on the PO]."""
	if not keys:
		return {}

	candidates = frappe.db.sql(
		"""
		select name, item_name, item_group, custom_pattern_drawing_no, custom_pattern_drawing_rev_no
		from `tabItem`
		where disabled = 0
			and item_group in %(groups)s
			and upper(trim(custom_pattern_drawing_no)) in %(drawing_nos)s
		order by name
		""",
		{"drawing_nos": tuple({k[0] for k in keys}), "groups": tuple(_pattern_groups())},
		as_dict=True,
	)

	out = {}
	for item in candidates:
		if item.name in exclude:
			continue
		key = (_norm(item.custom_pattern_drawing_no), _norm(item.custom_pattern_drawing_rev_no))
		if key in keys:  # drawing no AND revision must both match
			out.setdefault(key, []).append(item)
	return out


def _get_serials(item_codes):
	"""Item -> [{serial_no, warehouse, custom_pattern_set, serial_status, pattern_set}], pattern_set from
	Pattern Set Component.serial_no first, then Serial No.custom_pattern_set."""
	if not item_codes:
		return {}

	serials = frappe.db.sql(
		"""
		select name as serial_no, item_code, warehouse, status as serial_status, custom_pattern_set
		from `tabSerial No`
		where item_code in %(items)s
		order by item_code, name
		""",
		{"items": tuple(item_codes)},
		as_dict=True,
	)
	if not serials:
		return {}

	component_sets = {}
	for row in frappe.db.sql(
		"""
		select psc.serial_no, psc.parent, psc.warehouse
		from `tabPattern Set Component` psc
		inner join `tabPattern Set` ps on ps.name = psc.parent
		where psc.parenttype = 'Pattern Set'
			and psc.parentfield = 'items'
			and psc.serial_no in %(serials)s
			and ps.docstatus = 1
		order by ps.modified
		""",
		{"serials": tuple(s.serial_no for s in serials)},
		as_dict=True,
	):
		component_sets[row.serial_no] = row  # the latest submitted set wins

	out = {}
	for s in serials:
		comp = component_sets.get(s.serial_no)
		s.pattern_set = (comp.parent if comp else None) or s.custom_pattern_set or None
		s.component_warehouse = comp.warehouse if comp else None
		out.setdefault(s.item_code, []).append(s)
	return out


def _set_names_for(serials_by_item):
	return {s.pattern_set for lst in serials_by_item.values() for s in lst if s.pattern_set}


def _get_pattern_sets(names):
	"""Pattern Set name -> details, for submitted and enabled sets only."""
	if not names:
		return {}

	out = {}
	for ps in frappe.db.sql(
		"""
		select name, pattern_set_name, status, completeness_status, current_warehouse
		from `tabPattern Set`
		where name in %(names)s
			and docstatus = 1
			and ifnull(disabled, 0) = 0
			and ifnull(disable, 0) = 0
			and ifnull(status, '') not in ('Disabled', 'Cancelled')
		""",
		{"names": tuple(names)},
		as_dict=True,
	):
		out[ps.name] = ps
	return out


def _build_item(item, serials, sets_by_name, unassigned_limit=MAX_UNASSIGNED_SERIALS):
	"""One different item with its pattern sets, each listing the serial nos of that item.
	unassigned_limit=None lists every serial no that is not in a Pattern Set (Excel export)."""
	sets = {}
	without_set = 0
	unassigned = []
	for s in serials:
		ps = sets_by_name.get(s.pattern_set)
		if not ps:
			without_set += 1
			if unassigned_limit is None or len(unassigned) < unassigned_limit:
				unassigned.append({"serial_no": s.serial_no, "warehouse": s.warehouse or s.component_warehouse})
			continue
		entry = sets.setdefault(
			ps.name,
			{
				"pattern_set": ps.name,
				"pattern_set_name": ps.pattern_set_name,
				"completeness_status": ps.completeness_status,
				"status": ps.status,
				"serials": [],
			},
		)
		entry["serials"].append(
			{
				"serial_no": s.serial_no,
				"warehouse": s.warehouse or s.component_warehouse or ps.current_warehouse,
			}
		)

	return {
		"item_code": item.name,
		"item_name": item.item_name,
		"serial_count": len(serials),
		"serials_without_set": without_set,
		"unassigned_serials": unassigned,  # serial nos not in any Pattern Set (capped for display)
		"sets": sorted(sets.values(), key=lambda e: e["pattern_set"]),
	}


# ---------------------------------------------------------------- validation


def _check_permission(purchase_order=None):
	for doctype in ("Purchase Order", "Item", "Serial No", "Pattern Set"):
		if not frappe.has_permission(doctype, "read"):
			frappe.throw(_("Not permitted to read {0}.").format(_(doctype)), frappe.PermissionError)

	if purchase_order and frappe.db.exists("Purchase Order", purchase_order):
		frappe.has_permission("Purchase Order", "read", doc=purchase_order, throw=True)


def _parse_items(items):
	if isinstance(items, str):
		items = json.loads(items or "[]")
	if not items:
		return []
	if not isinstance(items, list):
		frappe.throw(_("Items must be a list."))
	if len(items) > MAX_ITEMS:
		frappe.throw(_("Too many items. Maximum allowed is {0}.").format(MAX_ITEMS))

	rows = []
	for item in items:
		if not (isinstance(item, dict) and cstr(item.get("item_code")).strip()):
			continue
		drawing_no = cstr(item.get("pattern_drawing_no")).strip()
		rev_no = cstr(item.get("pattern_drawing_rev_no")).strip()
		rows.append(
			{
				"row": cstr(item.get("row")),
				"idx": cint(item.get("idx")),
				"item_code": cstr(item["item_code"]),
				"item_name": cstr(item.get("item_name")),
				"drawing_no": drawing_no,
				"rev_no": rev_no,
				"key": (_norm(drawing_no), _norm(rev_no)) if drawing_no else None,
			}
		)
	return rows
