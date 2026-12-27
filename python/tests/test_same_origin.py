"""Tests for genekit.same_origin.

"Host mode" means ``allowed_origins=None``; "listed mode" means ``["https://app.example"]``.

Boundary Matrix
===============

Dimension A — host mode decision
------------------------------------------------------------------
| Cell | Case                                  | Expected                          |
|------|---------------------------------------|-----------------------------------|
| A1   | Sec-Fetch-Site same-origin / none     | allowed, whatever Origin says     |
| A2   | same-site, cross-site, "", unknown    | refused                           |
| A3   | no metadata, Origin equals Host       | allowed, case ignored             |
| A4   | no metadata, any mismatch or garbage  | refused                           |
| A5   | scheme differs, host equal            | allowed (documented limit)        |

Dimension B — listed mode decision
------------------------------------------------------------------
| Cell | Case                                  | Expected                          |
|------|---------------------------------------|-----------------------------------|
| B1   | Origin listed / unlisted              | decides alone                     |
| B2   | DNS rebinding                         | refused; host mode allows         |
| B3   | no Origin                             | Sec-Fetch-Site decides            |

Dimension C — absent and repeated headers
------------------------------------------------------------------
| Cell | Case                                  | Expected                          |
|------|---------------------------------------|-----------------------------------|
| C1   | neither header                        | equals allow_missing              |
| C2   | deciding header repeated              | refused                           |

Dimension D — argument validation
------------------------------------------------------------------
| Cell | Case                                  | Expected                          |
|------|---------------------------------------|-----------------------------------|
| D1   | entry no browser could send, or empty | ValueError                        |
| D2   | a single str as a collection          | TypeError                         |
| D3   | mixed case, explicit port             | matches the lower-case Origin     |

Dimension E — middleware
------------------------------------------------------------------
| Cell | Case                                  | Expected                          |
|------|---------------------------------------|-----------------------------------|
| E1   | refused request                       | 403, app and receive untouched    |
| E2   | allowed request                       | same scope, receive, send         |
| E3   | safe, unsafe and custom methods       | only safe ones skip the check     |
| E4   | root_path prefix                      | stripped on segment boundary      |
| E5   | guards False / raising                | passes / propagates               |
| E6   | custom refusal app                    | its answer is sent                |
| E7   | non-http scope                        | passes                            |
| E8   | odd or missing headers                | no exception                      |
| E9   | hostile path and query in the log     | one escaped line, no query        |
| E10  | options and repeated headers, on ASGI | same answers as the pure function |

Dimension F — properties (hypothesis)
------------------------------------------------------------------
| Cell | Case                                  | Expected                          |
|------|---------------------------------------|-----------------------------------|
| F1   | any input                             | a bool, no exception              |
| F2   | foreign metadata in host mode         | refused                           |
| F3   | listed mode with an Origin            | only Origin matters               |
| F4   | allow_missing                         | matters only without headers      |

Dimension G — documentation
------------------------------------------------------------------
| Cell | Case                                  | Expected                          |
|------|---------------------------------------|-----------------------------------|
| G1   | doctest.testmod on the module         | examples ran, none failed         |

Concurrency — one guard serves interleaved requests; each gets its own answer.
"""

from __future__ import annotations

import asyncio
import doctest
import json
import logging
from collections.abc import MutableMapping, Sequence
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from genekit import same_origin
from genekit.same_origin import SameOriginWriteGuard, is_same_origin

_APP_ORIGIN = "https://app.example"
_LISTED = [_APP_ORIGIN]
_MODES: list[list[str] | None] = [None, _LISTED]

_Scope = MutableMapping[str, Any]
_Message = MutableMapping[str, Any]


class _Probe:
    """An ASGI app that records its arguments and answers 204."""

    def __init__(self) -> None:
        self.calls: list[tuple[Any, Any, Any]] = []

    @property
    def called(self) -> bool:
        return bool(self.calls)

    async def __call__(self, scope: _Scope, receive: Any, send: Any) -> None:
        self.calls.append((scope, receive, send))
        await send({"type": "http.response.start", "status": 204, "headers": []})
        await send({"type": "http.response.body", "body": b""})


def _scope(
    method: str = "POST",
    path: str = "/x",
    root_path: str = "",
    headers: Sequence[tuple[bytes, bytes]] = (),
) -> _Scope:
    return {
        "type": "http",
        "method": method,
        "path": path,
        "root_path": root_path,
        "headers": list(headers),
    }


def _run(app: Any, scope: _Scope) -> tuple[list[_Message], int]:
    """Send one request through ``app``; return what it sent and how often it called receive."""
    sent: list[_Message] = []
    receives = 0

    async def receive() -> _Message:
        nonlocal receives
        receives += 1
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message: _Message) -> None:
        sent.append(message)

    asyncio.run(app(scope, receive, send))
    return sent, receives


def _drive(
    guard_kwargs: dict[str, Any],
    *,
    method: str = "POST",
    path: str = "/x",
    root_path: str = "",
    headers: Sequence[tuple[bytes, bytes]] = (),
) -> tuple[bool, list[_Message], int]:
    probe = _Probe()
    guard = SameOriginWriteGuard(probe, **guard_kwargs)
    sent, receives = _run(guard, _scope(method, path, root_path, headers))
    return probe.called, sent, receives


_CROSS_SITE = [(b"sec-fetch-site", b"cross-site")]
_SAME_ORIGIN = [(b"sec-fetch-site", b"same-origin")]


@pytest.mark.parametrize(
    ("site", "expected"),
    [
        ("same-origin", True),
        ("none", True),
        ("Same-Origin", True),
        ("same-site", False),
        ("cross-site", False),
        ("", False),
        ("bogus", False),
    ],
)
def test_metadata_decides_in_host_mode(site: str, expected: bool) -> None:
    # An Origin that would give the opposite answer proves the metadata decided.
    origin = "https://other.example" if expected else _APP_ORIGIN
    result = is_same_origin(sec_fetch_site=[site], origin=[origin], host=["app.example"])
    assert result is expected


@pytest.mark.parametrize(
    ("origin", "host", "expected"),
    [
        (_APP_ORIGIN, ["app.example"], True),
        ("HTTPS://APP.example", ["App.Example"], True),
        ("https://app.example:8443", ["app.example:8443"], True),
        ("https://app.example:8443", ["app.example:9000"], False),
        ("https://app.example:8443", ["app.example"], False),
        ("https://other.example", ["app.example"], False),
        ("null", ["app.example"], False),
        ("", ["app.example"], False),
        ("", [""], False),
        ("https://", [""], False),
        ("null", [""], False),
        ("https://app.example/x", ["app.example"], False),
        (_APP_ORIGIN, [], False),
        (_APP_ORIGIN, ["app.example", "app.example"], False),
    ],
)
def test_origin_against_host_without_metadata(origin: str, host: list[str], expected: bool) -> None:
    assert is_same_origin(sec_fetch_site=[], origin=[origin], host=host) is expected


def test_scheme_is_not_compared_in_host_mode() -> None:
    assert is_same_origin(sec_fetch_site=[], origin=["http://app.example"], host=["app.example"])


@pytest.mark.parametrize(
    ("origin", "site", "expected"),
    [
        (_APP_ORIGIN, "cross-site", True),
        ("https://other.example", "same-origin", False),
        ("null", "same-origin", False),
        ("http://app.example", "same-origin", False),
    ],
)
def test_listed_origin_decides_alone(origin: str, site: str, expected: bool) -> None:
    result = is_same_origin(
        sec_fetch_site=[site], origin=[origin], host=["app.example"], allowed_origins=_LISTED
    )
    assert result is expected


def test_listed_mode_stops_dns_rebinding() -> None:
    def check(allowed_origins: list[str] | None) -> bool:
        return is_same_origin(
            sec_fetch_site=["same-origin"],
            origin=["https://rebound.example"],
            host=["rebound.example"],
            allowed_origins=allowed_origins,
        )

    assert check(_LISTED) is False
    assert check(None) is True


@pytest.mark.parametrize(("site", "expected"), [("same-origin", True), ("same-site", False)])
def test_metadata_decides_in_listed_mode_without_origin(site: str, expected: bool) -> None:
    result = is_same_origin(
        sec_fetch_site=[site], origin=[], host=["app.example"], allowed_origins=_LISTED
    )
    assert result is expected


@pytest.mark.parametrize("allowed_origins", _MODES)
@pytest.mark.parametrize("allow_missing", [False, True])
def test_missing_headers_follow_allow_missing(
    allowed_origins: list[str] | None, allow_missing: bool
) -> None:
    result = is_same_origin(
        sec_fetch_site=[],
        origin=[],
        host=["app.example"],
        allowed_origins=allowed_origins,
        allow_missing=allow_missing,
    )
    assert result is allow_missing


@pytest.mark.parametrize(
    ("sites", "origins", "allowed_origins"),
    [
        (["same-origin", "same-origin"], [], None),
        (["same-origin", "same-origin"], [], _LISTED),
        ([], [_APP_ORIGIN, _APP_ORIGIN], None),
        ([], [_APP_ORIGIN, _APP_ORIGIN], _LISTED),
    ],
)
def test_repeated_header_is_refused(
    sites: list[str], origins: list[str], allowed_origins: list[str] | None
) -> None:
    assert not is_same_origin(
        sec_fetch_site=sites,
        origin=origins,
        host=["app.example"],
        allowed_origins=allowed_origins,
        allow_missing=True,
    )


@pytest.mark.parametrize(
    "allowed_origins",
    [
        [],
        [""],
        ["null"],
        ["app.example"],
        ["://app.example"],
        ["https://"],
        ["https://app.example/"],
        ["https://app.example/path"],
        ["https://app.example?q=1"],
        ["https://app.example#f"],
        ["https://user@app.example"],
        ["https://app example"],
        ["https://a:443"],
        ["http://a:80"],
        ["https://*.app.example"],
        ["https://bücher.example"],
        ["https://app.example:"],
        ["https://app.example:0443"],
        ["https://app.example:port"],
        ["https://:8443"],
        [_APP_ORIGIN, "bad"],
    ],
)
def test_bad_allowed_origins_rejected(allowed_origins: list[str]) -> None:
    with pytest.raises(ValueError, match="allowed_origins"):
        is_same_origin(sec_fetch_site=[], origin=[], host=[], allowed_origins=allowed_origins)
    with pytest.raises(ValueError, match="allowed_origins"):
        SameOriginWriteGuard(_Probe(), allowed_origins=allowed_origins)


def test_str_collections_rejected() -> None:
    with pytest.raises(TypeError, match="allowed_origins"):
        is_same_origin(sec_fetch_site=[], origin=[], host=[], allowed_origins=_APP_ORIGIN)
    with pytest.raises(TypeError, match="allowed_origins"):
        SameOriginWriteGuard(_Probe(), allowed_origins=_APP_ORIGIN)
    with pytest.raises(TypeError, match="safe_methods"):
        SameOriginWriteGuard(_Probe(), safe_methods="GET")


def test_allowed_origin_case_and_port() -> None:
    assert is_same_origin(
        sec_fetch_site=[],
        origin=["https://app.example:8443"],
        host=[],
        allowed_origins=["HTTPS://App.Example:8443"],
    )


@pytest.mark.parametrize(
    "origin",
    ["http://[::1]", "http://[::1]:8000", "https://xn--bcher-kva.example", "http://app:443"],
)
def test_unusual_but_sendable_origins_accepted(origin: str) -> None:
    assert is_same_origin(sec_fetch_site=[], origin=[origin], host=[], allowed_origins=[origin])


def test_refusal_never_reaches_app_or_body() -> None:
    called, sent, receives = _drive({}, headers=_CROSS_SITE)
    assert not called
    assert receives == 0
    start, body = sent
    assert start["status"] == 403
    headers = dict(start["headers"])
    assert headers[b"content-type"] == b"application/json"
    assert headers[b"content-length"] == str(len(body["body"])).encode()
    assert json.loads(body["body"])["detail"]


def test_allowed_request_passes_unchanged() -> None:
    probe = _Probe()
    guard = SameOriginWriteGuard(probe)
    scope = _scope(headers=_SAME_ORIGIN)

    async def receive() -> _Message:
        return {"type": "http.request"}

    async def send(_message: _Message) -> None:
        return None

    asyncio.run(guard(scope, receive, send))
    assert len(probe.calls) == 1
    got_scope, got_receive, got_send = probe.calls[0]
    assert got_scope is scope
    assert got_receive is receive
    assert got_send is send


@pytest.mark.parametrize(
    ("method", "reached"),
    [
        ("GET", True),
        ("HEAD", True),
        ("OPTIONS", True),
        ("POST", False),
        ("PUT", False),
        ("PATCH", False),
        ("DELETE", False),
        ("TRACE", False),
        ("get", False),
        ("X-CUSTOM", False),
    ],
)
def test_only_safe_methods_skip_the_check(method: str, reached: bool) -> None:
    called, _, _ = _drive({}, method=method, headers=_CROSS_SITE)
    assert called is reached


def test_custom_safe_methods() -> None:
    kwargs: dict[str, Any] = {"safe_methods": ["GET", "QUERY"]}
    assert _drive(kwargs, method="QUERY", headers=_CROSS_SITE)[0]
    assert not _drive(kwargs, method="HEAD", headers=_CROSS_SITE)[0]


@pytest.mark.parametrize(
    ("path", "root_path", "expected"),
    [
        ("/app/api/x", "/app", "/api/x"),
        ("/app", "/app", ""),
        ("/application/x", "/app", "/application/x"),
        ("/api/x", "/app", "/api/x"),
        ("/api/x", "", "/api/x"),
    ],
)
def test_guards_sees_path_without_root_path(path: str, root_path: str, expected: str) -> None:
    seen: list[str] = []

    def guards(route: str) -> bool:
        seen.append(route)
        return True

    _drive({"guards": guards}, path=path, root_path=root_path, headers=_CROSS_SITE)
    assert seen == [expected]


def test_unguarded_path_passes() -> None:
    called, _, _ = _drive({"guards": lambda _path: False}, headers=_CROSS_SITE)
    assert called


def test_guards_error_does_not_reach_app() -> None:
    def guards(_path: str) -> bool:
        raise RuntimeError("boom")

    probe = _Probe()
    with pytest.raises(RuntimeError, match="boom"):
        _run(SameOriginWriteGuard(probe, guards=guards), _scope(headers=_CROSS_SITE))
    assert not probe.called


def test_custom_refusal_app() -> None:
    async def teapot(_scope: _Scope, _receive: Any, send: Any) -> None:
        await send({"type": "http.response.start", "status": 418, "headers": []})
        await send({"type": "http.response.body", "body": b""})

    called, sent, _ = _drive({"refuse": teapot}, headers=_CROSS_SITE)
    assert not called
    assert sent[0]["status"] == 418


@pytest.mark.parametrize(
    "scope",
    [
        {"type": "lifespan"},
        {"type": "websocket", "path": "/x", "headers": _CROSS_SITE},
    ],
)
def test_other_scopes_pass(scope: _Scope) -> None:
    probe = _Probe()
    _run(SameOriginWriteGuard(probe), scope)
    assert probe.called


def test_missing_headers_key_and_mixed_case_names() -> None:
    probe = _Probe()
    sent, _ = _run(SameOriginWriteGuard(probe), {"type": "http", "method": "POST", "path": "/x"})
    assert not probe.called
    assert sent[0]["status"] == 403
    assert _drive({}, headers=[(b"Sec-Fetch-Site", b"same-origin")])[0]
    assert not _drive({"allow_missing": True}, headers=[(b"Sec-Fetch-Site", b"cross-site")])[0]


_ORIGIN = (b"origin", _APP_ORIGIN.encode())
_EVIL_ORIGIN = (b"origin", b"https://evil.example")
_HOST = (b"host", b"app.example")


@pytest.mark.parametrize(
    ("guard_kwargs", "headers", "reached"),
    [
        ({}, [_ORIGIN, _HOST], True),
        ({"allow_missing": True}, [], True),
        ({"allowed_origins": _LISTED}, [_ORIGIN, *_CROSS_SITE], True),
        ({"allowed_origins": _LISTED}, [_EVIL_ORIGIN, *_SAME_ORIGIN], False),
        # Both orders, so that neither a first-wins nor a last-wins header lookup passes.
        ({}, [*_SAME_ORIGIN, *_CROSS_SITE], False),
        ({}, [*_CROSS_SITE, *_SAME_ORIGIN], False),
        ({"allowed_origins": _LISTED}, [_ORIGIN, _EVIL_ORIGIN], False),
        ({"allowed_origins": _LISTED}, [_EVIL_ORIGIN, _ORIGIN], False),
        ({}, [_ORIGIN, _HOST, (b"host", b"evil.example")], False),
        ({}, [_ORIGIN, (b"host", b"evil.example"), _HOST], False),
    ],
)
def test_middleware_hands_options_and_every_header_value_to_the_policy(
    guard_kwargs: dict[str, Any], headers: list[tuple[bytes, bytes]], reached: bool
) -> None:
    called, _, _ = _drive(guard_kwargs, headers=headers)
    assert called is reached


def test_non_ascii_header_bytes() -> None:
    headers = [(b"origin", b"https://\xff"), (b"host", b"app.example")]
    called, sent, _ = _drive({}, headers=headers)
    assert not called
    assert sent[0]["status"] == 403


def test_refusal_log_is_safe(caplog: pytest.LogCaptureFixture) -> None:
    scope = _scope(path="/a\nb", headers=_CROSS_SITE)
    scope["query_string"] = b"token=s3cret"
    with caplog.at_level(logging.WARNING, logger="genekit.same_origin"):
        _run(SameOriginWriteGuard(_Probe()), scope)
    (record,) = caplog.records
    assert record.levelno == logging.WARNING
    message = record.getMessage()
    assert "\n" not in message
    assert "s3cret" not in message


def test_concurrent_requests_do_not_mix() -> None:
    async def app(scope: _Scope, _receive: Any, send: Any) -> None:
        await asyncio.sleep(0)
        await send({"type": "http.response.start", "status": 204, "headers": []})

    guard = SameOriginWriteGuard(app)

    async def request(site: bytes) -> int:
        statuses: list[int] = []

        async def receive() -> _Message:
            return {"type": "http.request"}

        async def send(message: _Message) -> None:
            await asyncio.sleep(0)
            if message["type"] == "http.response.start":
                statuses.append(message["status"])

        await guard(_scope(headers=[(b"sec-fetch-site", site)]), receive, send)
        return statuses[0]

    async def main() -> list[int]:
        sites = [b"same-origin", b"cross-site"] * 50
        return await asyncio.gather(*(request(site) for site in sites))

    assert asyncio.run(main()) == [204, 403] * 50


_values = st.lists(st.text(), max_size=3)


@given(sites=_values, origins=_values, hosts=_values, allowed=st.sampled_from(_MODES))
def test_property_never_raises(
    sites: list[str], origins: list[str], hosts: list[str], allowed: list[str] | None
) -> None:
    result = is_same_origin(
        sec_fetch_site=sites, origin=origins, host=hosts, allowed_origins=allowed
    )
    assert isinstance(result, bool)


@given(
    site=st.text().filter(lambda s: s.lower() not in {"same-origin", "none"}),
    origins=_values,
    hosts=_values,
    allow_missing=st.booleans(),
)
def test_property_foreign_metadata_always_refused_in_host_mode(
    site: str, origins: list[str], hosts: list[str], allow_missing: bool
) -> None:
    assert not is_same_origin(
        sec_fetch_site=[site], origin=origins, host=hosts, allow_missing=allow_missing
    )


@given(
    origins=st.lists(st.one_of(st.just(_APP_ORIGIN), st.text()), min_size=1, max_size=3),
    sites=_values,
    hosts=_values,
    allow_missing=st.booleans(),
)
def test_property_listed_mode_with_origin_ignores_everything_else(
    origins: list[str], sites: list[str], hosts: list[str], allow_missing: bool
) -> None:
    result = is_same_origin(
        sec_fetch_site=sites,
        origin=origins,
        host=hosts,
        allowed_origins=_LISTED,
        allow_missing=allow_missing,
    )
    assert result is (len(origins) == 1 and origins[0].lower() == _APP_ORIGIN)


@given(sites=_values, origins=_values, hosts=_values, allowed=st.sampled_from(_MODES))
def test_property_allow_missing_matters_only_without_headers(
    sites: list[str], origins: list[str], hosts: list[str], allowed: list[str] | None
) -> None:
    def check(allow_missing: bool) -> bool:
        return is_same_origin(
            sec_fetch_site=sites,
            origin=origins,
            host=hosts,
            allowed_origins=allowed,
            allow_missing=allow_missing,
        )

    assert (check(False) != check(True)) is (not sites and not origins)


def test_docstring_examples_run() -> None:
    result = doctest.testmod(same_origin)
    assert result.attempted > 0
    assert result.failed == 0
