"""Inventory, coins and equipment: /item ..., /purse ..., /equip, /unequip.

The work is done in cogs/actions/inventory.py, shared with the clickable panels (/menu).
"""
from __future__ import annotations

from typing import Literal

import discord
from discord import app_commands
from discord.ext import commands

from acks import embeds

from .actions import inventory as act
from .common import (catalog_autocomplete, character_autocomplete, equippable_autocomplete, find_item, give,
                     inventory_autocomplete, recipient_autocomplete, resolve_character, resolve_recipient, storage)

Coin = Literal["pp", "gp", "ep", "sp", "cp"]
SlotChoice = Literal["main hand", "off hand", "both hands", "missile", "armor", "shield"]
SLOT_MAP = act.SLOT_MAP

WeaponSize = Literal["tiny", "small", "medium", "large", "missile"]
WeaponType = Literal["axes", "bludgeons", "bows", "swords", "spears", "other"]
ArmorType = Literal["very light", "light", "medium", "heavy", "shield"]

ITEM_OPTION_HELP = {
    "name": "Item name (anything: 'Rope, 50 ft', 'Flametongue', 'Dragon-bone axe')",
    "quantity": "How many",
    "weight": "Weight of ONE item in the chosen unit (default: its usual weight if known, else 1 item)",
    "unit": "stone, items (6 items = 1 stone), or coins (1,000 coins = 1 stone)",
    "base": "Book weapon/armor it works like (e.g. Sword). Homebrew stats below override it",
    "magic": "Magic bonus, e.g. 1 for a +1 sword (adds to hit and damage, or to AC)",
    "notes": "Any note (charges, properties...)",
    "damage": "Homebrew weapon damage dice: 1d12, or 1d6/1d8 for one-handed/two-handed",
    "size": "Homebrew weapon size (decides hands and fighting styles); 'missile' = bows, slings",
    "weapon_type": "Homebrew weapon group, used for class proficiency and Weapon Focus",
    "range": "Missile ranges in feet, short/medium/long, e.g. 30/60/120",
    "thrown": "Melee weapon that can also be thrown",
    "armor_ac": "Homebrew armor/shield AC (body armor 1-6+, shields usually 1)",
    "armor_type": "Homebrew armor weight class, used for class armor proficiency",
}


class Inventory(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    item = app_commands.Group(name="item", description="Add, remove, and list inventory items", guild_only=True)
    purse = app_commands.Group(name="purse", description="Track coins (1,000 coins = 1 stone)", guild_only=True)

    # -- items -------------------------------------------------------------
    @item.command(name="add", description="Add an item to inventory (any item; homebrew weapon/armor stats allowed)")
    @app_commands.describe(**ITEM_OPTION_HELP)
    @app_commands.autocomplete(base=catalog_autocomplete, character=character_autocomplete)
    async def item_add(self, interaction: discord.Interaction, name: str,
                       quantity: app_commands.Range[int, 1, 100000] = 1,
                       weight: app_commands.Range[float, 0, 10000] | None = None,
                       unit: Literal["stone", "items", "coins"] = "items",
                       base: str | None = None, magic: app_commands.Range[int, -5, 10] = 0,
                       notes: str | None = None,
                       damage: str | None = None, size: WeaponSize | None = None,
                       weapon_type: WeaponType | None = None, range: str | None = None,
                       thrown: bool | None = None, armor_ac: app_commands.Range[int, 0, 12] | None = None,
                       armor_type: ArmorType | None = None,
                       character: str | None = None) -> None:
        ch = resolve_character(interaction, character)
        custom = act.custom_stats(damage, size, weapon_type, range, thrown, armor_ac, armor_type)
        await interaction.response.send_message(
            act.item_add(interaction, ch, name, quantity, weight, unit, base, magic, notes, custom))

    @item.command(name="remove", description="Remove (drop, use up, sell) an item")
    @app_commands.describe(item="Item to remove", quantity="How many (default: all of them)")
    @app_commands.autocomplete(item=inventory_autocomplete, character=character_autocomplete)
    async def item_remove(self, interaction: discord.Interaction, item: str,
                          quantity: app_commands.Range[int, 1, 100000] | None = None,
                          character: str | None = None) -> None:
        ch = resolve_character(interaction, character)
        await interaction.response.send_message(act.item_remove(interaction, ch, find_item(ch, item), quantity))

    @item.command(name="give", description="Give an item to another character or to an animal (anyone's)")
    @app_commands.describe(item="Item to give", to="The character or animal receiving it",
                           quantity="How many (default: all of them)", character="Who gives it (default: yours)")
    @app_commands.autocomplete(item=inventory_autocomplete, to=recipient_autocomplete,
                               character=character_autocomplete)
    async def item_give(self, interaction: discord.Interaction, item: str, to: str,
                        quantity: app_commands.Range[int, 1, 100000] | None = None,
                        character: str | None = None) -> None:
        ch = resolve_character(interaction, character)
        it = find_item(ch, item)
        target = resolve_recipient(interaction, to)
        await interaction.response.send_message(give(interaction, ch, it, quantity, target))

    @item.command(name="use", description="Use up some of a stack: arrows after a volley, a day of rations, torches")
    @app_commands.describe(item="What's used up", quantity="How many (default: 1)")
    @app_commands.autocomplete(item=inventory_autocomplete, character=character_autocomplete)
    async def item_use(self, interaction: discord.Interaction, item: str,
                       quantity: app_commands.Range[int, 1, 100000] = 1, character: str | None = None) -> None:
        ch = resolve_character(interaction, character)
        await interaction.response.send_message(act.item_use(interaction, ch, find_item(ch, item), quantity))

    @app_commands.command(name="eat", description="Eat a day's rations (standard first, as they spoil sooner)")
    @app_commands.guild_only()
    @app_commands.describe(days="How many days' worth (default: 1)")
    @app_commands.autocomplete(character=character_autocomplete)
    async def eat(self, interaction: discord.Interaction, days: app_commands.Range[int, 1, 365] = 1,
                  character: str | None = None) -> None:
        ch = resolve_character(interaction, character)
        await interaction.response.send_message(act.eat(interaction, ch, days))

    @item.command(name="list", description="Show inventory and encumbrance")
    @app_commands.autocomplete(character=character_autocomplete)
    async def item_list(self, interaction: discord.Interaction, character: str | None = None,
                        private: bool = False) -> None:
        ch = resolve_character(interaction, character, write=False)
        animals = storage(interaction).animals_owned_by(ch.id)
        await interaction.response.send_message(embed=embeds.inventory_embed(ch, animals),
                                                ephemeral=private)

    @item.command(name="edit", description="Change an item's name, weight, magic, notes, or weapon/armor stats")
    @app_commands.describe(**ITEM_OPTION_HELP, clear_stats="Remove all homebrew stats from the item")
    @app_commands.autocomplete(item=inventory_autocomplete, base=catalog_autocomplete,
                               character=character_autocomplete)
    async def item_edit(self, interaction: discord.Interaction, item: str, name: str | None = None,
                        weight: app_commands.Range[float, 0, 10000] | None = None,
                        unit: Literal["stone", "items", "coins"] | None = None,
                        magic: app_commands.Range[int, -5, 10] | None = None, notes: str | None = None,
                        quantity: app_commands.Range[int, 1, 100000] | None = None,
                        base: str | None = None,
                        damage: str | None = None, size: WeaponSize | None = None,
                        weapon_type: WeaponType | None = None, range: str | None = None,
                        thrown: bool | None = None, armor_ac: app_commands.Range[int, 0, 12] | None = None,
                        armor_type: ArmorType | None = None, clear_stats: bool = False,
                        character: str | None = None) -> None:
        ch = resolve_character(interaction, character)
        it = find_item(ch, item)
        new_custom = act.custom_stats(damage, size, weapon_type, range, thrown, armor_ac, armor_type)
        await interaction.response.send_message(act.item_edit(
            interaction, ch, it, name=name, weight=weight, unit=unit, magic=magic, notes=notes, quantity=quantity,
            base=base, new_custom=new_custom, clear_stats=clear_stats))

    # -- coins -------------------------------------------------------------
    @purse.command(name="add", description="Add coins")
    @app_commands.autocomplete(character=character_autocomplete)
    async def purse_add(self, interaction: discord.Interaction, amount: app_commands.Range[int, 1, 10_000_000],
                        coin: Coin = "gp", character: str | None = None) -> None:
        ch = resolve_character(interaction, character)
        await interaction.response.send_message(act.purse_add(interaction, ch, amount, coin))

    @purse.command(name="spend", description="Spend or lose coins (makes change from other coins if needed)")
    @app_commands.describe(make_change="If short of this coin, break larger coins or pay in smaller ones (default: on)")
    @app_commands.autocomplete(character=character_autocomplete)
    async def purse_spend(self, interaction: discord.Interaction, amount: app_commands.Range[int, 1, 10_000_000],
                          coin: Coin = "gp", make_change: bool = True, character: str | None = None) -> None:
        ch = resolve_character(interaction, character)
        await interaction.response.send_message(act.purse_spend(interaction, ch, amount, coin, make_change))

    @purse.command(name="set", description="Set coin counts directly")
    @app_commands.autocomplete(character=character_autocomplete)
    async def purse_set(self, interaction: discord.Interaction, pp: int | None = None, gp: int | None = None,
                        ep: int | None = None, sp: int | None = None, cp: int | None = None,
                        character: str | None = None) -> None:
        ch = resolve_character(interaction, character)
        await interaction.response.send_message(
            act.purse_set(interaction, ch, {"pp": pp, "gp": gp, "ep": ep, "sp": sp, "cp": cp}))

    # -- equipment ---------------------------------------------------------
    @app_commands.command(name="equip", description="Equip a weapon, armor, or shield (updates AC and attacks)")
    @app_commands.guild_only()
    @app_commands.describe(item="Weapon, armor, or shield from your inventory",
                           slot="Where to equip it (guessed if left out)")
    @app_commands.autocomplete(item=equippable_autocomplete, character=character_autocomplete)
    async def equip(self, interaction: discord.Interaction, item: str, slot: SlotChoice | None = None,
                    character: str | None = None) -> None:
        ch = resolve_character(interaction, character)
        await interaction.response.send_message(
            act.equip(interaction, ch, find_item(ch, item), SLOT_MAP[slot] if slot else None))

    @app_commands.command(name="unequip", description="Unequip a slot")
    @app_commands.guild_only()
    @app_commands.autocomplete(character=character_autocomplete)
    async def unequip(self, interaction: discord.Interaction,
                      slot: Literal["main hand", "off hand", "missile", "armor", "shield", "all"],
                      character: str | None = None) -> None:
        ch = resolve_character(interaction, character)
        key = {"main hand": "main", "off hand": "off"}.get(slot, slot)
        await interaction.response.send_message(act.unequip(interaction, ch, key, slot))


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(Inventory(bot))
