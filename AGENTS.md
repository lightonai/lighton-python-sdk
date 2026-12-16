# AGENTS.md

Design decisions for the LightOn Python SDK. Read before changing architecture.

> **Maintenance rule:** whenever a change alters file architecture (moving/adding/
> removing modules or packages) or a design-pattern decision recorded here, update
> this file in the **same** change, keep it in sync, don't defer it. If a change
> contradicts a decision below, edit the decision and its rationale, don't just append.

## Layout

```
lighton/
  __init__.py        # public exports: LightOn, LightOnConfiguration, Workspace
  _client.py         # LightOn client: httpx wrapper, _request, lifecycle, composes verb mixins
  _deprecation.py    # EndOfLifeWarning: reads the API's Sunset/Link headers, warns once per endpoint
  utils.py           # request-body helpers (_compact, _ids) shared by the verbs
  verbs/             # one primary verb per file, each a mixin on LightOn
    _base.py         # _VerbClient: declares _request (LightOn provides the real one)
    ask.py search.py parse.py extract.py
  exceptions.py      # exception tree
  _active_record.py  # _ActiveRecord base: shared list/get/refresh/delete/_bind/_api/_absorb
  workspace.py       # Workspace, active-record, lives at root
  apikey.py          # ApiKey / ApiKeyScope, active-record, lives at root
  tag.py             # Tag, active-record (list/create/delete only; no single GET)
  content_type.py    # ContentType(Ref)/Facet/Attribute/FacetAction/FacetResult/FacetScope, taxonomy + file facets + scope
  file.py            # File, active-record + wait_all(); upload = ingestion
  batch.py           # ingest_many() batch upload behavior: BatchIngestJob (threads/poll)
  job.py             # ParseJob/ExtractJob, client-bound async handles you poll()
  enums.py           # curated StrEnum vocabularies (FileStatus, Role) shared by resources
  types/             # PURE DATA schemas only (no behavior)
    client/configuration.py   # LightOnConfiguration
    batch.py                  # BatchIngest / BatchProgress / FailedIngest (batch results)
    workspace.py              # WorkspaceTaxonomy / WorkspaceSync / SyncWalk / WorkspacePermissions
    api/__init__.py           # GENERATED pydantic models (do not hand-edit)
tests/               # pytest (offline, MockTransport)
  e2e/cli.py         # live-API smoke CLI (typer), NOT collected by pytest: make e2e
Makefile             # make test, make e2e, make gen-types
```

Rule: `types/` holds pure pydantic data schemas. Anything with logic/behavior
(like `Workspace`, or `BatchIngestJob` in `batch.py`) goes at the package root, not
under `types/`.

**Data carriers are pydantic `BaseModel`s, never `dataclasses`/`NamedTuple`/`TypedDict`.**
One model system across the SDK (validation, `Field(description=...)`, JSON schema, IDE
hints), and pure-data ones live under `types/`. A schema may reference a behavioral model
as a *field type* (e.g. `types/batch.py` embeds `File`), that's fine; it stays pure data
itself. Construct them with keyword args (pydantic rejects positional). Use
`arbitrary_types_allowed` for opaque non-pydantic fields (e.g. `FailedIngest.error: Exception`).

`enums.py` holds hand-curated controlled vocabularies (`FileStatus`, `Role`) used as
model field types. **`StrEnum`, not `Enum`**, members are strings, so `f.status ==
"embedded"` and set-membership keep working without `.value`, and pydantic
serializes them back to plain strings for request bodies. Values mirror the generated
api enums (`DocumentStatusEnum`/`WorkspaceMemberRoleEnum`); if the server vocab
changes, `make gen-types` surfaces it and you update `enums.py` by hand. Only enum
a field whose full domain is known, `workspace_type`/`document_upload_method` stay
`str` (plain `str` in the schema too, no documented value set).

- **Workspace read-only extras.** `user_role` (the existing `Role` enum),
  `taxonomy` (`WorkspaceTaxonomy` in `types/workspace.py`, with `RootContentType`)
  and `sync` (`WorkspaceSync`) are free reads off the list payload. Two live-verified
  quirks: `user_role` arrives as **`""`** when the caller holds no role, which isn't a
  `Role` member, so a `mode="before"` validator maps blank to `None` rather than
  widening the type; and **`taxonomy` is list-only**, the detail endpoint omits the
  key entirely (not null), so `_absorb`'s "overwrite only what came back" rule means
  `refresh()` preserves an already-loaded taxonomy instead of clearing it. A test
  pins that, since it is exactly the kind of thing a future `_absorb` change would
  silently break. `scoped_api_keys` is the one list field still unmodelled.
- **`user_permissions` is the mirror image: detail-only.** `WorkspacePermissions`
  (`types/workspace.py`, the seven `can_*` booleans) comes back from `get()`/`refresh()`
  and is absent from the list payload, so `list()` leaves it `None`; same `_absorb`
  rule, opposite endpoint. It is the caller's effective rights *including* a scoped
  key's limits, which is why it beats catching a 403.
- **`WorkspaceSync` mirrors the whole sync block**, connection config included
  (`username`/`auth_protocol`/`kerberos_*`/`connect_address` sit beside the existing
  `tenant_id`/`site_name`/`client_id`), plus `credentials_rejected` and the SMB-only
  `walk` (`SyncWalk`). `walk.complete` exists because an SMB walk reports `success`
  after every batch, so `last_status` can't tell a days-long first scan from a finished
  one; `walk.failed_files` is the files-only count, `failed_files_count` also counts
  refused directories.

## Client

- **Sync only.** `httpx.Client`. No async client until a real event-loop caller needs one, `_request` is the only logic to mirror.
- **One `_request`** does auth header, error mapping (→ raises), and JSON parse. All calls route through it. A 2xx body that isn't JSON → `MalformedResponseError`, **unless `raw=True`**, which returns the 2xx body as `bytes` instead of parsing it. Two endpoints serve files rather than JSON (`GET /files/<id>/download` and `GET /files/<id>/thumbnail`) and this is the one decision on the list that got *edited* rather than extended. A flag on the existing chokepoint, not a `_download` sibling: auth, error mapping, the 429 cooldown and the rate gate are exactly what a sibling would have had to duplicate, and errors stay JSON even on a binary endpoint, so they must keep flowing through the same mapping (a test pins each: bytes back, a 404 still raising, a 429 still retrying). `raw` is keyword-only so it can't collide with an httpx kwarg, and an empty raw body is `b""`, not the `None` the JSON path returns. `_ActiveRecord._api` widened its `**kwargs` from `object` to `Any` to forward it.
- **Primary verbs** live one-per-file in `verbs/` as mixins (`AskMixin`/`SearchMixin`/`ParseMixin`/`ExtractMixin`) composed onto `LightOn`. Each references `self._request`; the stub on `_VerbClient` (their shared base) makes them type-check in isolation, and `LightOn._request` overrides it at runtime. Keeps `_client.py` to just the transport core. They take explicit typed params and return the generated response models via `model_validate`. `ask`/`search` take `workspaces`/`tags`/`files` (lists of `Workspace`/`Tag`/`File` objects or bare ids; `_ids()` in `utils.py` coerces via duck-typed `.id` → the API's `workspace_id`/`tag_id`/`file_id`; server-side, `file_id` can't combine with `workspace_id`/`tag_id`, and `tag_id` is OR-matched). `tags` additionally accepts **name strings**, resolved through `tag.resolve_ids` (same helper as `File.tag`), so the verb `cast`s `self` to `LightOn` (the mixin `self` is typed `_VerbClient`) to call `Tag.list`; resolution only lists when a name is present. `ask`/`search` also take the facet filters `content_type` (a `list[ContentTypeRef]`: nodes, scored `scope()` hits, or path strings, coerced by `_paths()` in `utils.py`, the `.path` sibling of `_ids()`; OR-matched, exact-or-subtree, wildcards) and `attribute` (plain `list[str]` passthrough, entries ANDed, `|` ORs within an entry), both straight to the same-named API fields, plus **`scope`** (`FacetScope | bool`), which derives that same pair from the query instead. Both verbs route the pair through `content_type.resolve_scope()` (the `resolve_ids` of scoping, and the only place that knows what `scope=` means, so the two can't drift), which also owns the `ValueError` refusing `scope=` alongside an explicit filter. It resolves eagerly, so on streaming `ask` the scope request goes out before the generator is returned, exactly like tag-name resolution. `parse` takes keyword-only `path` XOR `url` (multipart vs JSON body; raises `ValueError` unless exactly one), plus `grounding: bool` → `options.grounding`, which makes every `Page` carry `blocks` (the generated `PageBlock`: type, 0-1000 bbox, content). Nothing curated: `Page` is the generated model (see `File.pages()`), so `blocks` arrived with `make gen-types` and the verb only had to send the flag. It shares the `options` dict with `mode=ASYNC` (JSON-encoded as a form field on multipart). `extract` takes keyword-only `path` XOR `url` XOR `file` (raises `ValueError` unless exactly one; `path` → multipart, the other two → JSON body) plus a `schema` that is **either a pydantic model class** or a **raw JSON-Schema dict**; returns `ExtractJobResponse`. `file` is an **already-ingested** file (`File` or bare id → the API's `file_id`, coerced by `_id()` in `utils.py`, the scalar sibling of `_ids()`), no re-upload; `File` is imported under `TYPE_CHECKING` only, so the annotation costs no import cycle. The multipart `file` **part** still isn't in the OpenAPI schema (`ExtractRequest` models `document`/`file_id`/`schema`/`options`) but the endpoint accepts it, verified by curl; on multipart, `schema`/`options` ride as JSON-encoded form fields alongside it. Note the name collision: the `file=` **param** means file_id, the multipart part is what `path=` sends. `ask` takes the same `schema` (pydantic class or dict) and sends it as the API's `response_format` for structured output; the answer then comes back as JSON **text** in `AskResponse.answer` (the response model is unchanged), and the SDK deliberately does **not** parse it back, callers do `Model.model_validate_json(resp.answer)`, since a model class is only one of the two accepted inputs and re-validating would make the return type depend on which one was passed. Schema handling (in `utils.py`, `as_json_schema()` is the shared entry point for both verbs): **both inputs end up normalized by `normalize_response_format_json`**: `$defs`/`$ref` inlined (`_inline_refs`), nullable `anyOf` collapsed to `type: [X, "null"]` (`_collapse_nullable`), draft-2020-12 `$schema` marker added (an existing one is kept). A pydantic model goes `model_json_schema()` → normalize (`convert_pydantic_to_response_format_json`); a dict is first validated against the draft-2020-12 meta-schema via `jsonschema` (`validate_response_format_json`, raises `SchemaError`) and then normalized too, **not** passed through as it used to be, because the endpoint 422s on `$ref` and a dict is usually just someone's own `model_json_schema()` call, which carries them (the original bug: nested models only worked via the model-class path). A `#/$defs/` ref with no target raises `SchemaError` rather than a bare `KeyError` from inside the recursion. `jsonschema` is a runtime dep (meta-schema validation is its job; hand-rolling would be flimsy). Ceiling: `_inline_refs` recurses through refs, so a self-referential model would overflow, fine, guided-gen grammars can't express unbounded recursion anyway.
- **Async jobs.** `parse`/`extract` take `mode: ExecMode` (default `ExecMode.SYNC`); `ExecMode.ASYNC` (uppercase members, value `"async"`, and lowercase `async` can't be a member name) sends `options={"async": true}`. `ExecMode` lives in `enums.py` (StrEnum, exported). Async returns a **pollable job handle** (`job.py`): `parse(mode=ASYNC)` → `ParseJob`, `extract(mode=ASYNC)` → `ExtractJob`; sync returns the full response model as before. Each verb has two `@overload`s keyed on `mode: Literal[ExecMode.SYNC|ASYNC]` so callers get the exact return type (`ParseResponse` vs `ParseJob`) instead of the union, the impl signature keeps the `ExecMode` default and the `... | ...Job` return. `Job.poll(page=None)` GETs `<path>/<id>`, absorbs the response onto itself in place (mirrors `_ActiveRecord._absorb`), returns self; `.done` (terminal, `completed_at` set) and `.succeeded` (`status == completed`) read state. `_Job` is a hand-written curated model (`extra="ignore"`) holding the shared plumbing + fields; `ParseJob`/`ExtractJob` subclass it ONLY because `result` differs (`ParseResult.pages` vs `ExtractResult.data`, whose optional fields make a union ambiguous), parse also has `error`. The job binds to the client via the `_VerbClient` transport surface (all it needs is `_request`), not a full `LightOn` (keeps the mixin's `self` assignable without a cast). `JobStatus` (enums.py) has only the documented `pending`/`completed`, the API doesn't publish the failure vocab, so it's for call-site comparison (StrEnum, unknown server values compare unequal, never validated onto the field), and the "poll until `.succeeded`, raise once `.done`" pattern keys off `completed_at`, not a failure string. `_Job.wait(timeout=300, poll=2)` is the auto-wait: a `File.wait`-style poll loop (no webhook exists) that returns self once terminal, raises `TimeoutError` past the deadline and `LightOnError` if `not .succeeded` (detail from `error` when the subclass has one, `getattr`, since only `ParseJob` does). The verbs expose it as `wait=False`/`timeout=300.0` (**same pair as `Workspace.ingest`**), declared **only on the ASYNC `@overload`** so `wait=True` without `mode=ASYNC` is a static error *and* a `ValueError` (sync already blocks); the two negative tests carry a `# ty: ignore[no-matching-overload]`. `wait=True` still returns the job (not the sync response model), so the return-type overloads stay two. No `poll` knob on the verbs, callers who need one use `job.wait(poll=...)`.
- **Taxonomy writes** live on `ContentType` as **classmethods** (it isn't an
  `_ActiveRecord`: the endpoint returns a nested tree, not a paginated flat list, so
  there is nothing to bind). One `_action()` helper posts a `ContentTypeAction` to
  `_BASE`, mirroring `File._facet`, and the named methods (`define`/`undefine`/
  `define_attribute`/`undefine_attribute`/`adopt`) just build one; `batch()` posts
  an `actions` list to `/content-types/batch`. Every action is idempotent, so
  `define()` doubles as rename. `undefine` **cascades the subtree**. Node/path
  arguments take a `ContentType` or a path string via `_path()` in `utils.py`, the
  scalar sibling of `_paths()` (`File._facet` was switched onto it too, it had the
  same coercion inlined). `AttributeType` (enums.py) enumerates the documented type
  vocabulary; `choices` is **required** for select/multi-select and raises client-side
  rather than spending a round trip on the API's 422 (from the `ContentTypeAction`
  validator now, so it arrives as the `ValueError` subclass `ValidationError`).
  `ContentTypeResult.data` stays a raw dict: it's a node for the content-type actions
  and an attribute for the attribute ones, so there is no one model to validate it
  into (same reasoning as the `ParseJob`/`ExtractJob` split), but the *envelope* is
  typed, same as `FacetResult`.
- **`Template` subclasses `ContentType`** solely to retype `attributes`: the
  templates endpoint hangs the **whole subtree's** attributes off the root as a
  `{path: [Attribute]}` **map**, where a live node carries its own flat list. It
  lives in `content_type.py` next to `Attribute`/`Facet` (the local precedent for
  taxonomy-adjacent data models) rather than under `types/`.
- **Streaming `ask`.** `stream=True` returns `Iterator[AskEvent]` via two more
  `@overload`s keyed on `Literal[True/False]` (same trick as `ExecMode`), so callers
  get `AskResponse` or the iterator, never the union. It **composes with `schema`**:
  both are just body fields, and the tokens then spell out the JSON, which the docs
  and a test both show. Pieces: `_client._stream()` is the streaming sibling of
  `_request`, keeping the rate gate, JSON error mapping and the 429 cooldown, and it
  **cannot** be a `_request` flag the way `raw` is, because the response must stay
  open for the caller, inverting who owns its lifetime. `_sse()` in `verbs/ask.py`
  parses the wire format (verified live: `event:`/`data:`/blank-line, plus `:`
  heartbeat comments); it lives with its only caller until a second endpoint streams.
  Events are pure-data models in `types/events.py` with a `type` literal
  discriminator, so `isinstance` and `event.type` both work, and `SourcesEvent.results`
  reuses the **same `AskResultItem`** non-streaming `ask` returns. Two deliberate
  calls: an **`error` event raises `StreamError`** (a `LightOnError`, *not* a
  `LightOnAPIError`, since HTTP was a clean 200) rather than arriving as an event a
  caller could mistake for a finished answer; and an **unknown event name is skipped**,
  so a new server event can't break existing callers. Being a generator, the request
  goes out on first iteration, so errors surface there, which the docstring and README
  both state.
- Deferred: an async client, add it when a real event-loop caller needs one. **`POST /api/v3/preview`** (any supported document to PDF, sync, 20 MB cap) is deliberately **not** a verb: it's internal tooling, not SDK surface. `_request("POST", "/api/v3/preview", files=..., raw=True)` reaches it in one line if that ever changes, which is part of what the `raw` flag buys. Still unwrapped from the current OpenAPI schema: `scoped_api_keys` on the workspace responses; the whole **datasource** surface (`/workspaces/datasource/browse`/`test`, and the alpha `PATCH /workspaces/{id}/datasource` credential rotation/pause plus `GET .../datasource/refusals`), since the SDK creates no synced workspaces and only *reads* `sync`; and `/billing/budget*`. Wrap the datasource writes when a caller needs to rotate credentials (`sync.credentials_rejected` is the trigger), not before: they're alpha.
- **Config object.** Non-essential knobs (`base_url`, `timeout`, `retries`, `transport`) live in `LightOnConfiguration` (pydantic, `arbitrary_types_allowed`). `api_key` stays a direct `LightOn()` arg; falls back to `LIGHTON_API_KEY` env.
- **Retries / rate limiting.** Two layers: `httpx.HTTPTransport(retries=)` handles
  *connection* errors (exp. backoff); `_request` itself handles **HTTP 429**, retries up to
  `rate_limit_retries` (config, default 3), waiting the `Retry-After` header when present
  else exponential-backoff-with-jitter (`_cooldown`). 5xx is **not** retried. An optional
  `_RateGate` (thread-safe min-interval pacer, built when `max_requests_per_minute` is set)
  runs before every request, so the cap holds across *all* endpoints and concurrent threads
  (uploads and polls alike). `max_requests_per_minute` **defaults to 1000** (the API's limit
  for most endpoints), pacing is on out of the box; pass `None` to disable it. 429 cooldown
  is also on by default. Clock/sleep are injectable on `_RateGate` for tests (which pass
  `max_requests_per_minute=None` in the mocked-transport helpers so they don't sleep).
  Multipart `File.create` reads the file into memory (not a streamed handle) so a 429 retry
  can resend the same body, a consumed handle would resend empty.
- **Timeout** default: `connect=5s`, read/write/pool `120s`.
- **End-of-life warnings.** A deprecated endpoint answers with RFC 8594 headers
  (`Deprecation: true`, `Sunset: <HTTP-date>`, and `Link: <path>; rel="successor-version"`
  when a replacement exists). **Both** transport paths hand every response to
  `_deprecation.warn_on_end_of_life` before the success/error branch: `_request`, and
  `_stream` inside its `with` (headers land before the first SSE event). Both, because
  there is no single chokepoint any more, so a third transport path must call it too, and
  a streamed `ask` is as much a call as any other. The notice therefore reaches the caller
  whatever the verb, the method or the status (the headers ride error responses too, and a
  429 retry re-enters the same call). It raises a public `EndOfLifeWarning`,
  a **`UserWarning`** subclass: shown by default where a `DeprecationWarning` would be
  hidden, and still silenceable on its own class. Deduped in a **module-level** set keyed
  on `METHOD /path` with ids collapsed to `{id}`: module-level rather than per client so a
  caller that builds a client per request isn't nagged, id-collapsed so a loop over files
  warns once. An absent or unparseable `Sunset` is silent, and nothing here can raise: the
  notice must never break the call it rides on. The trigger is the **date**, not the
  `Deprecation` flag, there is nothing actionable to tell a developer without one.
- **URLs**: `base_url = https://api.lighton.ai` (no version), paths carry the full `/api/v3/...`. Keep the version in the path, NOT base_url, a leading-slash path against a base with a path segment triggers httpx's RFC-3986 join replacement.
- `transport=` injection exists so tests use `httpx.MockTransport` with no network.

## Exceptions

`LightOnError` base → `LightOnConnectionError` (transport) and `LightOnAPIError`
(non-2xx, carries `status_code`/`body`) → `AuthenticationError` (401, bad/missing
key), `PermissionDeniedError` (403, authenticated but not allowed, e.g. an endpoint
needing CompanyAdmin; a **sibling** of `AuthenticationError`, not a subclass, so 401
and 403 are caught separately), `NotFoundError` (404), `RateLimitError` (429, also carries `retry_after`, the
`Retry-After` header in seconds via `_retry_after()`, or None; HTTP-date form not
parsed), `ServerError` (5xx), and `MaintenanceError`.
`exceptions.from_response()` maps status → class. `MalformedResponseError`
(sibling of `LightOnAPIError`, not a subclass), a 2xx body that isn't JSON.
- **`MaintenanceError(ServerError)`** is the one mapping keyed on the **body**, not the
  status: a 503 carrying `error: "service_maintenance"` (the schema's
  `ServiceMaintenance503`). A planned window and a crash share status 503, and only one
  of them is worth coming back for, so callers need to tell them apart. It **subclasses**
  `ServerError` so existing `except ServerError` keeps working, and carries `mode`
  (`full_shutdown`/`warning_banner`, both blocking), `reason`, `started_at` and
  `endpoint_categories` (empty = every endpoint). `started_at` parses via `_timestamp()`
  and is `None` if absent or unparsable, which loses nothing because the untouched
  payload stays on `.body`. A 503 **without** the marker stays a plain `ServerError`
  (pinned by a test). Still not retried: 5xx never is, and a maintenance window outlasts
  any cooldown worth sleeping through.
- **`LightOnAPIError.index`** is the 0-based position of the failing action inside a
  batch request, `None` otherwise. Parsed in the **base `__init__`** by `_index()`
  (sibling of `_retry_after`/`_timestamp`), so every subclass inherits it through its
  `super().__init__` and `from_response` stays the single construction point; the
  position is also appended to the message (`... (action 3)`) so a bare traceback
  names the offender. Not a `BatchActionError` subclass, because the API sends
  `index` on **400/403/404/422 alike**: a body-keyed class would either break
  `except NotFoundError` for batch callers or fork four ways for one integer, and
  `MaintenanceError` stays the *one* body-keyed mapping. `_index()` tests
  `isinstance(value, int)` rather than truthiness, since index 0 is a real answer.
- **`LightOnAPIError.fields`** is the 422 envelope's per-field validation errors,
  `{field: [{error, detail}]}`, `{}` on any other failure. The top-level `detail` of a
  validation error is a **constant sentence**, so without this every 422 stringifies
  identically and a log of them names nothing (reported from production: 26 failures,
  26 identical rows, two unrelated causes). Parsed in the base `__init__` by `_fields()`,
  same reasoning as `index`: every subclass inherits it and `from_response` stays the
  single construction point. Also **folded into the message** by `_field_summary()`, as a
  one-line `(choices: must be a non-empty list; title: may not be blank)` group placed
  after `detail` and **before** `(action N)`, so the whole error stays one log row and
  the batch position stays last. Raw passthrough of the wire shape, no curated model:
  the machine-readable `error` code beside each `detail` is worth keeping, and pydantic
  in the exception tree could fail validation *while* an error is being built. Every
  level of `_fields()` is defensive for that reason (unexpected shape degrades to `{}`,
  never raises), and an entry with no `detail` falls back to its `error` code so a named
  field always has a cause. Not a new exception class: `fields` rides on 400/422 alike
  and `MaintenanceError` stays the one body-keyed *mapping*, this is a body-derived
  *attribute* like `index`. The envelope's `error`/`doc_url`/`code` keys stay unsurfaced;
  `.body` is the untouched payload and is now documented as such.

## Resource management: active-record

Chosen pattern (user preference) over a resource-manager. Shared plumbing lives in the
`_ActiveRecord(BaseModel)` base (`_active_record.py`); `Workspace`/`ApiKey`/`File` subclass it.

- **Base provides** the read-side + client-binding: `list`/`get` (classmethods), `refresh`,
  `delete`, `_bind`, `_api`, `_absorb`, `_bound_client`, the `_client` PrivateAttr, and
  `model_config = extra="ignore"`. Subclasses set two ClassVars, `_base` (URL path) and
  `_resource` (name used in the not-persisted `ValueError`).
- **Subclasses provide** only what genuinely diverges: the field schema, `create()`
  (JSON body vs multipart), and `save()` (per-resource PATCH payload).
- Instance methods manage lifecycle: `create(client)` binds the client (`PrivateAttr`);
  `save()`/`refresh()`/`delete()` reuse it. `list`/`get` are classmethods (no instance yet):
  this asymmetry is inherent to active-record.
- `id` is declared `int | str | None` on the base (so base methods type-check) and
  **narrowed per subclass** (`int | None` for Workspace/File, `str | None` for ApiKey).
- Operating on a non-persisted instance (no id/client) raises `ValueError` via `_bound_client()`.
- `list()` follows pagination fully, no silent truncation. It takes `**params` query
  filters (e.g. `File.list(client, workspace_id=…)`); no typed per-resource override
  because `list` is invariant in its element type, a `list[File]`-returning override
  isn't LSP-assignable to the base's `list[Self]`, and ty rejects it.
- `_absorb` overwrites **only fields present in the response**, so one-time/local-only
  fields survive a later `refresh()` (see ApiKey.key, File.path below).
- Curated schema is **independent of the generated api types** (`extra="ignore"` drops noisy response fields). Hand-written models give stable, clean DX; generated ones are ugly and get regenerated.

`ApiKey` follows the same shape. Its one nuance: the plaintext secret (`key`, a
`SecretStr`, read via `.get_secret_value()`, and it won't leak in logs/`repr`) is
returned only by `create()`, once, `_absorb` only overwrites fields present in the
response, so a later `refresh()` (whose response omits `key`) doesn't wipe it.

`File` follows the same shape with two divergences:
- **`create()` is a multipart upload** (`files=`/`data=`), not a JSON body, uploading
  a file to a workspace IS the ingestion. The returned File carries a processing
  `status`; poll it via `refresh()`/`wait()`. There is **no separate ingestion-job
  resource**, the File is the job, so we don't model one.
- `wait()` blocks on a `time.sleep` poll loop until a terminal status (sync SDK; no
  webhook exists). Ingestion is **non-blocking by default**, `Workspace.ingest(file)`
  and `File.create()` return immediately with status `pending`; only `wait=True` /
  `wait()` block. `wait_all()` (module-level, `ThreadPoolExecutor`) waits on many at once.
- `tags` is a `create()` **argument**, not a model field, the response returns tags as
  objects (not the `list[int]` the request takes), which would clash on `_absorb`.
- **`get_by_name(client, name, *, workspace)`** returns `list[File]`, every file with
  that user-facing name in a workspace (`workspace` = object or id). It matches
  **`title`, not `filename`**: the server uniquifies filenames on upload (`report.pdf`
  is stored as `report_20260728_c9be.pdf`), so the uploaded name never matches the
  stored one, while `title` defaults to the filename minus its extension. The API's
  `title` filter is a case-insensitive *partial* match, so it queries the stem and
  narrows to an exact title match client-side. A list, not one file: titles aren't
  unique the way stored filenames are (the same document uploaded twice shares one),
  so callers that need exactly one check the length. Empty on no match, the only
  `ValueError` is a workspace with no id.
- **`replace(path, wait=False, timeout=300.0)`** swaps the document's content in
  place: PATCH `/files/<id>` with the same multipart `file` part `create()` sends (read
  into memory for the same 429-retry reason). The id, tags, and classifications survive,
  which is the point, it used to take a delete plus a re-upload. Addressed by **id**
  (an instance method), never by name: `get_by_name` returns a list precisely because
  titles aren't unique, so the caller picks first. `filename` follows the new file
  but `title` is preserved (verified live), so `get_by_name` still finds it. Same
  `wait`/`timeout` pair as `Workspace.ingest`, no `poll` knob.
- **`pending_reprocess` is a correctness requirement, not a nicety.** The API accepts a
  reprocess (a replacement reports level `update`) and leaves `status` reporting the
  **previous** run until the work actually starts, along with the file-derived fields
  (`filename`/`size`/`total_pages`). Verified live: the PATCH response comes back
  `{"status": "embedded", "pending_reprocess": "update"}`, and the field clears on the
  first poll after processing starts. So **`wait()` treats a non-null
  `pending_reprocess` as not-terminal**, which is what makes both `replace(wait=True)`
  and a hand-written `f.replace(...); f.wait()` correct, rather than `replace` guessing
  at a settle window. `ReprocessLevel` (enums.py, StrEnum, mirrors
  `PendingReprocessEnum`) has a documented domain, so it gets enumerated per the enum
  policy above.
- **`File.pages()`** reads back the text parsed at ingestion, `GET /files/<id>` with
  **`include_content=true`**, returning the **generated `Page`** from `types/api`,
  the very same model `parse` returns (the schema says so explicitly: "Defined once
  and reused everywhere, never redefine this shape per app"), so callers can switch
  between live parsing and an ingested file without reshaping. Deliberately a
  **method, not a field**, mirroring `facets()`: the flag is detail-only (the list
  endpoint has no `include_content`), and the text can be large, so it must not ride
  along on every `refresh()`. The response also carries a flat `content` string, but
  it is **deprecated** in the schema ("use `pages[]` instead"), so the SDK models
  neither it nor a `pages` field.
- **Binary content on `File`:** `download(purpose=DownloadPurpose.original)` and
  `download_thumbnail()`, both `raw=True` reads returning `bytes`. `download`'s
  `purpose` picks the stored version (`original`/`rendered_pdf`/`transcript`) and the
  server falls back to `original` when a rendition is missing, so it can't 404 for
  that reason. The **`thumbnail` field** (`Thumbnail` in `types/file.py`:
  `status`/`url`) exists so callers can check `ThumbnailStatus.READY` before fetching,
  because generation is asynchronous **and independent of ingestion**: verified live
  that an `embedded` file still reported `MISSING` and the fetch 404s. Note the
  method is `download_thumbnail()`, not `thumbnail()`, which the field name occupies.
- **`external_metadata`** (`ExternalMetadata` in `types/file.py`, pure data per the
  `types/` rule: `external_id`/`doc_type`/`additional_metadata`) is a real **model
  field**, unlike `tags`, because the response returns the *same* shape the request
  takes, so there's no `_absorb` clash and it round-trips. `create()` takes it as an
  argument too (which sets the field) and sends it **JSON-encoded as a form field**
  beside the multipart binary, the way `extract` ships `schema`/`options`; a nested
  object can't be a plain form field. Verified live that updates **merge** server-side,
  including inside `additional_metadata`, so a partial save leaves the other keys
  alone and there's no way to drop one this way.
- **`save()` writes the `title` field, and `tags`/`external_metadata` only when passed
  as arguments.** The rule: a **plain model field is for a plain set** (`title`), and
  anything whose server semantics *aren't* a set is a keyword argument, so the call
  site names the operation. `tags` **replaces** every tag (auto-assigned included) and
  additionally can't be a field at all (the response returns tag *objects* while the
  request takes `list[int]`, which clashes on `_absorb`); `external_metadata`
  **merges**. Both default to `None` = don't send the key, so a plain `save()` can
  neither wipe tags nor rewrite metadata. `external_metadata` stays a readable field
  (it round-trips) but assigning it does **not** send it, precisely so assignment
  can't read as a whole-value set when the server would merge. `tag()`/`untag()`
  remain the additive path. `tags=[]` is translated to the **`[0]` sentinel**: an
  empty list vanishes from a form body and the resulting empty PATCH is rejected with
  422. The payload goes through `_compact`, because httpx encodes `None` as an *empty
  string*, so an unset title would otherwise blank the title server-side.
- **Clearing external metadata is partial; there is no overwrite mode.** Probed live
  (read the 422 `fields`, not just the top-level detail): `doc_type=""` blanks it
  (200) and a null *inside* `additional_metadata` nulls that key (200), but
  `doc_type: null` is 422 "may not be null", `external_id: ""` is 422 "may not be
  blank", and `additional_metadata: {}` or omitting a key are no-ops because
  everything merges. So `external_id` is effectively permanent once set. The whole
  record can't be dropped either: the schema types `external_metadata` as
  `oneOf [ExternalMetadataRequest, null]`, but the endpoint accepts only
  form/multipart (`application/json` is 415), and a bare `null` there is rejected
  as "must be a JSON object", so **the null branch is unreachable, an API bug worth
  filing**. Consequence for the code: `model_dump_json(exclude_none=True)` is
  load-bearing, an unset field must stay out of the payload (null 422s) while `""`
  must survive (it's the clear). Two tests pin exactly that, plus one pinning that
  `save()` absorbs the merged truth rather than the partial value sent.
- **`delete_many(client, files)`** (classmethod) POSTs `{"ids": [...]}` to
  `/files/bulk-delete`, the bulk sibling of the per-file `delete()`, since teardown and
  corpus-replacement flows were one request per file. Takes `File` objects or bare ids
  through `_ids()`, and clears `id` on any objects passed, as `delete()` does. Typed
  `Sequence[File | int]`, **not** `list[File | int]`: `list` is invariant, so the
  obvious call (`delete_many(client, File.list(...))`, a `list[File]`) wouldn't
  type-check, `_ids()` was widened to `Sequence[Any]` for the same reason. Verified
  live that the endpoint is **all-or-nothing**: one unknown id returns 404 `some of the
  specified documents not found` and deletes *nothing*, so the SDK **raises**
  (`NotFoundError`) instead of returning a per-file report, there is no partial state
  to report on. An empty list is a local no-op because the endpoint 422s on `[]`.
- **`tag()`/`untag()`** assign/remove tags post-upload; both accept `Tag` objects, ids,
  **or names** via `tag.resolve_ids(client, ...)`, names are resolved through a single
  `Tag.list()` and an unknown name raises `ValueError` (fail loud, not silent no-tag).
  Resolution only lists when a name is present (ids/objects cost no extra call). `tag()`
  POSTs `{"tags": [...]}` to `/files/<id>/tags` and absorbs the returned file; `untag()`
  DELETEs `/files/<id>/tags/<tag_id>` **one per tag** (no bulk delete). Empty is a no-op
  (add endpoint requires `minItems: 1`). File still models no `tags` field, so neither
  reflects tags locally.

`Tag` is a partial active-record: the API is **list/create/delete only**, there's no
`GET /tags/<id>`, so the inherited `get()`/`refresh()` are overridden to raise
`NotImplementedError` rather than 404 at runtime. `create()` posts name/description/
auto_assign. Tags scope `ask`/`search` via `tags=` (OR-matched `tag_id`).

## Batch ingestion (`batch.py`)

`Workspace.ingest_many(files, *, mode=SYNC, ignore_errors=False, wait=False, timeout,
max_workers, tags)` uploads many paths/Files concurrently. It is **not** active-record and
**not** a server-side job, there's no batch-ingest endpoint; each file is still its own
`File`. It's a thin client-side orchestrator over `File.create` + `File.wait` (threads).
The **behavior** (`BatchIngestJob`, orchestration) lives in `batch.py`; the **result
schemas** (`BatchIngest`, `BatchProgress`, `FailedIngest`) are pydantic models in
`types/batch.py` (re-exported from `lighton` and `lighton.batch`).

- **Validation up front, in the caller's thread** (`_prepare`): every local path is checked
  before *any* upload. Missing paths raise `FileNotFoundError` (sync and async alike, so a bad
  path fails at the call site) unless `ignore_errors`, in which case they land in `failed`.
- **Glob strings.** A **string** item with glob chars (`*?[`) is expanded via
  `glob.glob(recursive=True)` (so `**` works), filtered to existing files; a zero-match
  pattern is treated as a missing path. `File`/`Path` items stay literal. All results are
  deduped by resolved path, so overlapping patterns (or an explicit + globbed dup) upload once.
- **No rate/retry logic here**, that lives in the client (`_request`), so uploads *and* polls
  respect the cap/cooldown uniformly. The client defaults to `max_requests_per_minute=1000`,
  so a batch honors the API's limit out of the box; override on the config if your account differs.
- **`mode` mirrors parse/extract** (`ExecMode`, two `@overload`s): SYNC runs inline and returns
  `BatchIngest(succeeded, failed)`; ASYNC runs in a daemon thread and returns `BatchIngestJob`
  you poll, `progress` (a `BatchProgress` snapshot), live `succeeded`/`failed`, `done`,
  `wait()`. Both paths share `BatchIngestJob._execute`; SYNC just calls it inline (errors
  propagate directly), ASYNC wraps it and stores the error on `_error` for `wait()` to re-raise.
- **`wait`** = wait for ingestion to reach terminal (embedded), not just upload accepted; mirrors
  `File.wait`. `FailedIngest` carries `source`/`error`/`file` (the File when the failure was at
  ingestion, not upload). All mutable state is guarded by one `Lock`; read props return copies.
- ponytail ceilings noted in-code: first error (when not `ignore_errors`) cancels un-started
  work but lets in-flight uploads drain; not a hard cancel.

## Content types & facets

`content_type.py` holds three curated read models (`extra="ignore"`, no active-record,
these aren't CRUD resources): `ContentType` (a taxonomy node: `path`/`code`/`label`/
`attributes`/`children`, self-referential, `ContentType.model_rebuild()` resolves the
forward ref), `Attribute` (shared name/type/value/choices shape, `value` None for a bare
definition), and `Facet` (a content type assigned to a file + its attribute values).
`ContentType.list(client, path=/depth=/include_attributes=/query=)` GETs `/content-types`:
the endpoint returns a **tree** (`{content_types: [...]}`), not paginated, so it can't
use `_ActiveRecord.list`.

`File` classification (all via `POST /files/<id>/facets` with an `action`): `classify`/
`unclassify` (assign/remove a content type, T2), `set_attribute`/`clear_attribute` (an
attribute value under an assigned type, T3), each accepting a `ContentType` or a path
string. `facets()` GETs the file's assigned types as `list[Facet]`. Like tags, File
models no facet fields locally.

- **Both batch endpoints are typed both ways, and symmetrically.**
  `File.batch_facets(actions)` (POST `/files/<id>/facets/batch`) and
  `ContentType.batch(client, actions)` (POST `/content-types/batch`), max **50**
  each, take `FacetAction`/`ContentTypeAction` and return
  `FacetResult`/`ContentTypeResult`. The taxonomy side used to stay raw dicts on the
  grounds that a taxonomy action spans five shapes (`adopt` takes a path list,
  `define_content_type` code/label/parent, `define_attribute` seven fields) where a
  file-facet action has exactly one. That was **reversed**: the API itself models the
  five as *one wide class plus a per-action validator*
  (`ContentTypeActionRequest`, whose schema says so and names `FileFacetActionRequest`
  as the same pattern), so the SDK follows, and `ContentTypeAction`'s
  `@model_validator` enforces the narrow contract per verb exactly as
  `FacetAction`'s does for the value verbs. The cost was a breaking change,
  `r["status"]` became `r.status`, taken deliberately rather than carrying a mapping
  shim that would have made one result model unlike the other. On a wide model the
  **field descriptions name the verbs each field belongs to**; that is what keeps it
  readable. Raw dicts are still accepted alongside both action models, so the escape
  hatch is what the two surfaces share. Both action models are the curated models
  with **`extra="forbid"`**: `ignore` suits read models (drop response noise), but on
  a write model it would silently drop a misspelled field from the body, so a typo
  raises instead (a test pins each). Unmodelled fields go through a raw dict.
- **Naming split, on both sides.** The constructors carry the **SDK's** method names
  (`classify`/`unclassify`/`set_attribute`/`clear_attribute`;
  `adopt`/`define`/`undefine`/`define_attribute`/`undefine_attribute`) so a batch is a
  mechanical transcription of the one-by-one calls it replaces; `FacetActionType` and
  `ContentTypeActionType` (enums.py, both domains documented, mirroring the generated
  `FileFacetActionRequestActionEnum`/`ContentTypeActionRequestActionEnum`) and the
  wire carry the **API's** (`set_value`/`clear_value`;
  `define_content_type`/`undefine_content_type`). The enums exist partly to make that
  mapping discoverable. Method name is `batch_facets`, not `facets_batch`: every write
  on `File` is verb-first, and bare `batch` is unusable there because
  `Workspace`/`batch.py` already own a batch *ingest* concept; on `ContentType` it is
  free, so `batch` it is.
- **One wire encoder per surface.** `FacetAction._body()` and
  `ContentTypeAction._body()` are the single places that know the body field names,
  and `File._facet`/`ContentType._action` take an action object, so the single-action
  methods and their batch cannot drift; a test on each side pins single-action bodies
  equal to batch bodies. `ContentTypeAction._body()` is just
  `model_dump(exclude_none=True)`: it reproduces the `_compact` semantics the named
  methods used before (unset drops, `False` survives), and no content-type field is
  meaningfully null on the wire the way `FacetAction.value` is for `set_value`, which
  is the one reason that sibling hand-lists its fields. All of
  `ContentTypeAction`/`ContentTypeResult`/`FacetAction`/`FacetResult` and the two
  `MAX_*_ACTIONS` caps live in `content_type.py` next to `Facet`/`Attribute` (the
  `Template` precedent for taxonomy-adjacent data models); `types/` would invert the
  dependency by pulling `ContentType` down into it. Two constants, not one shared 50:
  they are two endpoints' caps, and a facet-named constant guarding a taxonomy call
  would be a naming lie.
- **The 50 caps raise a `ValueError` client-side**, the same trade as
  `define_attribute`'s missing-`choices` check, and empty is a local no-op (the
  `tag`/`untag`/`delete_many` convention). Neither is **chunked**: the endpoints fail
  fast at the offending action and commit everything before it, so chunking would both
  scatter that boundary (the reported `index` would be relative to a batch the caller
  never wrote) and, on the facet side, forfeit the single BM25 reindex that is the
  whole reason the endpoint exists.
- **`FacetResult`/`ContentTypeResult` are curated, not the generated
  `BatchResultItem`**: the generated name is anonymous and serves both endpoints, so it
  can't document which status belongs to which verb. `data` stays a raw dict on both
  (a classification for `classify`, an attribute for `set_value`, a node for
  `define_content_type`, null for the 204 verbs, so no one model fits), but the
  *envelope* is uniform, which is what the two result models buy. No back-reference to
  the action: results only come back on success, complete and in order, so `results[i]`
  is `actions[i]` by construction.
- **Partial commit, unlike `delete_many`.** `/files/bulk-delete` is all-or-nothing
  server-side, so it raises and there is no per-item report to give. Both batch
  endpoints commit the prefix before the failure and do **not** return those results,
  so the *position* is the payload, and it rides on the exception
  (`LightOnAPIError.index`).

- **Scope is a `ContentType` classmethod, not a verb.** `ContentType.scope(client,
  query=, max_results=, threshold=, model=, relevance_scoring=)` POSTs
  `/content-types/scope` and returns a `FacetScope`. It sits with `list`/`templates`/
  `batch` because the URL, the OpenAPI tag and the domain are all content types, and
  because `verbs/` means the *primary* verbs (ask/search/parse/extract); scope serves
  search rather than standing beside it. It can't reuse `_action()`, which injects an
  `action` field and posts to `_BASE`. The endpoint is stateless: no ids, no CRUD, no
  pagination, so there was never an active-record question.
- **Curated `FacetScope`/`ScopeGroup`/`ScopedContentType`/`ScopeCompletion`**, not the
  generated `FacetScopeResponse`, for one concrete reason on top of the file's existing
  preference: the schema types `ScoredContentType.attributes` as free-form `object[]`
  (`additionalProperties: true`), so codegen yields `list[dict]` where the wire actually
  sends exactly the existing **`Attribute`** shape. Curating reuses `Attribute` and gets
  `.choices` typed. `ScopedContentType` carries `.path`, so `_path()`/`_paths()` accept
  a scored hit wherever a `ContentType` goes. The curated `ScopeCompletion` shares its
  name with the generated one; they never meet, since `types/api` isn't re-exported from
  `lighton`. `FacetScope.completion` is the **one aliased field** in the SDK
  (`alias="scope_completion"`, with `populate_by_name=True`): the wire name stutters on
  a `FacetScope`. Don't spread the pattern without a reason that good.
- **`filters()` precedence**: a `completion` that inferred anything wins outright, then
  `has_signal` false means `{}`, then the scored paths. A completion outranks
  `has_signal` deliberately: `has_signal` gates *retrieval* scores, and vetoing an
  explicit answer from the model with it would throw away the LLM call the caller paid
  for. Keys are absent rather than empty, so "no filter" and "empty filter" can't be
  confused. It returns a plain dict and the docs pass it **by keyword, not splatted**:
  ty checks `**dict[str, list[str]]` against every parameter of `search`, so the splat
  fails on `workspaces`. Not worth widening a signature or a `# ty: ignore`, and
  `scope=` is the ergonomic path anyway.
- **`scope=True` is retrieval-only narrowing**, resolving with no `model` and filtering
  by the content types it scores. It is the same code path as a passed-in `FacetScope`,
  just resolved for you, because `filters()` already falls back to the scored paths when
  there is no completion. No string form (`scope="some-model"`) on purpose: `ask`
  already has a `model=` for answer generation, and two differently-meaning model names
  in one call is a trap. Paying for scope inference stays an explicit
  `ContentType.scope(..., model=...)`. Known ceiling, documented rather than fixed:
  `True` resolves at the endpoint's defaults, so it keeps **every** scored type, up to
  20 — a loose net that on a small taxonomy narrows almost nothing. It can't be
  tightened client-side (the response echoes no per-hit threshold, and inventing a cut
  would be the SDK making retrieval policy), so `max_results=` at resolve time is the
  lever, and the README/docstrings say so instead of implying `True` is precise. Give
  it a `scope_max_results`-style knob only if callers actually ask: that is a second
  way to spell `ContentType.scope()`.
- **`ContentTypeRef = ContentType | ScopedContentType | str`** (content_type.py,
  exported) is the type of every parameter that names a content type: `ask`/`search`'s
  `content_type`, `File.classify`/`unclassify`/`set_attribute`/`clear_attribute`, the
  `FacetAction` constructors, and `ContentType`'s own `parent`/`content_type` args. One
  alias, not a union spelled out fifteen times, because it is one rule — *we accept
  anything with a `.path`*, the annotation counterpart of `_path()`/`_paths()`. It
  earned itself when `ScopedContentType` arrived: duck-typing made a scored hit work at
  runtime while every signature still said `ContentType | str`, so `ty` rejected the
  call the README was recommending. Widening one alias fixed all fifteen. The SDK's
  other coercions (`File | int`, `Tag | int | str`) stay spelled out, they have two
  members and no third is coming; alias a union once a *third* accepted type shows up,
  not before.
- **`relevance_scoring` on `scope()` is `Literal[RelevanceScoring.none] | None`**, since
  the endpoint accepts only `"none"` or nothing while the shared enum has three members.
  Static typing catches it, and a `ValueError` catches it at runtime too, the same trade
  as `define_attribute`'s missing-`choices` check.

If adding new resources, subclass `_ActiveRecord`: set `_base`/`_resource`, declare the
field schema (narrow `id`), and add `create()`/`save()`. Everything else is inherited.
Only push behavior down into the base when a new resource actually shares it, don't
generalize speculatively for a shape only one subclass needs.

## Generated types

- `make gen-types` runs `datamodel-code-generator` → `lighton/types/api/__init__.py`.
- **Download the schema first**, don't use `--url`: the schema's `$ref` trailing-slash mismatch breaks URL-based resolution.
- Uses `--formatters ruff-check ruff-format` (no black/isort dep), `--use-annotated`, real Enum classes.
- Generated dir is **excluded from ty** (`[tool.ty.src]`): it's machine output validated by pydantic at runtime; chasing type-checker-perfect codegen isn't worth it. Call sites are still type-checked.
- Treat the file as read-only; re-run `make gen-types` to update.

## Release

> **Agents: never cut a release unless the user explicitly asks in that message.**
> `make release` / pushing a `v*` tag publishes a public GitHub Release and is
> effectively irreversible. Bumping versions, editing release files, or planning a
> release is fine on request; *triggering* one requires an explicit, current
> instruction, prior approval for other work never carries over to this.

- **One command:** `make release VERSION=X.Y.Z [DESC="..."]`. It guards (semver, clean
  tree, on `main`, tag not already present), then `uv version` (bumps `pyproject.toml` +
  `uv.lock` together), commits `chore(release): vX.Y.Z`, tags `vX.Y.Z`, and pushes.
  `DESC` (optional) becomes the **annotated tag message**, free-text release notes.
- The pushed tag fires `.github/workflows/release.yml`: it re-checks `tag == uv version`,
  `uv build`s the sdist+wheel, runs **git-cliff** (`cliff.toml`, conventional-commit
  grouping), prepends the annotated-tag message (the `DESC`) above the changelog,
  publishes to PyPI, `gh release create`s with the artifacts attached, and finally
  announces on Slack.
- **Changelog credits contributors** via `commit.author.name` in `cliff.toml`, which
  squash-merged PRs carry from the PR author. Deliberately the git name and not a
  GitHub `@handle`: a handle would auto-link in a release but needs `[remote.github]`
  plus a token, and would make the changelog un-renderable offline. Note git author
  names are whatever each contributor configured, so spelling can vary between commits.
- **Slack announcement** is the last step, posting the assembled notes to the
  `RELEASE_SLACK_WEBHOOK_URL` repo secret. It **skips with a warning when the secret is
  absent**, so a fork or a repo without Slack still releases cleanly. The notes are
  markdown and Slack speaks mrkdwn, so the step escapes `& < >` first (they are markup
  to Slack, and an unescaped `<SDK>` in a commit message would silently vanish), then
  rewrites `### x` and `**bold**` to `*x*`, and caps the body well under Slack's 40k
  limit; the linked release always carries the full text. The payload is built with
  `jq --arg`, never string interpolation, so quotes and `$` in a commit message can't
  break the JSON. It runs **after** the release exists, so a webhook failure can never
  cost you the release, but it does fail the job loudly rather than announcing nothing
  in silence.
- **Version is single-source:** `pyproject.toml`. `__version__` in `lighton/__init__.py`
  reads it via `importlib.metadata.version("lighton")`, don't hard-code it back.
- Artifacts are attached to the release **and** published to PyPI (`uv publish`, `PYPI_PUBLISH_TOKEN` secret).

## Conventions

- **Absolute imports only** (`from lighton.x import y`), no relative. Caveat: keep any runtime `LightOn` import inside a function or `TYPE_CHECKING` to avoid cycles (`__init__` imports `_client`).
- **No inline imports**, all imports at module top. (Test self-checks went to `tests/` precisely so their imports could be top-level without circular issues.)
- **Tests**: pytest, fixtures + `pytest.raises`. `pythonpath = ["."]` so tests import the source tree directly (independent of the editable-install finder, which goes stale when new modules are added). Mock HTTP via `httpx.MockTransport`. The suite never touches the network; the live-API
check is `tests/e2e/cli.py` (`make e2e`), a step-per-feature typer CLI that creates a
throwaway workspace, runs every SDK verb against `tests/e2e/documents/`, and deletes what
it made. Add a step there when you add a feature. The `facet_filters` step needs a
classified file, so `content_types` leaves the file classified (with an attribute set)
the way `tags` leaves it tagged; on a tenant with an empty taxonomy `_seed_taxonomy()`
builds two throwaway roots through the taxonomy writes themselves (`ContentType.define`/
`define_attribute`/`batch`, which doubles as their live check) and registers the
cascading `undefine` teardown.
- **Tooling**: ruff (lint + format), ty (type check), pytest, all enforced via pre-commit. `ty` has no autofix; it blocks on errors.
- **uv.lock**: re-stage it after any dependency change before committing, or the ty pre-commit hook (which runs through `uv` and re-resolves) will report a lockfile modification and fail the commit.
- New deps: prefer stdlib → installed dep → a few lines, before adding anything. Mark deliberate simplifications with `ponytail:` comments.
- Non-trivial logic leaves one runnable test behind.
- **Docstrings (public API)**: every public function/method has a docstring documenting
  each argument and the return value (Google-style `Args:`/`Returns:`, plus `Raises:`
  when it raises deliberately). `self`/`cls` are omitted. Private helpers (`_`-prefixed)
  and self-evident one-liners are exempt, don't pad them. Keep it about behavior and
  contract, not a restatement of the signature.
- **Model fields**: every field on a hand-written pydantic model carries a
  `Field(description=...)`, the description is the field's documentation (drives IDE
  hints, JSON schema, and generated docs). Use `Field` keyword args for the default too
  (`Field(None, description=...)`, `Field(default_factory=list, description=...)`); don't
  mix a bare default with a `Field`. This applies to the curated schemas at the package
  root, NOT the generated `types/api/` (regenerated), those already carry descriptions
  from the OpenAPI schema.
- **Docs code examples use the context-manager pattern**: every README/docstring snippet
  that instantiates a client does so as `with LightOn() as client:` (the client implements
  `__enter__`/`__exit__` and closes its httpx pool on exit), not a bare `client = LightOn()`.
  Snippets that only *use* a client may assume one opened that way rather than repeating it.
- **No em-dashes in documentation** (`—`): not in README, AGENTS.md, docstrings, or code
  comments. Use a comma, colon, parentheses, or two sentences instead.
- **Keep the README Contents (table of contents) in sync**: whenever you add, remove,
  rename, or reorder a `##` section in `README.md`, update the `## Contents` list in the
  same change (matching order and GitHub anchor slugs). Don't let it drift.
