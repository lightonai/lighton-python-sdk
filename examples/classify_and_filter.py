"""Classify the documents of a workspace automatically, then search one kind only.

    uv run examples/classify_and_filter.py 42 "payment deadline" --kind letter

`extract` reads each document and picks its kind, language and date. They are saved as
content types and attributes, so any later `search` or `ask` can filter on them.

The taxonomy is shared by your whole company. To remove it:
`ContentType.undefine(client, "archive")`.
"""

import argparse
from datetime import date
from typing import Literal

from pydantic import BaseModel, Field, ValidationError

from lighton import (
    AttributeType,
    ContentType,
    ContentTypeAction,
    ExecMode,
    FacetAction,
    File,
    LightOn,
)

ROOT = "archive"
KINDS = {"contract": "Contract", "letter": "Letter", "report": "Report"}


class Classification(BaseModel):
    kind: Literal["contract", "letter", "report"] = Field(
        description="What the document is. Use report when nothing else fits."
    )
    language: Literal["en", "fr", "other"] = Field(description="Main language.")
    issued_on: str | None = Field(
        None, description="Date the document was issued, as YYYY-MM-DD; null if absent."
    )


def define_taxonomy(client: LightOn) -> None:
    """Create the content types. Safe to repeat: existing ones are left as they are."""
    ContentType.batch(
        client,
        [
            ContentTypeAction.define(ROOT, "Archive"),
            # Defined once on the root: every kind below inherits them.
            ContentTypeAction.define_attribute(
                ROOT, "language", AttributeType.select, choices=["en", "fr", "other"]
            ),
            ContentTypeAction.define_attribute(ROOT, "issued_on", AttributeType.date),
            *(
                ContentTypeAction.define(code, label, parent=ROOT)
                for code, label in KINDS.items()
            ),
        ],
    )


def as_iso_date(text: str | None) -> str | None:
    """The date if it is a real one: a model can answer "March 2024"."""
    try:
        return date.fromisoformat(text or "").isoformat()
    except ValueError:
        return None


def classify(client: LightOn, doc: File) -> str:
    """Read one document and save what it is. Returns its content type path."""
    job = client.extract(
        Classification, file=doc, mode=ExecMode.ASYNC, wait=True, timeout=900
    )
    pages = (job.result.data if job.result else None) or [{}]
    found = Classification.model_validate(pages[0])  # the first page says it best

    path = f"{ROOT}:{found.kind}"
    actions = [
        FacetAction.classify(path),
        FacetAction.set_attribute(path, "language", found.language),
    ]
    if issued_on := as_iso_date(found.issued_on):
        actions.append(FacetAction.set_attribute(path, "issued_on", issued_on))
    doc.batch_facets(actions)
    return path


def main() -> None:
    parser = argparse.ArgumentParser(description="Classify, then search one kind.")
    parser.add_argument("workspace_id", type=int)
    parser.add_argument("query")
    parser.add_argument("--kind", choices=KINDS, required=True)
    parser.add_argument("--language", choices=["en", "fr", "other"])
    args = parser.parse_args()

    with LightOn() as client:
        define_taxonomy(client)
        for doc in File.list(client, workspace_id=args.workspace_id):
            if doc.facets():
                continue  # already classified, by you or by a previous run
            try:
                print(f"{doc.title}: {classify(client, doc)}")
            except ValidationError as e:
                print(
                    f"{doc.title}: skipped, unusable answer ({e.error_count()} error)"
                )

        results = client.search(
            args.query,
            workspaces=[args.workspace_id],
            content_type=[f"{ROOT}:{args.kind}"],
            attribute=[f"language:{args.language}"] if args.language else None,
        ).results
        print(f"\n{len(results)} passage(s) among {args.kind}s:")
        for r in results:
            print(f"  {r.score:.2f}  {r.source.title} p.{r.source.page_start}")


if __name__ == "__main__":
    main()
