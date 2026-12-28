# Parse and extract

Both work on a document directly, without storing it. `parse` returns its text, `extract`
returns the fields you describe.

Snippets assume a `client` opened with `with LightOn() as client:`.

- [Parse](#parse)
- [Extract](#extract)
- [Large documents: async jobs](#large-documents-async-jobs)

## Parse

Pass a local `path` or a public `url`:

```python
doc = client.parse(path="report.pdf")
for page in doc.result.pages:
    print(page.index, page.markdown)
```

`grounding=True` adds each page's layout, in reading order:

```python
doc = client.parse(path="report.pdf", grounding=True)
for block in doc.result.pages[0].blocks or []:
    print(block.type, (block.top_left_x, block.top_left_y), block.content[:40])
```

- `type` is `title`, `text`, `table`, `chart`, `image` and so on.
- Coordinates run from 0 to 1000 across the page, from its top left corner.
- Charts come back as HTML tables of their data, images as short descriptions.
- The response more than doubles in size, since each page's text comes back twice.

## Extract

Pass a schema and one source: a local `path`, a public `url`, or a `file` you already
ingested, which saves uploading it again.

```python
from pydantic import BaseModel, Field


class Person(BaseModel):
    last_name: str = Field(description="Family name, as written in the document.")
    role: str | None = Field(None, description="Role if stated, e.g. 'sender'.")


class Letter(BaseModel):
    people: list[Person] = Field(description="Every person named in the letter.")
    subject: str | None = Field(None, description="Subject line, null if absent.")


resp = client.extract(schema=Letter, path="letter.pdf")
for row in resp.result.data:                   # one object per page
    print(row)

client.extract(schema=Letter, file=1234)       # a File object or its id
```

- **Write good descriptions.** They are sent to the model and steer the extraction.
- **Make a field optional** (`X | None`) when some pages won't have it.
- Nested models, lists, dates and `Literal` choices work. The API refuses a choice between
  types, such as `Person | list[str]`.
- A schema can have up to 10 fields in total, counting those of nested models.

A JSON Schema dict works too. It is checked before the request goes out, and a malformed
one raises `jsonschema.SchemaError`:

```python
client.extract(
    url="https://example.com/invoice.pdf",
    schema={
        "type": "object",
        "properties": {
            "total": {"type": "number"},
            "currency": {"type": ["string", "null"]},
        },
        "required": ["total"],
    },
)
```

To see the schema the SDK sends for a model:

```python
from lighton.utils import convert_pydantic_to_response_format_json

print(convert_pydantic_to_response_format_json(Letter))
```

## Large documents: async jobs

A large document can time out. Queue it with `mode=ExecMode.ASYNC`, and let `wait=True`
do the polling:

```python
from lighton import ExecMode

job = client.extract(schema=Letter, path="big.pdf", mode=ExecMode.ASYNC, wait=True)
print(job.result.data)

job = client.parse(path="big.pdf", mode=ExecMode.ASYNC).wait(timeout=1800, poll=5)
print(len(job.result.pages))
```

Both raise `TimeoutError` past `timeout` (300 seconds by default) and `LightOnError` if
the job fails. `wait=True` without `ExecMode.ASYNC` is a `ValueError`.

Poll yourself to show progress:

```python
import time

job = client.extract(schema=Letter, path="big.pdf", mode=ExecMode.ASYNC)
while not job.poll().done:
    if job.progress:
        print(f"{job.progress.percentage}%")
    time.sleep(2)
if not job.succeeded:
    raise RuntimeError(f"job {job.id} ended as {job.status}")
```

`poll()` updates the job in place and returns it. `done` means finished either way, `succeeded` means it worked. On a failed `parse` job,
`job.error.message` says why.
