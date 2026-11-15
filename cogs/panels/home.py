"""The home screen of /menu, the character sheet viewer, and launching the creation wizard and party stats."""
from __future__ import annotations

import discord

from acks import embeds, supplies
from acks.character import Character

from .. import party as party_cog
from ..actions import inventory as inv
from ..actions import upkeep
from ..common import UserError, guild_id, is_judge, page_embed, sheet_view, storage
from ..wizard import CreationWizard
from .base import PRIMARY, SUCCESS, Ctx, announce, btn, char, on_button, on_select, option, PanelSelect, show, view

FOOTER = "Only you can see this menu. What you do here is posted in the channel, like the slash commands."


def can_write(ix: discord.Interaction, ch: Character) -> bool:
    return ch.data["owner_id"] == ix.user.id or is_judge(ix)


def default_character(ix: discord.Interaction) -> Character | None:
    store, gid = storage(ix), guild_id(ix)
    ch = store.get_active(gid, ix.user.id)
    if ch:
        return ch
    mine = store.list_for_user(gid, ix.user.id)
    return mine[0] if mine else None


def home_target(ix: discord.Interaction, target: str) -> Character | None:
    return char(ix, target) if target else default_character(ix)


def switcher(ix: discord.Interaction, ch: Character | None) -> PanelSelect | None:
    store, gid = storage(ix), guild_id(ix)
    mine = store.list_for_user(gid, ix.user.id)
    active = store.get_active(gid, ix.user.id)
    pool = list(mine)
    if ch and ch.id not in {c.id for c in pool}:
        pool.insert(0, ch)
    if len(pool) < 2:
        return None
    opts = [option(c.name, f"c{c.id}", f"{embeds.level_label(c)}"
                   + (", henchman" if c.employer_id else "")
                   + (" · other player" if c.data["owner_id"] != ix.user.id else ""),
                   emoji="⭐" if active and c.id == active.id else None,
                   default=bool(ch and c.id == ch.id)) for c in pool[:25]]
    return PanelSelect("pick", options=opts, placeholder="Switch character…", row=0)


def home_embed(ix: discord.Interaction, ch: Character) -> discord.Embed:
    store = storage(ix)
    e = discord.Embed(title=f"🧭 {ch.name}", color=embeds.SHEET_COLOR)
    lines = [f"*{embeds.level_label(ch)}*"]
    if ch.employer_id:
        employer = store.get(ch.employer_id)
        lines.append(embeds.henchman_line(employer.name if employer else None))
    if ch.data["owner_id"] != ix.user.id:
        lines.append(f"Played by <@{ch.data['owner_id']}> (you're changing it as a Judge)")
    active = store.get_active(guild_id(ix), ix.user.id)
    if active and active.id == ch.id:
        lines.append("⭐ Your active character (slash commands act on it)")
    e.description = "\n".join(lines)
    e.add_field(name="❤️ Hit points", value=upkeep.hp_line(ch), inline=False)
    e.add_field(name="🛡️ Combat", value=f"AC **{ch.ac()}** · attack throw **{ch.attack_throw()}+**\n"
                                       f"-# {inv.equip_summary(ch)}", inline=False)
    e.add_field(name="💰 Purse", value=inv.purse_line(ch), inline=False)
    nxt = ch.xp_for_next()
    xp_text = f"{int(ch.data['xp']):,}" + (f" / {nxt:,}" if nxt else " (max level)")
    if ch.can_level():
        xp_text += "\n⬆️ **Ready to level up!**"
    e.add_field(name="✨ Experience", value=xp_text, inline=True)
    e.add_field(name="🍞 Rations", value=f"{supplies.ration_days(ch)} day(s)", inline=True)
    e.add_field(name="🎒 Load", value=inv.status_line(ch).removeprefix("-# "), inline=False)
    e.set_footer(text=FOOTER)
    return e


def home_screen(ix: discord.Interaction, ch: Character | None) -> tuple[discord.Embed, discord.ui.View]:
    judge = is_judge(ix)
    if ch is None:
        e = discord.Embed(title="🧭 ACKS II menu", color=embeds.SHEET_COLOR,
                          description="You don't have a character in this server yet. "
                                      "Click **New character** to make one, step by step.")
        e.set_footer(text=FOOTER)
        return e, view(btn("New character", "newchar", emoji="✨", style=SUCCESS),
                       btn("Party", "party", emoji="👥"),
                       btn("Judge tools", "judge", emoji="⚖️") if judge else None)
    t = f"c{ch.id}"
    store = storage(ix)
    active = store.get_active(guild_id(ix), ix.user.id)
    own = ch.data["owner_id"] == ix.user.id
    return home_embed(ix, ch), view(
        switcher(ix, ch),
        btn("Sheet", "sheet", t, "sheet", emoji="📜", row=1),
        btn("Inventory", "inv", t, 0, emoji="🎒", row=1),
        btn("Money", "money", t, emoji="💰", row=1),
        btn("Character", "char", t, emoji="🧙", row=1),
        btn("Animals", "anims", t, emoji="🐴", row=1),
        btn("Combat & rolls", "combat", t, emoji="⚔️", row=2),
        btn("Party", "party", emoji="👥", row=2),
        btn("New character", "newchar", emoji="✨", row=2),
        btn("Make active", "active", t, emoji="⭐", row=2) if own and not (active and active.id == ch.id) else None,
        btn("Judge tools", "judge", emoji="⚖️", row=3) if judge else None,
        btn("Refresh", "home", t, emoji="🔄", row=3),
    )


async def open_home(ix: discord.Interaction, ch: Character | None) -> None:
    e, v = home_screen(ix, ch)
    await show(ix, e, v)


@on_button("home")
async def _home(ix: discord.Interaction, ctx: Ctx) -> None:
    await open_home(ix, home_target(ix, ctx.target))


@on_select("pick")
async def _pick(ix: discord.Interaction, ctx: Ctx) -> None:
    await open_home(ix, char(ix, ctx.values[0]))


@on_button("active")
async def _active(ix: discord.Interaction, ctx: Ctx) -> None:
    ch = char(ix, ctx.target)
    upkeep.set_active(ix, ch)
    await open_home(ix, ch)


# ---------------------------------------------------------------------------
# Sheet pages
# ---------------------------------------------------------------------------

SHEET_PAGES = {"sheet": ("Sheet", "📜"), "inventory": ("Inventory", "🎒"), "notes": ("Notes", "📖"),
               "powers": ("Powers", "✨")}


def sheet_page_embed(ix: discord.Interaction, ch: Character, page: str) -> discord.Embed:
    if page == "powers":
        return embeds.powers_embed(ch)
    return page_embed(ch, page if page in SHEET_PAGES else "sheet", ix.guild, storage(ix))


def sheet_screen(ix: discord.Interaction, ch: Character, page: str) -> tuple[discord.Embed, discord.ui.View]:
    t = f"c{ch.id}"
    buttons = [btn(label, "sheet", t, p, emoji=emoji, style=PRIMARY if p == page else discord.ButtonStyle.secondary)
               for p, (label, emoji) in SHEET_PAGES.items()]
    return sheet_page_embed(ix, ch, page), view(
        *buttons,
        btn("Show in channel", "post", t, page, emoji="📢", row=1),
        btn("Home", "home", t, emoji="🏠", row=1) if can_write(ix, ch) else None)


@on_button("sheet")
async def _sheet(ix: discord.Interaction, ctx: Ctx) -> None:
    ch = char(ix, ctx.target, write=False)
    e, v = sheet_screen(ix, ch, ctx.arg or "sheet")
    await show(ix, e, v)


@on_button("post")
async def _post(ix: discord.Interaction, ctx: Ctx) -> None:
    ch = char(ix, ctx.target, write=False)
    page = ctx.arg if ctx.arg in SHEET_PAGES else "sheet"
    e = sheet_page_embed(ix, ch, page)
    if page == "powers":
        await announce(ix, embed=e)
    else:
        await announce(ix, embed=e, view=sheet_view(ch, page))


# ---------------------------------------------------------------------------
# New character, party
# ---------------------------------------------------------------------------

@on_button("newchar")
async def _newchar(ix: discord.Interaction, ctx: Ctx) -> None:
    store, gid = storage(ix), guild_id(ix)
    employers = store.list_for_guild(gid) if is_judge(ix) else store.list_for_user(gid, ix.user.id)
    wiz = CreationWizard(ix.user, gid, employers)
    await ix.response.send_message(embed=wiz.embed(), view=wiz, ephemeral=True)
    wiz.message = await ix.original_response()


@on_button("party")
async def _party(ix: discord.Interaction, ctx: Ctx) -> None:
    gid = guild_id(ix)
    p = party_cog.gather(storage(ix), gid)
    if not p.characters:
        raise UserError("Nobody is in the party yet: the party is every player's active character, their "
                        "henchmen, and their animals.")
    await ix.response.send_message(embed=party_cog.page_embed(p, "roster"), view=party_cog.PartyView(gid, "roster"),
                                   ephemeral=True)
