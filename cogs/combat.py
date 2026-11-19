"""Dice: /mattack, /rattack, /save_*, /initiative, /roll.

The work is done in cogs/actions/combat.py, shared with the clickable panels (/menu).
"""
from __future__ import annotations

from typing import Literal

import discord
from discord import app_commands
from discord.ext import commands

from acks import surprise as surprise_rules

from .actions import combat as act
from .common import UserError, character_autocomplete, resolve_character

Foe = Literal["goblinoid or giant", "human or demi-human", "ooze or vermin", "evil creature"]
FOE_KEYS = act.FOE_KEYS
SaveSource = Literal["evil creature", "ooze or vermin"]
SAVE_SOURCE_KEYS = act.SAVE_SOURCE_KEYS
SAVE_HELP = {"source": "Who or what caused it (paladin aura vs evil, Vermin-Slaying vs vermin)",
             "agility": "Agility could help avoid it, e.g. pit traps (Acrobatics +2)"}


async def _ammo_autocomplete(interaction: discord.Interaction, current: str) -> list[app_commands.Choice[str]]:
    """Stacks of the ammunition the equipped missile weapon shoots."""
    try:
        ch = resolve_character(interaction, getattr(interaction.namespace, "character", None), write=False)
    except UserError:
        return []
    return [app_commands.Choice(name=f"{it['name']} ×{it['qty']}"[:100], value=str(it["id"]))
            for it in act.ammo_stacks(ch) if current.lower() in it["name"].lower()][:25]


class Combat(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @app_commands.command(name="mattack", description="Melee attack with your equipped weapon(s)")
    @app_commands.guild_only()
    @app_commands.describe(target_ac="Target's Armor Class",
                           situational="Extra modifier (e.g. +2 flanking, +1 higher ground)",
                           backstab="Backstab/ambush a vulnerable target (+4, extra damage dice)",
                           raging="In a berserker rage (Berserkergang: +2 to hit, -2 AC)",
                           mounted="Attacking from horseback (Mounted Combat: +1)",
                           blind="Blinded or the target is invisible (-4, or -2 with Blind Fighting)",
                           foe="Target type, for Goblin-/Kin-/Vermin-Slaying and the paladin's aura")
    @app_commands.autocomplete(character=character_autocomplete)
    async def mattack(self, interaction: discord.Interaction, target_ac: app_commands.Range[int, -10, 30],
                      situational: int = 0, backstab: bool = False, raging: bool = False, mounted: bool = False,
                      blind: bool = False, foe: Foe | None = None, character: str | None = None) -> None:
        ch = resolve_character(interaction, character)
        await interaction.response.send_message(
            embed=act.melee(ch, target_ac, situational, backstab, raging, mounted, blind, foe))

    @app_commands.command(name="rattack", description="Missile attack with your equipped ranged weapon")
    @app_commands.guild_only()
    @app_commands.describe(target_ac="Target's Armor Class", range="Range band (medium -2, long -5)",
                           situational="Extra modifier (e.g. -2 waist-high cover, -4 chest-high cover)",
                           backstab="Backstab/ambush a vulnerable target (short range, or long with Sniping)",
                           raging="In a berserker rage (Berserkergang: +2 with thrown weapons)",
                           mounted="Shooting from horseback (Mounted Combat: +1)",
                           blind="Blinded or the target is invisible (-4, or -2 with Blind Fighting)",
                           foe="Target type, for Goblin-/Kin-/Vermin-Slaying and the paladin's aura",
                           ammo="Which arrows/bolts/stones to shoot (default: the biggest stack)",
                           use_ammo="Use up an arrow, bolt, stone, or the thrown weapon (default: yes)")
    @app_commands.autocomplete(character=character_autocomplete, ammo=_ammo_autocomplete)
    async def rattack(self, interaction: discord.Interaction, target_ac: app_commands.Range[int, -10, 30],
                      range: Literal["short", "medium", "long"] = "short", situational: int = 0,
                      backstab: bool = False, raging: bool = False, mounted: bool = False, blind: bool = False,
                      foe: Foe | None = None, ammo: str | None = None, use_ammo: bool = True,
                      character: str | None = None) -> None:
        ch = resolve_character(interaction, character)
        await interaction.response.send_message(embed=act.missile(
            interaction, ch, target_ac, range, situational, backstab, raging, mounted, blind, foe, ammo, use_ammo))

    async def _save(self, interaction: discord.Interaction, save: str, situational: int, source: str | None,
                    agility: bool, character: str | None) -> None:
        ch = resolve_character(interaction, character)
        await interaction.response.send_message(embed=act.saving_throw(ch, save, situational, source, agility))

    @app_commands.command(name="save_paralysis", description="Paralysis save (paralysis, petrification, sleep, fear)")
    @app_commands.guild_only()
    @app_commands.describe(situational="Extra modifier, e.g. -2 per size category smaller", **SAVE_HELP)
    @app_commands.autocomplete(character=character_autocomplete)
    async def save_paralysis(self, interaction: discord.Interaction, situational: int = 0,
                             source: SaveSource | None = None, agility: bool = False,
                             character: str | None = None) -> None:
        await self._save(interaction, "paralysis", situational, source, agility, character)

    @app_commands.command(name="save_death", description="Death save (instant death, disease, poison, blindness)")
    @app_commands.guild_only()
    @app_commands.describe(situational="Extra modifier", **SAVE_HELP)
    @app_commands.autocomplete(character=character_autocomplete)
    async def save_death(self, interaction: discord.Interaction, situational: int = 0,
                         source: SaveSource | None = None, agility: bool = False,
                         character: str | None = None) -> None:
        await self._save(interaction, "death", situational, source, agility, character)

    @app_commands.command(name="save_blast", description="Blast save (fireballs, breath weapons, collapses)")
    @app_commands.guild_only()
    @app_commands.describe(situational="Extra modifier, e.g. cover", **SAVE_HELP)
    @app_commands.autocomplete(character=character_autocomplete)
    async def save_blast(self, interaction: discord.Interaction, situational: int = 0,
                         source: SaveSource | None = None, agility: bool = False,
                         character: str | None = None) -> None:
        await self._save(interaction, "blast", situational, source, agility, character)

    @app_commands.command(name="save_implements", description="Implements save (wands, rods, staffs, rings)")
    @app_commands.guild_only()
    @app_commands.describe(situational="Extra modifier", **SAVE_HELP)
    @app_commands.autocomplete(character=character_autocomplete)
    async def save_implements(self, interaction: discord.Interaction, situational: int = 0,
                              source: SaveSource | None = None, agility: bool = False,
                              character: str | None = None) -> None:
        await self._save(interaction, "implements", situational, source, agility, character)

    @app_commands.command(name="save_spells", description="Spells save (any other cast spell)")
    @app_commands.guild_only()
    @app_commands.describe(situational="Extra modifier", **SAVE_HELP)
    @app_commands.autocomplete(character=character_autocomplete)
    async def save_spells(self, interaction: discord.Interaction, situational: int = 0,
                          source: SaveSource | None = None, agility: bool = False,
                          character: str | None = None) -> None:
        await self._save(interaction, "spells", situational, source, agility, character)

    @app_commands.command(name="initiative", description="Roll initiative (1d6 + modifiers)")
    @app_commands.guild_only()
    @app_commands.describe(casting="Casting a spell this round (Battle Magic +1; Combat Reflexes doesn't apply)")
    @app_commands.autocomplete(character=character_autocomplete)
    async def initiative(self, interaction: discord.Interaction, situational: int = 0, casting: bool = False,
                         character: str | None = None) -> None:
        ch = resolve_character(interaction, character)
        await interaction.response.send_message(embed=act.initiative(ch, situational, casting))

    @app_commands.command(name="surprise",
                          description="Roll surprise for the whole party, with class powers, proficiencies, and gear")
    @app_commands.guild_only()
    @app_commands.describe(situation="What the party knew and can see (Surprise Matrix)",
                           where="Dwarves get +1 underground, elves +1 in the wilderness",
                           group="One roll for the party with the average bonus (explorers roll on their own)",
                           modifier="Any other modifier for everyone",
                           stealthy_enemies="Foes impose -2 (natural stealth, hiding, sneaking, camouflage)",
                           wide_formation="Wilderness formation wider than 15' (-1)",
                           in_darkness="The party can't see (-2, not with Blind Fighting)",
                           helmets="Heavy helmets give -1 (default: counted)",
                           animals="The party's animals roll too (default: yes)")
    @app_commands.choices(
        situation=[app_commands.Choice(name=f"{label}{f' ({v:+d})' if v else ''}", value=k)
                   for k, (label, v) in surprise_rules.SITUATIONS.items()],
        where=[app_commands.Choice(name=label, value=k) for k, label in surprise_rules.PLACES.items()])
    async def surprise(self, interaction: discord.Interaction, situation: str = "los", where: str = "other",
                       group: bool = False, modifier: app_commands.Range[int, -10, 10] = 0,
                       stealthy_enemies: bool = False, wide_formation: bool = False, in_darkness: bool = False,
                       helmets: bool = True, animals: bool = True) -> None:
        e, note = await act.party_surprise(interaction, situation, where, group=group, modifier=modifier,
                                           enemy_stealth=stealthy_enemies, wide=wide_formation, blind=in_darkness,
                                           helmets=helmets, animals=animals)
        await interaction.response.send_message(content=note or None, embed=e)

    @app_commands.command(name="roll", description="Roll dice, e.g. 1d20+2, 3d6, 4d6kh3")
    @app_commands.describe(dice="Dice expression", reason="What the roll is for")
    async def roll_cmd(self, interaction: discord.Interaction, dice: str, reason: str | None = None) -> None:
        await interaction.response.send_message(embed=act.roll_dice(interaction.user.display_name, dice, reason))

    @app_commands.command(name="throw", description="Roll a proficiency or other d20 throw against a target")
    @app_commands.describe(target="Target number (e.g. 11 for an 11+ throw)", modifier="Total modifier",
                           reason="What the throw is for")
    async def throw(self, interaction: discord.Interaction, target: int, modifier: int = 0,
                    reason: str | None = None) -> None:
        await interaction.response.send_message(
            embed=act.throw(interaction.user.display_name, target, modifier, reason))


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(Combat(bot))
