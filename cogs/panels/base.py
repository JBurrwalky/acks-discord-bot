"""Building blocks for the clickable panels.

Every button and dropdown is a `DynamicItem` whose custom_id holds what it does and to whom
(`acks:b:<action>:<target>:<arg>`, e.g. `acks:b:inv:c42:2` = character 42's inventory, page 2). Nothing is kept
in memory, so panels keep working after the bot restarts, and every click re-reads the character from storage
and re-checks that the clicker may change it.

Screens are functions returning (embed, view). `show()` puts a screen in the clicker's private panel (editing it
in place), and `announce()` posts a result publicly in the channel, like the slash commands do.
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from typing import Awaitable, Callable

import discord

from acks.animal import Animal
from acks.character import Character

from ..actions.animals import resolve_animal
from ..common import UserError, resolve_character, send_error

log = logging.getLogger("acks.panels")

PAGE_SIZE = 25


@dataclass
class Ctx:
    action: str
    target: str = ""
    arg: str = ""
    values: list = field(default_factory=list)

    @property
    def page(self) -> int:
        return int(self.arg) if self.arg.isdigit() else 0


Handler = Callable[[discord.Interaction, Ctx], Awaitable[None]]
BUTTONS: dict[str, Handler] = {}
SELECTS: dict[str, Handler] = {}


def on_button(name: str):
    def deco(fn: Handler) -> Handler:
        assert name not in BUTTONS, name
        BUTTONS[name] = fn
        return fn
    return deco


def on_select(name: str):
    def deco(fn: Handler) -> Handler:
        assert name not in SELECTS, name
        SELECTS[name] = fn
        return fn
    return deco


def _cid(kind: str, action: str, target: str, arg: str) -> str:
    arg = str(arg)
    assert re.fullmatch(r"\w+", action) and re.fullmatch(r"[ca]?\d*", target) and ":" not in arg, (action, target, arg)
    cid = f"acks:{kind}:{action}:{target}:{arg}"
    assert len(cid) <= 100, cid
    return cid


async def _run(interaction: discord.Interaction, table: dict[str, Handler], ctx: Ctx) -> None:
    handler = table.get(ctx.action)
    try:
        if handler is None:
            raise UserError("This button is from an older version of the bot. Open a fresh `/menu`.")
        await handler(interaction, ctx)
    except UserError as e:
        await send_error(interaction, str(e))
    except Exception:   # noqa: BLE001 - report instead of Discord's silent "interaction failed"
        log.exception("Panel action %s failed", ctx.action)
        await send_error(interaction, "Something went wrong. The details are in the bot's log.")


class PanelButton(discord.ui.DynamicItem[discord.ui.Button],
                  template=r"acks:b:(?P<a>\w+):(?P<t>[ca]?\d*):(?P<x>[^:]*)"):
    def __init__(self, action: str, target: str = "", arg: str | int = "", *, label: str | None = None,
                 emoji: str | None = None, style: discord.ButtonStyle = discord.ButtonStyle.secondary,
                 disabled: bool = False, row: int | None = None):
        super().__init__(discord.ui.Button(label=label[:80] if label else None, emoji=emoji, style=style,
                                           disabled=disabled, custom_id=_cid("b", action, target, str(arg))),
                         row=row)
        self.ctx = Ctx(action, target, str(arg))

    @classmethod
    async def from_custom_id(cls, interaction: discord.Interaction, item: discord.ui.Button, match: re.Match):
        return cls(match["a"], match["t"], match["x"])

    async def callback(self, interaction: discord.Interaction) -> None:
        await _run(interaction, BUTTONS, self.ctx)


class PanelSelect(discord.ui.DynamicItem[discord.ui.Select],
                  template=r"acks:s:(?P<a>\w+):(?P<t>[ca]?\d*):(?P<x>[^:]*)"):
    def __init__(self, action: str, target: str = "", arg: str | int = "", *,
                 options: list[discord.SelectOption] | None = None, placeholder: str | None = None,
                 min_values: int = 1, max_values: int = 1, row: int | None = None):
        options = options or []
        super().__init__(discord.ui.Select(custom_id=_cid("s", action, target, str(arg)), options=options,
                                           placeholder=placeholder[:150] if placeholder else None,
                                           min_values=min_values, max_values=min(max_values, max(len(options), 1))),
                         row=row)
        self.ctx = Ctx(action, target, str(arg))

    @classmethod
    async def from_custom_id(cls, interaction: discord.Interaction, item: discord.ui.Select, match: re.Match):
        return cls(match["a"], match["t"], match["x"])

    async def callback(self, interaction: discord.Interaction) -> None:
        self.ctx.values = list(self.item.values)
        await _run(interaction, SELECTS, self.ctx)


class PanelUserSelect(discord.ui.DynamicItem[discord.ui.UserSelect],
                      template=r"acks:u:(?P<a>\w+):(?P<t>[ca]?\d*):(?P<x>[^:]*)"):
    def __init__(self, action: str, target: str = "", arg: str | int = "", *, placeholder: str | None = None,
                 row: int | None = None):
        super().__init__(discord.ui.UserSelect(custom_id=_cid("u", action, target, str(arg)),
                                               placeholder=placeholder), row=row)
        self.ctx = Ctx(action, target, str(arg))

    @classmethod
    async def from_custom_id(cls, interaction: discord.Interaction, item: discord.ui.UserSelect, match: re.Match):
        return cls(match["a"], match["t"], match["x"])

    async def callback(self, interaction: discord.Interaction) -> None:
        self.ctx.values = list(self.item.values)
        await _run(interaction, SELECTS, self.ctx)


DYNAMIC_ITEMS = (PanelButton, PanelSelect, PanelUserSelect)


# ---------------------------------------------------------------------------
# Building views
# ---------------------------------------------------------------------------

def btn(label: str, action: str, target: str = "", arg: str | int = "", emoji: str | None = None,
        style: discord.ButtonStyle = discord.ButtonStyle.secondary, row: int | None = None,
        disabled: bool = False) -> PanelButton:
    return PanelButton(action, target, arg, label=label, emoji=emoji, style=style, row=row, disabled=disabled)


PRIMARY = discord.ButtonStyle.primary
SUCCESS = discord.ButtonStyle.success
DANGER = discord.ButtonStyle.danger


def view(*items: discord.ui.Item | None) -> discord.ui.View:
    v = discord.ui.View(timeout=None)
    for it in items:
        if it is not None:
            v.add_item(it)
    return v


def option(label: str, value: str, description: str | None = None, emoji: str | None = None,
           default: bool = False) -> discord.SelectOption:
    return discord.SelectOption(label=label[:100] or "?", value=value[:100],
                                description=description[:100] if description else None, emoji=emoji,
                                default=default)


def paged(options: list[discord.SelectOption], page: int) -> tuple[list[discord.SelectOption], int, int]:
    """One page of up to 25 options: (options, page, number of pages)."""
    pages = max(1, -(-len(options) // PAGE_SIZE))
    page = min(max(page, 0), pages - 1)
    return options[page * PAGE_SIZE:(page + 1) * PAGE_SIZE], page, pages


def pager(action: str, target: str, page: int, pages: int, row: int | None = None) -> list[PanelButton]:
    """◀ ▶ buttons for a paged dropdown (none when everything fits on one page)."""
    if pages <= 1:
        return []
    return [btn(f"Page {page}/{pages}", action, target, page - 1, emoji="◀️", row=row, disabled=page == 0),
            btn(f"Page {page + 2}/{pages}", action, target, page + 1, emoji="▶️", row=row,
                disabled=page >= pages - 1)]


# ---------------------------------------------------------------------------
# Finding who a panel is about
# ---------------------------------------------------------------------------

def key(x: Character | Animal) -> str:
    return f"a{x.id}" if isinstance(x, Animal) else f"c{x.id}"


def char(ix: discord.Interaction, target: str, *, write: bool = True) -> Character:
    if not target.startswith("c") or not target[1:].isdigit():
        raise UserError("This panel isn't about a character. Open a fresh `/menu`.")
    return resolve_character(ix, f"#{target[1:]}", write=write)


def animal(ix: discord.Interaction, target: str, *, write: bool | str = True) -> Animal:
    if not target.startswith("a") or not target[1:].isdigit():
        raise UserError("This panel isn't about an animal. Open a fresh `/menu`.")
    return resolve_animal(ix, f"#{target[1:]}", write=write)


def holder(ix: discord.Interaction, target: str, *, write: bool = True) -> Character | Animal:
    """A character (theirs to change) or an animal (anyone may use its gear: parties share pack animals)."""
    if target.startswith("a"):
        return animal(ix, target, write="use" if write else False)
    return char(ix, target, write=write)


def item_of(x: Character | Animal, item_id: str | int) -> dict:
    it = x.item(int(item_id)) if str(item_id).isdigit() else None
    if it is None:
        raise UserError(f"**{x.name}** isn't carrying that any more.")
    return it


# ---------------------------------------------------------------------------
# Replying
# ---------------------------------------------------------------------------

def _on_private_panel(ix: discord.Interaction) -> bool:
    msg = getattr(ix, "message", None)
    return msg is not None and msg.flags.ephemeral


async def show(ix: discord.Interaction, embed: discord.Embed | None = None, v: discord.ui.View | None = None,
               content: str | None = None) -> None:
    """Show a screen in the clicker's private panel: edit it in place, or open a new one."""
    if not ix.response.is_done():
        if _on_private_panel(ix):
            await ix.response.edit_message(content=content, embed=embed, view=v)
        else:
            await ix.response.send_message(content=content, embed=embed, view=v, ephemeral=True)
    elif _on_private_panel(ix):
        await ix.edit_original_response(content=content, embed=embed, view=v)
    else:
        await ix.followup.send(content=content, embed=embed, view=v or discord.utils.MISSING, ephemeral=True)


async def announce(ix: discord.Interaction, content: str | None = None, embed: discord.Embed | None = None,
                   **kw) -> None:
    """Post a result publicly in the channel (after, or instead of, updating the panel)."""
    if ix.response.is_done():
        await ix.followup.send(content=content, embed=embed or discord.utils.MISSING, **kw)
    else:
        await ix.response.send_message(content=content, embed=embed, **kw)


# ---------------------------------------------------------------------------
# Pop-up forms
# ---------------------------------------------------------------------------

Submit = Callable[[discord.Interaction, dict], Awaitable[None]]


class Form(discord.ui.Modal):
    """A pop-up form. `fields` maps a key to a `Label`; `on_submit` gets {key: value}.

    Values: text boxes give stripped strings, dropdowns and checkbox groups lists, radio groups a string (or
    None), checkboxes True/False, user pickers lists of users."""

    def __init__(self, title: str, on_submit: Submit, **fields: discord.ui.Label):
        super().__init__(title=title[:45], timeout=1800)
        self._submit = on_submit
        self._fields: dict[str, discord.ui.Item] = {}
        for k, label in fields.items():
            if label is None:
                continue
            self.add_item(label)
            self._fields[k] = label.component
        assert 1 <= len(self._fields) <= 5, title

    def values(self) -> dict:
        out = {}
        for k, c in self._fields.items():
            if isinstance(c, discord.ui.TextInput):
                out[k] = (c.value or "").strip()
            elif isinstance(c, (discord.ui.Select, discord.ui.UserSelect, discord.ui.CheckboxGroup)):
                out[k] = list(c.values)
            elif isinstance(c, discord.ui.RadioGroup):
                out[k] = c.value
            elif isinstance(c, discord.ui.Checkbox):
                out[k] = bool(c.value)
        return out

    async def on_submit(self, interaction: discord.Interaction) -> None:
        try:
            await self._submit(interaction, self.values())
        except UserError as e:
            await send_error(interaction, str(e))

    async def on_error(self, interaction: discord.Interaction, error: Exception) -> None:
        log.error("Form %r failed", self.title, exc_info=error)
        await send_error(interaction, "Something went wrong. The details are in the bot's log.")


def text(label: str, *, default: str | int | None = None, required: bool = False, placeholder: str | None = None,
         paragraph: bool = False, max_length: int | None = None, description: str | None = None) -> discord.ui.Label:
    return discord.ui.Label(text=label[:45], description=description[:100] if description else None,
                            component=discord.ui.TextInput(
                                style=discord.TextStyle.paragraph if paragraph else discord.TextStyle.short,
                                default=None if default is None else str(default), required=required,
                                placeholder=placeholder[:100] if placeholder else None, max_length=max_length))


def radio(label: str, choices: list[tuple[str, str]], default: str | None = None, *, required: bool = True,
          description: str | None = None) -> discord.ui.Label:
    return discord.ui.Label(text=label[:45], description=description[:100] if description else None,
                            component=discord.ui.RadioGroup(required=required, options=[
                                discord.RadioGroupOption(label=lbl[:100], value=val, default=val == default)
                                for lbl, val in choices]))


def checkbox(label: str, default: bool = False, description: str | None = None) -> discord.ui.Label:
    return discord.ui.Label(text=label[:45], description=description[:100] if description else None,
                            component=discord.ui.Checkbox(default=default))


def checkboxes(label: str, choices: list[tuple[str, str]], defaults: tuple[str, ...] = (),
               description: str | None = None) -> discord.ui.Label:
    return discord.ui.Label(text=label[:45], description=description[:100] if description else None,
                            component=discord.ui.CheckboxGroup(
                                required=False, min_values=0, max_values=len(choices), options=[
                                    discord.CheckboxGroupOption(label=lbl[:100], value=val, default=val in defaults)
                                    for lbl, val in choices]))


def dropdown(label: str, options: list[discord.SelectOption], *, multiple: bool = False, required: bool = True,
             placeholder: str | None = None, description: str | None = None) -> discord.ui.Label:
    options = options[:PAGE_SIZE]
    return discord.ui.Label(text=label[:45], description=description[:100] if description else None,
                            component=discord.ui.Select(options=options, required=required,
                                                        placeholder=placeholder,
                                                        min_values=1 if required else 0,
                                                        max_values=len(options) if multiple else 1))


def number(vals: dict, k: str, what: str, lo: int, hi: int, default: int | None = None) -> int | None:
    """Read a whole number typed into a form; blank gives `default`."""
    raw = vals.get(k, "").replace(",", "").replace(" ", "")
    if not raw:
        return default
    try:
        n = int(raw)
    except ValueError:
        raise UserError(f"{what} must be a whole number (you typed **{vals[k]}**).") from None
    if not lo <= n <= hi:
        raise UserError(f"{what} must be from {lo:,} to {hi:,}.")
    return n


def decimal(vals: dict, k: str, what: str, lo: float, hi: float) -> float | None:
    """Read a number like 1, 0.5, or 1/6 typed into a form; blank gives None."""
    raw = vals.get(k, "").replace(",", ".").replace(" ", "")
    if not raw:
        return None
    try:
        if "/" in raw:
            a, b = raw.split("/", 1)
            n = float(a) / float(b)
        else:
            n = float(raw)
    except (ValueError, ZeroDivisionError):
        raise UserError(f"{what} must be a number like 2, 0.5 or 1/6 (you typed **{vals[k]}**).") from None
    if not lo <= n <= hi:
        raise UserError(f"{what} must be from {lo:g} to {hi:g}.")
    return n
