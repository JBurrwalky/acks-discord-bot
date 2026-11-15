"""Inventory and money screens. Item screens work for characters and animals alike."""
from __future__ import annotations

import discord

from acks import embeds, rules, supplies
from acks.animal import Animal
from acks.character import Character
from acks.dice import fmt_mod

from .. import party as party_cog
from ..actions import animals as aact
from ..actions import inventory as inv
from ..common import UserError, give, guild_id, holder_label, resolve_recipient, storage
from .base import (DANGER, PRIMARY, SUCCESS, Ctx, Form, PanelSelect, announce, btn, checkbox, decimal, dropdown,
                   holder, item_of, key, number, on_button, on_select, option, paged, pager, radio, show, text, view)

COINS = [(c, c) for c in rules.COIN_TYPES]
UNITS = [("items (6 = 1 stone)", "items"), ("stone", "stone"), ("coins (1,000 = 1 stone)", "coins")]
SLOT_NAMES = {"main": "Main hand", "off": "Off hand", "both": "Both hands", "missile": "Missile", "armor": "Armor",
              "shield": "Shield"}


def back_button(x: Character | Animal, row: int | None = None) -> discord.ui.Item:
    if isinstance(x, Animal):
        return btn("Back to animal", "animal", key(x), emoji="🐴", row=row)
    return btn("Home", "home", key(x), emoji="🏠", row=row)


# ---------------------------------------------------------------------------
# Inventory list
# ---------------------------------------------------------------------------

def item_label(x: Character | Animal, it: dict) -> str:
    return f"{supplies.describe_qty(it)}{it['name']}" + (f" {fmt_mod(int(it['magic']))}" if it.get("magic") else "")


def inventory_screen(ix: discord.Interaction, x: Character | Animal, page: int = 0):
    t = key(x)
    if isinstance(x, Animal):
        e = embeds.animal_embed(x, aact.owner_name(storage(ix), x))
    else:
        e = embeds.inventory_embed(x, storage(ix).animals_owned_by(x.id))
        e.add_field(name="💰 Purse", value=inv.purse_line(x), inline=False)
        e.set_footer(text="Pick an item below to use, give, equip, edit, or drop it.")
    worn = set(x.equipped_ids()) if hasattr(x, "equipped_ids") else set()
    opts = [option(item_label(x, it), str(it["id"]),
                   f"#{it['id']} · {it['kind']} · "
                   f"{rules.fmt_stone(x.item_stone_each(it) * int(it['qty']))}" + (" · equipped" if it["id"] in worn
                                                                                  else ""))
            for it in sorted(x.items(), key=lambda i: i["name"].casefold())]
    shown, page, pages = paged(opts, page)
    char_only = not isinstance(x, Animal)
    return e, view(
        PanelSelect("item", t, options=shown, placeholder="Pick an item…", row=0) if shown else None,
        btn("Add item", "additem", t, emoji="➕", style=SUCCESS, row=1),
        btn("Money", "money", t, emoji="💰", row=1) if char_only else None,
        btn("Eat a day's rations", "eat", t, emoji="🍞", row=1) if char_only else
        btn("Feed a day", "feed", t, emoji="🌾", row=1),
        *pager("inv", t, page, pages, row=1),
        back_button(x, row=2),
    )


@on_button("inv")
async def _inv(ix: discord.Interaction, ctx: Ctx) -> None:
    x = holder(ix, ctx.target)
    await show(ix, *inventory_screen(ix, x, ctx.page))


@on_select("item")
async def _item(ix: discord.Interaction, ctx: Ctx) -> None:
    x = holder(ix, ctx.target)
    await show(ix, *item_screen(ix, x, item_of(x, ctx.values[0])))


@on_button("eat")
async def _eat(ix: discord.Interaction, ctx: Ctx) -> None:
    x = holder(ix, ctx.target)
    msg = inv.eat(ix, x, 1)
    await show(ix, *inventory_screen(ix, x))
    await announce(ix, msg)


@on_button("feed")
async def _feed(ix: discord.Interaction, ctx: Ctx) -> None:
    from .animals import animal_screen   # the animal screen shows the feed it has left
    x = holder(ix, ctx.target)
    msg = aact.feed(ix, x, 1)
    await show(ix, *animal_screen(ix, x))
    await announce(ix, msg)


# ---------------------------------------------------------------------------
# Adding items
# ---------------------------------------------------------------------------

@on_button("additem")
async def _additem(ix: discord.Interaction, ctx: Ctx) -> None:
    x = holder(ix, ctx.target)
    t = ctx.target

    async def submit(sx: discord.Interaction, v: dict) -> None:
        h = holder(sx, t)
        qty = number(v, "qty", "Quantity", 1, 100000, 1)
        weight = decimal(v, "weight", "Weight", 0, 100000)
        if isinstance(h, Animal):
            bard = number(v, "barding", "Barding AC", 0, 10)
            msg = aact.item_add(sx, h, v["name"], qty, weight, "stone", v["notes"], bard)
        else:
            msg = inv.item_add(sx, h, v["name"], qty, weight, v["unit"] or "items", notes=v["notes"])
        await show(sx, *inventory_screen(sx, h))
        await announce(sx, msg)

    if isinstance(x, Animal):
        form = Form(f"Load gear onto {x.name}", submit,
                    name=text("Item", required=True, max_length=80, placeholder="Feed, Tent, Rope 50 ft…",
                              description="Feed with no weight = that many days of this animal's food"),
                    qty=text("Quantity", default=1, max_length=6),
                    weight=text("Weight of each, in stone (blank = usual)", max_length=10, placeholder="e.g. 1, 1/6"),
                    notes=text("Notes", max_length=200),
                    barding=text("Barding AC (only if it's barding)", max_length=2))
    else:
        form = Form(f"Add an item for {x.name}", submit,
                    name=text("Item", required=True, max_length=100,
                              placeholder="Sword, Iron rations, Quiver with 20 arrows…",
                              description="Book weapons, armor, rations and ammunition are recognised"),
                    qty=text("Quantity", default=1, max_length=6),
                    weight=text("Weight of each (blank = its usual weight)", max_length=10,
                                placeholder="e.g. 1, 0.5, 1/6"),
                    unit=radio("Weight is in…", UNITS, "items"),
                    notes=text("Notes", max_length=200))
    await ix.response.send_modal(form)


# ---------------------------------------------------------------------------
# One item
# ---------------------------------------------------------------------------

def item_embed(x: Character | Animal, it: dict) -> discord.Embed:
    e = discord.Embed(title=f"{'🐴' if isinstance(x, Animal) else '🎒'} {it['name']}", color=embeds.SHEET_COLOR)
    each = x.item_stone_each(it)
    lines = [f"**{x.name}** carries {supplies.describe_qty(it) or '1 '}· {it['kind']} · #{it['id']}",
             f"Weight: {rules.fmt_stone(each)} each, {rules.fmt_stone(each * int(it['qty']))} in all"]
    if isinstance(x, Character):
        stats = inv.stats_text(x, it).removeprefix(" · ")
        if stats:
            lines.append(stats[0].upper() + stats[1:])
        slots = inv.equipped_slots(x, it["id"])
        if slots:
            lines.append("Equipped: " + ", ".join(SLOT_NAMES["both" if s == "main" and x.data["equipped"].get(
                "two_handed") else s] for s in slots))
    elif it.get("kind") == "barding":
        bs = x.barding_stats(it)
        lines.append(f"Barding AC +{int(bs.get('ac', 0)) + int(it.get('magic', 0))}"
                     + (" · spiked" if bs.get("spiked") else "")
                     + (" · **worn**" if it["id"] == x.data.get("barding") else ""))
    if it.get("magic"):
        lines.append(f"Magic {fmt_mod(int(it['magic']))}")
    if it.get("notes"):
        lines.append(f"*{it['notes']}*")
    e.description = "\n".join(lines)
    return e


def item_screen(ix: discord.Interaction, x: Character | Animal, it: dict):
    t, i = key(x), it["id"]
    rows: list = []
    if isinstance(x, Character):
        equippable = it["kind"] in ("weapon", "armor", "shield")
        worn = inv.equipped_slots(x, i)
        usable = it.get("kind") not in ("feed", "armor", "shield", "clothing", "animal") and \
            (it.get("kind") != "weapon" or int(it["qty"]) > 1)
        rows += [btn("Use 1", "use1", t, i, emoji="➖", row=0) if usable else None,
                 btn("Use some…", "use", t, i, emoji="🔢", row=0) if usable else None,
                 btn("Give…", "give", t, i, emoji="🎁", style=PRIMARY, row=0),
                 btn("Equip", "equip", t, i, emoji="🛡️", style=SUCCESS, row=0) if equippable and not worn else None,
                 btn("Unequip", "unequip", t, i, emoji="🧺", row=0) if worn else None]
        if it["kind"] == "weapon":
            w = x.item_weapon(it)
            slots = (["main", "off", "both", "missile"] if w and w.melee and w.ranges else
                     ["missile"] if w and not w.melee else ["main", "off", "both"])
            rows.append(PanelSelect("equipin", t, i, placeholder="Equip in…", row=1,
                                    options=[option(SLOT_NAMES[s], s) for s in slots]))
        rows += [btn("Edit…", "edititem", t, i, emoji="📝", row=2),
                 btn("Weapon/armor stats…", "itemstats", t, i, emoji="⚙️", row=2),
                 btn("Clear homebrew stats", "clearstats", t, i, emoji="🧽", row=2) if it.get("custom") else None]
    else:
        bard = it.get("kind") == "barding"
        worn = bard and x.data.get("barding") == i
        rows += [btn("Give…", "give", t, i, emoji="🎁", style=PRIMARY, row=0),
                 btn("Put on", "bardon", t, i, emoji="🛡️", style=SUCCESS, row=0) if bard and not worn else None,
                 btn("Take off", "bardoff", t, emoji="🧺", row=0) if worn else None,
                 btn("Edit…", "edititem", t, i, emoji="📝", row=2)]
    rows += [btn("Drop / remove…", "drop", t, i, emoji="🗑️", style=DANGER, row=2),
             btn("Back", "inv", t, 0, emoji="⬅️", row=3), back_button(x, row=3)]
    return item_embed(x, it), view(*rows)


async def refresh_item(ix: discord.Interaction, t: str, item_id: int) -> None:
    """Show the item again, or the inventory if it's gone."""
    x = holder(ix, t)
    it = x.item(item_id)
    await show(ix, *(item_screen(ix, x, it) if it else inventory_screen(ix, x)))


@on_button("use1")
async def _use1(ix: discord.Interaction, ctx: Ctx) -> None:
    x = holder(ix, ctx.target)
    msg = inv.item_use(ix, x, item_of(x, ctx.arg), 1)
    await refresh_item(ix, ctx.target, int(ctx.arg))
    await announce(ix, msg)


@on_button("use")
async def _use(ix: discord.Interaction, ctx: Ctx) -> None:
    x = holder(ix, ctx.target)
    it = item_of(x, ctx.arg)

    async def submit(sx: discord.Interaction, v: dict) -> None:
        h = holder(sx, ctx.target)
        msg = inv.item_use(sx, h, item_of(h, ctx.arg), number(v, "qty", "Quantity", 1, 100000, 1))
        await refresh_item(sx, ctx.target, int(ctx.arg))
        await announce(sx, msg)

    await ix.response.send_modal(Form(f"Use up {it['name']}", submit,
                                      qty=text(f"How many? (has {it['qty']})", default=1, required=True,
                                               max_length=6)))


@on_button("drop")
async def _drop(ix: discord.Interaction, ctx: Ctx) -> None:
    x = holder(ix, ctx.target)
    it = item_of(x, ctx.arg)

    async def submit(sx: discord.Interaction, v: dict) -> None:
        h = holder(sx, ctx.target)
        thing = item_of(h, ctx.arg)
        qty = number(v, "qty", "Quantity", 1, 100000)
        msg = aact.item_remove(sx, h, thing, qty) if isinstance(h, Animal) else inv.item_remove(sx, h, thing, qty)
        await refresh_item(sx, ctx.target, int(ctx.arg))
        await announce(sx, msg)

    await ix.response.send_modal(Form(f"Drop {it['name']}", submit,
                                      qty=text(f"How many? (blank = all {it['qty']})", max_length=6)))


def recipients(ix: discord.Interaction, giver: Character | Animal) -> tuple[list[discord.SelectOption], bool]:
    """Who can receive things: the party and its animals first, then everyone else (25 at most).
    Returns the options and whether some were left out."""
    store, gid = storage(ix), guild_id(ix)
    p = party_cog.gather(store, gid)
    first = [*p.characters, *p.animals]
    rest = [x for x in [*store.list_for_guild(gid), *store.animals_for_guild(gid)]
            if key(x) not in {key(f) for f in first}]
    pool = [x for x in first + rest if key(x) != key(giver)]
    opts = [option(holder_label(x).split(" ", 1)[1], f"{'a' if isinstance(x, Animal) else 'c'}:{x.id}",
                   emoji="🐴" if isinstance(x, Animal) else "🧙") for x in pool]
    return opts[:25], len(opts) > 25


@on_button("give")
async def _give(ix: discord.Interaction, ctx: Ctx) -> None:
    x = holder(ix, ctx.target)
    it = item_of(x, ctx.arg)
    opts, more = recipients(ix, x)
    if not opts:
        raise UserError("There's nobody else in this server to give it to.")

    async def submit(sx: discord.Interaction, v: dict) -> None:
        h = holder(sx, ctx.target)
        thing = item_of(h, ctx.arg)
        ref = (v.get("to") or [None])[0] or v.get("name")
        if not ref:
            raise UserError("Pick who receives it.")
        target = resolve_recipient(sx, ref)
        msg = give(sx, h, thing, number(v, "qty", "Quantity", 1, 100000), target)
        await refresh_item(sx, ctx.target, int(ctx.arg))
        await announce(sx, msg)

    await ix.response.send_modal(Form(
        f"Give {it['name']}", submit,
        to=dropdown("To whom?", opts, required=not more, placeholder="Pick a character or animal"),
        name=text("…or type their name", max_length=60) if more else None,
        qty=text(f"How many? (blank = all {it['qty']})", max_length=6)))


@on_button("equip")
async def _equip(ix: discord.Interaction, ctx: Ctx) -> None:
    x = holder(ix, ctx.target)
    msg = inv.equip(ix, x, item_of(x, ctx.arg))
    await refresh_item(ix, ctx.target, int(ctx.arg))
    await announce(ix, msg)


@on_select("equipin")
async def _equipin(ix: discord.Interaction, ctx: Ctx) -> None:
    x = holder(ix, ctx.target)
    msg = inv.equip(ix, x, item_of(x, ctx.arg), ctx.values[0])
    await refresh_item(ix, ctx.target, int(ctx.arg))
    await announce(ix, msg)


@on_button("unequip")
async def _unequip(ix: discord.Interaction, ctx: Ctx) -> None:
    x = holder(ix, ctx.target)
    it = item_of(x, ctx.arg)
    msgs = [inv.unequip(ix, x, slot, it["name"]) for slot in inv.equipped_slots(x, it["id"])]
    await refresh_item(ix, ctx.target, it["id"])
    if msgs:
        await announce(ix, msgs[-1])


@on_button("bardon")
async def _bardon(ix: discord.Interaction, ctx: Ctx) -> None:
    x = holder(ix, ctx.target)
    msg = aact.equip_barding(ix, x, item_of(x, ctx.arg))
    await refresh_item(ix, ctx.target, int(ctx.arg))
    await announce(ix, msg)


@on_button("bardoff")
async def _bardoff(ix: discord.Interaction, ctx: Ctx) -> None:
    from .animals import animal_screen
    x = holder(ix, ctx.target)
    msg = aact.unequip_barding(ix, x)
    await show(ix, *animal_screen(ix, x))
    await announce(ix, msg)


@on_button("edititem")
async def _edititem(ix: discord.Interaction, ctx: Ctx) -> None:
    x = holder(ix, ctx.target)
    it = item_of(x, ctx.arg)

    async def submit(sx: discord.Interaction, v: dict) -> None:
        h = holder(sx, ctx.target)
        thing = item_of(h, ctx.arg)
        kw = dict(name=v["name"] or None, quantity=number(v, "qty", "Quantity", 1, 100000),
                  weight=decimal(v, "weight", "Weight", 0, 100000), notes=v["notes"])
        if isinstance(h, Animal):
            msg = aact.item_edit(sx, h, thing, **kw)
        else:
            msg = inv.item_edit(sx, h, thing, magic=number(v, "magic", "Magic bonus", -5, 10), **kw)
        await refresh_item(sx, ctx.target, int(ctx.arg))
        await announce(sx, msg)

    unit = it.get("unit", "stone")
    await ix.response.send_modal(Form(
        f"Edit {it['name']}", submit,
        name=text("Name", default=it["name"], required=True, max_length=100),
        qty=text("Quantity", default=it["qty"], max_length=6),
        weight=text(f"Weight of each, in {unit}", default=it.get("weight"), max_length=12),
        magic=text("Magic bonus (e.g. 1 for +1)", default=it.get("magic") or "", max_length=3)
        if isinstance(x, Character) else None,
        notes=text("Notes", default=it.get("notes") or "", max_length=200, paragraph=True)))


@on_button("itemstats")
async def _itemstats(ix: discord.Interaction, ctx: Ctx) -> None:
    x = holder(ix, ctx.target)
    it = item_of(x, ctx.arg)
    custom = it.get("custom") or {}

    async def submit(sx: discord.Interaction, v: dict) -> None:
        h = holder(sx, ctx.target)
        thing = item_of(h, ctx.arg)
        new_custom = inv.custom_stats(v["damage"] or None, (v["size"] or [None])[0], None, v["range"] or None,
                                      None, number(v, "ac", "Armor AC", 0, 12))
        base = v["base"] or None
        if base == thing.get("base"):
            base = None   # unchanged
        msg = inv.item_edit(sx, h, thing, base=base, new_custom=new_custom)
        await refresh_item(sx, ctx.target, int(ctx.arg))
        await announce(sx, msg)

    sizes = [option(s, s, default=custom.get("size") == s) for s in ("tiny", "small", "medium", "large", "missile")]
    await ix.response.send_modal(Form(
        f"Stats for {it['name']}", submit,
        base=text("Works like (book weapon or armor)", default=it.get("base") or "", max_length=40,
                  placeholder="Sword, Short bow, Chain mail…",
                  description="Leave blank to keep it as it is"),
        damage=text("Homebrew damage dice", default=custom.get("damage", "") + (
            "/" + custom["damage_2h"] if custom.get("damage_2h") else ""), max_length=20,
                    placeholder="1d8, or 1d6/1d8 one-/two-handed"),
        size=dropdown("Homebrew weapon size", sizes, required=False, placeholder="Unchanged"),
        range=text("Missile ranges (feet)", default="/".join(map(str, custom.get("ranges", []))), max_length=20,
                   placeholder="30/60/120"),
        ac=text("Homebrew armor AC", default=custom.get("ac", ""), max_length=2)))


@on_button("clearstats")
async def _clearstats(ix: discord.Interaction, ctx: Ctx) -> None:
    x = holder(ix, ctx.target)
    msg = inv.item_edit(ix, x, item_of(x, ctx.arg), clear_stats=True)
    await refresh_item(ix, ctx.target, int(ctx.arg))
    await announce(ix, msg)


# ---------------------------------------------------------------------------
# Money
# ---------------------------------------------------------------------------

def money_screen(ix: discord.Interaction, ch: Character):
    t = key(ch)
    p = ch.data["purse"]
    e = discord.Embed(title=f"💰 {ch.name} — Purse", color=embeds.SHEET_COLOR,
                      description="\n".join(f"**{int(p.get(c, 0)):,}** {c}" for c in rules.COIN_TYPES))
    e.add_field(name="Worth", value=f"{float(ch.purse_value_gp()):,.2f} gp".replace(".00 gp", " gp"))
    e.add_field(name="Weight", value=f"{ch.coin_count():,} coins = {rules.fmt_stone(ch.coin_stone())}")
    e.set_footer(text="Spending makes change: short of copper, it breaks a gold piece; short of gold, it pays in "
                      "smaller coins.")
    return e, view(btn("Add coins…", "coinadd", t, emoji="➕", style=SUCCESS),
                   btn("Spend…", "coinspend", t, emoji="💸", style=PRIMARY),
                   btn("Set purse…", "coinset", t, emoji="✏️"),
                   btn("Inventory", "inv", t, 0, emoji="🎒", row=1),
                   btn("Home", "home", t, emoji="🏠", row=1))


@on_button("money")
async def _money(ix: discord.Interaction, ctx: Ctx) -> None:
    await show(ix, *money_screen(ix, holder(ix, ctx.target)))


def _coin_form(title: str, t: str, act, make_change: bool):
    async def submit(sx: discord.Interaction, v: dict) -> None:
        ch = holder(sx, t)
        amount = number(v, "amount", "Amount", 1, 10_000_000)
        if amount is None:
            raise UserError("How many coins?")
        msg = act(sx, ch, amount, v["coin"] or "gp", v["change"]) if make_change else act(sx, ch, amount,
                                                                                         v["coin"] or "gp")
        await show(sx, *money_screen(sx, ch))
        await announce(sx, msg)

    return Form(title, submit,
                amount=text("How many?", required=True, max_length=10),
                coin=radio("Coin", COINS, "gp"),
                change=checkbox("Make change if short", True,
                                "Break larger coins or pay in smaller ones") if make_change else None)


@on_button("coinadd")
async def _coinadd(ix: discord.Interaction, ctx: Ctx) -> None:
    ch = holder(ix, ctx.target)
    await ix.response.send_modal(_coin_form(f"Coins for {ch.name}", ctx.target, inv.purse_add, False))


@on_button("coinspend")
async def _coinspend(ix: discord.Interaction, ctx: Ctx) -> None:
    ch = holder(ix, ctx.target)
    await ix.response.send_modal(_coin_form(f"{ch.name} spends", ctx.target, inv.purse_spend, True))


@on_button("coinset")
async def _coinset(ix: discord.Interaction, ctx: Ctx) -> None:
    ch = holder(ix, ctx.target)
    p = ch.data["purse"]

    async def submit(sx: discord.Interaction, v: dict) -> None:
        h = holder(sx, ctx.target)
        msg = inv.purse_set(sx, h, {c: number(v, c, c, 0, 100_000_000) for c in rules.COIN_TYPES})
        await show(sx, *money_screen(sx, h))
        await announce(sx, msg)

    await ix.response.send_modal(Form(f"{ch.name}'s purse", submit,
                                      **{c: text(c, default=int(p.get(c, 0)), max_length=10)
                                         for c in rules.COIN_TYPES}))
