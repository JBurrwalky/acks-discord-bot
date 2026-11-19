"""Attacks, saves, initiative, and dice."""
from __future__ import annotations

import discord

from acks import embeds, supplies
from acks.character import AttackProfile, Character
from acks.dice import d, fmt_mod, roll

from ..common import UserError, save

FOE_KEYS = {"goblinoid or giant": "goblinoid", "human or demi-human": "kin", "ooze or vermin": "vermin",
            "evil creature": "evil"}
SAVE_SOURCE_KEYS = {"evil creature": "evil", "ooze or vermin": "vermin"}


def resolve_attack(ch: Character, p: AttackProfile, target_ac: int) -> discord.Embed:
    natural = d(20)
    total = natural + p.bonus.total
    need = p.throw + target_ac
    if natural == 20:
        hit = True
    elif natural == 1:
        hit = False
    else:
        hit = total >= need
    damage = None
    crit_note = None
    if hit:
        die = p.damage_die
        extra = p.extra_dice_on_hit
        if natural == 20 and p.weapon_focus:
            extra += 1
            crit_note = "Weapon Focus: natural 20 adds an extra die of damage."
        if die in ("0", ""):
            damage = (0, "this weapon deals no damage")
        else:
            n, _, sides = die.partition("d")
            dice_expr = f"{int(n or 1) + extra}d{sides}"
            r = roll(dice_expr)
            bonus = p.damage_bonus.total
            dmg_total = max(1, r.total + bonus)
            detail = f"{dice_expr} [{', '.join(map(str, r.dice))}]"
            if bonus:
                detail += f" {fmt_mod(bonus)}"
            if p.damage_bonus.parts:
                detail += f" — {p.damage_bonus.describe()}"
            if extra and p.extra_dice_on_hit:
                detail += f" — includes +{p.extra_dice_on_hit}d backstab/ambush"
            if r.total + bonus < 1:
                detail += " (minimum 1)"
            damage = (dmg_total, detail)
    return embeds.attack_embed(ch, p, target_ac, natural, hit, damage, crit_note)


def conditions(raging: bool = False, mounted: bool = False, blind: bool = False) -> set[str]:
    return {name for name, on in (("berserk", raging), ("mounted", mounted), ("blind", blind)) if on}


def melee(ch: Character, target_ac: int, situational: int = 0, backstab: bool = False, raging: bool = False,
          mounted: bool = False, blind: bool = False, foe: str | None = None) -> discord.Embed:
    """`foe` is a FOE_KEYS label or key."""
    p = ch.melee_profile(situational=situational, sneak=backstab, conditions=conditions(raging, mounted, blind),
                         foe=FOE_KEYS.get(foe, foe))
    return resolve_attack(ch, p, target_ac)


def ammo_stacks(ch: Character) -> list[dict]:
    """Stacks of the ammunition the equipped missile weapon shoots."""
    base = supplies.ammo_for(ch.equipped("missile"))
    return [it for it in ch.items() if base and it.get("kind") == "ammo" and it.get("base") == base]


def missile(ix: discord.Interaction, ch: Character, target_ac: int, range_band: str = "short", situational: int = 0,
            backstab: bool = False, raging: bool = False, mounted: bool = False, blind: bool = False,
            foe: str | None = None, ammo: str | None = None, use_ammo: bool = True) -> discord.Embed:
    """Roll a missile attack and use up one arrow, bolt, stone, or the thrown weapon (saving the character)."""
    try:
        p = ch.missile_profile(range_band=range_band, situational=situational, sneak=backstab,
                               conditions=conditions(raging, mounted, blind), foe=FOE_KEYS.get(foe, foe))
    except ValueError as e:
        raise UserError(str(e)) from e
    weapon_item = ch.equipped("missile")
    base = supplies.ammo_for(weapon_item)
    shot = None   # the stack this shot comes out of
    if use_ammo and base:
        shot = supplies.ammo_stack(ch, base, ammo)
        if shot is None:
            kind = supplies.AMMO[base][0].lower()
            special = supplies.special_ammo(ch, base) if not ammo else []
            if special:
                raise UserError(f"**{ch.name}** has only special {kind} left ("
                                + ", ".join(f"{it['qty']}× {it['name']}" for it in special)
                                + "). Pick them with the `ammo` option to shoot them.")
            raise UserError(f"**{ch.name}** has no {kind} for the {weapon_item['name']}"
                            + (f" called **{ammo}**" if ammo else "")
                            + f". Add some with `/item add name:{supplies.AMMO[base][0]} quantity:20`, "
                              f"or shoot with `use_ammo:False`.")
    elif use_ammo and p.weapon and p.weapon.thrown:
        shot = weapon_item
    embed = resolve_attack(ch, p, target_ac)
    if shot:
        name = shot["name"]
        left_stack, _ = ch.remove_item(shot["id"], 1)
        save(ix, ch)
        rest = int(left_stack["qty"])
        if base:
            total = supplies.ammo_count(ch, base)
            note = f"🎯 Shot from **{name}**: {rest} left"
            note += f" ({supplies.ammo_label(base, total)} in all)." if total != rest else "."
            if rest == 0:
                note += " ⚠️ That was the last one!" if total == 0 else " That stack is used up."
        else:
            note = (f"🎯 Thrown from **{name}**: {rest} left." if rest
                    else f"🎯 Threw the last of the **{name}**: the missile slot is empty.")
        embed.description += f"\n{note}"
    return embed


def saving_throw(ch: Character, which: str, situational: int = 0, source: str | None = None,
                 agility: bool = False) -> discord.Embed:
    bonus = ch.save_bonus(which, foe=SAVE_SOURCE_KEYS.get(source, source), agility=agility)
    bonus.add("situational", situational)
    return embeds.save_embed(ch, which, d(20), bonus, ch.save_target(which))


def initiative(ch: Character, situational: int = 0, casting: bool = False) -> discord.Embed:
    b = ch.initiative_bonus(casting=casting)
    b.add("situational", situational)
    r = d(6)
    return discord.Embed(title=f"⏱️ {ch.name} — Initiative **{r + b.total}**", color=embeds.INFO_COLOR,
                         description=f"🎲 d6 **{r}** {fmt_mod(b.total)}\n-# Modifiers: {b.describe()}")


def roll_dice(who: str, dice: str, reason: str | None = None) -> discord.Embed:
    try:
        r = roll(dice)
    except ValueError as e:
        raise UserError(str(e)) from e
    title = f"🎲 {who}" + (f" — {reason}" if reason else "")
    return discord.Embed(title=title, description=f"`{dice}` → {r.detail()} = **{r.total}**", color=embeds.INFO_COLOR)


def throw(who: str, target: int, modifier: int = 0, reason: str | None = None) -> discord.Embed:
    r = d(20)
    total = r + modifier
    ok = r == 20 or (r != 1 and total >= target)
    title = f"{'✅' if ok else '❌'} {who}" + (f" — {reason}" if reason else "")
    return discord.Embed(title=title, color=embeds.HIT_COLOR if ok else embeds.MISS_COLOR,
                         description=f"🎲 d20 **{r}** {fmt_mod(modifier)} = **{total}** vs **{target}+** — "
                                     f"**{'SUCCESS' if ok else 'FAILURE'}**")


# ---------------------------------------------------------------------------
# Party surprise
# ---------------------------------------------------------------------------

def _surprise_line(r) -> str:
    from acks.animal import Animal
    icon = "🐴 " if isinstance(r.who, Animal) else ""
    own = f" · {r.bonus.describe()}" if r.bonus.parts else ""
    if r.group:
        return f"{icon}**{r.who.name}**{own}"
    return f"{icon}**{r.who.name}** 🎲{r.die} {fmt_mod(r.applied)} = **{r.total}**{own}"


def _chunks(lines: list[str]) -> list[str]:
    out, chunk = [], ""
    for line in lines:
        if len(chunk) + len(line) + 1 > 1000:
            out.append(chunk)
            chunk = ""
        chunk += line + "\n"
    return out + [chunk] if chunk else out


def surprise_embed(res) -> discord.Embed:
    from acks import surprise as sr
    e = discord.Embed(title="😮 Surprise roll — the party", color=embeds.INFO_COLOR)
    lines = [f"{sr.SITUATIONS[res.situation][0]} · {sr.PLACES[res.place]}"]
    if res.no_roll:
        e.description = lines[0] + "\n\n👁️ **Nobody in the party is surprised.** (Surprise Matrix: foreknowledge and " \
                                   "line of sight.)"
        return e
    if res.side.parts:
        lines.append(f"Everyone: {res.side.describe()}")
    if res.group and res.group_die is not None:
        avg = res.group_average
        lines.append(f"**Group roll** 🎲{res.group_die}, average bonus {avg:+.1f} → {fmt_mod(sr.round_half_up(avg))}"
                     f"{f' {fmt_mod(res.side.total)} for everyone' if res.side.total else ''} = "
                     f"**{res.group_die + sr.round_half_up(avg) + res.side.total}**"
                     + (" (explorers roll on their own)" if any(r.is_explorer for r in res.rolls) else ""))
    e.description = "\n".join(lines)
    for title, rows in ((f"😵 Surprised — can't act in round 1 ({len(res.surprised)})", res.surprised),
                        (f"👁️ Attentive ({len(res.attentive)})", res.attentive)):
        for i, chunk in enumerate(_chunks([_surprise_line(r) for r in rows]) or ["*nobody*"]):
            e.add_field(name=title if i == 0 else f"{title} (cont.)", value=chunk, inline=False)
    if res.explorer_can_evade():
        e.add_field(name="🧭 Evasion", inline=False,
                    value="An explorer isn't surprised, so the party can still try to evade (RR p. 284).")
    e.set_footer(text="1d6 + modifiers: 2 or less is surprised (vulnerable, no actions in round 1), 3+ attentive.")
    return e


async def party_surprise(ix: discord.Interaction, situation: str = "los", place: str = "other", *, group: bool = False,
                   modifier: int = 0, enemy_stealth: bool = False, wide: bool = False, blind: bool = False,
                   helmets: bool = True, animals: bool = True) -> tuple[discord.Embed, str]:
    """Roll surprise for the whole party and mark the encounter roster. Returns the result and a note."""
    from acks import surprise as sr

    from .. import encounter as enc
    from .. import party as party_cog
    from ..common import guild_id, storage
    if situation not in sr.SITUATIONS or place not in sr.PLACES:
        raise UserError("Unknown situation or place.")
    p = party_cog.gather(storage(ix), guild_id(ix))
    if not p.characters:
        raise UserError("Nobody is in the party yet: the party is every player's active character, their "
                        "henchmen, and their animals.")
    res = sr.roll_party(p.characters, p.animals if animals else [], situation, place, group=group,
                        modifier=modifier, enemy_stealth=enemy_stealth, wide=wide, blind=blind, helmets=helmets)
    return surprise_embed(res), await mark_roster(ix, enc, res)


async def mark_roster(ix: discord.Interaction, enc, res) -> str:
    """Flag surprised characters on this channel's initiative roster, if there is one."""
    if res.no_roll:
        return ""
    gid, cid = ix.guild_id, ix.channel_id
    from ..common import storage
    state = storage(ix).get_encounter(gid, cid) if gid and cid else None
    if not state:
        return ""
    try:
        enc.check_manager(ix, state)
    except UserError:
        return "-# The roster wasn't marked: only whoever started the encounter, or a Judge, can change it."
    surprised = {r.who.id for r in res.surprised if isinstance(r.who, Character)}
    marked = 0
    for c in state["combatants"]:
        if c.get("kind") != "pc":
            continue
        if c.get("char_id") in surprised:
            c["surprised_until"] = max(state["round"], 1)
            marked += 1
        else:
            c.pop("surprised_until", None)
    storage(ix).save_encounter(gid, cid, state)
    await enc.refresh_roster_message(ix, state)
    return f"-# Marked {marked} surprised on the initiative roster (😵 until round 2)." if marked else \
        "-# Nobody on the initiative roster is surprised."
