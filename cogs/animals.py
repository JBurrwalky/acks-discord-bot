"""Animal sheets: /animal create, sheet, list, edit, attack, barding, item ..., ability ..., routine ...

The work is done in cogs/actions/animals.py, shared with the clickable panels (/menu).
"""
from __future__ import annotations

from typing import Literal

import discord
from discord import app_commands
from discord.ext import commands

from acks import embeds, rules
from acks.animal import Animal, attack_label

from .actions import animals as act
from .actions.animals import check_name, owner_name, resolve_animal, save_animal
from .common import (UserError, any_character_autocomplete, character_autocomplete, give, guild_id, is_judge,
                     recipient_autocomplete, resolve_character, resolve_recipient, storage)

Size = Literal["man-sized", "large", "huge", "gigantic", "colossal"]
Material = Literal["leather", "scale", "chain", "lamellar", "plate"]
PRESET_CHOICES = [app_commands.Choice(name=p.name, value=p.key) for p in rules.ANIMAL_PRESETS.values()]

STAT_HELP = {
    "kind": "e.g. Medium warhorse, War dog",
    "owner": "Owning character (listed on their Inventory page)",
    "hd": "Hit Dice: 2, 1/2, 3+1...",
    "ac": "Natural AC, before barding",
    "attacks": "e.g. 2 hoof 1d6, bite 1d4",
    "attack_throw": "Default: from Hit Dice",
    "save_as": "e.g. F1",
    "speed": "Exploration speed (feet/turn), e.g. 180",
    "normal_load": "Stone carried at full speed",
    "max_load": "Stone carried at half speed (default 2× normal)",
    "size": "For barding weight",
    "food": "Stone/day (default normal load / 10)",
    "water": "Stone/day (default normal load / 5)",
}


# ---------------------------------------------------------------------------
# Autocomplete
# ---------------------------------------------------------------------------

async def _animal_choices(interaction: discord.Interaction, current: str, write: bool) -> list[app_commands.Choice[str]]:
    if interaction.guild_id is None:
        return []
    store = storage(interaction)
    char_players = {c.id: c.data["owner_id"] for c in store.list_for_guild(interaction.guild_id)}
    judge = is_judge(interaction)
    cur = current.casefold()
    out = []
    for a in store.animals_for_guild(interaction.guild_id):
        player = char_players.get(a.owner_char, a.data["user_id"]) if a.owner_char is not None else a.data["user_id"]
        mine = player == interaction.user.id
        if write and not (mine or judge):
            continue
        if cur in a.name.casefold() or cur in a.data["kind"].casefold():
            label = f"{a.name} — {a.data['kind']}" + ("" if mine else " (other player)")
            out.append(app_commands.Choice(name=label[:100], value=str(a.id)))
    return out[:25]


async def animal_autocomplete(interaction: discord.Interaction, current: str) -> list[app_commands.Choice[str]]:
    return await _animal_choices(interaction, current, write=True)


async def any_animal_autocomplete(interaction: discord.Interaction, current: str) -> list[app_commands.Choice[str]]:
    return await _animal_choices(interaction, current, write=False)


def _animal_from_namespace(interaction: discord.Interaction) -> Animal | None:
    ref = getattr(interaction.namespace, "animal", None)
    if not ref:
        return None
    try:
        return resolve_animal(interaction, ref, write=False)
    except UserError:
        return None


async def animal_item_autocomplete(interaction: discord.Interaction, current: str) -> list[app_commands.Choice[str]]:
    a = _animal_from_namespace(interaction)
    if not a:
        return []
    only_barding = interaction.command is not None and interaction.command.name == "equip"
    out = []
    for it in a.items():
        if only_barding and it.get("kind") != "barding":
            continue
        label = f"#{it['id']} {it['name']}" + (f" ×{it['qty']}" if it["qty"] != 1 else "")
        if current.casefold().lstrip("#") in label.casefold():
            out.append(app_commands.Choice(name=label[:100], value=str(it["id"])))
    return out[:25]


async def attack_autocomplete(interaction: discord.Interaction, current: str) -> list[app_commands.Choice[str]]:
    a = _animal_from_namespace(interaction)
    if not a:
        return []
    return [app_commands.Choice(name=f"{'or ' if at.get('alt') else ''}{attack_label(at)} {at['damage']}"[:100],
                                value=str(i))
            for i, at in enumerate(a.attacks(), 1) if current.casefold() in at["name"].casefold()][:25]


async def ability_autocomplete(interaction: discord.Interaction, current: str) -> list[app_commands.Choice[str]]:
    a = _animal_from_namespace(interaction)
    if not a:
        return []
    return [app_commands.Choice(name=f"{i}. {t}"[:100], value=str(i))
            for i, t in enumerate(a.data["abilities"], 1) if current.casefold() in t.casefold()][:25]


# ---------------------------------------------------------------------------
# The cog
# ---------------------------------------------------------------------------

class Animals(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    animal = app_commands.Group(name="animal", description="Animal sheets: mounts, pack animals, war dogs...",
                                guild_only=True)
    item = app_commands.Group(name="item", description="An animal's packs and gear", parent=animal)
    ability = app_commands.Group(name="ability", description="An animal's special powers and abilities",
                                 parent=animal)
    routine = app_commands.Group(name="routine", description="An animal's attack routine", parent=animal)

    # -- create, show, list ---------------------------------------------------
    @animal.command(name="create", description="Create an animal sheet (mount, pack animal, war dog...)")
    @app_commands.describe(name="Unique name", preset="Fill in the book's stats", hp="Default: rolled",
                           war_trained="+2 morale (and an extra hoof for horses)", **STAT_HELP)
    @app_commands.rename(save_as="save")
    @app_commands.choices(preset=PRESET_CHOICES)
    @app_commands.autocomplete(owner=character_autocomplete)
    async def create(self, interaction: discord.Interaction, name: str, preset: str | None = None,
                     war_trained: bool = False, kind: str | None = None, owner: str | None = None,
                     hd: str | None = None, hp: app_commands.Range[int, 1, 2000] | None = None,
                     ac: app_commands.Range[int, -5, 30] | None = None, attacks: str | None = None,
                     attack_throw: app_commands.Range[int, -10, 20] | None = None,
                     save_as: str | None = None, morale: app_commands.Range[int, -6, 6] | None = None,
                     speed: app_commands.Range[int, 0, 2000] | None = None,
                     normal_load: app_commands.Range[float, 0, 100000] | None = None,
                     max_load: app_commands.Range[float, 0, 100000] | None = None, size: Size | None = None,
                     food: app_commands.Range[float, 0, 1000] | None = None,
                     water: app_commands.Range[float, 0, 1000] | None = None) -> None:
        a, msg = act.create(interaction, name, preset, war_trained, hp, kind=kind, owner=owner, hd=hd, ac=ac,
                            attacks=attacks, attack_throw=attack_throw, save_as=save_as, morale=morale, speed=speed,
                            normal_load=normal_load, max_load=max_load, size=size, food=food, water=water)
        todo = "attacks with `/animal routine add`, " if not a.attacks() else ""
        await interaction.response.send_message(
            f"{msg} Add {todo}gear with `/animal item add` and barding with `/animal barding`.",
            embed=embeds.animal_embed(a, owner_name(storage(interaction), a)))

    @animal.command(name="sheet", description="Show an animal's sheet")
    @app_commands.describe(private="Only show it to you")
    @app_commands.autocomplete(animal=any_animal_autocomplete)
    async def sheet(self, interaction: discord.Interaction, animal: str, private: bool = False) -> None:
        a = resolve_animal(interaction, animal, write=False)
        await interaction.response.send_message(embed=embeds.animal_embed(a, owner_name(storage(interaction), a)),
                                                ephemeral=private)

    @animal.command(name="list", description="List the server's animals, or one character's")
    @app_commands.describe(character="Only this character's animals")
    @app_commands.autocomplete(character=any_character_autocomplete)
    async def list_(self, interaction: discord.Interaction, character: str | None = None) -> None:
        store = storage(interaction)
        if character:
            ch = resolve_character(interaction, character, write=False)
            animals, title = store.animals_owned_by(ch.id), f"🐴 {ch.name}'s animals"
        else:
            animals, title = store.animals_for_guild(guild_id(interaction)), "🐴 Animals"
        if not animals:
            raise UserError("No animals yet. Make one with `/animal create`.")
        names = {c.id: c.name for c in store.list_for_guild(guild_id(interaction))}
        lines = [embeds.animal_line(a) + (f" · {names[a.owner_char]}" if not character and a.owner_char in names
                                          else "") for a in animals]
        e = discord.Embed(title=title, description="\n".join(lines)[:4000], color=embeds.SHEET_COLOR)
        await interaction.response.send_message(embed=e, ephemeral=True)

    @animal.command(name="edit", description="Change an animal's name, owner, stats, or notes")
    @app_commands.describe(clear_owner="Remove its owner", notes="Replaces the old notes",
                           **(STAT_HELP | {"attacks": "Replaces the whole routine, e.g. 2 hoof 1d6"}))
    @app_commands.rename(save_as="save")
    @app_commands.autocomplete(animal=animal_autocomplete, owner=character_autocomplete)
    async def edit(self, interaction: discord.Interaction, animal: str, name: str | None = None,
                   kind: str | None = None, owner: str | None = None, clear_owner: bool = False,
                   hd: str | None = None, hp_max: app_commands.Range[int, 1, 2000] | None = None,
                   ac: app_commands.Range[int, -5, 30] | None = None, attacks: str | None = None,
                   attack_throw: app_commands.Range[int, -10, 20] | None = None, save_as: str | None = None,
                   morale: app_commands.Range[int, -6, 6] | None = None,
                   speed: app_commands.Range[int, 0, 2000] | None = None,
                   normal_load: app_commands.Range[float, 0, 100000] | None = None,
                   max_load: app_commands.Range[float, 0, 100000] | None = None, size: Size | None = None,
                   food: app_commands.Range[float, 0, 1000] | None = None,
                   water: app_commands.Range[float, 0, 1000] | None = None,
                   notes: app_commands.Range[str, 0, 1000] | None = None) -> None:
        store = storage(interaction)
        a = resolve_animal(interaction, animal)
        if name is not None:
            a.data["name"] = check_name(store, a.data["guild_id"], name, except_id=a.id)
        if clear_owner:
            a.data["owner_char"] = None
        act.apply_stats(interaction, a, kind=kind, owner=owner, hd=hd, ac=ac, attacks=attacks,
                        attack_throw=attack_throw, save_as=save_as, morale=morale, speed=speed,
                        normal_load=normal_load, max_load=max_load, size=size, food=food, water=water)
        if hp_max is not None:
            a.set_max_hp(hp_max)
        if notes is not None:
            a.data["notes"] = notes.strip()
        save_animal(interaction, a)
        await interaction.response.send_message(f"📝 Updated **{a.name}**.",
                                                embed=embeds.animal_embed(a, owner_name(store, a)))

    @animal.command(name="delete", description="Permanently delete an animal")
    @app_commands.autocomplete(animal=animal_autocomplete)
    async def delete(self, interaction: discord.Interaction, animal: str) -> None:
        a = resolve_animal(interaction, animal)
        await interaction.response.send_message(
            f"Really delete **{a.name}** ({a.data['kind']}) and everything it carries? This can't be undone.",
            view=ConfirmDeleteAnimal(interaction.user.id, a.id, a.name), ephemeral=True)

    # -- hit points and attacks ---------------------------------------------
    @animal.command(name="hp", description="Damage, heal, or set an animal's hit points")
    @app_commands.describe(set="Set current HP")
    @app_commands.autocomplete(animal=any_animal_autocomplete)
    async def hp(self, interaction: discord.Interaction, animal: str,
                 damage: app_commands.Range[int, 1, 2000] | None = None,
                 heal: app_commands.Range[int, 1, 2000] | None = None,
                 set: app_commands.Range[int, 0, 2000] | None = None) -> None:
        a = resolve_animal(interaction, animal, write="use")
        await interaction.response.send_message(act.set_hp(interaction, a, damage, heal, set))

    @animal.command(name="attack", description="Roll an animal's attack routine (or one attack) against an AC")
    @app_commands.describe(attack="Just this attack (default: all)", situational="Modifier to every attack")
    @app_commands.autocomplete(animal=any_animal_autocomplete, attack=attack_autocomplete)
    async def attack(self, interaction: discord.Interaction, animal: str, target_ac: app_commands.Range[int, -10, 30],
                     attack: str | None = None, situational: int = 0) -> None:
        a = resolve_animal(interaction, animal, write="use")
        which = act.pick(a.attacks(), attack, "attack", a) if attack and a.attacks() else None
        await interaction.response.send_message(embed=act.attack(a, target_ac, which, situational))

    # -- barding --------------------------------------------------------------
    @animal.command(name="barding", description="Add book barding (weighed for the animal's size) and put it on")
    @app_commands.describe(material="Leather +1, scale +2, chain +3, lamellar +4, plate +5 AC",
                           half="Half weight; no AC when flanked", spiked="+1 damage per die",
                           equip="Put it on now", size="Default: the animal's size")
    @app_commands.autocomplete(animal=any_animal_autocomplete)
    async def barding(self, interaction: discord.Interaction, animal: str, material: Material, half: bool = False,
                      spiked: bool = False, magic: app_commands.Range[int, 0, 5] = 0, equip: bool = True,
                      size: Size | None = None) -> None:
        a = resolve_animal(interaction, animal, write="use")
        await interaction.response.send_message(act.add_barding(interaction, a, material, half, spiked, magic, equip,
                                                                size))

    @animal.command(name="equip", description="Put barding from the animal's gear on it")
    @app_commands.autocomplete(animal=any_animal_autocomplete, item=animal_item_autocomplete)
    async def equip(self, interaction: discord.Interaction, animal: str, item: str) -> None:
        a = resolve_animal(interaction, animal, write="use")
        await interaction.response.send_message(act.equip_barding(interaction, a, act.find_item(a, item)))

    @animal.command(name="unequip", description="Take an animal's barding off (it stays in its gear)")
    @app_commands.autocomplete(animal=any_animal_autocomplete)
    async def unequip(self, interaction: discord.Interaction, animal: str) -> None:
        a = resolve_animal(interaction, animal, write="use")
        await interaction.response.send_message(act.unequip_barding(interaction, a))

    # -- /animal item ---------------------------------------------------------
    @item.command(name="add", description="Load gear onto an animal (counts against its load)")
    @app_commands.describe(weight="Weight of each (default: its usual weight)", unit="6 items or 1,000 coins = 1 stone",
                           barding_ac="Makes it barding with this AC bonus", spiked="Barding: +1 damage per die")
    @app_commands.autocomplete(animal=any_animal_autocomplete)
    async def item_add(self, interaction: discord.Interaction, animal: str, name: app_commands.Range[str, 1, 80],
                       quantity: app_commands.Range[int, 1, 100000] = 1,
                       weight: app_commands.Range[float, 0, 100000] | None = None,
                       unit: Literal["stone", "items", "coins"] = "stone", notes: str = "",
                       barding_ac: app_commands.Range[int, 0, 10] | None = None, spiked: bool = False) -> None:
        a = resolve_animal(interaction, animal, write="use")
        await interaction.response.send_message(
            act.item_add(interaction, a, name, quantity, weight, unit, notes, barding_ac, spiked))

    @item.command(name="remove", description="Unload gear from an animal")
    @app_commands.describe(quantity="How many (default: all of them)")
    @app_commands.autocomplete(animal=any_animal_autocomplete, item=animal_item_autocomplete)
    async def item_remove(self, interaction: discord.Interaction, animal: str, item: str,
                          quantity: app_commands.Range[int, 1, 100000] | None = None) -> None:
        a = resolve_animal(interaction, animal, write="use")
        await interaction.response.send_message(act.item_remove(interaction, a, act.find_item(a, item), quantity))

    @item.command(name="give", description="Move gear from an animal to a character or another animal (anyone's)")
    @app_commands.describe(to="Who receives it", quantity="How many (default: all of them)")
    @app_commands.autocomplete(animal=any_animal_autocomplete, item=animal_item_autocomplete, to=recipient_autocomplete)
    async def item_give(self, interaction: discord.Interaction, animal: str, item: str, to: str,
                        quantity: app_commands.Range[int, 1, 100000] | None = None) -> None:
        a = resolve_animal(interaction, animal, write="use")
        it = act.find_item(a, item)
        target = resolve_recipient(interaction, to)
        await interaction.response.send_message(give(interaction, a, it, quantity, target))

    @animal.command(name="feed", description="Feed an animal a day of its food from the feed it carries")
    @app_commands.describe(days="How many days (default: 1)")
    @app_commands.autocomplete(animal=any_animal_autocomplete)
    async def feed(self, interaction: discord.Interaction, animal: str,
                   days: app_commands.Range[int, 1, 365] = 1) -> None:
        a = resolve_animal(interaction, animal, write="use")
        await interaction.response.send_message(act.feed(interaction, a, days))

    # -- /animal ability ------------------------------------------------------
    @ability.command(name="add", description="Add a special power or ability")
    @app_commands.describe(text="e.g. Night vision; Trained for war")
    @app_commands.autocomplete(animal=animal_autocomplete)
    async def ability_add(self, interaction: discord.Interaction, animal: str,
                          text: app_commands.Range[str, 1, 300]) -> None:
        a = resolve_animal(interaction, animal)
        await interaction.response.send_message(act.ability_add(interaction, a, text))

    @ability.command(name="remove", description="Remove a special power or ability")
    @app_commands.autocomplete(animal=animal_autocomplete, ability=ability_autocomplete)
    async def ability_remove(self, interaction: discord.Interaction, animal: str, ability: str) -> None:
        a = resolve_animal(interaction, animal)
        await interaction.response.send_message(act.ability_remove(interaction, a, ability))

    # -- /animal routine ------------------------------------------------------
    @routine.command(name="add", description="Add an attack to the animal's routine")
    @app_commands.describe(name="e.g. hoof, bite", damage="e.g. 1d6 or 1d4+1", count="Times per round",
                           alternative="Made instead of the routine (e.g. trample)")
    @app_commands.autocomplete(animal=animal_autocomplete)
    async def routine_add(self, interaction: discord.Interaction, animal: str, name: app_commands.Range[str, 1, 40],
                          damage: str, count: app_commands.Range[int, 1, 10] = 1, alternative: bool = False) -> None:
        a = resolve_animal(interaction, animal)
        await interaction.response.send_message(act.routine_add(interaction, a, name, damage, count, alternative))

    @routine.command(name="remove", description="Remove an attack from the animal's routine")
    @app_commands.autocomplete(animal=animal_autocomplete, attack=attack_autocomplete)
    async def routine_remove(self, interaction: discord.Interaction, animal: str, attack: str) -> None:
        a = resolve_animal(interaction, animal)
        await interaction.response.send_message(act.routine_remove(interaction, a, attack))


class ConfirmDeleteAnimal(discord.ui.View):
    def __init__(self, user_id: int, animal_id: int, name: str):
        super().__init__(timeout=60)
        self.user_id, self.animal_id, self.name = user_id, animal_id, name

    @discord.ui.button(label="Delete forever", style=discord.ButtonStyle.danger, emoji="🗑️")
    async def confirm(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        storage(interaction).delete_animal(self.animal_id)
        self.stop()
        await interaction.response.edit_message(content=f"🗑️ **{self.name}** has been deleted.", view=None)

    @discord.ui.button(label="Keep", style=discord.ButtonStyle.secondary)
    async def cancel(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        self.stop()
        await interaction.response.edit_message(content="Kept.", view=None)


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(Animals(bot))
