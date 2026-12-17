"""End-of-life warnings for deprecated API endpoints.

The API stamps RFC 8594 headers on every response from a deprecated endpoint:
`Deprecation: true`, `Sunset: <HTTP-date>` (the date it stops working) and, when a
replacement exists, `Link: <path>; rel="successor-version"`. Every response the client
receives passes through here, so a developer learns the removal date from the call
itself rather than from the endpoint breaking.

Warned once per endpoint per process: ids in the path are collapsed, so a loop over
files warns once, not once per file.
"""

from __future__ import annotations

import re
import threading
import warnings
from datetime import UTC, date
from email.utils import parsedate_to_datetime

import httpx

SUNSET_HEADER = "Sunset"
LINK_HEADER = "Link"

_SUCCESSOR = re.compile(r'<\s*([^>]+?)\s*>\s*;\s*rel\s*=\s*"?successor-version"?', re.I)
_UUID = re.compile(
    r"\A[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\Z", re.I
)
_ID_PLACEHOLDER = "{id}"

# Process-wide, not per client: a caller that builds a client per request would
# otherwise be warned on every request. Guarded by a lock for threaded batch uploads.
_warned: set[str] = set()
_lock = threading.Lock()


class EndOfLifeWarning(UserWarning):
    """An endpoint the SDK just called has a published end-of-life date.

    A `UserWarning` subclass, so it is shown by default (unlike `DeprecationWarning`)
    and can still be silenced on its own:
    `warnings.filterwarnings("ignore", category=EndOfLifeWarning)`.
    """


def warn_on_end_of_life(response: httpx.Response) -> None:
    """Warn, once per endpoint, that a response carried an end-of-life date.

    Does nothing unless the response carries a parseable `Sunset` header, so a call to
    a live endpoint is untouched. Deduplicated per process on the request's method and
    path with ids collapsed, so repeated calls (and 429 retries) warn once.

    Args:
        response: The response just received, successful or not. Deprecation headers
            ride every response from a deprecated endpoint, errors included.
    """
    end_of_life = _end_of_life(response.headers.get(SUNSET_HEADER))
    if end_of_life is None:
        return
    endpoint = _endpoint(response.request)
    with _lock:
        if endpoint in _warned:
            return
        _warned.add(endpoint)
    successor = _successor(response.headers.get(LINK_HEADER))
    warnings.warn(
        _message(endpoint, end_of_life, successor),
        EndOfLifeWarning,
        stacklevel=2,  # the transport frame that made the call
    )


def _end_of_life(sunset: str | None) -> date | None:
    """The `Sunset` header as a date; None when absent or unparseable (never raises)."""
    if not sunset:
        return None
    try:
        parsed = parsedate_to_datetime(sunset)
    except (TypeError, ValueError):
        return None
    if parsed.tzinfo is None:  # an HTTP-date carries a zone; `-0000` parses without one
        return parsed.date()
    return parsed.astimezone(UTC).date()


def _endpoint(request: httpx.Request) -> str:
    """`METHOD /path` with ids collapsed, so /files/1 and /files/2 are one endpoint."""
    path = "/".join(
        _ID_PLACEHOLDER if _is_id(segment) else segment
        for segment in request.url.path.split("/")
    )
    return f"{request.method} {path}"


def _is_id(segment: str) -> bool:
    return segment.isdigit() or bool(_UUID.match(segment))


def _successor(link: str | None) -> str | None:
    """The replacement path from a `Link: <path>; rel="successor-version"` header."""
    match = _SUCCESSOR.search(link) if link else None
    return match.group(1) if match else None


def _message(endpoint: str, end_of_life: date, successor: str | None) -> str:
    replacement = f" Use {successor} instead." if successor else ""
    return (
        f"{endpoint} is deprecated and stops working on "
        f"{end_of_life.isoformat()}.{replacement}"
    )
