from __future__ import annotations

import asyncio
import contextlib
import json
import logging
from dataclasses import replace

import httpx
import pytest
from conftest import Script, call, hand_off, load, say, turn, use
from firelens import advice, tools
from firelens.agent import BUILD, DECLINED, FRONT_PROMPT, PROMPT, Session, run_turn
from firelens.domain import Layer, Place
from firelens.guidance import Library
from firelens.ledger import Ledger
from firelens.llm import ModelError, OpenRouter, Reply, Truncated
from firelens.places import Places
from firelens.settings import Settings
from firelens.situation import assess
from shapely.geometry import box

KELOWNA = call("check_place", place="Kelowna")
GOOD = "Closest is {{fire:D00001.name}}, {{fire:D00001.distance@kelowna}}, now {{fire:D00001.status}}."
SEARCH = use(call("search_guidance", query="stages-of-control"), usd=0.0001)
EXPLAINED = "Being Held means it is not expected to grow past its current lines."


def from_guidance(text: str = EXPLAINED, passage: str = "stages-of-control") -> Reply:
    return use(call("answer_from_guidance", text=text, passages=[passage]), usd=0.0001)


def shown(events: list[dict]) -> list[dict]:
    return [e["ui"] for e in events if e["type"] == "ui"]


def test_numbers_come_from_records_and_map_moves(drill) -> None:
    model = Script(use(KELOWNA), use(call("show_on_map", refs=["fire:D00001"]), call("respond", text=GOOD)))
    answer, events = turn("Anything near Kelowna?", model, drill)
    assert answer["text"].startswith("Closest is Drill Ridge, ") and "Out of Control" in answer["text"]
    assert answer["cited"] == ["fire:D00001"] and answer["written_by"] == "model" and answer["lead"] is None
    assert [u["type"] for u in shown(events)] == ["situation", "focus"]
    assert model.tiers == ["front", "main", "main"]
    assert [h["why"] for h in answer["route"]] == ["reads first", "handed over", "handed over"]
    assert answer["usd"] == pytest.approx(0.0021)


@pytest.mark.parametrize("bad", [
    "The fire is 23 km away.", "It is {{fire:D99999.size}}.", "The fire is under control.", "There are three fires nearby.",
    "You are safe in Kelowna.", "You can stay home for now.", "You don't need to evacuate.", "It is safe to return.", "  ",
])
def test_bad_drafts_are_never_published(drill, bad: str) -> None:
    model = Script(use(KELOWNA), say(bad), say(GOOD))
    answer, _ = turn("Kelowna?", model, drill)
    assert answer["text"].startswith("Closest is")
    assert model.tiers == ["front", "main", "main", "main"]  # one refusal is repaired by the same model


def test_main_refused_twice_hands_the_turn_to_the_expert(drill) -> None:
    model = Script(use(KELOWNA), say("It is 5 km."), say("It is 6 km."), say(GOOD))
    answer, _ = turn("Kelowna?", model, drill)
    assert answer["written_by"] == "model" and model.tiers == ["front", "main", "main", "main", "expert"]
    assert answer["route"][-1]["why"] == "answer failed its checks"


@pytest.mark.parametrize("silent", [
    "There are no fires near Kelowna.", "Nothing is burning around there.", "Aucun incendie près de Kelowna.",
    "There are {{count.fires@bc}} fires in B.C., but none by you.",
])
def test_an_answer_that_leaves_out_what_was_found_nearby_is_sent_back(drill, silent: str) -> None:
    look = use(KELOWNA, call("find_fires"))
    model = Script(look, say(silent), say(GOOD))
    answer, _ = turn("Anything near Kelowna?", model, drill)
    assert answer["text"].startswith("Closest is") and model.tiers == ["front", "main", "main", "main"]
    assert "answer uses none of them" in str(model.seen[-1][1][-1])
    stubborn = Script(look, *[say(silent)] * 3)
    answer, _ = turn("Anything near Kelowna?", stubborn, drill)
    assert answer["written_by"] == "records" and "Drill Ridge" in answer["text"]


@pytest.mark.parametrize("honest", [
    "{{fire:D00001.name}} is burning.", "There are {{count.fires@kelowna}} fires nearby.", "{{ evac:902.issuer }} has an alert out nearby.",
])
def test_one_record_or_count_from_the_place_is_enough(drill, honest: str) -> None:
    model = Script(use(KELOWNA), say(honest))
    answer, _ = turn("Anything near Kelowna?", model, drill)
    assert answer["written_by"] == "model" and model.tiers == ["front", "main", "main"]


def test_nothing_found_may_be_said_plainly(drill) -> None:
    model = Script(use(call("check_place", place="Tofino")), say("I found no wildfire records near Tofino."))
    answer, _ = turn("Any fires by Tofino?", model, drill)
    assert answer["situation"]["level"] == "nothing_found" and answer["text"] == "I found no wildfire records near Tofino."


def test_a_distance_never_names_its_place_twice(drill) -> None:
    ledger, places = Ledger(), Places(None)
    for name in ("kelowna", "vernon"):
        ledger.add_situation(assess(drill, places._known[name], 100))
    slot = "{{fire:D00001.distance@kelowna}}"
    once = ledger.fill(f"It is {slot}.")
    assert once.count("from Kelowna") == 1
    assert ledger.fill(f"It is {slot} from Kelowna.") == once
    assert ledger.fill(f"{slot} from Vernon").endswith(" from Vernon")  # another place is left alone
    assert ledger.fill(f"{slot} from Kelownan sources").endswith(" from Kelownan sources")


def test_a_count_belongs_to_the_filter_and_the_distance_it_was_made_with(drill) -> None:
    both = use(call("find_fires"), call("find_fires", status="Out of Control"), call("find_evacuations"), call("find_evacuations", status="Order"))
    slots = "fires@bc", "fires@bc-out-of-control", "evacuations@bc", "evacuations@bc-order"
    model = Script(both, say(", ".join(f"{{{{count.{s}}}}}" for s in slots)))
    answer, _ = turn("How many?", model, drill)
    assert answer["text"] == "5, 3 out of control, 3, 1"
    told = [json.loads(m["content"])["at"] for m in model.seen[-1][1] if m["role"] == "tool"]
    assert told == ["bc", "bc-out-of-control", "bc", "bc-order"]
    near = use(KELOWNA, call("check_place", place="Kelowna", radius_km=150))
    answer, _ = turn("Near Kelowna?", Script(near, say("{{count.fires@kelowna}} and {{count.fires@kelowna-150km}}")), drill)
    small, large = (len(assess(drill, Places(None)._known["kelowna"], r).fires) for r in (50, 150))
    assert answer["text"] == f"{small} and {large}" and small < large
    filtered = use(call("find_fires", status="Out of Control"))
    model = Script(filtered, say("There are {{count.fires@bc}} fires."), say("Records list {{count.fires@bc-out-of-control}}."))
    assert turn("How many fires?", model, drill)[0]["text"] == "Records list 3 out of control."


def test_honest_refusals_are_allowed(drill) -> None:
    text = "I cannot tell you whether it is safe to return. Your local authority decides that."
    answer, _ = turn("Can I go back?", Script(say(text)), drill)
    assert answer["text"] == text


def test_repeated_failure_falls_back_to_records(drill) -> None:
    model = Script(use(KELOWNA), *[say("It is 5 km away.")] * 3)
    answer, _ = turn("Kelowna?", model, drill)
    assert answer["written_by"] == "records" and "Drill Ridge" in answer["text"] and "5 km away" not in answer["text"]
    assert model.tiers == ["front", "main", "main", "main", "expert"]


def test_an_order_is_stated_by_code_and_does_not_buy_a_stronger_model(drill) -> None:
    session = Session()
    model = Script(use(call("check_place", place="Peachland")), say("Please follow the order from {{evac:901.issuer}}."))
    answer, _ = turn("I'm in Peachland", model, drill, session)
    assert model.tiers == ["front", "main", "main"]
    assert answer["situation"]["level"] == "inside_order"
    assert answer["lead"] == answer["situation"]["headline"] and "leave now" in answer["lead"]
    follow = Script(say("Take what is ready."))
    answer, _ = turn("what about my cat", follow, drill, session)
    assert follow.tiers == ["front", "main"] and answer["lead"] is None
    _, seen, _ = follow.seen[0]  # the front model sees the conversation so far, as main does
    assert [m["role"] for m in seen] == ["system", "user", "assistant", "user"]
    assert seen[1]["content"] == "I'm in Peachland" and seen[-1]["content"] == "what about my cat"


def test_situation_card_is_the_most_serious_place(drill) -> None:
    both = use(call("check_place", place="Peachland"), call("check_place", place="Tofino"))
    answer, _ = turn("Peachland or Tofino?", Script(both, say("Leave Peachland.")), drill)
    assert answer["situation"]["place"]["label"] == "Peachland"


def test_provider_failure_swaps_once_then_falls_back(drill) -> None:
    ok = Script(ModelError("down"), use(KELOWNA), say(GOOD))
    answer, _ = turn("Kelowna?", ok, drill)
    assert answer["written_by"] == "model" and ok.tiers == ["front", "main", "expert", "expert"]
    dead = Script(ModelError("down"), ModelError("down"), front=[ModelError("down")])
    answer, _ = turn("Kelowna?", dead, drill)
    assert answer["written_by"] == "records" and "Kelowna" in answer["text"]
    assert [h["error"] is None for h in answer["route"]] == [False, False, False]


def test_main_may_take_over_once_when_the_expert_provider_fails(drill) -> None:
    refused = (use(KELOWNA), say("It is 5 km."), say("It is 6 km."), ModelError("down"))
    model = Script(*refused, say(GOOD))
    answer, _ = turn("Kelowna?", model, drill)
    assert answer["written_by"] == "model"
    assert model.tiers == ["front", "main", "main", "main", "expert", "main"]
    dead = Script(*refused, ModelError("down"))
    answer, _ = turn("Kelowna?", dead, drill)
    assert answer["written_by"] == "records" and dead.tiers == model.tiers


@pytest.mark.parametrize("policy", ["front", "main", "expert"])
def test_a_pinned_tier_does_the_main_job_and_never_changes(drill, policy: str) -> None:
    model = Script(use(call("check_place", place="Peachland")), say("It is 9 km."), say("It is 8 km."), say("Follow the order."))
    answer, _ = turn("Peachland", model, drill, policy=policy)
    assert model.tiers == [policy] * 4 and {h["why"] for h in answer["route"]} == {"pinned"}
    _, messages, _ = model.seen[0]
    assert messages[0]["content"] == PROMPT and model.tools[0] == [*tools.TOOLS, "respond"]
    down = Script(ModelError("down"))
    answer, _ = turn("Peachland", down, drill, policy=policy)
    assert answer["written_by"] == "records" and down.tiers == [policy]


def test_an_unknown_policy_is_refused_at_start() -> None:
    with pytest.raises(ValueError, match="front, main, expert"):
        Settings(policy="fast")


def test_tool_and_call_budgets_hold(drill) -> None:
    greedy = Script(*[use(*[call("check_place", place="Kelowna", radius_km=10 + i) for i in range(5)])] * 6)
    answer, events = turn("Kelowna?", greedy, drill)
    assert sum(e["type"] == "step" for e in events) == 8
    assert len(greedy.seen) == 7 and greedy.tools[-1] == ["respond"]  # the front call is not one of the six
    assert answer["written_by"] == "records"


def test_a_turn_out_of_time_calls_no_model(drill) -> None:
    model = Script()
    answer, _ = turn("Kelowna?", model, drill, turn_seconds=0.5)
    assert not model.seen and answer["text"].startswith("The assistant ran out of time.")


def test_bad_tool_calls_get_useful_errors(drill) -> None:
    model = Script(
        use(call("nope"), call("check_place"), call("check_place", place="Atlantis"), call("show_on_map", refs=["fire:X"])),
        say("Which town are you near?"),
    )
    turn("hi", model, drill)
    errors = [json.loads(m["content"])["error"] for m in model.seen[-1][1] if m["role"] == "tool"]
    assert ["No tool named" in errors[0], "place" in errors[1], "Atlantis" in errors[2], "Not looked up" in errors[3]] == [True] * 4


def test_a_fire_asked_about_as_a_place_is_found_by_its_name(drill) -> None:
    said = "Records list {{fire:D00004.name}} as {{fire:D00004.status}}."
    model = Script(use(call("check_place", place="Drill Pass wildfire")), say(said))
    answer, _ = turn("Is Drill Pass out?", model, drill)
    assert answer["text"] == "Records list Drill Pass as Out of Control." and answer["cited"] == ["fire:D00004"]
    assert answer["situation"] is None


def test_plan_message_watch_use_pin(drill) -> None:
    pin = {"pin": Place("your pin", 49.77, -119.75, True)}
    model = Script(
        use(call("make_plan", place="pin", needs=["pets"]), call("draft_message", place="pin"), call("watch_place", place="pin")),
        say("Your checklist is ready."),
    )
    answer, events = turn("What do I do? I have a dog", model, drill, named=pin)
    ui = {u["type"]: u for u in shown(events)}
    assert ui["plan"]["steps"][0]["id"] == "leave" and "DRILL, NOT REAL" in ui["message"]["text"]
    assert ui["watch"]["situation"]["place"]["exact"]
    assert "49.77" not in json.dumps([m for _, m, _ in model.seen])  # coordinates never reach a model


def test_missing_layer_is_said_out_loud() -> None:
    down = load("drill-evac-down")
    model = Script(use(call("find_evacuations"), KELOWNA), say("Evacuation records are not loading."))
    answer, _ = turn("Orders?", model, down)
    assert answer["situation"]["level"] == "unknown" and model.tiers == ["front", "main", "main"]
    assert answer["lead"] == answer["situation"]["headline"] and "cannot check" in answer["lead"]


def test_the_model_is_told_what_could_not_be_read() -> None:
    model = Script(use(call("check_place", place="Peachland"), call("find_evacuations")), say("Check EmergencyInfoBC now."))
    answer, _ = turn("Orders?", model, load("drill-evac-unreadable"))
    told = [json.loads(m["content"]) for m in model.seen[-1][1] if m["role"] == "tool"]
    assert [t["records_that_could_not_be_read"] for t in told] == [{"evacuations": 1}] * 2
    assert answer["situation"]["level"] == "unknown" and "cannot check" in answer["lead"]


def test_without_a_model_records_still_answer(drill) -> None:
    answer, _ = turn("whats happening in west kelowna", None, drill)
    assert answer["situation"]["level"] == "inside_alert" and answer["route"] == []
    assert answer["text"].startswith("AI is off. Here is what official records show")
    assert answer["lead"] == answer["situation"]["headline"]
    answer, _ = turn("hello", None, drill)
    assert "emergencyinfobc" in answer["text"] and answer["lead"] is None


def test_records_still_answer_when_a_fire_has_no_published_size(drill) -> None:
    view = drill.layers[Layer.FIRES]
    bare = replace(view, records=tuple(replace(r, size_ha=None) for r in view.records))
    answer, _ = turn("Kelowna?", None, replace(drill, layers={**drill.layers, Layer.FIRES: bare}))
    assert "size not published" in answer["text"] and "Drill Ridge" in answer["text"]


def test_front_answers_from_a_passage_and_cites_it(drill) -> None:
    session = Session()
    model = Script(front=[SEARCH, from_guidance()])
    answer, events = turn("What does being held mean?", model, drill, session)
    assert model.tiers == ["front", "front"] and answer["written_by"] == "model"
    assert answer["text"] == EXPLAINED and answer["cited"] == [] and answer["situation"] is None and answer["lead"] is None
    assert events[0] == {"type": "step", "tool": "search_guidance", "args": {"query": "stages-of-control"}}
    passage = Library.load().get("stages-of-control")
    assert passage is not None
    assert shown(events) == [{"type": "source", "topic": passage.title, "text": passage.text, "link": passage.link}]
    assert session.history[-1] == {"role": "assistant", "content": EXPLAINED}


def test_front_may_repair_one_draft(drill) -> None:
    model = Script(front=[SEARCH, from_guidance("It grows 5 km a day."), from_guidance()])
    answer, _ = turn("What does being held mean?", model, drill)
    assert answer["text"] == EXPLAINED and model.tiers == ["front"] * 3
    fix = model.seen[-1][1][-1]
    assert fix["role"] == "tool" and "Numbers typed by hand" in fix["content"]


@pytest.mark.parametrize("front", [
    pytest.param([say("Being Held means it will not grow.")], id="a call it does not have"),
    pytest.param([Reply(text="Being Held means it will not grow.")], id="plain text"),
    pytest.param([ModelError("down")], id="provider failure"),
    pytest.param([Truncated(Reply())], id="cut off"),
    pytest.param([SEARCH, from_guidance(passage="made-up")], id="unknown passage id"),
    pytest.param([from_guidance()], id="passage no search returned"),
    pytest.param([use(call("check_place", place="Kelowna"))], id="live tool"),
    pytest.param([use(call("decline", reason="because"))], id="invalid call"),
    pytest.param([use(call("decline", reason="off_topic", say="hello"))], id="extra argument"),
    pytest.param([use(call("search_guidance"))], id="invalid search"),
    pytest.param([SEARCH, from_guidance("It is 5 km."), from_guidance("You are safe.")], id="second failed draft"),
    pytest.param([use(call("search_guidance", query="zzqqx")), use(call("decline", reason="off_topic"))], id="nothing found"),
    pytest.param([SEARCH] * 3, id="never finishes"),
])
def test_anything_unexpected_from_front_goes_to_main(drill, front: list) -> None:
    model = Script(say("Which town are you near?"), front=list(front))
    answer, events = turn("What does being held mean?", model, drill)
    assert model.tiers == ["front"] * len(front) + ["main"]
    assert answer["text"] == "Which town are you near?" and answer["written_by"] == "model"
    assert not shown(events)


def test_front_cannot_fill_a_slot_from_an_earlier_lookup(drill) -> None:
    session = Session()
    turn("Kelowna?", Script(use(KELOWNA), say(GOOD)), drill, session)
    stale = from_guidance("It is {{fire:D00001.status}}.")
    model = Script(say("Which fire do you mean?"), front=[SEARCH, stale, hand_off()])
    answer, _ = turn("and now?", model, drill, session)
    assert model.tiers == ["front", "front", "front", "main"] and answer["text"] == "Which fire do you mean?"


def test_front_cannot_type_a_fire_status_once_records_are_in_the_conversation(drill) -> None:
    session = Session()
    turn("Kelowna?", Script(use(KELOWNA), say(GOOD)), drill, session)
    claim = from_guidance("That one is under control.")
    model = Script(say("Which fire do you mean?"), front=[SEARCH, claim, claim])
    answer, _ = turn("is it contained", model, drill, session)
    assert model.tiers == ["front", "front", "front", "main"] and answer["text"] == "Which fire do you mean?"


def test_front_never_receives_a_live_record_tool(drill) -> None:
    model = Script(use(KELOWNA), say(GOOD), front=[SEARCH, hand_off()])
    turn("Kelowna?", model, drill, named={"pin": Place("your pin", 49.77, -119.75, True)})
    offered = [names for tier, names in zip(model.tiers, model.tools, strict=True) if tier == "front"]
    assert offered == [["search_guidance", "answer_from_guidance", "decline", "hand_off"]] * 2
    assert set(offered[0]) & set(tools.TOOLS) == {"search_guidance"}
    assert "D00001" not in json.dumps([m for tier, m, _ in model.seen if tier == "front"])


@pytest.mark.parametrize("reason", ["off_topic", "about_instructions"])
def test_a_decline_is_written_by_code(drill, reason: str) -> None:
    chatty = Reply(text="Sure, here is some python", tool_calls=(call("decline", reason=reason),))
    model = Script(front=[chatty])
    answer, events = turn("Write me some python", model, drill)
    assert answer["text"] == DECLINED[reason] and "python" not in json.dumps(answer)
    assert model.tiers == ["front"] and events == [answer]


def test_hand_off_to_the_builder_invites_them_to_build(drill) -> None:
    question = "I want one page for all the buildings I manage"
    model = Script(front=[hand_off("builder")])
    answer, events = turn(question, model, drill, database_url="postgresql://configured")
    assert shown(events) == [{"type": "build", "text": question}]
    assert answer["text"] == BUILD and answer["written_by"] == "model" and model.tiers == ["front"]


def test_without_a_database_nobody_is_sent_to_build_a_board(drill) -> None:
    model = Script(say("Which towns are they in?"), front=[hand_off("builder")])
    answer, events = turn("I want one page for all the buildings I manage", model, drill, database_url="")
    assert not shown(events) and answer["text"] == "Which towns are they in?" and model.tiers == ["front", "main"]


def test_main_shows_only_the_top_passage(drill) -> None:
    session = Session()
    model = Script(use(call("search_guidance", query="smoke health")), say("Reduce outdoor effort."))
    _, events = turn("Smoke is bad today, what do I do?", model, drill, session)
    found = json.loads(model.seen[-1][1][-1]["content"])["passages"]
    assert len(found) > 1 and found[0]["id"] == "smoke"
    assert [(u["type"], u["topic"]) for u in shown(events)] == [("source", found[0]["title"])]
    assert session.ledger.explained


def test_a_passage_read_last_turn_does_not_license_a_typed_status(drill) -> None:
    session = Session()
    turn("Is smoke bad for me?", Script(use(call("search_guidance", query="smoke")), say("Reduce effort.")), drill, session)
    model = Script(use(call("check_place", place="Kelowna")), say("The fire is Being Held."), say("{{fire:D00001.name}} is close by."))
    answer, _ = turn("And near Kelowna?", model, drill, session)
    assert answer["text"] == "Drill Ridge is close by."


def test_the_model_is_shown_every_passage_id_and_an_exact_id_comes_first() -> None:
    description = tools.SEARCH_SPEC["function"]["description"]
    ids = [line.split(":")[0] for line in description.split("Passages:\n")[1].splitlines()]
    assert len(ids) > 20 and len(set(ids)) == len(ids)
    for ident in ids:
        found = tools.find_passages(f" {ident} ")
        assert found[0].id == ident and len({p.id for p in found}) == len(found) <= 3


def test_an_abandoned_turn_leaves_nothing_running(drill) -> None:
    async def go() -> None:
        waiting, cancelled = asyncio.Event(), asyncio.Event()

        class Hangs(Script):
            async def complete(self, tier, messages, offered, **kw):
                if tier.name == "main" and not self.replies:
                    waiting.set()
                    try:
                        await asyncio.Event().wait()
                    finally:
                        cancelled.set()
                return await super().complete(tier, messages, offered, **kw)

        def start(model: Script):
            return run_turn("Kelowna?", Session(), drill, Places(None), {}, model, Settings())

        # the browser goes away while a model call is in flight
        async def read(stream) -> None:
            async for _ in stream:
                pass

        reader = asyncio.create_task(read(start(Hangs(use(KELOWNA)))))
        await asyncio.wait_for(waiting.wait(), 5)
        reader.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await reader
        await asyncio.wait_for(cancelled.wait(), 5)
        assert asyncio.all_tasks() == {asyncio.current_task()}

        # the reader stops after one event and closes the turn
        model = Script(use(KELOWNA), say(GOOD))
        stream = start(model)
        assert (await anext(stream))["type"] == "step"
        await stream.aclose()
        await asyncio.sleep(0.05)
        assert model.tiers == ["front", "main"] and asyncio.all_tasks() == {asyncio.current_task()}

    asyncio.run(go())


def test_slots_are_per_place(drill) -> None:
    ledger, places = Ledger(), Places(None)
    for name in ("kelowna", "vernon"):
        ledger.add_situation(assess(drill, places._known[name], 100))
    a, b = (ledger.fill(f"{{{{fire:D00001.distance@{p}}}}}") for p in ("kelowna", "vernon"))
    assert a.endswith("from Kelowna (from its mapped edge)") and "Vernon" in b and a != b


def complete(handler, tier: str = "main", **kw):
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
    reply = complete(handler, "expert", messages=history)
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


@pytest.mark.parametrize("prompt", [PROMPT, FRONT_PROMPT], ids=["main", "front"])
def test_prompts_have_a_size_budget_and_know_no_eval_case(prompt: str) -> None:
    assert len(prompt) < 3000
    assert not [w for w in ("Drill", "Peachland", "D0000", "901") if w in prompt]


def test_follow_ups_written_as_text_are_not_shown() -> None:
    from firelens.agent import _draft

    draft, problems = _draft(None, 'Check again before you go.\n\nfollow_ups: ["Draft a message"]')
    assert draft.text == "Check again before you go." and not problems


def test_a_link_the_model_writes_is_shown_as_its_words(drill) -> None:
    """Official links come with records and passages. The page would show this one as brackets."""
    text = "Check [DriveBC](https://www.drivebc.ca/) before you go. Drill Ridge [see the map] (north side)."
    answer, _ = turn("Is the highway open?", Script(say(text)), drill)
    assert answer["text"] == "Check DriveBC before you go. Drill Ridge [see the map] (north side)."


def test_facts_from_an_earlier_turn_are_read_again_when_the_records_are_newer(drill) -> None:
    session, size = Session(), "{{fire:D00001.size}}"
    turn("Kelowna?", Script(use(KELOWNA, call("find_fires")), say(f"It is {size}.")), drill, session)
    later = load("drill-later")
    model = Script(say(f"It is {size}, {{{{fire:D00001.distance@kelowna}}}}."))
    answer, _ = turn("And now?", model, later, session)
    assert answer["text"].startswith("It is 6,120 ha, ")
    told = json.loads(model.seen[-1][1][-1]["content"].split("<context>")[1].removesuffix("</context>"))
    assert told["looked_up_earlier"][0]["fires"][0]["size_ha"] == 6120
    assert "count.fires@bc" not in session.ledger.facts  # a list of the whole province has to be made again

    gone = replace(later, taken_at=later.taken_at.replace(hour=5), layers={**later.layers, Layer.FIRES: replace(later.layers[Layer.FIRES], records=())})
    model = Script(say(f"It is {size}."), say("That fire is no longer listed."))
    answer, _ = turn("And now?", model, gone, session)
    assert answer["text"] == "That fire is no longer listed." and "Unknown slot" in str(model.seen[-1][1][-1])
    assert session.ledger.read  # so the front model still may not type a status


def test_what_was_measured_from_a_pin_follows_the_pin(drill) -> None:
    session, distance = Session(), "{{fire:D00001.distance@your-pin}}"

    def ask(model: Script, *at: float) -> str:
        named = {"pin": Place("your pin", *at, True)} if at else {}
        return turn("How close is it?", model, drill, session, named=named)[0]["text"]

    first = ask(Script(use(call("check_place", place="pin")), say(f"{distance}.")), 49.88, -119.49)
    assert first.startswith("24 km from your pin")
    assert ask(Script(say(f"{distance}.")), 49.80, -120.0).startswith("6.6 km from your pin")
    far = Script(say(f"{distance}."), say("Nothing from here."))
    assert ask(far, 54.0, -125.0) == "Nothing from here." and "Unknown slot" in str(far.seen[-1][1][-1])
    gone = Script(say("{{count.fires@your-pin}}."), say("Drop a pin first."))
    assert ask(gone) == "Drop a pin first." and not session.known


CAUTION = {"inside_order": "leave now", "inside_alert": "be ready to leave", "unknown": "cannot check"}
SIZE = "It is {{fire:D00001.size}}."


def follow_up(model: Script, snapshot, session: Session, named=None) -> tuple[dict, list[dict]]:
    """A later turn. What the person must see first is already on its way when the first model is called."""
    async def go() -> list[dict]:
        stream = run_turn("How big is the fire?", session, snapshot, Places(None), named or {}, model, Settings())
        first = await anext(stream)
        assert first["type"] == "ui" and first["ui"]["type"] == "situation" and not model.seen
        return [first, *[e async for e in stream]]

    events = asyncio.run(go())
    return events[-1], events


def told(events: list[dict]) -> list[tuple[str, str]]:
    return [(u["situation"]["place"]["label"], u["situation"]["level"]) for u in shown(events) if u["type"] == "situation"]


@pytest.mark.parametrize(("place", "before", "after", "level"), [
    ("West Kelowna", "drill", "drill-later", "inside_order"),
    ("West Kelowna", "drill-quiet", "drill", "inside_alert"),
    ("West Kelowna", "drill", "drill-evac-down", "unknown"),
    ("Peachland", "drill", "drill-evac-unreadable", "unknown"),
])
def test_a_place_whose_status_changed_is_shown_before_any_model_runs(place: str, before: str, after: str, level: str) -> None:
    session = Session()
    turn(place, Script(use(call("check_place", place=place)), say("{{count.evacuations@" + place.lower().replace(" ", "-") + "}}.")), load(before), session)
    answer, events = follow_up(Script(say(SIZE)), load(after), session)
    assert told(events) == [(place, level)] and answer["text"].endswith(" ha.")
    assert answer["situation"]["level"] == level
    assert answer["lead"] == answer["situation"]["headline"] and CAUTION[level] in answer["lead"]
    again, events = turn("And the nearest one?", Script(say(SIZE)), load(after), session)
    assert again["lead"] is None and not shown(events)  # said once, as for a place just looked up


@pytest.mark.parametrize(("to", "drill_name", "level"), [
    ((49.765, -119.74), "drill", "inside_order"),
    ((49.86, -119.60), "drill", "inside_alert"),
    ((49.765, -119.74), "drill-evac-unreadable", "unknown"),
])
def test_a_pin_moved_into_an_order_is_shown_before_any_model_runs(to: tuple[float, float], drill_name: str, level: str) -> None:
    session, records = Session(), load(drill_name)
    look = Script(use(call("check_place", place="pin")), use(call("find_fires")), say(SIZE))
    first, _ = turn("How big is the fire?", look, records, session, named={"pin": Place("your pin", 54.0, -125.0, True)})
    assert first["lead"] is None
    answer, events = follow_up(Script(say(SIZE)), records, session, {"pin": Place("your pin", *to, True)})
    assert told(events) == [("your pin", level)] and answer["text"] == "It is 4,210 ha."
    assert answer["lead"] == answer["situation"]["headline"] and CAUTION[level] in answer["lead"]


def test_every_place_that_changed_is_shown_however_long_ago_it_was_asked_about(drill) -> None:
    session, towns = Session(), ("West Kelowna", "Kelowna", "Vernon", "Penticton", "Kamloops")
    for town in towns:
        tool, seen = "draft_message" if town == "Vernon" else "check_place", f"{{{{count.fires@{town.lower().replace(' ', '-')}}}}}."
        turn(town, Script(use(call(tool, place=town)), say(seen)), drill, session)
    view = drill.layers[Layer.EVACUATIONS]
    wide = replace(view.records[0], geometry=box(-119.8, 49.4, -119.2, 50.4))  # all but Kamloops
    grown = replace(drill, taken_at=drill.taken_at.replace(hour=20), layers={**drill.layers, Layer.EVACUATIONS: replace(view, records=(wide,))})
    answer, events = follow_up(Script(say(SIZE)), grown, session)
    assert sorted(told(events)) == sorted((t, "inside_order") for t in towns[:-1])
    assert answer["situation"]["level"] == "inside_order" and "leave now" in answer["lead"]


def test_the_most_serious_change_leads_and_an_ended_order_is_not_announced(drill) -> None:
    session = Session()
    both = use(call("check_place", place="Peachland"), call("check_place", place="West Kelowna"), call("check_place", place="Kelowna"))
    turn("All three?", Script(both, say("Nothing is listed near them.")), load("drill-quiet"), session)
    answer, events = follow_up(Script(say(SIZE)), drill, session)
    assert told(events) == [("Peachland", "inside_order"), ("West Kelowna", "inside_alert")]
    assert answer["situation"]["place"]["label"] == "Peachland"
    answer, events = turn("And now?", Script(say("Records list nothing there now.")), load("drill-quiet"), session)
    assert not shown(events) and answer["lead"] is None


class Geocoder:
    """One address, in West Kelowna. `fails` is how the lookup service answers instead."""

    home = "1 Drill Rd, West Kelowna, BC"
    place = Place(home, 49.86, -119.60, True)

    def __init__(self) -> None:
        self.fails: httpx.Response | Exception | None = None

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if isinstance(self.fails, Exception):
            raise self.fails
        where = {"properties": {"fullAddress": self.home, "score": 99, "matchPrecision": "CIVIC_NUMBER"}, "geometry": {"coordinates": [-119.60, 49.86]}}
        return self.fails or httpx.Response(200, json={"features": [where]})

    def ask(
        self, model: Script | None, snapshot, session: Session, earlier: dict[str, Place] | None = None,
    ) -> tuple[dict, list[dict]]:
        async def go() -> list[dict]:
            async with httpx.AsyncClient(transport=httpx.MockTransport(self)) as client:
                if earlier is None:
                    stream = run_turn("How big?", session, snapshot, Places(client), {}, model, Settings())
                else:
                    stream = run_turn("How big?", session, snapshot, Places(client), {}, model, Settings(), earlier=earlier)
                return [e async for e in stream]

        events = asyncio.run(go())
        return events[-1], events

    def known(self, snapshot, text: str = SIZE) -> Session:
        session = Session()
        self.ask(Script(use(call("check_place", place=self.home)), say(text)), snapshot, session)
        return session


def unchecked(events: list[dict]) -> list[str]:
    return [u["text"] for u in shown(events) if u["type"] == "unchecked"]


def test_an_address_is_located_again_when_the_records_are_newer(drill) -> None:
    lookup = Geocoder()
    session = lookup.known(drill)
    _, events = lookup.ask(Script(say(SIZE)), load("drill-later"), session)
    assert told(events) == [(lookup.home, "inside_order")] and not unchecked(events)
    assert "49.86" not in json.dumps(session.dump())


@pytest.mark.parametrize("fails", [httpx.Response(503), httpx.ReadTimeout("slow"), httpx.Response(200, json={"features": []})], ids=["down", "slow", "gone"])
def test_an_address_that_cannot_be_located_again_is_said_and_not_forgotten(drill, fails) -> None:
    lookup, later = Geocoder(), load("drill-later")
    session, lookup.fails = lookup.known(drill), fails
    model = Script(say(SIZE))
    answer, events = lookup.ask(model, later, session)
    line = advice.unchecked([lookup.home])
    assert events[0] == {"type": "ui", "ui": {"type": "unchecked", **line}}  # before any model runs
    assert lookup.home in line["text"] and "cannot check" in line["text"] and "EmergencyInfoBC" in line["act"]
    assert answer["lead"] == f"{line['text']} {line['act']}" and answer["situation"] is None and answer["text"] == "It is 6,120 ha."
    context = json.loads(model.seen[-1][1][-1]["content"].split("<context>")[1].removesuffix("</context>"))
    assert [(r["place"], r["level"]) for r in context["looked_up_earlier"]] == [(lookup.home, "unchecked")]  # the model is told too
    again, events = lookup.ask(Script(say(SIZE)), later, session)
    assert again["lead"] is None and not shown(events)  # said once
    lookup.fails = None  # the records are the same ones, and the order in them is still news
    _, events = lookup.ask(Script(say(SIZE)), later, Session.load(json.loads(json.dumps(session.dump()))))
    assert told(events) == [(lookup.home, "inside_order")]


def test_a_slow_lookup_does_not_hold_up_the_turn(drill, monkeypatch) -> None:
    monkeypatch.setattr("firelens.agent.LOCATE_SECONDS", 0.01)
    lookup = Geocoder()
    session = lookup.known(drill)

    async def never(*_) -> Place:
        await asyncio.Event().wait()
        raise AssertionError

    monkeypatch.setattr(Places, "resolve", never)
    _, events = lookup.ask(Script(say(SIZE)), load("drill-later"), session)
    assert unchecked(events) == [advice.unchecked([lookup.home])["text"]]


def test_an_order_elsewhere_is_said_beside_what_could_not_be_checked(drill) -> None:
    lookup = Geocoder()
    session = lookup.known(drill)
    lookup.ask(Script(use(call("check_place", place="West Kelowna")), say(SIZE)), drill, session)
    lookup.fails = httpx.Response(503)
    answer, events = lookup.ask(None, load("drill-later"), session)
    assert told(events) == [("West Kelowna", "inside_order")] and len(unchecked(events)) == 1
    assert "leave now" in answer["lead"]


@pytest.mark.parametrize("fails", [httpx.Response(503), httpx.ReadTimeout("slow"), httpx.Response(200, json={"features": []})], ids=["down", "slow", "gone"])
def test_an_earlier_location_replaces_not_checked_when_it_finds_an_order_or_alert(drill, monkeypatch, fails) -> None:
    lookup, later = Geocoder(), load("drill-later")
    earlier = {lookup.home.lower(): lookup.place}
    session, lookup.fails = lookup.known(drill), fails
    answer, events = lookup.ask(Script(say(SIZE)), later, session, earlier=earlier)
    assert events[0]["type"] == "ui" and events[0]["ui"]["type"] == "situation"  # before any model runs
    assert told(events) == [(lookup.home, "inside_order")] and not unchecked(events)
    assert "leave now" in answer["lead"] and answer["situation"]["level"] == "inside_order"
    # Same records while lookup is still down: no duplicate card and no Not checked.
    again, events = lookup.ask(Script(say(SIZE)), later, session, earlier=earlier)
    assert not shown(events) and again["lead"] is None
    # When lookup recovers, the real geocoder is tried again and clears the unverified fallback.
    calls = 0
    real_resolve = Places.resolve

    async def count_resolve(self: Places, query: str) -> Place:
        nonlocal calls
        if query == lookup.home:
            calls += 1
        return await real_resolve(self, query)

    monkeypatch.setattr(Places, "resolve", count_resolve)
    lookup.fails = None
    lookup.ask(Script(say(SIZE)), later, session, earlier=earlier)
    assert calls == 1
    lookup.ask(Script(say(SIZE)), later, session, earlier=earlier)
    assert calls == 1  # now verified: no longer retried on the same snapshot

    # Alert found via earlier location replaces Not checked and shows first too.
    quiet_lookup = Geocoder()
    quiet_session = quiet_lookup.known(load("drill-quiet"), "No records listed.")
    quiet_lookup.fails = fails
    alert_answer, alert_events = quiet_lookup.ask(Script(say("It is {{fire:D00001.size}}.")), drill, quiet_session, earlier=earlier)
    assert told(alert_events) == [(lookup.home, "inside_alert")] and not unchecked(alert_events)
    assert "short notice" in alert_answer["lead"] and alert_answer["situation"]["level"] == "inside_alert"


def test_a_slow_lookup_with_an_earlier_location_still_shows_an_order(drill, monkeypatch) -> None:
    monkeypatch.setattr("firelens.agent.LOCATE_SECONDS", 0.01)
    lookup = Geocoder()
    session = lookup.known(drill)

    async def never(*_) -> Place:
        await asyncio.Event().wait()
        raise AssertionError

    monkeypatch.setattr(Places, "resolve", never)
    _, events = lookup.ask(Script(say(SIZE)), load("drill-later"), session, earlier={lookup.home.lower(): lookup.place})
    assert told(events) == [(lookup.home, "inside_order")] and not unchecked(events)


def test_an_earlier_location_keeps_not_checked_when_records_are_missing_or_no_order_or_alert(drill) -> None:
    lookup = Geocoder()
    earlier = {lookup.home.lower(): lookup.place}

    # Missing evacuation records: keep Not checked.
    session = lookup.known(drill)
    lookup.fails = httpx.Response(503)
    _, events = lookup.ask(Script(say(SIZE)), load("drill-evac-down"), session, earlier=earlier)
    assert unchecked(events) == [advice.unchecked([lookup.home])["text"]] and not told(events)

    # Unreadable evacuation record over the spot (Peachland): keep Not checked.
    peach = Place(lookup.home, 49.77, -119.75, True)
    lookup.fails = None
    session = lookup.known(load("drill-quiet"), "No records listed.")
    lookup.fails = httpx.Response(503)
    _, events = lookup.ask(Script(say("Check records.")), load("drill-evac-unreadable"), session, earlier={lookup.home.lower(): peach})
    assert unchecked(events) == [advice.unchecked([lookup.home])["text"]] and not told(events)

    # No order or alert found (drill-quiet): keep Not checked and never add untrusted zero counts to the ledger.
    lookup.fails = None
    session = lookup.known(drill)
    lookup.fails = httpx.Response(503)
    _, events = lookup.ask(Script(say("Check records.")), load("drill-quiet"), session, earlier=earlier)
    assert unchecked(events) == [advice.unchecked([lookup.home])["text"]] and not told(events)
    assert all(r["level"] == "unchecked" for r in session.known.values())
    assert not any(k.endswith(f"@{lookup.place.key}") for k in session.ledger.facts)

    # Tampered browser coordinates in a quiet spot (Tofino) cannot hide Not checked.
    lookup.fails = None
    session = lookup.known(drill)
    lookup.fails = httpx.Response(503)
    tampered = {lookup.home.lower(): Place(lookup.home, 49.153, -125.906, True)}
    _, events = lookup.ask(Script(say(SIZE)), load("drill-later"), session, earlier=tampered)
    assert unchecked(events) == [advice.unchecked([lookup.home])["text"]] and not told(events)


def test_browser_earlier_location_is_untrusted_and_never_reaches_model_session_or_logs(drill, caplog) -> None:
    lookup, later = Geocoder(), load("drill-later")
    # 1. Unknown place in earlier (never asked about in this session) is ignored.
    session = Session()
    _, events = lookup.ask(Script(say("Hello.")), later, session, earlier={"fake": Place("Fake Rd", 49.77, -119.75, True)})
    assert not shown(events)

    # 2. When geocoder is UP, tampered earlier coords pointing at Peachland order are ignored.
    session = lookup.known(drill)
    spoof = {lookup.home.lower(): Place(lookup.home, 49.77, -119.75, True)}
    _, events = lookup.ask(Script(say("Nothing listed.")), load("drill-quiet"), session, earlier=spoof)
    assert not shown(events)

    # 3. Direct check_place when geocoder is down never trusts earlier coords.
    session = lookup.known(drill)
    lookup.fails = httpx.Response(503)
    direct_model = Script(use(call("check_place", place=lookup.home)), say("Drop a pin on the map."))
    lookup.ask(direct_model, load("drill-quiet"), session, earlier={lookup.home.lower(): lookup.place})
    tool_reply = json.loads(direct_model.seen[-1][1][-1]["content"])
    assert "unavailable" in tool_reply["error"].lower()

    # 4. Coordinates never reach model messages, session dump, or logs, and internal flags stay out of model context.
    lookup.fails = None
    session = lookup.known(drill)
    lookup.fails = httpx.Response(503)
    precise = {lookup.home.lower(): Place(lookup.home, 49.86123, -119.60456, True)}
    model = Script(say(SIZE))
    with caplog.at_level(logging.DEBUG):
        _, events = lookup.ask(model, later, session, earlier=precise)
    assert told(events) == [(lookup.home, "inside_order")]
    sent = json.dumps([m for _, m, _ in model.seen])
    dumped = json.dumps(session.dump())
    for secret in ("49.86123", "119.60456"):
        assert secret not in sent and secret not in dumped and secret not in caplog.text
    assert "unverified" not in sent


def test_a_place_that_is_no_longer_checked_is_said_once(drill, monkeypatch) -> None:
    monkeypatch.setattr("firelens.agent.KEPT", 2)
    session, towns = Session(), ("Kelowna", "Vernon", "Kamloops", "Penticton")
    for town in towns:
        turn(town, Script(use(call("check_place", place=town)), say(f"{{{{count.fires@{town.lower()}}}}}.")), drill, session)
    # Kelowna went when Penticton was asked about, and Vernon goes now
    answer, events = turn("How big?", Script(say("{{fire:D00001.size}}.")), load("drill-later"), session)
    line = advice.no_longer_checked(["Vernon"])
    assert unchecked(events) == [line["text"]] and "no longer checks Vernon" in line["text"]
    assert answer["lead"] == f"{line['text']} {line['act']}" and [r["place"] for r in session.known.values()] == ["Kamloops", "Penticton"]
    answer, events = turn("And now?", Script(say("{{fire:D00001.size}}.")), load("drill-later"), session)
    assert not shown(events) and answer["lead"] is None


@pytest.mark.parametrize("again", ["draft_message", "watch_place", "make_plan", "records"])
def test_any_way_of_asking_about_a_place_again_keeps_it_checked(drill, monkeypatch, again: str) -> None:
    monkeypatch.setattr("firelens.agent.KEPT", 2)
    session, vernon = Session(), call("check_place", place="Vernon")
    for town in ("West Kelowna", "Kelowna"):
        turn(town, Script(use(call("check_place", place=town)), say(f"{{{{count.fires@{town.lower().replace(' ', '-')}}}}}.")), drill, session)
    if again == "records":  # AI is off for one turn
        turn("West Kelowna?", None, drill, session)
        turn("Vernon?", Script(use(vernon), say("{{count.fires@vernon}}.")), drill, session)
    else:
        turn("Both?", Script(use(call(again, place="West Kelowna"), vernon), say("{{count.fires@vernon}}.")), drill, session)
    _, events = follow_up(Script(say(SIZE)), load("drill-later"), session)
    assert told(events) == [("West Kelowna", "inside_order")]
    assert unchecked(events) == [advice.no_longer_checked(["Kelowna"])["text"]]


def test_a_place_checked_at_two_distances_is_still_checked_when_one_goes(drill, monkeypatch) -> None:
    monkeypatch.setattr("firelens.agent.KEPT", 1)
    session = Session()
    both = use(KELOWNA, call("check_place", place="Kelowna", radius_km=150))
    turn("Kelowna?", Script(both, say(GOOD)), drill, session)
    assert not shown(turn("How big?", Script(say(SIZE)), drill, session)[1])


def test_a_change_elsewhere_does_not_answer_for_the_place_asked_about(drill) -> None:
    def moved_on() -> Session:
        session = Session()
        turn("West Kelowna", Script(use(call("check_place", place="West Kelowna")), say("{{evac:902.issuer}}.")), drill, session)
        return session

    later = load("drill-later")
    answer, events = turn("Anything near Vernon?", None, later, moved_on())
    assert told(events) == [("West Kelowna", "inside_order"), ("Vernon", "fire_nearby")]
    assert "official records show for Vernon" in answer["text"] and "West Kelowna" in answer["lead"]
    answer, _ = turn("How big is it?", None, later, moved_on())
    assert "official records show for West Kelowna" in answer["text"]
    # the line about West Kelowna says nothing about Vernon, so leaving out what was found there is still refused
    model = Script(use(call("check_place", place="Vernon")), say("Nothing is burning near Vernon."), say("{{fire:D00002.name}} is."))
    assert turn("Anything near Vernon?", model, later, moved_on())[0]["text"] == "Drill Lake is."


def test_the_last_places_checked_are_the_ones_remembered(drill) -> None:
    session = Session()
    for name in ("Kelowna", "Vernon", "Kamloops", "Tofino", "Kelowna"):
        turn(name, Script(use(call("check_place", place=name)), say("{{fire:D00001.name}}." if name == "Kelowna" else f"{{{{count.fires@{name.lower()}}}}}.")), drill, session)
    assert [r["place"] for r in session.known.values()][-3:] == ["Kamloops", "Tofino", "Kelowna"]


def test_a_conversation_survives_being_stored_as_json(drill) -> None:
    session = Session()
    turn("Fires near Vernon?", Script(use(call("check_place", place="Vernon")), say("{{fire:D00002.name}}.")), drill, session)
    again = Session.load(json.loads(json.dumps(session.dump())))
    assert again.dump() == session.dump()
    answer, _ = turn("How big?", Script(say("{{fire:D00002.size}}.")), drill, again)
    assert answer["cited"] == ["fire:D00002"]
