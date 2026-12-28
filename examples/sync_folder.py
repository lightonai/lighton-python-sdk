"""Mirror a local folder into a workspace. Run it nightly from cron.

    uv run examples/sync_folder.py ./policies 42 --dry-run
    uv run examples/sync_folder.py ./policies 42

New files are uploaded, changed ones replaced (they keep their id, tags and content
types), and removed ones deleted. Each document remembers its path and a hash of its
content in `external_metadata`, so there is no local state to keep.

Only documents uploaded by this script are ever touched. Sync one folder per workspace:
a second one would delete the files of the first.
"""

import argparse
import hashlib
from pathlib import Path

from lighton import ExternalMetadata, File, LightOn, Workspace

SOURCE = "folder-sync"  # marks the documents this script owns
SUFFIXES = {".pdf", ".docx", ".pptx", ".xlsx", ".md", ".txt", ".html"}


def metadata(key: str, path: Path) -> ExternalMetadata:
    """What identifies a document: its path, and a hash of its content."""
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    return ExternalMetadata(
        external_id=key, doc_type=SOURCE, additional_metadata={"sha256": digest}
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Mirror a folder into a workspace.")
    parser.add_argument("folder", type=Path)
    parser.add_argument("workspace_id", type=int)
    parser.add_argument("--dry-run", action="store_true", help="only print the plan")
    args = parser.parse_args()

    local = {
        path.relative_to(args.folder).as_posix(): path
        for path in args.folder.rglob("*")
        if path.is_file() and path.suffix.lower() in SUFFIXES
    }
    if not local:  # an unmounted drive must not empty the workspace
        raise SystemExit(f"no document in {args.folder}, nothing done")
    wanted = {key: metadata(key, path) for key, path in local.items()}

    with LightOn() as client:
        ws = Workspace.get(client, args.workspace_id)
        docs = File.list(client, workspace_id=ws.id)
        if len(docs) != ws.files_count:  # can lag behind recent uploads
            raise SystemExit(
                f"listed {len(docs)} of {ws.files_count} files, retry in a minute"
            )
        remote = {
            doc.external_metadata.external_id: doc
            for doc in docs
            if doc.external_metadata and doc.external_metadata.doc_type == SOURCE
        }

        new = sorted(wanted.keys() - remote.keys())
        removed = sorted(key for key in remote if key not in wanted)
        changed = sorted(
            key
            for key in wanted.keys() & remote.keys()
            if remote[key].external_metadata != wanted[key]
        )
        print(f"{len(new)} new, {len(changed)} changed, {len(removed)} removed")
        for sign, keys in (("+", new), ("~", changed), ("-", removed)):
            for key in keys:
                print(f"  {sign} {key}")
        if args.dry_run:
            return

        batch = ws.ingest_many(
            [File(path=local[key], external_metadata=wanted[key]) for key in new],
            wait=True,
            ignore_errors=True,
            timeout=900,
        )
        for key in changed:
            # Content first: if this stops midway, the old hash makes the next run retry.
            remote[key].replace(local[key], wait=True, timeout=900)
            remote[key].save(external_metadata=wanted[key])
        File.delete_many(client, [remote[key] for key in removed])

        for fail in batch.failed:
            print(f"failed: {fail.source}: {fail.error}")
        raise SystemExit(1 if batch.failed else 0)


if __name__ == "__main__":
    main()
