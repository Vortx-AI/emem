"""Does the server take what each client method sends?

Every method of `Client` is called with every argument it has, on a transport
that sends nothing, and the request is held against the OpenAPI document that
a node serves: the route and the verb exist, each field is one the route
reads, the required ones are there, and types, enums and lengths fit. A field
the server does not know is dropped there without a word, so the caller gets
an answer to a different question.

The document is cut to its requests and kept in `vectors/openapi-requests.json`,
which the TypeScript client's tests read too. To take a new one, or to check
against a node without storing it:

    python tests/test_openapi_requests.py --refresh http://127.0.0.1:5051/openapi.json
    EMEM_OPENAPI_URL=http://127.0.0.1:5051/openapi.json python -m pytest tests/test_openapi_requests.py
"""

from __future__ import annotations

import inspect
import json
import os
import pathlib
import re
import sys
import urllib.request
import warnings

import httpx
import pytest

from ememdev.client import READ_POSTS, Client

STORED = pathlib.Path(__file__).parent / "vectors" / "openapi-requests.json"

BOX = {"min_lat": 30.8, "min_lng": 75.8, "max_lat": 30.805, "max_lng": 75.805}
SQUARE = {"type": "Polygon", "coordinates": [[[75.8, 30.8], [75.805, 30.8], [75.805, 30.805], [75.8, 30.8]]]}
CELL, CID = "defi.zb55f.zaced.tehE", "e" * 52
POINT = {"lat": 30.9, "lng": 75.85}

CALLS = [
    ("locate", ("Mount Fuji",), {}),
    ("locate", (), POINT),
    ("recall", (CELL, ["indices.ndvi"], 20804), {}),
    ("recall_many", ([CELL], ["indices.ndvi"]), {}),
    ("recall_polygon", ("Ludhiana",), {"bands": ["indices.ndvi"], "max_cells": 4, "cells_per_sqkm": 1.0, "drill_on_water": False}),
    ("recall_polygon", (), {"polygon_bbox": BOX}),
    ("recall_polygon", (), {"polygon_bbox": [75.8, 30.8, 75.805, 30.805]}),
    ("recall_polygon", (), {"polygon_geojson": SQUARE}),
    ("find_similar", (CELL, 5, "geotessera", "cosine"), {}),
    ("compare", (CELL, CELL, "indices"), {}),
    ("compare_bands", (CELL, "a", "b"), {"tslot_a": 1, "tslot_b": 2, "predicate": {"kind": "abs_diff_le", "threshold": 0.1}}),
    ("trajectory", (CELL, "indices.ndvi", (20600, 20700)), {}),
    ("diff", (CELL, "indices.ndvi", 1, 2), {}),
    ("query_region", (), {"geometry": CELL, "bands": ["indices.ndvi"], "agg": "mean"}),
    ("query_region", (), {"bbox": BOX, "max_cells": 16}),
    ("query_region", (), {"bbox": [75.8, 30.8, 75.805, 30.805]}),
    ("verify", ({"band": "indices.ndvi", "op": "gt", "value": 0.1, "tslot": 20804}, CELL, "fast"), {}),
    ("ask", ("how high is it?",), {"place": "Mount Fuji", "include_image": True, "verbose": True}),
    ("ask", ("how high is it?",), {"cell": CELL, **POINT}),
    ("fetch", (), {"cid": CID}),
    ("fetch", (), {"cell": CELL, "band": "indices.ndvi", "tslot": 1}),
    ("backfill", (CELL, "indices.ndvi"), {"start_unix": 1, "end_unix": 2, "max_facts": 3}),
    ("intent", ("how green is it?",), {"place": "Ludhiana", "cell": CELL}),
    ("intent", (), {"type": "did_change", "cell": CELL, "band": "indices.ndvi", "window": [1, 2]}),
    ("intent", (), {"type": "area_over_time", "bbox": [75.8, 30.8, 75.805, 30.805], "index": "ndvi", "start_date": "2026-06-01", "end_date": "2026-06-30"}),
    ("heat_solve", (CELL,), {"hours_ahead": 3.0, "diffusivity_m2_per_s": 1e-6}),
    ("wave_solve", (CELL, 2.0, 8.0), {"n_offshore_cells": 4}),
    ("jepa_predict", (CELL,), {"band": "indices.ndvi", "lookback_months": 6, "forecast_horizon_months": 1}),
    *[(m, (), a) for m in ("ndvi", "elevation", "air", "lst", "soil", "water", "forest", "weather")
      for a in (POINT, {"place": "Mount Fuji"})],
    ("algorithms", ("flood_risk@2",), {}),
    ("at", (), {**POINT, "bands": ["indices.ndvi", "copdem30m.elevation_mean"]}),
    ("at", (), {"place": "Mount Fuji", "cell": CELL}),
    ("verify_receipt", ({"request_id": "x"},), {"pubkey_b32": CID, "offline": False}),
    ("verify_receipt", ({"request_id": "x"},), {"expected_key": CID, "offline": False}),
    ("hunt", ("deforestation",), {"region": "Mato Grosso"}),
    ("hunt", ("deforestation",), {"polygon_bbox": [-55.1, -12.1, -55.0, -12.0], "n_cells": 9}),
    ("eudr_dds", ([{"plot_id": "p", "geometry_geojson": SQUARE, "country_of_production": "BRA", "commodity_hs": "0901", "quantity_kg": 1.0}],),
     {"operator": {"name": "x"}, "include_evidence": True}),
    ("attest", ({"batch_root": [0] * 32, "attester": [0] * 32, "attester_key_epoch": 0, "registry_cid": "r", "schema_cid": "s",
                 "signature": [0] * 64, "attested_at": "2026-01-01T00:00:00Z", "facts": [], "preimage_version": 1},), {}),
    ("state", (CELL,), {"view": "encoder", "encoder": "geotessera"}),
    ("state_multi", (CELL,), {}),
    ("state_diff", (CELL,), {"encoder": "geotessera", "tslot_a": 1, "tslot_b": 2}),
    ("field_boundaries", (), {"place": "Ludhiana", "max_polygons": 5}),
    ("field_boundaries", (), {"polygon_bbox": BOX, "max_features": 5, "min_area_m2": 100.0, "clean": True, "regularize": True}),
    ("field_boundaries", (), {"polygon_bbox": [75.8, 30.8, 75.805, 30.805]}),
    ("field_boundaries", (), {"polygon_geojson": SQUARE}),
    ("field_series", (), {"start_date": "2026-06-01", "end_date": "2026-06-30", "index": "ndvi", "bbox": BOX, "max_scenes": 5, "min_support_px": 4, "season": True}),
    ("field_series", (), {"start_date": "2026-06-01", "end_date": "2026-06-30", "bbox": [75.8, 30.8, 75.805, 30.805]}),
    ("field_series", (), {"start_date": "2026-06-01", "end_date": "2026-06-30", "geometry": SQUARE}),
    ("field_series", (), {"start_date": "2026-06-01", "end_date": "2026-06-30", "fields": [{"id": "a", "geometry": SQUARE}]}),
    ("field_series", (), {"start_date": "2026-06-01", "end_date": "2026-06-30", "fields": [{"id": "a", "geometry": SQUARE}], "form": "short", "looks": 6}),
    ("temporal_route", ("flood risk",), {"place": "Chennai", "cell": CELL}),
    ("memory_token", (CELL, CID), {}),
    ("memory_token_resolve", (f"emem:fact:{CELL}:{CID}",), {}),
    ("resolve", (f"emem:fact:{CELL}:{CID}",), {}),
    ("memory_contradictions", (CELL,), {"band": "indices.ndvi", "tslot": 1}),
    ("reviews", (CID, "success"), {"task": "checked a field", "subject_kind": "fact", "rating": 5, "notes": "fine"}),
    ("benchmark_grade", ({"q1": "a"},), {}),
    ("fact_bytes", (CID,), {}),
    *[(m, (CELL,), {}) for m in ("cell_info", "cell_geojson", "cell_recall_geojson")],
    *[(m, (CID,), {}) for m in ("fact_by_cid", "review_by_subject", "contributor_by_pubkey")],
    *[(m, (), {}) for m in (
        "bands algorithms sources schema manifests topics grid_info coverage_matrix agent_card discover openapi health "
        "agent_quickref agent_stats capabilities contributors corpus_state_stats coverage data_availability demos errors "
        "fleet functions materializers quickstart tools benchmark").split()],
]

#: Arguments that are taken and refused or warned about, because the server has no such field.
NOT_SENT = {("hunt", "polygon_geojson")}
#: Fields the server reads and its document leaves out, seen in its request types.
UNDOCUMENTED = {("/v1/at", "cell"), ("/v1/field_series", "season")}
#: Not one request: `verify_facts` sends `fact_bytes`, once a fact.
SEVERAL = {"verify_facts"}


def cut(doc: dict) -> dict:
    """The document's requests, with each `$ref` put in place and prose left out."""
    schemas = doc.get("components", {}).get("schemas", {})
    keep = ("type", "enum", "required", "minItems", "maxItems", "additionalProperties")

    def small(s):
        while "$ref" in s:
            s = schemas[s["$ref"].rsplit("/", 1)[1]]
        out = {k: s[k] for k in keep if k in s}
        if "properties" in s:
            out["properties"] = {k: small(v) for k, v in s["properties"].items()}
        if isinstance(s.get("items"), dict):
            out["items"] = small(s["items"])
        for k in ("anyOf", "oneOf"):
            if k in s:
                out[k] = [small(x) for x in s[k]]
        return out

    paths = {}
    for path, verbs in doc["paths"].items():
        for verb, op in verbs.items():
            if verb not in ("get", "post"):
                continue
            entry = {"query": sorted(p["name"] for p in op.get("parameters", []) if p.get("in") == "query")}
            body = op.get("requestBody", {}).get("content", {}).get("application/json", {}).get("schema")
            if body is not None:
                entry["body"] = small(body)
            paths.setdefault(path, {})[verb.upper()] = entry
    return {"version": doc["info"]["version"], "paths": paths}


def _load() -> dict:
    url = os.environ.get("EMEM_OPENAPI_URL")
    if url:
        with urllib.request.urlopen(url, timeout=60) as r:
            return cut(json.load(r))
    return json.loads(STORED.read_text())


def faults(value, schema, at="body") -> list[str]:
    kinds = {"object": dict, "array": list, "string": str, "integer": int, "number": (int, float), "boolean": bool}
    want = schema.get("type")
    if want:
        want = want if isinstance(want, list) else [want]
        if not any(isinstance(value, kinds[w]) and (w == "boolean" or not isinstance(value, bool)) for w in want if w in kinds):
            return [f"{at} is {type(value).__name__}, not {'/'.join(want)}"]
    out = []
    if "enum" in schema and value not in schema["enum"]:
        out.append(f"{at} is {value!r}, not one of {schema['enum']}")
    if isinstance(value, dict):
        out += [f"{at}.{k} is missing" for k in schema.get("required", []) if k not in value]
        props = schema.get("properties", {})
        if props:
            out += [f"{at}.{k} is not a field of this route" for k in value if k not in props]
        for k in value:
            if k in props:
                out += faults(value[k], props[k], f"{at}.{k}")
    if isinstance(value, list):
        if not schema.get("minItems", 0) <= len(value) <= schema.get("maxItems", 1 << 30):
            out.append(f"{at} has {len(value)} items")
        for i, x in enumerate(value):
            out += faults(x, schema.get("items", {}), f"{at}[{i}]")
    for k in ("anyOf", "oneOf"):
        if k in schema and all(faults(value, {**s, "properties": {}}, at) for s in schema[k]):
            out.append(f"{at} has none of the field sets this route needs: {[s.get('required') for s in schema[k]]}")
    return out


def _sent(method, args, kwargs) -> httpx.Request:
    seen = []

    def handler(req):
        seen.append(req)
        return httpx.Response(200, json={})

    with warnings.catch_warnings():
        warnings.simplefilter("ignore", DeprecationWarning)
        with Client(base_url="https://test.invalid", api_key="", transport=httpx.MockTransport(handler)) as c:
            getattr(c, method)(*args, **kwargs)
    assert len(seen) == 1
    return seen[0]


@pytest.fixture(scope="module")
def spec():
    return _load()


@pytest.mark.parametrize("call", CALLS, ids=lambda c: f"{c[0]}-{'-'.join(c[2]) or len(c[1])}")
def test_the_server_takes_the_request(call, spec):
    req = _sent(*call)
    path = req.url.path
    # Routes the document leaves out, all plain GETs that answer.
    if path in ("/openapi.json",):
        return
    match = next((p for p in spec["paths"] if p == path), None) or next(
        (p for p in spec["paths"] if "{" in p and re.fullmatch(re.sub(r"\{[^}]+\}", "[^/]+", p), path)), None)
    assert match, f"{call[0]} asks {path}, which the server does not document"
    route = spec["paths"][match].get(req.method)
    assert route, f"{call[0]} uses {req.method} on {match}"
    unknown = [k for k in req.url.params if k not in route["query"]]
    assert not unknown, f"{call[0]} sends query fields the route does not name: {unknown}"
    if req.method == "POST":
        body = json.loads(req.content)
        body = {k: v for k, v in body.items() if (match, k) not in UNDOCUMENTED}
        assert not faults(body, route["body"])


def test_every_method_and_every_argument_is_called():
    used: dict[str, set[str]] = {}
    for name, args, kwargs in CALLS:
        params = [p for p in inspect.signature(getattr(Client, name)).parameters.values() if p.name != "self"]
        used.setdefault(name, set()).update([p.name for p in params][: len(args)], kwargs)
    missing = []
    for name, fn in vars(Client).items():
        if name.startswith("_") or name == "close" or not inspect.isfunction(fn) or name in SEVERAL:
            continue
        for p in inspect.signature(fn).parameters.values():
            if p.name != "self" and p.kind is not p.VAR_KEYWORD and (name, p.name) not in NOT_SENT and p.name not in used.get(name, ()):
                missing.append(f"{name}({p.name})")
        if name not in used:
            missing.append(name)
    assert not missing, f"add a call to CALLS for: {missing}"


def test_the_checker_finds_the_old_faults(spec):
    """The bodies that this client sent before this test, each refused or misread by the server."""
    old = [
        ("/v1/field_boundaries", {"polygon_bbox": [75.8, 30.8, 75.805, 30.805]}),
        ("/v1/field_boundaries", {"polygon_bbox": list(BOX)}),
        ("/v1/field_boundaries", {"place": "x", "max_polygons": 5}),
        ("/v1/recall_polygon", {"polygon_bbox": list(BOX)}),
        ("/v1/hunt", {"event": "wildfire", "polygon_geojson": SQUARE}),
        ("/v1/intent", {"q": "how green is it?"}),
        ("/v1/temporal_route", {"q": "flood"}),
        ("/v1/reviews", {"subject_id": "x", "outcome": "success", "notes": "y"}),
        ("/v1/attest", {"fact": {}, "signature_b32": "x", "pubkey_b32": "x"}),
        ("/v1/at", {"bands": ["indices.ndvi"]}),
    ]
    for path, body in old:
        assert faults(body, spec["paths"][path]["POST"]["body"]), f"{path} {body}"


def test_retried_posts_are_documented_routes(spec):
    assert not [p for p in READ_POSTS if "POST" not in spec["paths"].get(p, {})]


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] != "--refresh":
        sys.exit(__doc__)
    with urllib.request.urlopen(sys.argv[2], timeout=60) as r:
        STORED.write_text(json.dumps(cut(json.load(r)), separators=(",", ":"), sort_keys=True) + "\n")
    print(f"wrote {STORED}")
