"""Ask questions about a folder of contracts, from your terminal.

    uv run examples/contract_qa.py ./contracts

The first run creates a workspace and uploads every PDF. Later runs reuse it.
Each question stands alone: `ask` doesn't remember the previous one.
"""

import argparse
from pathlib import Path

from lighton import LightOn, SourcesEvent, TokenEvent, Workspace


def open_workspace(client: LightOn, name: str, folder: Path) -> Workspace:
    """Reuse the workspace called `name`, or create it from the PDFs in `folder`."""
    ws = next((w for w in Workspace.list(client) if w.name == name), None)
    if ws is not None and ws.files_count:
        return ws

    pdfs = sorted(folder.rglob("*.pdf"))
    if not pdfs:
        raise SystemExit(f"no PDF in {folder}")
    ws = ws or Workspace(name=name).create(client)
    print(f"Ingesting {len(pdfs)} file(s)...")
    batch = ws.ingest_many([*pdfs], wait=True, ignore_errors=True, timeout=900)
    for fail in batch.failed:
        print(f"  skipped {fail.source}: {fail.error}")
    return ws


def answer(client: LightOn, ws: Workspace, question: str) -> None:
    """Print the answer as it is written, then the pages it relied on."""
    sources: list[str] = []
    for event in client.ask(question, workspaces=[ws], stream=True):
        if isinstance(event, SourcesEvent):
            sources = [
                f"{r.source.title} p.{r.source.page_start}" for r in event.results
            ]
        elif isinstance(event, TokenEvent):
            print(event.text, end="", flush=True)
    print("\n\nSources:", ", ".join(dict.fromkeys(sources)) or "none")


def main() -> None:
    parser = argparse.ArgumentParser(description="Ask questions about your contracts.")
    parser.add_argument("folder", type=Path, help="folder of PDFs to ingest")
    parser.add_argument("--workspace", default="Contract Q&A", help="workspace name")
    args = parser.parse_args()

    with LightOn() as client:
        ws = open_workspace(client, args.workspace, args.folder)
        while question := input("\nQuestion (empty to quit): ").strip():
            answer(client, ws, question)


if __name__ == "__main__":
    main()
