"""Locate SDS headings and read the trade-name row in PDF drawing order.

PDF positions start at the top left. A bounding box is a rectangle around
something on the page, with x increasing rightwards and y downwards.

    (x0, y0) +----------------+
             |  Handelsnaam   |   Mareva Finish 24
             +----------------+ (x1, y1)

The label tells us where to look for names. Each name has its own rectangle
so we can check whether a later drawing covered that particular value.
"""

import logging
import re
from collections.abc import Iterator
from itertools import pairwise

import pymupdf

log = logging.getLogger(__name__)

NAME_LABELS = ("Handelsnaam", "Trade name", "Product name")
INVISIBLE_TEXT = 3  # PDF rendering mode for searchable text drawn without ink.


def heading(number: str, titles: str) -> re.Pattern:
    # Allow a bullet and an optional final dot, as in "· 1.1" and "1.1.".
    # Match the number at the start of a line and require a known title after it.
    return re.compile(
        rf"^[ \t·•*]*{re.escape(number)}\.?[ \t]+(?:{titles})\b",
        re.IGNORECASE | re.MULTILINE,
    )


PRODUCT_IDENTIFIER = heading("1.1", "Productidentificatie|Product identifier")
PRODUCT_USES = heading("1.2", "Relevant|Gebruik|Uses?")
LABEL_ELEMENTS = heading("2.2", "Etiketteringselementen|Label elements")
OTHER_HAZARDS = heading("2.3", "Andere gevaren|Other hazards")


def text_lines(page: pymupdf.Page) -> Iterator[tuple[str, pymupdf.Rect]]:
    """Yield each visible line of text with its position. Images are skipped."""
    data = page.get_text("dict", flags=pymupdf.TEXTFLAGS_TEXT)

    for block in data["blocks"]:
        for line in block["lines"]:
            # A change of font may split one line into several spans.
            # Alpha zero means the span is invisible, e.g. a hidden OCR layer.
            # It covers both invisible render mode and zero opacity.
            visible = [span["text"] for span in line["spans"] if span["alpha"] > 0]
            text = "".join(visible).strip()

            if text:
                yield text, pymupdf.Rect(line["bbox"])


def find_name_label(page: pymupdf.Page) -> pymupdf.Rect:
    """Find the name label between the two headings on the first page."""
    top = None
    bottom = None

    for text, box in text_lines(page):
        if PRODUCT_IDENTIFIER.match(text):
            top = box.y0
        elif top is not None and PRODUCT_USES.match(text):
            bottom = box.y0
            break

    if top is None or bottom is None:
        raise ValueError("Could not locate headings 1.1 and 1.2")

    # The clip excludes repeated names in the page header and other sections.
    section = pymupdf.Rect(0, top, page.rect.width, bottom)

    # search_for returns a rectangle for each occurrence of the label.
    for label in NAME_LABELS:
        matches = page.search_for(label, clip=section)
        if matches:
            return matches[0]

    raise ValueError("No trade-name label in section 1.1")


def value_on_row(span: dict, label: pymupdf.Rect) -> tuple[str, pymupdf.Rect]:
    """Return the part of a text span to the right of the label, with its bounds."""
    # A single PDF operation can draw the label, value and even the next line.
    # Only keep letters crossing the middle of the label's line.
    middle = (label.y0 + label.y1) / 2
    letters = []
    bounds = pymupdf.Rect()

    # PyMuPDF gives us the Unicode number and position of each character.
    for code, _, _, box in span["chars"]:
        left, top, _, bottom = box
        if left < label.x1 or not top <= middle <= bottom:
            continue

        letter = chr(code)
        if not letters and (letter.isspace() or letter == ":"):
            continue

        letters.append(letter)
        bounds.include_rect(box)

    # UFI is explicitly excluded by the brief. If it shares a line with
    # the name, stop at its label. Other rows are already outside the box.
    value = "".join(letters)
    name = re.split(r"\bUFI\s*:", value, maxsplit=1, flags=re.IGNORECASE)[0]

    return name.strip(), bounds


def coverage(bounds: pymupdf.Rect, later_drawings: list) -> str:
    """Return "full", "partial" or "none" for how much later drawings hide a value."""
    for kind, box in later_drawings:
        if kind not in ("fill-image", "fill-path"):
            continue

        # Compare whole PDF points. In the first sample the mask and the
        # text end at 218.91 and 218.98 points, visually the same edge.
        mask = pymupdf.Rect(box)
        if mask.round().contains(bounds.round()):
            return "full"
        if mask.intersects(bounds):
            return "partial"

    return "none"


def row_values(
    page: pymupdf.Page, label: pymupdf.Rect
) -> list[tuple[str, pymupdf.Rect, str]]:
    """Return (text, bounds, coverage) for each value on the name row."""
    # get_bboxlog lists the page's drawing operations in order. The seqno
    # of a text span is its index in that list.
    drawings = page.get_bboxlog()
    values = []

    for span in page.get_texttrace():
        # The text trace reports invisible render mode and zero opacity
        # separately. text_lines sees both as alpha zero.
        if span["type"] == INVISIBLE_TEXT or span["opacity"] == 0:
            continue

        # Skip whole spans above or below the label before inspecting letters.
        span_box = pymupdf.Rect(span["bbox"])
        if span_box.y1 < label.y0 or span_box.y0 > label.y1:
            continue

        text, bounds = value_on_row(span, label)
        if not text:
            continue

        # Only operations after this span can draw over it.
        later = drawings[span["seqno"] + 1 :]
        values.append((text, bounds, coverage(bounds, later)))

    return values


def name_candidates(page: pymupdf.Page, label: pymupdf.Rect) -> tuple[list[str], bool]:
    """Return the names on the row and whether the last one is hidden as well."""
    values = row_values(page, label)
    for text, _, coverage_type in values:
        log.info("Section 1.1 | candidate=%r coverage=%s", text, coverage_type)

    if not values:
        raise ValueError("No trade-name candidates in section 1.1")

    if any(hidden == "partial" for _, _, hidden in values):
        raise ValueError("Trade name may be partially covered")

    # A PDF can draw the old name, a white rectangle, then the new name.
    # Accept a later value only if it was drawn over a fully hidden one.
    # Two visible values could be separate columns, e.g. a name and an
    # article number. Drawing order alone cannot tell them apart.
    for previous, current in pairwise(values):
        _, previous_bounds, previous_hidden = previous
        _, current_bounds, _ = current

        if previous_hidden != "full":
            raise ValueError("Several visible values on the name row")
        if not previous_bounds.intersects(current_bounds):
            raise ValueError("Separate values on the name row")

    names = [text for text, _, _ in values]
    last_hidden = values[-1][2] == "full"

    return names, last_hidden


def render_name_row(page: pymupdf.Page, label: pymupdf.Rect) -> bytes:
    # Include the label and a little padding so its edges are readable.
    crop = pymupdf.Rect(label.x0 - 3, label.y0 - 2, page.rect.width, label.y1 + 2)
    return page.get_pixmap(clip=crop, dpi=240).tobytes("png")


def render_header(page: pymupdf.Page) -> bytes:
    """Render the top of the page down to heading 1.1, where the dates are."""
    for text, box in text_lines(page):
        if PRODUCT_IDENTIFIER.match(text):
            crop = pymupdf.Rect(0, 0, page.rect.width, box.y0)
            return page.get_pixmap(clip=crop, dpi=240).tobytes("png")

    raise ValueError("Could not locate heading 1.1")
