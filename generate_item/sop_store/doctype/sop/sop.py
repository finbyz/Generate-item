# Copyright (c) 2026, Finbyz and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import getdate, today


class SOP(Document):
	"""What employees see. The source file stays in SOP File, which they cannot read."""

	def validate(self):
		self.set_revision()

	def set_revision(self):
		"""A new SOP File is a new revision. The earlier files stay in the history."""
		old = self.get_doc_before_save()
		if old and old.sop_file == self.sop_file:
			return

		if old:
			if not (self.revision_reason or "").strip():
				frappe.throw(_("Enter the Reason for Revision before changing the SOP File."))
			if not self.revisions:
				self.add_revision(old.sop_file, _("First issue"), getdate(old.creation), old.owner)
			self.revision_no = old.revision_no + 1
		else:
			self.revision_no = 0
			self.revisions = []

		self.revised_on = today()
		self.add_revision(
			self.sop_file, self.revision_reason or _("First issue"), self.revised_on, frappe.session.user
		)
		self.revision_reason = None

	def add_revision(self, sop_file, reason, revised_on, revised_by):
		self.append(
			"revisions",
			{
				"revision_no": self.revision_no,
				# The title as text, not a link, so an old file can be deleted
				"sop_file": frappe.db.get_value("SOP File", sop_file, "sop_title"),
				"reason": reason,
				"revised_on": revised_on,
				"revised_by": revised_by,
			},
		)

	def before_print(self, settings=None):
		# Permissions are not enough: Frappe lets readers print, and Administrator skips them
		frappe.throw(_("SOPs cannot be printed."), frappe.PermissionError)
