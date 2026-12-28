# Tags and content types

Two ways to narrow what `ask` and `search` look at:

- **Tags** are flat labels, for marks that cut across documents: `confidential`,
  `q4-review`.
- **Content types** say what a document *is*, with typed fields: an NDA, under French
  law, signed in 2024. They live in a tree shared by your whole company.

Snippets assume a `client` opened with `with LightOn() as client:` and a file,
`doc = File.get(client, 1234)`.

- [Tags](#tags)
- [Content types in three steps](#content-types-in-three-steps)
- [Infer the filters from a question](#infer-the-filters-from-a-question)
- [Build the taxonomy](#build-the-taxonomy)
- [Classify files](#classify-files)
- [Send many changes at once](#send-many-changes-at-once)

## Tags

```python
from lighton import Tag

contracts = Tag(name="contracts", description="Signed contracts").create(client)
for t in Tag.list(client):
    print(t.id, t.name, t.document_count)

doc.tag([contracts, 12, "urgent"])             # objects, ids or names
doc.untag(["urgent"])

client.search("indemnification", tags=["contracts"])
contracts.delete()
```

An unknown name raises `ValueError`. The API can't fetch a single tag, so `Tag.get()` and
`refresh()` raise `NotImplementedError`.

## Content types in three steps

```python
from lighton import AttributeType, ContentType

# 1. Describe the kind of document, once for the whole company
ContentType.define(client, "legal", "Legal")
nda = ContentType.define(client, "nda", "NDA", parent="legal")
ContentType.define_attribute(
    client, nda, "jurisdiction", AttributeType.select, choices=["FR", "US", "UK"]
)

# 2. Classify a document
doc.classify(nda)
doc.set_attribute(nda, "jurisdiction", "FR")

# 3. Search that kind only
client.search("termination clause", content_type=["legal:nda"], attribute=["jurisdiction:FR"])
```

A content type is named by its path (`legal:nda`), and every method also takes the
`ContentType` object. A document filed under `legal:nda` is found by
`content_type=["legal"]` too. The filter syntax is in
[Ask and search](ask-and-search.md#choose-where-to-look).

The [classification example](../examples/classify_and_filter.py) does all this
automatically, with `extract` picking the content type.

## Infer the filters from a question

When you don't know the paths, or the question comes from a user, let the API find the
filters:

```python
client.search("NDAs under French law", scope=True)
```

`scope=True` makes one extra request, and no LLM call. For better coverage, resolve the
scope with a model and pass it on:

```python
scope = ContentType.scope(client, "NDAs under French law", model="mistral-large-latest")
print(scope.filters())    # {'content_type': ['legal:nda'], 'attribute': ['jurisdiction:FR']}

client.ask("What are the termination terms?", scope=scope)
```

| `mode=` | How it works | Needs `model` |
|---|---|---|
| `ScopeMode.strict` (default, beta) | No LLM: fast and precise, misses paraphrases | No |
| `ScopeMode.moderate` (beta) | The model picks among likely values | Yes |
| `ScopeMode.advanced` (default with a `model`) | The model picks among every value: widest coverage, cost grows with your catalog | Yes |

[`list_generation_models()`](ask-and-search.md#choose-the-model) lists the models you can
name.

The filters only use values from documents you can read, and always match at least one
of them. If nothing is inferred, the search runs unfiltered. `scope.warnings` says why, for
instance:

- Your taxonomy has no content type below a root. Every mode needs one.
- `strict` and `moderate` need an index that the API builds in the few minutes after your
  company's first request. `advanced` doesn't.

`scope` can't be combined with `content_type` or `attribute`.

## Build the taxonomy

```python
for ct in ContentType.list(client, include_attributes=True):
    print(ct.path, [a.name for a in ct.attributes], len(ct.children))

for template in ContentType.templates(client):       # ready-made trees
    print(template.path, template.label)
ContentType.adopt(client, ["legal", "finance"])

audit = ContentType.define(client, "audit-report", "Audit Report", parent="finance")
ContentType.define_attribute(client, audit, "fiscal_year", AttributeType.number)

ContentType.undefine_attribute(client, audit, "fiscal_year")
ContentType.undefine(client, audit)                  # and everything below it
```

- Defining something that exists updates it, so `define()` also renames.
- Codes use lowercase letters, digits and hyphens (`audit-report`). Attribute names use
  snake_case (`fiscal_year`).
- Attribute names are unique across a tree. To share one between several types, define it
  on their parent: children inherit it.
- `choices` is required for `select` and `multi_select`.

## Classify files

```python
doc.classify("legal:nda")
doc.set_attribute("legal:nda", "jurisdiction", "FR")
doc.set_attribute("legal:nda", "signed_on", "2026-07-01")      # dates as YYYY-MM-DD

for facet in doc.facets():
    print(facet.path, {a.name: a.value for a in facet.attributes})

doc.clear_attribute("legal:nda", "jurisdiction")
doc.unclassify("legal:nda")
```

## Send many changes at once

Both sides have a batch call, up to 50 actions in one request. Actions take the same
arguments as the methods above. Batching a file's changes is also much faster, because
the document is reindexed once instead of after each change.

```python
from lighton import ContentTypeAction, FacetAction

ContentType.batch(client, [
    ContentTypeAction.define("legal", "Legal"),
    ContentTypeAction.define("nda", "NDA", parent="legal"),
    ContentTypeAction.define_attribute("legal:nda", "signed_on", AttributeType.date),
])

results = doc.batch_facets([
    FacetAction.classify("legal:nda"),
    FacetAction.set_attribute("legal:nda", "signed_on", "2026-07-01"),
])
print([r.status for r in results])             # one result per action, in order
```

A status is 201 (created), 200 (already done) or 204 (removed). `r.data` holds what was
created, `None` for a removal. The same list of actions can be applied to many files.

A batch stops at the first action the API refuses, and **keeps the ones before it**. The
error gives the position. Actions can be repeated safely, so fix that one and resend the
whole list:

```python
from lighton.exceptions import LightOnAPIError

actions = [FacetAction.classify("legal:nda")]
try:
    doc.batch_facets(actions)
except LightOnAPIError as e:
    print("failed at action", e.index, e)
```

More than 50 actions raises a `ValueError` before anything is sent. For an action the SDK
doesn't model yet, pass a raw dict.
