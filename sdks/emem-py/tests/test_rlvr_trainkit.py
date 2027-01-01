"""The training kit: the replay environment, the training export, the
offline verify and the evaluation adapter, against a stand-in server.

No test reaches the network. `rlvr_standin.py` serves the RLVR routes on
127.0.0.1; the tests that need it also need blake3 and cryptography (the
`signing` extra) and are skipped without them. Written as unittest cases so
`python -m unittest` runs them where pytest is not installed.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from ememdev.rlvr import _cbor, evals, export  # noqa: E402
from ememdev.rlvr._http import Http, RlvrHTTPError  # noqa: E402
from ememdev.rlvr.env import ReplayEnv, forecast_value, replay_days, run_replays  # noqa: E402

try:
    import blake3  # noqa: F401
    import cryptography  # noqa: F401

    HAVE_SIGNING = True
except ImportError:  # pragma: no cover
    HAVE_SIGNING = False

if not HAVE_SIGNING and os.environ.get("GITHUB_ACTIONS") == "true":
    raise RuntimeError("blake3 or cryptography is missing in CI, so the stand-in tests would be skipped")

QUANTILE_ITEM = {"task": {"form": {"quantiles": {"levels": [0.1, 0.5, 0.9]}}}}
PROB_ITEM = {"task": {"form": {"probability": {"op": "gt", "threshold": 30.0}}}}


class _Scripted(BaseHTTPRequestHandler):
    """Answers each request with the next (status, body, headers) in `script`."""

    script: list = []
    seen: list = []

    def log_message(self, *a):
        pass

    def _answer(self):
        self.seen.append((self.command, self.path))
        status, body, headers = self.script.pop(0) if self.script else (200, {"ok": True}, {})
        raw = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(raw)))
        for k, v in headers.items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        self._answer()

    def do_POST(self):
        n = int(self.headers.get("content-length") or 0)
        self.rfile.read(n)
        self._answer()


class Scripted:
    def __init__(self, script):
        handler = type("H", (_Scripted,), {"script": list(script), "seen": []})
        self.handler = handler
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.server.shutdown()
        self.server.server_close()


class StandardLibraryOnly(unittest.TestCase):
    """What runs with nothing installed beyond Python."""

    def test_the_kit_imports_without_httpx(self):
        code = (
            "import sys; sys.modules['httpx'] = None\n"
            "import ememdev.rlvr.env, ememdev.rlvr.export, ememdev.rlvr.evals\n"
            "import ememdev\n"
            "try:\n"
            "    ememdev.Client\n"
            "except ImportError:\n"
            "    print('client-needs-httpx')\n"
        )
        env = dict(os.environ, PYTHONPATH=os.pathsep.join(p for p in sys.path if p))
        out = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, timeout=60)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("client-needs-httpx", out.stdout)

    def test_forecast_value_takes_the_shapes_a_policy_returns(self):
        q = {"quantiles": {"levels": [0.1, 0.5, 0.9]}}
        self.assertEqual(forecast_value([1, 2, 3]), {"quantiles": [1.0, 2.0, 3.0]})
        self.assertEqual(forecast_value((3, 2, 1)), {"quantiles": [3.0, 2.0, 1.0]})  # never sorted
        self.assertEqual(forecast_value(None), "abstain")
        self.assertEqual(forecast_value("abstain"), "abstain")
        self.assertEqual(forecast_value(0.3), {"probability": 0.3})
        self.assertEqual(forecast_value({"probability": 1}), {"probability": 1.0})
        with self.assertRaises(ValueError):
            forecast_value(12.0, q)
        with self.assertRaises(ValueError):
            forecast_value({"quantiles": [1], "probability": 0.2})
        with self.assertRaises(TypeError):
            forecast_value(True)

    def test_parse_answer_is_a_fixed_rule(self):
        p = evals.parse_answer
        self.assertEqual(p('{"quantiles": [10, 12, 14]}', QUANTILE_ITEM), {"quantiles": [10.0, 12.0, 14.0]})
        self.assertEqual(p("[10, 12, 14]", QUANTILE_ITEM), {"quantiles": [10.0, 12.0, 14.0]})
        self.assertEqual(p("0.9: 14, 0.1: 10.5, 0.5 = 12", QUANTILE_ITEM), {"quantiles": [10.5, 12.0, 14.0]})
        self.assertEqual(p("I expect 9.5, 12 and 13.25 C", QUANTILE_ITEM), {"quantiles": [9.5, 12.0, 13.25]})
        self.assertEqual(p("14, 12, 10", QUANTILE_ITEM), {"quantiles": [14.0, 12.0, 10.0]})  # kept, scores -1
        self.assertIsNone(p("about 12", QUANTILE_ITEM))
        self.assertIsNone(p("", QUANTILE_ITEM))
        self.assertIsNone(p('{"probability": 0.2}', QUANTILE_ITEM))
        self.assertEqual(p("0.35", PROB_ITEM), {"probability": 0.35})
        self.assertEqual(p('{"probability": 1.5}', PROB_ITEM), {"probability": 1.5})
        self.assertIsNone(p("0.2 or 0.3", PROB_ITEM))

    def test_read_answer_reads_a_reasoning_models_reply(self):
        r = evals.read_answer
        want = {"quantiles": [10.0, 12.5, 14.0]}
        good = '{"quantiles": [10, 12.5, 14]}'
        for text in [
            good,
            "<think>the last 14 days, near 3</think>" + good,
            "of 0.1 the last 3 were</think>\n```json\n" + good + "\n```",
            "<thinking>a <think>b</think> 7</thinking>" + good + " I used 14 readings.",
            "Answer: " + good + " Done.",
            'First {"quantiles": [1, 2, 3]}, no: ' + good,
            '{"task": "abc", "quantiles": [10, 12.5, 14], "note": {"n": 3}}',
            '{"forecast": {"quantiles": [10, 12.5, 14]}, "days": [1, 2, 3]}',
            '{"0.1": 10, "0.5": 12.5, "0.9": 14}',
            '{"quantiles": {"0.10": 10, "q0.5": "12.5", "0.9": 14}, "unit": "C"}',
            "The set {a, b} and an open \" quote. " + good,
            "10, 12.5 and 14",
            "0.9: 14, 0.1: 10, 0.5 = 12.5",
        ]:
            self.assertEqual(r(text, QUANTILE_ITEM), want, text)
        self.assertEqual(r('{"task": "x", "probability": 0.3}', PROB_ITEM), {"probability": 0.3})
        self.assertEqual(r("<think>0.9? no</think>0.35", PROB_ITEM), {"probability": 0.35})
        for text in ["abstain", "<think>10 11 12</think> Abstain.", "**abstain**"]:
            self.assertEqual(r(text, QUANTILE_ITEM), "abstain", text)

    def test_read_answer_guesses_nothing(self):
        r = evals.read_answer
        for text in [
            "", None, "<think>10, 12, 14", "10, 12, 14</think>", "about 12",
            '{"low": 10, "mid": 12, "high": 14}',
            '{"quantiles": [10, 12, 14',
            '{"quantiles": "10, 12, 14"}',
            '{"quantiles": [10, null, 14]}', '{"quantiles": [10, true, 14]}', '{"quantiles": [NaN, 12, 14]}',
            '{"quantiles": {"0.1": 10, "0.5": 12}}',
            '{"quantiles": [10, 12, 1e999]}', '{"quantiles": []}',
            '{"probability": 0.2}',
        ]:
            self.assertIsNone(r(text, QUANTILE_ITEM), text)
        # Kept as given: the recipe scores it.
        self.assertEqual(r('{"quantiles": [14, 12]}', QUANTILE_ITEM), {"quantiles": [14.0, 12.0]})
        self.assertEqual(r('{"probability": 1.5}', PROB_ITEM), {"probability": 1.5})
        self.assertIsNone(r('{"probability": true}', PROB_ITEM))
        with self.assertRaises(ValueError):
            r("x", QUANTILE_ITEM, "rlvr_answer@9")

    def test_the_first_answer_rule_still_reads_as_it_did(self):
        r = evals.read_answer
        thought = '<think>the last 14 days, near 3</think>{"quantiles": [10, 12, 14]}'
        self.assertIsNone(r(thought, QUANTILE_ITEM, "rlvr_answer@1"))
        self.assertEqual(r("abstain", QUANTILE_ITEM, "rlvr_answer@1"), "abstain")
        self.assertEqual(r("[1, 2, 3]", QUANTILE_ITEM, "rlvr_answer@1"), {"quantiles": [1.0, 2.0, 3.0]})

    def test_read_answer_reads_what_the_apps_prompt_asks_for(self):
        # web/app/src/features/rlvr/lib.ts, modelPrompt: "Return a JSON object
        # with task set to the exact task ID and quantiles set to ...".
        lib = os.path.join(os.path.dirname(__file__), "..", "..", "..", "web", "app", "src", "features", "rlvr", "lib.ts")
        if os.path.exists(lib):
            with open(lib, encoding="utf-8") as f:
                self.assertIn("Return a JSON object with task set to the exact task ID and ", f.read())
        cid = "a2" * 26
        text = json.dumps({"task": cid, "quantiles": [10, 12, 14]})
        self.assertEqual(evals.read_answer(text, QUANTILE_ITEM), {"quantiles": [10.0, 12.0, 14.0]})
        self.assertEqual(evals.read_answer(json.dumps({"task": cid, "probability": 0.4}), PROB_ITEM), {"probability": 0.4})

    def test_no_text_makes_read_answer_slow_or_raise(self):
        n = 400_000
        good = '{"quantiles": [1, 2, 3]}'
        for text in [
            "{" * n, '{"a":' * n, '{"a":[' * n, '{"a":[{},' * n, "[" * n + good, '{"a":"' * n, '{"' * n,
            "{}" * n, '{"quantiles":[' + "1," * n, '{"quantiles": ' + "9" * n + "}", '{"quantiles": [' + "9" * n + "]}",
            "<think>" * n, "</think>" * n, "<think></think>" * n, "\\" * n, '"' * n, " " * n + "1", "1 " * n, "\u0000" * n,
            '{"a":' * 900 + "1" + "}" * 900, ('{"a":[' + "{}," * 60) * 900,
        ]:
            t = time.perf_counter()
            for item in (QUANTILE_ITEM, PROB_ITEM):
                evals.read_answer(text, item)
            self.assertLess(time.perf_counter() - t, 5, text[:12])
        self.assertEqual(evals.read_answer("x" * n + good, QUANTILE_ITEM), {"quantiles": [1.0, 2.0, 3.0]})

    def test_cbor_decode_reads_what_encode_writes(self):
        for v in [0, 23, 24, 255, 65_536, -1, -500, 0.5, 1.8, -0.0, 1e300, "text", [1, [2, 3]], {"a": 1, "b": [0.25, "x"]}]:
            self.assertEqual(_cbor.decode(_cbor.encode(v)), v)
        with self.assertRaises(ValueError):
            _cbor.decode(_cbor.encode(1) + b"\x00")
        with self.assertRaises(ValueError):
            _cbor.decode(b"\x9f\x01\xff")  # an indefinite array

    def test_a_retryable_refusal_is_retried_with_backoff(self):
        busy = (429, {"message": "episode_cap_open: 4 open", "details": {"code": "episode_cap_open"}}, {"retry-after": "3"})
        with Scripted([busy, (503, {"message": "busy"}, {}), (200, {"episode": "x"}, {})]) as s:
            waits = []
            h = Http(base_url=s.url, api_key="k", sleep=waits.append)
            self.assertEqual(h.post_json("/v1/rlvr/episodes", {}), {"episode": "x"})
            self.assertEqual(len(waits), 2)
            self.assertEqual(waits[0], 3.0)  # Retry-After
            self.assertGreater(waits[1], 0)

    def test_a_daily_cap_is_not_retried(self):
        cap = (429, {"message": "episode_cap_day: 20 today", "details": {"code": "episode_cap_day"}}, {})
        with Scripted([cap, (200, {}, {})]) as s:
            waits = []
            h = Http(base_url=s.url, api_key="k", sleep=waits.append)
            with self.assertRaises(RlvrHTTPError) as e:
                h.post_json("/v1/rlvr/episodes", {})
            self.assertEqual((e.exception.status, e.exception.code), (429, "episode_cap_day"))
            self.assertEqual(waits, [])

    def test_a_spent_plan_is_not_waited_for(self):
        # Retry-After runs to the first of the next month; the run stops now.
        body = {"code": "over_plan", "error": "over_plan", "message": "This account's plan is spent.",
                "details": {"code": "over_plan", "period": "month", "retry_after_s": 777600}}
        with Scripted([(429, body, {"retry-after": "777600"}), (200, {}, {})]) as s:
            waits = []
            h = Http(base_url=s.url, api_key="k", sleep=waits.append)
            with self.assertRaises(RlvrHTTPError) as e:
                h.post_json("/v1/rlvr/episodes", {})
            self.assertEqual((e.exception.status, e.exception.code), (429, "over_plan"))
            self.assertEqual(waits, [])

    def test_a_json_rpc_error_names_its_code(self):
        # What a node answers at the MCP address of an episode it does not hold.
        unknown = {"jsonrpc": "2.0", "id": 1, "error": {"code": -32001, "message": "episode_unknown: no episode `x` on this node"}}
        plain = {"jsonrpc": "2.0", "id": 1, "error": {"code": -32601, "message": "method not found: x"}}
        with Scripted([(404, unknown, {}), (200, unknown, {}), (200, plain, {})]) as s:
            h = Http(base_url=s.url, sleep=lambda _: None)
            for status in (404, 200):
                with self.assertRaises(RlvrHTTPError) as e:
                    h.mcp("/rlvr/e/x/mcp", "tools/list", {})
                self.assertEqual((e.exception.status, e.exception.code), (status, "episode_unknown"))
            with self.assertRaises(RlvrHTTPError) as e:
                h.mcp("/rlvr/e/x/mcp", "nope", {})
            self.assertEqual(e.exception.code, "jsonrpc_-32601")

    def test_retries_stop_at_the_limit(self):
        with Scripted([(503, {"message": "down"}, {})] * 5) as s:
            h = Http(base_url=s.url, retries=2, sleep=lambda _: None)
            with self.assertRaises(RlvrHTTPError) as e:
                h.get_json("/v1/rlvr/decks")
            self.assertEqual(e.exception.status, 503)
            self.assertEqual(len(s.handler.seen), 3)

    def test_an_account_route_without_a_key_is_refused_before_sending(self):
        h = Http(base_url="http://127.0.0.1:9", api_key=None)
        with self.assertRaises(RlvrHTTPError) as e:
            h.post_json("/v1/rlvr/episodes", {"deck": "x"})
        self.assertEqual(e.exception.code, "sign_in_required")

    def test_a_post_is_not_repeated_after_a_network_error(self):
        waits = []
        h = Http(base_url="http://127.0.0.1:9", api_key="k", sleep=waits.append)
        with self.assertRaises(RlvrHTTPError) as e:
            h.post_json("/v1/rlvr/episodes", {})
        self.assertEqual(e.exception.code, "network")
        self.assertEqual(waits, [])

    def test_split_by_time_and_replay_days(self):
        rows = [{"lock_unix": t} for t in (100, 200, 300, None)]
        self.assertEqual(export.split_by_time(rows, 150, 250), ([rows[0]], [rows[1]], [rows[2]]))
        self.assertEqual(replay_days("2025-01-30", "2025-02-02"), ["2025-01-30", "2025-01-31", "2025-02-01", "2025-02-02"])
        self.assertEqual(replay_days("2025-01-01", "2025-01-10", 4), ["2025-01-01", "2025-01-05", "2025-01-09"])

    def test_summarize_is_a_ratio_of_sums(self):
        res = [
            {"status": "scored", "score": 1.0, "reference_score": 2.0, "reward": 0.5},
            {"status": "abstained", "reference_score": 2.0, "reward": 0.0},
            {"status": "malformed", "reward": -1.0},
            {"status": "not_committed"},
        ]
        s = evals.summarize(res)
        # Each item counts; no skill is stated over a part of them.
        self.assertEqual((s["skill"], s["skill_leaves_out"], s["counted"]), (None, 2, 4))
        self.assertEqual((s["mean_reward"], s["mean_rule"]), (-0.5 / 4, "rlvr_mean@2"))
        self.assertAlmostEqual(s["mean_of_answered"], -0.5 / 3)
        late = {"status": "late", "counts_as": {"score": 2.0, "reference_score": 2.0}}
        s = evals.summarize(res[:2] + [late, {"status": "void"}, {"status": "pending: the outcome is read after x"}])
        self.assertEqual((s["counted"], s["pending"], s["skill_leaves_out"]), (3, 1, 0))
        self.assertAlmostEqual(s["mean_reward"], 0.5 / 3)
        self.assertAlmostEqual(s["skill"], 1 - 5.0 / 6.0)


@unittest.skipUnless(HAVE_SIGNING, "the stand-in needs the `signing` extra")
class AgainstTheStandin(unittest.TestCase):
    def setUp(self):
        from rlvr_standin import API_KEY, LIVE_KEY, PUBKEY_B32, Standin

        self.Standin, self.KEY, self.LIVE, self.PUB = Standin, API_KEY, LIVE_KEY, PUBKEY_B32

    def http(self, s, **kw):
        return Http(base_url=s.url, api_key=kw.pop("api_key", self.KEY), sleep=kw.pop("sleep", lambda _: None), **kw)

    def test_reset_and_step_run_one_replay_episode(self):
        with self.Standin() as s:
            env = ReplayEnv("test-t2m", http=self.http(s))
            obs, info = env.reset(as_of="2026-10-01")
            self.assertEqual(obs["mode"], "replay")
            self.assertEqual(obs["as_of"], "2026-10-01T00:00:00Z")
            self.assertEqual(len(obs["tasks"]), 2)
            self.assertTrue(obs["tools"]["mcp"].endswith(f"/rlvr/e/{info['episode']}/mcp"))
            self.assertIn("weather_series", obs["tools"]["names"])
            for t in obs["tasks"]:
                self.assertEqual(t["form"], {"quantiles": {"levels": [0.1, 0.5, 0.9]}})
                self.assertLess(t["lock"], t["window"][0])
            series = env.tool("weather_series", cell=obs["tasks"][0]["cell"], band="era5.t2m",
                              from_="2026-09-20", to="2026-09-30", hour=12)
            self.assertTrue(all(p["available"] <= "2026-10-01T00:00:00Z" for p in series["points"]))
            first, second = (t["cid"] for t in obs["tasks"])
            obs, reward, terminated, truncated, info = env.step({first: [10, 15, 20]})
            self.assertTrue(terminated)
            self.assertFalse(truncated)
            self.assertEqual(obs["status"], "closed")
            # A task the action does not name is sent as an abstention.
            self.assertEqual((info["status"][second], info["unanswered"]), ("abstained", [second]))
            self.assertIn(info["status"][first], ("scored", "malformed", "abstained"))
            self.assertEqual(info["rewards"][second], 0.0)
            self.assertEqual((reward, info["mean_rule"]), (info["rewards"][first] / 2, "rlvr_mean@2"))
            self.assertEqual((info["mean_of_answered"], info["mean_of_answered_rule"]), (info["rewards"][first], "rlvr_mean@1"))
            self.assertEqual(len(info["records"]), 2)
            self.assertTrue(info["transcript"]["token"].startswith(f"emem:episode:{info['handle']}:"))
            self.assertEqual(info["proof"]["records"], info["records"])
            self.assertEqual(info["proof"]["transcript"]["token"], info["transcript"]["token"])
            listed = json.loads(info["proof"]["transcript"]["body"])["answers"]
            self.assertEqual(listed, [r["cid"] for r in info["records"]])
            self.assertIsNone(env.episode)
            with self.assertRaises(RuntimeError):
                env.step({first: [1, 2, 3]})

    def test_an_answer_the_server_could_not_score_yet_is_sent_again(self):
        with self.Standin(not_scored_first=2) as s:
            waits = []
            env = ReplayEnv("test-t2m", http=self.http(s, sleep=waits.append))
            obs, _ = env.reset(as_of="2026-10-01")
            _, _, _, _, info = env.step({t["cid"]: [10, 15, 20] for t in obs["tasks"]})
            self.assertEqual(len(waits), 2)
            self.assertEqual(info["scored"], 2)
        with self.Standin(not_scored_first=99) as s:
            env = ReplayEnv("test-t2m", http=self.http(s, retries=1))
            obs, _ = env.reset(as_of="2026-10-01")
            _, reward, _, _, info = env.step({t["cid"]: [10, 15, 20] for t in obs["tasks"]})
            self.assertEqual(set(info["status"].values()), {"refused:episode_not_scored"})
            self.assertEqual((reward, info["scored"], info["records"]), (0.0, 0, []))

    def test_spent_reads_count_as_an_abstention_and_not_the_floor(self):
        def step(code, named=True):
            with self.Standin(refuse_after=(1, code)) as s:
                env = ReplayEnv("test-t2m", http=self.http(s))
                obs, _ = env.reset(as_of="2026-10-01")
                first, second = (t["cid"] for t in obs["tasks"])
                action = {first: [10, 15, 20]}
                if named:
                    action[second] = [10, 15, 20]
                _, reward, _, _, info = env.step(action)
                self.assertEqual(info["status"][second], f"refused:{code}")
                self.assertAlmostEqual(reward, (info["rewards"][first] + info["counted"][second]) / 2)
                return info["counted"][second]

        for code in ("episode_upstream_spent", "episode_over_plan", "internal"):
            self.assertEqual((step(code), step(code, named=False)), (0.0, 0.0), code)
        # A refusal that the agent caused keeps the floor.
        self.assertEqual(step("episode_call_limit"), -1.0)

    def test_step_refuses_a_task_the_episode_did_not_assign(self):
        with self.Standin() as s:
            env = ReplayEnv("test-t2m", http=self.http(s))
            env.reset(as_of="2026-10-01")
            with self.assertRaises(KeyError):
                env.step({"a" * 52: [1, 2, 3]})
            env.close()
            self.assertIsNone(env.episode)

    def test_a_void_task_is_neither_reward_nor_row(self):
        from rlvr_standin import PLACES

        with self.Standin(void_cells={p["cell"] for p in PLACES}) as s:
            http = self.http(s)
            env = ReplayEnv("test-t2m", http=http)
            obs, info = env.reset(as_of="2026-10-01")
            _, reward, _, _, inf = env.step({t["cid"]: [1, 2, 3] for t in obs["tasks"]})
            self.assertEqual(set(inf["status"].values()), {"void"})
            self.assertEqual(inf["scored"], 0)
            self.assertEqual(reward, 0.0)
            self.assertEqual(inf["records"], [])
            self.assertEqual(export.rows_from_episode(inf["view"], info["opened"]), [])

    def test_reset_without_a_key_names_the_refusal(self):
        with self.Standin() as s:
            env = ReplayEnv("test-t2m", http=self.http(s, api_key="emk" + "_wrong"))
            with self.assertRaises(RlvrHTTPError) as e:
                env.reset(as_of="2026-10-01")
            self.assertEqual((e.exception.status, e.exception.code), (401, "sign_in_required"))

    def test_a_replay_too_recent_is_refused(self):
        with self.Standin() as s:
            env = ReplayEnv("test-t2m", http=self.http(s))
            with self.assertRaises(RlvrHTTPError) as e:
                env.reset(as_of="2026-11-29")
            self.assertEqual(e.exception.code, "episode_replay_too_recent")

    def test_a_seeded_reset_picks_the_same_as_of(self):
        with self.Standin() as s:
            env = ReplayEnv("test-t2m", http=self.http(s), as_of_range=("2026-08-01", "2026-10-31"))
            a = env.reset(seed=11)[1]["as_of"]
            b = env.reset(seed=11)[1]["as_of"]
            env.close()
            self.assertEqual(a, b)

    def test_run_replays_backs_off_then_stops_at_the_day_cap(self):
        with self.Standin(day_cap=2, busy_first=1) as s:
            waits = []
            http = self.http(s, sleep=waits.append)
            with tempfile.TemporaryDirectory() as d:
                path = os.path.join(d, "replay.jsonl")
                summary = run_replays(
                    lambda obs, env: {t["cid"]: [10, 15, 20] for t in obs["tasks"]},
                    replay_days("2026-09-01", "2026-09-04"),
                    deck="test-t2m",
                    http=http,
                    pace_s=0.5,
                    dataset=path,
                )
                self.assertEqual(summary.stopped_by, "episode_cap_day")
                self.assertEqual([r.error for r in summary.results], [None, None, "episode_cap_day"])
                self.assertEqual(len(summary.rows), 4)
                self.assertEqual(len(export.read_jsonl(path)), 4)
            self.assertIn(0.0, waits)  # the open cap's Retry-After: 0
            self.assertEqual(waits.count(0.5), 2)  # pace between episodes
            self.assertEqual({r["source"] for r in summary.rows}, {"replay"})
            self.assertIsNotNone(summary.mean_reward())

    def test_run_replays_closes_an_episode_whose_policy_failed(self):
        def refused(obs, env):
            env.tool("field_series", cell=obs["tasks"][0]["cell"])  # not offered in an episode
            return {}

        def broken(obs, env):
            raise ZeroDivisionError("the policy's own bug")

        with self.Standin() as s:
            summary = run_replays(refused, ["2026-09-01", "2026-09-02"], deck="test-t2m", http=self.http(s), pace_s=0)
            self.assertEqual([r.error for r in summary.results], ["episode_unknown_tool"] * 2)
            # The tasks of such an episode stay in the mean, as abstentions.
            self.assertEqual([len(r.counted) for r in summary.results], [2, 2])
            self.assertEqual(summary.mean_reward(), 0.0)
            self.assertIsNone(summary.stopped_by)
            with self.assertRaises(ZeroDivisionError):
                run_replays(broken, ["2026-09-03"], deck="test-t2m", http=self.http(s), pace_s=0)
            self.assertTrue(all(e["closed"] for e in s.world.episodes.values()))

    def test_trace_rows_keep_provenance_and_verify(self):
        with self.Standin() as s:
            http = self.http(s)
            rows = export.export_trace(self.LIVE[:8], http=http, with_results=True)
            self.assertEqual(len(rows), 4)
            for r in rows:
                self.assertEqual(r["v"], export.ROW_SCHEMA)
                self.assertTrue(r["task_token"].startswith("emem:task:"))
                self.assertTrue(r["outcome_token"].startswith("emem:fact:"))
                self.assertTrue(r["reward_token"].startswith("emem:derived:"))
                self.assertEqual(r["measurement"]["class"], "reanalysis")
                self.assertIsInstance(r["lock_unix"], int)
                self.assertEqual(len(r["window_unix"]), 2)
                self.assertTrue(r["provenance"]["trace_token"].startswith("emem:rvt:"))
                self.assertEqual(set(r["line_extra"]), {"residual", "median", "pit", "pit_range", "pit_rule"})
                self.assertEqual(len(r["reference_inputs"]), r["reference_readings"])
                if r["status"] == "scored":
                    self.assertEqual(r["residual"]["pit_rule"], "emem.rlvr.pit.v1")
                    self.assertAlmostEqual(r["residual"]["residual"], r["outcome"] - r["forecast"]["quantiles"][1])
                else:
                    self.assertIsNone(r["residual"])  # an abstention has none
            cids = [x.rsplit(":", 1)[1] for r in rows for x in [r["outcome_token"]] + r["reference_inputs"]]
            facts = export.fetch_facts(cids, http=http)
            verdicts = export.verify(rows, facts=facts)
            for r, v in zip(rows, verdicts):
                self.assertTrue(v.ok, v.failed())
                for name in ("task", "row_bytes", "seal", "trace_root", "reward", "outcome", "reference"):
                    self.assertTrue(v.check(name).holds, (name, v.check(name)))
                if r["status"] == "scored":
                    self.assertTrue(v.check("residual").holds)
            served = json.loads(json.dumps(rows[0]))
            served["line_extra"]["pit"] = 0.5 if served["line_extra"]["pit"] != 0.5 else 0.25
            self.assertFalse(export.verify([served])[0].check("residual").holds)

    def test_trace_rows_rebuild_their_task_from_the_deck(self):
        with self.Standin() as s:
            rows = export.export_trace(self.LIVE[:8], http=self.http(s))
            self.assertTrue(all(r["task_json"] for r in rows))
            self.assertTrue(all(r["reference_inputs"] is None for r in rows))
            v = export.verify(rows)
            self.assertTrue(all(x.ok for x in v))
            self.assertIsNone(v[0].check("outcome"))  # no facts given
            self.assertTrue(v[0].check("reward").holds)

    def test_verify_finds_each_kind_of_tampering(self):
        with self.Standin() as s:
            rows = export.export_trace(self.LIVE[:8], http=self.http(s))
        bad = [json.loads(json.dumps(r)) for r in rows]
        bad[0]["reward"] = 0.99
        bad[1]["provenance"]["reveal"]["salt_hex"] = "00" * 32
        bad[1]["provenance"]["canonical"] = bad[1]["provenance"]["canonical"].replace('"salt_hex":"', '"salt_hex":"00', 1)
        bad[3]["provenance"]["canonical"] = bad[3]["provenance"]["canonical"].replace(":", ": ", 1)
        v = export.verify(bad)
        self.assertFalse(v[0].check("row_bytes").holds)
        self.assertFalse(v[0].check("reward").holds)
        self.assertFalse(v[1].check("seal").holds)
        self.assertTrue(v[2].check("row_bytes").holds and v[2].check("seal").holds and v[2].check("reward").holds)
        self.assertFalse(v[3].check("row_bytes").holds)  # the bytes no longer hash to the entry
        self.assertFalse(v[2].check("trace_root").holds)  # and the root no longer folds
        partial = export.verify(rows[:3])
        self.assertIsNone(partial[0].check("trace_root").holds)

    def test_lines_from_another_trace_size_are_refused(self):
        with self.Standin() as s:
            http = self.http(s)
            lines = export.read_training_lines(self.LIVE[:8], size=2, http=http)
            trace = export.read_trace(self.LIVE[:8], http=http)
            with self.assertRaises(ValueError):
                export.rows_from_trace(trace, lines)
            self.assertEqual(len(export.rows_from_trace(export.read_trace(self.LIVE[:8], 2, http=http), lines)), 2)

    def test_replay_rows_verify_against_the_pinned_key(self):
        with self.Standin() as s:
            http = self.http(s)
            env = ReplayEnv("test-t2m", http=http)
            obs, info = env.reset(as_of="2026-10-01")
            _, _, _, _, inf = env.step({t["cid"]: [10, 15, 20] for t in obs["tasks"]})
            rows = export.rows_from_episode(inf["view"], info["opened"], export.read_decks(http=http))
            self.assertEqual(len(rows), 2)
            cids = [x.rsplit(":", 1)[1] for r in rows for x in [r["outcome_token"]] + r["reference_inputs"]]
            facts = export.fetch_facts(cids, http=http)
            transcript = export.read_transcript(inf["handle"], http=http)
        for r in rows:
            self.assertEqual(r["source"], "replay")
            self.assertEqual(r["transcript"], inf["handle"])
            self.assertEqual(r["transcript_token"], inf["transcript"]["token"])
            self.assertEqual(r["as_of"], "2026-10-01T00:00:00Z")
            self.assertIn(r["reward_record"]["cid"], json.loads(transcript["transcript"]["body"])["answers"])
        for v in export.verify(rows, pubkey_b32=self.PUB, facts=facts):
            self.assertTrue(v.ok, v.failed())
            for name in ("task", "record", "row_bytes", "reward", "outcome", "reference"):
                self.assertTrue(v.check(name).holds, name)
        other = "a" * 52
        self.assertFalse(export.verify(rows, pubkey_b32=other)[0].check("record").holds)
        forged = json.loads(json.dumps(rows[0]))
        forged["reward_record"]["body"] = forged["reward_record"]["body"].replace('"reward":', '"reward": ', 1)
        self.assertFalse(export.verify([forged], pubkey_b32=self.PUB)[0].check("record").holds)
        wrong = json.loads(json.dumps(rows[0]))
        wrong["reference"]["quantiles"][1] += 0.5
        w = export.verify([wrong], pubkey_b32=self.PUB, facts=facts)[0]
        self.assertFalse(w.check("row_bytes").holds)
        self.assertFalse(w.check("reference").holds)

    def test_the_dataset_round_trips_through_jsonl_and_parquet(self):
        with self.Standin() as s:
            rows = export.export_trace(self.LIVE[:8], http=self.http(s))
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "rows.jsonl")
            self.assertEqual(export.write_jsonl(rows, p), 4)
            back = export.read_jsonl(p)
            self.assertEqual(back, rows)
            self.assertTrue(all(v.ok for v in export.verify(back)))
            try:
                import pyarrow.parquet as pq
            except ImportError:
                return
            q = os.path.join(d, "rows.parquet")
            export.write_parquet(rows, q)
            t = pq.read_table(q).to_pylist()
            self.assertEqual(json.loads(t[0]["forecast"]), rows[0]["forecast"])
            self.assertEqual(t[0]["reward"], rows[0]["reward"])

    def test_measurement_is_null_when_the_server_serves_none(self):
        with self.Standin(measurement=False, line_extra=False) as s:
            rows = export.export_trace(self.LIVE[:8], http=self.http(s))
            items = evals.eval_set("test-t2m", http=self.http(s))
        self.assertTrue(all(r["measurement"] is None and r["line_extra"] is None for r in rows))
        self.assertNotIn("reanalysis", items[0]["input"])

    def test_the_eval_adapter_builds_items_and_reads_results(self):
        with self.Standin() as s:
            http = self.http(s)
            items = evals.eval_set("test-t2m", http=http)
            self.assertEqual(len(items), 2)
            it = items[0]
            self.assertIn(it["metadata"]["lock"], it["input"])
            self.assertIn("0.1, 0.5, 0.9 quantiles", it["input"])
            self.assertIn("in degC", it["input"])
            self.assertIn("reanalysis", it["input"])
            from ememdev.rlvr.task import Task

            self.assertEqual(it["id"], Task.from_value(it["task"]).cid())
            past = evals.eval_set("test-t2m", http=http, day="2026-11-01")
            self.assertEqual(past, [])
            self.assertEqual(len(evals.eval_set("test-t2m", http=http, day="2026-11-01", open_only=False)), 2)
            done = export.read_trace(self.LIVE[:8], http=http)["rows"]
            res = evals.score([{"id": r["row"]["task"]} for r in done] + items, self.LIVE[:8], http=http)
            self.assertEqual([r["status"] for r in res[-2:]], ["not_committed", "not_committed"])
            self.assertEqual(res[0]["reward"], done[0]["row"]["reward"])
            self.assertTrue(res[0]["reward_token"].startswith("emem:derived:"))
            summary = evals.summarize(res)
            self.assertEqual(summary["by_status"]["not_committed"], 2)

    def test_the_cli_exports_and_checks_a_dataset(self):
        import contextlib
        import io

        from ememdev.__main__ import main

        def run(argv):
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = main(argv)
            return code, out.getvalue()

        with self.Standin() as s, tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "rows.jsonl")
            code, text = run(["rlvr", "export", self.LIVE[:8], "-o", p, "--with-results", "--base-url", s.url])
            self.assertEqual(code, 0, text)
            self.assertIn("wrote 4 rows", text)
            code, text = run(["rlvr", "check-rows", p, "--facts-from", s.url])
            self.assertEqual(code, 0, text)
            self.assertIn("4 of 4 rows hold", text)
            self.assertIn("reference:ok", text)
            rows = export.read_jsonl(p)
            rows[2]["reward"] = 1.0
            export.write_jsonl(rows, p)
            code, text = run(["rlvr", "check-rows", p, "--json"])
            self.assertEqual(code, 1)
            self.assertFalse(json.loads(text.splitlines()[2])["ok"])
            code, text = run(["rlvr", "export", "zzzzzzzz", "-o", p, "--base-url", s.url])
            self.assertEqual(code, 1)
            self.assertIn("rlvr_no_commit", text)

    def test_the_gymnasium_wrapper_when_installed(self):
        try:
            import gymnasium  # noqa: F401
        except ImportError:
            self.skipTest("gymnasium is not installed")
        with self.Standin() as s:
            g = ReplayEnv("test-t2m", http=self.http(s), as_of_range=("2026-09-01", "2026-09-30")).gymnasium()
            obs, _ = g.reset(seed=3)
            _, r, term, _, _ = g.step({t["cid"]: [1, 2, 3] for t in obs["tasks"]})
            self.assertTrue(term)


if __name__ == "__main__":
    unittest.main()
