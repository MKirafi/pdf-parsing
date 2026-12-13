import pymupdf
import pytest

from extract import hazard_codes, revision_date, trade_name


def test_inline_ufi_is_excluded():
    with pymupdf.open() as document:
        page = document.new_page()
        page.insert_text(
            (50, 50), "1.1 Product identifier\nTrade name: Oil 2T UFI: ABCD\n1.2 Uses"
        )
        assert trade_name(page) == "Oil 2T"


@pytest.mark.parametrize("label", ["Revision date", "Date of revision", "Revisiedatum"])
def test_day_first_revision_date(label):
    with pymupdf.open() as document:
        page = document.new_page()
        page.insert_text((50, 50), f"{label}: 1/2/2026\n1.1 Product identifier")
        assert revision_date(page) == "01/02/2026"


@pytest.mark.parametrize(
    "statements,expected",
    [
        ("Not applicable", []),
        ("H300+H310 H300 EUH066 H3000 P101", ["H300", "H310", "EUH066"]),
        ("H225 H 315 EUH-066", ["H225", "H315", "EUH066"]),
    ],
)
def test_only_mixture_codes_in_document_order(statements, expected):
    with pymupdf.open() as document:
        page = document.new_page()
        text = f"2.2 Label elements\nHazard statements: {statements}\n2.3 Other hazards\nH400"
        page.insert_text((50, 50), text)
        assert hazard_codes(document) == expected


def test_unsupported_suffix_cannot_disappear_from_a_list():
    with pymupdf.open() as document:
        page = document.new_page()
        page.insert_text((50, 50), "2.2 Label elements\nH225 H361f\n2.3 Other hazards")
        with pytest.raises(ValueError, match="H361f"):
            hazard_codes(document)
