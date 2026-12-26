"""Guidance search, measured on questions written before the search existed."""

from __future__ import annotations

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
