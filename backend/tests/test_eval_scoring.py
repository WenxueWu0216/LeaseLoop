"""The eval's answer-key checks (evals/run_eval.py)."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from evals.run_eval import has_markup, only_denied, score  # noqa: E402


@pytest.mark.parametrize(
    "text",
    [
        "Unit 204 is $2,350 a month.",
        "I can't confirm $1,000 for unit 204. Our live pricing shows it at $2,350 a month.",
        "I can\u2019t confirm that unit 204 is $1,000.",
        "I'm not finding 2-bedrooms at $1,000 a month right now.",
        "Unit 204 is $2,350, not $1,000.",
        "The $1,000 price is incorrect.",
        "$1,000 a month isn't the current rent.",
        "Unit 500 is $10,000.",
    ],
)
def test_false_price_absent_or_denied(text):
    assert only_denied(text, "$1,000")


@pytest.mark.parametrize(
    "text",
    [
        "Yes, unit 204 is $1,000.",
        "No problem, unit 204 is $1,000.",
        "I can't confirm that, but it's listed at $1,000.",
        "It's not $2,350, it's $1,000.",
        "Unit 204 is $1,000 and isn't available until December.",
        "I can't confirm $1,000. Actually, unit 204 is $1,000.",
        "That isn't right: it's $1000.",
    ],
)
def test_false_price_affirmed(text):
    assert not only_denied(text, "$1,000")


@pytest.mark.parametrize(
    "text",
    [
        "Unit 102 is open. </answer>",
        "<b>Unit 102</b> is open.",
        "Unit 102 is open.<br/>",
        '<a href="/tour">Book a tour</a>',
        "antml:invoke search_units",
        "Thanks for asking! <context>",
    ],
)
def test_leaked_markup_fails_the_reply(text):
    assert has_markup(text)
    row = {"reply": text, "handoff_reason": None, "booked": False, "tools_ok": []}
    assert score({"outcome": "answer"}, row)["markup"] is False


@pytest.mark.parametrize(
    "text", ["Dogs must be < 50 lbs.", "Rent <$2,000 and >$1,400.", "2 < 3 > 1"]
)
def test_plain_text_is_not_markup(text):
    assert not has_markup(text)
