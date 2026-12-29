"""Reads an invoice PDF the way a person sees it.

Each page is drawn twice, once with and once without its text. Where the two pictures are the
same, the text makes no visible difference, so a person cannot see it. This one rule finds
white, covered, transparent and clipped text without a list of known tricks.

Hidden text is returned separately. It is shown to the person and never sent to the AI model.
"""

import ctypes
import io
import math
import threading
import unicodedata
from collections import defaultdict
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from itertools import pairwise

import numpy as np
import pypdfium2 as pdfium
from PIL import Image, ImageDraw
from pypdfium2 import raw

SCALE = 2  # pixels per point when a page is drawn for checking
VISIBLE_DIFFERENCE = 40  # out of 255; light grey (#d7d7d7) on white is the limit
SMALLEST_READABLE = 3.0  # points
MAX_PAGES = 10
LARGEST_PAGE = 4_000_000  # square points, about the size of a poster (A1)
MAX_OVERLAPPING = 200  # pieces of text checked one by one
FEWEST_CHARACTERS = 20
MARK = (185, 28, 28)  # the red pen in the page picture
UNKNOWN_SHAPE = -1
DAMAGED = "This PDF is damaged. Please ask the supplier to send it again."

# PDFium cannot be used from two threads at once.
_PDFIUM = threading.RLock()

Pixels = tuple[int, int, int, int]  # left, top, right, bottom
Box = tuple[float, float, float, float]  # the same in points


class UnreadableInvoice(Exception):
    """The file cannot be checked. The message tells the person what to do."""


@dataclass(frozen=True)
class HiddenText:
    page: int
    text: str
    reason: str
    box: Box


@dataclass(frozen=True)
class Place:
    """Where a row is printed."""

    page: int
    box: Box


@dataclass(frozen=True)
class InvoicePdf:
    page_count: int
    rows: list[str]
    places: list[Place]  # one for each row
    hidden: list[HiddenText]
    attachments: dict[str, bytes]

    @property
    def text(self) -> str:
        return "\n".join(self.rows)


@dataclass
class _Character:
    text: str
    ink: Pixels  # where the character is drawn
    left: float
    right: float
    baseline: float
    height: float  # font size as drawn, in points
    width: float  # the same sideways, smaller when the text is squeezed
    shape: int  # number of the text object it belongs to, in drawing order
    colour: tuple[int, int, int]
    alpha: int
    hidden_because: str | None = None


def read_pdf(data: bytes) -> InvoicePdf:
    """Visible rows, hidden passages and attached files of an invoice."""
    rows: list[str] = []
    places: list[Place] = []
    hidden: list[HiddenText] = []
    with _open(data) as pdf:
        if len(pdf) > MAX_PAGES:
            raise UnreadableInvoice(
                f"This PDF has {len(pdf)} pages. Please upload a single invoice with at most "
                f"{MAX_PAGES} pages."
            )
        for number in range(len(pdf)):
            width, height = pdf.get_page_size(number)
            if width * height > LARGEST_PAGE:
                raise UnreadableInvoice(
                    "A page of this PDF is much larger than an invoice. Please ask the supplier "
                    "for the invoice in A4."
                )
            characters = _characters(pdf, number)
            for text, box in _rows(c for c in characters if not c.hidden_because):
                rows.append(text)
                places.append(Place(number + 1, box))
            by_reason: dict[str, list[_Character]] = defaultdict(list)
            for character in characters:
                if character.hidden_because:
                    by_reason[character.hidden_because].append(character)
            for reason, some in by_reason.items():
                hidden += [
                    HiddenText(number + 1, text, reason, box) for text, box in _passages(some)
                ]
        attachments = {
            item.get_name(): bytes(item.get_data())
            for item in (pdf.get_attachment(i) for i in range(pdf.count_attachments()))
        }
        page_count = len(pdf)
    if sum(letter.isalnum() for row in rows for letter in row) < FEWEST_CHARACTERS:
        raise UnreadableInvoice(
            "There is no text to read in this PDF. It is probably a scan or a photo. "
            "Please upload the original PDF, not a scanned copy."
        )
    return InvoicePdf(page_count, rows, places, hidden, attachments)


def page_picture(
    data: bytes, page_index: int, *, mark_hidden: bool = False, circle: Sequence[Box] = ()
) -> bytes:
    """One page as a PNG, on request with hidden text framed in red and with circled rows."""
    with _open(data) as pdf:
        page = pdf[page_index]
        some = []
        if mark_hidden:
            characters = _characters(pdf, page_index)
            some = [c for c in characters if c.hidden_because]
            partly_visible = {c.shape for c in characters if not c.hidden_because}
            shapes = list(page.get_objects(filter=[raw.FPDF_PAGEOBJ_TEXT], max_depth=15))
            for i in {c.shape for c in some} - partly_visible - {UNKNOWN_SHAPE}:
                raw.FPDFPageObj_SetFillColor(shapes[i], *MARK, 255)
                raw.FPDFTextObj_SetTextRenderMode(shapes[i], raw.FPDF_TEXTRENDERMODE_FILL)
        picture = page.render(scale=SCALE).to_pil().convert("RGB")
        draw = ImageDraw.Draw(picture)
        for _, (left, top, right, bottom) in _passages(some):
            corners = [left * SCALE - 8, top * SCALE - 8, right * SCALE + 8, bottom * SCALE + 8]
            draw.rounded_rectangle(corners, radius=8, outline=MARK, width=3)
        for box in circle:
            _circle(picture, box)
    out = io.BytesIO()
    picture.save(out, format="PNG")
    return out.getvalue()


def _circle(picture: Image.Image, box: Box) -> None:
    """A loop around one row, as if drawn with a pen: a little uneven, and the ends cross."""
    left, top, right, bottom = (edge * SCALE for edge in box)
    middle, centre = (left + right) / 2, (top + bottom) / 2
    wide, high = (right - left) / 2 + 2.4 * (bottom - top), 1.15 * (bottom - top)
    finer = 2  # drawn larger and made smaller again, so the line is smooth
    ink = Image.new("L", (picture.width * finer, picture.height * finer))
    points = []
    for step in range(121):
        done = step / 120
        angle = math.radians(-150 + 395 * done)
        across, down = math.cos(angle), math.sin(angle)
        x = middle + wide * (1 + 0.012 * done) * math.copysign(abs(across) ** 0.4, across)
        y = centre + high * (0.94 + 0.16 * done) * math.copysign(abs(down) ** 0.6, down)
        points.append((x * finer, (y - 0.004 * (x - middle)) * finer))
    ImageDraw.Draw(ink).line(points, fill=255, width=5 * finer, joint="curve")
    picture.paste(MARK, mask=ink.resize(picture.size, Image.Resampling.LANCZOS))


@contextmanager
def _open(data: bytes) -> Iterator[pdfium.PdfDocument]:
    if b"%PDF-" not in data[:1024]:
        raise UnreadableInvoice("This file is not a PDF. Please upload the invoice as a PDF.")
    with _PDFIUM:
        try:
            pdf = pdfium.PdfDocument(data)
        except pdfium.PdfiumError as error:
            if raw.FPDF_GetLastError() == raw.FPDF_ERR_PASSWORD:
                message = "This PDF is protected with a password. Please upload it without one."
            else:
                message = DAMAGED
            raise UnreadableInvoice(message) from error
        try:
            yield pdf
        except pdfium.PdfiumError as error:  # only a part of the file is damaged
            raise UnreadableInvoice(DAMAGED) from error
        finally:
            pdf.close()


def _characters(pdf: pdfium.PdfDocument, page_index: int) -> list[_Character]:
    """All characters on a page, each marked with why it cannot be seen, if so."""
    page = pdf[page_index]
    characters = _read_characters(page)
    full = _draw(page)
    without_text = _draw(_page_with_invisible(pdf, page_index, None))
    difference = _difference(full, without_text)

    # Where pieces of text touch or lie on top of each other, the visible one must not vouch for
    # the hidden one. If a character shows only in such a place, its text is checked alone.
    difference_of_its_own = np.where(_shared(characters, full.shape), 0, difference)
    unclear: dict[int, None] = {}
    for character in characters:
        area = _area(character.ink, full.shape)
        if (
            area
            and difference_of_its_own[area].max() < VISIBLE_DIFFERENCE <= difference[area].max()
        ):
            unclear[character.shape] = None
    alone: dict[int, np.ndarray] = {}
    for shape in [s for s in unclear if s != UNKNOWN_SHAPE][:MAX_OVERLAPPING]:
        alone[shape] = _difference(full, _draw(_page_with_invisible(pdf, page_index, shape)))

    for character in characters:
        own = alone.get(character.shape, difference_of_its_own)
        character.hidden_because = _why_hidden(character, own, without_text)
    return characters


def _why_hidden(
    character: _Character, difference: np.ndarray, background: np.ndarray
) -> str | None:
    area = _area(character.ink, difference.shape)
    if area is None:
        return "outside the page"
    if min(character.height, character.width) < SMALLEST_READABLE:
        return "too small to read"
    behind = np.median(background[area].reshape(-1, 3), axis=0)
    same_colour = np.abs(behind - np.array(character.colour)).max() < VISIBLE_DIFFERENCE
    if difference[area].max() >= VISIBLE_DIFFERENCE and not same_colour:
        return None
    if character.alpha < 30:
        return "transparent"
    return "same colour as the background" if same_colour else "covered or invisible"


def _read_characters(page: pdfium.PdfPage) -> list[_Character]:
    text_page = page.get_textpage()
    order = {address: i for i, address in enumerate(_text_shapes(page))}
    width, height = (round(side * SCALE) for side in page.get_size())
    matrix = raw.FS_MATRIX()
    loose = raw.FS_RECTF()
    left, right, bottom, top, x, y = (ctypes.c_double() for _ in range(6))
    red, green, blue, alpha = (ctypes.c_uint() for _ in range(4))
    device_x, device_y = ctypes.c_int(), ctypes.c_int()

    def pixel(page_x: float, page_y: float, finer: int = 1) -> tuple[int, int]:
        size = (width * finer, height * finer)
        raw.FPDF_PageToDevice(page, 0, 0, *size, 0, page_x, page_y, device_x, device_y)
        return device_x.value, device_y.value

    characters = []
    for i in range(text_page.count_chars()):
        code = raw.FPDFText_GetUnicode(text_page, i)
        letter = "-" if code in (0x02, 0xFFFE) else unicodedata.normalize("NFKC", chr(code))
        is_gap = code < 0x20 and code != 0x02
        if is_gap or not letter.strip() or raw.FPDFText_IsGenerated(text_page, i) == 1:
            continue
        raw.FPDFText_GetCharBox(text_page, i, left, right, bottom, top)
        raw.FPDFText_GetLooseCharBox(text_page, i, loose)
        raw.FPDFText_GetCharOrigin(text_page, i, x, y)
        raw.FPDFText_GetMatrix(text_page, i, matrix)
        raw.FPDFText_GetFillColor(text_page, i, red, green, blue, alpha)
        shape = raw.FPDFText_GetTextObject(text_page, i)
        size = raw.FPDFText_GetFontSize(text_page, i)
        x1, y1 = pixel(left.value, bottom.value)
        x2, y2 = pixel(right.value, top.value)
        start, baseline = pixel(x.value, y.value, finer=100)
        edge, _ = pixel(loose.right, y.value, finer=100)
        tall = size * math.hypot(matrix.c, matrix.d)
        wide = size * math.hypot(matrix.a, matrix.b)
        characters.append(
            _Character(
                text=letter,
                ink=(min(x1, x2), min(y1, y2), max(x1, x2), max(y1, y2)),
                left=start / SCALE / 100,
                right=edge / SCALE / 100,
                baseline=baseline / SCALE / 100,
                height=tall,
                width=wide,
                shape=order.get(ctypes.cast(shape, ctypes.c_void_p).value or 0, UNKNOWN_SHAPE),
                colour=(red.value, green.value, blue.value),
                alpha=alpha.value,
            )
        )
    return characters


def _rows(
    characters: Iterator[_Character] | list[_Character],
) -> list[tuple[str, Box]]:
    """Puts characters on the same height into one row, with wide gaps between columns."""
    rows: list[list[_Character]] = []
    for character in sorted(characters, key=lambda c: c.baseline):
        if rows and abs(rows[-1][0].baseline - character.baseline) <= 0.3 * character.height:
            rows[-1].append(character)
        else:
            rows.append([character])
    result = []
    for row in rows:
        row.sort(key=lambda c: c.left)
        text = row[0].text
        for before, character in pairwise(row):
            gap = (character.left - before.right) / max(character.width, 0.01)
            text += ("   " if gap > 1 else " " if gap > 0.15 else "") + character.text
        box = (
            min(c.ink[0] for c in row) / SCALE,
            min(c.ink[1] for c in row) / SCALE,
            max(c.ink[2] for c in row) / SCALE,
            max(c.ink[3] for c in row) / SCALE,
        )
        result.append((text, box))
    return result


def _passages(
    characters: list[_Character],
) -> list[tuple[str, Box]]:
    """Joins rows that follow each other closely, and leaves out rows without any words."""
    passages: list[tuple[str, Box]] = []
    for text, box in _rows(characters):
        if not any(letter.isalnum() for letter in text):
            continue
        if passages:
            before, last = passages[-1]
            height = max(last[3] - last[1], box[3] - box[1])
            if box[1] - last[3] < height and box[0] < last[2] and last[0] < box[2]:
                joined = (min(last[0], box[0]), last[1], max(last[2], box[2]), box[3])
                passages[-1] = (f"{before} {text}", joined)
                continue
        passages.append((text, box))
    return passages


def _text_shapes(page: pdfium.PdfPage) -> list[int]:
    """Addresses of the page's text objects, in drawing order, also those inside groups."""
    return [
        ctypes.cast(shape.raw, ctypes.c_void_p).value or 0
        for shape in page.get_objects(filter=[raw.FPDF_PAGEOBJ_TEXT], max_depth=15)
    ]


def _page_with_invisible(
    pdf: pdfium.PdfDocument, page_index: int, only: int | None
) -> pdfium.PdfPage:
    """A fresh copy of the page where all text, or only the given piece, is not drawn."""
    page = pdf[page_index]
    shapes = page.get_objects(filter=[raw.FPDF_PAGEOBJ_TEXT], max_depth=15)
    for i, shape in enumerate(shapes):
        if only is None or i == only:
            raw.FPDFTextObj_SetTextRenderMode(shape, raw.FPDF_TEXTRENDERMODE_INVISIBLE)
    return page


def _draw(page: pdfium.PdfPage) -> np.ndarray:
    return np.array(page.render(scale=SCALE).to_pil().convert("RGB"), dtype=np.int16)


def _difference(one: np.ndarray, other: np.ndarray) -> np.ndarray:
    return np.abs(one - other).max(axis=2)


def _area(ink: Pixels, shape: tuple[int, ...]) -> tuple[slice, slice] | None:
    """The part of the picture a character covers, or None if it is outside."""
    left, top, right, bottom = ink
    height, width = shape[0], shape[1]
    if right < 0 or bottom < 0 or left >= width or top >= height:
        return None
    if right - left < 3:  # a thin letter can fall between two pixels
        left, right = left - 1, right + 1
    if bottom - top < 3:
        top, bottom = top - 1, bottom + 1
    rows = slice(max(top, 0), min(bottom, height))
    columns = slice(max(left, 0), min(right, width))
    if rows.start >= rows.stop or columns.start >= columns.stop:
        return None
    return rows, columns


def _shared(characters: list[_Character], shape: tuple[int, ...]) -> np.ndarray:
    """The pixels that more than one text object may have drawn, with one pixel around each."""
    owner = np.zeros(shape[:2], dtype=np.int32)
    shared = np.zeros(shape[:2], dtype=bool)
    for character in characters:
        left, top, right, bottom = character.ink
        area = _area((left - 1, top - 1, right + 1, bottom + 1), shape)
        if area is None:
            continue
        own = character.shape + 2  # 0 means empty, 1 an unknown shape
        shared[area] |= (owner[area] != 0) & (owner[area] != own)
        owner[area] = own
    return shared
