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
