"""The Combat & rolls screen: attacks, saves, initiative, dice. Every roll is posted in the channel."""
from __future__ import annotations

import discord

from acks import embeds, rules
from acks.character import Character

from ..actions import combat as act
from ..actions import inventory as inv
from ..common import UserError
from .base import (PRIMARY, Ctx, Form, announce, btn, char, checkboxes, dropdown, key, number, on_button, option,
                   radio, show, text, view)

SITUATIONS = [("Backstab / ambush (+4, extra dice)", "backstab"), ("In a berserker rage", "raging"),
              ("Mounted", "mounted"), ("Blinded, or target invisible", "blind")]
FOES = [("Goblinoid or giant", "goblinoid or giant"), ("Human or demi-human", "human or demi-human"),
        ("Ooze or vermin", "ooze or vermin"), ("Evil creature", "evil creature")]
RANGES = [("Short", "short"), ("Medium (-2)", "medium"), ("Long (-5)", "long")]


def combat_embed(ch: Character) -> discord.Embed:
    e = discord.Embed(title=f"⚔️ {ch.name} — Combat & rolls", color=embeds.SHEET_COLOR,
                      description=f"AC **{ch.ac()}** · attack throw **{ch.attack_throw()}+**\n-# {inv.equip_summary(ch)}")
    try:
        e.add_field(name="Melee", value=embeds.weapon_line(ch, ch.melee_profile())[:1024], inline=False)
    except (ValueError, KeyError):
        pass
    if ch.equipped("missile"):
        try:
            e.add_field(name="Missile", value=(embeds.weapon_line(ch, ch.missile_profile())
                                               + embeds.ammo_note(ch))[:1024], inline=False)
        except (ValueError, KeyError):
            pass
    e.add_field(name="Saves", inline=False,
                value=" · ".join(f"{rules.SAVE_LABELS[s]} {ch.save_target(s)}+" for s in rules.SAVES))
    e.set_footer(text="Rolls are posted in the channel for everyone to see.")
    return e


def combat_screen(ix: discord.Interaction, ch: Character):
    t = key(ch)
    return combat_embed(ch), view(
        btn("Melee attack…", "melee", t, emoji="⚔️", style=PRIMARY, row=0),
        btn("Missile attack…", "missile", t, emoji="🏹", style=PRIMARY, row=0) if ch.equipped("missile") else None,
        btn("Initiative", "init", t, emoji="⏱️", row=0),
        btn("Proficiency throw…", "throw", t, emoji="🎯", row=0),
        btn("Roll dice…", "dice", t, emoji="🎲", row=0),
        *[btn(rules.SAVE_LABELS[s], "save", t, s, emoji="🛡️", row=1) for s in rules.SAVES],
        btn("Save with modifiers…", "savemod", t, emoji="🛡️", row=2),
        btn("Party surprise…", "surprise", emoji="😮", row=2),
        btn("Home", "home", t, emoji="🏠", row=2),
    )


@on_button("combat")
async def _combat(ix: discord.Interaction, ctx: Ctx) -> None:
    await show(ix, *combat_screen(ix, char(ix, ctx.target)))


def _situations(v: dict) -> dict:
    picked = set(v.get("sit_flags") or [])
    return {k: k in picked for _, k in SITUATIONS}


@on_button("melee")
async def _melee(ix: discord.Interaction, ctx: Ctx) -> None:
    ch = char(ix, ctx.target)

    async def submit(sx: discord.Interaction, v: dict) -> None:
        c = char(sx, ctx.target)
        ac = number(v, "ac", "Target AC", -10, 30)
        if ac is None:
            raise UserError("What's the target's AC?")
        await announce(sx, embed=act.melee(c, ac, number(v, "sit", "Modifier", -20, 20, 0),
                                           foe=(v["foe"] or [None])[0], **_situations(v)))

    await ix.response.send_modal(Form(
        f"{ch.name}: melee attack", submit,
        ac=text("Target's AC", required=True, max_length=3),
        sit=text("Situational modifier", default=0, max_length=3, description="+2 flanking, +1 higher ground…"),
        sit_flags=checkboxes("Situation", SITUATIONS),
        foe=dropdown("Target type (for slaying proficiencies)", [option(lbl, val) for lbl, val in FOES],
                     required=False, placeholder="Doesn't matter")))


@on_button("missile")
async def _missile(ix: discord.Interaction, ctx: Ctx) -> None:
    ch = char(ix, ctx.target)
    stacks = act.ammo_stacks(ch)
    ammo_opts = [option(f"{it['name']} ×{it['qty']}", str(it["id"])) for it in stacks][:23]
    ammo_opts.append(option("Don't use up ammunition", "none"))

    async def submit(sx: discord.Interaction, v: dict) -> None:
        c = char(sx, ctx.target)
        ac = number(v, "ac", "Target AC", -10, 30)
        if ac is None:
            raise UserError("What's the target's AC?")
        pick = (v["ammo"] or [None])[0]
        e = act.missile(sx, c, ac, v["range"] or "short", number(v, "sit", "Modifier", -20, 20, 0),
                        ammo=pick if pick not in (None, "none") else None, use_ammo=pick != "none", **_situations(v))
        await announce(sx, embed=e)

    weapon = ch.equipped("missile")
    await ix.response.send_modal(Form(
        f"{ch.name}: shoot {weapon['name'] if weapon else ''}", submit,
        ac=text("Target's AC", required=True, max_length=3),
        range=radio("Range", RANGES, "short"),
        sit=text("Situational modifier", default=0, max_length=3, description="-2 waist-high cover, -4 chest-high…"),
        sit_flags=checkboxes("Situation", SITUATIONS),
        ammo=dropdown("Ammunition", ammo_opts, required=False,
                      placeholder="Biggest ordinary stack" if stacks else "Thrown weapon / none needed")))


@on_button("init")
async def _init(ix: discord.Interaction, ctx: Ctx) -> None:
    await announce(ix, embed=act.initiative(char(ix, ctx.target)))


@on_button("save")
async def _save(ix: discord.Interaction, ctx: Ctx) -> None:
    if ctx.arg not in rules.SAVES:
        raise UserError("Unknown saving throw.")
    await announce(ix, embed=act.saving_throw(char(ix, ctx.target), ctx.arg))


@on_button("savemod")
async def _savemod(ix: discord.Interaction, ctx: Ctx) -> None:
    ch = char(ix, ctx.target)

    async def submit(sx: discord.Interaction, v: dict) -> None:
        c = char(sx, ctx.target)
        flags = set(v["flags"] or [])
        source = "evil creature" if "evil" in flags else ("ooze or vermin" if "vermin" in flags else None)
        await announce(sx, embed=act.saving_throw(c, v["which"] or "spells", number(v, "sit", "Modifier", -20, 20, 0),
                                                  source, "agility" in flags))

    await ix.response.send_modal(Form(
        f"{ch.name}: saving throw", submit,
        which=radio("Save", [(f"{rules.SAVE_LABELS[s]} ({ch.save_target(s)}+)", s) for s in rules.SAVES], "spells"),
        sit=text("Situational modifier", default=0, max_length=3),
        flags=checkboxes("Circumstances", [("Agility could help (e.g. pit traps)", "agility"),
                                           ("Caused by an evil creature", "evil"),
                                           ("Caused by an ooze or vermin", "vermin")])))


@on_button("throw")
async def _throw(ix: discord.Interaction, ctx: Ctx) -> None:
    async def submit(sx: discord.Interaction, v: dict) -> None:
        target = number(v, "target", "Target", -20, 40)
        if target is None:
            raise UserError("What do you need to roll? E.g. 11 for an 11+ throw.")
        who = sx.user.display_name
        if ctx.target:
            who = char(sx, ctx.target, write=False).name
        await announce(sx, embed=act.throw(who, target, number(v, "mod", "Modifier", -20, 20, 0),
                                           v["reason"] or None))

    await ix.response.send_modal(Form("Proficiency or other throw", submit,
                                      target=text("Target number (11 for 11+)", required=True, max_length=3),
                                      mod=text("Total modifier", default=0, max_length=3),
                                      reason=text("What for?", max_length=80, placeholder="Climbing, Healing…")))


@on_button("dice")
async def _dice(ix: discord.Interaction, ctx: Ctx) -> None:
    async def submit(sx: discord.Interaction, v: dict) -> None:
        who = sx.user.display_name
        if ctx.target:
            who = char(sx, ctx.target, write=False).name
        await announce(sx, embed=act.roll_dice(who, v["dice"], v["reason"] or None))

    await ix.response.send_modal(Form("Roll dice", submit,
                                      dice=text("Dice", required=True, max_length=40, default="1d20",
                                                placeholder="1d20+2, 3d6, 4d6kh3"),
                                      reason=text("What for?", max_length=80)))



# ---------------------------------------------------------------------------
# Party surprise (also on Judge tools and the table panel)
# ---------------------------------------------------------------------------

SURPRISE_OPTIONS = [("One group roll (average bonus)", "group"), ("Enemies are stealthy (-2)", "stealth"),
                    ("Wide wilderness formation (-1)", "wide"), ("The party can't see (-2)", "dark"),
                    ("Helmets off (ignore heavy helmets)", "nohelm"), ("Leave the animals out", "noanimals")]


@on_button("surprise")
async def _surprise(ix: discord.Interaction, ctx: Ctx) -> None:
    from acks import surprise as sr

    async def submit(sx: discord.Interaction, v: dict) -> None:
        opts = set(v["opts"] or [])
        e, note = await act.party_surprise(
            sx, v["situation"] or "los", v["where"] or "other", group="group" in opts,
            modifier=number(v, "mod", "Modifier", -10, 10, 0), enemy_stealth="stealth" in opts, wide="wide" in opts,
            blind="dark" in opts, helmets="nohelm" not in opts, animals="noanimals" not in opts)
        await announce(sx, note or None, embed=e)

    await ix.response.send_modal(Form(
        "Party surprise roll", submit,
        situation=radio("What did the party know and see?",
                        [(f"{label}{f' ({n:+d})' if n else ''}", k) for k, (label, n) in sr.SITUATIONS.items()],
                        "los"),
        where=radio("Where?", [(label, k) for k, label in sr.PLACES.items()], "other",
                    description="Dwarves get +1 underground, elves +1 in the wilderness"),
        opts=checkboxes("Circumstances", SURPRISE_OPTIONS),
        mod=text("Any other modifier for everyone", default=0, max_length=3)))
