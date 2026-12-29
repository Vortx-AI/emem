"""Does the Python port reproduce every value the Rust crate wrote?

`vectors/rlvr/golden.json` is written by `crates/emem-rlvr/tests/golden.rs`.
Each test below builds the same inputs in Python, the way golden.rs builds
them, and compares the output with the file: byte for byte for CBOR, JSON
and hashes, and with `==` (never an approximate compare) for every float.
"""

from __future__ import annotations

import dataclasses
import json
import os
import pathlib

import pytest

try:
    import blake3  # noqa: F401

    HAVE_BLAKE3 = True
except ImportError:  # pragma: no cover
    HAVE_BLAKE3 = False

if not HAVE_BLAKE3 and os.environ.get("GITHUB_ACTIONS") == "true":
    raise RuntimeError("blake3 is missing in CI, so the RLVR golden vectors would be skipped")

pytestmark = pytest.mark.skipif(not HAVE_BLAKE3, reason="requires the `signing` extra")

from ememdev.rlvr import anchor, baseline, commit, score  # noqa: E402
from ememdev.rlvr.deck import Deck  # noqa: E402
from ememdev.rlvr.score import Forecast, Scored  # noqa: E402
from ememdev.rlvr.task import VERSION, Form, Op, Reading, Reference, Resolution, Task  # noqa: E402

GOLDEN = json.loads(
    (pathlib.Path(__file__).parent / "vectors" / "rlvr" / "golden.json").read_text("utf-8")
)
TARGET = 1_796_472_000  # 2026-12-05T12:00:00Z


def make_task(form: Form, reference: Reference, scale: float) -> Task:
    return Task(
        v=VERSION,
        deck="",
        cell="defi.zb64a.cAzU.zfa27",
        band="era5.t2m",
        reader="era5@1",
        window=(TARGET - 1_800, TARGET + 1_800),
        resolution=Resolution.nearest(TARGET),
        lock=TARGET - 1_800 - 72 * 3_600,
        form=form,
        reference=reference,
        scale=scale,
    )


def quantile_task() -> Task:
    return make_task(Form.quantiles([0.1, 0.5, 0.9]), Reference.climatology(10, 7), 1.8)


def probability_task() -> Task:
    return make_task(Form.probability(Op.GE, 280.0), Reference.persistence(), 0.25)


def history(t: Task) -> list:
    h = []
    for k in range(1, 11):
        c = baseline.shift_years(t.centre(), -k)
        for d in (-6, -2, 0, 3, 6):
            h.append(Reading(c + d * 86_400, 270.0 + float(k) * 0.7 + float(d) * 0.31))
    h.append(Reading(t.lock - 3_600, 281.4))
    h.append(Reading(t.lock, 999.0))
    h.append(Reading(t.centre(), 998.0))
    return h


def test_both_tasks_match_cbor_and_cid():
    for t, want in zip([quantile_task(), probability_task()], GOLDEN["tasks"]):
        assert t.to_value() == want["task"]
        assert t.canonical_cbor().hex() == want["cbor_hex"]
        assert t.cid() == want["cid"]
        # The JSON the crate wrote reads back to the same task and cid.
        back = Task.from_json(json.dumps(want["task"]))
        assert back == t
        assert back.cid() == want["cid"]
        t.validate()


def test_references_from_history():
    tasks = {t.cid(): t for t in (quantile_task(), probability_task())}
    assert len(GOLDEN["references"]) == 2
    for want in GOLDEN["references"]:
        t = tasks[want["task_cid"]]
        h = history(t)
        assert [r.to_value() for r in h] == want["history"]
        got = baseline.reference(t, h)
        assert got is not None
        assert got.to_value() == want["reference"]


def test_nine_scored_cases_and_skill():
    qt, pt = quantile_task(), probability_task()
    q_ref = baseline.reference(qt, history(qt))
    p_ref = baseline.reference(pt, history(pt))
    q = Forecast.quantiles
    cases = [
        (qt, q([272.0, 274.5, 277.25]), q_ref, 275.1),
        (qt, q([260.0, 261.0, 262.0]), q_ref, 275.1),
        (qt, q([275.1, 275.1, 275.1]), q_ref, 275.1),
        (qt, Forecast.abstain(), q_ref, 275.1),
        (qt, q([3.0, 2.0, 1.0]), q_ref, 275.1),
        (qt, q([272.0, 274.5, 277.25]), q_ref, None),
        (pt, Forecast.probability(0.8), p_ref, 281.0),
        (pt, Forecast.probability(0.8), p_ref, 279.0),
        (pt, Forecast.probability(1.2), p_ref, 279.0),
    ]
    assert len(GOLDEN["rewards"]) == len(cases) == 9
    results = []
    for (t, f, r, y), want in zip(cases, GOLDEN["rewards"]):
        s = score.reward(t, f, r, y)
        assert want["task_cid"] == t.cid()
        assert f.to_value() == want["forecast"]
        assert r.to_value() == want["reference"]
        assert want["outcome"] == y
        assert s.to_value() == want["scored"], (f, s)
        # The same case read from the file's JSON scores identically.
        again = score.reward(
            t, Forecast.from_value(want["forecast"]), Forecast.from_value(want["reference"]), want["outcome"]
        )
        assert again == s
        results.append(s)
    # The crate's `skill` leaves a malformed forecast out; the board and this kit count its floor.
    assert score.skill_counts([dataclasses.replace(s, counts=None) for s in results]) == (GOLDEN["skill"], 0, 2)
    assert score.skill_counts(results)[1:] == (2, 0)


def test_scored_floats_are_bit_identical():
    # == on floats already means bit-identical except for 0.0 against -0.0
    # and NaN; compare the representations too so a sign of zero cannot hide.
    qt = quantile_task()
    s = score.reward(qt, Forecast.quantiles([275.1] * 3), baseline.reference(qt, history(qt)), 275.1)
    assert s == Scored.scored(0.0, 0.8334000000000023, 0.46300000000000124)
    assert repr(s.score) == "0.0"
    assert repr(s.reward) == repr(GOLDEN["rewards"][2]["scored"]["reward"])


def test_deck_cid_and_a_day_of_tasks():
    want = GOLDEN["deck"]
    deck = Deck(
        v=1,
        family="era5.t2m.nearest_hour",
        band="era5.t2m",
        reader="era5@1",
        cells=[f"cell{i:02}" for i in range(12)],
        per_day=4,
        target_hour=12,
        half_window_s=1_800,
        lead_hours=72,
        form=Form.quantiles([0.1, 0.5, 0.9]),
        reference=Reference.climatology(10, 7),
        scale=1.8,
        seed=20_261_129,
    )
    assert deck.to_value() == want["deck"]
    assert Deck.from_value(want["deck"]) == deck
    assert deck.cid() == want["cid"]
    tasks = deck.tasks_for_day(want["day"])
    assert [{"cell": t.cell, "cid": t.cid()} for t in tasks] == want["tasks"]
    for t in tasks:
        t.validate()
        assert t.deck == want["cid"]


def test_commit_bytes_hash_and_path():
    want = GOLDEN["commit"]
    qt = quantile_task()
    c = commit.Commit.new(qt.cid(), Forecast.quantiles([272.0, 274.5, 277.25]), commit.Track.CLOSED_BOOK, "")
    assert c.to_bytes() == want["bytes"].encode("utf-8")
    assert c.to_value() == want["commit"]
    assert commit.Commit.parse(want["bytes"].encode("utf-8")) == c
    from ememdev.rlvr import b32

    assert b32(c.content_hash()) == want["content_hash_b32"]
    assert commit.path("k572x7go", "", qt.cid()) == want["path"]


def test_seal_and_sealed_note():
    want = GOLDEN["seal"]
    qt = quantile_task()
    c = commit.Commit.new(qt.cid(), Forecast.quantiles([272.0, 274.5, 277.25]), commit.Track.CLOSED_BOOK, "")
    salt = bytes.fromhex(want["salt_hex"])
    from ememdev.rlvr import b32

    assert b32(commit.seal(c, salt)) == want["seal_b32"]
    s = commit.Sealed.new(c, salt)
    assert s.to_value() == want["sealed"]
    assert s.to_bytes() == want["sealed_bytes"].encode("utf-8")
    assert b32(s.content_hash()) == want["sealed_content_hash_b32"]
    assert commit.Sealed.parse(want["sealed_bytes"].encode("utf-8")) == s
    assert s.opens(c, salt)
    # A changed salt byte, another forecast or another task does not open it.
    assert not s.opens(c, bytes([salt[0] ^ 1]) + salt[1:])
    other = commit.Commit.new(qt.cid(), Forecast.quantiles([272.0, 274.5, 277.5]), commit.Track.CLOSED_BOOK, "")
    assert not s.opens(other, salt)
    elsewhere = commit.Commit.new("a" * 52, c.forecast, c.track, "")
    assert not commit.Sealed(s.v, "a" * 52, s.seal).opens(c, salt)
    assert not s.opens(elsewhere, salt)
    # The plaintext commit is not a sealed note, and only the canonical bytes parse.
    with pytest.raises(commit.CommitError):
        commit.Sealed.parse(GOLDEN["commit"]["bytes"].encode("utf-8"))
    with pytest.raises(commit.CommitError.NotCanonical):
        commit.Sealed.parse(want["sealed_bytes"].replace(",", ", ").encode("utf-8"))
    with pytest.raises(commit.CommitError.Seal):
        commit.Sealed.parse(commit.Sealed(s.v, s.task, s.seal[:51]).to_bytes())
    with pytest.raises(ValueError):
        commit.seal(c, salt[:31])


def test_a_seal_only_commit_and_its_reveal():
    want = GOLDEN["seal"]
    only = want["seal_only"]
    qt = quantile_task()
    c = commit.Commit.new(qt.cid(), Forecast.quantiles([272.0, 274.5, 277.25]), commit.Track.CLOSED_BOOK, "")
    salt = bytes.fromhex(want["salt_hex"])
    # What the agent sends: the seal, then after the lock the commit and the salt.
    assert commit.seal(c, salt).hex() == want["seal_hex"]
    assert {"seal": commit.seal(c, salt).hex()} == only["commit_body"]
    assert {"commit_hex": c.to_bytes().hex(), "salt_hex": salt.hex()} == only["reveal_body"]
    # The node's note from the seal alone is the note the commit would make.
    s = commit.Sealed.from_seal(qt.cid(), bytes.fromhex(only["commit_body"]["seal"]))
    assert s.to_bytes() == only["sealed_bytes"].encode("utf-8") == want["sealed_bytes"].encode("utf-8")
    assert s == commit.Sealed.new(c, salt)
    revealed = commit.Commit.parse(bytes.fromhex(only["reveal_body"]["commit_hex"]))
    assert s.opens(revealed, bytes.fromhex(only["reveal_body"]["salt_hex"]))
    with pytest.raises(ValueError):
        commit.Sealed.from_seal(qt.cid(), b"\x00" * 31)


def test_numbers_are_spelled_as_serde_json_writes_them():
    import struct

    from ememdev.rlvr import _json

    want = GOLDEN["numbers"]
    assert commit.CANONICAL_FORM in want["note"]
    assert len(want["f64"]) >= 20
    for v in want["f64"]:
        x = struct.unpack(">d", bytes.fromhex(v["bits_hex"]))[0]
        assert _json.format_f64(x) == v["json"], v
        assert struct.pack(">d", _json.loads(v["json"])).hex() == v["bits_hex"], v
    # What a JavaScript client writes, 272 for 272.0, is refused, and the
    # helper gives the bytes it should have sealed.
    c = want["commit"]
    assert c["parse"] == "NotCanonical"
    with pytest.raises(commit.CommitError.NotCanonical) as e:
        commit.Commit.parse(c["sent"].encode("utf-8"))
    assert "272.0, not 272" in str(e.value)
    assert c["canonical"] == GOLDEN["commit"]["bytes"]
    assert commit.Commit.canonical_of(c["sent"]) == c["canonical"].encode("utf-8")
    assert commit.canonical_bytes(c["sent"]).hex() == c["canonical_hex"]
    assert commit.canonical_bytes(json.loads(c["sent"])).hex() == c["canonical_hex"]
    assert commit.canonical_bytes(commit.Commit.parse(c["canonical"])).hex() == c["canonical_hex"]
    with pytest.raises(commit.CommitError.TaskCid):
        commit.canonical_bytes(c["sent"].replace(quantile_task().cid(), "short"))


def test_the_seal_only_helper_makes_the_golden_bodies():
    want = GOLDEN["seal"]
    only = want["seal_only"]
    c = commit.Commit.new(
        quantile_task().cid(), Forecast.quantiles([272.0, 274.5, 277.25]), commit.Track.CLOSED_BOOK, ""
    )
    so = commit.seal_only(c, bytes.fromhex(want["salt_hex"]))
    assert so.commit_body == only["commit_body"]
    assert so.reveal_body == only["reveal_body"]
    assert so.note == only["sealed_bytes"].encode("utf-8")
    fresh = commit.seal_only(c)
    assert len(fresh.salt) == 32 and fresh.salt != so.salt
    assert commit.Sealed.parse(fresh.note).opens(c, fresh.salt)


def test_anchor_message_imprint_and_requests():
    want = GOLDEN["anchor"]
    msg = anchor.message(
        "777er3yihgifqmv5hmc2wwmyszgddzderzhsx6rex4yoakwomvka",
        3_487_000,
        "sa27rh7hguhnsvnmqjytq7m2ewew7avhcjhmszw2yv4vbfw76owq",
    )
    assert msg == want["message"]
    imp = anchor.imprint(msg.encode("utf-8"))
    assert imp.hex() == want["imprint_hex"]
    assert anchor.request(imp).hex() == want["request_hex"]
    assert anchor.request(imp, 0x0102_0304_0506_0708).hex() == want["request_nonce_hex"]


def test_every_golden_section_is_covered():
    # A new section in the file must get a test here, not pass unread.
    assert set(GOLDEN) == {"note", "tasks", "references", "rewards", "skill", "deck", "commit", "anchor", "seal", "numbers"}
