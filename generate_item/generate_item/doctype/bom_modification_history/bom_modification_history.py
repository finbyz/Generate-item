# Copyright (c) 2026, Finbyz and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document

# Fields that define a cycle's TAT. Once a cycle is Completed these are frozen (BRD FR-12).
PROTECTED_FIELDS = (
	"batch",
	"cycle_number",
	"order_modification_request",
	"modification_receipt",
	"bom",
	"bom_modification_request",
	"bom_modification_date",
	"bom_reapproval_date",
	"modification_tat_seconds",
	"modification_tat",
	"status",
)


class BOMModificationHistory(Document):
	def validate(self):
		before = self.get_doc_before_save()
		if not before or before.status != "Completed":
			return

		changed = [f for f in PROTECTED_FIELDS if before.get(f) != self.get(f)]
		if changed:
			frappe.throw(
				_("Modification cycle {0} is completed and cannot be changed ({1}).").format(
					self.name, ", ".join(changed)
				)
			)

	def on_trash(self):
		if self.status == "Completed" and not frappe.flags.in_test:
			frappe.throw(_("Completed modification cycles cannot be deleted."))
