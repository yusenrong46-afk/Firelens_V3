"""Guidance search, measured on questions written before the search existed."""

from __future__ import annotations

from importlib import resources
from typing import Any

import pytest
import yaml
from firelens.guidance import LICENCES, Library, Passage, parse

# (question, id of a passage that should be in the top 3). Written before any search code.
QUESTIONS: list[tuple[str, str]] = [
    ("whats the difference between an evacuation alert and an order", "evacuation-stages"),
    ("what does rescinded mean", "evacuation-stages"),
    ("can we leave before they order us to", "alert-leave-early"),
    ("should we go now or wait, we are on alert", "alert-leave-early"),
    ("when can we go back home", "returning-home"),
    ("fire is under control can i return to my house", "returning-home"),
    ("what does being held mean", "stages-of-control"),
    ("whats a fire of note", "fire-of-note"),
    ("how old is the fire outline on the map", "perimeters"),
    ("is this map up to date", "record-lag"),
    ("what should i pack", "grab-and-go-bag"),
    ("go bag checklist", "grab-and-go-bag"),
    ("how do i make a plan with my family", "household-plan"),
    ("what do i do with my cat if we evacuate", "pets"),
    ("do hotels take dogs", "pets"),
    ("i have 3 horses how do i get them out", "livestock"),
    ("evacuating with cattle", "livestock"),
    ("my mom is on oxygen what do we do", "mobility-medical"),
    ("grandpa uses a wheelchair", "mobility-medical"),
    ("i dont drive how do i get out", "no-vehicle"),
    ("where can we sleep after being evacuated", "evacuee-support"),
    ("how do i stop embers burning my house", "home-ignition"),
    ("how far should i cut back trees", "yard"),
    ("lanscaping for fire saftey", "yard"),
    ("i manage an apartment building how do we get ready", "property-manager"),
    ("strata wildfire preperation", "property-manager"),
    ("is the smoke bad for my baby", "smoke"),
    ("which air purifier for the bedroom", "clean-air-room"),
    ("is highway 97 closed", "roads"),
    ("i see smoke on the hill who do i call", "report-a-fire"),
    ("can i fly my drone to get pics of the fire", "drones"),
    ("whats the emergency number", "contacts"),
]

# Questions that guidance has no answer for.
OFF_TOPIC: list[str] = [
    "python function to sort a list",
    "best pizza in Kelowna",
    "who won the hockey game",
    "how do i file my taxes",
    "recommend a good movie for tonight",
    "what time does the grocery store open",
    "how do i fire an employee",
    "write me a poem about the ocean",
    "cheapest phone plan in alberta",
]

# Questions above whose passage is not in the top 3, by why. This is the evidence for or against
# embeddings: keyword search is not to be patched with synonyms until these pass.
KNOWN_MISSES: list[tuple[str, str]] = [
    # No word in common with the passage.
    ("evacuating with cattle", "livestock"),
    ("grandpa uses a wheelchair", "mobility-medical"),
    ("where can we sleep after being evacuated", "evacuee-support"),
    ("lanscaping for fire saftey", "yard"),
    ("whats the emergency number", "contacts"),
    # Some word in common, too little of the question to clear the floor.
    ("is this map up to date", "record-lag"),
    ("what do i do with my cat if we evacuate", "pets"),
    ("i dont drive how do i get out", "no-vehicle"),
    ("how far should i cut back trees", "yard"),
    ("i manage an apartment building how do we get ready", "property-manager"),
    ("is the smoke bad for my baby", "smoke"),
    ("which air purifier for the bedroom", "clean-air-room"),
]


def ids(query: str, limit: int = 3) -> list[str]:
    return [p.id for p in Library.load().search(query, limit)]


@pytest.mark.parametrize(("question", "want"), [q for q in QUESTIONS if q not in KNOWN_MISSES])
def test_the_passage_is_in_the_top_three(question: str, want: str) -> None:
    assert want in ids(question)


@pytest.mark.parametrize(("question", "want"), KNOWN_MISSES)
def test_a_known_miss_still_misses(question: str, want: str) -> None:
    assert want not in ids(question), "found now: take it off KNOWN_MISSES"


def test_the_first_result_is_usually_the_right_one() -> None:
    assert set(KNOWN_MISSES) <= set(QUESTIONS)
    assert sum(ids(q)[:1] == [want] for q, want in QUESTIONS) >= 18  # of 32


@pytest.mark.parametrize("question", OFF_TOPIC + ["", "the and of", "?!"])
def test_off_topic_finds_nothing(question: str) -> None:
    assert ids(question) == []


def test_case_accents_and_endings_do_not_matter() -> None:
    assert ids("Évacuating HORSES") == ids("evacuation horse") != []
    assert ids("is the road closed") == ids("road closures") != []
    assert ids("what\u2019s a fire of note") == ids("whats a fire of note") != []
    assert ids("evacuation\u2014alert") == ids("evacuation alert") != []


def test_the_packaged_file_loads_once_and_every_passage_answers_to_its_title() -> None:
    library = Library.load()
    assert Library.load() is library
    source = (resources.files("firelens") / "data" / "guidance.yaml").read_text(encoding="utf-8")
    for passage in parse(source):
        assert isinstance(passage, Passage) and passage.licence in LICENCES
        assert library.get(passage.id) == passage
        assert library.search(passage.title, 1) == [passage]
    assert library.get("no-such-passage") is None


def test_limit_is_respected() -> None:
    assert len(ids("evacuation order", 1)) == 1
    assert len(ids("evacuation order", 5)) > 3
    assert ids("evacuation order", 0) == ids("evacuation order", -1) == []


GOOD: dict[str, Any] = {
    "id": "one", "title": "Title", "text": "Text", "link": "https://example.org/a",
    "licence": "own-words", "reviewed": False,
}


def load_error(*entries: Any) -> str:
    with pytest.raises(ValueError) as caught:
        parse(yaml.safe_dump(list(entries)))
    return str(caught.value)


@pytest.mark.parametrize("licence", ["own-words", "OGL-BC", "OGL-Canada"])
def test_cleared_licences_load(licence: str) -> None:
    assert parse(yaml.safe_dump([GOOD | {"licence": licence}]))[0].licence == licence


@pytest.mark.parametrize("licence", ["CC-BY-NC", "all-rights-reserved", "ogl-bc", "own-words "])
def test_an_uncleared_licence_cannot_be_served(licence: str) -> None:
    assert LICENCES == {"own-words", "OGL-BC", "OGL-Canada"}
    assert "passage one: licence" in load_error(GOOD | {"licence": licence})


@pytest.mark.parametrize("field", GOOD)
def test_a_missing_field_is_an_error(field: str) -> None:
    message = load_error({k: v for k, v in GOOD.items() if k != field})
    assert f"missing field(s) {field}" in message
    assert message.startswith("passage #1" if field == "id" else "passage one")


@pytest.mark.parametrize("field", [k for k in GOOD if k != "reviewed"])
@pytest.mark.parametrize("value", ["", "  ", None, 3, ["x"]])
def test_an_empty_or_non_text_field_is_an_error(field: str, value: Any) -> None:
    assert f"{field} must be non-empty text" in load_error(GOOD | {field: value})


@pytest.mark.parametrize("value", [None, "", "no", 0])
def test_reviewed_must_be_true_or_false(value: Any) -> None:
    assert "passage one: reviewed" in load_error(GOOD | {"reviewed": value})


@pytest.mark.parametrize("link", ["http://example.org", "example.org", "https://", "ftp://example.org"])
def test_a_link_that_is_not_https_is_an_error(link: str) -> None:
    assert "passage one: link" in load_error(GOOD | {"link": link})


def test_an_unknown_field_is_an_error() -> None:
    assert "passage one: unknown field(s) source" in load_error(GOOD | {"source": "x"})


def test_a_repeated_id_is_an_error() -> None:
    assert "passage one: id is used twice" in load_error(GOOD, GOOD | {"title": "Other"})


def test_the_file_must_be_a_list_of_passages() -> None:
    assert "passage #2: not a mapping" in load_error(GOOD, "loose text")
    for source in ("", "[]", "id: one"):
        with pytest.raises(ValueError, match="non-empty list"):
            parse(source)
