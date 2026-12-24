# Copyright (c) 2026, Finbyz and contributors
# For license information, please see license.txt

"""Turns SOP PDFs into watermarked page images, so the PDF itself never reaches the browser."""

import io
from contextlib import closing
from threading import Lock

import pypdfium2
from PIL import Image, ImageDraw, ImageFont

PAGE_WIDTH = 1400
_pdfium_lock = Lock()  # PDFium is not thread safe


def get_page_sizes(source: str | bytes) -> list[tuple[float, float]]:
	"""`source` is the path or the content of a PDF."""
	with _pdfium_lock, closing(pypdfium2.PdfDocument(source)) as pdf:
		return [pdf.get_page_size(i) for i in range(len(pdf))]


def render_page(path: str, page: int, watermark: str) -> bytes:
	"""Return page number `page` (starting at 1) as a JPEG with `watermark` burnt in."""
	with _pdfium_lock, closing(pypdfium2.PdfDocument(path)) as pdf:
		if not 1 <= page <= len(pdf):
			raise IndexError(page)
		pdf_page = pdf[page - 1]
		image = pdf_page.render(scale=PAGE_WIDTH / pdf_page.get_width()).to_pil().convert("RGB")

	_add_watermark(image, watermark)
	output = io.BytesIO()
	image.save(output, "JPEG", quality=85)
	return output.getvalue()


def _add_watermark(image: Image.Image, text: str) -> None:
	font = ImageFont.load_default(size=26)
	left, top, right, bottom = font.getbbox(text)
	tile = Image.new("L", (int(right - left) + 80, int(bottom - top) + 150), 0)
	ImageDraw.Draw(tile).text((40, 75), text, font=font, fill=110)
	tile = tile.rotate(25, expand=True)

	mask = Image.new("L", image.size, 0)
	for y in range(0, image.height, tile.height):
		for x in range(0, image.width, tile.width):
			mask.paste(tile, (x, y))
	image.paste((90, 90, 90), mask=mask)
