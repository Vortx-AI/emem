"""`ememdev rlvr audit`: it finds nothing here, says no more than that, and
finds a rule that is broken on purpose."""

import json
import socket

import pytest

from ememdev.__main__ import main
from ememdev.rlvr import audit as au


def test_it_calls_nothing_and_says_only_what_it_knows(capsys, monkeypatch):
    def no(*_, **__):
        raise AssertionError("a local command called the network")

    monkeypatch.setattr(socket.socket, "connect", no)
    assert main(["rlvr", "audit"]) == 0
    said = capsys.readouterr().out
    assert "these checks found nothing (" in said and "FOUND" not in said
    assert "safe" not in said.lower() and "certif" not in said.lower()


@pytest.mark.parametrize(
    "name, broken, check",
    [
        ("_counted", lambda tasks, rewards, status, outage: {c: r for c, r in rewards.items() if status[c] == "scored"}, "every question counts"),
        ("read_answer", lambda text, item: {"quantiles": [1.0, 2.5, 4.0]}, "the form of an answer"),
        ("grounded_reward", lambda reply, asked, facts: 1.0, "paid by its record"),
    ],
)
def test_a_broken_rule_is_found(capsys, monkeypatch, name, broken, check):
    monkeypatch.setattr(au, name, broken)
    monkeypatch.setattr(au, "CHECKS", [c for c in au.CHECKS if check in c[0]])
    assert len(au.CHECKS) == 1
    assert main(["rlvr", "audit", "--json"]) == 1
    got = json.loads(capsys.readouterr().out)
    assert got["findings"] and sum(got["checks"].values()) >= len(got["findings"])
