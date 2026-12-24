# Copyright (c) 2026, Finbyz and contributors
# For license information, please see license.txt

import frappe

from generate_item.sop_store.browser import is_browser_allowed


def has_permission(doc, ptype=None, user=None, debug=False) -> bool:
	"""Let an SOP's PDF be read only as a browser download.

	ERP AI tools, MCP and API calls run with the user's own access, so without this they could
	read the PDF for a System Manager.
	"""
	if ptype != "read" or not doc.is_private:
		return True
	if doc.attached_to_doctype != "SOP File" and not frappe.db.exists("SOP File", {"file": doc.file_url}):
		return True
	request = getattr(frappe.local, "request", None)
	return bool(request and request.path.startswith("/private/files/") and is_browser_allowed())
