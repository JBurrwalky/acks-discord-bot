"""Judge tools: open anyone's character or animal, award XP and damage to several at once, run encounters,
and post the table panel. Every click re-checks that the clicker is a Judge."""
from __future__ import annotations

import discord

from acks import embeds
from acks import encounter as enc_rules
from acks.animal import Animal

from .. import encounter as enc
from .. import party as party_cog
from ..actions import animals as aact
from ..actions import upkeep
from ..common import UserError, guild_id, is_judge, resolve_character, storage
from .base import (DANGER, PRIMARY, SUCCESS, Ctx, Form, PanelSelect, announce, btn, checkbox, dropdown, number,
                   on_button, on_select, option, paged, radio, show, text, view)


def require_judge(ix: discord.Interaction) -> None:
    if not is_judge(ix):
        raise UserError("Judge tools are for Judges only (the Judge role, or Manage Server permission).")


def player_name(ix: discord.Interaction, user_id: int) -> str:
    member = ix.guild.get_member(user_id) if ix.guild else None
    return member.display_name if member else "a player"


def _pages(arg: str) -> tuple[int, int]:
    a, _, b = arg.partition(".")
    return (int(a) if a.isdigit() else 0), (int(b) if b.isdigit() else 0)


def judge_screen(ix: discord.Interaction, cpage: int = 0, apage: int = 0):
    store, gid = storage(ix), guild_id(ix)
    chars = store.list_for_guild(gid)
    animals = store.animals_for_guild(gid)
    names = {c.id: c.name for c in chars}
    p = party_cog.gather(store, gid)
    try:
        e_state = store.get_encounter(gid, ix.channel_id) if ix.channel_id else None
    except Exception:   # noqa: BLE001
        e_state = None
    e = discord.Embed(title="⚖️ Judge tools", color=embeds.SHEET_COLOR)
    e.description = (f"**{len(p.pcs)}** player characters, **{len(p.characters) - len(p.pcs)}** henchmen and "
                     f"**{len(p.animals)}** animals in the party · {len(chars)} characters and {len(animals)} "
                     f"animals in this server.\n"
                     + (f"⚔️ Encounter in this channel: round {e_state['round']}, {len(e_state['combatants'])} "
                        f"entries." if e_state else "No encounter running in this channel."))
    e.set_footer(text="Open anyone's character or animal to change it as the Judge.")
    copts = [option(c.name, f"c{c.id}", f"{embeds.level_label(c)}"
                    + (f", henchman of {names.get(c.employer_id, '?')}" if c.employer_id else "")
                    + f" · {player_name(ix, c.data['owner_id'])}")
             for c in chars]
    aopts = [option(a.name, f"a{a.id}", f"{a.data['kind']}" + (f" · {names[a.owner_char]}"
                                                                  if a.owner_char in names else ""))
             for a in animals]
    cshown, cpage, cpages = paged(copts, cpage)
    ashown, apage, apages = paged(aopts, apage)
    nav = []
    if cpages > 1:
        nav += [btn("Characters", "judge", "", f"{cpage - 1}.{apage}", emoji="◀️", row=4, disabled=cpage == 0),
                btn("Characters", "judge", "", f"{cpage + 1}.{apage}", emoji="▶️", row=4,
                    disabled=cpage >= cpages - 1)]
    if apages > 1:
        nav += [btn("Animals", "judge", "", f"{cpage}.{apage - 1}", emoji="◀️", row=4, disabled=apage == 0),
                btn("Animals", "judge", "", f"{cpage}.{apage + 1}", emoji="▶️", row=4, disabled=apage >= apages - 1)]
    return e, view(
        PanelSelect("jchar", options=cshown, placeholder=f"Open a character… ({len(chars)})", row=0) if cshown else None,
        PanelSelect("janimal", options=ashown, placeholder=f"Open an animal… ({len(animals)})", row=1)
        if ashown else None,
        btn("Award XP…", "jxp", emoji="✨", style=SUCCESS, row=2),
        btn("Damage or heal…", "jhp", emoji="🩸", row=2),
        btn("Party", "party", emoji="👥", row=2),
        btn("Post table panel here", "jtable", emoji="📌", row=2),
        btn("My home", "home", emoji="🏠", row=2),
        btn("Start encounter", "jencstart", emoji="⚔️", style=PRIMARY, row=3),
        btn("Post roster", "jencshow", emoji="📋", row=3, disabled=not e_state),
        btn("Next round", "jencround", emoji="🎲", row=3, disabled=not e_state),
        btn("End encounter", "jencend", emoji="🏁", style=DANGER, row=3, disabled=not e_state),
        btn("Party surprise…", "surprise", emoji="😮", row=3),
        *nav)


@on_button("judge")
async def _judge(ix: discord.Interaction, ctx: Ctx) -> None:
    require_judge(ix)
    await show(ix, *judge_screen(ix, *_pages(ctx.arg)))


@on_select("jchar")
async def _jchar(ix: discord.Interaction, ctx: Ctx) -> None:
    from .home import open_home
    require_judge(ix)
    await open_home(ix, resolve_character(ix, f"#{ctx.values[0][1:]}"))


@on_select("janimal")
async def _janimal(ix: discord.Interaction, ctx: Ctx) -> None:
    from .animals import animal_screen
    require_judge(ix)
    await show(ix, *animal_screen(ix, aact.resolve_animal(ix, f"#{ctx.values[0][1:]}")))


def _who_options(ix: discord.Interaction, with_animals: bool) -> list[discord.SelectOption]:
    """The party first (pre-ticked), then everyone else, 25 at most."""
    store, gid = storage(ix), guild_id(ix)
    p = party_cog.gather(store, gid)
    in_party = {f"c{c.id}" for c in p.characters} | {f"a{a.id}" for a in p.animals}
    pool: list = [*p.characters, *(p.animals if with_animals else [])]
    pool += [c for c in store.list_for_guild(gid) if f"c{c.id}" not in in_party]
    if with_animals:
        pool += [a for a in store.animals_for_guild(gid) if f"a{a.id}" not in in_party]
    out = []
    for x in pool[:25]:
        k = f"a{x.id}" if isinstance(x, Animal) else f"c{x.id}"
        out.append(option(x.name, k, x.data["kind"] if isinstance(x, Animal) else embeds.level_label(x),
                          emoji="🐴" if isinstance(x, Animal) else "🧙", default=k in in_party))
    return out


@on_button("jxp")
async def _jxp(ix: discord.Interaction, ctx: Ctx) -> None:
    require_judge(ix)
    opts = _who_options(ix, with_animals=False)
    if not opts:
        raise UserError("There are no characters yet.")

    async def submit(sx: discord.Interaction, v: dict) -> None:
        require_judge(sx)
        amount = number(v, "amount", "XP", -10_000_000, 10_000_000)
        if not amount:
            raise UserError("How much XP?")
        if not v["who"]:
            raise UserError("Tick at least one character.")
        lines = [upkeep.xp(sx, resolve_character(sx, f"#{k[1:]}"), amount, v["bonus"]) for k in v["who"]]
        await show(sx, *judge_screen(sx))
        await announce(sx, f"✨ **XP award: {amount:,} each**\n" + "\n".join(lines))

    await ix.response.send_modal(Form("Award XP", submit,
                                      who=dropdown("Who gets it (party pre-ticked)", opts, multiple=True),
                                      amount=text("XP each (negative to remove)", required=True, max_length=9),
                                      bonus=checkbox("Apply each one's XP bonus", True)))


@on_button("jhp")
async def _jhp(ix: discord.Interaction, ctx: Ctx) -> None:
    require_judge(ix)
    opts = _who_options(ix, with_animals=True)
    for o in opts:
        o.default = False
    if not opts:
        raise UserError("There's nobody to hurt or heal yet.")

    async def submit(sx: discord.Interaction, v: dict) -> None:
        require_judge(sx)
        amount = number(v, "amount", "Amount", 1, 10000)
        if not amount:
            raise UserError("How many hit points?")
        heal = v["kind"] == "heal"
        lines = []
        for k in v["who"]:
            if k.startswith("a"):
                a = aact.resolve_animal(sx, f"#{k[1:]}")
                lines.append(aact.set_hp(sx, a, heal=amount) if heal else aact.set_hp(sx, a, damage=amount))
            else:
                c = resolve_character(sx, f"#{k[1:]}")
                lines.append(upkeep.hp_heal(sx, c, amount) if heal else upkeep.hp_damage(sx, c, amount))
        await show(sx, *judge_screen(sx))
        await announce(sx, "\n".join(lines)[:2000])

    await ix.response.send_modal(Form("Damage or heal", submit,
                                      who=dropdown("Who", opts, multiple=True),
                                      kind=radio("What", [("Damage", "damage"), ("Heal", "heal")], "damage"),
                                      amount=text("Hit points (each)", required=True, max_length=5)))


@on_button("jtable")
async def _jtable(ix: discord.Interaction, ctx: Ctx) -> None:
    from .table import table_message
    require_judge(ix)
    if ix.channel is None:
        raise UserError("I can't post in this channel.")
    e, v = table_message()
    await ix.channel.send(embed=e, view=v)
    await show(ix, *judge_screen(ix))


# ---------------------------------------------------------------------------
# Encounters (the roster message itself has Next round / Add / Remove / End buttons too)
# ---------------------------------------------------------------------------

@on_button("jencstart")
async def _jencstart(ix: discord.Interaction, ctx: Ctx) -> None:
    require_judge(ix)
    wiz = enc.EncounterWizard(ix)
    await ix.response.send_message(embed=wiz.embed(), view=wiz, ephemeral=True)


@on_button("jencshow")
async def _jencshow(ix: discord.Interaction, ctx: Ctx) -> None:
    require_judge(ix)
    await enc.post_roster(ix, enc.load(ix))


@on_button("jencround")
async def _jencround(ix: discord.Interaction, ctx: Ctx) -> None:
    require_judge(ix)
    state = enc.load(ix)
    enc.check_manager(ix, state)
    enc_rules.roll_round(state, enc.char_lookup(ix))
    enc.save(ix, state)
    await enc.post_roster(ix, state)


@on_button("jencend")
async def _jencend(ix: discord.Interaction, ctx: Ctx) -> None:
    require_judge(ix)
    state = enc.load(ix)
    enc.check_manager(ix, state)
    await ix.response.send_message(
        f"End this encounter and delete its roster ({len(state['combatants'])} entries, round {state['round']})?",
        view=enc.ConfirmEnd(), ephemeral=True)
