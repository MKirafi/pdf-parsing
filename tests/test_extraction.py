"""Verify the supplied sheets and deliberately ambiguous examples without a server."""

import csv
import json
import logging
from pathlib import Path
from unittest.mock import patch

import pymupdf
import pytest

from extract import extract_pdf, hazard_codes, revision_date, trade_name
from run_extraction import run

ROOT = Path(__file__).resolve().parents[1]
INPUT = ROOT / "input"
EXAMPLES = ROOT / "examples"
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
            trade_name(page, "auto")


@pytest.mark.parametrize("label", ["Revision date", "Date of revision", "Revisiedatum"])
def test_day_first_revision_date(label):
    with pymupdf.open() as document:
        page = document.new_page()
        page.insert_text((50, 50), f"{label}: 1/2/2026\n1.1 Product identifier")
        assert revision_date(page, "off") == "01/02/2026"


def test_a_single_unlabelled_date_needs_review_without_inference():
    with pymupdf.open() as document, patch("llm.choose") as model:
        page = document.new_page()
        page.insert_text((50, 50), "Print date: 1/2/2026\n1.1 Product identifier")
        with pytest.raises(ValueError, match="fewer than two dates"):
            revision_date(page, "auto")
        model.assert_not_called()


def test_table_headings_do_not_attach_to_the_next_row():
    with pymupdf.open() as document, patch("llm.choose") as model:
        page = document.new_page()
        page.insert_text(
            (50, 50),
            "Revision date    Print date\n20/05/2026       01/06/2026\n1.1 Product identifier",
        )
        model.return_value = "20/05/2026"
        assert revision_date(page, "auto") == "20/05/2026"
        assert model.call_args.args[2] == ["20/05/2026", "01/06/2026"]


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


@pytest.mark.parametrize(
    "filename,field,choice,expected",
    [
        ("table-date.pdf", "revision_date", "A", "20/05/2026"),
        ("semantic-date.pdf", "revision_date", "C", "14/05/2026"),
        ("image-fallback.pdf", "trade_name", "A", "Mareva Finish 24"),
    ],
)
def test_auto_uses_the_model_only_for_the_unclear_field(
    filename, field, choice, expected
):
    path = EXAMPLES / filename
    assert extract_pdf(path, "off")[field] == ""

    # Stub only the transport. The real crop, prompt, schema and ID lookup run.
    with patch("ollama.Client") as client:
        chat = client.return_value.__enter__.return_value.chat
        chat.return_value.message.content = json.dumps({"choice": choice})
        row = extract_pdf(path)

    chat.assert_called_once()
    request = chat.call_args.kwargs
    assert request["messages"][0]["images"][0].startswith(b"\x89PNG")
    assert "NONE" in request["format"]["properties"]["choice"]["enum"]
    assert row[field] == expected
    assert row["error"] == ""


def test_a_lone_covered_candidate_is_never_reinstated():
    with patch("llm.choose") as model:
        row = extract_pdf(EXAMPLES / "missing-candidate.pdf")
        model.assert_not_called()

    assert row["trade_name"] == ""
    assert "covered" in row["error"]


@pytest.mark.parametrize("reply", ['{"choice":"NONE"}', '{"choice":"Z"}', "invalid"])
def test_unusable_model_answers_leave_the_field_empty(reply):
    with patch("ollama.Client") as client:
        chat = client.return_value.__enter__.return_value.chat
        chat.return_value.message.content = reply
        row = extract_pdf(EXAMPLES / "image-fallback.pdf")

    assert row["trade_name"] == ""
    assert row["error"].startswith("trade_name:")
    assert row["revision_date"] == "14/05/2026"


def test_model_failure_is_logged_and_keeps_other_fields(caplog):
    with patch("ollama.Client") as client:
        client.side_effect = TimeoutError("timed out")
        with caplog.at_level(logging.INFO):
            row = extract_pdf(EXAMPLES / "image-fallback.pdf")

    assert row["error"] == "trade_name: Ollama request failed (TimeoutError)"
    assert row["revision_date"] == "14/05/2026"
    assert "TimeoutError: timed out" in caplog.text
    assert "elapsed=" in caplog.text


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
