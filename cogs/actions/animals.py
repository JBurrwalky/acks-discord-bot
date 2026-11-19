"""Animal sheets: finding animals, who may change them, and the changes themselves."""
from __future__ import annotations

import re
from fractions import Fraction

import discord

from acks import embeds, rules, supplies, templates
from acks.animal import Animal, attack_label, make_attack, new_animal_data, parse_attacks, roll_hd, routine_text, \
    store_stone
from acks.storage import Storage

from ..common import UserError, add_supply, guild_id, is_judge, resolve_character, storage


def stone(x: float | None) -> Fraction | None:
    return None if x is None else Fraction(str(x)).limit_denominator(60)


# ---------------------------------------------------------------------------
# Finding animals and checking who may change them
# ---------------------------------------------------------------------------

def controller_id(store: Storage, a: Animal) -> int:
    """The player who controls an animal: its owner character's player, or whoever created it."""
    if a.owner_char is not None:
        ch = store.get(a.owner_char)
        if ch:
            return ch.data["owner_id"]
    return a.data["user_id"]


def can_manage(interaction: discord.Interaction, a: Animal) -> bool:
    """Its owner's player (or whoever made it) and Judges may rename, re-stat, re-own, or delete an animal."""
    return controller_id(storage(interaction), a) == interaction.user.id or is_judge(interaction)


def resolve_animal(interaction: discord.Interaction, ref: str, *, write: bool | str = True) -> Animal:
    """write=False: just looking. write="use": anyone in the server may use it (load gear, feed, HP, attacks,
    barding), since parties share pack animals. write=True: only its owner's player or a Judge."""
    store = storage(interaction)
    gid = guild_id(interaction)
    a = None
    m = re.fullmatch(r"#?(\d+)", ref.strip())
    if m:
        a = store.get_animal(int(m.group(1)))
        if a and a.data["guild_id"] != gid:
            a = None
    if a is None:
        wanted = ref.strip().casefold()
        pool = store.animals_for_guild(gid)
        hits = [x for x in pool if x.name.casefold() == wanted] or [x for x in pool if wanted in x.name.casefold()]
        if len(hits) > 1:
            raise UserError(f"More than one animal matches **{ref}**: " + ", ".join(x.name for x in hits[:10]))
        a = hits[0] if hits else None
    if a is None:
        raise UserError(f"I couldn't find an animal called **{ref}**. See `/animal list`.")
    if write is True and not can_manage(interaction, a):
        raise UserError(f"Only **{a.name}**'s owner or a Judge can change its name, stats, owner, abilities, or "
                        f"attacks, or delete it. Anyone can load it, feed it, and use it.")
    return a


def save_animal(interaction: discord.Interaction, a: Animal) -> None:
    try:
        storage(interaction).save_animal(a)
    except ValueError as e:
        raise UserError(str(e)) from None


def check_name(store: Storage, gid: int, name: str, except_id: int | None = None) -> str:
    name = " ".join(name.split())
    if not name or len(name) > 60:
        raise UserError("An animal's name must be 1 to 60 characters.")
    if re.fullmatch(r"#?\d+", name):
        raise UserError("An animal's name can't be just a number.")
    if store.animal_name_taken(gid, name, except_id):
        raise UserError(f"There's already an animal called **{name}** in this server. Animal names must be unique.")
    return name


def owner_name(store: Storage, a: Animal) -> str | None:
    ch = store.get(a.owner_char) if a.owner_char is not None else None
    return ch.name if ch else None


def find_item(a: Animal, ref: str) -> dict:
    m = re.fullmatch(r"#?(\d+)", ref.strip())
    if m and a.item(int(m.group(1))):
        return a.item(int(m.group(1)))
    hits = [i for i in a.items() if i["name"].casefold() == ref.strip().casefold()] or \
           [i for i in a.items() if ref.strip().casefold() in i["name"].casefold()]
    if len(hits) != 1:
        raise UserError(f"**{a.name}** isn't carrying {'anything called' if not hits else 'just one'} **{ref}**.")
    return hits[0]


def pick(seq: list, ref: str, what: str, a: Animal) -> int:
    """Find an attack or ability by its number (from autocomplete) or by text."""
    ref = ref.strip()
    if ref.isdigit() and 1 <= int(ref) <= len(seq):
        return int(ref) - 1
    text = (lambda x: x["name"]) if what == "attack" else (lambda x: x)
    hits = [i for i, x in enumerate(seq) if ref.casefold() in text(x).casefold()]
    if len(hits) != 1:
        raise UserError(f"**{a.name}** has {'no' if not hits else 'more than one'} {what} matching **{ref}**.")
    return hits[0]


def status(a: Animal) -> str:
    sp = a.speeds()
    return (f"-# {a.name}: AC {a.ac()} · {rules.fmt_stone(a.encumbrance())} carried "
            f"(normal {embeds.stone_number(a.data['normal_load'])} st) · {sp['exploration']}' / {sp['combat']}' "
            f"· {sp['band']}")


# ---------------------------------------------------------------------------
# Creating and editing
# ---------------------------------------------------------------------------

def train_for_war(a: Animal, p: rules.AnimalPreset | None) -> None:
    """War training (RR p. 147, MM): +2 morale; horses also gain a hoof attack; camels still don't attack on a
    charge; war dogs already are trained; donkeys (and oxen) can't be."""
    war = p.war if p else "morale"
    if war is None:
        raise UserError(f"The books don't train {p.name.lower()}s for war. If your Judge allows it, set "
                        f"`morale` yourself and add the training with `/animal ability add`.")
    if war == "trained":
        return
    a.data["morale"] = int(a.data["morale"]) + 2
    if war == "hoof":
        hoof = next((at for at in a.attacks() if at["name"] == "hoof" and not at.get("alt")), None)
        if hoof:
            hoof["count"] += 1
    a.data["kind"] = f"{a.data['kind']} (war-trained)"
    a.data["abilities"].append("Trained for war (+2 morale). War camels don't attack when their rider charges."
                               if war == "no_charge" else rules.WAR_TRAINED_NOTE)


def apply_stats(interaction: discord.Interaction, a: Animal, *, kind=None, owner=None, hd=None, ac=None,
                attacks=None, attack_throw=None, save_as=None, morale=None, speed=None, normal_load=None,
                max_load=None, size=None, food=None, water=None) -> None:
    """Set stats; `owner` is a character reference the caller must be allowed to change."""
    d = a.data
    try:
        if hd is not None:
            rules.parse_hd(hd)
            d["hd"] = hd.strip()
        if attacks is not None:
            d["attacks"] = parse_attacks(attacks)
    except ValueError as e:
        raise UserError(str(e)) from None
    if owner is not None:
        d["owner_char"] = resolve_character(interaction, owner, write=True).id
    for key, val in (("kind", kind), ("ac", ac), ("attack_throw", attack_throw), ("morale", morale),
                     ("speed", speed), ("size", size)):
        if val is not None:
            d[key] = " ".join(val.split())[:60] if isinstance(val, str) else val
    if save_as is not None:
        d["save"] = save_as.strip()[:20]
    for key, val in (("normal_load", normal_load), ("max_load", max_load), ("food", food), ("water", water)):
        if val is not None:
            d[key] = store_stone(stone(val))
    if Fraction(str(d["max_load"])) < Fraction(str(d["normal_load"])):
        raise UserError("The maximum load can't be less than the normal load.")


def create(interaction: discord.Interaction, name: str, preset: str | None = None, war_trained: bool = False,
           hp: int | None = None, **stats) -> tuple[Animal, str]:
    """Make and save a new animal. Returns it and the message to show."""
    store = storage(interaction)
    gid = guild_id(interaction)
    a = Animal(new_animal_data(gid, interaction.user.id, check_name(store, gid, name)))
    d = a.data
    p = rules.ANIMAL_PRESETS.get(preset or "")
    if p:
        d.update(kind=p.name, speed=p.speed, normal_load=p.normal_load, max_load=p.max_load,
                 food=store_stone(p.food), water=store_stone(p.water), size=p.size, ac=p.ac, hd=p.hd,
                 attacks=parse_attacks(p.attacks), save=p.save, morale=p.morale, abilities=list(p.abilities))
    elif stats.get("speed") is None or stats.get("normal_load") is None:
        raise UserError("Pick a `preset`, or give at least `speed` and `normal_load` (the rest have defaults).")
    else:
        nl = stone(stats["normal_load"])
        d.update(normal_load=store_stone(nl), max_load=store_stone(nl * 2), food=store_stone(nl / 10),
                 water=store_stone(nl / 5))
    if war_trained:
        train_for_war(a, p)
    apply_stats(interaction, a, **stats)
    note = ""
    if hp is None:
        hp, detail = roll_hd(d["hd"])
        note = f" HP rolled from {d['hd']} HD: {detail} = **{hp}**."
    d["hp"] = {"current": hp, "max": hp}
    save_animal(interaction, a)
    return a, f"🐴 Created **{a.name}**.{note}"


def set_hp(interaction: discord.Interaction, a: Animal, damage: int | None = None, heal: int | None = None,
           set_to: int | None = None, maximum: int | None = None) -> str:
    hp = a.data["hp"]
    if maximum is not None:
        a.set_max_hp(maximum)
    if set_to is not None:
        hp["current"] = min(set_to, hp["max"])
    hp["current"] = max(0, min(hp["max"], hp["current"] - (damage or 0) + (heal or 0)))   # 0 hp = down
    save_animal(interaction, a)
    down = " 💀 It's down: unconscious and possibly slain." if hp["current"] <= 0 else ""
    return f"❤️ **{a.name}**: {hp['current']}/{hp['max']} HP {embeds.hp_bar(hp['current'], hp['max'])}{down}"


def attack(a: Animal, target_ac: int, which: int | None = None, situational: int = 0) -> discord.Embed:
    """Roll the routine, or just attack number `which` (0-based)."""
    if not a.attacks():
        raise UserError(f"**{a.name}** has no attacks yet. Add them with `/animal routine add`.")
    if which is not None:
        chosen = [a.attacks()[which]]
    else:   # the routine; alternatives ("or trample") are rolled by picking them
        chosen = [at for at in a.attacks() if not at.get("alt")] or a.attacks()[:1]
    results = [a.roll_attack(at, target_ac, situational) for at in chosen for _ in range(at["count"])]
    return embeds.animal_attack_embed(a, target_ac, results, situational)


# ---------------------------------------------------------------------------
# Barding and gear
# ---------------------------------------------------------------------------

def add_barding(interaction: discord.Interaction, a: Animal, material: str, half: bool = False,
                spiked: bool = False, magic: int = 0, equip: bool = True, size: str | None = None) -> str:
    size = size or a.data.get("size", "large")
    weight = rules.barding_weight(material, size, half)
    name = f"{'Half-' if half else ''}{material.title()} barding" + (" (spiked)" if spiked else "")
    if size != "large":
        name += f", {size}"
    it = a.add_item(name, 1, weight, "stone", kind="barding", magic=magic,
                    custom={"ac": rules.BARDING[material][0], "spiked": spiked})
    if equip:
        a.equip_barding(it["id"])
    save_animal(interaction, a)
    return f"🛡️ **{a.name}** {'now wears' if equip else 'carries'} **{name}** ({rules.fmt_stone(weight)}).\n{status(a)}"


def equip_barding(interaction: discord.Interaction, a: Animal, it: dict) -> str:
    try:
        it = a.equip_barding(it["id"])
    except ValueError as e:
        raise UserError(str(e)) from None
    save_animal(interaction, a)
    return f"🛡️ **{a.name}** now wears **{it['name']}**.\n{status(a)}"


def unequip_barding(interaction: discord.Interaction, a: Animal) -> str:
    it = a.unequip_barding()
    if it is None:
        raise UserError(f"**{a.name}** isn't wearing barding.")
    save_animal(interaction, a)
    return f"**{a.name}** takes off **{it['name']}**.\n{status(a)}"


def item_add(interaction: discord.Interaction, a: Animal, name: str, quantity: int = 1, weight: float | None = None,
             unit: str = "stone", notes: str = "", barding_ac: int | None = None, spiked: bool = False) -> str:
    name = name.strip()
    if not name:
        raise UserError("The item needs a name.")
    custom = {"ac": barding_ac, "spiked": spiked} if barding_ac is not None else None
    s = supplies.recognize(name) if custom is None else None
    if s:
        if s.kind == "feed" and weight is None:   # no weight: that many days of this animal's food
            weight, unit = float(a.daily_food() or rules.SIXTH), "stone"
        line = add_supply(a, s, quantity, weight, unit, 0, notes.strip()[:200])
        save_animal(interaction, a)
        days = f"\n-# Feed carried: {embeds.feed_days(a)}" if s.kind == "feed" else ""
        return f"🎒 **{a.name}** carries {line}{days}\n{status(a)}"
    guessed = ""
    if weight is not None:
        each = stone(weight)
    elif custom:   # homebrew barding weighs like book barding of the same AC, for this animal's size
        material = list(rules.BARDING)[min(max(barding_ac, 1), 5) - 1]
        each, unit = rules.barding_weight(material, a.data.get("size", "large")), "stone"
        guessed = f" (weighed like {material} barding; set `weight` to change)"
    else:
        each, known = templates.item_weight(name)
        unit = "stone"
        guessed = "" if known else " (not a recognised item, so counted as 1 item; set `weight` to change)"
    it = a.add_item(name, quantity, each, unit, kind="barding" if custom else "gear",
                    notes=notes.strip()[:200], custom=custom)
    save_animal(interaction, a)
    hint = " Put it on with `/animal equip`." if custom else ""
    total = rules.fmt_stone(a.item_stone_each(it) * quantity)
    return f"🎒 **{a.name}** carries {quantity}× **{it['name']}** (#{it['id']}, {total}){guessed}.{hint}\n{status(a)}"


def item_remove(interaction: discord.Interaction, a: Animal, it: dict, quantity: int | None = None) -> str:
    it, took = a.remove_item(it["id"], quantity)
    save_animal(interaction, a)
    return f"🎒 Removed {took}× **{it['name']}** from **{a.name}**.\n{status(a)}"


def item_edit(interaction: discord.Interaction, a: Animal, it: dict, *, name: str | None = None,
              quantity: int | None = None, weight: float | None = None, notes: str | None = None) -> str:
    if name:
        it["name"] = name.strip()[:80]
    if quantity is not None:
        it["qty"] = quantity
    if weight is not None:
        it["weight"] = str(Fraction(str(weight)).limit_denominator(10000))
    if notes is not None:
        it["notes"] = notes.strip()[:200]
    save_animal(interaction, a)
    return f"📝 Updated **{it['name']}** (#{it['id']}) on **{a.name}**.\n{status(a)}"


def feed(interaction: discord.Interaction, a: Animal, days: int = 1) -> str:
    need = a.daily_food() * days
    if not need:
        raise UserError(f"**{a.name}** has no daily food need set. Set it with `/animal edit food:`.")
    if not supplies.feed_stone(a):
        raise UserError(f"**{a.name}** isn't carrying any feed. Add some with `/animal item add name:Feed "
                        f"quantity:7` (7 days of its food).")
    eaten, short = supplies.feed(a, need)
    save_animal(interaction, a)
    msg = (f"🌾 **{a.name}** eats {rules.fmt_stone(eaten)} of feed ({days} day{'s' if days != 1 else ''}). "
           f"Feed left: {embeds.feed_days(a)}.")
    if short:
        msg += f"\n⚠️ Short by {rules.fmt_stone(short)}: it didn't get a full ration."
    return f"{msg}\n{status(a)}"


# ---------------------------------------------------------------------------
# Abilities and attack routine
# ---------------------------------------------------------------------------

def ability_add(interaction: discord.Interaction, a: Animal, text: str) -> str:
    text = text.strip()[:300]
    if not text:
        raise UserError("Describe the ability.")
    a.data["abilities"].append(text)
    save_animal(interaction, a)
    return f"✨ **{a.name}** gains: {text}"


def ability_remove(interaction: discord.Interaction, a: Animal, ref: str) -> str:
    gone = a.data["abilities"].pop(pick(a.data["abilities"], ref, "ability", a))
    save_animal(interaction, a)
    return f"✨ Removed from **{a.name}**: {gone}"


def routine_add(interaction: discord.Interaction, a: Animal, name: str, damage: str, count: int = 1,
                alternative: bool = False) -> str:
    try:
        at = make_attack(name, damage, count, alternative)
    except ValueError as e:
        raise UserError(str(e)) from None
    a.attacks().append(at)
    save_animal(interaction, a)
    return f"⚔️ **{a.name}** attacks: {routine_text(a.attacks())}"


def routine_remove(interaction: discord.Interaction, a: Animal, ref: str) -> str:
    gone = a.attacks().pop(pick(a.attacks(), ref, "attack", a))
    save_animal(interaction, a)
    return f"⚔️ Removed **{attack_label(gone)}** from **{a.name}**'s attacks."
