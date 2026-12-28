# Ask and search

`ask` writes an answer from your documents and returns its sources. `search` returns the
passages alone. Both look only at [ingested](ingestion.md) documents.

Snippets assume a `client` opened with `with LightOn() as client:`.

- [Choose where to look](#choose-where-to-look)
- [Choose the model](#choose-the-model)
- [Stream the answer](#stream-the-answer)
- [Get a structured answer](#get-a-structured-answer)
- [Tune the results](#tune-the-results)
- [Show where a result comes from](#show-where-a-result-comes-from)

## Choose where to look

These arguments work on both:

```python
client.search("termination clause", workspaces=[42])            # objects or ids
client.search("termination clause", tags=["contracts", 7])      # objects, ids or names
client.search("termination clause", files=[1234])               # objects or ids
client.search(
    "termination clause",
    content_type=["legal:contract"],
    attribute=["fiscal_year:2024|2025", "status:active"],
)
client.search("NDAs signed in France in 2024", scope=True)      # filters inferred for you
```

- `files` can't be combined with `workspaces` or `tags`.
- `tags` match documents carrying any of them.
- `content_type` matches any of the paths, and everything below them: `legal` also finds
  `legal:contract`. Wildcards work: `legal:contract*`, `*nda*`.
- `attribute` entries must all match. `|` means "or" inside one entry. Also `name` (has
  any value), `name:>value`, `name:prefix*` and `name:*text*`.
- `scope` infers `content_type` and `attribute` from the question, see
  [inferring filters](content-types.md#infer-the-filters-from-a-question).

## Choose the model

`ask` uses your organization's default model unless you name one:

```python
for m in client.list_generation_models():
    print(m.technical_name, m.description, "(default)" if m.is_default else "")

client.ask("What were Q4 revenues?", model="mistral-large-latest")
```

## Stream the answer

With `stream=True`, the sources arrive first, then the answer as it is written:

```python
from lighton import SourcesEvent, TokenEvent

for event in client.ask("What were Q4 revenues?", stream=True):
    if isinstance(event, SourcesEvent):
        print("grounded in", len(event.results), "passages")
    elif isinstance(event, TokenEvent):
        print(event.text, end="", flush=True)
```

A `DoneEvent` closes the stream. You can also switch on `event.type`: `"sources"`,
`"token"` or `"done"`.

- The request is sent when you start iterating, so that is where its errors surface.
- Iterate to the end or call `.close()`, to release the connection.
- If generation fails partway, a `StreamError` is raised: a cut answer never looks
  finished.

## Get a structured answer

Pass a pydantic model, or a JSON Schema describing an object. The answer comes back as
JSON text:

```python
from pydantic import BaseModel, Field


class Revenue(BaseModel):
    amount: float = Field(description="Revenue, in millions.")
    currency: str = Field(description="ISO 4217 code, e.g. 'EUR'.")


resp = client.ask("What were Q4 revenues?", schema=Revenue)
revenue = Revenue.model_validate_json(resp.answer)
```

It also works with `stream=True`: join the text of every `TokenEvent`, then parse it.

## Tune the results

```python
from lighton import RelevanceScoring, SearchMode

client.search(
    "termination clause",
    max_results=20,
    mode=SearchMode.vision,                    # match page images instead of text
    relevance_scoring=RelevanceScoring.none,
    include_image=True,                        # attach each page as a base64 image
)
```

`relevance_scoring` also applies to `ask`:

| Value | Effect |
|---|---|
| `scoring_and_filtering` (default) | Scores passages and drops the weak ones |
| `scoring_only` | Scores passages and returns them all |
| `none` | Skips scoring: fastest, `r.scores.relevance` is `None` |

`mode` and `include_image` are for `search` only.

## Show where a result comes from

`include_blocks=True`, on both, adds the layout blocks each passage was cut from, to
highlight them on the page:

```python
resp = client.search("termination clause", include_blocks=True)
for r in resp.results:
    for b in r.blocks or []:
        print(b.page_number, b.type, b.top_left_x, b.top_left_y, b.bottom_right_x, b.bottom_right_y)
```

Coordinates run from 0 to 1000 across the page, from its top left corner. `blocks` is
`None` for documents that weren't ingested with grounding.
