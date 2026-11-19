"""The table panel: a public message a Judge pins in a channel. Anyone can click it; each button opens a private
screen for whoever clicked (or posts a roll), so one pinned panel serves the whole table."""
from __future__ import annotations

import discord

from acks import embeds

from .. import encounter as enc
from ..common import UserError
from .base import PRIMARY, SUCCESS, Ctx, btn, on_button, show, view

TABLE_TITLE = "🎲 ACKS II table"


def table_message() -> tuple[discord.Embed, discord.ui.View]:
    e = discord.Embed(title=TABLE_TITLE, color=embeds.SHEET_COLOR, description=(
        "Click instead of typing commands.\n\n"
        "🧭 **My menu** opens your own private menu: sheet, inventory and money, character, animals, rolls.\n"
        "✨ **New character** starts the step-by-step creation wizard.\n"
        "👥 **Party** shows the roster, composition, travel and food, hit points, and proficiencies.\n"
        "🎲 **Roll dice** and 🎯 **Throw** post a roll for everyone to see.\n"
        "⚔️ **Initiative** shows the current fight's order (to you only).\n"
        "😮 **Party surprise** rolls surprise for the whole party, with their class powers and proficiencies.\n\n"
        "-# Only you see the screens you open. Results are posted here. The slash commands still work too "
        "(`/help` lists them)."))
    return e, view(btn("My menu", "home", emoji="🧭", style=PRIMARY),
                   btn("New character", "newchar", emoji="✨", style=SUCCESS),
                   btn("Party", "party", emoji="👥"),
                   btn("Roll dice", "dice", emoji="🎲", row=1),
                   btn("Throw", "throw", emoji="🎯", row=1),
                   btn("Initiative", "tenc", emoji="⚔️", row=1),
                   btn("Party surprise", "surprise", emoji="😮", row=1),
                   btn("Judge tools", "judge", emoji="⚖️", row=1))


@on_button("tenc")
async def _tenc(ix: discord.Interaction, ctx: Ctx) -> None:
    try:
        state = enc.load(ix)
    except UserError:
        raise UserError("There's no fight running in this channel.") from None
    await show(ix, enc.roster_embed(state, enc.char_lookup(ix)))
