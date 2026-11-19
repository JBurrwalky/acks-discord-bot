"""Surprise rolls (RR pp. 282-284).

Each creature that must roll surprise rolls 1d6 + modifiers: 2 or less is **surprised** (vulnerable, can't act in
the first round), 3+ is **attentive**. Whether the adventurers roll at all, and at what modifier, comes from the
Surprise Matrix: foreknowledge and line of sight = not surprised; foreknowledge only = +1; line of sight only = +0;
neither = -1. Each creature adds its own bonuses; with group surprise the side rolls once with the average bonus
(explorers roll separately, as the party can still evade if the explorer isn't surprised).
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field

from .animal import Animal
from .character import Bonus, Character
from .dice import d

SURPRISED_AT = 2   # adjusted roll of 2 or less

SITUATIONS = {   # adventurers' side of the Surprise Matrix
    "fore_los": ("Knew they were coming and can see them", None),
    "fore": ("Knew they were coming (foreknowledge)", 1),
    "los": ("Can see them, but didn't know", 0),
    "none": ("Didn't know and can't see them", -1),
}
PLACES = {"underground": "Dungeon or underground", "wilderness": "Wilderness", "other": "Town, ship, or elsewhere"}

_HELMET = re.compile(r"(heavy.*helm|helm.*heavy|great ?helm|close ?helm|enclosing)", re.I)

ALWAYS_POWERS = {"alertness": "Alertness"}   # class powers giving +1 to avoid surprise everywhere
PLACE_POWERS = {"attunement to nature": ("wilderness", "Attunement to Nature"),
                "sensitivity to rock and stone": ("underground", "Sensitivity to Rock and Stone")}
REFLEX_LABELS = {"ruinguard": "Preternatural Quickening", "bao_lifeshaper": "Urgent Care"}


def _norm(s: str) -> str:
    return " ".join(s.lower().replace("-", " ").split())


def heavy_helmet(x: Character | Animal) -> dict | None:
    return next((it for it in x.items() if _HELMET.search(it["name"]) or _HELMET.search(it.get("notes") or "")), None)


def character_bonus(ch: Character, place: str = "other", *, helmets: bool = True, blind: bool = False) -> Bonus:
    """A character's own surprise modifiers: class powers, proficiencies, gear, and /modifier entries."""
    from .embeds import powers_split   # embeds imports this module's neighbours; import late
    b = Bonus()
    names = {_norm(p["name"].split(": ", 1)[-1]) for p in powers_split(ch)[0]} if not ch.zero_level else set()
    for key, label in ALWAYS_POWERS.items():
        if key in names:
            b.add(label, 1)
    if ch.cls.animal_reflexes:   # the +1 power goes by different names per class
        b.add(REFLEX_LABELS.get(ch.cls.key, "Animal Reflexes"), 1)
    for key, (where, label) in PLACE_POWERS.items():
        if key in names and place == where:
            b.add(label, 1)
    if ch.has_prof("alertness") and "alertness" not in names:   # the proficiency and the power don't stack
        b.add("Alertness", 1)
    if ch.has_prof("combat reflexes"):
        b.add("Combat Reflexes", 1)
    if helmets and heavy_helmet(ch):
        b.add("heavy helmet", -1)
    if blind and not ch.has_prof("blind fighting"):
        b.add("can't see", -2)
    for label, v in ch.modifier_total("surprise").parts:
        b.add(label, v)
    return b


def animal_bonus(a: Animal, *, blind: bool = False) -> Bonus:
    b = Bonus()
    if blind:
        b.add("can't see", -2)
    return b


@dataclass
class Roll:
    who: Character | Animal
    bonus: Bonus                      # own modifiers (what's shown on the line)
    die: int = 0
    applied: int = 0                  # modifier actually added (own + side; or the group average)
    total: int = 0
    group: bool = False               # used the shared group roll

    @property
    def surprised(self) -> bool:
        return self.total <= SURPRISED_AT

    @property
    def is_explorer(self) -> bool:
        return isinstance(self.who, Character) and self.who.cls.key == "explorer"


@dataclass
class Result:
    situation: str
    place: str
    side: Bonus                       # modifiers for everyone: matrix, enemy stealth, formation, Judge's
    rolls: list[Roll] = field(default_factory=list)
    group: bool = False
    group_die: int | None = None
    group_average: float | None = None

    @property
    def no_roll(self) -> bool:
        return SITUATIONS[self.situation][1] is None

    @property
    def surprised(self) -> list[Roll]:
        return [r for r in self.rolls if r.surprised]

    @property
    def attentive(self) -> list[Roll]:
        return [r for r in self.rolls if not r.surprised]

    def explorer_can_evade(self) -> bool:
        """In the wilderness, an explorer's party can evade even when surprised, if the explorer isn't (RR p. 284)."""
        return self.place == "wilderness" and bool(self.surprised) and             any(r.is_explorer and not r.surprised for r in self.rolls)


def round_half_up(x: float) -> int:
    return math.floor(x + 0.5)


def roll_party(characters: list[Character], animals: list[Animal], situation: str = "los", place: str = "other",
               *, group: bool = False, modifier: int = 0, enemy_stealth: bool = False, wide: bool = False,
               blind: bool = False, helmets: bool = True, die=None) -> Result:
    """Roll surprise for the adventurers' side. `die` (for tests) replaces the d6."""
    roll_d6 = die or (lambda: d(6))
    side = Bonus()
    matrix = SITUATIONS[situation][1]
    if matrix:
        side.add("foreknowledge" if matrix > 0 else "no foreknowledge or line of sight", matrix)
    if enemy_stealth:
        side.add("stealthy enemies", -2)
    if wide and place == "wilderness":
        side.add("wide formation", -1)
    side.add("Judge's modifier", modifier)
    res = Result(situation, place, side, group=group)
    if matrix is None:
        return res
    res.rolls = [Roll(c, character_bonus(c, place, helmets=helmets, blind=blind)) for c in characters] + \
                [Roll(a, animal_bonus(a, blind=blind)) for a in animals]
    shared = [r for r in res.rolls if not r.is_explorer] if group else []
    if shared:
        res.group_average = sum(r.bonus.total for r in shared) / len(shared)
        res.group_die = roll_d6()
        for r in shared:
            r.group, r.die = True, res.group_die
            r.applied = round_half_up(res.group_average) + side.total
    for r in res.rolls:
        if not r.group:
            r.die = roll_d6()
            r.applied = r.bonus.total + side.total
        r.total = r.die + r.applied
    return res
