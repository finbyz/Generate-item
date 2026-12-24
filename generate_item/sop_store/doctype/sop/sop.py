# Copyright (c) 2026, Finbyz and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document


class SOP(Document):
	"""What employees see. The source file stays in SOP File, which they cannot read."""

	def before_print(self, settings=None):
		# Permissions are not enough: Frappe lets readers print, and Administrator skips them
		frappe.throw(_("SOPs cannot be printed."), frappe.PermissionError)
