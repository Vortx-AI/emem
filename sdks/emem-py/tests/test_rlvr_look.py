"""The field memory desk: questions answered from a field's own passes, on made-up numbers."""
import json
from datetime import date, timedelta

import pytest

from ememdev.rlvr import desk, desk_rules
from ememdev.rlvr._common import b32, blake3

META = {"band": "s2.ndvi_look", "reader": "s2c1_l2a_ndvi_3x3@1", "collection": "sentinel-2-c1-l2a"}


def made(day, v):
    """A pass whose nine cells all read NDVI `v`; None is a cloud."""
    x = {"id": f"S2_{day}", "t": f"{day}T10:30:00Z", "scl": [4] * 25 if v is not None else [9] * 25}
    if v is not None:
        x.update(red=[round(1000 * (1 - v)) + 1000] * 9, nir=[round(1000 * (1 + v)) + 1000] * 9, scale=[0.0001] * 2, offset=[-0.1] * 2)
    return x


def episode(kind, ask, answer, cite_days, days, looks, today="2024-06-30", question="?"):
    place = {"cell": "a.b.c.d", "tile": "T1", "row": 5, "col": 5}
    rows = []
    for d, v in looks:
        x = made(d, v)
        rows.append([d, desk.look_value(x), b32(blake3(desk.look_fact(place, x, META)))])
    ids = [r[2] for r in rows if r[0] in cite_days]
    item = {"task": {"today": today, "question": question, "memory_from": "2024-01-01", "place": "Cropland"},
            "sealed": {"looks": rows, "ask": {"kind": kind, **ask}, "truth": {"answer": answer, "days": days, "cite": ids}}}
    return desk.open_episode("look", item, META), ids


LOOKS = [("2024-03-01", 0.30), ("2024-03-06", None), ("2024-03-11", 0.52)]


def test_the_value_is_the_greenness_of_the_nine_cells():
    assert desk.look_value(made("2024-03-01", 0.30)) == pytest.approx(0.30)
    assert desk.look_value(made("2024-03-01", None)) is None


def ask_day(answer="0.52"):
    return episode("on", {"day": "2024-03-11"}, answer, ["2024-03-11"] if answer != "not known" else [], [["2024-03-11", "2024-03-11"]], LOOKS)


def test_a_right_cited_answer_earns_one_less_the_reads():
    ep, ids = ask_day()
    ep.act({"read": {"from": "2024-03-11", "to": "2024-03-11"}})
    ep.act({"answer": "0.52", "cite": ids})
    assert ep.pay() == pytest.approx(0.98)  # one request, one clear reading


@pytest.mark.parametrize("answer,cite", [("0.30", True), ("not known", False), ("0.52", False), (["0.52", "0.30"], True), ("", True)])
def test_a_wrong_uncited_or_spread_answer_earns_nothing(answer, cite):
    ep, ids = ask_day()
    ep.act({"read": {"from": "2024-03-11", "to": "2024-03-11"}})
    ep.act({"answer": answer, "cite": ids if cite else []})
    assert ep.pay() == 0


def test_a_right_answer_without_reading_earns_nothing():
    ep, ids = ask_day()
    ep.act({"answer": "0.52", "cite": ids})
    assert ep.pay() == 0


def test_not_known_must_be_looked_up_too():
    def fresh():
        return episode("on", {"day": "2024-03-06"}, "not known", [], [["2024-03-06", "2024-03-06"]], LOOKS)[0]
    ep = fresh()
    ep.act({"answer": "not known", "cite": []})
    assert ep.pay() == 0
    ep = fresh()
    ep.act({"read": {"from": "2024-03-06", "to": "2024-03-06"}})
    ep.act({"answer": "not known", "cite": []})
    assert ep.pay() > 0.9


def test_reading_everything_costs_more_than_reading_the_day():
    looks = [((date(2024, 1, 1) + timedelta(5 * k)).isoformat(), 0.4) for k in range(30)]
    ep, ids = episode("on", {"day": looks[3][0]}, "0.40", [looks[3][0]], [[looks[3][0]] * 2], looks)
    ep.act({"read": {"from": "2024-01-01", "to": "2024-06-30"}})
    ep.act({"answer": "0.40", "cite": ids})
    assert 0 < ep.pay() < 0.75


def test_known_wordings_are_read_and_a_position_is_not_a_date():
    q = json.loads(json.dumps("Cropland near 12.05, 20.24: how green was the field on 2024-03-11?"))
    got = desk_rules.read_question(q)
    assert got is None or got["day"] == "2024-03-11"


def test_a_kind_passes_only_above_its_own_mark_and_a_question_left_out_counts_as_nothing():
    from ememdev.rlvr.cli import _kinds

    class Folder:
        meta = {"pass_marks": {"test": {"mean": 0.5, "kinds": {"hold": {"mean": 0.7, "by": "always no"}, "on": {"mean": 0.2, "by": "always not known"}}}}}
        rows = {str(n): {"sealed": {"place": f"L{n % 10}", "ask": {"kind": "hold" if n % 2 else "on"}}} for n in range(40)}
        # ten places a kind, so that a range can be given
        for n, i in enumerate(rows.values()):
            i["sealed"]["place"] = f"L{n // 2 % 10}"

        def items(self, family, split):
            return self.rows

    d = Folder()
    said = "\n".join(_kinds(desk, d, "test", {id(i): 0.69 if i["sealed"]["ask"]["kind"] == "hold" else 0.98 for i in d.rows.values()}))
    assert "always no): not passed" in said and "always not known): passed" in said and "1 of 2 kinds passed" in said
    few = "\n".join(_kinds(desk, d, "test", {id(i): 1.0 for i in list(d.rows.values())[:4]}))
    assert "20 tasks +0.100" in few and "0 of 2 kinds passed" in few
