"""Character management: /create, /sheet, /character ..., /xp, /levelup."""
from __future__ import annotations

from typing import Literal

import discord
from discord import app_commands
from discord.ext import commands

from acks import embeds, rules
from acks.character import eligible_for

from .actions import upkeep as act

from .common import (UserError, any_character_autocomplete, catalog_autocomplete, character_autocomplete, guild_id,
                     is_judge, modal_error, page_embed, resolve_character, save, sheet_view, storage)
from .wizard import CreationWizard

Page = Literal["sheet", "inventory", "notes"]


async def _path_autocomplete(interaction: discord.Interaction, current: str) -> list[app_commands.Choice[str]]:
    try:
        ch = resolve_character(interaction, getattr(interaction.namespace, "character", None), write=False)
    except UserError:
        return []
    return [app_commands.Choice(name=p, value=p) for p in rules.power_paths(ch.cls.key)
            if current.lower() in p.lower()][:25]


async def _style_choice_autocomplete(interaction: discord.Interaction,
                                     current: str) -> list[app_commands.Choice[str]]:
    try:
        ch = resolve_character(interaction, getattr(interaction.namespace, "character", None), write=False)
    except UserError:
        return []
    out = []
    for picks in rules.style_choices(ch.cls):
        label = rules.style_choice_label(picks)
        if current.lower() in label.lower():
            out.append(app_commands.Choice(name=label, value=",".join(picks)))
    return out[:25]


async def _human_class_autocomplete(interaction: discord.Interaction,
                                    current: str) -> list[app_commands.Choice[str]]:
    """Human classes the normal man qualifies for."""
    try:
        ch = resolve_character(interaction, getattr(interaction.namespace, "character", None), write=False)
    except UserError:
        ch = None
    out = []
    for key in rules.HUMAN_CLASSES:
        c = rules.CLASSES[key]
        if ch and not eligible_for(c, ch.data["attributes"]):
            continue
        if current.lower() in c.name.lower():
            out.append(app_commands.Choice(name=c.name, value=key))
    return out[:25]


async def _henchman_autocomplete(interaction: discord.Interaction, current: str) -> list[app_commands.Choice[str]]:
    if interaction.guild_id is None:
        return []
    chars = storage(interaction).list_for_guild(interaction.guild_id)
    names = {c.id: c.name for c in chars}
    mine = {c.id for c in chars if c.data["owner_id"] == interaction.user.id}
    judge = is_judge(interaction)
    out = []
    for c in chars:
        if not c.employer_id or not (judge or c.id in mine or c.employer_id in mine):
            continue
        if current.lower() in c.name.lower():
            label = f"{c.name} — {embeds.level_label(c)}, henchman of {names.get(c.employer_id, '?')}"
            out.append(app_commands.Choice(name=label[:100], value=str(c.id)))
    return out[:25]


_class_key = act.human_class_key


class Characters(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    character = app_commands.Group(name="character", description="Manage your ACKS II characters",
                                   guild_only=True)

    # -- creation & display --------------------------------------------
    @app_commands.command(name="create", description="Create a new ACKS II character with a step-by-step wizard")
    @app_commands.guild_only()
    async def create(self, interaction: discord.Interaction) -> None:
        store, gid = storage(interaction), guild_id(interaction)
        # characters this player could employ a henchman under (a Judge can use anyone's)
        employers = store.list_for_guild(gid) if is_judge(interaction) else store.list_for_user(gid, interaction.user.id)
        wiz = CreationWizard(interaction.user, gid, employers)
        await interaction.response.send_message(embed=wiz.embed(), view=wiz, ephemeral=True)
        wiz.message = await interaction.original_response()

    @app_commands.command(name="sheet", description="Show a character sheet")
    @app_commands.guild_only()
    @app_commands.describe(character="Whose sheet (defaults to your active character)",
                           page="Which page to open", private="Only show it to you")
    @app_commands.autocomplete(character=any_character_autocomplete)
    async def sheet(self, interaction: discord.Interaction, character: str | None = None, page: Page = "sheet",
                    private: bool = False) -> None:
        ch = resolve_character(interaction, character, write=False)
        await interaction.response.send_message(embed=page_embed(ch, page, interaction.guild, storage(interaction)),
                                                view=sheet_view(ch, page), ephemeral=private)

    # -- /character group ------------------------------------------------
    @character.command(name="list", description="List your characters (Judges see everyone's)")
    async def list_(self, interaction: discord.Interaction) -> None:
        store = storage(interaction)
        gid = guild_id(interaction)
        chars = store.list_for_guild(gid) if is_judge(interaction) else store.list_for_user(gid, interaction.user.id)
        active = store.get_active(gid, interaction.user.id)
        if not chars:
            raise UserError("No characters yet. Start one with `/create`.")
        lines = []
        names = {c.id: c.name for c in store.list_for_guild(gid)}
        for c in chars:
            hp = c.data["hp"]
            mark = "⭐ " if active and c.id == active.id else ""
            hench = f", henchman of {names.get(c.employer_id, '?')}" if c.employer_id else ""
            owner = "" if c.data["owner_id"] == interaction.user.id else f" · <@{c.data['owner_id']}>"
            lines.append(f"{mark}**{c.name}** (#{c.id}) — {embeds.level_label(c)}{hench} · HP {hp['current']}/{hp['max']} "
                         f"· AC {c.ac()}{owner}")
        e = discord.Embed(title="Characters", description="\n".join(lines)[:4000], color=embeds.SHEET_COLOR)
        e.set_footer(text="⭐ = your active character")
        await interaction.response.send_message(embed=e, ephemeral=True)

    @character.command(name="select", description="Choose which of your characters commands act on")
    @app_commands.autocomplete(character=character_autocomplete)
    async def select(self, interaction: discord.Interaction, character: str) -> None:
        ch = resolve_character(interaction, character, write=True)
        await interaction.response.send_message(act.set_active(interaction, ch), ephemeral=True)

    @character.command(name="delete", description="Permanently delete a character")
    @app_commands.autocomplete(character=character_autocomplete)
    async def delete(self, interaction: discord.Interaction, character: str) -> None:
        ch = resolve_character(interaction, character, write=True)
        view = ConfirmDelete(interaction.user.id, ch.id, ch.name)
        await interaction.response.send_message(
            f"Really delete **{ch.name}** ({embeds.level_label(ch)})? This can't be undone.", view=view,
            ephemeral=True)

    @character.command(name="edit", description="Edit name, alignment, homeland and description")
    @app_commands.autocomplete(character=character_autocomplete)
    async def edit(self, interaction: discord.Interaction, character: str | None = None) -> None:
        ch = resolve_character(interaction, character)
        await interaction.response.send_modal(EditDetailsModal(ch))

    @character.command(name="notes", description="Edit free-form notes (spells, languages, contacts...)")
    @app_commands.autocomplete(character=character_autocomplete)
    async def notes(self, interaction: discord.Interaction, character: str | None = None) -> None:
        ch = resolve_character(interaction, character)
        await interaction.response.send_modal(NotesModal(ch))

    @character.command(name="attributes", description="Set attribute scores (corrections, aging, magic)")
    @app_commands.autocomplete(character=character_autocomplete)
    @app_commands.describe(str_="Strength", int_="Intellect", wil="Will", dex="Dexterity", con="Constitution",
                           cha="Charisma")
    @app_commands.rename(str_="str", int_="int")
    async def attributes(self, interaction: discord.Interaction,
                         str_: app_commands.Range[int, 3, 18] | None = None,
                         int_: app_commands.Range[int, 3, 18] | None = None,
                         wil: app_commands.Range[int, 3, 18] | None = None,
                         dex: app_commands.Range[int, 3, 18] | None = None,
                         con: app_commands.Range[int, 3, 18] | None = None,
                         cha: app_commands.Range[int, 3, 18] | None = None,
                         character: str | None = None) -> None:
        ch = resolve_character(interaction, character)
        scores = dict(zip(rules.ATTRIBUTES, (str_, int_, wil, dex, con, cha)))
        await interaction.response.send_message(act.set_attributes(interaction, ch, scores))

    @character.command(name="set_level", description="Set level directly (Judge corrections). Use /levelup normally.")
    @app_commands.autocomplete(character=character_autocomplete)
    async def set_level(self, interaction: discord.Interaction, level: app_commands.Range[int, 1, 14],
                        character: str | None = None) -> None:
        ch = resolve_character(interaction, character)
        await interaction.response.send_message(act.set_level(interaction, ch, level))

    @character.command(name="barbarian", description="Set a barbarian's region and damage-bonus type")
    @app_commands.autocomplete(character=character_autocomplete)
    async def barbarian(self, interaction: discord.Interaction,
                        region: Literal["jutland", "skysostan", "ivory"] | None = None,
                        damage_bonus: Literal["melee", "missile"] | None = None,
                        character: str | None = None) -> None:
        ch = resolve_character(interaction, character)
        if ch.cls.key != "barbarian":
            raise UserError(f"**{ch.name}** isn't a barbarian.")
        if region:
            ch.options["barbarian_region"] = region
        if damage_bonus:
            ch.options["barbarian_damage"] = damage_bonus
        save(interaction, ch)
        r = rules.BARBARIAN_REGIONS.get(ch.options.get("barbarian_region", ""), {})
        await interaction.response.send_message(
            f"🪓 **{ch.name}**: region {r.get('label', 'unset')}, damage bonus on "
            f"{ch.options.get('barbarian_damage', 'melee')} attacks.")

    @character.command(name="training",
                       description="Extra armor, weapons, or fighting styles from class choices and powers")
    @app_commands.describe(
        armor="Heaviest armor the character may wear (e.g. from a sigil or class power)",
        add_weapon="A weapon the character is trained in beyond the class list",
        remove_weapon="Undo an added weapon",
        style_choice="The fighting style(s) your class picks (e.g. dual weapons OR weapon and shield)",
        dual="Grant or remove the dual weapon style (class powers, Judge rulings)",
        two_handed="Two-handed weapon style", weapon_and_shield="Weapon and shield style",
        reset="Clear all training changes and go back to the class defaults")
    @app_commands.autocomplete(add_weapon=catalog_autocomplete, style_choice=_style_choice_autocomplete,
                               character=character_autocomplete)
    async def training(self, interaction: discord.Interaction,
                       armor: Literal["class default", "very light", "light", "medium", "heavy"] | None = None,
                       add_weapon: str | None = None, remove_weapon: str | None = None,
                       style_choice: str | None = None, dual: bool | None = None, two_handed: bool | None = None,
                       weapon_and_shield: bool | None = None, reset: bool = False,
                       character: str | None = None) -> None:
        ch = resolve_character(interaction, character)
        await interaction.response.send_message(act.training(
            interaction, ch, armor=armor, add_weapon=add_weapon, remove_weapon=remove_weapon,
            style_choice=style_choice, dual=dual, two_handed=two_handed, weapon_and_shield=weapon_and_shield,
            reset=reset))

    @character.command(name="powers", description="List class powers for the character's level")
    @app_commands.describe(all_levels="Also describe the powers still to come", private="Only show it to you")
    @app_commands.autocomplete(character=any_character_autocomplete)
    async def powers(self, interaction: discord.Interaction, all_levels: bool = False, private: bool = False,
                     character: str | None = None) -> None:
        ch = resolve_character(interaction, character, write=False)
        e = embeds.powers_embed(ch, all_levels)
        paths = rules.power_paths(ch.cls.key)
        if paths and not ch.options.get("power_path"):
            e.description = (f"This class follows one of: **{', '.join(paths)}**. Pick it with "
                             f"`/character path` to see that path's powers.")
        await interaction.response.send_message(embed=e, ephemeral=private)

    @character.command(name="path", description="Choose a tradition, sect, dark path, or sigil (decides path powers)")
    @app_commands.autocomplete(path=_path_autocomplete, character=character_autocomplete)
    async def path(self, interaction: discord.Interaction, path: str, character: str | None = None) -> None:
        ch = resolve_character(interaction, character)
        await interaction.response.send_message(act.set_path(interaction, ch, path))

    @character.command(name="give", description="Hand a character to another player (Judges only)")
    @app_commands.autocomplete(character=any_character_autocomplete)
    async def give(self, interaction: discord.Interaction, character: str, player: discord.Member) -> None:
        if not is_judge(interaction):
            raise UserError("Only a Judge can reassign characters.")
        ch = resolve_character(interaction, character, write=True)
        await interaction.response.send_message(act.give_to_player(interaction, ch, player))

    @character.command(name="promote", description="Promote a henchman to a full party member")
    @app_commands.describe(character="The henchman")
    @app_commands.autocomplete(character=_henchman_autocomplete)
    async def promote(self, interaction: discord.Interaction, character: str) -> None:
        ch = resolve_character(interaction, character, write=False)
        await interaction.response.send_message(act.promote(interaction, ch))

    # -- experience --------------------------------------------------------
    @app_commands.command(name="xp", description="Award (or remove) experience points")
    @app_commands.guild_only()
    @app_commands.describe(amount="XP to add (negative to remove)",
                           apply_bonus="Apply the key-attribute XP bonus (default yes)")
    @app_commands.autocomplete(character=character_autocomplete)
    async def xp(self, interaction: discord.Interaction, amount: int, apply_bonus: bool = True,
                 character: str | None = None) -> None:
        ch = resolve_character(interaction, character)
        await interaction.response.send_message(act.xp(interaction, ch, amount, apply_bonus))

    @app_commands.command(name="levelup", description="Advance a level and re-roll hit points")
    @app_commands.guild_only()
    @app_commands.describe(force="Judge only: level up even without enough XP",
                           into="Normal men only: the human class they become at 1st level")
    @app_commands.autocomplete(character=character_autocomplete, into=_human_class_autocomplete)
    async def levelup(self, interaction: discord.Interaction, force: bool = False, into: str | None = None,
                      character: str | None = None) -> None:
        ch = resolve_character(interaction, character)
        await interaction.response.send_message(embed=act.levelup(interaction, ch, force, into))


class ConfirmDelete(discord.ui.View):
    def __init__(self, user_id: int, char_id: int, name: str):
        super().__init__(timeout=60)
        self.user_id, self.char_id, self.name = user_id, char_id, name

    @discord.ui.button(label="Delete forever", style=discord.ButtonStyle.danger, emoji="🗑️")
    async def confirm(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        orphans, released = storage(interaction).delete(self.char_id)
        self.stop()
        note = ("\n-# Their animals now have no owner: " + ", ".join(f"**{a.name}**" for a in orphans)
                + ". Give them a new one with `/animal edit owner:`.") if orphans else ""
        if released:
            note += ("\n-# Their henchmen are no longer employed: " + ", ".join(f"**{h.name}**" for h in released)
                     + ".")
        await interaction.response.edit_message(content=f"🗑️ **{self.name}** has been deleted.{note}", view=None)

    @discord.ui.button(label="Keep", style=discord.ButtonStyle.secondary)
    async def cancel(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        self.stop()
        await interaction.response.edit_message(content="Kept.", view=None)


class EditDetailsModal(discord.ui.Modal, title="Edit character"):
    char_name = discord.ui.TextInput(label="Name", max_length=60)
    alignment = discord.ui.TextInput(label="Alignment", max_length=20, required=False)
    homeland = discord.ui.TextInput(label="Homeland", required=False, max_length=60)
    sex_age = discord.ui.TextInput(label="Sex and age (e.g. 'Female, 22')", required=False, max_length=40)
    bio = discord.ui.TextInput(label="Appearance, background, personality", required=False,
                               style=discord.TextStyle.paragraph, max_length=1000)

    def __init__(self, ch, on_done=None):
        super().__init__()
        self.char_id = ch.id
        self.on_done = on_done   # optional coroutine(interaction, ch) run instead of the usual reply
        d = ch.data
        self.char_name.default = d["name"]
        self.alignment.default = d.get("alignment") or None
        self.homeland.default = d.get("homeland") or None
        self.sex_age.default = ", ".join(x for x in (d.get("sex"), str(d.get("age") or "")) if x) or None
        self.bio.default = d.get("description") or None

    async def on_submit(self, interaction: discord.Interaction) -> None:
        ch = resolve_character(interaction, f"#{self.char_id}")
        d = ch.data
        d["name"] = self.char_name.value.strip() or d["name"]
        d["alignment"] = self.alignment.value.strip()
        d["homeland"] = self.homeland.value.strip()
        parts = [p.strip() for p in self.sex_age.value.split(",")]
        d["sex"] = parts[0] if parts and parts[0] else ""
        d["age"] = parts[1] if len(parts) > 1 else ""
        d["description"] = self.bio.value.strip()
        save(interaction, ch)
        if self.on_done:
            await self.on_done(interaction, ch)
        else:
            await interaction.response.send_message(f"📝 Updated **{ch.name}**.", ephemeral=True)

    async def on_error(self, interaction: discord.Interaction, error: Exception) -> None:
        await modal_error(interaction, error)


class NotesModal(discord.ui.Modal, title="Character notes"):
    text = discord.ui.TextInput(label="Notes", style=discord.TextStyle.paragraph, required=False,
                                max_length=4000)

    def __init__(self, ch, on_done=None):
        super().__init__()
        self.char_id = ch.id
        self.on_done = on_done
        self.text.default = ch.data.get("notes") or None

    async def on_submit(self, interaction: discord.Interaction) -> None:
        ch = resolve_character(interaction, f"#{self.char_id}")
        ch.data["notes"] = self.text.value
        save(interaction, ch)
        if self.on_done:
            await self.on_done(interaction, ch)
        else:
            await interaction.response.send_message(f"📖 Notes saved for **{ch.name}**.", ephemeral=True)

    async def on_error(self, interaction: discord.Interaction, error: Exception) -> None:
        await modal_error(interaction, error)


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(Characters(bot))
