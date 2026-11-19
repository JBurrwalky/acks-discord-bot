"""Animal screens: a character's animals, one animal's sheet, and its HP, barding, abilities and attacks."""
from __future__ import annotations

import discord

from acks import embeds, rules
from acks.animal import Animal, attack_label, routine_text
from acks.character import Character

from ..actions import animals as aact
from ..common import UserError, guild_id, is_judge, storage
from .base import (DANGER, PRIMARY, SUCCESS, Ctx, Form, PanelSelect, animal, announce, btn, char, checkbox,
                   checkboxes, decimal, dropdown, key, number, on_button, on_select, option, radio, show, text, view)

MATERIALS = [(f"{m.title()} (AC +{rules.BARDING[m][0]})", m) for m in rules.BARDING]


def animals_of(ix: discord.Interaction, ch: Character) -> list[Animal]:
    return storage(ix).animals_owned_by(ch.id)


# ---------------------------------------------------------------------------
# A character's animals
# ---------------------------------------------------------------------------

def party_animals(ix: discord.Interaction, ch: Character) -> list[Animal]:
    """The party's animals that this character doesn't own: anyone may load, feed, and use them."""
    from .. import party as party_cog
    p = party_cog.gather(storage(ix), guild_id(ix))
    return [a for a in p.animals if a.owner_char != ch.id]


def animals_screen(ix: discord.Interaction, ch: Character):
    t = key(ch)
    animals = animals_of(ix, ch)
    shared = party_animals(ix, ch)
    names = {c.id: c.name for c in storage(ix).list_for_guild(guild_id(ix))}
    e = discord.Embed(title=f"🐴 {ch.name}'s animals", color=embeds.SHEET_COLOR,
                      description="\n".join(embeds.animal_line(a) for a in animals)[:3000]
                      or "*No animals yet.* Click **New animal** to add a mount, pack animal, or war dog.")
    if shared:
        e.add_field(name="🐎 The party's other animals", inline=False,
                    value="\n".join(f"{embeds.animal_line(a)} · {names.get(a.owner_char, '?')}'s"
                                    for a in shared)[:1024])
        e.set_footer(text="Anyone can load, feed, and use the party's animals; only the owner or a Judge can "
                          "change their stats or delete them.")
    opts = [option(a.name, f"a{a.id}", a.data["kind"]) for a in animals[:25]]
    others = [option(a.name, f"a{a.id}", f"{a.data['kind']} · {names.get(a.owner_char, '?')}'s")
              for a in shared[:25]]
    return e, view(
        PanelSelect("openanimal", t, options=opts, placeholder="Open one of yours…", row=0) if opts else None,
        PanelSelect("openanimal", t, "party", options=others, placeholder="Open a party animal…", row=1)
        if others else None,
        btn("New animal…", "newanimal", t, emoji="➕", style=SUCCESS, row=2),
        btn("Home", "home", t, emoji="🏠", row=2))


@on_button("anims")
async def _anims(ix: discord.Interaction, ctx: Ctx) -> None:
    await show(ix, *animals_screen(ix, char(ix, ctx.target)))


@on_select("openanimal")
async def _openanimal(ix: discord.Interaction, ctx: Ctx) -> None:
    await show(ix, *animal_screen(ix, animal(ix, ctx.values[0], write="use")))


@on_button("newanimal")
async def _newanimal(ix: discord.Interaction, ctx: Ctx) -> None:
    ch = char(ix, ctx.target)
    presets = [option(p.name, p.key, f"{p.speed}' · carries {p.normal_load} st") for p in rules.ANIMAL_PRESETS.values()]

    async def submit(sx: discord.Interaction, v: dict) -> None:
        owner = char(sx, ctx.target)
        preset = (v["preset"] or [None])[0]
        speed = load = None
        if not preset:
            nums = [n for n in v["custom"].replace(",", " ").split() if n]
            if len(nums) != 2:
                raise UserError("Pick a book animal, or give its speed and normal load, e.g. `120, 20`.")
            speed = number({"s": nums[0]}, "s", "Speed", 0, 2000)
            load = decimal({"n": nums[1]}, "n", "Normal load", 0, 100000)
        a, msg = aact.create(sx, v["name"], preset, v["war"], speed=speed, normal_load=load, owner=f"#{owner.id}")
        await show(sx, *animal_screen(sx, a))
        await announce(sx, f"{msg} Owned by **{owner.name}**.", embed=embeds.animal_embed(a, owner.name))

    await ix.response.send_modal(Form(
        f"New animal for {ch.name}", submit,
        name=text("Name (unique in this server)", required=True, max_length=60),
        preset=dropdown("Book animal", presets, required=False, placeholder="Mule, riding horse, war dog…",
                        description="Fills in its stats from the books"),
        war=checkbox("Trained for war", False, "+2 morale (and an extra hoof attack for horses)"),
        custom=text("Not a book animal? Speed, normal load", max_length=20, placeholder="e.g. 120, 20")))


# ---------------------------------------------------------------------------
# One animal
# ---------------------------------------------------------------------------

def animal_screen(ix: discord.Interaction, a: Animal):
    t = key(a)
    store = storage(ix)
    worn = a.data.get("barding")
    manage = aact.can_manage(ix, a)   # anyone may use it; only its owner's player or a Judge changes it
    owner = store.get(a.owner_char) if a.owner_char is not None else None
    back = btn("Owner's animals", "anims", f"c{owner.id}", emoji="⬅️", row=3) \
        if owner and (owner.data["owner_id"] == ix.user.id or is_judge(ix)) else btn("Home", "home", emoji="🏠", row=3)
    return embeds.animal_embed(a, aact.owner_name(store, a)), view(
        btn("Hit points…", "ahp", t, emoji="❤️", row=0),
        btn("Feed a day", "feed", t, emoji="🌾", row=0),
        btn("Gear", "inv", t, 0, emoji="🎒", style=PRIMARY, row=0),
        btn("Add barding…", "barding", t, emoji="🛡️", row=0),
        btn("Take off barding", "bardoff", t, emoji="🧺", row=0) if worn else None,
        btn("Attack roll…", "aattack", t, emoji="🎯", row=1),
        btn("Attacks", "routine", t, emoji="⚔️", row=1),
        btn("Abilities", "abilities", t, emoji="✨", row=1),
        btn("Edit…", "aedit", t, emoji="📝", row=2) if manage else None,
        btn("Speed & loads…", "aloads", t, emoji="📏", row=2) if manage else None,
        btn("Owner…", "aowner", t, emoji="👤", row=2) if manage else None,
        btn("Delete…", "adelete", t, emoji="🗑️", style=DANGER, row=2) if manage else None,
        back)


@on_button("animal")
async def _animal(ix: discord.Interaction, ctx: Ctx) -> None:
    await show(ix, *animal_screen(ix, animal(ix, ctx.target, write="use")))


async def refresh(ix: discord.Interaction, t: str, msg: str | None = None, embed: discord.Embed | None = None) -> None:
    await show(ix, *animal_screen(ix, animal(ix, t, write="use")))
    if msg or embed:
        await announce(ix, msg, embed=embed)


@on_button("ahp")
async def _ahp(ix: discord.Interaction, ctx: Ctx) -> None:
    a = animal(ix, ctx.target, write="use")
    hp = a.data["hp"]

    async def submit(sx: discord.Interaction, v: dict) -> None:
        msg = aact.set_hp(sx, animal(sx, ctx.target, write="use"), number(v, "damage", "Damage", 1, 2000),
                          number(v, "heal", "Healing", 1, 2000), number(v, "set", "Current HP", 0, 2000),
                          number(v, "max", "Maximum HP", 1, 2000))
        await refresh(sx, ctx.target, msg)

    await ix.response.send_modal(Form(f"{a.name}: {hp['current']}/{hp['max']} HP", submit,
                                      damage=text("Damage taken", max_length=5),
                                      heal=text("Hit points healed", max_length=5),
                                      set=text("Set current HP to", max_length=5),
                                      max=text("Set maximum HP to", max_length=5)))


@on_button("barding")
async def _barding(ix: discord.Interaction, ctx: Ctx) -> None:
    a = animal(ix, ctx.target, write="use")

    async def submit(sx: discord.Interaction, v: dict) -> None:
        opts = set(v["opts"])
        msg = aact.add_barding(sx, animal(sx, ctx.target, write="use"), v["material"] or "leather", "half" in opts,
                               "spiked" in opts, number(v, "magic", "Magic bonus", 0, 5, 0), "equip" in opts)
        await refresh(sx, ctx.target, msg)

    await ix.response.send_modal(Form(
        f"Barding for {a.name} ({a.data.get('size', 'large')})", submit,
        material=radio("Material", MATERIALS, "leather"),
        opts=checkboxes("Options", [("Put it on now", "equip"), ("Half barding (half weight; no AC when flanked)",
                                                                  "half"), ("Spiked (+1 damage per die)", "spiked")],
                        defaults=("equip",)),
        magic=text("Magic bonus", default=0, max_length=1)))


@on_button("aattack")
async def _aattack(ix: discord.Interaction, ctx: Ctx) -> None:
    a = animal(ix, ctx.target, write="use")
    if not a.attacks():
        raise UserError(f"**{a.name}** has no attacks yet. Add them under **Attacks**.")
    opts = [option("Whole routine", "all", routine_text(a.attacks())[:100], default=True)] + \
        [option(f"{'or ' if at.get('alt') else ''}{attack_label(at)} {at['damage']}", str(i))
         for i, at in enumerate(a.attacks())][:24]

    async def submit(sx: discord.Interaction, v: dict) -> None:
        x = animal(sx, ctx.target, write="use")
        ac = number(v, "ac", "Target AC", -10, 30)
        if ac is None:
            raise UserError("What's the target's AC?")
        which = (v["which"] or ["all"])[0]
        e = aact.attack(x, ac, None if which == "all" else int(which), number(v, "sit", "Modifier", -20, 20, 0))
        await announce(sx, embed=e)

    await ix.response.send_modal(Form(f"{a.name} attacks", submit,
                                      ac=text("Target's AC", required=True, max_length=3),
                                      which=dropdown("Attack", opts),
                                      sit=text("Situational modifier", default=0, max_length=3)))


@on_button("aedit")
async def _aedit(ix: discord.Interaction, ctx: Ctx) -> None:
    a = animal(ix, ctx.target)
    d = a.data

    async def submit(sx: discord.Interaction, v: dict) -> None:
        x = animal(sx, ctx.target)
        if v["name"] and v["name"] != x.name:
            x.data["name"] = aact.check_name(storage(sx), x.data["guild_id"], v["name"], except_id=x.id)
        aact.apply_stats(sx, x, kind=v["kind"] or None, hd=v["hd"] or None, ac=number(v, "ac", "AC", -5, 30),
                         morale=number(v, "morale", "Morale", -6, 6))
        aact.save_animal(sx, x)
        await refresh(sx, ctx.target, f"📝 Updated **{x.name}**.")

    await ix.response.send_modal(Form(f"Edit {a.name}", submit,
                                      name=text("Name", default=a.name, required=True, max_length=60),
                                      kind=text("Kind", default=d["kind"], max_length=60),
                                      hd=text("Hit Dice", default=d["hd"], max_length=10, placeholder="2, 1/2, 3+1"),
                                      ac=text("Natural AC (before barding)", default=d["ac"], max_length=3),
                                      morale=text("Morale", default=d.get("morale", 0), max_length=3)))


@on_button("aloads")
async def _aloads(ix: discord.Interaction, ctx: Ctx) -> None:
    a = animal(ix, ctx.target)
    d = a.data

    async def submit(sx: discord.Interaction, v: dict) -> None:
        x = animal(sx, ctx.target)
        aact.apply_stats(sx, x, speed=number(v, "speed", "Speed", 0, 2000),
                         normal_load=decimal(v, "normal", "Normal load", 0, 100000),
                         max_load=decimal(v, "max", "Maximum load", 0, 100000),
                         food=decimal(v, "food", "Food", 0, 1000), water=decimal(v, "water", "Water", 0, 1000))
        aact.save_animal(sx, x)
        await refresh(sx, ctx.target, f"📏 Updated **{x.name}**'s speed and loads.\n{aact.status(x)}")

    await ix.response.send_modal(Form(f"{a.name}: speed and loads", submit,
                                      speed=text("Speed (feet per turn)", default=d["speed"], max_length=5),
                                      normal=text("Normal load (stone)", default=d["normal_load"], max_length=10),
                                      max=text("Maximum load (stone)", default=d["max_load"], max_length=10),
                                      food=text("Food per day (stone)", default=d.get("food", ""), max_length=10),
                                      water=text("Water per day (stone)", default=d.get("water", ""), max_length=10)))


@on_button("aowner")
async def _aowner(ix: discord.Interaction, ctx: Ctx) -> None:
    a = animal(ix, ctx.target)
    store, gid = storage(ix), guild_id(ix)
    pool = store.list_for_guild(gid) if is_judge(ix) else store.list_for_user(gid, ix.user.id)
    opts = [option("No owner", "none", default=a.owner_char is None)] + \
        [option(c.name, f"c{c.id}", embeds.level_label(c), default=c.id == a.owner_char) for c in pool][:24]
    e = discord.Embed(title=f"👤 Who owns {a.name}?", color=embeds.SHEET_COLOR,
                      description="The owner lists it on their Inventory page, and their player can change it.")
    await show(ix, e, view(PanelSelect("setowner", ctx.target, options=opts, placeholder="Pick the owner…"),
                           btn("Back", "animal", ctx.target, emoji="⬅️", row=1)))


@on_select("setowner")
async def _setowner(ix: discord.Interaction, ctx: Ctx) -> None:
    a = animal(ix, ctx.target)
    pick = ctx.values[0]
    if pick == "none":
        a.data["owner_char"] = None
        msg = f"👤 **{a.name}** no longer has an owner."
    else:
        owner = char(ix, pick)   # must be allowed to change the new owner too
        a.data["owner_char"] = owner.id
        msg = f"👤 **{a.name}** now belongs to **{owner.name}**."
    aact.save_animal(ix, a)
    await refresh(ix, ctx.target, msg)


@on_button("adelete")
async def _adelete(ix: discord.Interaction, ctx: Ctx) -> None:
    a = animal(ix, ctx.target)
    e = discord.Embed(title=f"🗑️ Delete {a.name}?", color=embeds.MISS_COLOR,
                      description=f"**{a.name}** ({a.data['kind']}) and everything it carries will be gone for good.")
    await show(ix, e, view(btn("Delete forever", "adelyes", ctx.target, emoji="🗑️", style=DANGER),
                           btn("Keep", "animal", ctx.target)))


@on_button("adelyes")
async def _adelyes(ix: discord.Interaction, ctx: Ctx) -> None:
    a = animal(ix, ctx.target)
    owner = a.owner_char
    storage(ix).delete_animal(a.id)
    ch = storage(ix).get(owner) if owner is not None else None
    if ch:
        await show(ix, *animals_screen(ix, ch))
    else:
        await show(ix, discord.Embed(title="Deleted", color=embeds.SHEET_COLOR), view(btn("Home", "home", emoji="🏠")))
    await announce(ix, f"🗑️ **{a.name}** has been deleted.")


# ---------------------------------------------------------------------------
# Abilities and attacks
# ---------------------------------------------------------------------------

def abilities_screen(a: Animal, manage: bool = True):
    t = key(a)
    abilities = a.data["abilities"]
    e = discord.Embed(title=f"✨ {a.name}'s abilities", color=embeds.SHEET_COLOR,
                      description="\n".join(f"{i}. {x}" for i, x in enumerate(abilities, 1))[:4000] or "*None yet.*")
    opts = [option(f"{i}. {x}", str(i)) for i, x in enumerate(abilities, 1)][:25]
    return e, view(PanelSelect("rmability", t, options=opts, placeholder="Remove an ability…")
                   if opts and manage else None,
                   btn("Add ability…", "addability", t, emoji="➕", style=SUCCESS, row=1) if manage else None,
                   btn("Back", "animal", t, emoji="⬅️", row=1))


@on_button("abilities")
async def _abilities(ix: discord.Interaction, ctx: Ctx) -> None:
    a = animal(ix, ctx.target, write="use")
    await show(ix, *abilities_screen(a, aact.can_manage(ix, a)))


@on_select("rmability")
async def _rmability(ix: discord.Interaction, ctx: Ctx) -> None:
    a = animal(ix, ctx.target)
    msg = aact.ability_remove(ix, a, ctx.values[0])
    await show(ix, *abilities_screen(a))
    await announce(ix, msg)


@on_button("addability")
async def _addability(ix: discord.Interaction, ctx: Ctx) -> None:
    a = animal(ix, ctx.target)

    async def submit(sx: discord.Interaction, v: dict) -> None:
        x = animal(sx, ctx.target)
        msg = aact.ability_add(sx, x, v["text"])
        await show(sx, *abilities_screen(x))
        await announce(sx, msg)

    await ix.response.send_modal(Form(f"Ability for {a.name}", submit,
                                      text=text("Ability", required=True, paragraph=True, max_length=300,
                                                placeholder="Night vision; Trained for war…")))


def routine_screen(a: Animal, manage: bool = True):
    t = key(a)
    e = discord.Embed(title=f"⚔️ {a.name}'s attacks", color=embeds.SHEET_COLOR,
                      description=routine_text(a.attacks()) if a.attacks() else "*No attacks yet.*")
    e.set_footer(text="Alternatives ('or trample') are made instead of the routine, when picked in an attack roll.")
    opts = [option(f"{'or ' if at.get('alt') else ''}{attack_label(at)} {at['damage']}", str(i))
            for i, at in enumerate(a.attacks(), 1)][:25]
    return e, view(PanelSelect("rmattack", t, options=opts, placeholder="Remove an attack…")
                   if opts and manage else None,
                   btn("Add attack…", "addattack", t, emoji="➕", style=SUCCESS, row=1) if manage else None,
                   btn("Back", "animal", t, emoji="⬅️", row=1))


@on_button("routine")
async def _routine(ix: discord.Interaction, ctx: Ctx) -> None:
    a = animal(ix, ctx.target, write="use")
    await show(ix, *routine_screen(a, aact.can_manage(ix, a)))


@on_select("rmattack")
async def _rmattack(ix: discord.Interaction, ctx: Ctx) -> None:
    a = animal(ix, ctx.target)
    msg = aact.routine_remove(ix, a, ctx.values[0])
    await show(ix, *routine_screen(a))
    await announce(ix, msg)


@on_button("addattack")
async def _addattack(ix: discord.Interaction, ctx: Ctx) -> None:
    a = animal(ix, ctx.target)

    async def submit(sx: discord.Interaction, v: dict) -> None:
        x = animal(sx, ctx.target)
        msg = aact.routine_add(sx, x, v["name"], v["damage"], number(v, "count", "Times per round", 1, 10, 1),
                               v["alt"])
        await show(sx, *routine_screen(x))
        await announce(sx, msg)

    await ix.response.send_modal(Form(f"Attack for {a.name}", submit,
                                      name=text("Attack", required=True, max_length=40, placeholder="hoof, bite…"),
                                      damage=text("Damage", required=True, max_length=20, placeholder="1d6 or 1d4+1"),
                                      count=text("Times per round", default=1, max_length=2),
                                      alt=checkbox("Alternative", False, "Made instead of the routine, e.g. trample")))
