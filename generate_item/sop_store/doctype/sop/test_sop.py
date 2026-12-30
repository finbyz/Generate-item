# Copyright (c) 2026, Finbyz and contributors
# For license information, please see license.txt

import base64
import io
import os
import unittest
from unittest.mock import patch

import frappe
import pypdfium2
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.hashes import SHA256
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from PIL import Image
from werkzeug.test import create_environ
from werkzeug.wrappers import Request

from generate_item.sop_store.browser import is_allowed_browser
from generate_item.sop_store.cleanup import delete_abandoned_uploads
from generate_item.sop_store.pages import get_page, get_pages

PRIVATE_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
PUBLIC_KEY = base64.b64encode(
	PRIVATE_KEY.public_key().public_bytes(Encoding.DER, PublicFormat.SubjectPublicKeyInfo)
).decode()
READER = "sop-reader@example.com"
WINDOWS = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
MAC = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) "
CHROME = WINDOWS + "Chrome/142.0.0.0 Safari/537.36"


def make_pdf(pages=2):
	pdf = pypdfium2.PdfDocument.new()
	for _ in range(pages):
		pdf.new_page(595, 842)
	output = io.BytesIO()
	pdf.save(output)
	return output.getvalue()


def make_request(brands='"Google Chrome";v="142", "Chromium";v="142"', path="/", **headers):
	headers = {"User-Agent": CHROME, "Sec-CH-UA": brands, **headers}
	return Request(create_environ(path, base_url=frappe.utils.get_url(), headers=headers))


def decrypt(data):
	key = PRIVATE_KEY.decrypt(data[:256], padding.OAEP(padding.MGF1(SHA256()), SHA256(), None))
	return AESGCM(key).decrypt(data[256:268], data[268:], None)


class TestSOP(unittest.TestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		self.addCleanup(frappe.db.rollback)
		self.addCleanup(frappe.set_user, "Administrator")
		user = frappe.get_doc(
			doctype="User", email=READER, first_name="SOP Reader", send_welcome_email=0, user_type="System User"
		)
		user.append("roles", {"role": "Stock User"})
		user.insert(ignore_permissions=True)

		self.file = self.upload("sop-test.pdf", make_pdf())
		self.sop_file = frappe.get_doc(doctype="SOP File", sop_title="Test", file=self.file.file_url).insert()
		self.sop = frappe.get_doc(doctype="SOP", sop_title="Test", sop_file=self.sop_file.name).insert()
		self.file.reload()
		request = patch.object(frappe.local, "request", make_request(), create=True)
		request.start()
		self.addCleanup(request.stop)

	def upload(self, name, content, is_private=0):
		file = frappe.get_doc(doctype="File", file_name=name, content=content, is_private=is_private).insert()

		def remove():
			if frappe.db.exists("File", file.name):
				file.reload()
			file.delete_file_data_content()

		self.addCleanup(remove)
		return file

	def test_upload_becomes_private(self):
		self.assertTrue(self.sop_file.file.startswith("/private/files/"))
		self.assertTrue(self.file.is_private)
		self.assertEqual(self.file.attached_to_doctype, "SOP File")

	def test_only_pdf(self):
		file = self.upload("sop-test.docx", b"PK not a pdf")
		with self.assertRaises(frappe.ValidationError):
			frappe.get_doc(doctype="SOP File", sop_title="Word", file=file.file_url).insert()

	def test_upload_in_the_form(self):
		def upload(name, content):
			return frappe.get_doc(
				doctype="File",
				file_name=name,
				content=content,
				is_private=0,
				attached_to_doctype="SOP File",
				attached_to_name="new-sop-file-test",
				attached_to_field="file",
			).insert()

		file = upload("sop-test-public.pdf", make_pdf(3))
		self.addCleanup(file.delete_file_data_content)
		self.assertTrue(file.is_private)
		self.assertTrue(file.file_url.startswith("/private/files/"))

		for name in ("sop-test-word.docx", "sop-test-fake.pdf"):
			with self.assertRaises(frappe.ValidationError):
				upload(name, b"PK not a pdf")
			self.assertFalse(frappe.db.exists("File", {"file_name": name}))
			for is_private in (0, 1):
				self.assertFalse(os.path.exists(frappe.utils.get_files_path(name, is_private=is_private)))

	def test_reader_can_only_read_the_sop(self):
		frappe.set_user(READER)
		self.assertTrue(frappe.has_permission("SOP", "read", self.sop.name))
		for ptype in ("write", "create", "delete", "print", "email", "export", "share", "report"):
			self.assertFalse(frappe.has_permission("SOP", ptype), ptype)
		for ptype in ("read", "write", "create", "delete"):
			self.assertFalse(frappe.has_permission("SOP File", ptype), ptype)

	def test_a_new_file_is_a_new_revision(self):
		self.assertEqual(self.sop.revision_no, 0)
		file = self.upload("sop-test-revised.pdf", make_pdf(3))
		revised = frappe.get_doc(doctype="SOP File", sop_title="Revised", file=file.file_url).insert()

		self.sop.sop_file = revised.name
		with self.assertRaises(frappe.ValidationError):
			self.sop.save()
		self.sop.reload()
		self.sop.sop_file = revised.name
		self.sop.revision_reason = "New limits"
		self.sop.save()

		self.assertEqual(self.sop.revision_no, 1)
		self.assertFalse(self.sop.revision_reason)
		self.assertEqual(
			[(r.revision_no, r.sop_file, r.reason) for r in self.sop.revisions],
			[(0, "Test", "First issue"), (1, "Revised", "New limits")],
		)
		self.assertEqual(len(get_pages(self.sop.name)), 3)

		# A change that keeps the file is not a revision
		self.sop.sop_title = "Renamed"
		self.sop.save()
		self.assertEqual(self.sop.revision_no, 1)

		frappe.set_user(READER)
		sop = frappe.client.get("SOP", self.sop.name)
		self.assertEqual(sop["revision_no"], 1)
		self.assertFalse(sop.get("revisions"))

	def revise(self):
		file = self.upload("sop-test-b.pdf", make_pdf(3), is_private=1)
		new = frappe.get_doc(doctype="SOP File", sop_title="Test B", file=file.file_url).insert()
		self.sop.sop_file = new.name
		self.sop.revision_reason = "Second"
		self.sop.save()
		return new

	def test_sop_manager_sees_history_and_deletes_only_old_files(self):
		new = self.revise()
		frappe.get_doc("User", READER).add_roles("SOP Manager")
		frappe.set_user(READER)
		sop = frappe.client.get("SOP", self.sop.name)
		self.assertEqual(sop["sop_file"], new.name)
		self.assertEqual(len(sop["revisions"]), 2)
		for ptype in ("write", "create", "delete"):
			self.assertFalse(frappe.has_permission("SOP", ptype), ptype)
		for ptype in ("write", "create"):
			self.assertFalse(frappe.has_permission("SOP File", ptype), ptype)

		with self.assertRaises(frappe.ValidationError):
			frappe.delete_doc("SOP File", new.name)
		frappe.delete_doc("SOP File", self.sop_file.name)

		self.assertFalse(frappe.db.exists("SOP File", self.sop_file.name))
		self.assertFalse(frappe.db.exists("File", self.file.name))
		frappe.set_user("Administrator")
		self.sop.reload()
		self.assertEqual(
			[(r.revision_no, r.sop_file) for r in self.sop.revisions],
			[(0, "Test"), (1, "Test B")],
		)
		self.sop.sop_title = "Still saves"
		self.sop.save()

	def test_reader_cannot_delete_files(self):
		self.revise()
		frappe.set_user(READER)
		with self.assertRaises(frappe.PermissionError):
			frappe.delete_doc("SOP File", self.sop_file.name)

	def test_attachment_in_use_cannot_be_removed(self):
		with self.assertRaises(frappe.ValidationError):
			frappe.delete_doc("File", self.file.name)
		self.assertTrue(os.path.exists(self.file.get_full_path()))

	def test_only_old_abandoned_uploads_are_deleted(self):
		form = dict(attached_to_doctype="SOP File", attached_to_name="new-sop-file-test", attached_to_field="file")
		long_ago = "1990-01-01 00:00:00"
		abandoned, fresh = (
			frappe.get_doc(
				doctype="File", file_name=f"sop-test-{n}.pdf", content=make_pdf(n), is_private=1, **form
			).insert()
			for n in (4, 5)
		)
		for file in (abandoned, fresh):
			self.addCleanup(file.delete_file_data_content)
		for name in (abandoned.name, self.file.name):
			frappe.db.set_value("File", name, "creation", long_ago, update_modified=False)

		# The limit is set so high that only the backdated records of this test can match
		delete_abandoned_uploads(older_than_hours=24 * 365 * 30)

		self.assertFalse(frappe.db.exists("File", abandoned.name))
		self.assertTrue(frappe.db.exists("File", fresh.name))
		self.assertTrue(frappe.db.exists("File", self.file.name))

	def test_deleting_a_sop_file_deletes_its_file(self):
		self.revise()
		path = self.file.get_full_path()
		frappe.delete_doc("SOP File", self.sop_file.name)
		self.assertFalse(frappe.db.exists("File", self.file.name))
		# Frappe removes the PDF from disk after the commit
		for after_commit in list(frappe.db.after_commit._functions):
			if getattr(after_commit, "__name__", "") == "_delete_file_on_disk":
				after_commit()
		self.assertFalse(os.path.exists(path))

	def test_file_in_use_cannot_be_replaced(self):
		other = self.upload("sop-test-replace.pdf", make_pdf(1), is_private=1)
		self.sop_file.file = other.file_url
		with self.assertRaises(frappe.ValidationError):
			self.sop_file.save()

	def test_nobody_can_print(self):
		for doc in (self.sop, self.sop_file):
			with self.assertRaises(frappe.PermissionError):
				doc.run_method("before_print")

	def test_page_needs_the_viewer_key(self):
		frappe.set_user(READER)
		with self.assertRaises(frappe.ValidationError):
			get_page(self.sop.name, 1)
		for key in ("bm90IGEga2V5", "not base64"):
			with self.assertRaises(frappe.ValidationError):
				get_page(self.sop.name, 1, key)

	def test_view_is_logged_at_once(self):
		frappe.set_user(READER)
		with patch.object(frappe, "in_test", False):
			get_page(self.sop.name, 2, PUBLIC_KEY)
		logs = frappe.get_all(
			"Access Log", {"user": READER, "export_from": "SOP"}, ["reference_document", "method"]
		)
		self.assertEqual(len(logs), 1)
		self.assertEqual(logs[0].reference_document, self.sop.name)
		self.assertEqual(logs[0].method, "SOP Viewer, page 2")

	def test_page_requests_are_limited(self):
		frappe.set_user(READER)
		frappe.cache.delete_keys("rl:generate_item.sop_store.pages.get_page")
		with patch("generate_item.sop_store.pages.render_page", return_value=b""):
			for _ in range(100):
				get_page(self.sop.name, 1, PUBLIC_KEY)
			with self.assertRaises(frappe.RateLimitExceededError):
				get_page(self.sop.name, 1, PUBLIC_KEY)
		frappe.cache.delete_keys("rl:generate_item.sop_store.pages.get_page")

	def test_reader_cannot_find_or_open_the_file(self):
		frappe.set_user(READER)
		sop = frappe.client.get("SOP", self.sop.name)
		self.assertFalse(sop.get("sop_file"))
		rows = frappe.get_list("SOP", fields=["name", "sop_file"], filters={"name": self.sop.name})
		self.assertFalse(rows[0].get("sop_file"))
		self.assertFalse(frappe.has_permission("File", "read", self.file.name))
		self.assertFalse(frappe.get_doc("File", self.file.name).is_downloadable())
		self.assertFalse(frappe.get_list("File", filters={"name": self.file.name}))

	def test_reader_sees_page_images(self):
		frappe.set_user(READER)
		self.assertEqual(len(get_pages(self.sop.name)), 2)
		response = get_page(self.sop.name, 2, PUBLIC_KEY)
		self.assertEqual(response.mimetype, "application/octet-stream")
		self.assertNotIn(b"JFIF", response.data)
		self.assertEqual(response.headers["Cache-Control"], "no-store")
		# The page is blank and has no watermark
		darkest = Image.open(io.BytesIO(decrypt(response.data))).convert("L").getextrema()[0]
		self.assertGreater(darkest, 250)
		for page in (0, 3):
			with self.assertRaises(frappe.DoesNotExistError):
				get_page(self.sop.name, page, PUBLIC_KEY)

	def test_guest_and_other_browsers_are_refused(self):
		frappe.set_user("Guest")
		with self.assertRaises(frappe.PermissionError):
			get_page(self.sop.name, 1, PUBLIC_KEY)
		frappe.set_user(READER)
		for request in (
			make_request(brands='"Brave";v="142", "Chromium";v="142"'),
			make_request(Authorization="token key:secret"),
		):
			with patch.object(frappe.local, "request", request), self.assertRaises(frappe.PermissionError):
				get_page(self.sop.name, 1, PUBLIC_KEY)

	def test_ai_tools_cannot_read_the_file_even_for_system_manager(self):
		frappe.get_doc("User", READER).add_roles("System Manager")
		frappe.set_user(READER)
		self.assertTrue(frappe.has_permission("SOP File", "read", self.sop_file.name))

		def can_read(request):
			with patch.object(frappe.local, "request", request):
				file = frappe.get_doc("File", self.file.name)
				self.assertEqual(file.has_permission("read"), file.is_downloadable())
				return file.is_downloadable()

		self.assertTrue(can_read(make_request(path=self.sop_file.file)))
		self.assertFalse(can_read(None))  # background job
		self.assertFalse(can_read(make_request(path="/api/method/some.ai.tool")))
		self.assertFalse(can_read(make_request(path=self.sop_file.file, Authorization="token key:secret")))

		frappe.set_user("Administrator")
		self.assertTrue(can_read(make_request(path=self.sop_file.file)))
		self.assertFalse(can_read(None))

		# Other private files are not affected
		other = self.upload("sop-test-other.txt", "other", is_private=1)
		self.assertTrue(other.has_permission("read"))


class TestBrowser(unittest.TestCase):
	def test_allowed(self):
		for user_agent, brands in (
			(CHROME, '"Chromium";v="142", "Google Chrome";v="142", "Not_A Brand";v="99"'),
			(CHROME + " Edg/142.0.0.0", '"Chromium";v="142", "Microsoft Edge";v="142"'),
			("Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:145.0) Gecko/20100101 Firefox/145.0", ""),
			(MAC + "Version/18.1 Safari/605.1.15", ""),
		):
			self.assertTrue(is_allowed_browser(user_agent, brands), user_agent)

	def test_refused(self):
		for user_agent, brands in (
			(CHROME, '"Brave";v="142", "Chromium";v="142"'),
			(CHROME, '"Chromium";v="142"'),
			(CHROME, ""),
			(CHROME + " OPR/120.0.0.0", '"Opera";v="120", "Chromium";v="142"'),
			(WINDOWS + "Electron/38.0 Chrome/142.0.0.0 Safari/537.36", '"Chromium";v="142"'),
			("Mozilla/5.0 AppleWebKit/537.36 (KHTML, like Gecko; compatible; Claude-User/1.0)", ""),
			("Mozilla/5.0 AppleWebKit/537.36 (KHTML, like Gecko); compatible; ChatGPT-User/1.0", ""),
			("curl/8.5.0", ""),
			("", ""),
		):
			self.assertFalse(is_allowed_browser(user_agent, brands), user_agent)
