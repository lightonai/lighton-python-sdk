"""Turn a folder of invoices into a CSV. Nothing is stored on the platform.

    uv run examples/invoices_to_csv.py ./invoices invoices.csv

To extract something else, change the fields of `Invoice`: their descriptions are the
instructions the model follows.
"""

import argparse
import csv
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from pydantic import BaseModel, Field

from lighton import ExecMode, LightOn
from lighton.exceptions import LightOnError


class Invoice(BaseModel):
    # Every field is optional: a page that doesn't show it must be able to say so.
    supplier: str | None = Field(None, description="Company issuing the invoice.")
    number: str | None = Field(None, description="Invoice number, as written.")
    issued_on: str | None = Field(None, description="Issue date, as YYYY-MM-DD.")
    total: float | None = Field(None, description="Total due, taxes included.")
    currency: str | None = Field(None, description="ISO 4217 code, e.g. EUR.")


def read_invoice(client: LightOn, path: Path) -> dict[str, object]:
    """Extract one invoice, merging its pages into a single row."""
    # Async so a long scan can't time out; wait=True still returns the finished job.
    job = client.extract(
        Invoice, path=path, mode=ExecMode.ASYNC, wait=True, timeout=900
    )
    pages = (job.result.data if job.result else None) or []
    # One object per page: keep the first value found for each field.
    return {
        name: next((p[name] for p in pages if p.get(name) is not None), None)
        for name in Invoice.model_fields
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Extract invoices into a CSV.")
    parser.add_argument("folder", type=Path, help="folder of PDF invoices")
    parser.add_argument("output", type=Path, help="CSV file to write")
    args = parser.parse_args()

    paths = sorted(args.folder.rglob("*.pdf"))
    failed = 0
    with (
        LightOn() as client,
        ThreadPoolExecutor(max_workers=4) as pool,
        args.output.open("w", newline="") as out,
    ):
        writer = csv.DictWriter(out, ["file", *Invoice.model_fields])
        writer.writeheader()
        jobs = {path: pool.submit(read_invoice, client, path) for path in paths}
        for path, job in jobs.items():
            try:
                writer.writerow({"file": path.name, **job.result()})
            except (LightOnError, TimeoutError) as e:
                failed += 1
                print(f"{path.name}: {e}", file=sys.stderr)

    print(f"{len(paths) - failed} invoice(s) in {args.output}, {failed} failed")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
