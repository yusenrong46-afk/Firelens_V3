"""The approved general guidance, and keyword search over it.

Only passages under a licence in LICENCES can be loaded, so nothing uncleared can be served.
The search is BM25 with a floor: no passage is better than a weakly related one.
"""

from __future__ import annotations

import functools
import math
import re
import unicodedata
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, fields
from importlib import resources
from urllib.parse import urlsplit

import yaml

LICENCES = frozenset({"own-words", "OGL-BC", "OGL-Canada"})
K1, B, TITLE_WEIGHT = 1.2, 0.75, 3
# A passage must hold this share of the query's IDF weight. Rare words weigh most, and a word in no
# passage weighs more than any other, so one shared word cannot carry a question about something else.
FLOOR = 1 / 3
# Function words and question filler. "out" and "under" stay in: they are stages of control.
STOP = frozenset(
    "a about after am an and any are as at be been before being between but by can cant could did "
    "do does dont for from get had has have he her hers him his how i if im in into is it its ive "
    "me mean means my of on or our she should so than that the their them then there theres these "
    "they this those to us up was we were weve what whats when where which who whos why will with "
    "would you your tell".split()
)


@dataclass(frozen=True)
class Passage:
    id: str
    title: str
    text: str
    link: str
    licence: str
    reviewed: bool


FIELDS = frozenset(f.name for f in fields(Passage))


def parse(source: str) -> list[Passage]:
    """Passages from YAML, or ValueError naming the first one that must not be served."""
    raw = yaml.safe_load(source)
    if not isinstance(raw, list) or not raw:
        raise ValueError("guidance must be a non-empty list of passages")
    out: dict[str, Passage] = {}
    for number, entry in enumerate(raw, 1):
        if not isinstance(entry, dict):
            raise ValueError(f"passage #{number}: not a mapping")
        name = f"passage {entry.get('id') or f'#{number}'}"
        if unknown := sorted(map(str, set(entry) - FIELDS)):
            raise ValueError(f"{name}: unknown field(s) {', '.join(unknown)}")
        if missing := sorted(FIELDS - set(entry)):
            raise ValueError(f"{name}: missing field(s) {', '.join(missing)}")
        for key in sorted(FIELDS - {"reviewed"}):
            if not isinstance(entry[key], str) or not entry[key].strip():
                raise ValueError(f"{name}: {key} must be non-empty text")
        if not isinstance(entry["reviewed"], bool):
            raise ValueError(f"{name}: reviewed must be true or false")
        link = urlsplit(entry["link"])
        if link.scheme != "https" or not link.netloc:
            raise ValueError(f"{name}: link must be an https address")
        if entry["licence"] not in LICENCES:
            raise ValueError(f"{name}: licence {entry['licence']!r} is not cleared")
        if entry["id"] in out:
            raise ValueError(f"{name}: id is used twice")
        out[entry["id"]] = Passage(**entry)
    return list(out.values())


def _terms(text: str) -> list[str]:
    # Drop accents and apostrophes only: a dash or other mark must still separate two words.
    plain = "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))
    words = re.findall(r"[a-z0-9]+", re.sub("['\u2019]", "", plain.casefold()))
    return [_stem(w) for w in words if w not in STOP]


def _stem(word: str) -> str:
    """Just enough that "evacuating" meets "evacuation" and "horses" meets "horse"."""
    if len(word) > 4 and word.endswith("ies"):
        word = word[:-3] + "y"
    elif len(word) > 3 and word.endswith("s") and not word.endswith(("ss", "us", "is")):
        word = word[:-1]
    for suffix in ("ation", "ating", "ated", "ate", "ing", "ure", "ed", "ee"):
        if word.endswith(suffix) and len(word) - len(suffix) >= 3:
            word = word.removesuffix(suffix)
            break
    if len(word) > 3 and (word.endswith("e") or (word[-1] == word[-2] and word[-1] not in "aeiou")):
        word = word[:-1]  # "leave" meets "leaving", "plan" meets "planning"
    return word


class Library:
    def __init__(self, passages: Iterable[Passage]) -> None:
        self._passages = {p.id: p for p in passages}
        self._counts = {
            p.id: Counter(_terms(p.title) * TITLE_WEIGHT + _terms(p.text))
            for p in self._passages.values()
        }
        self._average = sum(c.total() for c in self._counts.values()) / max(len(self._counts), 1)
        self._df = Counter(term for counts in self._counts.values() for term in counts)

    @classmethod
    @functools.cache
    def load(cls) -> Library:
        path = resources.files("firelens") / "data" / "guidance.yaml"
        return cls(parse(path.read_text(encoding="utf-8")))

    def get(self, id: str) -> Passage | None:
        return self._passages.get(id)

    def search(self, query: str, limit: int = 3) -> list[Passage]:
        """Best first. Empty when no passage covers enough of what was asked."""
        n = len(self._counts)
        idf = {t: math.log(1 + (n - self._df[t] + 0.5) / (self._df[t] + 0.5)) for t in _terms(query)}
        floor = FLOOR * sum(idf.values())
        scored: list[tuple[float, str]] = []
        for key, counts in self._counts.items():
            found = [t for t in idf if t in counts]
            if not found or sum(idf[t] for t in found) < floor:
                continue
            norm = K1 * (1 - B + B * counts.total() / self._average)
            score = sum(idf[t] * counts[t] * (K1 + 1) / (counts[t] + norm) for t in found)
            scored.append((score, key))
        scored.sort(key=lambda pair: -pair[0])  # stable, so ties keep file order
        return [self._passages[key] for _, key in scored[: max(limit, 0)]]
