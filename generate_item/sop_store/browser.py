# Copyright (c) 2026, Finbyz and contributors
# For license information, please see license.txt

"""Allows SOPs only in Chrome, Edge, Safari and Firefox.

Browsers report their own name, so this is a policy check and not a hard security control.
"""

import re

import frappe
from frappe import _

ALLOWED_BRANDS = {"Google Chrome", "Microsoft Edge"}
OTHER_BROWSERS = re.compile(
	r"OPR/|Opera|OPiOS|OPT/|Brave|Vivaldi|YaBrowser|SamsungBrowser|UCBrowser|DuckDuckGo|Ddg/|Electron|Headless|Claude|ChatGPT|Perplexity|Comet|; wv\)",
	re.IGNORECASE,
)


def is_allowed_browser(user_agent: str, brands: str = "", is_https: bool = True) -> bool:
	"""`brands` is the Sec-CH-UA header, where Brave and similar browsers give their real name."""
	if OTHER_BROWSERS.search(user_agent):
		return False
	if brands:
		return bool(ALLOWED_BRANDS.intersection(re.findall(r'"([^"]*)"', brands)))
	if re.search(r"Firefox/|FxiOS/|CriOS/|EdgiOS/", user_agent):
		return True
	if "Chrome/" in user_agent:
		# Chrome and Edge always send their brand over https
		return not is_https
	return "Version/" in user_agent and "Safari/" in user_agent


@frappe.whitelist(methods=["GET"])
def is_browser_allowed() -> bool:
	headers = frappe.request.headers
	if headers.get("Authorization"):
		return False  # API keys and OAuth tokens are for integrations and AI tools, not people
	return is_allowed_browser(
		headers.get("User-Agent", ""),
		headers.get("Sec-CH-UA", ""),
		headers.get("X-Forwarded-Proto", frappe.request.scheme) == "https",
	)


def validate_browser() -> None:
	if not is_browser_allowed():
		frappe.throw(
			_("This browser is not authorised to open SOPs. Please use Chrome, Edge, Safari or Firefox."),
			frappe.PermissionError,
			title=_("Browser Not Authorised"),
		)
