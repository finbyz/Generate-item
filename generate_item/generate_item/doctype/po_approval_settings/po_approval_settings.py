# Copyright (c) 2026, Finbyz and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt


class POApprovalSettings(Document):
	def validate(self):
		rows = [r for r in self.limits if r.enabled]

		for r in rows:
			if flt(r.from_amount) > flt(r.to_amount):
				frappe.throw(_("Row {0}: From Amount cannot be more than To Amount.").format(r.idx))

		# Group the rows by item group, then look for overlaps (blocked) and gaps (warning).
		by_group = {}
		for r in rows:
			by_group.setdefault(r.item_group or "", []).append(r)

		gaps = []
		for group, items in by_group.items():
			items.sort(key=lambda r: flt(r.from_amount))
			for prev, nxt in zip(items, items[1:]):
				if flt(nxt.from_amount) <= flt(prev.to_amount):
					frappe.throw(
						_("Rows {0} and {1} overlap for item group {2}. Change the amounts so each amount has one row.").format(
							prev.idx, nxt.idx, group or _("All")
						),
						title=_("Overlapping Rows"),
					)
				if flt(nxt.from_amount) - flt(prev.to_amount) > 0.01:
					gaps.append(
						_("{0}: nothing between {1} and {2}").format(group or _("All"), prev.to_amount, nxt.from_amount)
					)

		if gaps:
			frappe.msgprint(
				_("These amounts have no row, so a PO in this range cannot proceed (an All row is used if it covers it):")
				+ "<br>"
				+ "<br>".join(gaps),
				title=_("Gaps in Limits"),
				indicator="orange",
			)

	def on_update(self):
		# The workflow follows the rows, and open POs follow the new limits.
		from generate_item.utils.po_approval import sync_workflow

		missing = sync_workflow()
		if missing:
			frappe.msgprint(
				_("These roles need a Purchase Order permission, add it in Role Permissions Manager. Nothing was changed for you:")
				+ "<br>"
				+ "<br>".join(f"{role}: {', '.join(rights)}" for role, rights in missing.items()),
				title=_("Permissions Missing"),
				indicator="orange",
			)
		frappe.enqueue("generate_item.utils.po_approval.refresh_pending_pos", enqueue_after_commit=True)
