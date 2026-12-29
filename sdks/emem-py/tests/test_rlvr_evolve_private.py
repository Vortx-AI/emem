"""A whole private loop against a scripted local server: ask, commit in
private, read the settled rows, check them offline, learn, report, keep.

The server signs its reward records as `private_value` and `sign_reward` in
`crates/emem-api-rest/src/rlvr/private.rs` do. No test reaches the network.
"""

from __future__ import annotations

import json
import os
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

import pytest

try:
    import blake3 as _b3  # noqa: F401
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

    HAVE = True
except ImportError:  # pragma: no cover
    HAVE = False

if not HAVE and os.environ.get("GITHUB_ACTIONS") == "true":
    raise RuntimeError("blake3 or cryptography is missing in CI, so the private loop would be skipped")

pytestmark = pytest.mark.skipif(not HAVE, reason="needs the `signing` extra")

from ememdev.__main__ import main  # noqa: E402
from ememdev.rlvr import _cbor, evolve, export  # noqa: E402
from ememdev.rlvr._common import b32, blake3  # noqa: E402
from ememdev.rlvr._http import Http  # noqa: E402
from ememdev.rlvr.commit import Commit, Track  # noqa: E402
from ememdev.rlvr.export import _iso  # noqa: E402
from ememdev.rlvr.score import Forecast, reward  # noqa: E402
from ememdev.rlvr.task import Task  # noqa: E402

DAY = 86_400
DECK = "d" * 52
ORG = "org_1"
KEY = "k" * 52


def task(i: int, lock: int) -> Task:
    at = lock + DAY
    return Task.from_value({
        "v": 1, "deck": DECK, "cell": f"defi.a{i % 4}", "band": "flow", "reader": "own:src_1", "window": [at - 600, at + 600],
        "resolution": {"nearest": {"target": at}}, "lock": lock, "form": {"quantiles": {"levels": [0.1, 0.5, 0.9]}},
        "reference": "persistence", "scale": 1.0,
    })


class Node:
    """The private part of a node: one deck, its tasks and their results."""

    def __init__(self) -> None:
        self.key = Ed25519PrivateKey.from_private_bytes(b"\x07" * 32)
        self.pub = b32(self.key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw))
        self.tasks: list = []
        self.commits: dict = {}
        self.outcomes: dict = {}
        self.notes: dict = {}
        self.seen: list = []

    def result(self, t: Task) -> dict:
        cid, forecast = t.cid(), Forecast.from_value(self.commits[t.cid()])
        y = self.outcomes[cid]
        head = {"task": cid, "deck": DECK, "deck_name": "my-river", "key": KEY, "lock": _iso(t.lock), "held_by": {"id": ORG, "is": "organisation"},
                "outcome_read_after": _iso(t.window[1])}
        if y is None:
            return {**head, "status": "void", "why": "no row came", "forecast": forecast.to_value(), "result": {"status": "void"}, "reward": None,
                    "proof": {"fixed_in_time": True}}
        last = 100.0
        ref = Forecast.quantiles([last] * 3)
        s = reward(t, forecast, ref, y)
        value = {
            "kind": export.PRIVATE_SCHEMA, "task": cid, "task_body": t.to_value(), "deck": DECK, "key": KEY, "lock": t.lock, "anchored_at": t.lock - 60,
            "forecast": forecast.to_value(), "track": "closed_book", "outcome": {"value": y, "valid": t.centre(), "token": "emem:own:x:y", "received": t.window[1]},
            "outcome_observed_by_emem": False, "outcome_says": "emem did not observe this outcome.",
            "reference": {"rule": {"kind": "persistence"}, "forecast": ref.to_value(), "readings": [[t.lock - 60, last]]},
            "scored": s.to_value(), "reward": s.reward, "scale": t.scale,
        }
        claim = {"fn_key": "rlvr_reward@1", "inputs": [], "cell": t.cell, "band": t.band, "tslot_window": [1, 2], "op": "score", "value": value,
                 "confidence": 1.0, "provenance_class": "estimator", "code_cid": None}
        raw = _cbor.encode(claim)
        c = b32(blake3(raw))
        sig = self.key.sign(blake3(b"emem.memory_write|derive|/v1/derive|", blake3(raw)))
        commit = Commit.new(cid, forecast, Track.CLOSED_BOOK).to_bytes()
        seal = b32(blake3(b"emem.rlvr.seal.v1\n", commit, b"\x01" * 32))
        record = {"v": 1, "deck": DECK, "task": cid, "key": KEY, "seal": seal}
        fixed = blake3(b"emem.rlvr.private.v1\n", b"\x02" * 32, _cbor.encode(record))
        entry = _entry(fixed)
        return {
            **head, "status": s.status, "why": None, "forecast": forecast.to_value(), "result": {"status": s.status, "reward": s.reward},
            "reward": {"token": f"emem:derived:{t.cell}:{c}", "body": claim, "body_cbor_hex": raw.hex(), "check": {"ok": True},
                       "signed": {"cid": c, "pubkey_b32": self.pub, "sig_b32": b32(sig)}},
            "proof": {"fixed_in_time": True, "leaf_index": 7, "record": record, "salt_hex": "02" * 32, "commitment_hex": fixed.hex(),
                      "entry_cbor_hex": entry.hex(), "entry_hash_b32": b32(blake3(entry)), "reveal": {"commit_hex": commit.hex(), "salt_hex": "01" * 32}},
        }

    def get(self, path: str) -> dict:
        if path == "/v1/rlvr/decks":
            return {"decks": [{"name": "my-river", "cid": DECK, "owner": ORG, "rounds": ["2027-01-02"] if self.commits else []}]}
        if path == "/v1/rlvr/tasks":
            rows = [{
                "cid": t.cid(), "cell": t.cell, "at": [1.0, 2.0], "band": t.band, "reader": t.reader, "target": _iso(t.centre()), "task": t.to_value(),
                "window": [_iso(x) for x in t.window], "lock": _iso(t.lock), "open": t.lock > time.time(),
                "commits": [{"key": KEY, "pk8": KEY[:8], "status": "pending" if t.cid() not in self.outcomes else "scored"}] if t.cid() in self.commits else [],
            } for t in self.tasks]
            return {"deck": "my-river", "deck_cid": DECK, "day": "2027-01-02", "held_by": {"id": ORG}, "tasks": rows, "outcomes": {"says": "yours"}}
        cid = path.split("/")[4]
        return self.result(next(t for t in self.tasks if t.cid() == cid))

    def post(self, path: str, body: dict) -> dict:
        if path == "/mcp":
            a = body["params"]["arguments"]
            self.notes[a["path"]] = a["file_text"]
            return {"jsonrpc": "2.0", "id": 1, "result": {"structuredContent": {"ok": True}}}
        assert body["visibility"] == "private" and body["org"] == ORG
        self.commits.setdefault(body["task"], body["forecast"])
        return {"ok": True, "lock": "x"}


def _entry(commitment: bytes) -> bytes:
    kind = b"emem.salted_commitment.v1"
    return b"\xa2\x64kind\x78" + bytes([len(kind)]) + kind + b"\x6acommitment\x58\x20" + commitment


@pytest.fixture()
def node(monkeypatch):
    n = Node()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, body):
            raw = json.dumps(body).encode()
            self.send_response(200)
            self.send_header("content-length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self):
            u = urlsplit(self.path)
            q = {k: v[0] for k, v in parse_qs(u.query).items()}
            n.seen.append((u.path, q))
            assert q.get("visibility") == "private" and self.headers["authorization"] == "Bearer emk_test"
            self._send(n.get(u.path))

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["content-length"])))
            n.seen.append((self.path, body))
            self._send(n.post(self.path, body))

    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    monkeypatch.setenv("EMEM_API_KEY", "emk_test")
    n.url = f"http://127.0.0.1:{srv.server_port}"
    yield n
    srv.shutdown()
    srv.server_close()


def settle(node: Node, void: int = 0) -> None:
    for i, t in enumerate(t for t in node.tasks if t.cid() not in node.outcomes):
        node.outcomes[t.cid()] = None if i < void else 100.0 + i % 5


def answered(node: Node, tmp_path, n: int = 30) -> str:
    lock = int(time.time()) + DAY
    node.tasks = [task(i, lock + 2 * i) for i in range(n)]
    raw = tmp_path / "raw.json"
    raw.write_text(json.dumps({t.cid(): {"quantiles": [101.0, 104.0, 107.0], "usual": 100.0} for t in node.tasks}))
    return str(raw)


def test_a_private_loop_from_question_to_report(node, tmp_path, capsys):
    loop, raw = str(tmp_path / "loop"), answered(node, tmp_path)
    run = ["rlvr", "evolve", "run", loop, "--deck", "my-river", "--base-url", node.url]
    assert main(run) == 0
    assert len(capsys.readouterr().out.splitlines()) == 30, "without forecasts it prints the questions"

    assert main([*run, "--forecasts", raw]) == 0
    assert "nothing was kept" in capsys.readouterr().out and not (tmp_path / "loop").exists()

    # The first private forecast waits until the person has read what stays in the log.
    assert main([*run, "--forecasts", raw, "--commit"]) == 1
    said = capsys.readouterr().out
    assert evolve.LOG_WORDS in said and "for good" in said and not node.commits
    assert main([*run, "--forecasts", raw, "--commit", "--log-entry-stays"]) == 0
    assert "30 raw forecasts committed" in capsys.readouterr().out
    assert set(map(json.dumps, node.commits.values())) == {'{"quantiles": [101.0, 104.0, 107.0]}'}, "the raw forecast is sent, not a copy"
    assert main([*run, "--forecasts", raw, "--commit"]) == 0
    assert "0 raw forecasts committed" in capsys.readouterr().out

    fit = ["rlvr", "evolve", "fit", loop, "--base-url", node.url, "--pubkey", node.pub]
    settle(node, void=3)
    assert main(fit) == 0
    said = capsys.readouterr().out
    assert "30 new outcomes, each checked" in said, said
    f = evolve.Folder(loop)
    assert sum(a.case.void for a in f.load()) == 3 and f.info["tries"] == 1
    before = len(node.seen)
    assert main(fit) == 0
    assert "the settings change once a week" in capsys.readouterr().out
    assert not any("/result/" in p for p, _ in node.seen[before:]), "a settled forecast is read once"

    assert main(["rlvr", "evolve", "report", loop, "--save", "--base-url", node.url]) == 0
    said = capsys.readouterr().out
    assert "evolve: cannot tell yet" in said
    (path, text), = node.notes.items()
    assert path.startswith(evolve.NOTE_PREFIX) and "my-river" not in path
    first, _, rest = text.partition("\n")
    assert first.startswith("Your agent: cannot tell yet")
    note = json.loads(rest)
    assert note["v"] == evolve.REPORT_SCHEMA and note["log_entries"] == 30 and note["practice"] is False
    assert "defi." not in text


@pytest.mark.parametrize("state", [evolve.BETTER, evolve.BETTER_OWN, evolve.WORSE, evolve.CAREFUL, evolve.CANNOT_TELL])
def test_your_own_forecast_stays_in_use_until_you_choose_after_better(node, tmp_path, capsys, monkeypatch, state):
    loop, raw = str(tmp_path / "loop"), answered(node, tmp_path)
    run = ["rlvr", "evolve", "run", loop, "--deck", "my-river", "--base-url", node.url, "--forecasts", raw]
    assert main([*run, "--commit", "--log-entry-stays"]) == 0
    assert evolve.KEEP in capsys.readouterr().out
    settle(node)
    assert main(["rlvr", "evolve", "fit", loop, "--base-url", node.url, "--pubkey", node.pub]) == 0
    assert f"evolve: cannot tell yet. {evolve.KEEP}" in capsys.readouterr().out
    f = evolve.Folder(loop)
    f.keep(int(time.time()), evolve.State(evolve.Settings(0.5, 1.2, {}, 30), evolve.START, list(f.info["seen"]), 1))
    f.save()
    monkeypatch.setattr(evolve, "verdict", lambda answers: evolve.Verdict(state, 8, 12, (), ()))
    lock = int(time.time()) + 5 * DAY
    node.tasks = [task(i, lock) for i in range(3)]
    (tmp_path / "raw.json").write_text(json.dumps({t.cid(): {"quantiles": [101.0, 104.0, 107.0], "usual": 100.0} for t in node.tasks}))
    assert main(run) == 0
    said = capsys.readouterr().out
    rows = [json.loads(x) for x in said.splitlines() if x.startswith("{")]
    assert len(rows) == 3 and evolve.ADVICE[state] in said
    assert all(r["use"] == r["raw"] == [101.0, 104.0, 107.0] != r["watched"] for r in rows), "nothing switches by itself"

    code = main([*run, "--use-learned", "--commit"])
    said = capsys.readouterr().out
    if state == evolve.BETTER:
        rows = [json.loads(x) for x in said.splitlines() if x.startswith("{")]
        assert code == 0 and all(r["use"] == r["watched"] != r["raw"] for r in rows)
        assert all(f == {"quantiles": [101.0, 104.0, 107.0]} for f in node.commits.values()), "the raw forecast is still what is committed"
    else:
        assert code == 1 and f"it says {state}" in said and len(node.commits) == 30
    assert main(["rlvr", "evolve", "report", loop]) == 0
    assert evolve.ADVICE[state] in capsys.readouterr().out


def test_a_loop_keeps_to_one_way_of_reading_the_answers(node, tmp_path, capsys):
    loop, raw = str(tmp_path / "loop"), answered(node, tmp_path, 4)
    got = json.loads((tmp_path / "raw.json").read_text())
    run = ["rlvr", "evolve", "run", loop, "--deck", "my-river", "--base-url", node.url, "--forecasts", raw]
    name = lambda rule: (tmp_path / "raw.json").write_text(json.dumps({"answer_rule": rule, "forecasts": got}))  # noqa: E731
    name("rlvr_answer@2")
    assert main([*run, "--commit", "--log-entry-stays"]) == 0 and len(node.commits) == 4
    capsys.readouterr()
    assert main(["rlvr", "evolve", "report", loop, "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["answer_rule"] == "rlvr_answer@2"
    name("rlvr_answer@1")
    assert main(run) == 1 and "read by rlvr_answer@2 and these by rlvr_answer@1" in capsys.readouterr().out
    name("mine@1")
    assert main(run) == 1 and "answer_rule is one of" in capsys.readouterr().out


def test_a_private_export_checks_offline_and_a_changed_row_does_not(node, tmp_path, capsys):
    answered(node, tmp_path, 4)
    node.commits = {t.cid(): {"quantiles": [101.0, 104.0, 107.0]} for t in node.tasks}
    settle(node, void=1)
    out = str(tmp_path / "rows.jsonl")
    assert main(["rlvr", "export", "--private", "my-river", "-o", out, "--base-url", node.url]) == 0
    assert "in clear" in capsys.readouterr().out
    assert "02020202" not in open(out).read() and "01010101" not in open(out).read(), "no salt unless asked for"
    assert main(["rlvr", "check-rows", out, "--pubkey", node.pub]) == 0
    assert "3 of 4 rows hold, 1 have no record" in capsys.readouterr().out

    rows = export.export_private("my-river", http=Http(base_url=node.url), with_proof=True)
    good = next(r for r in rows if r["reward_record"])
    names = {c.name: c.holds for c in export.verify([good], pubkey_b32=node.pub)[0].checks}
    assert names == {"task": True, "record": True, "row_bytes": True, "reference": True, "time": True, "seal": True, "reward": True}

    def broken(change) -> set:
        r = json.loads(json.dumps(good))
        change(r)
        return {c.name for c in export.verify([r], pubkey_b32=node.pub)[0].failed()}

    assert "row_bytes" in broken(lambda r: r.update(outcome=999.0))
    assert "record" in broken(lambda r: (r.update(outcome=999.0), r["reward_record"]["body"]["value"]["outcome"].update(value=999.0)))
    assert broken(lambda r: r["proof"]["reveal"].update(salt_hex="03" * 32)) == {"seal"}
    assert broken(lambda r: r["proof"].update(entry_cbor_hex=_entry(b"\x09" * 32).hex())) == {"seal"}
    assert {c.name for c in export.verify([good], pubkey_b32="a" * 52)[0].failed()} == {"record"}
    assert main(["rlvr", "export", "-o", out]) == 1


def test_fit_stops_at_a_row_that_does_not_hold(node, tmp_path, capsys):
    loop, raw = str(tmp_path / "loop"), answered(node, tmp_path)
    main(["rlvr", "evolve", "run", loop, "--deck", "my-river", "--base-url", node.url, "--forecasts", raw, "--commit", "--log-entry-stays"])
    settle(node)
    rows = export.export_private("my-river", http=Http(base_url=node.url))
    rows[5]["outcome"] = 104.0 + rows[5]["outcome"]
    bad = str(tmp_path / "bad.jsonl")
    export.write_jsonl(rows, bad)
    capsys.readouterr()
    assert main(["rlvr", "evolve", "fit", loop, "--rows", bad]) == 1
    assert "does not hold" in capsys.readouterr().out
    assert not (tmp_path / "loop" / "outcomes.jsonl").exists()


def test_a_forecast_logged_in_a_batch_is_not_counted_as_an_entry(node, tmp_path, monkeypatch):
    loop, raw = str(tmp_path / "loop"), answered(node, tmp_path)
    post = node.post
    monkeypatch.setattr(node, "post", lambda path, body: {**post(path, body), "public_log": {"status": "waiting"}})
    run = ["rlvr", "evolve", "run", loop, "--deck", "my-river", "--base-url", node.url, "--forecasts", raw]
    assert main([*run, "--commit", "--log-entry-stays"]) == 0
    assert len(node.commits) == 30
    assert evolve.summary(evolve.Folder(loop))["log_entries"] == 0
