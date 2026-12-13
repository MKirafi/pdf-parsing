"""Find the trade name beside its label in section 1.1."""

import re
from collections.abc import Iterator

import pymupdf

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


def name_on_row(page: pymupdf.Page, label: pymupdf.Rect) -> str:
    """Accept an unambiguous row with a single unobstructed name."""
    drawings = page.get_bboxlog()
    names = []

    for span in page.get_texttrace():
        if span["type"] == INVISIBLE_TEXT or span["opacity"] == 0:
            continue

        text, bounds = value_on_row(span, label)
        if not text:
            continue

        for kind, box in drawings[span["seqno"] + 1 :]:
            if kind in ("fill-image", "fill-path") and bounds.intersects(box):
                raise ValueError("Trade name may be covered")
        names.append(text)

    if len(names) != 1:
        raise ValueError("Expected one trade name on the row")
    return names[0]
