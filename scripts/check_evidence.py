"""Offline OCR audit. Does not write pilot data or call the core."""

import argparse
import json
from pathlib import Path

from document_service.evidence import render
from document_service.ocr import missing, recognize
from document_service.receive import inspect_file


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("pack", type=Path)
    parser.add_argument("--claim")
    args = parser.parse_args()
    root = (args.pack / "claims").resolve()
    rows = json.loads((args.pack / "claims_index.json").read_text(encoding="utf-8-sig"))
    claims = pages_seen = complete = provisional = 0
    for row in rows:
        key = row["claim_id"]
        if args.claim and key != args.claim:
            continue
        folder = (root / key).resolve()
        if folder.parent != root:
            raise ValueError("Invalid claim directory")
        pages = []
        for ordinal, name in enumerate(row["files"]):
            path = (folder / name).resolve()
            if path.parent != folder:
                raise ValueError("Invalid document path")
            data = path.read_bytes()
            _, count = inspect_file(data)
            for number in range(1, count + 1):
                with render(data, number) as image:
                    page = recognize(image, ordinal, number)
                pages.append(page)
                if review := page.get("amount_review"):
                    provisional += 1
                    print(
                        key,
                        "file",
                        ordinal + 1,
                        "page",
                        number,
                        "verify_ocr_amount",
                        review["original"],
                        "->",
                        review["candidate"],
                    )
        gaps = missing(pages)
        print(key, "pages", len(pages), "missing", gaps, flush=True)
        claims += 1
        pages_seen += len(pages)
        complete += int(not gaps)
    if not claims:
        raise ValueError("No matching claims")
    print(
        "claims",
        claims,
        "pages",
        pages_seen,
        "complete",
        complete,
        "provisional pages",
        provisional,
    )


if __name__ == "__main__":
    main()
