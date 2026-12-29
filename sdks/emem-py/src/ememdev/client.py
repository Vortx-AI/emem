"""Thin synchronous + asynchronous HTTP client for emem.dev.

Covers ~90% of the live REST surface (75 of 83 endpoints in OpenAPI).
Each REST endpoint maps 1:1 to a method on both ``Client`` (sync) and
``AsyncClient`` (async); the wire body for identical inputs is
byte-for-byte identical across the two — enforced by the parity test
suite at ``sdks/emem-py/tests/test_client_parity.py``.

Endpoints intentionally not wrapped (non-JSON or non-HTTP-1.1
semantics — use ``httpx`` directly): ``/v1/stream`` (SSE),
``/v1/cells/{cell64}/scene.{png,rgb}`` (binary imagery),
``/v1/coverage_map.svg`` (SVG), ``/v1/attest_cbor`` (raw CBOR body),
``/mcp`` (JSON-RPC), ``/.well-known/emem.json`` (discovery).

All wrapped calls return parsed JSON. HTTP non-2xx responses raise
``EmemHTTPError`` with the response status, URL, and parsed body
(when JSON).

Since 1 December 2026, emem.dev needs an emem account for most REST
routes. Pass ``api_key=`` or set ``EMEM_API_KEY`` to a key made at
https://emem.dev/account/connect#keys. The client sends it as
``Authorization: Bearer <key>`` to its own base URL only, and not on the
routes that answer without an account (``ememdev._auth.OPEN``). A refused
credential raises ``EmemAuthError``, which names where keys are made.

A reply that takes too long raises ``EmemTimeoutError``. A 429 raises
``EmemRateLimitError``, and ``retry_after`` holds the seconds to wait. A
read (see ``READ_POSTS``) that meets a 429, 502 or 503, or no connection, is
sent again at most ``max_retries`` times (2 by default), and only when the
wait is ``MAX_RETRY_WAIT_S`` or less. A write is never sent twice.
"""

from __future__ import annotations

import asyncio
import math
import os
import random
import time
import warnings
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from importlib.metadata import PackageNotFoundError, version as _pkg_version
from typing import Any, Iterable, Mapping, Sequence, Union

import httpx

from . import _auth

DEFAULT_BASE_URL = os.environ.get("EMEM_BASE_URL", "https://emem.dev")
DEFAULT_TIMEOUT = float(os.environ.get("EMEM_TIMEOUT_SECS", "180"))

DEFAULT_MAX_RETRIES = 2
#: A longer wait than this is the caller's to decide, so the error is raised.
MAX_RETRY_WAIT_S = 20.0
_RETRY_STATUSES = (429, 502, 503)

#: The POST routes that only read, so sending one again changes nothing.
READ_POSTS = frozenset(
    "/v1/" + name
    for name in (
        "locate recall recall_many recall_polygon find_similar compare compare_bands trajectory "
        "diff query_region verify ask fetch intent at hunt heat_solve wave_solve jepa_predict "
        "state state_multi state_diff field_boundaries field_series temporal_route "
        "memory_token memory_token/resolve memory_contradictions verify_receipt"
    ).split()
)

# Derive the User-Agent version from the installed distribution (pyproject.toml
# is the single source), so it never drifts from the shipped package version.
try:
    _VERSION = _pkg_version("ememdev")
except PackageNotFoundError:  # running from a source checkout, not installed
    _VERSION = "0+unknown"
USER_AGENT = f"emem-py/{_VERSION} (+https://emem.dev)"


class EmemError(Exception):
    """Base class for emem client errors."""


class EmemHTTPError(EmemError):
    """Raised when the responder returns a non-2xx HTTP status.

    ``retry_after`` is the number of seconds the responder asks you to wait,
    or None when it names none."""

    def __init__(
        self,
        status_code: int,
        url: str,
        body: Any,
        message: str | None = None,
        retry_after: float | None = None,
    ) -> None:
        self.status_code = status_code
        self.url = url
        self.body = body
        self.retry_after = retry_after
        super().__init__(message or f"emem responder returned {status_code} for {url}: {body!r}")


class EmemRateLimitError(EmemHTTPError):
    """Raised on a 429: too many calls for now, or the plan's calls are used
    up. ``retry_after`` holds the seconds to wait, when the responder says."""


class EmemTimeoutError(EmemError, httpx.TimeoutException):
    """Raised when a reply takes longer than the client's timeout. It is an
    ``httpx.TimeoutException`` too, which is what the client raised before."""

    def __init__(self, url: str, cause: httpx.TimeoutException) -> None:
        self.url = url
        httpx.TimeoutException.__init__(
            self,
            f"no complete answer from {url} in time ({type(cause).__name__}). A first read of a "
            "place can take tens of seconds: give the client a longer timeout=, or ask for less.",
        )


class EmemAuthError(EmemHTTPError):
    """Raised when the responder refuses the credential: a 401 such as
    ``sign_in_required`` (no key, or a key it did not accept), or a 403
    ``insufficient_scope``. The message names where keys are made;
    ``key_sent`` says whether this request carried one."""

    def __init__(self, status_code: int, url: str, body: Any, key_sent: bool) -> None:
        self.key_sent = key_sent
        super().__init__(
            status_code, url, body, _auth.refusal_message(status_code, url, body, key_sent)
        )


class _KeyAuth(httpx.Auth):
    """Adds the account key to requests for the client's own node, except on
    an open route; resends an open route once with the key when it answers
    401. A request that already names an Authorization header is left alone."""

    def __init__(self, key: str | None, base_url: str) -> None:
        self._key = key
        self._base = base_url

    def auth_flow(self, request: httpx.Request):  # type: ignore[override]
        url = str(request.url)
        if not self._key or "authorization" in request.headers:
            yield request
            return
        if _auth.wants_key(url, self._base, request.method):
            request.headers["authorization"] = f"Bearer {self._key}"
            yield request
            return
        response = yield request
        if _auth.may_retry_with_key(url, self._base, response.status_code):
            request.headers["authorization"] = f"Bearer {self._key}"
            yield request


def _raise_for(resp: httpx.Response, base_url: str) -> None:
    if resp.status_code < 300:
        return
    if resp.status_code < 400:
        # Redirects are not followed: the key and the request body would go
        # to an address the caller did not name.
        to = resp.headers.get("location", "an address it does not name")
        raise EmemHTTPError(
            resp.status_code,
            str(resp.url),
            resp.text,
            f"{resp.url} answers {resp.status_code} and points to {to}; "
            "set base_url to the address that answers",
        )
    try:
        body: Any = resp.json()
    except ValueError:
        body = resp.text
    url = str(resp.url)
    if _auth.route(url, base_url) is not None and _auth.is_auth_refusal(resp.status_code, body):
        sent = "authorization" in resp.request.headers
        raise EmemAuthError(resp.status_code, url, body, key_sent=sent)
    wait = _retry_after(resp, body)
    kind = EmemRateLimitError if resp.status_code == 429 else EmemHTTPError
    raise kind(resp.status_code, url, body, retry_after=wait)


def _retry_after(resp: httpx.Response, body: Any = None) -> float | None:
    """Seconds from the Retry-After header (a number or a date), else from the body."""
    raw = resp.headers.get("retry-after", "").strip()
    try:
        if raw:
            return _seconds(float(raw))
    except ValueError:
        try:
            when = parsedate_to_datetime(raw)
            if when.tzinfo is None:
                when = when.replace(tzinfo=timezone.utc)
            return _seconds((when - datetime.now(timezone.utc)).total_seconds())
        except (TypeError, ValueError, OverflowError):
            pass
    if isinstance(body, Mapping):
        for holder in (body, body.get("details")):
            v = holder.get("retry_after_s") if isinstance(holder, Mapping) else None
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                return _seconds(float(v))
    return None


def _seconds(v: float) -> float | None:
    return max(0.0, v) if math.isfinite(v) else None


def _wait_to_retry(
    method: str, path: str, attempt: int, max_retries: int, resp: httpx.Response | None
) -> float | None:
    """How long to wait before this request is sent again, or None to stop.
    ``resp`` is None when no connection was made."""
    if attempt >= max_retries or not (method == "GET" or path in READ_POSTS):
        return None
    if resp is None:
        asked = None
    elif resp.status_code in _RETRY_STATUSES:
        try:
            body = resp.json()
        except ValueError:
            body = None
        asked = _retry_after(resp, body)
    else:
        return None
    wait = asked if asked is not None else 0.5 * 2**attempt + random.uniform(0, 0.25)
    return wait if wait <= MAX_RETRY_WAIT_S else None


def _parse(resp: httpx.Response, base_url: str) -> Any:
    _raise_for(resp, base_url)
    if resp.headers.get("content-type", "").startswith("application/json"):
        return resp.json()
    return resp.text


def _strip_none(d: Mapping[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in d.items() if v is not None}


_CBOR = {"accept": "application/cbor"}


def _bytes_or_none(resp: httpx.Response, base_url: str) -> bytes | None:
    if resp.status_code == 404:
        return None
    _raise_for(resp, base_url)
    return resp.content


def _verified_here(receipt: Mapping[str, Any], expected_key: str | None) -> dict[str, Any]:
    from .verify import verify_receipt_offline

    v = verify_receipt_offline(receipt, expected_key)
    return {
        "valid": v.ok,
        "state": v.state,
        "why": v.why,
        "digest_hex": v.digest_hex,
        "signer_pubkey_b32": v.signer_b32,
        "preimage_version": v.preimage_version,
        # Set HERE, after this process did the arithmetic. A responder can
        # never send this field: a server asserting that its own signature is
        # good is the thing offline verification exists to remove.
        "verified_locally": v.ok,
        "values_checked": False,
        "checked": list(v.checked),
        "not_checked": list(v.not_checked),
    }


def current_fact(response: Mapping[str, Any], band: str) -> Any:
    """The reading of ``band`` that a recall holds as current, or None.

    A recall lists its facts oldest first, so ``facts[0]`` is the oldest
    reading and not the answer. This follows the server's own mark
    (``answer_by_band`` when the server sends it, ``current_by_band``, or a
    fact's ``current``). A band with no date, such as an elevation, has no
    mark: then it is the reading with the latest time slot, and of those the
    one signed last.

    Current means the newest that emem holds. Read the fact's ``observed_at``
    to see how old it is.
    """
    facts = [f for f in response.get("facts") or [] if isinstance(f, Mapping) and f.get("band") == band]
    for index in ("answer_by_band", "current_by_band"):
        named = (response.get(index) or {}).get(band)
        cid = named.get("fact_cid") if isinstance(named, Mapping) else named
        for f in facts:
            if cid is not None and f.get("fact_cid") == cid:
                return f
    for f in facts:
        if f.get("current") is True:
            return f
    return max(facts, key=lambda f: (f.get("tslot") or 0, f.get("signed_at") or ""), default=None)


#: A box: ``{"min_lat", "min_lng", "max_lat", "max_lng"}``, or four numbers
#: in the order ``[west, south, east, north]`` (longitude first, as GeoJSON).
BBox = Union[Mapping[str, float], Sequence[float]]

_CORNERS = ("min_lng", "min_lat", "max_lng", "max_lat")


def _named_bbox(box: Any, name: str) -> dict[str, float] | None:
    """The box with its corners named, which is the only form the server
    takes. Raises ValueError for a box that cannot be."""
    if box is None:
        return None
    how = (
        f'{name} is {{"min_lat", "min_lng", "max_lat", "max_lng"}}, or four numbers '
        "[west, south, east, north] (longitude first, as in GeoJSON)"
    )
    if isinstance(box, Mapping):
        if set(box) != set(_CORNERS):
            raise ValueError(f"{how}; this one has {sorted(map(str, box))}")
        out = {k: box[k] for k in _CORNERS}
    else:
        if isinstance(box, (str, bytes)) or len(box) != 4:
            raise ValueError(f"{how}; got {box!r}")
        out = dict(zip(_CORNERS, box))
    for k, v in out.items():
        top = 90 if k.endswith("lat") else 180
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not -top <= v <= top:
            raise ValueError(f"{how}; {k} is {v!r}, which is not within -{top} and {top}")
    for low, high in (("min_lat", "max_lat"), ("min_lng", "max_lng")):
        if out[low] >= out[high]:
            raise ValueError(f"{how}; {low} {out[low]!r} is not below {high} {out[high]!r}")
    return out


def _bbox_list(box: Any) -> list[float] | None:
    """``/v1/query_region`` alone takes the four numbers, in the same order."""
    named = _named_bbox(box, "bbox")
    return None if named is None else [named[k] for k in _CORNERS]


def _not_sent(method: str, name: str, instead: str) -> None:
    warnings.warn(
        f"{method}({name}=...) is not sent: the server has no such field. {instead}",
        DeprecationWarning,
        stacklevel=4,
    )


class Client:
    """Synchronous HTTP client for emem.dev.

    Parameters
    ----------
    base_url:
        Responder root. Defaults to ``$EMEM_BASE_URL`` or ``https://emem.dev``.
    timeout:
        Request timeout in seconds. Defaults to ``$EMEM_TIMEOUT_SECS`` or 180 s
        (matches the responder's gateway timeout).
    transport:
        Optional pre-built ``httpx.BaseTransport`` for testing.
    max_retries:
        How often a read is sent again after a 429, 502, 503 or a failed
        connection. Defaults to 2; 0 turns it off. A write is never repeated.
    api_key:
        An emem API key, made at https://emem.dev/account/connect#keys.
        Defaults to ``$EMEM_API_KEY``; an empty string sends none. It goes
        to ``base_url`` only, as ``Authorization: Bearer``.
    """

    def __init__(
        self,
        base_url: str = DEFAULT_BASE_URL,
        timeout: float = DEFAULT_TIMEOUT,
        transport: httpx.BaseTransport | None = None,
        *,
        api_key: str | None = None,
        max_retries: int = DEFAULT_MAX_RETRIES,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.max_retries = max_retries
        self._http = httpx.Client(
            base_url=self.base_url,
            timeout=timeout,
            headers={"user-agent": USER_AGENT, "accept": "application/json"},
            transport=transport,
            auth=_KeyAuth(_auth.resolve_key(api_key), self.base_url),
        )

    def __enter__(self) -> "Client":
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()

    def close(self) -> None:
        self._http.close()

    def _post(self, path: str, body: Mapping[str, Any]) -> Any:
        return self._request("POST", path, json=_strip_none(body))

    def _get(self, path: str, params: Mapping[str, Any] | None = None) -> Any:
        return self._request("GET", path, params=_strip_none(params or {}))

    def _request(self, method: str, path: str, **kwargs: Any) -> Any:
        return _parse(self._send(method, path, **kwargs), self.base_url)

    def _send(self, method: str, path: str, **kwargs: Any) -> httpx.Response:
        url = path if path.startswith("/") else f"/{path}"
        attempt = 0
        while True:
            try:
                resp = self._http.request(method, url, **kwargs)
                wait = _wait_to_retry(method, url, attempt, self.max_retries, resp)
                if wait is None:
                    return resp
            except httpx.TimeoutException as e:
                raise EmemTimeoutError(self.base_url + url, e) from e
            except httpx.ConnectError:
                wait = _wait_to_retry(method, url, attempt, self.max_retries, None)
                if wait is None:
                    raise
            time.sleep(wait)
            attempt += 1

    # ── Geocoder ────────────────────────────────────────────────────────
    def locate(
        self,
        place: str | None = None,
        *,
        lat: float | None = None,
        lng: float | None = None,
    ) -> Any:
        """Resolve a place name (or lat/lng) to a cell64."""
        return self._post("/v1/locate", _locate_body(place, lat, lng))

    # ── Read primitives ────────────────────────────────────────────────
    def recall(
        self,
        cell: str,
        bands: Sequence[str] | None = None,
        tslot: int | None = None,
    ) -> Any:
        return self._post("/v1/recall", _recall_body(cell, bands, tslot))

    def recall_many(self, cells: Sequence[str], bands: Sequence[str] | None = None) -> Any:
        return self._post("/v1/recall_many", _recall_many_body(cells, bands))

    def recall_polygon(
        self,
        place: str | None = None,
        *,
        polygon_bbox: BBox | None = None,
        polygon_geojson: Mapping[str, Any] | None = None,
        bands: Sequence[str] | None = None,
        max_cells: int | None = None,
        cells_per_sqkm: float | None = None,
        drill_on_water: bool | None = None,
    ) -> Any:
        return self._post(
            "/v1/recall_polygon",
            _recall_polygon_body(
                place,
                polygon_bbox,
                polygon_geojson,
                bands,
                max_cells,
                cells_per_sqkm,
                drill_on_water,
            ),
        )

    def find_similar(
        self,
        key: str,
        k: int = 10,
        band: str = "geotessera",
        mode: str = "cosine",
    ) -> Any:
        return self._post("/v1/find_similar", _find_similar_body(key, k, band, mode))

    def compare(self, a: str, b: str, family: str | None = None) -> Any:
        return self._post("/v1/compare", _compare_body(a, b, family))

    def compare_bands(
        self,
        cell: str,
        a: str,
        b: str,
        *,
        tslot_a: int | None = None,
        tslot_b: int | None = None,
        predicate: Mapping[str, Any] | None = None,
    ) -> Any:
        return self._post(
            "/v1/compare_bands",
            _compare_bands_body(cell, a, b, tslot_a, tslot_b, predicate),
        )

    def trajectory(self, cell: str, band: str, window: tuple[int, int]) -> Any:
        return self._post("/v1/trajectory", _trajectory_body(cell, band, window))

    def diff(self, cell: str, band: str, tslot_a: int, tslot_b: int) -> Any:
        return self._post("/v1/diff", _diff_body(cell, band, tslot_a, tslot_b))

    def query_region(
        self,
        *,
        geometry: str | None = None,
        bbox: BBox | None = None,
        max_cells: int | None = None,
        bands: Sequence[str] | None = None,
        agg: str | None = None,
    ) -> Any:
        return self._post(
            "/v1/query_region",
            _query_region_body(geometry, bbox, max_cells, bands, agg),
        )

    def verify(self, claim: Mapping[str, Any], cell: str, mode: str = "fast") -> Any:
        return self._post("/v1/verify", _verify_body(claim, cell, mode))

    def ask(
        self,
        q: str,
        *,
        place: str | None = None,
        cell: str | None = None,
        lat: float | None = None,
        lng: float | None = None,
        include_image: bool = False,
        verbose: bool = False,
    ) -> Any:
        return self._post(
            "/v1/ask",
            _ask_body(q, place, cell, lat, lng, include_image, verbose),
        )

    def fetch(
        self,
        *,
        cid: str | None = None,
        cell: str | None = None,
        band: str | None = None,
        tslot: int | None = None,
    ) -> Any:
        return self._post("/v1/fetch", _fetch_body(cid, cell, band, tslot))

    def backfill(
        self,
        cell: str,
        band: str,
        *,
        start_unix: int | None = None,
        end_unix: int | None = None,
        max_facts: int | None = None,
    ) -> Any:
        return self._post(
            "/v1/backfill",
            _backfill_body(cell, band, start_unix, end_unix, max_facts),
        )

    def intent(
        self,
        q: str | None = None,
        *,
        type: str = "ask",
        place: str | None = None,
        cell: str | None = None,
        **fields: Any,
    ) -> Any:
        """One typed question. ``type`` is ``ask`` (the default), ``where_is``,
        ``what_is_here``, ``is_like``, ``did_change``, ``find_like``,
        ``confirm`` or ``area_over_time``. ``q`` is the question in words, and
        ``fields`` are the other fields of the type, for example
        ``intent(type="did_change", cell=c, band="indices.ndvi", window=[a, b])``."""
        return self._post("/v1/intent", _intent_body(q, type, place, cell, fields))

    # ── Physics solvers ────────────────────────────────────────────────
    def heat_solve(
        self,
        cell: str,
        *,
        hours_ahead: float = 6.0,
        diffusivity_m2_per_s: float = 1.0e-6,
    ) -> Any:
        return self._post(
            "/v1/heat_solve",
            _heat_solve_body(cell, hours_ahead, diffusivity_m2_per_s),
        )

    def wave_solve(
        self,
        coastal_cell: str,
        offshore_height_m: float,
        period_s: float,
        *,
        n_offshore_cells: int = 8,
    ) -> Any:
        return self._post(
            "/v1/wave_solve",
            _wave_solve_body(coastal_cell, offshore_height_m, period_s, n_offshore_cells),
        )

    def jepa_predict(
        self,
        cell: str,
        *,
        band: str = "indices.ndvi",
        lookback_months: int = 6,
        forecast_horizon_months: int = 1,
    ) -> Any:
        return self._post(
            "/v1/jepa_predict",
            _jepa_predict_body(cell, band, lookback_months, forecast_horizon_months),
        )

    # ── Boring lat/lng shortcuts ───────────────────────────────────────
    def _boring_get(self, path: str, *, lat: float | None, lng: float | None, place: str | None) -> Any:
        return self._get(path, _boring_get_params(lat, lng, place))

    def ndvi(self, *, lat: float | None = None, lng: float | None = None, place: str | None = None) -> Any:
        return self._boring_get("/v1/ndvi", lat=lat, lng=lng, place=place)

    def elevation(self, *, lat: float | None = None, lng: float | None = None, place: str | None = None) -> Any:
        return self._boring_get("/v1/elevation", lat=lat, lng=lng, place=place)

    def air(self, *, lat: float | None = None, lng: float | None = None, place: str | None = None) -> Any:
        return self._boring_get("/v1/air", lat=lat, lng=lng, place=place)

    def lst(self, *, lat: float | None = None, lng: float | None = None, place: str | None = None) -> Any:
        return self._boring_get("/v1/lst", lat=lat, lng=lng, place=place)

    def soil(self, *, lat: float | None = None, lng: float | None = None, place: str | None = None) -> Any:
        return self._boring_get("/v1/soil", lat=lat, lng=lng, place=place)

    def water(self, *, lat: float | None = None, lng: float | None = None, place: str | None = None) -> Any:
        return self._boring_get("/v1/water", lat=lat, lng=lng, place=place)

    def forest(self, *, lat: float | None = None, lng: float | None = None, place: str | None = None) -> Any:
        return self._boring_get("/v1/forest", lat=lat, lng=lng, place=place)

    def weather(self, *, lat: float | None = None, lng: float | None = None, place: str | None = None) -> Any:
        return self._boring_get("/v1/weather", lat=lat, lng=lng, place=place)

    # ── Introspection ─────────────────────────────────────────────────
    def bands(self) -> Any:
        return self._get("/v1/bands")

    def algorithms(self, key: str | None = None) -> Any:
        return self._get(_algorithms_path(key))

    def sources(self) -> Any:
        return self._get("/v1/sources")

    def schema(self) -> Any:
        return self._get("/v1/schema")

    def manifests(self) -> Any:
        return self._get("/v1/manifests")

    def topics(self) -> Any:
        return self._get("/v1/topics")

    def grid_info(self) -> Any:
        return self._get("/v1/grid_info")

    def coverage_matrix(self) -> Any:
        return self._get("/v1/coverage_matrix")

    def agent_card(self) -> Any:
        return self._get("/v1/agent_card")

    def discover(self) -> Any:
        return self._get("/v1/discover")

    def openapi(self) -> Any:
        return self._get("/openapi.json")

    def health(self) -> Any:
        return self._get("/health")

    # ── extended methods (v0.0.8) ────────────────────────────────────
    def at(
        self,
        *,
        place: str | None = None,
        cell: str | None = None,
        lat: float | None = None,
        lng: float | None = None,
        bands: Sequence[str] | None = None,
    ) -> Any:
        return self._post("/v1/at", _at_body(place, cell, lat, lng, bands))

    def verify_receipt(
        self,
        receipt: Mapping[str, Any],
        *,
        pubkey_b32: str | None = None,
        expected_key: str | None = None,
        offline: bool = True,
    ) -> Any:
        """Check a receipt's signature, by the key you trust.

        That is emem.dev's key, or ``expected_key`` (``pubkey_b32`` is the
        same thing under its older name). For a node of your own, give that
        node's key.

        The signature covers the fact ids, not the values printed beside
        them. ``verify_facts(response)`` checks the values.

        Offline by default, because the alternative is to ask the responder
        whether the responder is honest. ``offline=False`` asks it, through
        ``/v1/verify_receipt``: a second signal, or for an install without
        the ``signing`` extra.
        """
        if offline:
            return _verified_here(receipt, expected_key or pubkey_b32)
        return self._post("/v1/verify_receipt", _verify_receipt_body(receipt, expected_key or pubkey_b32))

    def hunt(
        self,
        event: str,
        *,
        region: str | None = None,
        polygon_bbox: BBox | None = None,
        polygon_geojson: Mapping[str, Any] | None = None,
        n_cells: int | None = None,
    ) -> Any:
        return self._post("/v1/hunt", _hunt_body(event, region, polygon_bbox, polygon_geojson, n_cells))

    def eudr_dds(
        self,
        plots: Sequence[Mapping[str, Any]],
        *,
        operator: Mapping[str, Any] | None = None,
        include_evidence: bool = False,
    ) -> Any:
        return self._post("/v1/eudr_dds", _eudr_dds_body(plots, operator, include_evidence))

    def attest(
        self,
        attestation: Mapping[str, Any],
    ) -> Any:
        """Send a signed batch of facts. ``attestation`` is the whole envelope
        that ``/openapi.json`` describes: ``batch_root``, ``attester``,
        ``attester_key_epoch``, ``registry_cid``, ``schema_cid``,
        ``attested_at``, ``signature`` and ``facts``. Most keys may not write
        facts; the server says so with a 403."""
        return self._post("/v1/attest", _attest_body(attestation))

    def state(
        self,
        cell: str,
        *,
        view: str = 'encoder',
        encoder: str | None = None,
    ) -> Any:
        return self._post("/v1/state", _state_body(cell, view, encoder))

    def state_multi(
        self,
        cell: str,
    ) -> Any:
        return self._post("/v1/state_multi", _state_multi_body(cell))

    def state_diff(
        self,
        cell: str,
        *,
        encoder: str = 'geotessera',
        tslot_a: int,
        tslot_b: int,
    ) -> Any:
        return self._post("/v1/state_diff", _state_diff_body(cell, encoder, tslot_a, tslot_b))

    def field_boundaries(
        self,
        *,
        place: str | None = None,
        polygon_bbox: BBox | None = None,
        polygon_geojson: Mapping[str, Any] | None = None,
        max_polygons: int | None = None,
        max_features: int | None = None,
        min_area_m2: float | None = None,
        clean: bool | None = None,
        regularize: bool | None = None,
    ) -> Any:
        """The outlines of the farm fields in a place or a box, as GeoJSON.

        ``max_features`` caps how many come back (``max_polygons`` is its
        older name here). ``clean`` settles outlines that overlap, and
        ``regularize`` draws them with straighter edges."""
        return self._post("/v1/field_boundaries", _field_boundaries_body(place, polygon_bbox, polygon_geojson, max_polygons, max_features, min_area_m2, clean, regularize))

    def field_series(
        self,
        *,
        start_date: str,
        end_date: str,
        index: str = "ndvi",
        geometry: Mapping[str, Any] | None = None,
        bbox: BBox | None = None,
        fields: Sequence[Mapping[str, Any]] | None = None,
        max_scenes: int | None = None,
        min_support_px: int | None = None,
        season: bool | None = None,
        form: str | None = None,
        looks: int | None = None,
    ) -> Any:
        """An index over an area through time (``POST /v1/field_series``).

        The signed record is public. With ``geometry`` or ``bbox`` it holds the
        area as you sent it. With ``fields`` it holds the exact box round them,
        each ``id`` and a fingerprint of each outline.

        ``form="short"``, with ``fields``, gives a small signed record for a
        phone or a slow line: the newest ``looks`` of each field (1 to 96, by
        default 12) with their marks. The full record is made too and named in
        ``full``. A node older than this form ignores both and sends the full
        record, so look at ``schema``: ``emem.field_series_short.v1`` is short.
        """
        return self._post(
            "/v1/field_series",
            _field_series_body(start_date, end_date, index, geometry, bbox, fields, max_scenes, min_support_px, season, form, looks),
        )

    def temporal_route(
        self,
        q: str,
        *,
        place: str | None = None,
        cell: str | None = None,
    ) -> Any:
        return self._post("/v1/temporal_route", _temporal_route_body(q, place, cell))

    def memory_token(
        self,
        cell: str,
        fact_cid: str,
    ) -> Any:
        return self._post("/v1/memory_token", _memory_token_body(cell, fact_cid))

    def memory_token_resolve(
        self,
        token: str,
    ) -> Any:
        return self._post("/v1/memory_token/resolve", _memory_token_resolve_body(token))

    def resolve(self, token: str) -> Any:
        """The fact that an ``emem:fact:`` token names. Short for
        ``memory_token_resolve``."""
        return self.memory_token_resolve(token)

    def memory_contradictions(
        self,
        cell: str,
        *,
        band: str | None = None,
        tslot: int | None = None,
    ) -> Any:
        return self._post("/v1/memory_contradictions", _memory_contradictions_body(cell, band, tslot))

    def reviews(
        self,
        subject_id: str,
        outcome: str,
        *,
        task: str,
        subject_kind: str = "fact",
        rating: int | None = None,
        notes: str | None = None,
    ) -> Any:
        """Say how a fact, cell, band or other subject served you. ``outcome``
        is ``success``, ``partial``, ``failed`` or ``noisy``; ``task`` says in
        a few words what you used it for."""
        return self._post("/v1/reviews", _reviews_body(subject_id, outcome, task, subject_kind, rating, notes))

    def benchmark_grade(
        self,
        answers: Mapping[str, Any],
    ) -> Any:
        return self._post("/v1/benchmark/grade", _benchmark_grade_body(answers))

    def cell_info(self, cell64: str) -> Any:
        return self._get(f"/v1/cells/{cell64}/info")

    def cell_geojson(self, cell64: str) -> Any:
        return self._get(f"/v1/cells/{cell64}/geojson")

    def cell_recall_geojson(self, cell64: str) -> Any:
        return self._get(f"/v1/cells/{cell64}/recall_geojson")

    def fact_by_cid(self, cid: str) -> Any:
        return self._get(f"/v1/facts/{cid}")

    def fact_bytes(self, cid: str) -> bytes | None:
        """The signed bytes of a fact, whose blake3 hash is its id. None when
        the node does not hold them."""
        resp = self._send("GET", f"/v1/facts/{cid}", headers=_CBOR)
        return _bytes_or_none(resp, self.base_url)

    def verify_facts(self, response: Mapping[str, Any], *, expected_key: str | None = None) -> Any:
        """Check every fact a response prints: gets the signed bytes of each,
        hashes them here, and compares the id, value, unit, band, cell and
        time. Returns an ``ememdev.verify.FactsVerdict``. See
        ``ememdev.verify.verify_facts`` to give the bytes yourself."""
        from .verify import fact_ids, verify_facts

        held = {cid: self.fact_bytes(cid) for cid in fact_ids(response)}
        return verify_facts(response, held, expected_key=expected_key)

    def review_by_subject(self, subject_id: str) -> Any:
        return self._get(f"/v1/reviews/{subject_id}")

    def contributor_by_pubkey(self, pubkey_b32: str) -> Any:
        return self._get(f"/v1/contributors/{pubkey_b32}")

    def agent_quickref(self) -> Any:
        return self._get("/v1/agent_quickref")

    def agent_stats(self) -> Any:
        return self._get("/v1/agent_stats")

    def capabilities(self) -> Any:
        return self._get("/v1/capabilities")

    def contributors(self) -> Any:
        return self._get("/v1/contributors")

    def corpus_state_stats(self) -> Any:
        return self._get("/v1/corpus_state_stats")

    def coverage(self) -> Any:
        return self._get("/v1/coverage")

    def data_availability(self) -> Any:
        return self._get("/v1/data_availability")

    def demos(self) -> Any:
        return self._get("/v1/demos")

    def errors(self) -> Any:
        return self._get("/v1/errors")

    def fleet(self) -> Any:
        return self._get("/v1/fleet")

    def functions(self) -> Any:
        return self._get("/v1/functions")

    def materializers(self) -> Any:
        return self._get("/v1/materializers")

    def quickstart(self) -> Any:
        return self._get("/v1/quickstart")

    def tools(self) -> Any:
        return self._get("/v1/tools")

    def benchmark(self) -> Any:
        return self._get("/v1/benchmark")



# ── Endpoint body builders ──────────────────────────────────────────────
# Shared between Client and AsyncClient so the wire bodies they emit for
# identical inputs are byte-for-byte identical. Adding a new endpoint
# means adding a builder here and one method-pair below; the parity test
# guarantees both clients pick it up.
def _locate_body(place: str | None, lat: float | None, lng: float | None) -> dict[str, Any]:
    return {"place": place, "lat": lat, "lng": lng}


def _recall_body(
    cell: str, bands: Sequence[str] | None, tslot: int | None
) -> dict[str, Any]:
    return {"cell": cell, "bands": list(bands) if bands else None, "tslot": tslot}


def _recall_many_body(
    cells: Sequence[str], bands: Sequence[str] | None
) -> dict[str, Any]:
    return {"cells": list(cells), "bands": list(bands) if bands else None}


def _recall_polygon_body(
    place: str | None,
    polygon_bbox: BBox | None,
    polygon_geojson: Mapping[str, Any] | None,
    bands: Sequence[str] | None,
    max_cells: int | None,
    cells_per_sqkm: float | None,
    drill_on_water: bool | None,
) -> dict[str, Any]:
    return {
        "place": place,
        "polygon_bbox": _named_bbox(polygon_bbox, "polygon_bbox"),
        "polygon_geojson": polygon_geojson,
        "bands": list(bands) if bands else None,
        "max_cells": max_cells,
        "cells_per_sqkm": cells_per_sqkm,
        "drill_on_water": drill_on_water,
    }


def _find_similar_body(key: str, k: int, band: str, mode: str) -> dict[str, Any]:
    return {"key": key, "k": k, "band": band, "mode": mode}


def _compare_body(a: str, b: str, family: str | None) -> dict[str, Any]:
    return {"a": a, "b": b, "family": family}


def _compare_bands_body(
    cell: str,
    a: str,
    b: str,
    tslot_a: int | None,
    tslot_b: int | None,
    predicate: Mapping[str, Any] | None,
) -> dict[str, Any]:
    return {
        "cell": cell,
        "a": a,
        "b": b,
        "tslot_a": tslot_a,
        "tslot_b": tslot_b,
        "predicate": predicate,
    }


def _trajectory_body(cell: str, band: str, window: tuple[int, int]) -> dict[str, Any]:
    return {"cell": cell, "band": band, "window": list(window)}


def _diff_body(cell: str, band: str, tslot_a: int, tslot_b: int) -> dict[str, Any]:
    return {"cell": cell, "band": band, "tslot_a": tslot_a, "tslot_b": tslot_b}


def _query_region_body(
    geometry: str | None,
    bbox: BBox | None,
    max_cells: int | None,
    bands: Sequence[str] | None,
    agg: str | None,
) -> dict[str, Any]:
    return {
        "geometry": geometry,
        "bbox": _bbox_list(bbox),
        "max_cells": max_cells,
        "bands": list(bands) if bands else None,
        "agg": agg,
    }


def _verify_body(claim: Mapping[str, Any], cell: str, mode: str) -> dict[str, Any]:
    return {"claim": dict(claim), "cell": cell, "mode": mode}


def _ask_body(
    q: str,
    place: str | None,
    cell: str | None,
    lat: float | None,
    lng: float | None,
    include_image: bool,
    verbose: bool,
) -> dict[str, Any]:
    return {
        "q": q,
        "place": place,
        "cell": cell,
        "lat": lat,
        "lng": lng,
        "include_image": include_image,
        "verbose": verbose,
    }


def _fetch_body(
    cid: str | None, cell: str | None, band: str | None, tslot: int | None
) -> dict[str, Any]:
    return {"cid": cid, "cell": cell, "band": band, "tslot": tslot}


def _backfill_body(
    cell: str,
    band: str,
    start_unix: int | None,
    end_unix: int | None,
    max_facts: int | None,
) -> dict[str, Any]:
    return {
        "cell": cell,
        "band": band,
        "start_unix": start_unix,
        "end_unix": end_unix,
        "max_facts": max_facts,
    }


def _intent_body(
    q: str | None, type: str, place: str | None, cell: str | None, fields: Mapping[str, Any]
) -> dict[str, Any]:
    body = {"type": type, "description": q, "place": place, "cell": cell, **fields}
    if "bbox" in body:
        body["bbox"] = _named_bbox(body["bbox"], "bbox")
    return body


def _heat_solve_body(
    cell: str, hours_ahead: float, diffusivity_m2_per_s: float
) -> dict[str, Any]:
    return {
        "cell": cell,
        "hours_ahead": hours_ahead,
        "diffusivity_m2_per_s": diffusivity_m2_per_s,
    }


def _wave_solve_body(
    coastal_cell: str,
    offshore_height_m: float,
    period_s: float,
    n_offshore_cells: int,
) -> dict[str, Any]:
    return {
        "coastal_cell": coastal_cell,
        "offshore_height_m": offshore_height_m,
        "period_s": period_s,
        "n_offshore_cells": n_offshore_cells,
    }


def _jepa_predict_body(
    cell: str,
    band: str,
    lookback_months: int,
    forecast_horizon_months: int,
) -> dict[str, Any]:
    return {
        "cell": cell,
        "band": band,
        "lookback_months": lookback_months,
        "forecast_horizon_months": forecast_horizon_months,
    }


def _boring_get_params(
    lat: float | None, lng: float | None, place: str | None
) -> dict[str, Any]:
    return {"lat": lat, "lon": lng, "place": place}


def _algorithms_path(key: str | None) -> str:
    return f"/v1/algorithms/{key}" if key else "/v1/algorithms"



# ── extended endpoint body builders (v0.0.8) ─────────────────────────
def _at_body(place: str | None, cell: str | None, lat: float | None, lng: float | None, bands: Sequence[str] | None) -> dict[str, Any]:
    return {
        "place": place,
        "cell": cell,
        "lat": lat,
        "lng": lng,
        # This route alone takes the bands as one comma-separated text.
        "bands": ",".join(bands) if bands and not isinstance(bands, str) else bands or None,
    }

def _verify_receipt_body(receipt: Mapping[str, Any], pubkey_b32: str | None) -> dict[str, Any]:
    return {
        "receipt": dict(receipt),
        "pubkey_b32": pubkey_b32,
    }

def _hunt_body(event: str, region: str | None, polygon_bbox: BBox | None, polygon_geojson: Mapping[str, Any] | None, n_cells: int | None) -> dict[str, Any]:
    _no_geojson("hunt", polygon_geojson)
    if n_cells is not None:
        _not_sent("hunt", "n_cells", "The server chooses the sample.")
    return {
        "event": event,
        "region": region,
        "polygon_bbox": _named_bbox(polygon_bbox, "polygon_bbox"),
    }

def _no_geojson(method: str, polygon_geojson: Any) -> None:
    # Dropped without a word, it would answer for the wrong area.
    if polygon_geojson is not None:
        raise ValueError(f"{method} takes no outline: the server reads a box. Give polygon_bbox")

def _eudr_dds_body(plots: Sequence[Mapping[str, Any]], operator: Mapping[str, Any] | None, include_evidence: bool) -> dict[str, Any]:
    if include_evidence:
        _not_sent("eudr_dds", "include_evidence", "The answer carries each plot's evidence as it is.")
    return {
        "plots": [dict(p) for p in plots],
        "operator": dict(operator) if operator else None,
    }

def _attest_body(attestation: Mapping[str, Any]) -> dict[str, Any]:
    return dict(attestation)

def _state_body(cell: str, view: str, encoder: str | None) -> dict[str, Any]:
    return {
        "cell": cell,
        "view": view,
        "encoder": encoder,
    }

def _state_multi_body(cell: str) -> dict[str, Any]:
    return {
        "cell": cell,
    }

def _state_diff_body(cell: str, encoder: str, tslot_a: int, tslot_b: int) -> dict[str, Any]:
    return {
        "cell": cell,
        "encoder": encoder,
        "tslot_a": tslot_a,
        "tslot_b": tslot_b,
    }

def _field_boundaries_body(
    place: str | None,
    polygon_bbox: BBox | None,
    polygon_geojson: Mapping[str, Any] | None,
    max_polygons: int | None,
    max_features: int | None,
    min_area_m2: float | None,
    clean: bool | None,
    regularize: bool | None,
) -> dict[str, Any]:
    return {
        "place": place,
        "polygon_bbox": _named_bbox(polygon_bbox, "polygon_bbox"),
        # The server reads the box of the outline; the fields are not cut to it.
        "polygon_geojson": dict(polygon_geojson) if polygon_geojson is not None else None,
        "max_features": max_features if max_features is not None else max_polygons,
        "min_area_m2": min_area_m2,
        "clean": clean,
        "regularize": regularize,
    }

def _field_series_body(
    start_date: str,
    end_date: str,
    index: str,
    geometry: Mapping[str, Any] | None,
    bbox: BBox | None,
    fields: Sequence[Mapping[str, Any]] | None,
    max_scenes: int | None,
    min_support_px: int | None,
    season: bool | None,
    form: str | None,
    looks: int | None,
) -> dict[str, Any]:
    return _strip_none(
        {
            "start_date": start_date,
            "end_date": end_date,
            "index": index,
            "geometry": geometry,
            "bbox": _named_bbox(bbox, "bbox"),
            "fields": list(fields) if fields is not None else None,
            "max_scenes": max_scenes,
            "min_support_px": min_support_px,
            "season": season,
            "form": form,
            "looks": looks,
        }
    )


def _temporal_route_body(q: str, place: str | None, cell: str | None) -> dict[str, Any]:
    return {
        "intent": q,
        "place": place,
        "cell": cell,
    }

def _memory_token_body(cell: str, fact_cid: str) -> dict[str, Any]:
    return {
        "cell": cell,
        "fact_cid": fact_cid,
    }

def _memory_token_resolve_body(token: str) -> dict[str, Any]:
    return {
        "token": token,
    }

def _memory_contradictions_body(cell: str, band: str | None, tslot: int | None) -> dict[str, Any]:
    if tslot is not None:
        _not_sent("memory_contradictions", "tslot", "Filter the entries of the answer by their tslot.")
    return {
        "cell": cell,
        "band": band,
    }

def _reviews_body(
    subject_id: str, outcome: str, task: str, subject_kind: str, rating: int | None, notes: str | None
) -> dict[str, Any]:
    return {
        "subject_kind": subject_kind,
        "task": task,
        "subject_id": subject_id,
        "outcome": outcome,
        "rating": rating,
        "comment": notes,
    }

def _benchmark_grade_body(answers: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "answers": dict(answers),
    }


class AsyncClient:
    """Asynchronous twin of :class:`Client`. Same wire surface, awaitable.

    Every endpoint method on :class:`Client` has a coroutine sibling here
    with the same name, signature, and request body shape — guarded by
    ``tests/test_client_parity.py``.
    """

    def __init__(
        self,
        base_url: str = DEFAULT_BASE_URL,
        timeout: float = DEFAULT_TIMEOUT,
        transport: httpx.AsyncBaseTransport | None = None,
        *,
        api_key: str | None = None,
        max_retries: int = DEFAULT_MAX_RETRIES,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.max_retries = max_retries
        self._http = httpx.AsyncClient(
            base_url=self.base_url,
            timeout=timeout,
            headers={"user-agent": USER_AGENT, "accept": "application/json"},
            transport=transport,
            auth=_KeyAuth(_auth.resolve_key(api_key), self.base_url),
        )

    async def __aenter__(self) -> "AsyncClient":
        return self

    async def __aexit__(self, *_exc: object) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        await self._http.aclose()

    async def _post(self, path: str, body: Mapping[str, Any]) -> Any:
        return await self._request("POST", path, json=_strip_none(body))

    async def _get(self, path: str, params: Mapping[str, Any] | None = None) -> Any:
        return await self._request("GET", path, params=_strip_none(params or {}))

    async def _request(self, method: str, path: str, **kwargs: Any) -> Any:
        return _parse(await self._send(method, path, **kwargs), self.base_url)

    async def _send(self, method: str, path: str, **kwargs: Any) -> httpx.Response:
        url = path if path.startswith("/") else f"/{path}"
        attempt = 0
        while True:
            try:
                resp = await self._http.request(method, url, **kwargs)
                wait = _wait_to_retry(method, url, attempt, self.max_retries, resp)
                if wait is None:
                    return resp
            except httpx.TimeoutException as e:
                raise EmemTimeoutError(self.base_url + url, e) from e
            except httpx.ConnectError:
                wait = _wait_to_retry(method, url, attempt, self.max_retries, None)
                if wait is None:
                    raise
            await asyncio.sleep(wait)
            attempt += 1

    # ── Geocoder ────────────────────────────────────────────────────────
    async def locate(
        self,
        place: str | None = None,
        *,
        lat: float | None = None,
        lng: float | None = None,
    ) -> Any:
        return await self._post("/v1/locate", _locate_body(place, lat, lng))

    # ── Read primitives ────────────────────────────────────────────────
    async def recall(
        self,
        cell: str,
        bands: Sequence[str] | None = None,
        tslot: int | None = None,
    ) -> Any:
        return await self._post("/v1/recall", _recall_body(cell, bands, tslot))

    async def recall_many(
        self, cells: Sequence[str], bands: Sequence[str] | None = None
    ) -> Any:
        return await self._post("/v1/recall_many", _recall_many_body(cells, bands))

    async def recall_polygon(
        self,
        place: str | None = None,
        *,
        polygon_bbox: BBox | None = None,
        polygon_geojson: Mapping[str, Any] | None = None,
        bands: Sequence[str] | None = None,
        max_cells: int | None = None,
        cells_per_sqkm: float | None = None,
        drill_on_water: bool | None = None,
    ) -> Any:
        return await self._post(
            "/v1/recall_polygon",
            _recall_polygon_body(
                place,
                polygon_bbox,
                polygon_geojson,
                bands,
                max_cells,
                cells_per_sqkm,
                drill_on_water,
            ),
        )

    async def find_similar(
        self,
        key: str,
        k: int = 10,
        band: str = "geotessera",
        mode: str = "cosine",
    ) -> Any:
        return await self._post("/v1/find_similar", _find_similar_body(key, k, band, mode))

    async def compare(self, a: str, b: str, family: str | None = None) -> Any:
        return await self._post("/v1/compare", _compare_body(a, b, family))

    async def compare_bands(
        self,
        cell: str,
        a: str,
        b: str,
        *,
        tslot_a: int | None = None,
        tslot_b: int | None = None,
        predicate: Mapping[str, Any] | None = None,
    ) -> Any:
        return await self._post(
            "/v1/compare_bands",
            _compare_bands_body(cell, a, b, tslot_a, tslot_b, predicate),
        )

    async def trajectory(self, cell: str, band: str, window: tuple[int, int]) -> Any:
        return await self._post("/v1/trajectory", _trajectory_body(cell, band, window))

    async def diff(self, cell: str, band: str, tslot_a: int, tslot_b: int) -> Any:
        return await self._post("/v1/diff", _diff_body(cell, band, tslot_a, tslot_b))

    async def query_region(
        self,
        *,
        geometry: str | None = None,
        bbox: BBox | None = None,
        max_cells: int | None = None,
        bands: Sequence[str] | None = None,
        agg: str | None = None,
    ) -> Any:
        return await self._post(
            "/v1/query_region",
            _query_region_body(geometry, bbox, max_cells, bands, agg),
        )

    async def verify(self, claim: Mapping[str, Any], cell: str, mode: str = "fast") -> Any:
        return await self._post("/v1/verify", _verify_body(claim, cell, mode))

    async def ask(
        self,
        q: str,
        *,
        place: str | None = None,
        cell: str | None = None,
        lat: float | None = None,
        lng: float | None = None,
        include_image: bool = False,
        verbose: bool = False,
    ) -> Any:
        return await self._post(
            "/v1/ask",
            _ask_body(q, place, cell, lat, lng, include_image, verbose),
        )

    async def fetch(
        self,
        *,
        cid: str | None = None,
        cell: str | None = None,
        band: str | None = None,
        tslot: int | None = None,
    ) -> Any:
        return await self._post("/v1/fetch", _fetch_body(cid, cell, band, tslot))

    async def backfill(
        self,
        cell: str,
        band: str,
        *,
        start_unix: int | None = None,
        end_unix: int | None = None,
        max_facts: int | None = None,
    ) -> Any:
        return await self._post(
            "/v1/backfill",
            _backfill_body(cell, band, start_unix, end_unix, max_facts),
        )

    async def intent(
        self,
        q: str | None = None,
        *,
        type: str = "ask",
        place: str | None = None,
        cell: str | None = None,
        **fields: Any,
    ) -> Any:
        return await self._post("/v1/intent", _intent_body(q, type, place, cell, fields))

    # ── Physics solvers ────────────────────────────────────────────────
    async def heat_solve(
        self,
        cell: str,
        *,
        hours_ahead: float = 6.0,
        diffusivity_m2_per_s: float = 1.0e-6,
    ) -> Any:
        return await self._post(
            "/v1/heat_solve", _heat_solve_body(cell, hours_ahead, diffusivity_m2_per_s)
        )

    async def wave_solve(
        self,
        coastal_cell: str,
        offshore_height_m: float,
        period_s: float,
        *,
        n_offshore_cells: int = 8,
    ) -> Any:
        return await self._post(
            "/v1/wave_solve",
            _wave_solve_body(
                coastal_cell, offshore_height_m, period_s, n_offshore_cells
            ),
        )

    async def jepa_predict(
        self,
        cell: str,
        *,
        band: str = "indices.ndvi",
        lookback_months: int = 6,
        forecast_horizon_months: int = 1,
    ) -> Any:
        return await self._post(
            "/v1/jepa_predict",
            _jepa_predict_body(cell, band, lookback_months, forecast_horizon_months),
        )

    # ── Boring lat/lng shortcuts ───────────────────────────────────────
    async def _boring_get(
        self, path: str, *, lat: float | None, lng: float | None, place: str | None
    ) -> Any:
        return await self._get(path, _boring_get_params(lat, lng, place))

    async def ndvi(
        self,
        *,
        lat: float | None = None,
        lng: float | None = None,
        place: str | None = None,
    ) -> Any:
        return await self._boring_get("/v1/ndvi", lat=lat, lng=lng, place=place)

    async def elevation(
        self,
        *,
        lat: float | None = None,
        lng: float | None = None,
        place: str | None = None,
    ) -> Any:
        return await self._boring_get("/v1/elevation", lat=lat, lng=lng, place=place)

    async def air(
        self,
        *,
        lat: float | None = None,
        lng: float | None = None,
        place: str | None = None,
    ) -> Any:
        return await self._boring_get("/v1/air", lat=lat, lng=lng, place=place)

    async def lst(
        self,
        *,
        lat: float | None = None,
        lng: float | None = None,
        place: str | None = None,
    ) -> Any:
        return await self._boring_get("/v1/lst", lat=lat, lng=lng, place=place)

    async def soil(
        self,
        *,
        lat: float | None = None,
        lng: float | None = None,
        place: str | None = None,
    ) -> Any:
        return await self._boring_get("/v1/soil", lat=lat, lng=lng, place=place)

    async def water(
        self,
        *,
        lat: float | None = None,
        lng: float | None = None,
        place: str | None = None,
    ) -> Any:
        return await self._boring_get("/v1/water", lat=lat, lng=lng, place=place)

    async def forest(
        self,
        *,
        lat: float | None = None,
        lng: float | None = None,
        place: str | None = None,
    ) -> Any:
        return await self._boring_get("/v1/forest", lat=lat, lng=lng, place=place)

    async def weather(
        self,
        *,
        lat: float | None = None,
        lng: float | None = None,
        place: str | None = None,
    ) -> Any:
        return await self._boring_get("/v1/weather", lat=lat, lng=lng, place=place)

    # ── Introspection ─────────────────────────────────────────────────
    async def bands(self) -> Any:
        return await self._get("/v1/bands")

    async def algorithms(self, key: str | None = None) -> Any:
        return await self._get(_algorithms_path(key))

    async def sources(self) -> Any:
        return await self._get("/v1/sources")

    async def schema(self) -> Any:
        return await self._get("/v1/schema")

    async def manifests(self) -> Any:
        return await self._get("/v1/manifests")

    async def topics(self) -> Any:
        return await self._get("/v1/topics")

    async def grid_info(self) -> Any:
        return await self._get("/v1/grid_info")

    async def coverage_matrix(self) -> Any:
        return await self._get("/v1/coverage_matrix")

    async def agent_card(self) -> Any:
        return await self._get("/v1/agent_card")

    async def discover(self) -> Any:
        return await self._get("/v1/discover")

    async def openapi(self) -> Any:
        return await self._get("/openapi.json")

    async def health(self) -> Any:
        return await self._get("/health")

    # ── extended methods (v0.0.8) ────────────────────────────────────
    async def at(
        self,
        *,
        place: str | None = None,
        cell: str | None = None,
        lat: float | None = None,
        lng: float | None = None,
        bands: Sequence[str] | None = None,
    ) -> Any:
        return await self._post("/v1/at", _at_body(place, cell, lat, lng, bands))

    async def verify_receipt(
        self,
        receipt: Mapping[str, Any],
        *,
        pubkey_b32: str | None = None,
        expected_key: str | None = None,
        offline: bool = True,
    ) -> Any:
        """Check a receipt. Offline by default; see the sync twin."""
        if offline:
            return _verified_here(receipt, expected_key or pubkey_b32)
        return await self._post("/v1/verify_receipt", _verify_receipt_body(receipt, expected_key or pubkey_b32))

    async def hunt(
        self,
        event: str,
        *,
        region: str | None = None,
        polygon_bbox: BBox | None = None,
        polygon_geojson: Mapping[str, Any] | None = None,
        n_cells: int | None = None,
    ) -> Any:
        return await self._post("/v1/hunt", _hunt_body(event, region, polygon_bbox, polygon_geojson, n_cells))

    async def eudr_dds(
        self,
        plots: Sequence[Mapping[str, Any]],
        *,
        operator: Mapping[str, Any] | None = None,
        include_evidence: bool = False,
    ) -> Any:
        return await self._post("/v1/eudr_dds", _eudr_dds_body(plots, operator, include_evidence))

    async def attest(
        self,
        attestation: Mapping[str, Any],
    ) -> Any:
        return await self._post("/v1/attest", _attest_body(attestation))

    async def state(
        self,
        cell: str,
        *,
        view: str = 'encoder',
        encoder: str | None = None,
    ) -> Any:
        return await self._post("/v1/state", _state_body(cell, view, encoder))

    async def state_multi(
        self,
        cell: str,
    ) -> Any:
        return await self._post("/v1/state_multi", _state_multi_body(cell))

    async def state_diff(
        self,
        cell: str,
        *,
        encoder: str = 'geotessera',
        tslot_a: int,
        tslot_b: int,
    ) -> Any:
        return await self._post("/v1/state_diff", _state_diff_body(cell, encoder, tslot_a, tslot_b))

    async def field_boundaries(
        self,
        *,
        place: str | None = None,
        polygon_bbox: BBox | None = None,
        polygon_geojson: Mapping[str, Any] | None = None,
        max_polygons: int | None = None,
        max_features: int | None = None,
        min_area_m2: float | None = None,
        clean: bool | None = None,
        regularize: bool | None = None,
    ) -> Any:
        return await self._post("/v1/field_boundaries", _field_boundaries_body(place, polygon_bbox, polygon_geojson, max_polygons, max_features, min_area_m2, clean, regularize))

    async def field_series(
        self,
        *,
        start_date: str,
        end_date: str,
        index: str = "ndvi",
        geometry: Mapping[str, Any] | None = None,
        bbox: BBox | None = None,
        fields: Sequence[Mapping[str, Any]] | None = None,
        max_scenes: int | None = None,
        min_support_px: int | None = None,
        season: bool | None = None,
        form: str | None = None,
        looks: int | None = None,
    ) -> Any:
        """An index over an area through time (``POST /v1/field_series``).

        The signed record is public. With ``geometry`` or ``bbox`` it holds the
        area as you sent it. With ``fields`` it holds the exact box round them,
        each ``id`` and a fingerprint of each outline.

        ``form="short"``, with ``fields``, gives a small signed record for a
        phone or a slow line: the newest ``looks`` of each field (1 to 96, by
        default 12) with their marks. The full record is made too and named in
        ``full``. A node older than this form ignores both and sends the full
        record, so look at ``schema``: ``emem.field_series_short.v1`` is short.
        """
        return await self._post(
            "/v1/field_series",
            _field_series_body(start_date, end_date, index, geometry, bbox, fields, max_scenes, min_support_px, season, form, looks),
        )

    async def temporal_route(
        self,
        q: str,
        *,
        place: str | None = None,
        cell: str | None = None,
    ) -> Any:
        return await self._post("/v1/temporal_route", _temporal_route_body(q, place, cell))

    async def memory_token(
        self,
        cell: str,
        fact_cid: str,
    ) -> Any:
        return await self._post("/v1/memory_token", _memory_token_body(cell, fact_cid))

    async def memory_token_resolve(
        self,
        token: str,
    ) -> Any:
        return await self._post("/v1/memory_token/resolve", _memory_token_resolve_body(token))

    async def resolve(self, token: str) -> Any:
        return await self.memory_token_resolve(token)

    async def memory_contradictions(
        self,
        cell: str,
        *,
        band: str | None = None,
        tslot: int | None = None,
    ) -> Any:
        return await self._post("/v1/memory_contradictions", _memory_contradictions_body(cell, band, tslot))

    async def reviews(
        self,
        subject_id: str,
        outcome: str,
        *,
        task: str,
        subject_kind: str = "fact",
        rating: int | None = None,
        notes: str | None = None,
    ) -> Any:
        return await self._post("/v1/reviews", _reviews_body(subject_id, outcome, task, subject_kind, rating, notes))

    async def benchmark_grade(
        self,
        answers: Mapping[str, Any],
    ) -> Any:
        return await self._post("/v1/benchmark/grade", _benchmark_grade_body(answers))

    async def cell_info(self, cell64: str) -> Any:
        return await self._get(f"/v1/cells/{cell64}/info")

    async def cell_geojson(self, cell64: str) -> Any:
        return await self._get(f"/v1/cells/{cell64}/geojson")

    async def cell_recall_geojson(self, cell64: str) -> Any:
        return await self._get(f"/v1/cells/{cell64}/recall_geojson")

    async def fact_by_cid(self, cid: str) -> Any:
        return await self._get(f"/v1/facts/{cid}")

    async def fact_bytes(self, cid: str) -> bytes | None:
        resp = await self._send("GET", f"/v1/facts/{cid}", headers=_CBOR)
        return _bytes_or_none(resp, self.base_url)

    async def verify_facts(self, response: Mapping[str, Any], *, expected_key: str | None = None) -> Any:
        from .verify import fact_ids, verify_facts

        held = {cid: await self.fact_bytes(cid) for cid in fact_ids(response)}
        return verify_facts(response, held, expected_key=expected_key)

    async def review_by_subject(self, subject_id: str) -> Any:
        return await self._get(f"/v1/reviews/{subject_id}")

    async def contributor_by_pubkey(self, pubkey_b32: str) -> Any:
        return await self._get(f"/v1/contributors/{pubkey_b32}")

    async def agent_quickref(self) -> Any:
        return await self._get("/v1/agent_quickref")

    async def agent_stats(self) -> Any:
        return await self._get("/v1/agent_stats")

    async def capabilities(self) -> Any:
        return await self._get("/v1/capabilities")

    async def contributors(self) -> Any:
        return await self._get("/v1/contributors")

    async def corpus_state_stats(self) -> Any:
        return await self._get("/v1/corpus_state_stats")

    async def coverage(self) -> Any:
        return await self._get("/v1/coverage")

    async def data_availability(self) -> Any:
        return await self._get("/v1/data_availability")

    async def demos(self) -> Any:
        return await self._get("/v1/demos")

    async def errors(self) -> Any:
        return await self._get("/v1/errors")

    async def fleet(self) -> Any:
        return await self._get("/v1/fleet")

    async def functions(self) -> Any:
        return await self._get("/v1/functions")

    async def materializers(self) -> Any:
        return await self._get("/v1/materializers")

    async def quickstart(self) -> Any:
        return await self._get("/v1/quickstart")

    async def tools(self) -> Any:
        return await self._get("/v1/tools")

    async def benchmark(self) -> Any:
        return await self._get("/v1/benchmark")
