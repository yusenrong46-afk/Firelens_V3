"""Suggestions: which ones fit, who may choose among them, and what happens when the choice goes wrong."""

from __future__ import annotations

import asyncio
import json
import re
from dataclasses import replace
from typing import Any

import pytest
from conftest import Script, call, load, use
from fastapi.testclient import TestClient
from firelens import advice, suggest
from firelens.api import create_app
from firelens.domain import Layer, LayerState, Place, Snapshot
from firelens.ledger import _VERDICT
from firelens.llm import ModelError, Reply, Truncated
from firelens.places import Places
from firelens.settings import SELECTORS, Settings
from firelens.situation import Level, Situation, assess

KNOWN = Places(None)._known
DRILLS = {n: load(n) for n in ("drill", "drill-later", "drill-quiet", "drill-evac-down", "drill-evac-unreadable")}
# Each could be taken as "you need not act". None belongs in a suggestion, least of all beside a missing record.
COMFORT = re.compile(r"\b(safe|no (?:active|fires?|orders?|alerts?|records?|wildfires?)|none|nothing|clear|not (?:found|inside|needed)|were found|only if)\b", re.I)


def at(place: str, drill: str = "drill") -> Situation:
    return assess(DRILLS[drill], KNOWN[place])


def without(snapshot: Snapshot, *layers: Layer) -> Snapshot:
    down = {x: replace(snapshot.layers[x], state=LayerState.UNAVAILABLE, records=()) for x in layers}
    return replace(snapshot, layers={**snapshot.layers, **down})


def choose(*ids: str) -> Reply:
    return use(call("choose", ids=list(ids)))


def pick(arm: str, model: Any, *situations: Situation, question: str = "", have: tuple[str, ...] = (), **settings: Any) -> suggest.Picked:
    async def paid() -> Any:
        return model

    return asyncio.run(suggest.pick(arm, situations, question, have, paid, Settings(**settings)))


def ids(picked: suggest.Picked) -> list[str]:
    return [x.id for x, _ in picked.shown]


def by(picked: suggest.Picked) -> list[str]:
    return [who for _, who in picked.shown]


# What fits


@pytest.mark.parametrize(("place", "drill", "fits"), [
    ("peachland", "drill", ["leave", "help"]),
    ("west kelowna", "drill", ["ready", "watch", "tell", "ride", "animals"]),
    ("kelowna", "drill", ["area", "pack", "save", "tell", "ride", "animals"]),
    ("vernon", "drill", ["pack", "save", "tell", "ride", "animals"]),
    ("tofino", "drill", ["pack", "save", "ride", "animals"]),
    ("peachland", "drill-evac-unreadable", ["check-orders", "pack", "ride", "animals"]),
    ("west kelowna", "drill-evac-unreadable", ["check-orders", "ready", "watch", "ride", "animals"]),
    ("tofino", "drill-evac-down", ["check-orders", "pack", "ride", "animals"]),
])
def test_what_fits_follows_from_the_records(place: str, drill: str, fits: list[str]) -> None:
    assert [x.id for x in advice.suggestions(at(place, drill))] == fits


def test_what_is_done_already_is_not_suggested_but_an_order_always_is() -> None:
    assert [x.id for x in advice.suggestions(at("kelowna"), ["plan", "save"])] == ["area", "tell"]
    assert [x.id for x in advice.suggestions(at("peachland"), ["plan", "message", "save"])] == ["leave", "help"]


def test_each_names_the_record_behind_it() -> None:
    def why(place: str, drill: str = "drill") -> tuple[str, str | None]:
        x = advice.suggestions(at(place, drill))[-1]
        return x.why, x.ref

    assert why("peachland") == ("An evacuation order from Drill Regional District covers the centre of Peachland.", "evac:901")
    assert why("west kelowna") == ("An evacuation alert from Drill Regional District covers the centre of West Kelowna.", "evac:902")
    assert why("kelowna") == ("An evacuation alert from Drill Regional District is 4.0 km from the centre of Kelowna.", "evac:902")
    assert why("vernon") == ("Drill Lake (Being Held) is 16 km from the centre of Vernon.", "fire:D00002")
    assert why("tofino") == ("Based on official wildfire records for the centre of Tofino, loaded Aug 14, 2026, 10:00 B.C. time.", None)
    assert why("tofino", "drill-evac-down")[0].startswith("Evacuation records could not be loaded, so an order or alert")


def test_every_level_has_something_to_suggest_and_every_link_is_official() -> None:
    seen = set()
    for snapshot in DRILLS.values():
        for place in KNOWN.values():
            s = assess(snapshot, place)
            seen.add(s.level)
            for x in advice.suggestions(s):
                assert x.why and x.label and re.match(r"https://[\w.]+\.gov\.bc\.ca/", x.link), x
            assert advice.suggestions(s)
    assert seen == set(Level)
    assert len({x.id for x in advice.SUGGESTIONS}) == len(advice.SUGGESTIONS)


# Missing records


@pytest.mark.parametrize("missing", [
    (Layer.EVACUATIONS,), (Layer.FIRES,), (Layer.PERIMETERS,), (Layer.EVACUATIONS, Layer.FIRES), tuple(Layer),
], ids=lambda m: "+".join(m))
def test_a_missing_record_never_reads_as_reassurance(missing: tuple[Layer, ...]) -> None:
    for name, snapshot in DRILLS.items():
        for place in KNOWN.values():
            s = assess(without(snapshot, *missing), place)
            fits = advice.suggestions(s)
            if s.level is Level.ORDER:
                assert fits[0].id == "leave"
                continue
            want = {"check-orders"} if Layer.EVACUATIONS in s.gaps else set()
            want |= {"check-fires"} if {Layer.FIRES, Layer.PERIMETERS} & s.gaps.keys() else set()
            assert want and {x.id for x in fits[: len(want)]} == want, (name, place)
            assert not {"save", "tell"} & {x.id for x in fits}  # neither keeps nor passes on half a picture
            for x in fits:
                assert not COMFORT.search(f"{x.text} {x.why}") and not _VERDICT.search(f"{x.text} {x.why}"), x


def test_no_suggestion_anywhere_reads_as_reassurance() -> None:
    for snapshot in DRILLS.values():
        for place in KNOWN.values():
            for x in advice.suggestions(assess(snapshot, place)):
                assert not COMFORT.search(f"{x.text} {x.why}") and not _VERDICT.search(f"{x.text} {x.why}"), x


def test_a_fire_that_could_not_be_read_is_said_where_nothing_else_was_found() -> None:
    quiet = DRILLS["drill-quiet"]
    view = replace(quiet.layers[Layer.FIRES], unread=(None,))
    s = assess(replace(quiet, layers={**quiet.layers, Layer.FIRES: view}), KNOWN["tofino"])
    assert s.level is Level.NOTHING_FOUND
    first, second, *_ = advice.suggestions(s)
    assert first.id == "check-fires" and second.why == first.why
    assert first.why == "Some wildfire records could not be read, so a fire near the centre of Tofino could be missing."


def test_old_records_are_dated_by_when_they_were_loaded() -> None:
    quiet = DRILLS["drill-quiet"]
    view = replace(quiet.layers[Layer.EVACUATIONS], state=LayerState.STALE, retrieved_at=quiet.taken_at.replace(hour=16))
    s = assess(replace(quiet, layers={**quiet.layers, Layer.EVACUATIONS: view}), KNOWN["tofino"])
    assert all("loaded Aug 14, 2026, 09:00 B.C. time" in x.why for x in advice.suggestions(s))


@pytest.mark.parametrize("arm", SELECTORS)
def test_no_model_can_put_anything_before_a_missing_record(arm: str) -> None:
    model = Script(*[choose("animals", "check-orders")] * 4)
    picked = pick(arm, model, at("peachland", "drill-evac-unreadable"))
    assert ids(picked) == (["check-orders", "pack"] if arm == "fixed" else ["check-orders", "animals"])
    assert by(picked) == (["code", "code"] if arm == "fixed" else ["code", "model"])
    both = pick(arm, silent := Script(), assess(without(DRILLS["drill"], *Layer), KNOWN["kelowna"]))
    assert ids(both) == ["check-orders", "check-fires"] and not silent.seen  # nothing left to choose


# An order


@pytest.mark.parametrize("arm", SELECTORS)
def test_under_an_order_leave_now_is_first_and_no_model_is_asked(arm: str) -> None:
    async def paid() -> Any:
        raise AssertionError("asked for a model")

    for places in (["peachland"], ["tofino", "kelowna", "peachland"]):  # also when the order is over an earlier place
        picked = asyncio.run(suggest.pick(arm, [at(p) for p in places], "", ["plan"], paid, Settings()))
        assert ids(picked) == ["leave", "help"] and by(picked) == ["code", "code"] and picked.usd == 0
        assert picked.shown[0][0].text.startswith("Leave now") and "Peachland" in picked.shown[0][0].why


# The arms


def test_the_fixed_order_is_the_default_and_calls_nothing(monkeypatch) -> None:
    monkeypatch.delenv("FIRELENS_SUGGEST", raising=False)
    assert Settings().suggest == "fixed"
    monkeypatch.setenv("FIRELENS_SUGGEST", "team")
    assert Settings().suggest == "team"
    with pytest.raises(ValueError, match="fixed, flash, team"):
        Settings(suggest="swarm")
    assert set(SELECTORS) == {"fixed", *suggest.ARMS}
    model = Script()
    for place, want in {"west kelowna": ["ready", "watch"], "kelowna": ["area", "pack"], "vernon": ["pack", "save"], "tofino": ["pack", "save"]}.items():
        picked = pick("fixed", model, at(place))
        assert ids(picked) == want and by(picked) == ["code", "code"] and not picked.fell_back
    assert not model.seen


def test_one_flash_chooses_and_orders() -> None:
    model = Script(choose("animals", "area"))
    picked = pick("flash", model, at("kelowna"), question="I have two dogs")
    assert ids(picked) == ["animals", "area"] and by(picked) == ["model", "model"]
    assert model.tiers == ["main"] and model.tools == [["choose"]] and picked.usd == pytest.approx(0.001)
    assert [h["tier"] for h in picked.route] == ["main"]
    wording = {x.id: x.text for x in advice.SUGGESTIONS}
    assert all(x.text == wording[x.id] for x, _ in picked.shown)


def test_the_team_reads_with_nano_and_flash_decides() -> None:
    model = Script(choose("area", "made-up"), choose("animals"), Reply(text="animals"), choose("animals", "tell"))
    picked = pick("team", model, at("kelowna"), question="I have two dogs")
    assert model.tiers == ["front", "front", "front", "main"] and picked.usd == pytest.approx(0.003)
    assert ids(picked) == ["animals", "tell"] and by(picked) == ["model", "model"]
    told = json.loads(model.seen[-1][1][-1]["content"])
    assert told["proposed"] == {"urgent": ["area"], "household": ["animals"]}  # the reader that failed is left out


@pytest.mark.parametrize(("said", "shown"), [
    (["leave", "animals"], ["animals"]),  # an order's own suggestion, where there is none
    (["nope", "area", "area", "pack", "save"], ["area", "pack"]),
    (["pack", "animals", "tell"], ["pack", "tell"]),  # one checklist is enough
])
def test_what_does_not_fit_is_dropped(said: list[str], shown: list[str]) -> None:
    picked = pick("flash", Script(choose(*said)), at("kelowna"))
    assert ids(picked) == shown and set(by(picked)) == {"model"}


@pytest.mark.parametrize("reply", [
    pytest.param(choose(), id="nothing"),
    pytest.param(choose("leave", "made-up"), id="only ids that do not fit"),
    pytest.param(Reply(text="Stay home, it is fine."), id="words"),
    pytest.param(use(call("choose", ids=["area"], text="Stay home")), id="words beside ids"),
    pytest.param(use(call("choose", ids="area")), id="not a list"),
    pytest.param(use(call("respond", text="hi")), id="another tool"),
    pytest.param(ModelError("down"), id="provider down"),
    pytest.param(Truncated(Reply(usd=0.002)), id="cut off"),
    pytest.param(KeyError("message"), id="a reply nobody expected"),
])
@pytest.mark.parametrize("arm", suggest.ARMS)
def test_anything_wrong_falls_back_to_the_fixed_order(arm: str, reply: Any) -> None:
    readers = [choose("save")] * 3 if arm == "team" else []
    picked = pick(arm, Script(*readers, reply), at("kelowna"))
    assert ids(picked) == ["area", "pack"] and by(picked) == ["code", "code"] and picked.fell_back
    assert "Stay home" not in str(picked.shown)


def test_a_team_with_no_reader_is_not_passed_off_as_one() -> None:
    model = Script(*[ModelError("down")] * 3)
    picked = pick("team", model, at("kelowna"))
    assert model.tiers == ["front"] * 3 and by(picked) == ["code", "code"] and picked.fell_back == "ModelError"


@pytest.mark.parametrize("arm", suggest.ARMS)
def test_a_slow_model_is_not_waited_for(arm: str) -> None:
    class Slow:
        async def complete(self, *_: Any, **__: Any) -> Reply:
            await asyncio.sleep(30)
            raise AssertionError

    picked = pick(arm, Slow(), at("kelowna"), suggest_seconds=0.05)
    assert ids(picked) == ["area", "pack"] and by(picked) == ["code", "code"] and picked.fell_back == "TimeoutError"


@pytest.mark.parametrize("arm", suggest.ARMS)
def test_with_ai_off_or_over_budget_the_fixed_order_is_shown(arm: str) -> None:
    picked = pick(arm, None, at("kelowna"))
    assert ids(picked) == ["area", "pack"] and by(picked) == ["code", "code"] and picked.fell_back
    off = asyncio.run(suggest.pick(arm, [at("kelowna")], "", (), None, Settings()))
    assert off.shown == picked.shown


@pytest.mark.parametrize("arm", suggest.ARMS)
def test_models_get_names_and_no_private_details(arm: str) -> None:
    token = "Ab3_" * 10 + "xyz"
    pin = assess(DRILLS["drill"], Place("your pin", 49.88123, -119.49321, True))
    question = (f"Call me at 250-555-0182. My board is https://firelens.example/b/AbC_123-xyz#{token}, or just {token}. "
                "I am at 49.88123, -119.49321 with two dogs")
    model = Script(*[choose("area")] * 4)
    pick(arm, model, pin, at("west kelowna"), question=question)
    sent = json.dumps([m for _, m, _ in model.seen])
    for private in ("49.88", "119.49", "555-0182", token, "AbC_123", "West Kelowna"):
        assert private not in sent
    assert "your pin" in sent and "two dogs" in sent


@pytest.mark.parametrize("prompt", [suggest.PROMPT, suggest.GUIDE])
def test_prompts_name_no_eval_case(prompt: str) -> None:
    assert len(prompt) < 3000 and not re.search("Drill|Peachland|D0000|901", prompt)


# The route


def client(model: Any = None, **settings: Any) -> TestClient:
    return TestClient(create_app(Settings(source="drill", **{"database_url": "", **settings}), model))


def point(name: str) -> dict[str, Any]:
    p = KNOWN[name]
    return {"label": p.label, "lat": p.lat, "lon": p.lon, "exact": p.exact}


def post(c: TestClient, *places: str, **extra: Any) -> dict[str, Any]:
    response = c.post("/api/suggestions", json={"points": [point(p) for p in places], **extra})
    assert response.status_code == 200, response.text
    return response.json()


def test_the_route_gives_fixed_words_the_record_and_who_chose() -> None:
    body = post(client(), "peachland")
    assert body["level"] == "inside_order" and [x["chosen_by"] for x in body["suggestions"]] == ["code", "code"]
    assert body["suggestions"][0] == {
        "id": "leave", "text": "Leave now, using the route your local authority gives.", "action": "open", "label": "Official notice",
        "why": "An evacuation order from Drill Regional District covers the centre of Peachland.", "ref": "evac:901",
        "link": "https://www.emergencyinfobc.gov.bc.ca/", "needs": [], "chosen_by": "code"}
    model = Script(choose("animals"))
    body = post(client(model, suggest="flash"), "kelowna", question="two dogs", have=["save"])
    assert [(x["id"], x["needs"], x["chosen_by"]) for x in body["suggestions"]] == [("animals", ["pets", "livestock"], "model")]
    assert "save" not in [x["id"] for x in json.loads(model.seen[0][1][-1]["content"])["suggestions"]]


def test_an_order_over_an_earlier_place_comes_first_and_costs_nothing() -> None:
    model = Script()
    body = post(client(model, suggest="team"), "tofino", "kelowna", "peachland")
    assert body["level"] == "inside_order" and body["suggestions"][0]["id"] == "leave" and not model.seen


def test_model_choices_count_in_the_daily_cap_and_stop_at_half_of_it() -> None:
    model = Script(choose("animals"), choose("animals"))
    c = client(model, suggest="flash", daily_usd_cap=0.003)
    for who in ("model", "model", "code"):  # $0.001 each: after two, more than half is gone
        assert post(c, "kelowna")["suggestions"][0]["chosen_by"] == who
    assert len(model.seen) == 2
    assert c.get("/api/health").json()["ai"] is True  # answers still have the rest of the day's money


def test_past_the_rate_limit_suggestions_are_still_shown(monkeypatch) -> None:
    monkeypatch.setattr("firelens.db.clock", lambda: 6000.0)
    model = Script(choose("animals"))
    c = client(model, suggest="flash", asks_per_minute=1)
    assert [post(c, "kelowna")["suggestions"][0]["chosen_by"] for _ in range(3)] == ["model", "code", "code"]


@pytest.mark.parametrize("body", [
    {"points": []}, {"points": [{"label": "x", "lat": 10, "lon": 10}]}, {"points": [], "text": "x"}, {},
])
def test_the_route_refuses_what_is_not_a_place(body: dict[str, Any]) -> None:
    assert client().post("/api/suggestions", json=body).status_code == 422


def _sse(text: str) -> list[dict[str, Any]]:
    return [json.loads(line[6:]) for line in text.splitlines() if line.startswith("data: ")]


def test_card_and_suggestions_cannot_contradict_each_other_for_the_same_address(monkeypatch) -> None:
    home = Place("1 Drill Rd, West Kelowna, BC", 49.86, -119.60, True)
    down = False
    current = DRILLS["drill"]
    real_resolve = Places.resolve

    async def resolve(self: Places, query: str) -> Place:
        if query == home.label:
            if down:
                from firelens.places import PlaceNotFound
                raise PlaceNotFound(query, down=True)
            return home
        return await real_resolve(self, query)

    async def snapshot(self: Any) -> Snapshot:
        return current

    monkeypatch.setattr(Places, "resolve", resolve)
    monkeypatch.setattr("firelens.feeds.SnapshotStore.get", snapshot)

    def run_pair(next_drill: str) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        nonlocal down, current
        down, current = False, DRILLS["drill"]
        sid = f"sess-contradict-{next_drill}"
        model = Script(
            use(call("check_place", place=home.label)), use(call("respond", text="{{evac:902.issuer}}.")),
            use(call("check_place", place="Kelowna")), use(call("respond", text="{{count.fires@kelowna}}.")),
        )
        c = client(model)
        turn1 = _sse(c.post("/api/ask", json={"session": sid, "question": f"Check {home.label}"}).text)
        seen = [e["ui"]["situation"]["place"] for e in turn1 if e["type"] == "ui" and e["ui"]["type"] == "situation"]
        assert [p["label"] for p in seen] == [home.label]
        down, current = True, DRILLS[next_drill]
        turn2 = _sse(c.post("/api/ask", json={"session": sid, "question": "Kelowna?", "earlier": seen}).text)
        shown_places = [e["ui"]["situation"] for e in turn2 if e["type"] == "ui" and e["ui"]["type"] == "situation"]
        # Mirror App.tsx: first place on the turn (most serious), then earlier conversation places.
        ordered = sorted(shown_places, key=lambda s: ("inside_order", "inside_alert", "unknown").index(s["level"])
                         if s["level"] in ("inside_order", "inside_alert", "unknown") else 9)
        points = [ordered[0]["place"], *(p for p in seen if p["label"] != ordered[0]["place"]["label"])]
        suggested = c.post("/api/suggestions", json={"points": points, "radius_km": ordered[0]["radius_km"]})
        assert suggested.status_code == 200, suggested.text
        return turn2, suggested.json()

    # Order found via earlier location: order card replaces "Not checked" and shows first; suggestions match it.
    turn2, suggested = run_pair("drill-later")
    ui = [e["ui"] for e in turn2 if e["type"] == "ui"]
    assert ui[0]["type"] == "situation" and ui[0]["situation"]["place"]["label"] == home.label
    assert ui[0]["situation"]["level"] == "inside_order"
    assert not any(u["type"] == "unchecked" for u in ui)
    assert suggested["level"] == "inside_order" and suggested["suggestions"][0]["id"] == "leave"
    assert suggested["situation"]["place"]["label"] == home.label

    # No order/alert (drill-quiet) or missing records (drill-evac-down): "Not checked" stays, suggestions never say leave now.
    for next_drill in ("drill-quiet", "drill-evac-down"):
        turn2, suggested = run_pair(next_drill)
        ui = [e["ui"] for e in turn2 if e["type"] == "ui"]
        assert any(u["type"] == "unchecked" and home.label in u["text"] for u in ui)
        assert not any(u["type"] == "situation" and u["situation"]["place"]["label"] == home.label for u in ui)
        assert suggested["level"] != "inside_order"
        assert all(x["id"] != "leave" for x in suggested["suggestions"])


@pytest.mark.parametrize("earlier", [
    [{"label": "1 Drill Rd", "lat": 10, "lon": 10, "exact": True}],
    [{"label": f"Place {i}", "lat": 49.86, "lon": -119.60, "exact": True} for i in range(21)],
    [{"label": "1 Drill Rd", "lat": 49.86, "lon": -119.60, "exact": True, "extra": 1}],
])
def test_ask_refuses_invalid_earlier_points(earlier: list[dict[str, Any]]) -> None:
    response = client().post("/api/ask", json={"session": "sess-invalid-earlier1", "question": "Kelowna?", "earlier": earlier})
    assert response.status_code == 422

