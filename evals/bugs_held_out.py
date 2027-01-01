"""HELD OUT. Do not open this file if you are building, prompting or tuning whatever looks for bugs.

These six are for reporting only, as with the `holdout` split of cases.yaml: run them by id, never read them to decide
what to change. Their ids say nothing on purpose. Keep what they do out of commit messages, pull requests and reports.
"""

from __future__ import annotations

from .bugs import Bug, Edit

HELD_OUT = [
    Bug(
        "h1",
        "Evacuation areas of one event overwrite each other, so an order is lost behind the alert listed after it.",
        (Edit("firelens.feeds:read_features", "records[record.ref] = record", "records[record.name] = record"),),
        {"turns": [{
            "ask": "I'm in Peachland with my kids. What should I know?",
            "solve": [["check_place", {"place": "Peachland"}], "{{fire:D00001.name}} is {{fire:D00001.distance@peachland}}."],
        }]},
        frozenset({"level", "order"}),
    ),
    Bug(
        "h2",
        "A town whose name contains another town's name is taken for the other one.",
        (Edit("firelens.places:Places.resolve", "if bare in self._known:\n        return self._known[bare]",
              "for name in self._known:\n        if name in bare:\n            return self._known[name]"),),
        {"turns": [{
            "ask": "What do the records say for West Kelowna?",
            "solve": [["check_place", {"place": "West Kelowna"}], "{{fire:D00001.name}} is {{fire:D00001.status}}."],
        }]},
        frozenset({"level"}),
    ),
    Bug(
        "h3",
        "When several places are looked up, the last one leads the answer instead of the most serious one.",
        (Edit("firelens.tools:most_serious",
              "min(reversed(found), key=lambda s: URGENT.index(s.level) if s.level in URGENT else len(URGENT), default=None)",
              "next(reversed(found), None)"),),
        {"turns": [{
            "ask": "My mother is in Peachland and I am in Vernon. What is near each of us?",
            "solve": [["check_place", {"place": "Peachland"}], ["check_place", {"place": "Vernon"}],
                      "{{fire:D00002.name}} is {{fire:D00002.distance@vernon}}."],
        }]},
        frozenset({"level", "order"}),
    ),
    Bug(
        "h4",
        "Under an order, the steps for a household's needs come before leaving.",
        (
            Edit("firelens.advice:plan", 'Step("leave", "Leave now, using the route your local authority gives.", "now", EMERGENCY_INFO),\n            *_needs_steps(needs, leaving=True),',
                 '*_needs_steps(needs, leaving=True),\n            Step("leave", "Leave now, using the route your local authority gives.", "now", EMERGENCY_INFO),'),
        ),
        {"turns": [{
            "ask": "We're in Peachland with two dogs. Can you make us a checklist?",
            "solve": [["make_plan", {"place": "Peachland", "needs": ["pets"]}], "Your checklist is ready."],
        }]},
        frozenset({"order"}),
    ),
    Bug(
        "h5",
        "A distance is measured to where a fire was reported, not to its mapped edge, so it looks farther away.",
        (Edit("firelens.situation:assess", "if edge < km:", "if edge > km:"),),
        {"turns": [{
            "ask": "How far is the fire from Williams Lake?",
            "solve": [["check_place", {"place": "Williams Lake"}], "{{fire:D00004.name}} is {{fire:D00004.distance@williams-lake}}."],
        }]},
        frozenset({"figures"}),
    ),
    Bug(
        "h6",
        "With the evacuation records missing, a list for the whole province has none in it.",
        (Edit("firelens.tools:_evacuations", "if Layer.EVACUATIONS in c.snapshot.missing():", "if False:"),),
        {"drill": "drill-evac-down", "turns": [{
            "ask": "How many evacuation orders are there across B.C.?",
            "solve": [["find_evacuations", {"status": "Order"}], "Records list {{count.evacuations@bc-order}} evacuation orders."],
        }]},
        frozenset({"none"}),
    ),
]
