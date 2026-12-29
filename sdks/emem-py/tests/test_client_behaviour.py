"""Boxes, typed questions, waits and refusals: what a caller sees."""

from __future__ import annotations

import asyncio
import json
import socket
import threading
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime

import httpx
import pytest

import ememdev.client as client_module
from ememdev import (
    AsyncClient,
    Client,
    EmemError,
    EmemHTTPError,
    EmemRateLimitError,
    EmemTimeoutError,
    current_fact,
)

BOX = {"min_lat": 30.8, "min_lng": 75.8, "max_lat": 30.805, "max_lng": 75.805}


@pytest.fixture
def slept(monkeypatch):
    waits = []
    monkeypatch.setattr(client_module.time, "sleep", waits.append)

    async def asleep(s):
        waits.append(s)

    monkeypatch.setattr(client_module.asyncio, "sleep", asleep)
    return waits


def _client(answers, seen=None, **kw):
    answers = iter(answers)

    def handler(req):
        if seen is not None:
            seen.append(req)
        a = next(answers)
        if isinstance(a, Exception):
            raise a
        return a

    return Client(base_url="https://emem.dev", api_key="", transport=httpx.MockTransport(handler), **kw)


# ── boxes ─────────────────────────────────────────────────────────────


@pytest.mark.parametrize("call", [
    lambda c, b: c.field_boundaries(polygon_bbox=b),
    lambda c, b: c.recall_polygon(polygon_bbox=b),
    lambda c, b: c.hunt("wildfire", polygon_bbox=b),
])
@pytest.mark.parametrize("box", [BOX, [75.8, 30.8, 75.805, 30.805], (75.8, 30.8, 75.805, 30.805)])
def test_a_box_goes_out_with_its_corners_named(call, box):
    seen = []
    call(_client([httpx.Response(200, json={})], seen), box)
    assert json.loads(seen[0].content)["polygon_bbox"] == BOX


@pytest.mark.parametrize("box,says", [
    ([30.8, 75.805, 30.805, 75.8], "min_lat 75.805 is not below max_lat 75.8"),
    ([75.805, 30.8, 75.8, 30.805], "min_lng 75.805 is not below"),
    ([12.9, 100.2, 13.0, 100.3], "min_lat is 100.2"),
    ([200, 0, 201, 1], "min_lng is 200"),
    ([75.8, 30.8, 75.805], "west, south, east, north"),
    ([75.8, 30.8, 75.8, 30.8], "is not below"),
    (["75.8", 30.8, 75.9, 30.9], "min_lng is '75.8'"),
    ([float("nan"), 30.8, 75.9, 30.9], "min_lng is nan"),
    ([True, 30.8, 75.9, 30.9], "min_lng is True"),
    ("75.8,30.8,75.9,30.9", "four numbers"),
    ({}, "four numbers"),
    ([], "four numbers"),
    ({**BOX, "zoom": 3}, "zoom"),
    ({"min_lat": 1.0}, "this one has ['min_lat']"),
])
def test_a_box_that_cannot_be_is_refused_before_it_is_sent(box, says):
    seen = []
    with pytest.raises(ValueError, match="longitude first") as e:
        _client([], seen).field_boundaries(polygon_bbox=box)
    assert says in str(e.value) and seen == []


def test_an_outline_that_the_server_would_drop_is_refused():
    with pytest.raises(ValueError, match="takes no outline"):
        _client([]).hunt("wildfire", region="x", polygon_geojson={})


def test_field_boundaries_sends_the_outline_whose_box_the_server_reads():
    seen = []
    _client([httpx.Response(200, json={})], seen).field_boundaries(polygon_geojson={"type": "Polygon", "coordinates": []})
    assert json.loads(seen[0].content)["polygon_geojson"]["type"] == "Polygon"


def test_an_argument_that_is_not_sent_says_so():
    with pytest.warns(DeprecationWarning, match=r"hunt\(n_cells=...\) is not sent"):
        _client([httpx.Response(200, json={})]).hunt("wildfire", region="x", n_cells=9)


def test_intent_is_typed():
    seen = []
    ok = httpx.Response(200, json={})
    c = _client([ok, ok], seen)
    c.intent("how green is it?", place="Ludhiana")
    c.intent(type="did_change", cell="c", band="indices.ndvi", window=[1, 2])
    assert [json.loads(r.content) for r in seen] == [
        {"type": "ask", "description": "how green is it?", "place": "Ludhiana"},
        {"type": "did_change", "cell": "c", "band": "indices.ndvi", "window": [1, 2]},
    ]


# ── waits ─────────────────────────────────────────────────────────────


def test_a_read_is_sent_again_after_the_wait_the_server_names(slept):
    seen = []
    c = _client([httpx.Response(429, headers={"retry-after": "3"}), httpx.Response(503, json={"retry_after_s": 2}), httpx.Response(200, json={"ok": 1})], seen)
    assert c.recall("c") == {"ok": 1}
    assert slept == [3.0, 2.0] and len(seen) == 3


def test_a_read_stops_after_two_more_tries_and_carries_retry_after(slept):
    seen = []
    c = _client([httpx.Response(429, headers={"retry-after": "1"}, json={"code": "rate_limited"})] * 9, seen)
    with pytest.raises(EmemRateLimitError) as e:
        c.recall("c")
    assert len(seen) == 3 and e.value.retry_after == 1.0 and e.value.status_code == 429
    assert isinstance(e.value, EmemHTTPError) and e.value.body == {"code": "rate_limited"}


def test_a_long_wait_is_the_callers_to_decide(slept):
    seen = []
    with pytest.raises(EmemRateLimitError) as e:
        _client([httpx.Response(429, headers={"retry-after": "3600"})], seen).recall("c")
    assert e.value.retry_after == 3600.0 and slept == [] and len(seen) == 1


def test_a_write_is_never_sent_twice(slept):
    for call in (
        lambda c: c.attest({"facts": []}),
        lambda c: c.reviews("x", "success", task="t"),
        lambda c: c.eudr_dds([]),
        lambda c: c.backfill("c", "b"),
    ):
        seen = []
        with pytest.raises(EmemRateLimitError) as e:
            call(_client([httpx.Response(429, headers={"retry-after": "1"})], seen))
        assert len(seen) == 1 and e.value.retry_after == 1.0
        with pytest.raises(httpx.ConnectError):
            call(_client([httpx.ConnectError("refused")]))
    assert slept == []


def test_other_refusals_are_not_repeated_and_retries_can_be_off(slept):
    for status in (400, 404, 500, 504):
        seen = []
        with pytest.raises(EmemHTTPError) as e:
            _client([httpx.Response(status)], seen).recall("c")
        assert len(seen) == 1 and e.value.retry_after is None
    seen = []
    with pytest.raises(EmemRateLimitError):
        _client([httpx.Response(429)], seen, max_retries=0).recall("c")
    assert len(seen) == 1 and slept == []


def test_retry_after_as_a_date_and_nonsense(slept):
    def after(value):
        with pytest.raises(EmemRateLimitError) as e:
            _client([httpx.Response(429, headers={"retry-after": value})], max_retries=0).recall("c")
        return e.value.retry_after

    assert 50 < after(format_datetime(datetime.now(timezone.utc) + timedelta(seconds=60), usegmt=True)) <= 60
    assert after("Wed, 21 Oct 2015 07:28:00 GMT") == 0.0
    assert after("-5") == 0.0
    assert after("soon") is None and after("nan") is None and after("inf") is None


def test_no_connection_is_tried_again_then_raised_as_before(slept):
    assert _client([httpx.ConnectError("x"), httpx.Response(200, json=1)]).health() == 1
    with pytest.raises(httpx.ConnectError):
        _client([httpx.ConnectError("x")] * 3).health()
    assert len(slept) == 3 and all(0.5 <= w <= 1.25 for w in slept)


def test_the_async_client_waits_and_stops_the_same_way(slept):
    async def run():
        seen = []

        def handler(req):
            seen.append(req)
            return httpx.Response(429, headers={"retry-after": "1"})

        async with AsyncClient(base_url="https://emem.dev", api_key="", transport=httpx.MockTransport(handler)) as c:
            with pytest.raises(EmemRateLimitError):
                await c.recall("c")
            reads = len(seen)
            with pytest.raises(EmemRateLimitError):
                await c.attest({})
        return reads, len(seen)

    assert asyncio.run(run()) == (3, 4) and slept == [1.0, 1.0]


# ── time ──────────────────────────────────────────────────────────────


@pytest.fixture
def stalled():
    """A server that answers with half a body and then says nothing."""
    s = socket.create_server(("127.0.0.1", 0))
    held = []

    def serve():
        while True:
            try:
                conn, _ = s.accept()
            except OSError:
                return
            held.append(conn)
            conn.recv(65536)
            conn.sendall(b"HTTP/1.1 200 OK\r\ncontent-type: application/json\r\ncontent-length: 100\r\n\r\n{\"a\":")

    threading.Thread(target=serve, daemon=True).start()
    yield f"http://127.0.0.1:{s.getsockname()[1]}"
    s.close()
    for c in held:
        c.close()


def test_a_reply_that_stalls_is_a_named_error(stalled):
    with Client(base_url=stalled, api_key="", timeout=0.3) as c:
        with pytest.raises(EmemTimeoutError, match="/v1/recall") as e:
            c.recall("c")
    assert isinstance(e.value, EmemError) and isinstance(e.value, httpx.TimeoutException)

    async def run():
        async with AsyncClient(base_url=stalled, api_key="", timeout=0.3) as c:
            await c.recall("c")

    with pytest.raises(EmemTimeoutError):
        asyncio.run(run())


# ── the current reading ───────────────────────────────────────────────


def test_current_fact_is_not_the_first_one():
    old = {"band": "b", "tslot": 1, "value": 1, "fact_cid": "o", "signed_at": "2026-01-01T00:00:00Z"}
    new = {"band": "b", "tslot": 9, "value": 9, "fact_cid": "n", "signed_at": "2026-02-01T00:00:00Z"}
    other = {"band": "z", "tslot": 99, "value": 0, "fact_cid": "z", "current": True}
    facts = [old, new, other]
    assert current_fact({"facts": facts}, "b") is new
    assert current_fact({"facts": facts, "current_by_band": {"b": "o"}}, "b") is old
    assert current_fact({"facts": facts, "current_by_band": {"b": "n"}, "answer_by_band": {"b": {"fact_cid": "o"}}}, "b") is old
    assert current_fact({"facts": facts, "answer_by_band": {"b": {"text": "an unknown form"}}}, "b") is new
    assert current_fact({"facts": [{**old, "current": True}, new]}, "b")["value"] == 1
    undated = [{**new, "tslot": 0}, {**old, "tslot": 0}]
    assert current_fact({"facts": undated}, "b")["value"] == 9
    assert current_fact({"facts": facts}, "none") is None and current_fact({}, "b") is None


def test_a_redirect_is_an_error_that_names_the_address():
    moved = httpx.Response(301, headers={"location": "https://emem.dev/v1/recall"})
    with _client([moved]) as c, pytest.raises(EmemHTTPError, match="points to https://emem.dev/v1/recall") as e:
        c.recall(cell="c")
    assert e.value.status_code == 301
