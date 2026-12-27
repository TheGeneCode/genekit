"""Same-origin write guard: refuse state-changing requests sent by another site's page.

The decision this module encodes: a browser says where a request came from, in headers a page
cannot forge, so cross-site request forgery can be refused without a token. The recurring gaps it
exists to prevent are trusting ``SameSite`` cookies alone, which let a sibling subdomain through;
matching a path that still carries a mount prefix, which fails open; and taking one copy of a
repeated header at face value.

The policy, for a method that can change state:

* **The app's address is not configured** (``allowed_origins=None``). ``Sec-Fetch-Site`` decides
  when present: ``same-origin`` and ``none`` (the user typed the address or used a bookmark) pass,
  anything else is refused, ``same-site`` included. Without it, ``Origin`` must name the same host
  and port as ``Host``. The browser computes ``Sec-Fetch-Site`` itself, so a proxy that rewrites
  ``Host`` does no harm while it is present.
* **The app's address is configured.** A present ``Origin`` must be listed, whatever
  ``Sec-Fetch-Site`` says, and that header decides only when there is no ``Origin``. This is the
  stricter mode: it also stops DNS rebinding, where a hostile name points at the app and every
  header honestly agrees that the request is same-origin.
* **Neither header is present.** Refused, unless the caller passes ``allow_missing=True``. Every
  current browser sends at least one, so this is a script, and a script holds no cookie that another
  site could borrow. Passing is safe for a cookie login; refusing also covers an app that trusts
  the network a request arrives from.
* **A repeated header** is refused rather than guessed about.

Limits. This is not authentication. ``Host`` carries no scheme, so without ``Sec-Fetch-Site`` an
``http`` page can pass as its ``https`` twin; HSTS closes that. Browsers send ``Sec-Fetch-Site``
only to https and localhost, so an app on plain http relies on ``Origin``. A page with the
``no-referrer`` policy sends ``Origin: null`` with a plain form post, which is refused whenever
``Origin`` decides. WebSocket handshakes are not checked.

Neither the standard library nor Starlette has such a guard. Token-based packages need a form or
cookie round trip that a JSON API lacks. The order of checks follows Go's
``net/http.CrossOriginProtection``.
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable, Collection, MutableMapping, Sequence
from typing import Any

__all__ = ["SameOriginWriteGuard", "is_same_origin"]

logger = logging.getLogger(__name__)

# The ASGI types, spelled as in starlette.types so that add_middleware() type-checks.
_Scope = MutableMapping[str, Any]
_Message = MutableMapping[str, Any]
_Receive = Callable[[], Awaitable[_Message]]
_Send = Callable[[_Message], Awaitable[None]]
_ASGIApp = Callable[[_Scope, _Receive, _Send], Awaitable[None]]

_SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
_OWN_SITES = frozenset({"same-origin", "none"})
_DEFAULT_PORTS = {"http": ":80", "https": ":443"}
_REFUSAL_BODY = b'{"detail":"Cross-origin request refused."}'


def _checked_origins(allowed_origins: Collection[str] | None) -> frozenset[str] | None:
    """Lower-cased origins, or None. Rejects entries that no browser could ever send."""
    if allowed_origins is None:
        return None
    if isinstance(allowed_origins, str):  # `in` on a str would match any substring
        raise TypeError("allowed_origins must be a collection of origins, not a single str")
    checked: set[str] = set()
    for origin in allowed_origins:
        scheme, _, address = origin.lower().partition("://")
        host, colon, port = address.rpartition(":")
        if not colon or "]" in port:  # no port; the last colon is inside an IPv6 address
            host, port = address, ""
            colon = ""
        if (
            not scheme
            or not host
            or not address.isascii()  # browsers send the punycode form
            or any(char in "/?#@*" or char.isspace() for char in address)
            or (colon and (not port.isdigit() or port.startswith("0")))
            or (colon and f":{port}" == _DEFAULT_PORTS.get(scheme))
        ):
            raise ValueError(
                "allowed_origins entries must look like scheme://host[:port] in ASCII, with no "
                f"wildcard, path, trailing slash or default port: {origin!r}"
            )
        checked.add(f"{scheme}://{address}")
    if not checked:
        raise ValueError("allowed_origins is empty; pass None to compare Origin with Host")
    return frozenset(checked)


def _is_allowed(
    sites: Sequence[str],
    origins: Sequence[str],
    hosts: Sequence[str],
    own_origins: frozenset[str] | None,
    allow_missing: bool,
) -> bool:
    """The policy in the module docstring, on already-validated arguments."""
    if own_origins is not None and origins:
        return len(origins) == 1 and origins[0].lower() in own_origins
    if sites:
        return len(sites) == 1 and sites[0].lower() in _OWN_SITES
    if origins:
        if len(origins) != 1 or len(hosts) != 1:
            return False
        # "null" (a sandboxed frame) has no "://", so its address is empty and never matches.
        _, _, address = origins[0].lower().partition("://")
        return bool(address) and address == hosts[0].lower()
    return allow_missing


def is_same_origin(
    *,
    sec_fetch_site: Sequence[str],
    origin: Sequence[str],
    host: Sequence[str],
    allowed_origins: Collection[str] | None = None,
    allow_missing: bool = False,
) -> bool:
    """Whether request headers show that a request came from the app's own pages.

    For a framework that is not ASGI; an ASGI app uses :class:`SameOriginWriteGuard`. The caller
    checks the method first, since reads are meant to be reachable from anywhere. Each header is
    given as the list of all its values, empty when absent, so that a repeated one is noticed.

    Args:
        sec_fetch_site: Every ``Sec-Fetch-Site`` value.
        origin: Every ``Origin`` value.
        host: Every ``Host`` value. Not used when ``allowed_origins`` is given.
        allowed_origins: The app's own addresses as ``scheme://host[:port]``, or None to compare
            ``Origin`` with ``Host``.
        allow_missing: The answer when neither ``Sec-Fetch-Site`` nor ``Origin`` is present.

    Returns:
        True if the request may proceed.

    Raises:
        TypeError: ``allowed_origins`` is a single string.
        ValueError: ``allowed_origins`` is empty, or an entry is not a bare origin.

    Examples:
        >>> from genekit.same_origin import is_same_origin
        >>> is_same_origin(sec_fetch_site=["same-site"], origin=[], host=["app.example"])
        False
        >>> is_same_origin(
        ...     sec_fetch_site=[], origin=["https://app.example"], host=["app.example"]
        ... )
        True
        >>> is_same_origin(
        ...     sec_fetch_site=["same-origin"],
        ...     origin=["https://rebound.example"],
        ...     host=["rebound.example"],
        ...     allowed_origins=["https://app.example"],
        ... )
        False
    """
    own_origins = _checked_origins(allowed_origins)
    return _is_allowed(sec_fetch_site, origin, host, own_origins, allow_missing)


def _header_values(scope: _Scope, name: bytes) -> list[str]:
    """Every value of one request header, in order. ``name`` must be lower-case."""
    return [
        value.decode("latin-1") for key, value in scope.get("headers", ()) if key.lower() == name
    ]


def _route_path(scope: _Scope) -> str:
    """The path the router matches on: ``scope["path"]`` without any ``root_path`` prefix."""
    path: str = scope["path"]
    root_path: str = scope.get("root_path", "")
    if root_path and path.startswith(root_path) and path[len(root_path) :][:1] in ("", "/"):
        return path[len(root_path) :]
    return path


async def _refuse_with_json(_scope: _Scope, _receive: _Receive, send: _Send) -> None:
    """The default refusal: a 403 with a JSON ``detail``."""
    headers = [
        (b"content-type", b"application/json"),
        (b"content-length", str(len(_REFUSAL_BODY)).encode("ascii")),
    ]
    await send({"type": "http.response.start", "status": 403, "headers": headers})
    await send({"type": "http.response.body", "body": _REFUSAL_BODY})


class SameOriginWriteGuard:
    """ASGI middleware that refuses state-changing requests from another site's page.

    It answers before the wrapped app runs and never reads the request body. Add it inside any
    middleware that sets response headers, so that a refusal carries them too. Each refusal is
    logged as a warning with the path but never the query string, which may hold a token.

    Args:
        app: The ASGI app to wrap.
        allowed_origins: The app's own addresses as ``scheme://host[:port]``, or None to compare
            ``Origin`` with ``Host``.
        allow_missing: Whether a request with neither ``Sec-Fetch-Site`` nor ``Origin`` passes.
        guards: Called with the request path, without any ``root_path`` prefix; False exempts it.
            None guards every path.
        safe_methods: Methods that are never checked. Compared exactly, in upper case.
        refuse: The ASGI app that answers a refused request; a Starlette response object is one.
            None answers 403 with a JSON ``detail``.

    Raises:
        TypeError: ``allowed_origins`` or ``safe_methods`` is a single string.
        ValueError: ``allowed_origins`` is empty, or an entry is not a bare origin.

    Examples:
        >>> import asyncio
        >>> from genekit.same_origin import SameOriginWriteGuard
        >>> async def app(scope, receive, send):
        ...     await send({"type": "http.response.start", "status": 204, "headers": []})
        ...     await send({"type": "http.response.body", "body": b""})
        >>> def post(site):
        ...     sent = []
        ...     async def receive():
        ...         return {"type": "http.request", "body": b"", "more_body": False}
        ...     async def send(message):
        ...         sent.append(message)
        ...     headers = [(b"sec-fetch-site", site)]
        ...     scope = {"type": "http", "method": "POST", "path": "/save", "headers": headers}
        ...     asyncio.run(SameOriginWriteGuard(app)(scope, receive, send))
        ...     return sent[0]["status"]
        >>> post(b"same-origin"), post(b"cross-site")
        (204, 403)
    """

    def __init__(
        self,
        app: _ASGIApp,
        *,
        allowed_origins: Collection[str] | None = None,
        allow_missing: bool = False,
        guards: Callable[[str], bool] | None = None,
        safe_methods: Collection[str] = _SAFE_METHODS,
        refuse: _ASGIApp | None = None,
    ) -> None:
        if isinstance(safe_methods, str):
            raise TypeError("safe_methods must be a collection of methods, not a single str")
        self._app = app
        self._own_origins = _checked_origins(allowed_origins)
        self._allow_missing = allow_missing
        self._guards = guards
        self._safe_methods = frozenset(safe_methods)
        self._refuse: _ASGIApp = _refuse_with_json if refuse is None else refuse

    async def __call__(self, scope: _Scope, receive: _Receive, send: _Send) -> None:
        """Pass the request to the app unchanged, or answer it with the refusal."""
        if scope["type"] != "http" or scope["method"] in self._safe_methods:
            await self._app(scope, receive, send)
            return
        path = _route_path(scope)
        if self._guards is not None and not self._guards(path):
            await self._app(scope, receive, send)
            return
        sites = _header_values(scope, b"sec-fetch-site")
        origins = _header_values(scope, b"origin")
        hosts = _header_values(scope, b"host")
        if _is_allowed(sites, origins, hosts, self._own_origins, self._allow_missing):
            await self._app(scope, receive, send)
            return
        # %r, because every one of these is text chosen by whoever sent the request.
        logger.warning(
            "refused a cross-origin %.20r %.200r (sec-fetch-site %.60r, origin %.99r, host %.99r)",
            scope["method"],
            path,
            sites,
            origins,
            hosts,
        )
        await self._refuse(scope, receive, send)
