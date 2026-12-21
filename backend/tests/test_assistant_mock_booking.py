"""The mock provider books a tour across several chat turns, the way the demo is run."""

import json

import pytest
from django.utils import timezone
from evals.fixture import EVAL_NOW

from apps.assistant.mock_provider import MockProvider, parse_time
from apps.assistant.service import Assistant
from apps.assistant.tools import AssistantContext, ToolExecutor
from apps.assistant.views import history_for
from apps.crm.models import Channel, Conversation, Message, Prospect, Tour

pytestmark = pytest.mark.django_db


@pytest.fixture
def chat(eval_data):
    prospect = Prospect.objects.create(
        organization=eval_data["org"], first_name="Ana", interested_property=eval_data["maple"]
    )
    conv = Conversation.objects.create(
        organization=eval_data["org"], prospect=prospect, channel=Channel.CHAT
    )
    return AssistantContext(
        prop=eval_data["maple"], now=EVAL_NOW, prospect=prospect, conversation=conv
    )


def say(ctx, text):
    """One widget turn: store the renter's message, answer it with the earlier ones as history."""
    inbound = Message.objects.create(
        organization_id=ctx.organization_id,
        conversation=ctx.conversation,
        direction=Message.Direction.INBOUND,
        channel=Channel.CHAT,
        body=text,
        sent_at=timezone.now(),
    )
    history = history_for(ctx.conversation, inbound)
    return Assistant(MockProvider()).respond(ctx, text, history)


def tool_names(reply):
    return [c["name"] for c in reply.tools_called]


def test_search_units_can_look_up_one_unit_by_number(eval_data, chat):
    ex = ToolExecutor(chat)
    args = dict(property_id=None, beds=None, min_beds=None, max_rent=None, available_by=None)
    out, ok = ex.run("search_units", {**args, "unit_number": "#204"})
    assert ok and [u["unit_number"] for u in json.loads(out)["units"]] == ["204"]
    out, _ = ex.run("search_units", {**args, "unit_number": "305"})  # occupied
    assert json.loads(out)["units"] == []


def test_named_unit_is_found_even_when_it_is_not_among_the_cheapest(chat):
    reply = say(chat, "Can I tour unit 306 on Tuesday?")
    assert "unit 306" in reply.text and "Which works best?" in reply.text
    assert reply.tools_called[0]["input"]["unit_number"] == "306"


def test_follow_ups_pick_the_listed_unit_and_book_the_offered_time(eval_data, chat):
    listing = say(chat, "Do you have any 2 bedroom apartments?")
    assert listing.text.startswith("Unit 306") and "Unit 204" in listing.text

    offer = say(chat, "Could I tour the second one on Tuesday?")
    assert tool_names(offer) == ["search_units", "check_tour_slots"]
    assert "unit 204 on Tuesday, November 3" in offer.text and "10:30 AM" in offer.text

    booked = say(chat, "10:30 works for me")
    assert tool_names(booked) == ["search_units", "check_tour_slots", "book_tour"]
    tour = Tour.objects.get(pk=booked.booked_tour_id)
    assert tour.unit.number == "204" and tour.prospect == chat.prospect
    assert tour.start.astimezone(chat.tz).strftime("%a %H:%M") == "Tue 10:30"
    assert booked.text.startswith("You're booked! Your tour of unit 204")


def test_a_time_alone_is_not_a_booking_without_an_open_offer(chat):
    reply = say(chat, "What are your office hours at 9:30?")
    assert "book_tour" not in tool_names(reply)


@pytest.mark.parametrize(
    "text, expected",
    [
        ("10:30", "10:30"),
        ("at 2", "14:00"),
        ("2:30pm", "14:30"),
        ("noon", "12:00"),
        ("23:00", None),
    ],
)
def test_parse_time_reads_bare_times_as_tour_hours(text, expected):
    assert parse_time(text) == expected
