"""Clickable panels: /menu (a private control panel), /panel post (a pinned table panel), and right-click menus.

Loading this extension registers every screen's buttons and dropdowns (they work across bot restarts).
"""
from __future__ import annotations

import discord
from discord import app_commands
from discord.ext import commands

from ..common import UserError, character_autocomplete, is_judge, resolve_character
# importing the screens registers their buttons and dropdowns
from . import animals, combat, context, home, inventory, judge, table, upkeep
from .base import DYNAMIC_ITEMS

SCREENS = (animals, combat, context, home, inventory, judge, table, upkeep)


class Panels(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self._menus = [app_commands.guild_only()(app_commands.ContextMenu(name=name, callback=fn))
                       for name, fn in context.MENUS]

    async def cog_load(self) -> None:
        for m in self._menus:
            self.bot.tree.add_command(m)

    async def cog_unload(self) -> None:
        for m in self._menus:
            self.bot.tree.remove_command(m.name, type=m.type)

    @app_commands.command(name="menu", description="Open your clickable menu: sheet, inventory, money, rolls, and more")
    @app_commands.guild_only()
    @app_commands.describe(character="Open it for this character (default: your active one)")
    @app_commands.autocomplete(character=character_autocomplete)
    async def menu(self, interaction: discord.Interaction, character: str | None = None) -> None:
        ch = resolve_character(interaction, character) if character else home.default_character(interaction)
        e, v = home.home_screen(interaction, ch)
        await interaction.response.send_message(embed=e, view=v, ephemeral=True)

    panel = app_commands.Group(name="panel", description="A clickable table panel for this channel (Judges)",
                               guild_only=True)

    @panel.command(name="post", description="Post a clickable panel here that anyone can use (pin it!)")
    async def panel_post(self, interaction: discord.Interaction) -> None:
        if not is_judge(interaction):
            raise UserError("Only a Judge can post the table panel. Use `/menu` for your own.")
        e, v = table.table_message()
        await interaction.response.send_message(embed=e, view=v)

    @panel.command(name="remove", description="Delete the bot's table panels in this channel")
    async def panel_remove(self, interaction: discord.Interaction) -> None:
        if not is_judge(interaction):
            raise UserError("Only a Judge can remove the table panel.")
        if interaction.channel is None:
            raise UserError("I can't see this channel.")
        await interaction.response.defer(ephemeral=True, thinking=True)
        gone = 0
        try:
            async for msg in interaction.channel.history(limit=200):
                if msg.author.id == self.bot.user.id and msg.embeds and msg.embeds[0].title == table.TABLE_TITLE:
                    await msg.delete()
                    gone += 1
        except discord.Forbidden:
            raise UserError("I need the Read Message History permission here to find the panel. "
                            "You can also delete it yourself.") from None
        await interaction.followup.send(f"🧹 Removed {gone} table panel{'s' if gone != 1 else ''}."
                                        if gone else "No table panel found in the last 200 messages.",
                                        ephemeral=True)


async def setup(bot: commands.Bot) -> None:
    bot.add_dynamic_items(*DYNAMIC_ITEMS)
    await bot.add_cog(Panels(bot))
