"""Character upkeep: XP, levels, attributes, hit points, proficiencies, modifiers, path, training, henchmen."""
from __future__ import annotations

import difflib

import discord

from acks import embeds, rules
from acks.character import MODIFIER_TARGETS, Character, eligible_for
from acks.dice import fmt_mod

from ..common import UserError, guild_id, is_judge, save, storage


def hp_line(ch: Character) -> str:
    hp = ch.data["hp"]
    return f"`{embeds.hp_bar(hp['current'], hp['max'])}` **{hp['current']} / {hp['max']}** — " \
           f"{embeds.hp_status(hp['current'], hp['max'])}"


# ---------------------------------------------------------------------------
# Experience and levels
# ---------------------------------------------------------------------------

def xp(ix: discord.Interaction, ch: Character, amount: int, apply_bonus: bool = True) -> str:
    pct = ch.xp_bonus_pct() if apply_bonus and amount > 0 else 0
    gained = amount + (amount * pct) // 100
    ch.data["xp"] = max(0, int(ch.data["xp"]) + gained)
    save(ix, ch)
    msg = f"✨ **{ch.name}** {'gains' if gained >= 0 else 'loses'} **{abs(gained):,} XP**"
    if pct:
        msg += f" ({amount:,} +{pct}%)"
    nxt = ch.xp_for_next()
    msg += f" → {ch.data['xp']:,}" + (f" / {nxt:,}" if nxt else "")
    if ch.can_level():
        msg += ("\n⬆️ Enough XP for 1st level! Choose a human class with `/levelup into:`." if ch.zero_level
                else f"\n⬆️ Enough XP for level {ch.level + 1}! Use `/levelup`.")
    return msg


def human_class_key(text: str) -> str:
    text = text.strip().lower()
    for key in rules.HUMAN_CLASSES:
        if text in (key, rules.CLASSES[key].name.lower()):
            return key
    raise UserError(f"**{text}** isn't a human class. Normal men advance into: "
                    + ", ".join(rules.CLASSES[k].name for k in rules.HUMAN_CLASSES) + ".")


def eligible_human_classes(ch: Character) -> list[str]:
    return [k for k in rules.HUMAN_CLASSES if eligible_for(rules.CLASSES[k], ch.data["attributes"])]


def levelup(ix: discord.Interaction, ch: Character, force: bool = False, into: str | None = None) -> discord.Embed:
    if ch.zero_level and not into:
        raise UserError(f"**{ch.name}** is a normal man: choose the human class they become with `into`.")
    if into and not ch.zero_level:
        raise UserError("`into` is only for 0th-level normal men.")
    if not ch.can_level():
        if not (force and is_judge(ix)):
            nxt = ch.xp_for_next()
            if nxt is None:
                raise UserError(f"**{ch.name}** is already at maximum level.")
            raise UserError(f"**{ch.name}** needs {nxt:,} XP for level {ch.level + 1} "
                            f"(has {ch.data['xp']:,}).")
    was = ch.cls.name
    try:
        old, new, detail = ch.advance_from_zero(human_class_key(into)) if into else ch.level_up()
    except ValueError as e:
        raise UserError(str(e)) from e
    save(ix, ch)
    title = f"⬆️ {ch.name} becomes a 1st-level {ch.cls.name}!" if into else \
        f"⬆️ {ch.name} reaches level {ch.level}!"
    e = discord.Embed(title=title, description=f"*{ch.cls.title(ch.level)}*", color=embeds.HIT_COLOR)
    if into:
        e.description += (f"\nNo longer a {was.lower()}: gains Adventuring and the {ch.cls.name.lower()}'s "
                          f"attack throws, saves, and class powers. Proficiencies they already had are kept; "
                          f"check them against the class list.")
    e.add_field(name="Hit points", value=f"{detail}\nMax HP **{old} → {new}**", inline=False)
    e.add_field(name="Attack throw", value=f"{ch.attack_throw()}+", inline=True)
    e.add_field(name="Saves", value=" · ".join(f"{rules.SAVE_LABELS[s][:4]} {ch.save_target(s)}+"
                                              for s in rules.SAVES), inline=True)
    e.set_footer(text="Check your class for new powers, proficiencies, and spells.")
    return e


def set_level(ix: discord.Interaction, ch: Character, level: int) -> str:
    if ch.zero_level:
        raise UserError(f"**{ch.name}** is a 0th-level normal man. Advance them with `/levelup into:` "
                        f"(Judges can add `force:True`), then set the level.")
    if not 1 <= level <= ch.cls.max_level:
        raise UserError(f"{ch.cls.name}s go from level 1 to {ch.cls.max_level}.")
    ch.data["level"] = level
    save(ix, ch)
    return f"📝 **{ch.name}** is now level {level} ({ch.cls.title(level)}). Adjust HP with `/hp set` if needed."


# ---------------------------------------------------------------------------
# Attributes and hit points
# ---------------------------------------------------------------------------

def set_attributes(ix: discord.Interaction, ch: Character, scores: dict[str, int | None]) -> str:
    changes = []
    for attr, val in scores.items():
        if val is None:
            continue
        if not 3 <= val <= 18:
            raise UserError(f"{attr} must be from 3 to 18.")
        if val != ch.score(attr):
            changes.append(f"{attr} {ch.score(attr)} → {val}")
            ch.data["attributes"][attr] = val
    if not changes:
        raise UserError("Nothing to change. Pass one or more scores, e.g. `/character attributes str:14`.")
    save(ix, ch)
    return f"📝 **{ch.name}**: " + ", ".join(changes)


def hp_damage(ix: discord.Interaction, ch: Character, amount: int) -> str:
    ch.data["hp"]["current"] = int(ch.data["hp"]["current"]) - amount
    save(ix, ch)
    return f"🩸 **{ch.name}** takes **{amount}** damage.\n{hp_line(ch)}"


def hp_heal(ix: discord.Interaction, ch: Character, amount: int) -> str:
    hp = ch.data["hp"]
    before = int(hp["current"])
    hp["current"] = min(int(hp["max"]), before + amount)
    save(ix, ch)
    return f"💚 **{ch.name}** heals **{hp['current'] - before}**.\n{hp_line(ch)}"


def hp_set(ix: discord.Interaction, ch: Character, current: int | None = None, maximum: int | None = None) -> str:
    if current is None and maximum is None:
        raise UserError("Pass `current`, `maximum`, or both.")
    if maximum is not None:
        if maximum < 1:
            raise UserError("Maximum HP must be at least 1.")
        ch.data["hp"]["max"] = maximum
    if current is not None:
        ch.data["hp"]["current"] = current
    save(ix, ch)
    return f"📝 **{ch.name}**\n{hp_line(ch)}"


# ---------------------------------------------------------------------------
# Proficiencies and modifiers
# ---------------------------------------------------------------------------

def known_proficiencies(ch: Character | None) -> list[str]:
    names = list(rules.PROFICIENCY_LISTS.get(ch.cls.key, [])) if ch else []
    names += rules.PROFICIENCY_LISTS.get("general", [])
    names += rules.all_proficiency_names()
    seen, out = set(), []
    for n in names:
        if n.casefold() not in seen:
            seen.add(n.casefold())
            out.append(n)
    return out


def match_proficiency(ch: Character, typed: str) -> tuple[str, str | None]:
    """The book spelling of a typed proficiency name, and a note if it was a guess.

    Specialisations in brackets are kept: 'weapon focus (axes)' -> 'Weapon Focus (axes)'."""
    typed = " ".join(typed.split())
    base, _, spec = typed.partition("(")
    base = base.strip()
    known = known_proficiencies(ch)
    by_base = {k.split(" (")[0].casefold(): k.split(" (")[0] for k in known}
    exact = next((k for k in known if k.casefold() == typed.casefold()), None)
    if exact:
        return exact, None
    if base.casefold() in by_base:
        name = by_base[base.casefold()]
        return (f"{name} ({spec.rstrip(')').strip()})" if spec else name), None
    close = difflib.get_close_matches(base.casefold(), list(by_base), n=1, cutoff=0.8)
    if close:
        name = by_base[close[0]]
        return (f"{name} ({spec.rstrip(')').strip()})" if spec else name), f"read **{typed}** as **{name}**"
    return typed, None


def prof_add(ix: discord.Interaction, ch: Character, name: str, rank: int | None = None) -> str:
    name = name.strip()
    if not name:
        raise UserError("Name the proficiency.")
    if rank is not None and rank > 1:
        name = f"{name} {rank}"
    ch.data["proficiencies"].append(name)
    save(ix, ch)
    hint = ""
    n = rules.normalize(name)
    if "weapon focus" in n and "(" not in n:
        hint = "\n-# Tip: name the weapon group, e.g. `Weapon Focus (swords and daggers)`."
    if "fighting style" in n and "(" not in n:
        hint = "\n-# Tip: name the style, e.g. `Fighting Style Specialization (weapon and shield)`."
    if "martial training" in n and "(" not in n:
        hint = "\n-# Tip: name the weapons, e.g. `Martial Training (axes)`."
    return f"📚 **{ch.name}** learns **{name}**. (AC {ch.ac()}){hint}"


def prof_remove(ix: discord.Interaction, ch: Character, name: str) -> str:
    profs = ch.data["proficiencies"]
    match = next((p for p in profs if p.lower() == name.lower()), None) or \
        next((p for p in profs if name.lower() in p.lower()), None)
    if not match:
        raise UserError(f"**{ch.name}** doesn't have **{name}**.")
    profs.remove(match)
    save(ix, ch)
    return f"📚 **{ch.name}** loses **{match}**. (AC {ch.ac()})"


def mod_add(ix: discord.Interaction, ch: Character, name: str, target: str, value: int) -> str:
    name = name.strip()
    if not name:
        raise UserError("Give the modifier a name, e.g. Ring of Protection +1.")
    if target not in MODIFIER_TARGETS:
        raise UserError("Pick what the modifier applies to.")
    if not -20 <= value <= 20:
        raise UserError("A modifier must be from -20 to +20.")
    mods = ch.data.setdefault("modifiers", [])
    mods[:] = [m for m in mods if not (m["name"].lower() == name.lower() and m["target"] == target)]
    mods.append({"name": name, "target": target, "value": value})
    save(ix, ch)
    return (f"✨ **{ch.name}**: {name} gives {fmt_mod(value)} to {MODIFIER_TARGETS[target].lower()}. "
            f"(AC now {ch.ac()})")


def mod_remove(ix: discord.Interaction, ch: Character, name: str) -> str:
    mods = ch.data.setdefault("modifiers", [])
    keep = [m for m in mods if m["name"].lower() != name.lower()]
    if len(keep) == len(mods):
        raise UserError(f"No modifier called **{name}** on {ch.name}.")
    mods[:] = keep
    save(ix, ch)
    return f"🧹 Removed **{name}** from {ch.name}. (AC now {ch.ac()})"


def modifier_lines(ch: Character) -> str:
    return "\n".join(f"• **{m['name']}**: {fmt_mod(int(m['value']))} {MODIFIER_TARGETS[m['target']]}"
                     for m in ch.data.get("modifiers", [])) or "*No active modifiers.*"


# ---------------------------------------------------------------------------
# Path and training
# ---------------------------------------------------------------------------

def set_path(ix: discord.Interaction, ch: Character, path: str) -> str:
    paths = rules.power_paths(ch.cls.key)
    if not paths:
        raise UserError(f"{ch.cls.name}s don't choose a path with its own powers.")
    match = next((p for p in paths if p.lower() == path.lower()), None) or \
        next((p for p in paths if path.lower() in p.lower()), None)
    if not match:
        raise UserError(f"Choose one of: {', '.join(paths)}.")
    ch.options["power_path"] = match
    save(ix, ch)
    have, _ = embeds.powers_split(ch)
    gained = [p["name"] for p in have if p["name"].startswith(match + ":")]
    return f"🧭 **{ch.name}** follows **{match}**." + (f" Path powers so far: {', '.join(gained)}." if gained else "")


def training(ix: discord.Interaction, ch: Character, *, armor: str | None = None, add_weapon: str | None = None,
             remove_weapon: str | None = None, style_choice: str | None = None, dual: bool | None = None,
             two_handed: bool | None = None, weapon_and_shield: bool | None = None, reset: bool = False) -> str:
    opts = ch.options
    if style_choice:
        if not ch.cls.style_choice:
            raise UserError(f"{ch.cls.name}s don't choose fighting styles; use `dual`, `two_handed` or "
                            f"`weapon_and_shield` to grant or remove one.")
        labels = {k: v.lower() for k, v in rules.STYLE_LABELS.items()}
        picks = [s for s in rules.STYLES if s in style_choice.split(",") or labels[s] in style_choice.lower()]
        try:
            ch.set_style_choice(picks)
        except ValueError as e:
            raise UserError(str(e)) from None
    if reset:
        for k in ("armor_override", "extra_weapons", "style_overrides"):
            opts.pop(k, None)
    if armor == "class default":
        opts.pop("armor_override", None)
    elif armor:
        opts["armor_override"] = armor
    for ref, adding in ((add_weapon, True), (remove_weapon, False)):
        if not ref:
            continue
        w = rules.WEAPONS.get(ref) or rules.lookup_weapon(ref)
        if not w:
            raise UserError(f"I don't know a weapon called **{ref}**.")
        extra = opts.setdefault("extra_weapons", [])
        if adding and w.key not in extra:
            extra.append(w.key)
        elif not adding and w.key in extra:
            extra.remove(w.key)
    for style, val in (("dual", dual), ("two_handed", two_handed), ("weapon_and_shield", weapon_and_shield)):
        if val is not None:
            opts.setdefault("style_overrides", {})[style] = val
    save(ix, ch)
    return training_summary(ch)


def training_summary(ch: Character) -> str:
    opts = ch.options
    weapons = ", ".join(rules.WEAPONS[k].name for k in opts.get("extra_weapons", [])) or "none"
    styles = ", ".join(rules.STYLE_LABELS[s] for s in rules.STYLES if s in ch.styles())
    return (f"🎓 **{ch.name}** training — armor up to **{opts.get('armor_override') or ch.cls.armor}** · "
            f"extra weapons: {weapons} · styles: {styles}\nAC {ch.ac()} · attack throw {ch.attack_throw()}+")


# ---------------------------------------------------------------------------
# Ownership, henchmen, active character
# ---------------------------------------------------------------------------

def set_active(ix: discord.Interaction, ch: Character) -> str:
    """The caller must be allowed to change `ch` (its owner or a Judge)."""
    storage(ix).set_active(guild_id(ix), ix.user.id, ch.id)
    return f"⭐ **{ch.name}** is now your active character."


def give_to_player(ix: discord.Interaction, ch: Character, player: discord.abc.User) -> str:
    if not is_judge(ix):
        raise UserError("Only a Judge can reassign characters.")
    ch.data["owner_id"] = player.id
    save(ix, ch)
    return f"🤝 **{ch.name}** now belongs to {player.mention}."


def can_promote(ix: discord.Interaction, ch: Character) -> bool:
    if not ch.employer_id:
        return False
    employer = storage(ix).get(ch.employer_id)
    allowed = {ch.data["owner_id"]} | ({employer.data["owner_id"]} if employer else set())
    return ix.user.id in allowed or is_judge(ix)


def promote(ix: discord.Interaction, ch: Character) -> str:
    if not ch.employer_id:
        raise UserError(f"**{ch.name}** isn't anyone's henchman.")
    if not can_promote(ix, ch):
        raise UserError(f"Only {ch.name}'s player, their employer's player, or a Judge can promote them.")
    employer = storage(ix).get(ch.employer_id)
    ch.data["employer"] = None
    save(ix, ch)
    was = f" and leaves **{employer.name}**'s service" if employer else ""
    return f"🎖️ **{ch.name}** ({embeds.level_label(ch)}) is promoted to a full party member{was}."
