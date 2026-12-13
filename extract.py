"""Extract each SDS field independently so a failure preserves the other values."""

import logging
import re
from datetime import datetime
from pathlib import Path

import pymupdf

import llm
import reader

log = logging.getLogger(__name__)

# Regex matching a date, accepting day-first dates such as 21-7-2026. 
DATE = r"\b\d{1,2}[./-]\d{1,2}[./-]\d{4}\b"
# Matching revision labels. [ \t] keeps the label and date on one line
# to account for column formatting.
REVISION = re.compile(
    r"\b(?:revision date|date of revision|revisiedatum|herzien op|datum herziening)"
    rf"[ \t]*:?[ \t]*({DATE})",
    re.IGNORECASE,
)

# Harazrd code matching. Allow a gap in "H 225" or "EUH-066". Capture 
# suffixes so that H361f cannot silently turn into H361 or disappear 
# from a list of other codes.
HAZARD = re.compile(r"\b(EUH|H)[ \t-]*(\d{3})([A-Za-z]*)\b")

# "Not applicable" elsewhere in 2.2 might refer to a pictogram or signal word.
NO_STATEMENTS = re.compile(
    r"(?:gevarenaanduidingen|hazard statements?)\s*(?:\(CLP\))?\s*:?\s*"
    r"(?:niet van toepassing|not applicable)\b",
    re.IGNORECASE,
)


def trade_name(page: pymupdf.Page, mode: str) -> str:
    """Read the visible value beside the name label in section 1.1."""
    label = reader.find_name_label(page)
    names, covered = reader.name_candidates(page, label)

    # A final image can contain a different name from the text beneath it.
    if covered:
        # A model can pick the only option even when it is visibly wrong.
        # Never reinstate a lone hidden value as the product name.
        if len(set(names)) == 1:
            raise ValueError("The only trade name in the text is covered")
        if mode == "off":
            raise ValueError("Trade name may be covered and model use is off")
        log.info("Section 1.1 | final name covered")

        return llm.choose("trade name", reader.render_name_row(page, label), names)

    # The reader has checked that every earlier value was covered.
    name = names[-1]
    if len(names) == 1:
        log.info("Section 1.1 | single trade name | %r", name)
    else:
        log.info("Section 1.1 | Picked last name in drawing order | %r", name)

    if mode == "on":
        choice = llm.choose("trade name", reader.render_name_row(page, label), names)
        if choice != name:
            raise ValueError(
                f"Visible name {name!r} conflicts with model choice {choice!r}"
            )

    return name


def parse_date(value: str) -> str:
    """Validate the calendar date and return dd/mm/yyyy."""
    normalized = value.replace(".", "/").replace("-", "/")

    try:
        date = datetime.strptime(normalized, "%d/%m/%Y")
    except ValueError as exc:
        raise ValueError(f"Invalid revision date {value}") from exc

    return date.strftime("%d/%m/%Y")


def revision_date(page: pymupdf.Page, mode: str) -> str:
    """Read the labelled revision date from the first-page header."""
    text = page.get_text()

    heading = reader.PRODUCT_IDENTIFIER.search(text)
    if not heading:
        raise ValueError("Cannot locate the end of the header")

    header = text[: heading.start()]
    dates = {parse_date(value) for value in REVISION.findall(header)}

    # Duplicate dates are fine, conflicts are not.
    if len(dates) > 1:
        raise ValueError("Conflicting revision dates in the header")

    labelled = dates.pop() if dates else None
    if labelled:
        log.info("Header | labelled revision date | %s", labelled)

        if mode != "on":
            return labelled
    elif mode == "off":
        raise ValueError("No labelled revision date in the header")

    # Without a label, let the model choose between the header's dates. It
    # tends to accept a lone option even when wrong, so one date needs review.
    candidates = list(dict.fromkeys(re.findall(DATE, header)))
    if not labelled and len(candidates) < 2:
        raise ValueError("No revision date label and fewer than two dates in the header")

    choice = llm.choose("revision date", reader.render_header(page), candidates)
    selected = parse_date(choice)

    if labelled and selected != labelled:
        raise ValueError(
            f"Labelled date {labelled} conflicts with model choice {selected}"
        )

    return selected


def hazard_codes(document: pymupdf.Document) -> list[str]:
    """Collect mixture codes from section 2.2, including supplemental EUH codes."""
    # A page break can separate the H and EUH statements. Keep newlines so
    # a heading at the top of the next page still matches the anchored regex.
    text = "\n".join(page.get_text() for page in document)

    start = reader.LABEL_ELEMENTS.search(text)
    if not start:
        raise ValueError("Missing section 2.2 heading")

    end = reader.OTHER_HAZARDS.search(text, start.end())
    if not end:
        raise ValueError("Missing section 2.3 heading")

    section = text[start.end() : end.start()]
    codes = []

    for prefix, digits, suffix in HAZARD.findall(section):
        code = prefix + digits
        if suffix:
            raise ValueError(f"Unsupported hazard code format: {code}{suffix}")
        if code not in codes:
            codes.append(code)

    if not codes and not NO_STATEMENTS.search(section):
        raise ValueError("No explicit hazard codes or indication of non-applicability")

    log.info("Section 2.2 | codes=%s", codes)

    return codes


def extract_pdf(path: Path, mode: str = "auto") -> dict:
    """Build one CSV row. A failed field stays empty and gets a reason."""
    row = {
        "source_file": path.name,
        "trade_name": "",
        "revision_date": "",
        "hazard_statements": "",
    }
    errors = []

    with pymupdf.open(path) as document:
        first_page = document[0]

        try:
            row["trade_name"] = trade_name(first_page, mode)
        except ValueError as exc:
            errors.append(f"trade_name: {exc}")

        try:
            row["revision_date"] = revision_date(first_page, mode)
        except ValueError as exc:
            errors.append(f"revision_date: {exc}")

        try:
            row["hazard_statements"] = ", ".join(hazard_codes(document))
        except ValueError as exc:
            errors.append(f"hazard_statements: {exc}")

    row["error"] = " | ".join(errors)

    return row
