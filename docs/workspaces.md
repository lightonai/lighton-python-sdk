# Workspaces

Workspaces hold your documents, and scope what `ask` and `search` look at.

Snippets assume a `client` opened with `with LightOn() as client:`.

```python
from lighton import Workspace

ws = Workspace(name="Legal", description="Contracts and NDAs").create(client)
ws.name = "Legal EU"
ws.save()
ws.refresh()                                   # re-read it from the API

ws = Workspace.get(client, 42)
for w in Workspace.list(client):
    print(w.id, w.name, w.files_count)

ws.delete()
```

To add documents, see [Ingestion and files](ingestion.md).

## Read-only fields

Some fields come back from `list()` only, others from `get()` and `refresh()` only. A
field the call doesn't return stays as it was, `None` on a new object.

| Field | `list()` | `get()` | What it tells you |
|---|---|---|---|
| `files_count` | Yes | Yes | Number of files |
| `user_role` | Yes | Yes | Your role: owner, editor, viewer, or `None` |
| `sync` | Yes | Yes | The connected source, `None` for direct uploads |
| `taxonomy` | Yes | | How much is [classified](content-types.md), and under what |
| `imports_count` | Yes | | Number of synced sources |
| `imports` | | Yes | Each synced source |
| `members_count` | | Yes | Number of members, `None` if you can't list them |
| `user_permissions` | | Yes | What you may do here |

## Check what you may do

`user_permissions` includes the limits of a workspace-scoped API key. Check it instead
of catching a 403:

```python
from lighton import File

ws = Workspace.get(client, 42)
if ws.user_permissions and ws.user_permissions.can_upload_files:
    ws.ingest(File(path="report.pdf"))
```

## See what is classified

```python
for w in Workspace.list(client):
    if w.taxonomy:
        print(w.name, f"{w.taxonomy.classified_files_rate:.0%} classified")
        for root in w.taxonomy.root_content_types:
            print("  ", root.label, root.count)
```

## Follow a synced workspace

A workspace can sync from an external source such as SharePoint. The SDK reads its state,
it doesn't configure it.

```python
ws = Workspace.get(client, 42)
if ws.sync:
    print(ws.sync.datasource_type, ws.sync.last_status, ws.sync.failure_code)
for source in ws.imports or []:
    print(source.source_name, source.last_status, source.next_import_date)
```

- With several sources, `sync` sums them up and `imports` details each one.
- `failure_code` is set when you can fix the problem: rejected credentials, or a share or
  path that doesn't exist.
- `sync.credentials_rejected` means syncing has stopped until the credentials are
  replaced.
- For SMB shares, read `sync.walk.complete`, not `last_status`: a scan can take days, and
  reports "success" after every batch.
