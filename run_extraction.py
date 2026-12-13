"""Run SDS extraction on a PDF or a directory and write one CSV row per file."""

import argparse
import csv
import logging
import platform
import sys
from datetime import datetime
from pathlib import Path

import pymupdf

import llm
from extract import extract_pdf

log = logging.getLogger(__name__)
COLUMNS = ["source_file", "trade_name", "revision_date", "hazard_statements", "error"]


def collect_pdfs(source: str) -> list[Path]:
    """Return the PDFs to process from a file or directory argument."""
    path = Path(source)

    if path.is_file() and path.suffix.lower() == ".pdf":
        return [path]

    if not path.is_dir():
        raise argparse.ArgumentTypeError("Expected a PDF or a directory of PDFs")

    files = [p for p in path.iterdir() if p.is_file() and p.suffix.lower() == ".pdf"]
    if not files:
        raise argparse.ArgumentTypeError(f"No PDF files found in {path}")

    return sorted(files)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)

    parser.add_argument(
        "files", metavar="input", type=collect_pdfs, nargs="?", default="input"
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("output/products.csv"),
    )
    parser.add_argument(
        "--llm",
        choices=["off", "auto", "on"],
        default="auto",
        help=(
            "Use Ollama for names and dates. Default: auto (fallback only). "
            "Use off for rules alone or on to also check clear results."
        ),
    )

    args = parser.parse_args()
    if args.output.suffix.lower() != ".csv":
        parser.error("The output must be a .csv file")

    return args


def setup_logging(mode: str) -> None:
    log_path = Path("logs") / f"{datetime.now():%Y%m%d-%H%M%S}-{mode}.log"
    log_path.parent.mkdir(exist_ok=True)

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        handlers=[
            logging.FileHandler(log_path, encoding="utf-8"),
            logging.StreamHandler(),
        ],
    )
    logging.getLogger("httpx").setLevel(logging.WARNING)

    log.info(
        "Python %s | PyMuPDF %s | llm=%s",
        platform.python_version(),
        pymupdf.__version__,
        mode,
    )
    if mode != "off":
        log.info("Configured model=%s settings=%s think=False", llm.MODEL, llm.SETTINGS)


def run(files: list[Path], mode: str, output: Path) -> int:
    """Write all rows and return the number of files with errors."""
    output.parent.mkdir(parents=True, exist_ok=True)
    failures = 0

    with output.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=COLUMNS)
        writer.writeheader()

        for path in files:
            log.info("Reading %s", path.name)

            try:
                row = extract_pdf(path, mode)
            except Exception as exc:
                # A damaged PDF still gets a row and the run continues.
                log.exception("Cannot read %s", path.name)
                row = {"source_file": path.name, "error": f"PDF: {exc}"}

            writer.writerow(row)

            if row["error"]:
                failures += 1
                log.warning("%s | %s", path.name, row["error"])
            else:
                log.info("%s | ok", path.name)

    log.info(
        "Finished | files=%d errors=%d output=%s", len(files), failures, output.name
    )

    return failures


def main() -> int:
    args = parse_args()
    setup_logging(args.llm)

    failures = run(args.files, args.llm, args.output)
    return 1 if failures else 0


if __name__ == "__main__":
    # Pass a partial batch's failure status back to the calling process.
    sys.exit(main())
