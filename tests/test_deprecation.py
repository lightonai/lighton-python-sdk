"""End-of-life warnings: the RFC 8594 headers a deprecated endpoint stamps.

The API answers a deprecated endpoint with `Deprecation: true`, `Sunset: <HTTP-date>`
and (when a replacement exists) `Link: <path>; rel="successor-version"`. The client
surfaces the sunset date once per endpoint, whatever the call was.
"""

import threading
import warnings

import httpx
import pytest

from lighton import EndOfLifeWarning, LightOn, LightOnConfiguration
from lighton import _deprecation
from lighton import exceptions as exc

# Header forms verbatim from the API's own contract test for its deprecation decorator
# (mission-control common/tests/test_docs.py): IMF-fixdate Sunset, angle-bracketed Link.
SUNSET = "Tue, 30 Jun 2026 00:00:00 GMT"
END_OF_LIFE = "2026-06-30"


@pytest.fixture(autouse=True)
def forget_warned():
    """The warned-endpoint registry is process-wide; each test starts empty."""
    _deprecation._warned.clear()
    yield
    _deprecation._warned.clear()


def make_client(handler) -> LightOn:
    return LightOn(
        "k",
        config=LightOnConfiguration(
            transport=httpx.MockTransport(handler),
            rate_limit_retries=0,
            max_requests_per_minute=None,
        ),
    )


def deprecation_headers(*, successor: str | None = None, sunset=SUNSET) -> dict:
    headers = {"Deprecation": "true"}
    if sunset is not None:
        headers["Sunset"] = sunset
    if successor:
        headers["Link"] = f'<{successor}>; rel="successor-version"'
    return headers


def deprecated(status: int = 200, *, successor: str | None = None, sunset=SUNSET):
    """A handler answering like a deprecated endpoint."""
    headers = deprecation_headers(successor=successor, sunset=sunset)
    return lambda req: httpx.Response(
        status, json={"results": [], "answer": "", "detail": "gone"}, headers=headers
    )


def test_sunset_header_warns_with_the_end_of_life_date():
    client = make_client(deprecated())
    with pytest.warns(EndOfLifeWarning) as caught:
        client.ask("q")
    message = str(caught[0].message)
    assert END_OF_LIFE in message
    assert "POST /api/v3/ask" in message
    assert "deprecated" in message


def test_successor_link_names_the_replacement():
    client = make_client(deprecated(successor="/api/v3/search"))
    with pytest.warns(EndOfLifeWarning, match="Use /api/v3/search instead"):
        client.ask("q")


def test_no_sunset_header_is_silent():
    client = make_client(
        lambda req: httpx.Response(200, json={"answer": "", "results": []})
    )
    with warnings.catch_warnings():
        warnings.simplefilter("error")  # any warning fails the test
        client.ask("q")


def test_unparseable_sunset_is_silent_and_does_not_break_the_call():
    client = make_client(deprecated(sunset="not-a-date"))
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        assert client.ask("q").answer == ""


def test_same_endpoint_warns_once_per_process():
    client = make_client(deprecated())
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        for _ in range(3):
            client.ask("q")
    assert len(caught) == 1


def test_a_second_client_does_not_warn_again():
    handler = deprecated()
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        make_client(handler).ask("q")
        make_client(handler).ask("q")
    assert len(caught) == 1


def test_ids_in_the_path_collapse_to_one_endpoint():
    client = make_client(deprecated())
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        client._request("GET", "/api/v3/files/1")
        client._request("GET", "/api/v3/files/2")
        client._request("GET", "/api/v3/files/ba1d4b2e-6e5a-4b1f-9c2a-0f7e3d8a1c55")
    assert len(caught) == 1
    assert "GET /api/v3/files/{id}" in str(caught[0].message)


def test_a_different_endpoint_warns_on_its_own():
    client = make_client(deprecated())
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        client._request("GET", "/api/v3/files")
        client._request("POST", "/api/v3/files")
        client._request("GET", "/api/v3/tags")
    assert [str(w.message).split(" is ")[0] for w in caught] == [
        "GET /api/v3/files",
        "POST /api/v3/files",
        "GET /api/v3/tags",
    ]


def test_a_streamed_call_warns_too():
    """Streaming is a second transport path; its headers land before the first event."""
    client = make_client(
        lambda req: httpx.Response(
            200, content=b"event: done\ndata: {}\n\n", headers=deprecation_headers()
        )
    )
    with pytest.warns(EndOfLifeWarning, match=END_OF_LIFE):
        list(client.ask("q", stream=True))


def test_warns_on_an_error_response_too():
    """The headers ride every response from a deprecated endpoint, errors included."""
    client = make_client(deprecated(404))
    with pytest.warns(EndOfLifeWarning, match=END_OF_LIFE):
        with pytest.raises(exc.NotFoundError):
            client.ask("q")


def test_concurrent_calls_warn_once():
    client = make_client(deprecated())
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        threads = [threading.Thread(target=client.ask, args=("q",)) for _ in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
    assert len(caught) == 1


@pytest.mark.parametrize(
    "sunset,expected",
    [
        ("Tue, 30 Jun 2026 00:00:00 GMT", "2026-06-30"),
        ("Tue, 30 Jun 2026 23:30:00 +0200", "2026-06-30"),  # 21:30 UTC, same day
        ("Wed, 01 Jul 2026 01:00:00 +0200", "2026-06-30"),  # 23:00 UTC the day before
        ("Tue, 30 Jun 2026 00:00:00 -0000", "2026-06-30"),  # parses without a tzinfo
    ],
)
def test_sunset_is_read_as_a_utc_date(sunset, expected):
    end_of_life = _deprecation._end_of_life(sunset)
    assert end_of_life is not None
    assert end_of_life.isoformat() == expected
