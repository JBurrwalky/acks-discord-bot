"""The Character screen: XP and levels, HP, attributes, proficiencies, modifiers, path, training, details."""
from __future__ import annotations

import discord

from acks import embeds, prof_ranks, rules
from acks.character import MODIFIER_TARGETS, Character
from acks.dice import fmt_mod

from ..actions import upkeep as act
from ..characters import EditDetailsModal, NotesModal
from ..common import UserError, is_judge, storage
from .base import (DANGER, PRIMARY, SUCCESS, Ctx, Form, PanelSelect, PanelUserSelect, announce, btn, char, checkbox,
                   dropdown, key, number, on_button, on_select, option, show, text, view)


def character_embed(ch: Character) -> discord.Embed:
    e = discord.Embed(title=f"🧙 {ch.name} — Character", color=embeds.SHEET_COLOR,
                      description=f"*{embeds.level_label(ch)}*")
    nxt = ch.xp_for_next()
    xp = f"{int(ch.data['xp']):,}" + (f" / {nxt:,}" if nxt else " (max level)")
    if ch.xp_bonus_pct():
        xp += f" · +{ch.xp_bonus_pct()}% XP bonus"
    if ch.can_level():
        xp += "\n⬆️ **Ready to level up!**"
    e.add_field(name="✨ Experience", value=xp, inline=False)
    e.add_field(name="❤️ Hit points", value=act.hp_line(ch), inline=False)
    e.add_field(name="🎲 Attributes", inline=False,
                value=" · ".join(f"**{a}** {ch.score(a)} ({fmt_mod(rules.attr_mod(ch.score(a)))})"
                                 for a in rules.ATTRIBUTES))
    e.add_field(name="📚 Proficiencies", value=", ".join(ch.data["proficiencies"])[:1024] or "*none*", inline=False)
    e.add_field(name="🪄 Modifiers", value=act.modifier_lines(ch)[:1024], inline=False)
    extra = []
    if rules.power_paths(ch.cls.key):
        extra.append(f"Path: **{ch.options.get('power_path') or 'not chosen'}**")
    extra.append(act.training_summary(ch).split("\n")[0].split(" training — ", 1)[1])
    e.add_field(name="🎓 Path & training", value="\n".join(extra)[:1024], inline=False)
    return e


def character_screen(ix: discord.Interaction, ch: Character):
    t = key(ch)
    judge = is_judge(ix)
    return character_embed(ch), view(
        btn("Add XP…", "xp", t, emoji="✨", style=SUCCESS, row=0),
        btn("Level up", "levelup", t, emoji="⬆️", style=PRIMARY if ch.can_level() else discord.ButtonStyle.secondary,
            row=0),
        btn("Hit points…", "hp", t, emoji="❤️", row=0),
        btn("Attributes", "attrs", t, emoji="🎲", row=0),
        btn("Proficiencies", "profs", t, emoji="📚", row=1),
        btn("Modifiers", "mods", t, emoji="🪄", row=1),
        btn("Path", "path", t, emoji="🧭", row=1) if rules.power_paths(ch.cls.key) else None,
        btn("Training", "training", t, emoji="🎓", row=1),
        btn("Details…", "details", t, emoji="📝", row=2),
        btn("Notes…", "notes", t, emoji="📖", row=2),
        btn("Promote to party member", "promote", t, emoji="🎖️", row=2) if act.can_promote(ix, ch) else None,
        btn("Delete…", "cdelete", t, emoji="🗑️", style=DANGER, row=2),
        btn("Set level…", "setlevel", t, emoji="📏", row=3) if judge else None,
        btn("Give to player…", "cgive", t, emoji="🤝", row=3) if judge else None,
        btn("Home", "home", t, emoji="🏠", row=4),
    )


async def refresh(ix: discord.Interaction, t: str, msg: str | None = None, embed: discord.Embed | None = None) -> None:
    await show(ix, *character_screen(ix, char(ix, t)))
    if msg or embed:
        await announce(ix, msg, embed=embed)


@on_button("char")
async def _char(ix: discord.Interaction, ctx: Ctx) -> None:
    await show(ix, *character_screen(ix, char(ix, ctx.target)))


# ---------------------------------------------------------------------------
# XP and levels
# ---------------------------------------------------------------------------

@on_button("xp")
async def _xp(ix: discord.Interaction, ctx: Ctx) -> None:
    ch = char(ix, ctx.target)

    async def submit(sx: discord.Interaction, v: dict) -> None:
        amount = number(v, "amount", "XP", -10_000_000, 10_000_000)
        if not amount:
            raise UserError("How much XP?")
        await refresh(sx, ctx.target, act.xp(sx, char(sx, ctx.target), amount, v["bonus"]))

    await ix.response.send_modal(Form(f"XP for {ch.name}", submit,
                                      amount=text("XP (negative to remove)", required=True, max_length=9),
                                      bonus=checkbox(f"Apply the XP bonus (+{ch.xp_bonus_pct()}%)", True,
                                                     "From the class's key attributes")))


@on_button("levelup")
async def _levelup(ix: discord.Interaction, ctx: Ctx) -> None:
    ch = char(ix, ctx.target)
    if ch.zero_level:
        keys = act.eligible_human_classes(ch)
        if not keys:
            raise UserError(f"**{ch.name}**'s attributes don't qualify for any human class.")
        e = discord.Embed(title=f"⬆️ {ch.name} reaches 1st level", color=embeds.SHEET_COLOR,
                          description="A normal man becomes a 1st-level character of a human class. Pick it:")
        opts = [option(rules.CLASSES[k].name, k) for k in keys][:25]
        await show(ix, e, view(PanelSelect("levelinto", ctx.target, options=opts, placeholder="Human class…"),
                               btn("Back", "char", ctx.target, emoji="⬅️", row=1)))
        return
    force = not ch.can_level() and is_judge(ix)
    await refresh(ix, ctx.target, embed=act.levelup(ix, ch, force=force))


@on_select("levelinto")
async def _levelinto(ix: discord.Interaction, ctx: Ctx) -> None:
    ch = char(ix, ctx.target)
    e = act.levelup(ix, ch, force=not ch.can_level() and is_judge(ix), into=ctx.values[0])
    await refresh(ix, ctx.target, embed=e)


@on_button("setlevel")
async def _setlevel(ix: discord.Interaction, ctx: Ctx) -> None:
    ch = char(ix, ctx.target)
    if not is_judge(ix):
        raise UserError("Only a Judge can set a level directly. Use **Level up**.")

    async def submit(sx: discord.Interaction, v: dict) -> None:
        if not is_judge(sx):
            raise UserError("Only a Judge can set a level directly.")
        level = number(v, "level", "Level", 1, 14)
        if level is None:
            raise UserError("Which level?")
        await refresh(sx, ctx.target, act.set_level(sx, char(sx, ctx.target), level))

    await ix.response.send_modal(Form(f"Set {ch.name}'s level", submit,
                                      level=text(f"Level (1 to {ch.cls.max_level})", default=ch.level, required=True,
                                                 max_length=2)))


# ---------------------------------------------------------------------------
# Hit points and attributes
# ---------------------------------------------------------------------------

@on_button("hp")
async def _hp(ix: discord.Interaction, ctx: Ctx) -> None:
    ch = char(ix, ctx.target)
    hp = ch.data["hp"]

    async def submit(sx: discord.Interaction, v: dict) -> None:
        c = char(sx, ctx.target)
        msgs = []
        dmg, heal = number(v, "damage", "Damage", 1, 10000), number(v, "heal", "Healing", 1, 10000)
        cur, mx = number(v, "set", "Current HP", -1000, 10000), number(v, "max", "Maximum HP", 1, 10000)
        if cur is not None or mx is not None:
            msgs.append(act.hp_set(sx, c, cur, mx))
        if dmg:
            msgs.append(act.hp_damage(sx, c, dmg))
        if heal:
            msgs.append(act.hp_heal(sx, c, heal))
        if not msgs:
            raise UserError("Fill in at least one box.")
        await refresh(sx, ctx.target, msgs[-1] if len(msgs) == 1 else "\n".join(m.split("\n")[0] for m in msgs)
                      + "\n" + act.hp_line(c))

    await ix.response.send_modal(Form(f"{ch.name}: {hp['current']}/{hp['max']} HP", submit,
                                      damage=text("Damage taken", max_length=5),
                                      heal=text("Hit points healed (up to max)", max_length=5),
                                      set=text("Set current HP to", max_length=5),
                                      max=text("Set maximum HP to", max_length=5)))


@on_button("attrs")
async def _attrs(ix: discord.Interaction, ctx: Ctx) -> None:
    ch = char(ix, ctx.target)
    e = discord.Embed(title=f"🎲 {ch.name}'s attributes", color=embeds.SHEET_COLOR,
                      description=" · ".join(f"**{a}** {ch.score(a)}" for a in rules.ATTRIBUTES)
                      + "\n\nA form holds five boxes, so Charisma has its own button.")
    t = ctx.target
    await show(ix, e, view(btn("Change STR–CON…", "attrform", t, emoji="🎲", style=PRIMARY),
                           btn("Change CHA…", "chaform", t, emoji="🎭"),
                           btn("Back", "char", t, emoji="⬅️", row=1)))


@on_button("attrform")
async def _attrform(ix: discord.Interaction, ctx: Ctx) -> None:
    ch = char(ix, ctx.target)

    async def submit(sx: discord.Interaction, v: dict) -> None:
        c = char(sx, ctx.target)
        await refresh(sx, ctx.target, act.set_attributes(sx, c, {a: number(v, a, a, 3, 18)
                                                                  for a in rules.ATTRIBUTES[:5]}))

    await ix.response.send_modal(Form(f"{ch.name}'s attributes", submit,
                                      **{a: text(a, default=ch.score(a), required=True, max_length=2)
                                         for a in rules.ATTRIBUTES[:5]}))


@on_button("chaform")
async def _chaform(ix: discord.Interaction, ctx: Ctx) -> None:
    ch = char(ix, ctx.target)

    async def submit(sx: discord.Interaction, v: dict) -> None:
        c = char(sx, ctx.target)
        await refresh(sx, ctx.target, act.set_attributes(sx, c, {"CHA": number(v, "CHA", "CHA", 3, 18)}))

    await ix.response.send_modal(Form(f"{ch.name}'s Charisma", submit,
                                      CHA=text("CHA", default=ch.score("CHA"), required=True, max_length=2)))


# ---------------------------------------------------------------------------
# Proficiencies and modifiers
# ---------------------------------------------------------------------------

def profs_screen(ch: Character):
    t = key(ch)
    held = prof_ranks.holdings(ch)
    lines = ", ".join(ch.data["proficiencies"]) or "*none*"
    e = discord.Embed(title=f"📚 {ch.name}'s proficiencies", color=embeds.SHEET_COLOR, description=lines[:4000])
    if held:
        e.add_field(name="Party-page proficiencies (with ranks)", inline=False,
                    value="\n".join(prof_ranks.describe(p, h, p) for p, h in held.items())[:1024])
    e.set_footer(text="Add a proficiency twice, or give it a rank, for more ranks. Class powers count on /party.")
    opts = [option(p, str(i)) for i, p in enumerate(ch.data["proficiencies"])][:25]
    return e, view(PanelSelect("rmprof", t, options=opts, placeholder="Remove a proficiency…") if opts else None,
                   btn("Add proficiency…", "addprof", t, emoji="➕", style=SUCCESS, row=1),
                   btn("Back", "char", t, emoji="⬅️", row=1))


@on_button("profs")
async def _profs(ix: discord.Interaction, ctx: Ctx) -> None:
    await show(ix, *profs_screen(char(ix, ctx.target)))


@on_select("rmprof")
async def _rmprof(ix: discord.Interaction, ctx: Ctx) -> None:
    ch = char(ix, ctx.target)
    i = int(ctx.values[0])
    if i >= len(ch.data["proficiencies"]):
        raise UserError("That proficiency has already changed. Try again.")
    msg = act.prof_remove(ix, ch, ch.data["proficiencies"][i])
    await show(ix, *profs_screen(ch))
    await announce(ix, msg)


@on_button("addprof")
async def _addprof(ix: discord.Interaction, ctx: Ctx) -> None:
    ch = char(ix, ctx.target)
    class_list = rules.PROFICIENCY_LISTS.get(ch.cls.key, [])

    async def submit(sx: discord.Interaction, v: dict) -> None:
        c = char(sx, ctx.target)
        name, guess = act.match_proficiency(c, v["name"])
        msg = act.prof_add(sx, c, name, number(v, "rank", "Rank", 1, 9))
        await show(sx, *profs_screen(c))
        await announce(sx, msg + (f"\n-# I {guess}." if guess else ""))

    await ix.response.send_modal(Form(
        f"Proficiency for {ch.name}", submit,
        name=text("Proficiency", required=True, max_length=80, placeholder="Healing, Weapon Focus (axes)…",
                  description=("Class list: " + ", ".join(p.split(" (")[0] for p in class_list))[:100]
                  if class_list else "Any general or class proficiency; spelling is matched to the book"),
        rank=text("Rank (blank = 1)", max_length=1)))


def mods_screen(ch: Character):
    t = key(ch)
    e = discord.Embed(title=f"🪄 {ch.name}'s modifiers", color=embeds.SHEET_COLOR, description=act.modifier_lines(ch))
    e.set_footer(text="Magic items, spells and conditions: rings of protection, bless, blinded…")
    names = sorted({m["name"] for m in ch.data.get("modifiers", [])})
    opts = [option(n, n) for n in names][:25]
    return e, view(PanelSelect("rmmod", t, options=opts, placeholder="Remove a modifier…") if opts else None,
                   btn("Add modifier…", "addmod", t, emoji="➕", style=SUCCESS, row=1),
                   btn("Back", "char", t, emoji="⬅️", row=1))


@on_button("mods")
async def _mods(ix: discord.Interaction, ctx: Ctx) -> None:
    await show(ix, *mods_screen(char(ix, ctx.target)))


@on_select("rmmod")
async def _rmmod(ix: discord.Interaction, ctx: Ctx) -> None:
    ch = char(ix, ctx.target)
    msg = act.mod_remove(ix, ch, ctx.values[0])
    await show(ix, *mods_screen(ch))
    await announce(ix, msg)


@on_button("addmod")
async def _addmod(ix: discord.Interaction, ctx: Ctx) -> None:
    ch = char(ix, ctx.target)

    async def submit(sx: discord.Interaction, v: dict) -> None:
        c = char(sx, ctx.target)
        value = number(v, "value", "Amount", -20, 20)
        if not value:
            raise UserError("Give the amount, e.g. 1 or -4.")
        msg = act.mod_add(sx, c, v["name"], (v["target"] or [""])[0], value)
        await show(sx, *mods_screen(c))
        await announce(sx, msg)

    await ix.response.send_modal(Form(
        f"Modifier for {ch.name}", submit,
        name=text("Name", required=True, max_length=60, placeholder="Ring of Protection +1"),
        target=dropdown("Applies to", [option(label, k) for k, label in MODIFIER_TARGETS.items()]),
        value=text("Amount", required=True, max_length=3, placeholder="1 or -4")))


# ---------------------------------------------------------------------------
# Path and training
# ---------------------------------------------------------------------------

@on_button("path")
async def _path(ix: discord.Interaction, ctx: Ctx) -> None:
    ch = char(ix, ctx.target)
    paths = rules.power_paths(ch.cls.key)
    if not paths:
        raise UserError(f"{ch.cls.name}s don't choose a path.")
    e = discord.Embed(title=f"🧭 {ch.name}'s path", color=embeds.SHEET_COLOR,
                      description=f"{ch.cls.name}s follow one of these; it decides which path powers they get.")
    opts = [option(p, p, default=p == ch.options.get("power_path")) for p in paths][:25]
    await show(ix, e, view(PanelSelect("setpath", ctx.target, options=opts, placeholder="Choose a path…"),
                           btn("Back", "char", ctx.target, emoji="⬅️", row=1)))


@on_select("setpath")
async def _setpath(ix: discord.Interaction, ctx: Ctx) -> None:
    ch = char(ix, ctx.target)
    await refresh(ix, ctx.target, act.set_path(ix, ch, ctx.values[0]))


ARMOR_LEVELS = ["class default", "very light", "light", "medium", "heavy"]


def training_screen(ch: Character):
    t = key(ch)
    e = discord.Embed(title=f"🎓 {ch.name}'s training", color=embeds.SHEET_COLOR,
                      description=act.training_summary(ch).split("\n", 1)[0].split(" training — ", 1)[1]
                      + f"\n{act.training_summary(ch).split(chr(10))[1]}")
    e.set_footer(text="For class powers, sigils, and Judge rulings that change what a character can use.")
    current = ch.options.get("armor_override") or "class default"
    items = [PanelSelect("trarmor", t, options=[option(f"Armor up to: {a}", a, default=a == current)
                                                for a in ARMOR_LEVELS], placeholder="Heaviest armor allowed…", row=0)]
    if ch.cls.style_choice:
        picks = rules.style_choices(ch.cls)
        chosen = ch.options.get("style_choice")
        items.append(PanelSelect("trstyle", t, row=1, placeholder="Fighting style choice…", options=[
            option(rules.style_choice_label(p), ",".join(p), default=bool(chosen) and list(p) == list(chosen))
            for p in picks][:25]))
    extra = ch.options.get("extra_weapons", [])
    if extra:
        items.append(PanelSelect("trrmweapon", t, row=2, placeholder="Remove a trained weapon…",
                                 options=[option(rules.WEAPONS[k].name, k) for k in extra][:25]))
    items += [btn("Add trained weapon…", "traddweapon", t, emoji="🗡️", row=3),
              btn("Reset to class", "trreset", t, emoji="↩️", row=3),
              btn("Back", "char", t, emoji="⬅️", row=4)]
    return e, view(*items)


async def _training_changed(ix: discord.Interaction, t: str, **kw) -> None:
    ch = char(ix, t)
    msg = act.training(ix, ch, **kw)
    await show(ix, *training_screen(ch))
    await announce(ix, msg)


@on_button("training")
async def _training(ix: discord.Interaction, ctx: Ctx) -> None:
    await show(ix, *training_screen(char(ix, ctx.target)))


@on_select("trarmor")
async def _trarmor(ix: discord.Interaction, ctx: Ctx) -> None:
    await _training_changed(ix, ctx.target, armor=ctx.values[0])


@on_select("trstyle")
async def _trstyle(ix: discord.Interaction, ctx: Ctx) -> None:
    await _training_changed(ix, ctx.target, style_choice=ctx.values[0])


@on_select("trrmweapon")
async def _trrmweapon(ix: discord.Interaction, ctx: Ctx) -> None:
    await _training_changed(ix, ctx.target, remove_weapon=ctx.values[0])


@on_button("trreset")
async def _trreset(ix: discord.Interaction, ctx: Ctx) -> None:
    await _training_changed(ix, ctx.target, reset=True)


@on_button("traddweapon")
async def _traddweapon(ix: discord.Interaction, ctx: Ctx) -> None:
    ch = char(ix, ctx.target)

    async def submit(sx: discord.Interaction, v: dict) -> None:
        await _training_changed(sx, ctx.target, add_weapon=v["weapon"])

    await ix.response.send_modal(Form(f"Trained weapon for {ch.name}", submit,
                                      weapon=text("Weapon", required=True, max_length=40,
                                                  placeholder="Sword, Composite bow, Arbalest…")))


# ---------------------------------------------------------------------------
# Details, notes, promotion, deletion, giving away
# ---------------------------------------------------------------------------

async def _after_form(ix: discord.Interaction, ch: Character) -> None:
    await refresh(ix, f"c{ch.id}")


@on_button("details")
async def _details(ix: discord.Interaction, ctx: Ctx) -> None:
    await ix.response.send_modal(EditDetailsModal(char(ix, ctx.target), on_done=_after_form))


@on_button("notes")
async def _notes(ix: discord.Interaction, ctx: Ctx) -> None:
    await ix.response.send_modal(NotesModal(char(ix, ctx.target), on_done=_after_form))


@on_button("promote")
async def _promote(ix: discord.Interaction, ctx: Ctx) -> None:
    from .home import home_screen, default_character
    ch = char(ix, ctx.target, write=False)
    msg = act.promote(ix, ch)
    if ch.data["owner_id"] == ix.user.id or is_judge(ix):
        await refresh(ix, ctx.target, msg)
    else:   # the employer's player promoted someone else's henchman: back to their own home
        await show(ix, *home_screen(ix, default_character(ix)))
        await announce(ix, msg)


@on_button("cdelete")
async def _cdelete(ix: discord.Interaction, ctx: Ctx) -> None:
    ch = char(ix, ctx.target)
    e = discord.Embed(title=f"🗑️ Delete {ch.name}?", color=embeds.MISS_COLOR,
                      description=f"**{ch.name}** ({embeds.level_label(ch)}) will be gone for good. Their animals lose "
                                  f"their owner and their henchmen their employer.")
    await show(ix, e, view(btn("Delete forever", "cdelyes", ctx.target, emoji="🗑️", style=DANGER),
                           btn("Keep", "char", ctx.target)))


@on_button("cdelyes")
async def _cdelyes(ix: discord.Interaction, ctx: Ctx) -> None:
    from .home import home_screen, default_character
    ch = char(ix, ctx.target)
    orphans, released = storage(ix).delete(ch.id)
    note = ("\n-# Their animals now have no owner: " + ", ".join(f"**{a.name}**" for a in orphans)) if orphans else ""
    if released:
        note += "\n-# Their henchmen are no longer employed: " + ", ".join(f"**{h.name}**" for h in released)
    await show(ix, *home_screen(ix, default_character(ix)))
    await announce(ix, f"🗑️ **{ch.name}** has been deleted.{note}")


@on_button("cgive")
async def _cgive(ix: discord.Interaction, ctx: Ctx) -> None:
    ch = char(ix, ctx.target)
    if not is_judge(ix):
        raise UserError("Only a Judge can reassign characters.")
    e = discord.Embed(title=f"🤝 Give {ch.name} to…", color=embeds.SHEET_COLOR,
                      description=f"Currently played by <@{ch.data['owner_id']}>.")
    await show(ix, e, view(PanelUserSelect("cgiveto", ctx.target, placeholder="Pick the player…"),
                           btn("Back", "char", ctx.target, emoji="⬅️", row=1)))


@on_select("cgiveto")
async def _cgiveto(ix: discord.Interaction, ctx: Ctx) -> None:
    ch = char(ix, ctx.target)
    player = ctx.values[0]
    if getattr(player, "bot", False):
        raise UserError("Characters can't belong to a bot.")
    await refresh(ix, ctx.target, act.give_to_player(ix, ch, player))
