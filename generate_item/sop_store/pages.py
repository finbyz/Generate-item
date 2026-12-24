# Copyright (c) 2026, Finbyz and contributors
# For license information, please see license.txt

"""Page images for the SOP viewer.

Each page is encrypted for a key that only the open viewer holds, so calling the API directly or
reading the browser's network log gives no readable image. POST only, so it cannot be opened as a link.
"""

import base64
import os

import frappe
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.hashes import SHA256
from cryptography.hazmat.primitives.serialization import load_der_public_key
from frappe import _
from frappe.rate_limiter import rate_limit
from frappe.utils import format_datetime, now_datetime
from werkzeug.wrappers import Response

from generate_item.sop_store.browser import validate_browser
from generate_item.sop_store.pdf import get_page_sizes, render_page


@frappe.whitelist(methods=["POST"])
def get_pages(sop: str) -> list[tuple[float, float]]:
	"""Return the size of each page."""
	return get_page_sizes(_get_file_path(sop))


@frappe.whitelist(methods=["POST"])
@rate_limit(limit=100, seconds=10 * 60, ip_based=False, user_based=True)
def get_page(sop: str, page: int, public_key: str = "") -> Response:
	"""Return one watermarked page, encrypted for `public_key`, and log who received it."""
	path = _get_file_path(sop)
	watermark = f"{frappe.session.user}  {format_datetime(now_datetime(), 'dd-MM-yyyy HH:mm')}"
	try:
		data = _encrypt(render_page(path, int(page), watermark), public_key)
	except IndexError:
		frappe.throw(_("Page not found"), frappe.DoesNotExistError)
	_log_view(sop, int(page))
	return Response(data, mimetype="application/octet-stream", headers={"Cache-Control": "no-store"})


def _encrypt(data: bytes, public_key: str) -> bytes:
	"""Return the RSA encrypted AES key (256 bytes), the nonce (12 bytes) and the encrypted data."""
	try:
		rsa_key = load_der_public_key(base64.b64decode(public_key))
	except ValueError:
		rsa_key = None
	if not isinstance(rsa_key, rsa.RSAPublicKey) or rsa_key.key_size != 2048:
		frappe.throw(_("Please open the SOP in the SOP viewer."))

	key, nonce = AESGCM.generate_key(256), os.urandom(12)
	wrapped_key = rsa_key.encrypt(key, padding.OAEP(padding.MGF1(SHA256()), SHA256(), None))
	return wrapped_key + nonce + AESGCM(key).encrypt(nonce, data, None)


def _log_view(sop: str, page: int) -> None:
	# Saved at once: Frappe's make_access_log waits for the scheduler, and loses track if it is off
	frappe.get_doc(
		doctype="Access Log",
		user=frappe.session.user,
		export_from="SOP",
		reference_document=sop,
		method=f"SOP Viewer, page {page}",
	).insert(ignore_permissions=True)


def _get_file_path(sop: str) -> str:
	validate_browser()
	doc = frappe.get_doc("SOP", sop)
	doc.check_permission("read")
	file_url = frappe.db.get_value("SOP File", doc.sop_file, "file")
	return frappe.get_doc("File", {"file_url": file_url}).get_full_path()
