# Copyright (c) 2026, Finbyz and contributors
# For license information, please see license.txt

import frappe
from frappe import _

from generate_item.sop_store.doctype.sop_file.sop_file import validate_pdf
from generate_item.sop_store.file_permission import has_permission


class SOPFileDownload:
	"""Mixed into File, for uploads and downloads of SOP PDFs."""

	def before_insert(self):
		# Checked on upload, before the form is saved: a refused file must not stay on the server, and a
		# public one could be opened by anyone with the link until then.
		if self.attached_to_doctype == "SOP File" and self.get("content"):
			self.is_private = 1
			validate_pdf(self.content)
		super().before_insert()

	def on_trash(self):
		# "Clear" on the attachment deletes the file at once, even if the form is never saved
		if self.attached_to_doctype == "SOP File" and frappe.db.exists(
			"SOP", {"sop_file": self.attached_to_name}
		):
			if frappe.db.get_value("SOP File", self.attached_to_name, "file") == self.file_url:
				frappe.throw(_("This file is in use by an SOP and cannot be removed."))
		super().on_trash()

	# Permission hooks are skipped for Administrator and by Frappe's download routes, so the SOP check
	# is applied in these two as well.
	def has_permission(self, permtype="read", **kwargs):
		return super().has_permission(permtype, **kwargs) and has_permission(self, permtype)

	def is_downloadable(self):
		return super().is_downloadable() and has_permission(self, "read")
