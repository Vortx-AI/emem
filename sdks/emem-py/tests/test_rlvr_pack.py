"""Offline replay packs: the standard-library Parquet reader, the pack's
checks, the reward rebuilt from the pack, and the three adapters.

The vector in `vectors/rlvr/pack/` is a real pack a node built
(POST /v1/rlvr/packs, parquet-rs), with `node_rewards.json`: the signed
replay reward records the same node gave forecasts for its tasks in replay
episodes. The tests rebuild every one of those rewards from the pack alone
and require them equal as floats. The adapters are run against stand-ins
that follow each framework's documented interface (no framework is
installed here); `vectors/rlvr/pack/README.md` says where each one is from.
Written as unittest cases so `python -m unittest` runs them.
"""

from __future__ import annotations

import asyncio
import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

from ememdev.rlvr import _parquet
from ememdev.rlvr import pack as pack_module
from ememdev.rlvr.adapters import PackEnv, score_reply
from ememdev.rlvr.pack import TREE_FILES, Pack, _index_rows, download, probe_policy

from ememdev.__main__ import main

HERE = Path(__file__).resolve().parent
VECTOR = HERE / "vectors" / "rlvr" / "pack"

try:
    import blake3  # noqa: F401
    import cryptography  # noqa: F401

    HAVE_SIGNING = True
except ImportError:  # pragma: no cover
    HAVE_SIGNING = False

if not HAVE_SIGNING and os.environ.get("GITHUB_ACTIONS") == "true":
    raise RuntimeError("blake3 or cryptography is missing in CI, so the pack checks would be skipped")


# A page header (an index page, so the reader skips its body) whose stated
# size is minus its own length: a reader that trusts it never moves on.
BACKWARD_PAGE = bytes.fromhex("1502" "1502" "150d" "00")


def run_python(code: str, *args: str) -> "subprocess.CompletedProcess[str]":
    """Run code that may hang: a hang is a failed test after 20 seconds."""
    env = dict(os.environ, PYTHONPATH=str(Path(pack_module.__file__).resolve().parents[2]))
    return subprocess.run(
        [sys.executable, "-c", code, *args], capture_output=True, text=True, timeout=20, env=env
    )


class ParquetReaderTest(unittest.TestCase):
    def test_a_page_of_negative_size_is_refused(self) -> None:
        raw = bytearray((VECTOR / "tasks.parquet").read_bytes())
        raw[4:4 + len(BACKWARD_PAGE)] = BACKWARD_PAGE
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "t.parquet"
            path.write_bytes(bytes(raw))
            code = (
                "import sys; from ememdev.rlvr import _parquet\n"
                "try: _parquet.read_table(open(sys.argv[1], 'rb').read())\n"
                "except _parquet.ParquetError as e: print(e)"
            )
            out = run_python(code, str(path))
            self.assertIn("a page of -7 bytes", out.stdout, out.stderr)

    def test_changed_bytes_read_or_are_refused_and_nothing_else(self) -> None:
        raw = (VECTOR / "readings.parquet").read_bytes()
        for i in range(len(raw) - 1100, len(raw)):
            for x in (0x01, 0x80, 0xFF):
                b = bytearray(raw)
                b[i] ^= x
                try:
                    _parquet.read_table(bytes(b))
                except _parquet.ParquetError:
                    pass
        for n in range(0, len(raw), 41):
            with self.assertRaises(_parquet.ParquetError):
                _parquet.read_table(raw[:n])

    def test_sizes_are_bounded_by_the_bytes(self) -> None:
        deep = b"\x1c" * 5_000 + b"\x00" * 5_000
        with self.assertRaises(_parquet.ParquetError):
            _parquet._Thrift(deep).struct()
        # A list that says it holds 2**40 elements.
        with self.assertRaises(_parquet.ParquetError):
            _parquet._Thrift(b"\xf5\x80\x80\x80\x80\x80\x80\x01").value(9)
        # 2**31 definition levels in five bytes.
        with self.assertRaises(_parquet.ParquetError):
            _parquet._hybrid(b"\x80\x80\x80\x80\x10\x01", 1, 3)
        self.assertEqual(_parquet._hybrid(b"\x06\x01", 1, 3), [1, 1, 1])
        self.assertEqual(_parquet._hybrid(b"\x03\x05", 1, 3), [1, 0, 1])

    def test_reads_the_three_tables_the_node_wrote(self) -> None:
        names, tasks = _parquet.read_table((VECTOR / "tasks.parquet").read_bytes())
        self.assertIn("task_cbor", names)
        self.assertEqual(names[0], "task")
        self.assertTrue(tasks)
        self.assertIsInstance(tasks[0]["task_cbor"], bytes)
        self.assertIsInstance(tasks[0]["lock"], int)
        _, readings = _parquet.read_table((VECTOR / "readings.parquet").read_bytes())
        self.assertEqual({r["role"] for r in readings}, {"context", "reference", "outcome"})
        self.assertTrue(all(isinstance(r["admitted"], bool) for r in readings))
        _, facts = _parquet.read_table((VECTOR / "facts.parquet").read_bytes())
        self.assertEqual(len({f["fact"] for f in facts}), len(facts))
        self.assertTrue(_parquet.created_by((VECTOR / "facts.parquet").read_bytes()).startswith("emem rlvr pack v1"))

    def test_refuses_what_is_not_parquet(self) -> None:
        with self.assertRaises(_parquet.ParquetError):
            _parquet.read_table(b"PAR1 not a file PAR1")
        with self.assertRaises(_parquet.ParquetError):
            _parquet.read_table(b"{}")


@unittest.skipUnless(HAVE_SIGNING, "needs blake3 and cryptography (the signing extra)")
class PackChecksTest(unittest.TestCase):
    def setUp(self) -> None:
        self.pack = Pack(VECTOR)
        self.pubkey = self.pack.manifest["index"]["signature"]["pubkey_b32"]

    def test_every_check_holds_on_the_vector(self) -> None:
        checks = self.pack.verify(pubkey_b32=self.pubkey)
        self.assertEqual([c.name for c in checks], ["files", "root", "signature", "facts", "readings", "tasks", "croissant"])
        for c in checks:
            self.assertTrue(c.holds, f"{c.name}: {c.detail}")

    def test_the_index_lists_the_four_files_under_the_manifests_root(self) -> None:
        rows = _index_rows(self.pack.note.decode())
        self.assertEqual(tuple(r[0] for r in rows), TREE_FILES)
        self.assertEqual(self.pack.root, self.pack.manifest["pack"])
        self.assertTrue(self.pack.manifest["token"].startswith("emem:tree:"))

    def test_a_changed_byte_or_another_key_fails(self) -> None:
        tmp = Path(tempfile.mkdtemp())
        try:
            for f in VECTOR.iterdir():
                shutil.copy(f, tmp / f.name)
            raw = bytearray((tmp / "croissant.json").read_bytes())
            raw[raw.index(b"emem replay pack")] ^= 0x20
            (tmp / "croissant.json").write_bytes(bytes(raw))
            by = {c.name: c for c in Pack(tmp).verify(pubkey_b32=self.pubkey)}
            self.assertFalse(by["files"].holds)
            self.assertTrue(by["root"].holds, "the note itself is unchanged")
            shutil.copy(VECTOR / "croissant.json", tmp / "croissant.json")
            note = (tmp / "index.md").read_text()
            row = next(line for line in note.splitlines() if line.startswith("| tasks.parquet |"))
            h = row.split(" | ")[4]
            swapped = h[:-1] + ("a" if h[-1] != "a" else "b")
            (tmp / "index.md").write_text(note.replace(row, row.replace(h, swapped)))
            by = {c.name: c for c in Pack(tmp).verify(pubkey_b32=self.pubkey)}
            self.assertFalse(by["root"].holds)
            self.assertFalse(by["signature"].holds)
            by = {c.name: c for c in Pack(VECTOR).verify(pubkey_b32="a" * 52)}
            self.assertFalse(by["signature"].holds)
        finally:
            shutil.rmtree(tmp)

    def copy(self, tmp: str) -> Path:
        out = Path(tmp) / "pack"
        shutil.copytree(VECTOR, out)
        return out

    def checks(self, p: Pack, **kw: object) -> dict:
        return {c.name: c for c in p.verify(**kw)}

    def test_a_pinned_key_needs_a_signature(self) -> None:
        """Finding 11: no manifest, no signature, or one that cannot be
        checked, is a failure when a key is pinned."""
        manifest = json.loads((VECTOR / "manifest.json").read_text())

        def without_signature(m: dict) -> None:
            del m["index"]["signature"]

        def another_digest(m: dict) -> None:
            m["index"]["signature"]["digest_hex"] = "00" * 32

        def no_base32(m: dict) -> None:
            m["index"]["signature"]["sig_b32"] = "not base32!"

        def no_sig(m: dict) -> None:
            del m["index"]["signature"]["sig_b32"]

        def a_list(m: dict) -> None:
            m["index"] = []

        with tempfile.TemporaryDirectory() as tmp:
            d = self.copy(tmp)
            for text in [None, "", "[]", "{", "[" * 100_000] + [
                json.dumps((f(m), m)[1])
                for f in (without_signature, another_digest, no_base32, no_sig, a_list)
                for m in [json.loads(json.dumps(manifest))]
            ]:
                (d / "manifest.json").unlink(missing_ok=True)
                if text is not None:
                    (d / "manifest.json").write_text(text)
                c = self.checks(Pack(d), pubkey_b32=self.pubkey)["signature"]
                self.assertIs(c.holds, False, (text or "")[:60] + " " + c.detail)
                with contextlib.redirect_stdout(io.StringIO()) as out:
                    code = main(["rlvr", "pack", "verify", str(d), "--pubkey", self.pubkey])
                self.assertEqual(code, 1, out.getvalue())
            (d / "manifest.json").unlink()
            self.assertIsNone(self.checks(Pack(d))["signature"].holds, "nobody signed it and no key is pinned")

    def test_a_missing_crypto_library_is_a_failure(self) -> None:
        with mock.patch.object(pack_module, "_ed25519", lambda *a: None):
            self.assertIs(self.checks(Pack(VECTOR), pubkey_b32=self.pubkey)["signature"].holds, False)
            self.assertIs(self.checks(Pack(VECTOR))["signature"].holds, False)
        with mock.patch.object(pack_module, "_have_blake3", lambda: False):
            for name, c in self.checks(Pack(VECTOR), pubkey_b32=self.pubkey).items():
                self.assertIs(c.holds, False, name)

    def test_the_root_asked_for_is_checked(self) -> None:
        """Finding 17."""
        root = self.pack.root
        self.assertTrue(self.checks(self.pack, root=root)["root"].holds)
        c = self.checks(self.pack, root="a" * 52)["root"]
        self.assertIs(c.holds, False)
        self.assertIn("the one asked for", c.detail)

        class Served:
            def __init__(self, change: object = None) -> None:
                self.change = change

            def request(self, method: str, path: str, accept: str = "") -> types.SimpleNamespace:
                name = path.rsplit("/", 1)[1]
                body = (VECTOR / name).read_bytes()
                return types.SimpleNamespace(body=body + b"x" if name == self.change else body)

        with tempfile.TemporaryDirectory() as tmp:
            for asked, http in (("a" * 52, Served()), (root, Served("readings.parquet"))):
                with self.assertRaises(ValueError):
                    download(asked, Path(tmp) / "bad", http=http)
                self.assertFalse((Path(tmp) / "bad").exists(), "nothing is written")
            download(root, Path(tmp) / "good", http=Served())
            self.assertTrue(all(c.holds for c in Pack(Path(tmp) / "good").verify(pubkey_b32=self.pubkey, root=root)))

    def test_a_file_is_hashed_before_it_is_parsed(self) -> None:
        """Finding 13: a file that is not the one its row names is never
        parsed, so a hostile one cannot hang or exhaust the reader."""
        with tempfile.TemporaryDirectory() as tmp:
            d = self.copy(tmp)
            raw = bytearray((d / "tasks.parquet").read_bytes())
            raw[4:4 + len(BACKWARD_PAGE)] = BACKWARD_PAGE
            (d / "tasks.parquet").write_bytes(bytes(raw))
            code = (
                "import sys; from ememdev.rlvr.pack import Pack\n"
                "p = Pack(sys.argv[1])\n"
                "print([c.name for c in p.verify() if c.holds is False])\n"
                "try: p.task_ids()\n"
                "except ValueError as e: print(e)"
            )
            out = run_python(code, str(d))
            self.assertIn("'files'", out.stdout, out.stderr)
            self.assertIn("tasks.parquet does not match its row", out.stdout)

    def test_only_a_packs_own_files_are_read(self) -> None:
        """A row's label is not a path to open, and a pipe is not a file."""
        code = "import sys; from ememdev.rlvr.pack import Pack\nprint([c.name for c in Pack(sys.argv[1]).verify() if c.holds is False])"
        with tempfile.TemporaryDirectory() as tmp:
            d = self.copy(tmp)
            os.mkfifo(Path(tmp) / "pipe")
            note = (d / "index.md").read_text()
            (d / "index.md").write_text(note.replace("| tasks.parquet |", f"| {tmp}/pipe |"))
            self.assertIn("'files'", run_python(code, str(d)).stdout)
            (d / "index.md").write_text(note)
            (d / "tasks.parquet").unlink()
            (d / "tasks.parquet").symlink_to(Path(tmp) / "pipe")
            self.assertIn("'files'", run_python(code, str(d)).stdout)

    def test_a_tasks_columns_are_its_bytes(self) -> None:
        """Finding 12: lock, window, cell, place and split are the task's."""
        for name, value in (
            ("lock", self.pack.tasks[0]["lock"] + 10 * 86_400),
            ("cell", "defi.zb5bf.tigI.zf013"),
            ("band", "era5.rh2m"),
            ("reader", "another@1"),
            ("window_end", 0),
            ("target", 0),
            ("deck_cid", "a" * 52),
            ("form_json", '{"quantiles":{"levels":[0.5]}}'),
            ("reference_rule_json", '{"persistence":{"max_age_s":1}}'),
            ("split", "test"),
            ("place", "Another place"),
            ("place_id", "D48"),
        ):
            p = Pack(VECTOR)
            p.tasks[0][name] = value
            self.assertIs(self.checks(p)["tasks"].holds, False, name)

    def test_a_shifted_lock_does_not_show_the_outcome(self) -> None:
        p = Pack(VECTOR)
        row = p.tasks[0]
        cid, true_lock = row["task"], row["lock"]
        row["lock"] += 10 * 86_400
        row["newest_admissible"] += 10 * 86_400
        leak = dict(p.readings_of(cid, "outcome")[0], role="context", admitted=True)
        p.readings.append(leak)
        p._roles[cid]["context"].append(leak) if leak not in p._roles[cid]["context"] else None
        o = p.observation(cid)
        self.assertEqual(o["lock"], true_lock)
        self.assertNotIn(row["outcome_fact"], {x["fact"] for x in o["context"]})
        self.assertIs(self.checks(p)["readings"].holds, False)
        self.assertIs(self.checks(p)["tasks"].holds, False)

    def test_a_reading_is_of_its_tasks_cell_and_band(self) -> None:
        for name, value in (("cell", "defi.zb5bf.tigI.zf013"), ("band", "era5.rh2m")):
            p = Pack(VECTOR)
            p.facts  # noqa: B018  (read them before the change)
            for t in p.tasks:
                v = json.loads(t["task_json"])
                v[name] = value
                t["task_json"] = json.dumps(v)
                t[name] = value
            c = self.checks(p)["readings"]
            self.assertIs(c.holds, False, name)

    def test_a_window_that_reaches_a_later_split_fails(self) -> None:
        """Finding 15, in the reader."""
        p = Pack(VECTOR)
        p.tasks[1]["split"] = "test"
        lock = p.tasks[1]["lock"]
        with mock.patch.object(Pack, "_split_bounds", lambda self: (lock, lock), create=True):
            c = self.checks(p)["tasks"]
        self.assertIs(c.holds, False)
        self.assertIn("reaches a later split's first lock", c.detail)

    def test_the_observation_never_shows_the_outcome(self) -> None:
        for cid in self.pack.task_ids(status=None):
            o = self.pack.observation(cid)
            outcome = self.pack.by_task[cid]["outcome_fact"]
            shown = {x["fact"] for x in o["context"] + o["reference_inputs"]}
            self.assertNotIn(outcome, shown)
            self.assertTrue(all(x["valid"] <= o["bound"]["newest_admissible"] for x in o["context"]))
            self.assertNotIn("outcome", json.dumps(o))


@unittest.skipUnless(HAVE_SIGNING, "needs blake3 for task cids")
class PackRewardTest(unittest.TestCase):
    def setUp(self) -> None:
        self.pack = Pack(VECTOR)
        self.node = json.loads((VECTOR / "node_rewards.json").read_text())

    def test_the_pack_gives_every_reward_the_node_signed(self) -> None:
        self.assertGreaterEqual(len(self.node["answers"]), 4)
        for a in self.node["answers"]:
            body = json.loads(a["record"]["body"])
            mine = self.pack.reward(a["task"], a["forecast"])
            self.assertEqual(mine.reward, body["reward"], a["task"])
            self.assertEqual(mine.status, body["scored"]["status"])
            self.assertEqual(self.pack.outcome(a["task"]), body["outcome"]["value"])
            self.assertEqual(self.pack.reference(a["task"]).to_value(), body["reference"]["forecast"])
            self.assertEqual(body["v"], "emem.rlvr.replay_reward.v1")

    def test_a_tuple_of_quantiles_scores_as_a_list_does(self) -> None:
        scored = 0
        for cid in self.pack.task_ids():
            ref = self.pack.reference(cid)
            if ref is None or ref.kind != "quantiles":
                continue
            self.assertIsInstance(ref.value, tuple)
            as_tuple = self.pack.reward(cid, {"quantiles": ref.value})
            self.assertEqual(as_tuple, self.pack.reward(cid, {"quantiles": list(ref.value)}))
            scored += 1
        self.assertGreater(scored, 0)

    def test_what_is_not_a_list_or_a_tuple_is_named(self) -> None:
        cid = self.pack.task_ids()[0]
        for bad, kind in (({1.0, 2.0, 3.0}, "set"), ("1, 2, 3", "str"), (1.0, "float"), (None, "NoneType")):
            with self.assertRaisesRegex(ValueError, f"quantiles, expected a list or a tuple of numbers, got {kind}"):
                self.pack.reward(cid, {"quantiles": bad})

    def test_abstain_malformed_and_unparsed(self) -> None:
        cid = self.pack.task_ids()[0]
        self.assertEqual(self.pack.reward(cid, "abstain").reward, 0.0)
        self.assertEqual(self.pack.reward(cid, {"quantiles": [3.0, 2.0, 1.0]}).reward, -1.0)
        self.assertEqual(score_reply(self.pack, cid, "no numbers here").reward, -1.0)
        self.assertEqual(score_reply(self.pack, cid, "abstain").status, "abstained")
        f = probe_policy(self.pack, cid)
        text = json.dumps(f)
        self.assertEqual(score_reply(self.pack, cid, text).reward, self.pack.reward(cid, f).reward)


def _fake(name: str, **attrs: object) -> types.ModuleType:
    m = types.ModuleType(name)
    for k, v in attrs.items():
        setattr(m, k, v)
    return m


class _Model:
    """A pydantic-like base: keyword fields, class defaults copied."""

    def __init__(self, **kw: object) -> None:
        for k in dir(type(self)):
            if not k.startswith("_") and not callable(getattr(type(self), k)) and not isinstance(getattr(type(self), k), property):
                v = getattr(type(self), k)
                setattr(self, k, dict(v) if isinstance(v, dict) else v)
        for k, v in kw.items():
            setattr(self, k, v)


@unittest.skipUnless(HAVE_SIGNING, "needs blake3 for task cids")
class AdapterTest(unittest.TestCase):
    """One episode through each adapter, against the pack."""

    def setUp(self) -> None:
        self.pack = Pack(VECTOR)
        self.cid = self.pack.task_ids(split=None)[0]
        self.forecast = probe_policy(self.pack, self.cid)
        self.want = self.pack.reward(self.cid, self.forecast).reward
        self.saved = {k: v for k, v in sys.modules.items() if k.split(".")[0] in ("openenv", "inspect_ai")}

    def tearDown(self) -> None:
        for k in [k for k in sys.modules if k.split(".")[0] in ("openenv", "inspect_ai")]:
            del sys.modules[k]
        sys.modules.update(self.saved)

    def test_pack_env(self) -> None:
        env = PackEnv(self.pack, split=None)
        obs = env.reset(task=self.cid)
        self.assertIn("prompt", obs)
        r = env.step(json.dumps(self.forecast))
        self.assertEqual(r.reward, self.want)
        with self.assertRaises(RuntimeError):
            env.step("abstain")

    def test_the_split_holds_on_reset_by_cid(self) -> None:
        """Finding 14."""
        train, test = self.pack.task_ids()
        self.pack.by_task[test]["split"] = "test"
        env = PackEnv(self.pack, split="train")
        self.assertEqual(env.tasks, [train])
        with self.assertRaises(KeyError):
            env.reset(task=test)
        with self.assertRaises(ValueError):
            PackEnv(self.pack, split="train", tasks=[train, test])
        self.assertEqual(PackEnv(self.pack, split="test").reset(task=test)["task"], test)

    def test_an_env_with_no_seed_starts_anywhere(self) -> None:
        starts = {PackEnv(self.pack).reset()["task"] for _ in range(64)}
        self.assertEqual(starts, set(self.pack.task_ids()))
        env = PackEnv(self.pack)
        seen = []
        for _ in range(2):
            seen.append(env.reset()["task"])
            env.step("abstain")
        self.assertEqual(set(seen), set(self.pack.task_ids()), "then it walks them all")

    def test_every_reply_is_scored(self) -> None:
        """Finding 16: what is no forecast scores -1; it never raises."""
        from ememdev.rlvr.adapters.verifiers_env import reward_fn

        reward = reward_fn(self.pack)
        texts = [
            "9" * 400,
            '{"quantiles": [' + "9" * 400 + ", 1, 2]}",
            "[" * 200_000,
            '{"quantiles": ' + "[" * 200_000,
            '{"quantiles": 5}',
            '{"quantiles": [1e999, 2, 3]}',
            '{"quantiles": [NaN, 2, 3]}',
            '{"quantiles": [[1], 2, 3]}',
            "1" * 20_000,
            "a" + " " * 200_000 + "a",
            "0.1" * 30_000,
            "\ud800",
            "",
        ]
        for text in texts:
            r = score_reply(self.pack, self.cid, text)
            self.assertEqual(r.reward, -1.0, text[:40])
            self.assertEqual(asyncio.run(reward(text, {"task": self.cid})), -1.0, text[:40])
        for value in (
            {"foo": 1},
            {"quantiles": [10**400, 1, 2]},
            {"quantiles": None},
            {"quantiles": "1,2,3"},
            {"quantiles": [1, 2, 3], "probability": 1},
            {"probability": 10**400},
            {"probability": 0.5},
            [1, 2, 3],
            b"abstain",
            None,
            3,
            {},
        ):
            env = PackEnv(self.pack)
            env.reset(task=self.cid)
            self.assertEqual(env.step(value).reward, -1.0, repr(value)[:40])

    def test_openenv(self) -> None:
        # openenv-core 0.3.0: openenv/core/env_server/{interfaces,types}.py.
        class Environment:
            def __init__(self, transform=None, rubric=None):
                self.transform, self.rubric = transform, rubric

        class Action(_Model):
            metadata: dict = {}

        class Observation(_Model):
            done = False
            reward = None
            metadata: dict = {}

        class State(_Model):
            episode_id = None
            step_count = 0

        sys.modules["openenv"] = _fake("openenv")
        sys.modules["openenv.core"] = _fake("openenv.core")
        sys.modules["openenv.core.env_server"] = _fake("openenv.core.env_server")
        sys.modules["openenv.core.env_server.interfaces"] = _fake("openenv.core.env_server.interfaces", Environment=Environment)
        sys.modules["openenv.core.env_server.types"] = _fake("openenv.core.env_server.types", Action=Action, Observation=Observation, State=State)
        from ememdev.rlvr.adapters.openenv_env import make_environment

        env_cls, action_cls, _ = make_environment(self.pack, split=None)
        env = env_cls()
        obs = env.reset(seed=None, episode_id="ep-1", task=self.cid)
        self.assertFalse(obs.done)
        self.assertEqual(obs.task, self.cid)
        self.assertNotIn("outcome", json.dumps(obs.view))
        out = env.step(action_cls(text=json.dumps(self.forecast)))
        self.assertTrue(out.done)
        self.assertEqual(out.reward, self.want)
        self.assertEqual(env.state.step_count, 1)
        self.assertEqual(env.state.episode_id, "ep-1")

    def test_verifiers(self) -> None:
        from ememdev.rlvr.adapters.verifiers_env import reward_fn, rows

        data = [r for r in rows(self.pack, split=None) if r["id"] == self.cid]
        self.assertEqual(data[0]["prompt"][-1]["role"], "user")
        reward = reward_fn(self.pack)
        got = asyncio.run(reward(json.dumps(self.forecast), data[0]["info"]))
        self.assertEqual(got, self.want)
        self.assertEqual(asyncio.run(reward("a reply with no forecast", data[0]["info"])), -1.0)

    def test_inspect(self) -> None:
        # inspect-ai 0.3.293: Task, Sample, MemoryDataset, generate, scorer, Score.
        made = {}

        class Task:
            def __init__(self, dataset, solver, scorer):
                made.update(dataset=dataset, solver=solver, scorer=scorer)

        class Sample(_Model):
            pass

        def scorer(metrics):
            def deco(f):
                made["metrics"] = metrics
                return f

            return deco

        class Score(_Model):
            pass

        sys.modules["inspect_ai"] = _fake("inspect_ai", Task=Task)
        sys.modules["inspect_ai.dataset"] = _fake("inspect_ai.dataset", MemoryDataset=list, Sample=Sample)
        sys.modules["inspect_ai.solver"] = _fake("inspect_ai.solver", generate=lambda: "generate")
        sys.modules["inspect_ai.scorer"] = _fake("inspect_ai.scorer", Score=Score, scorer=scorer, mean=lambda: "mean", stderr=lambda: "stderr")
        from ememdev.rlvr.adapters.inspect_task import replay_task

        replay_task(self.pack, split=None)
        sample = next(s for s in made["dataset"] if s.id == self.cid)
        self.assertEqual(sample.metadata["task"], self.cid)
        state = types.SimpleNamespace(metadata=sample.metadata, output=types.SimpleNamespace(completion=json.dumps(self.forecast)))
        target = types.SimpleNamespace(text=self.cid)
        s = asyncio.run(made["scorer"](state, target))
        self.assertEqual(s.value, self.want)
        self.assertEqual(made["metrics"], ["mean", "stderr"])


if __name__ == "__main__":
    unittest.main()
