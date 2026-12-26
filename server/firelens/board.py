"""A board: the places someone is responsible for, and what they are doing about each.

A board never stores a wildfire status. Status is worked out from official records on every view.
All change goes through `apply`, whether it came from a click or from a model, so there is one
set of rules and a model can do nothing a person could not.
"""

from __future__ import annotations

import secrets
from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from .domain import Place

MAX_SITES, MAX_PEOPLE, MAX_TASKS, MAX_BLOCKS = 50, 50, 200, 20

Name = Annotated[str, Field(min_length=1, max_length=80)]
Text = Annotated[str, Field(min_length=1, max_length=300)]
Ref = Annotated[str, Field(min_length=1, max_length=80, description="An id, or the exact name, of something on this board.")]
BlockType = Literal["summary", "sites", "map", "tasks", "contacts", "message", "checklist", "note"]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Spot(Strict):
    label: str = Field(min_length=1, max_length=120)
    lat: float = Field(ge=47, le=61)
    lon: float = Field(ge=-140, le=-113)
    exact: bool = True

    def place(self) -> Place:
        return Place(self.label, self.lat, self.lon, self.exact)


class Person(Strict):
    id: str
    name: Name
    role: str = Field("", max_length=80)
    phone: str = Field("", max_length=40)


class Site(Strict):
    id: str
    name: Name
    spot: Spot
    detail: str = Field("", max_length=120)  # "24 homes"
    person: str | None = None


class Task(Strict):
    id: str
    text: Text
    site: str | None = None
    person: str | None = None
    done_at: datetime | None = None
    done_by: str | None = None


class Block(Strict):
    id: str
    type: BlockType
    text: Annotated[str, Field(max_length=1000)] = ""  # notes only


class Board(Strict):
    title: Name
    people: list[Person] = []
    sites: list[Site] = []
    tasks: list[Task] = []
    blocks: list[Block] = []


# Operations. Docstrings and descriptions are what the building model reads.


class SetTitle(Strict):
    """Name the board."""
    op: Literal["set_title"] = "set_title"
    title: Name


class AddPerson(Strict):
    """Add someone who is responsible for something."""
    op: Literal["add_person"] = "add_person"
    name: Name
    role: str = Field("", max_length=80)
    phone: str = Field("", max_length=40, description="Only if the user gave it.")


class UpdatePerson(Strict):
    """Change a person. Send only what changes."""
    op: Literal["update_person"] = "update_person"
    person: Ref
    name: Name | None = None
    role: str | None = Field(None, max_length=80)
    phone: str | None = Field(None, max_length=40)


class RemovePerson(Strict):
    """Remove a person. Their sites and tasks stay, with nobody assigned."""
    op: Literal["remove_person"] = "remove_person"
    person: Ref


class AddSite(Strict):
    """Add a place to watch. Give the address or community exactly as the user wrote it."""
    op: Literal["add_site"] = "add_site"
    name: Name
    address: str = Field("", max_length=120, description="Address or community in B.C., in the user's words.")
    detail: str = Field("", max_length=120, description="A short fact the user gave, such as '24 homes'.")
    person: Ref | None = None
    spot: Spot | None = Field(None, description="Leave out. FireLens looks the address up.")


class UpdateSite(Strict):
    """Change a site. Send only what changes."""
    op: Literal["update_site"] = "update_site"
    site: Ref
    name: Name | None = None
    address: str | None = Field(None, max_length=120, description="Only when it moves.")
    detail: str | None = Field(None, max_length=120)
    person: Ref | None = Field(None, description="Who looks after it. An empty string means nobody.", min_length=0)
    spot: Spot | None = Field(None, description="Leave out. FireLens looks the address up.")


class RemoveSite(Strict):
    """Remove a site and its tasks."""
    op: Literal["remove_site"] = "remove_site"
    site: Ref


class AddTask(Strict):
    """Add something to do. Start with a verb. Never state a fire or evacuation status."""
    op: Literal["add_task"] = "add_task"
    text: Text
    site: Ref | None = None
    person: Ref | None = None


class UpdateTask(Strict):
    """Change a task, or mark it done or not done. Send only what changes."""
    op: Literal["update_task"] = "update_task"
    task: str
    text: Text | None = None
    person: Ref | None = Field(None, description="An empty string means nobody.", min_length=0)
    done: bool | None = None
    done_by: Ref | None = None


class RemoveTask(Strict):
    """Remove a task."""
    op: Literal["remove_task"] = "remove_task"
    task: str


class AddBlock(Strict):
    """Add a section to the page. Only a note carries text. Never state a fire or evacuation status."""
    op: Literal["add_block"] = "add_block"
    type: BlockType
    text: str = Field("", max_length=1000)
    position: int | None = Field(None, ge=0, description="0 is the top. Leave out for the end.")


class UpdateBlock(Strict):
    """Rewrite a note."""
    op: Literal["update_block"] = "update_block"
    block: str
    text: str = Field(max_length=1000)


class MoveBlock(Strict):
    """Move a section. 0 is the top."""
    op: Literal["move_block"] = "move_block"
    block: str
    position: int = Field(ge=0)


class RemoveBlock(Strict):
    """Remove a section. Its sites, people and tasks are kept."""
    op: Literal["remove_block"] = "remove_block"
    block: str


Op = Annotated[
    SetTitle | AddPerson | UpdatePerson | RemovePerson | AddSite | UpdateSite | RemoveSite
    | AddTask | UpdateTask | RemoveTask | AddBlock | UpdateBlock | MoveBlock | RemoveBlock,
    Field(discriminator="op"),
]


class BoardError(ValueError):
    """An operation that cannot be applied, phrased so a person or a model can fix it."""


def blank(title: str) -> Board:
    kinds: tuple[BlockType, ...] = ("summary", "sites", "map", "tasks", "contacts")
    return Board(title=title, blocks=[Block(id=k, type=k) for k in kinds])


def apply(board: Board, ops: list[Op], now: datetime) -> Board:
    """Every operation, or none of them."""
    b = board.model_copy(deep=True)
    for o in ops:
        _one(b, o, now)
    # model_copy and assignment skip validation, so check the finished board once.
    return Board.model_validate(b.model_dump())


def _one(b: Board, o: Op, now: datetime) -> None:
    match o:
        case SetTitle():
            b.title = o.title
        case AddPerson():
            _room(b.people, MAX_PEOPLE, "people")
            _unique(b.people, o.name)
            b.people.append(Person(id=_id("p"), name=o.name, role=o.role, phone=o.phone))
        case UpdatePerson():
            p = _find(b.people, o.person, "person")
            if o.name is not None:
                _unique(b.people, o.name, besides=p.id)
            _set(p, name=o.name, role=o.role, phone=o.phone)
        case RemovePerson():
            p = _find(b.people, o.person, "person")
            b.people.remove(p)
            for s in b.sites:
                s.person = None if s.person == p.id else s.person
            for t in b.tasks:
                t.person = None if t.person == p.id else t.person
        case AddSite():
            _room(b.sites, MAX_SITES, "sites")
            _unique(b.sites, o.name)
            if o.spot is None:
                raise BoardError(f"“{o.name}” has no location yet.")
            b.sites.append(Site(
                id=_id("s"), name=o.name, spot=o.spot, detail=o.detail, person=_who(b, o.person)))
        case UpdateSite():
            s = _find(b.sites, o.site, "site")
            if o.name is not None:
                _unique(b.sites, o.name, besides=s.id)
            if o.address and o.spot is None:
                raise BoardError(f"The new address for “{s.name}” has no location yet.")
            _set(s, name=o.name, spot=o.spot, detail=o.detail)
            if o.person is not None:
                s.person = _who(b, o.person)
        case RemoveSite():
            s = _find(b.sites, o.site, "site")
            b.sites.remove(s)
            b.tasks = [t for t in b.tasks if t.site != s.id]
        case AddTask():
            _room(b.tasks, MAX_TASKS, "tasks")
            site = _find(b.sites, o.site, "site").id if o.site else None
            b.tasks.append(Task(id=_id("t"), text=o.text, site=site, person=_who(b, o.person)))
        case UpdateTask():
            t = _find(b.tasks, o.task, "task")
            _set(t, text=o.text)
            if o.person is not None:
                t.person = _who(b, o.person)
            if o.done is not None:
                t.done_at = now if o.done else None
                t.done_by = _who(b, o.done_by) if o.done else None
        case RemoveTask():
            b.tasks.remove(_find(b.tasks, o.task, "task"))
        case AddBlock():
            _room(b.blocks, MAX_BLOCKS, "sections")
            if o.type == "note":
                block = Block(id=_id("b"), type="note", text=o.text)
            elif any(x.type == o.type for x in b.blocks):
                raise BoardError(f"The board already has a {o.type} section.")
            else:
                block = Block(id=o.type, type=o.type)
            b.blocks.insert(len(b.blocks) if o.position is None else o.position, block)
        case UpdateBlock():
            block = _find(b.blocks, o.block, "section")
            if block.type != "note":
                raise BoardError("Only a note has text to rewrite.")
            block.text = o.text
        case MoveBlock():
            block = _find(b.blocks, o.block, "section")
            b.blocks.remove(block)
            b.blocks.insert(o.position, block)
        case RemoveBlock():
            b.blocks.remove(_find(b.blocks, o.block, "section"))


def _id(kind: str) -> str:
    return f"{kind}_{secrets.token_hex(4)}"


def _set(thing: BaseModel, **values: object) -> None:
    for key, value in values.items():
        if value is not None:
            setattr(thing, key, value)


def _room(items: list, most: int, what: str) -> None:
    if len(items) >= most:
        raise BoardError(f"A board holds at most {most} {what}.")


def _same(a: str, b: str) -> bool:
    return a.strip().casefold() == b.strip().casefold()


def _unique(items: list, name: str, besides: str = "") -> None:
    if any(_same(x.name, name) and x.id != besides for x in items):
        raise BoardError(f"“{name}” is already on this board.")


def _find(items: list, ref: str, what: str):
    for x in items:
        if x.id == ref or _same(getattr(x, "name", ""), ref) and ref:
            return x
    raise BoardError(f"There is no {what} “{ref}” on this board.")


def _who(b: Board, ref: str | None) -> str | None:
    return _find(b.people, ref, "person").id if ref else None
