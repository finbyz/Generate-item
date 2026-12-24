# Copyright (c) 2026, Finbyz and contributors
# For license information, please see license.txt

"""Turns SOP PDFs into page images, so the PDF itself never reaches the browser."""

import io
from contextlib import closing
from threading import Lock

import pypdfium2

PAGE_WIDTH = 1400
_pdfium_lock = Lock()  # PDFium is not thread safe


def get_page_sizes(source: str | bytes) -> list[tuple[float, float]]:
	"""`source` is the path or the content of a PDF."""
	with _pdfium_lock, closing(pypdfium2.PdfDocument(source)) as pdf:
		return [pdf.get_page_size(i) for i in range(len(pdf))]


def render_page(path: str, page: int) -> bytes:
	"""Return page number `page` (starting at 1) as a JPEG."""
	with _pdfium_lock, closing(pypdfium2.PdfDocument(path)) as pdf:
		if not 1 <= page <= len(pdf):
			raise IndexError(page)
		pdf_page = pdf[page - 1]
		image = pdf_page.render(scale=PAGE_WIDTH / pdf_page.get_width()).to_pil().convert("RGB")

	output = io.BytesIO()
	image.save(output, "JPEG", quality=85)
	return output.getvalue()

