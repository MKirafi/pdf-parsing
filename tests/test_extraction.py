"""Verify the supplied sheets and deliberately ambiguous examples without a server."""

import csv
import logging
from pathlib import Path
from unittest.mock import patch

import pymupdf
import pytest

from extract import extract_pdf, hazard_codes, revision_date, trade_name
from run_extraction import run

ROOT = Path(__file__).resolve().parents[1]
INPUT = ROOT / "input"
FIXTURES = ROOT / "tests" / "fixtures"

# Transcribed from the rendered pages, including Bison's EUH066 on page two.
SAMPLES = [
    (
        "assSDS-120636860.pdf",
        "GRF SILICONE S-200 TR CQ 300ML*12 L001",
        "15/07/2026",
        "EUH208, EUH210",
    ),
    (
        "assSDS-123006278.pdf",
        "Kroon-Oil Fuel Optimix 2T",
        "21/07/2026",
        "H224, H304, H315, H336, H411",
    ),
    (
        "assSDS-128374293.pdf",
        "BIS CONTACT KIT TR BD 100ML*6 NLFR",
        "20/04/2026",
        "H225, H319, H336, EUH066",
    ),
]


@pytest.mark.parametrize("filename,name,date,codes", SAMPLES)
def test_supplied_documents(filename, name, date, codes):
    with patch("llm.choose") as model:
        row = extract_pdf(INPUT / filename)
        model.assert_not_called()

    assert row == {
        "source_file": filename,
        "trade_name": name,
        "revision_date": date,
        "hazard_statements": codes,
        "error": "",
    }


def test_overlay_log_includes_both_names_and_coverage(caplog):
    with caplog.at_level(logging.INFO):
        extract_pdf(INPUT / SAMPLES[0][0])
    assert "candidate='Super Silicone Kitchen' coverage=full" in caplog.text
    assert f"candidate='{SAMPLES[0][1]}' coverage=none" in caplog.text


@pytest.mark.parametrize("filename", ["numbers-in-body.pdf", "invisible-text.pdf"])
def test_layout_variations(filename):
    row = extract_pdf(FIXTURES / filename, "off")
    assert row["trade_name"] == "Mareva Finish 24"
    assert row["hazard_statements"] == "H315, EUH066"
    assert row["error"] == ""


@pytest.mark.parametrize(
    "filename,field,reason",
    [
        ("two-columns.pdf", "trade_name", "Several visible values"),
        ("invalid-date.pdf", "revision_date", "Invalid revision date"),
        ("conflicting-dates.pdf", "revision_date", "Conflicting revision dates"),
        ("broken-boundary.pdf", "hazard_statements", "Missing section 2.3"),
        ("statement-without-code.pdf", "hazard_statements", "No explicit hazard codes"),
    ],
)
def test_one_failed_field_keeps_the_others(filename, field, reason):
    row = extract_pdf(FIXTURES / filename, "off")
    assert row[field] == ""
    assert row["error"].startswith(f"{field}: {reason}")
    assert sum(not value for value in row.values()) == 1


def test_scan_has_no_extractable_fields():
    row = extract_pdf(FIXTURES / "scan.pdf", "off")
    for field in ("trade_name", "revision_date", "hazard_statements"):
        assert row[field] == ""
        assert field in row["error"]


def test_inline_ufi_is_excluded():
    with pymupdf.open() as document:
        page = document.new_page()
        page.insert_text(
            (50, 50), "1.1 Product identifier\nTrade name: Oil 2T UFI: ABCD\n1.2 Uses"
        )
        assert trade_name(page, "off") == "Oil 2T"


def test_a_partial_mask_does_not_count_as_a_replacement():
    with pymupdf.open(FIXTURES / "numbers-in-body.pdf") as document:
        page = document[0]
        page.draw_rect((230, 153, 339, 171), color=None, fill=(1, 1, 1))
        with pytest.raises(ValueError, match="partially covered"):
            trade_name(page, "off")


@pytest.mark.parametrize("label", ["Revision date", "Date of revision", "Revisiedatum"])
def test_day_first_revision_date(label):
    with pymupdf.open() as document:
        page = document.new_page()
        page.insert_text((50, 50), f"{label}: 1/2/2026\n1.1 Product identifier")
        assert revision_date(page, "off") == "01/02/2026"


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


def test_forced_check_flags_disagreement_with_a_labelled_revision():
    with pymupdf.open() as document, patch("llm.choose") as model:
        page = document.new_page()
        page.insert_text(
            (50, 50),
            "Revision date: 20/05/2026\nValid until: 30/06/2027\n1.1 Product identifier",
        )
        model.return_value = "30/06/2027"
        with pytest.raises(ValueError, match="conflicts"):
            revision_date(page, "on")
        assert model.call_args.args[2] == ["20/05/2026", "30/06/2027"]


def test_batch_continues_after_a_damaged_pdf(tmp_path):
    broken = tmp_path / "unreadable.pdf"
    broken.write_bytes(b"invalid")
    output = tmp_path / "products.csv"
    assert run([broken, INPUT / SAMPLES[0][0]], "off", output) == 1

    with output.open(encoding="utf-8", newline="") as stream:
        failed, valid = csv.DictReader(stream)
    assert failed["error"].startswith("PDF:")
    assert valid["hazard_statements"] == "EUH208, EUH210"
    assert valid["error"] == ""
