"""Builds small PDFs for the tests, with exact control over position, size and colour."""

import ctypes
import io
from dataclasses import dataclass

import pypdfium2 as pdfium
from pypdfium2 import raw

BLACK = (0, 0, 0)
WHITE = (255, 255, 255)
A4 = (595, 842)


@dataclass
class Text:
    text: str
    x: float = 50
    y: float = 700
    size: float = 11
    colour: tuple[int, int, int] = BLACK
    alpha: int = 255
    render_mode: int = raw.FPDF_TEXTRENDERMODE_FILL
    stretch: float = 1  # horizontal scale


@dataclass
class Box:
    x: float
    y: float
    width: float
    height: float
    colour: tuple[int, int, int]


def make_pdf(
    *items: Text | Box, attachments: dict[str, bytes] | None = None, size: tuple[int, int] = A4
) -> bytes:
    """Draws the items on one page, in the given order."""
    pdf = pdfium.PdfDocument.new()
    page = pdf.new_page(*size)
    for item in items:
        if isinstance(item, Box):
            shape = raw.FPDFPageObj_CreateNewRect(item.x, item.y, item.width, item.height)
            raw.FPDFPageObj_SetFillColor(shape, *item.colour, 255)
            raw.FPDFPath_SetDrawMode(shape, raw.FPDF_FILLMODE_ALTERNATE, False)
        else:
            shape = raw.FPDFPageObj_NewTextObj(pdf, b"Helvetica", item.size)
            encoded = ctypes.create_string_buffer(item.text.encode("utf-16-le") + b"\0\0")
            raw.FPDFText_SetText(shape, ctypes.cast(encoded, raw.FPDF_WIDESTRING))
            raw.FPDFPageObj_SetFillColor(shape, *item.colour, item.alpha)
            raw.FPDFTextObj_SetTextRenderMode(shape, item.render_mode)
            raw.FPDFPageObj_Transform(shape, item.stretch, 0, 0, 1, item.x, item.y)
        raw.FPDFPage_InsertObject(page, shape)
    page.gen_content()
    for name, data in (attachments or {}).items():
        pdf.new_attachment(name).set_data(data)
    out = io.BytesIO()
    pdf.save(out)
    return out.getvalue()
