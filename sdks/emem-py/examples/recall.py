"""Minimal end-to-end smoke example: locate → recall → check → cite.

Run against the public hosted instance:

    python examples/recall.py

Or against a local responder:

    EMEM_BASE_URL=http://localhost:5051 python examples/recall.py
"""

from __future__ import annotations

from ememdev import Client, current_fact


def main() -> None:
    with Client() as em:
        loc = em.locate("Mount Fuji")
        cell = loc["cell64"]
        print(f"resolved Mount Fuji → cell64 = {cell}")

        answer = em.recall(cell, bands=["copdem30m.elevation_mean"])
        fact = current_fact(answer, "copdem30m.elevation_mean")
        if fact is None:
            raise SystemExit("emem holds no elevation there")
        print(f"  {fact['band']} = {fact['value']} {fact.get('unit') or ''}")
        print(f"  cite it as {fact['fact_cid']}")

        # For a node of your own, pass its key as expected_key=.
        verdict = em.verify_facts(answer)
        print(f"  checked here: {verdict.state}. {verdict.why}")


if __name__ == "__main__":
    main()
