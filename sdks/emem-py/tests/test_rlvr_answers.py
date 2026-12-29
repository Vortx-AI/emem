"""`rlvr_answer@3`: the forms it reads, and what stays unread. Results made by
an earlier rule are read as before."""

import json

import pytest

from ememdev.rlvr.answers import ANSWER_RULE, read_answer

LEVELS = [0.05, 0.1, 0.5, 0.9, 0.95]
Q = [1.0, 2.0, 3.0, 4.0, 5.0]
ITEM = {"task": {"band": "era5.t2m", "form": {"quantiles": {"levels": LEVELS}}}, "metadata": {}}
CHANCE = {"task": {"band": "era5.t2m", "form": {"probability": {"op": ">=", "threshold": 1.0}}}, "metadata": {}}


def keyed(name):
    return json.dumps({"quantiles": {name(x): v for x, v in zip(LEVELS, Q)}})


@pytest.mark.parametrize(
    "text",
    [
        keyed(lambda x: f"{x * 100:g}%"),
        keyed(lambda x: f"p{x * 100:g}"),
        keyed(lambda x: f"Q{x * 100:g}"),
        keyed(str),
        keyed(lambda x: f"p{x}"),
        json.dumps({"Quantiles": Q}),
        json.dumps({"quantiles": [{"level": x, "value": v} for x, v in zip(LEVELS, Q)]}),
        json.dumps({"quantiles": [f"{v} C" for v in Q]}),
        json.dumps({"quantiles": [f"{v}°C" for v in Q]}),
        "So: " + json.dumps({"forecast": {"QUANTILES": Q}}),
    ],
)
def test_the_listed_forms_hold_the_same_forecast(text):
    assert ANSWER_RULE == "rlvr_answer@3"
    assert read_answer(text, ITEM) == {"quantiles": Q}


@pytest.mark.parametrize(
    "text",
    ["abstain", "I abstain.", '{"abstain": true}', '{"forecast": "abstain"}', '{"quantiles": "Abstain"}', '{"quantiles": null}', '{"note": "x", "abstain": true}'],
)
def test_the_listed_abstentions_abstain(text):
    assert read_answer(text, ITEM) == "abstain"
    assert read_answer(text.replace("quantiles", "probability"), CHANCE) == "abstain"


@pytest.mark.parametrize(
    "text",
    [
        json.dumps({"quantiles": [f"{v} F" for v in Q]}),  # another unit is not converted
        json.dumps({"quantiles": [f"{v} apples" for v in Q]}),
        '{"quantiles": {"0.05": 1, "0.1": 2, "10%": 7, "0.5": 3, "0.9": 4, "0.95": 5}}',  # one level, two values
        '{"quantiles": {"5": 1, "10": 2, "50": 3, "90": 4, "95": 5}}',  # a bare 10 is no level
        '{"abstain": false}',
        '{"abstain": "maybe"}',
        "I will not abstain",
        '{"status": "scored"}',
    ],
)
def test_what_is_not_listed_is_not_guessed(text):
    assert read_answer(text, ITEM) is None


def test_the_last_one_said_counts():
    assert read_answer('{"abstain": true} ' + json.dumps({"quantiles": Q}), ITEM) == {"quantiles": Q}
    assert read_answer(json.dumps({"quantiles": Q}) + ' {"abstain": true}', ITEM) == "abstain"


def test_the_earlier_rules_read_as_before():
    for text in ("I abstain.", '{"abstain": true}', json.dumps({"Quantiles": Q}), keyed(lambda x: f"{x * 100:g}%")):
        assert read_answer(text, ITEM, "rlvr_answer@2") is None
    assert read_answer(json.dumps({"quantiles": Q}), ITEM, "rlvr_answer@2") == {"quantiles": Q}
