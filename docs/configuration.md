# Configuration, errors, API keys

- [Client options](#client-options)
- [Rate limits](#rate-limits)
- [Errors](#errors)
- [API keys](#api-keys)

## Client options

`LightOn()` reads `LIGHTON_API_KEY` and talks to `https://api.lighton.ai`. To use another
deployment, or change a timeout, pass a configuration:

```python
import httpx

from lighton import LightOn, LightOnConfiguration

config = LightOnConfiguration(
    base_url="https://lighton.internal.acme.com",     # the host only, no path
    timeout=httpx.Timeout(600.0, connect=5.0),
)
with LightOn(api_key="...", config=config) as client:
    print(client.search("onboarding policy").results)
```

| Field | Default | What it does |
|---|---|---|
| `base_url` | `https://api.lighton.ai` | Which deployment to call |
| `timeout` | 5 s to connect, 120 s to read | An `httpx.Timeout`; raise it for slow parses |
| `retries` | `3` | Retries when the connection fails, not on HTTP errors |
| `max_requests_per_minute` | `1000` | Paces every request; `None` turns it off |
| `rate_limit_retries` | `3` | Retries after a 429; `0` turns it off |
| `transport` | `None` | A custom `httpx.BaseTransport`: a proxy, or a mock in tests |

The API key isn't part of the configuration, so you can share or log one safely.

## Rate limits

The client stays under 1000 requests per minute, the API's limit for most endpoints. If
it still gets a 429, it waits for the time the API asks and retries. Change
`max_requests_per_minute` if your account has another limit.

## Errors

Every exception the API causes descends from `LightOnError`:

```python
from lighton.exceptions import LightOnAPIError, NotFoundError

try:
    client.parse(path="report.pdf")
except NotFoundError:
    ...
except LightOnAPIError as e:
    print(e.status_code, e)
```

| Exception | When |
|---|---|
| `LightOnConnectionError` | The request never reached the API |
| `MalformedResponseError` | The API answered with something that isn't JSON |
| `StreamError` | A streamed `ask` failed partway |
| `LightOnAPIError` | Any HTTP error, parent of all those below |
| `AuthenticationError` | 401: missing or wrong API key |
| `PermissionDeniedError` | 403: valid key, not allowed here |
| `NotFoundError` | 404 |
| `RateLimitError` | 429, once retries are spent; has `retry_after`, in seconds |
| `ServerError` | 5xx, never retried |
| `MaintenanceError` | A 503 for planned maintenance; a kind of `ServerError` |

A `LightOnAPIError` carries:

| Attribute | What it holds |
|---|---|
| `status_code` | The HTTP status |
| `body` | The error exactly as the API sent it |
| `fields` | The invalid fields of a 422, by name; `{}` otherwise |
| `index` | The position of the failing action in a [batch](content-types.md#send-many-changes-at-once); `None` otherwise |

Invalid fields are also in the message, so a traceback is enough to find them:

```
LightOnAPIError: 422 Unprocessable Entity: One or more fields failed validation.
(choices: must be a non-empty list; title: may not be blank)
```

To handle them in code:

```python
try:
    client.search("termination clause", max_results=1000)
except LightOnAPIError as e:
    for name, errors in e.fields.items():
        for err in errors:
            print(name, err["error"], err["detail"])
```

## API keys

The secret is available once, right after `create()`:

```python
from lighton import ApiKey, ApiKeyScope, Role

key = ApiKey(
    name="ci-pipeline",
    scopes=[ApiKeyScope(workspace_id=42, role=Role.viewer)],   # omit for full access
).create(client)
print(key.key.get_secret_value())              # store it now

for k in ApiKey.list(client):
    print(k.id, k.name, k.prefix)

key.name = "ci-pipeline-v2"
key.save()
key.delete()
```
