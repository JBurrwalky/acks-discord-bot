"""Right-click menus on a member (Apps → …): view their sheet, give them an item, see their animals, and (for
Judges) manage their character."""
from __future__ import annotations

import discord

from acks import embeds
from acks.character import Character

from ..common import UserError, give, guild_id, storage
from .base import Ctx, Form, PanelSelect, announce, char, number, on_select, option, show, text, view
from .home import default_character, open_home, sheet_screen
from .inventory import item_label
from .judge import require_judge


def their_character(ix: discord.Interaction, member: discord.abc.User) -> Character:
    store, gid = storage(ix), guild_id(ix)
    ch = store.get_active(gid, member.id)
    if ch is None:
        theirs = store.list_for_user(gid, member.id)
        if not theirs:
            raise UserError(f"{member.display_name} has no character in this server.")
        ch = theirs[0]
    return ch


async def view_sheet(ix: discord.Interaction, member: discord.Member) -> None:
    await show(ix, *sheet_screen(ix, their_character(ix, member), "sheet"))


async def give_item_to(ix: discord.Interaction, member: discord.Member) -> None:
    receiver = their_character(ix, member)
    giver = default_character(ix)
    if giver is None:
        raise UserError("You don't have a character to give from. Make one with `/create` or `/menu`.")
    if giver.id == receiver.id:
        raise UserError("That's your own character.")
    items = sorted(giver.items(), key=lambda i: i["name"].casefold())
    if not items:
        raise UserError(f"**{giver.name}** isn't carrying anything.")
    opts = [option(item_label(giver, it), str(it["id"]), f"#{it['id']} · {it['kind']}") for it in items[:25]]
    e = discord.Embed(title=f"🎁 {giver.name} gives to {receiver.name}", color=embeds.SHEET_COLOR,
                      description="Pick the item; you'll be asked how many."
                      + ("\n-# Only the first 25 items are listed; use `/menu` → Inventory for the rest."
                         if len(items) > 25 else ""))
    await show(ix, e, view(PanelSelect("ctxgive", f"c{giver.id}", receiver.id, options=opts,
                                       placeholder="Item to give…")))


@on_select("ctxgive")
async def _ctxgive(ix: discord.Interaction, ctx: Ctx) -> None:
    giver = char(ix, ctx.target)
    it = giver.item(int(ctx.values[0]))
    if it is None:
        raise UserError(f"**{giver.name}** isn't carrying that any more.")
    receiver_id = int(ctx.arg)

    async def submit(sx: discord.Interaction, v: dict) -> None:
        g = char(sx, ctx.target)
        thing = g.item(it["id"])
        target = storage(sx).get(receiver_id)
        if thing is None or target is None or target.data["guild_id"] != guild_id(sx):
            raise UserError("That item or character is gone.")
        msg = give(sx, g, thing, number(v, "qty", "Quantity", 1, 100000), target)
        await show(sx, discord.Embed(title="🎁 Given", description=msg.split("\n")[0], color=embeds.SHEET_COLOR))
        await announce(sx, msg)

    await ix.response.send_modal(Form(f"Give {it['name']}", submit,
                                      qty=text(f"How many? (blank = all {it['qty']})", max_length=6)))


async def their_animals(ix: discord.Interaction, member: discord.Member) -> None:
    ch = their_character(ix, member)
    animals = storage(ix).animals_owned_by(ch.id)
    e = discord.Embed(title=f"🐴 {ch.name}'s animals", color=embeds.SHEET_COLOR,
                      description="\n".join(embeds.animal_line(a) for a in animals)[:4000] or "*No animals.*")
    if not animals:
        await show(ix, e)
        return
    e.set_footer(text="Open one to see its sheet, load or unload gear, feed it, or use it.")
    opts = [option(a.name, f"a{a.id}", a.data["kind"]) for a in animals[:25]]
    await show(ix, e, view(PanelSelect("openanimal", options=opts, placeholder="Open an animal…")))


async def judge_manage(ix: discord.Interaction, member: discord.Member) -> None:
    require_judge(ix)
    await open_home(ix, their_character(ix, member))


MENUS = [("View sheet", view_sheet), ("Give item to…", give_item_to), ("Their animals", their_animals),
         ("Judge: manage character", judge_manage)]
