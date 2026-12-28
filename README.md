# LightOn Python SDK

[![PyPI](https://img.shields.io/pypi/v/lighton-sdk)](https://pypi.org/project/lighton-sdk/)
[![Tests](https://github.com/lightonai/lighton-python-sdk/actions/workflows/tests.yml/badge.svg)](https://github.com/lightonai/lighton-python-sdk/actions/workflows/tests.yml)
[![Python](https://img.shields.io/badge/python-3.11%20%7C%203.12%20%7C%203.13%20%7C%203.14-blue)](https://github.com/lightonai/lighton-python-sdk)
[![Docs](https://img.shields.io/badge/docs-developers.lighton.ai-blue)](https://developers.lighton.ai)

Seamlessly integrate state-of-the-art RAG directly into your software.

LightOn is a 🇪🇺 European AI lab building industrial-grade retrieval infrastructure. This
SDK wraps its API: ingest documents, search them, ask questions grounded in them, and
turn any file into Markdown or typed data.

![State-of-the-art RAG in 3 lines of code](https://raw.githubusercontent.com/lightonai/lighton-python-sdk/main/docs/images/lighton_sdk_banner.png)

## Quick start

Get an API key on [console.lighton.ai](https://console.lighton.ai), then:

```bash
uv add lighton-sdk          # or: pip install lighton-sdk
export LIGHTON_API_KEY="..."
```

```python
from lighton import LightOn, Workspace

with LightOn() as client:  # reads LIGHTON_API_KEY
    ws = Workspace(name="Docs").create(client)
    ws.ingest_many(["docs/**/*.pdf"], wait=True)  # blocks until searchable

    answer = client.ask("What were Q4 revenues?", workspaces=[ws])
    print(answer.answer)
```

The snippets below reuse this `client` and `ws`.

## Ingest

Documents live in workspaces. Uploading one is all it takes to make it searchable.

```python
from lighton import File

ws.ingest(File(path="report.pdf"), wait=True)
ws.ingest_many(["contracts/*.pdf", "reports/**/*.docx"], wait=True)
```

## Ask

An answer written by an LLM, with the passages it relied on.

```python
resp = client.ask("What are the termination terms?", workspaces=[ws])
print(resp.answer)
for r in resp.results:
    print(r.source.filename, r.score)
```

## Search

The ranked passages alone, to feed your own LLM or interface.

```python
for r in client.search("termination clause", workspaces=[ws], max_results=5).results:
    print(r.score, r.source.filename, r.content)
```

## Parse

Any PDF, Office file or image to Markdown, page by page. Nothing is stored.

```python
doc = client.parse(path="report.pdf")  # or url="https://..."
for page in doc.result.pages:
    print(page.index, page.markdown)
```

## Extract

Typed fields out of a document: describe them with a pydantic model.

```python
from pydantic import BaseModel, Field


class Invoice(BaseModel):
    supplier: str = Field(description="Company issuing the invoice.")
    total: float = Field(description="Total amount due, taxes included.")


resp = client.extract(schema=Invoice, path="invoice.pdf")
print(resp.result.data)  # one object per page
```

## Documentation

| Guide | What's inside |
|---|---|
| [Ingestion and files](https://github.com/lightonai/lighton-python-sdk/blob/main/docs/ingestion.md) | Bulk uploads, downloads, replacing content, external metadata |
| [Ask and search](https://github.com/lightonai/lighton-python-sdk/blob/main/docs/ask-and-search.md) | Streaming, structured answers, filters, models, source highlighting |
| [Parse and extract](https://github.com/lightonai/lighton-python-sdk/blob/main/docs/parse-and-extract.md) | Schemas, page layout, async jobs for large documents |
| [Workspaces](https://github.com/lightonai/lighton-python-sdk/blob/main/docs/workspaces.md) | Permissions, classification coverage, synced sources |
| [Tags and content types](https://github.com/lightonai/lighton-python-sdk/blob/main/docs/content-types.md) | Taxonomy, classification, filters inferred from a question |
| [Configuration, errors, API keys](https://github.com/lightonai/lighton-python-sdk/blob/main/docs/configuration.md) | Self-hosted deployments, timeouts, rate limits, exceptions |
| [Agent frameworks](https://github.com/lightonai/lighton-python-sdk/blob/main/docs/agents.md) | LangChain, LangGraph, LlamaIndex, OpenAI Agents, CrewAI |

The HTTP API itself is documented on [developers.lighton.ai](https://developers.lighton.ai).

## Examples

| Script | What it does |
|---|---|
| [contract_qa.py](https://github.com/lightonai/lighton-python-sdk/blob/main/examples/contract_qa.py) | Answer questions about a folder of contracts, streaming, with sources |
| [invoices_to_csv.py](https://github.com/lightonai/lighton-python-sdk/blob/main/examples/invoices_to_csv.py) | Turn a folder of invoices into a CSV |
| [sync_folder.py](https://github.com/lightonai/lighton-python-sdk/blob/main/examples/sync_folder.py) | Mirror a folder into a workspace: add, replace, delete |
| [classify_and_filter.py](https://github.com/lightonai/lighton-python-sdk/blob/main/examples/classify_and_filter.py) | Classify documents automatically, then search one kind only |

## Contributing

See [CONTRIBUTING.md](https://github.com/lightonai/lighton-python-sdk/blob/main/CONTRIBUTING.md).

**Note from the human maintainers:**
> This code-base is implemented with AI assistance to allow our team to keep up with the required development celerity, however be assured that all design-patterns, architectural decisions, code-reviews and QA cycles are fully human-backed to ensure that this SDK meet our standards of quality and that we maintainers keep full knowledge of its inner workings to better serve the developer community <3
