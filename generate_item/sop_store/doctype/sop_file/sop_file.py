# Copyright (c) 2026, Finbyz and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document

from generate_item.sop_store.pdf import get_page_sizes


class SOPFile(Document):
	"""The uploaded SOP. Only System Managers can read it, which also protects the attached File."""

	def validate(self):
		file = frappe.get_doc("File", {"file_url": self.file})

		# A private file is readable by anyone who can read any document it is attached to.
		if frappe.db.exists(
			"File",
			[
				["file_url", "=", self.file],
				["attached_to_doctype", "is", "set"],
				["attached_to_doctype", "!=", "SOP File"],
			],
		):
			frappe.throw(_("This file is already attached to another document. Please upload a separate PDF."))

		if not file.is_private:
			file.is_private = 1
			file.save()
			self.file = file.file_url

		validate_pdf(file.get_full_path())
		self.keep_revisions()

	def keep_revisions(self):
		old = self.get_doc_before_save()
		if old and old.file != self.file and frappe.db.exists("SOP", {"sop_file": self.name}):
			frappe.throw(
				_("This file is in use. To revise, create a new SOP File and select it on the SOP.")
			)

	def on_trash(self):
		"""Old revision files can be deleted. The history keeps their titles as text."""
		if sop := frappe.db.get_value("SOP", {"sop_file": self.name}):
			frappe.throw(_("This file is the current one of {0}. Revise the SOP before deleting it.").format(sop))

	def before_print(self, settings=None):
		# The print view would show the path of the private file
		frappe.throw(_("SOP Files cannot be printed."), frappe.PermissionError)


def validate_pdf(source: str | bytes) -> None:
	"""`source` is the path or the content of the file."""
	try:
		get_page_sizes(source)
	except Exception:
		frappe.throw(_("Please upload a valid PDF without a password. Word files must be saved as PDF first."))
