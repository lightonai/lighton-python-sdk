# Ingestion and files

`ask` and `search` only see documents ingested into a workspace. Uploading a file *is*
the ingestion: there is no separate job to track, the `File` carries its own `status`.

Snippets assume a `client` opened with `with LightOn() as client:` and a workspace,
`ws = Workspace.get(client, 42)`.

- [Upload one file](#upload-one-file)
- [Upload many files](#upload-many-files)
- [Find, rename, delete](#find-rename-delete)
- [Read a document back](#read-a-document-back)
- [Replace a document's content](#replace-a-documents-content)
- [Save tags and metadata](#save-tags-and-metadata)
- [External metadata](#external-metadata)

## Upload one file

```python
from lighton import File

f = ws.ingest(File(path="report.pdf"))         # returns at once, status "pending"
f.refresh()                                    # pending, parsing, embedding, embedded
f.wait()                                       # block until it is searchable

ws.ingest(File(path="other.pdf"), wait=True)   # upload and block, in one call
```

`wait_all([f1, f2, f3])` waits on several files at once.

## Upload many files

`ingest_many()` takes paths, `File` objects and glob patterns, mixed. Every path is
checked before the first upload starts.

```python
batch = ws.ingest_many(
    ["contracts/*.pdf", "reports/**/*.docx", File(path="extra.pdf")],
    wait=True,             # wait until each one is searchable
    ignore_errors=True,    # collect failures instead of raising on the first
)
print(len(batch.succeeded), "ok,", len(batch.failed), "failed")
for fail in batch.failed:
    print(fail.source, fail.error)
```

To follow progress, run it in the background:

```python
import time

from lighton import ExecMode

job = ws.ingest_many(["docs/**/*.pdf"], wait=True, mode=ExecMode.ASYNC)
while not job.done:
    p = job.poll()
    print(f"{p.uploaded}/{p.total} uploaded, {p.ingested} embedded, {p.failed} failed")
    time.sleep(2)
batch = job.wait()         # the same result as above
```

Uploads and status checks are paced under the API's rate limit for you, see
[rate limits](configuration.md#rate-limits).

## Find, rename, delete

```python
for doc in File.list(client, workspace_id=42):
    print(doc.id, doc.title, doc.status)

doc = File.get(client, 1234)
doc.title = "Q4 Report"
doc.save()
doc.delete()

File.delete_many(client, [12, 13, 14])         # File objects or ids, one request
```

`delete_many()` is all-or-nothing: one unknown id raises `NotFoundError` and nothing is
deleted. An empty list does nothing.

`get_by_name()` looks a file up by the name you uploaded, extension optional. Names
aren't unique, so it returns every match:

```python
docs = File.get_by_name(client, "report.pdf", workspace=42)
```

It matches `title`, not `filename`: the server renames stored files to keep them unique.

## Read a document back

```python
from pathlib import Path

from lighton import DownloadPurpose

Path("report.pdf").write_bytes(doc.download())
Path("render.pdf").write_bytes(doc.download(DownloadPurpose.rendered_pdf))

for page in doc.pages():                       # the text parsed at ingestion
    print(page.index, page.markdown)
```

- `download()` can return the `original`, `rendered_pdf` or `transcript` version, and
  falls back to the original when the document has no such version.
- `pages()` returns the same `Page` objects as [`parse`](parse-and-extract.md#parse).

Thumbnails (256x256 WebP) are generated separately from ingestion, so check that one is
ready. Fetching it too early raises `NotFoundError`.

```python
from lighton import ThumbnailStatus

doc.refresh()
if doc.thumbnail and doc.thumbnail.status is ThumbnailStatus.READY:
    Path("thumb.webp").write_bytes(doc.download_thumbnail())
```

## Replace a document's content

`replace()` swaps the content and re-ingests it. The document keeps its id, title, tags
and content types, and the new file can be of another type.

```python
doc.replace("report_v2.pdf", wait=True)
```

Until the new version starts processing, the old one stays served and `status` still
describes it. `wait()` accounts for that. If you poll yourself, check
`pending_reprocess` first:

```python
doc.replace("report_v2.pdf")
print(doc.pending_reprocess, doc.status)       # "update" "embedded": the old version
doc.wait()
print(doc.pending_reprocess, doc.status)       # None "embedded": the new one
```

## Save tags and metadata

`save()` writes `title`, plus the tags and metadata you pass explicitly. Anything you
leave out is untouched.

```python
doc.save(tags=["contracts", 7])                # replaces every tag
doc.save(tags=[])                              # removes them all
```

To add or remove a few tags, use [`tag()` and `untag()`](content-types.md#tags).
`filename` can't be changed.

## External metadata

Record where a document came from, to match it with its source later. The
[folder sync example](../examples/sync_folder.py) is built on this.

```python
from lighton import ExternalMetadata

doc = ws.ingest(File(
    path="incident.pdf",
    external_metadata=ExternalMetadata(
        external_id="JIRA-123",
        doc_type="incident",
        additional_metadata={"url": "https://jira/INC-123", "version": 3},
    ),
))
```

Updates always merge, including inside `additional_metadata`:

```python
doc.save(external_metadata=ExternalMetadata(doc_type="ticket"))   # the rest is kept
```

So you remove a value by blanking it, and some can't be removed:

| To remove | Pass |
|---|---|
| `doc_type` | `ExternalMetadata(doc_type="")` |
| One key of `additional_metadata` | `ExternalMetadata(additional_metadata={"version": None})` |
| `external_id` | Not possible, you can only overwrite it |
| The whole record | Not possible |

After `save()`, `doc.external_metadata` shows what the server kept.
