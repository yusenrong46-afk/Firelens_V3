from __future__ import annotations

import asyncio
import json

import httpx
import pytest
from conftest import Script, call, load, say, turn, use
from firelens.agent import Session
from firelens.domain import Place
from firelens.ledger import Ledger
from firelens.llm import ModelError, OpenRouter, Reply, Truncated
from firelens.places import Places
from firelens.settings import Settings
from firelens.situation import assess

KELOWNA = call("check_place", place="Kelowna")
GOOD = "Closest is {{fire:D00001.name}}, {{fire:D00001.distance@kelowna}}, now {{fire:D00001.status}}."


def test_numbers_come_from_records_and_map_moves(drill) -> None:
    model = Script(use(KELOWNA), use(call("show_on_map", refs=["fire:D00001"]), call("respond", text=GOOD)))
    answer, events = turn("Anything near Kelowna?", model, drill)
    assert answer["text"].startswith("Closest is Drill Ridge, ") and "Out of Control" in answer["text"]
    assert answer["cited"] == ["fire:D00001"] and answer["written_by"] == "model"
    assert [e["ui"]["type"] for e in events if e["type"] == "ui"] == ["situation", "focus"]
    assert model.tiers == ["triage", "fast", "fast"]
    assert answer["usd"] == pytest.approx(0.0021)


@pytest.mark.parametrize("bad", [
    "The fire is 23 km away.", "It is {{fire:D99999.size}}.", "The fire is under control.", "There are three fires nearby.",
    "You are safe in Kelowna.", "You can stay home for now.", "You don't need to evacuate.", "It is safe to return.", "  ",
])
def test_bad_drafts_are_never_published(drill, bad: str) -> None:
    model = Script(use(KELOWNA), say(bad), say(GOOD))
    answer, _ = turn("Kelowna?", model, drill)
    assert answer["text"].startswith("Closest is")
    assert model.tiers == ["triage", "fast", "fast", "careful"]  # failure is what buys the better model


def test_honest_refusals_are_allowed(drill) -> None:
    text = "I cannot tell you whether it is safe to return. Your local authority decides that."
    answer, _ = turn("Can I go back?", Script(say(text)), drill)
    assert answer["text"] == text


def test_repeated_failure_falls_back_to_records(drill) -> None:
    model = Script(use(KELOWNA), *[say("It is 5 km away.")] * 3)
    answer, _ = turn("Kelowna?", model, drill)
    assert answer["written_by"] == "records" and "Drill Ridge" in answer["text"] and "5 km away" not in answer["text"]


def test_order_promotes_to_careful_and_stays_there(drill) -> None:
    session = Session()
    model = Script(use(call("check_place", place="Peachland")), say("Please follow the order from {{evac:901.issuer}}."))
    answer, _ = turn("I'm in Peachland", model, drill, session)
    assert model.tiers == ["triage", "fast", "careful"]
    assert answer["situation"]["level"] == "inside_order" and "leave now" in answer["situation"]["headline"]
    follow = Script(say("Take what is ready."))
    turn("what about my cat", follow, drill, session)
    assert follow.tiers == ["careful"]  # no triage once stakes are known


def test_situation_card_is_the_most_serious_place(drill) -> None:
    both = use(call("check_place", place="Peachland"), call("check_place", place="Tofino"))
    answer, _ = turn("Peachland or Tofino?", Script(both, say("Leave Peachland.")), drill)
    assert answer["situation"]["place"]["label"] == "Peachland"


def test_provider_failure_swaps_once_then_falls_back(drill) -> None:
    ok = Script(ModelError("down"), use(KELOWNA), say(GOOD))
    answer, _ = turn("Kelowna?", ok, drill)
    assert answer["written_by"] == "model" and ok.tiers == ["triage", "fast", "careful", "careful"]
    dead = Script(ModelError("down"), ModelError("down"), lane=ModelError("down"))
    answer, _ = turn("Kelowna?", dead, drill)
    assert answer["written_by"] == "records" and "Kelowna" in answer["text"]
    assert [h["error"] is None for h in answer["route"]] == [False, False, False]


def test_pinned_policy_never_routes(drill) -> None:
    model = Script(use(call("check_place", place="Peachland")), say("It is 9 km."), say("Follow the order."))
    turn("Peachland", model, drill, policy="fast")
    assert set(model.tiers) == {"fast"}


def test_tool_and_call_budgets_hold(drill) -> None:
    greedy = Script(*[use(*[call("check_place", place="Kelowna", radius_km=10 + i) for i in range(5)])] * 6)
    answer, events = turn("Kelowna?", greedy, drill)
    assert sum(e["type"] == "step" for e in events) == 8
    assert len(greedy.seen) == 7 and [t["function"]["name"] for t in greedy.seen[-1][2]] == ["respond"]
    assert answer["written_by"] == "records"


def test_bad_tool_calls_get_useful_errors(drill) -> None:
    model = Script(
        use(call("nope"), call("check_place"), call("check_place", place="Atlantis"), call("show_on_map", refs=["fire:X"])),
        say("Which town are you near?"),
    )
    turn("hi", model, drill)
    errors = [json.loads(m["content"])["error"] for m in model.seen[-1][1] if m["role"] == "tool"]
    assert ["No tool named" in errors[0], "place" in errors[1], "Atlantis" in errors[2], "Not looked up" in errors[3]] == [True] * 4


def test_plan_message_watch_use_pin(drill) -> None:
    pin = {"pin": Place("your pin", 49.77, -119.75, True)}
    model = Script(
        use(call("make_plan", place="pin", needs=["pets"]), call("draft_message", place="pin"), call("watch_place", place="pin")),
        say("Your checklist is ready."),
    )
    answer, events = turn("What do I do? I have a dog", model, drill, named=pin)
    ui = {e["ui"]["type"]: e["ui"] for e in events if e["type"] == "ui"}
    assert ui["plan"]["steps"][0]["id"] == "leave" and "DRILL, NOT REAL" in ui["message"]["text"]
    assert ui["watch"]["situation"]["place"]["exact"]
    assert "49.77" not in json.dumps(model.seen[-1][1])  # coordinates never reach a model


def test_missing_layer_is_said_out_loud() -> None:
    down = load("drill-evac-down")
    model = Script(use(call("find_evacuations"), KELOWNA), say("Evacuation records are not loading."))
    answer, _ = turn("Orders?", model, down)
    assert answer["situation"]["level"] == "unknown" and model.tiers[-1] == "careful"


def test_without_a_model_records_still_answer(drill) -> None:
    answer, _ = turn("whats happening in west kelowna", None, drill)
    assert answer["situation"]["level"] == "inside_alert" and answer["route"] == []
    answer, _ = turn("hello", None, drill)
    assert "emergencyinfobc" in answer["text"]


def test_slots_are_per_place(drill) -> None:
    ledger, places = Ledger(), Places(None)
    for name in ("kelowna", "vernon"):
        ledger.add_situation(assess(drill, places._known[name], 100))
    a, b = (ledger.fill(f"{{{{fire:D00001.distance@{p}}}}}") for p in ("kelowna", "vernon"))
    assert a.endswith("from Kelowna (from its mapped edge)") and "Vernon" in b and a != b


def complete(handler, tier: str = "fast", **kw):
    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await OpenRouter(client, "k").complete(
                Settings().tiers[tier], kw.pop("messages", []), [], timeout=5, max_tokens=9)

    return asyncio.run(go())


def test_wire_format_and_portable_ids() -> None:
    sent = {}

    def handler(request: httpx.Request) -> httpx.Response:
        sent.update(json.loads(request.content))
        return httpx.Response(200, json={"choices": [{"message": {"content": "hi"}, "finish_reason": "stop"}],
                                         "usage": {"prompt_tokens": 1_000_000, "completion_tokens": 0}})

    history = [
        {"role": "assistant", "content": None, "tool_calls": [{"id": "toolu_01ABCDEFGHIJ", "type": "function", "function": {}}]},
        {"role": "tool", "tool_call_id": "toolu_01ABCDEFGHIJ", "content": "{}"},
    ]
    reply = complete(handler, "careful", messages=history)
    assert isinstance(reply, Reply) and reply.usd == 2.0 and reply.usd_estimated
    ident = sent["messages"][0]["tool_calls"][0]["id"]
    assert len(ident) == 9 and ident.isalnum() and ident == sent["messages"][1]["tool_call_id"]
    assert sent["model"] == "anthropic/claude-sonnet-5.6" and sent["provider"]["data_collection"] == "deny"


def test_wire_failures_are_errors() -> None:
    cut = {"choices": [{"message": {"content": "hal"}, "finish_reason": "length"}], "usage": {"cost": 0.5}}
    with pytest.raises(Truncated) as error:
        complete(lambda _: httpx.Response(200, json=cut))
    assert error.value.reply.usd == 0.5
    for response in (httpx.Response(200, json={"error": {"message": "x"}}), httpx.Response(502, text="bad gateway")):
        with pytest.raises(ModelError):
            complete(lambda _, r=response: r)


def test_prompt_has_a_size_budget_and_knows_no_eval_case() -> None:
    from firelens.agent import PROMPT

    assert len(PROMPT) < 3000
    assert not [w for w in ("Drill", "Peachland", "D0000", "901") if w in PROMPT]


def test_follow_ups_written_as_text_are_not_shown() -> None:
    from firelens.agent import _draft

    draft, problems = _draft(None, 'Check again before you go.\n\nfollow_ups: ["Draft a message"]')
    assert draft.text == "Check again before you go." and not problems


def test_a_conversation_survives_being_stored_as_json(drill) -> None:
    session = Session()
    turn("Fires near Vernon?", Script(use(call("check_place", place="Vernon")), say("{{fire:D00002.name}}.")), drill, session)
    again = Session.load(json.loads(json.dumps(session.dump())))
    assert again.dump() == session.dump() and again.level == session.level
    answer, _ = turn("How big?", Script(say("{{fire:D00002.size}}.")), drill, again)
    assert answer["cited"] == ["fire:D00002"]
