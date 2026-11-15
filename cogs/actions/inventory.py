"""Items, coins, rations, and equipment for characters."""
from __future__ import annotations

from fractions import Fraction

import discord

from acks import rules, supplies, templates
from acks.character import SLOT_LABELS, Character
from acks.dice import fmt_mod

from ..common import UserError, add_supply, save

SLOT_MAP = {"main hand": "main", "off hand": "off", "both hands": "both", "missile": "missile",
            "armor": "armor", "shield": "shield"}


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def catalog_by_exact_name(name: str) -> str | None:
    n = name.strip().lower()
    for w in rules.WEAPONS.values():
        if n in (w.name.lower(), w.name.lower().replace(" (5)", ""), w.key.replace("_", " "), *w.aliases):
            return w.key
    for a in rules.ARMORS.values():
        if n in (a.name.lower(), a.key.replace("_", " "), *a.aliases):
            return a.key
    return None


def custom_stats(damage=None, size=None, weapon_type=None, range_text=None, thrown=None, armor_ac=None,
                 armor_type=None) -> dict:
    try:
        return rules.parse_custom_stats(damage, size, weapon_type, range_text, thrown, armor_ac, armor_type)
    except ValueError as e:
        raise UserError(str(e)) from e


def resolve_base(base: str | None, name_for_exact_match: str | None):
    """Find the catalog weapon/armor named by `base` (or exactly matching the item name)."""
    key = base or (catalog_by_exact_name(name_for_exact_match) if name_for_exact_match else None)
    if not key:
        return None, None
    w, a = rules.WEAPONS.get(key), rules.ARMORS.get(key)
    if not w and not a:   # typed free text into `base` instead of picking from the list
        w = rules.lookup_weapon(key)
        a = None if w else rules.lookup_armor(key)
    if base and not w and not a:
        raise UserError(f"I don't know a weapon or armor called **{base}**. Pick one from the list, or leave "
                        f"`base` empty and give homebrew stats instead.")
    return w, a


def kind_for(w, a, custom: dict) -> str:
    weaponish, armorish = rules.is_weapon_custom(custom), rules.is_armor_custom(custom)
    if weaponish and armorish:
        raise UserError("An item can have weapon stats or armor stats, not both.")
    if (weaponish and a) or (armorish and w):
        raise UserError("Those stats don't match the `base` (weapon stats on armor, or armor stats on a weapon).")
    if weaponish or w:
        return "weapon"
    if armorish or a:
        cat = custom.get("armor_type") or (a.category if a else "light")
        return "shield" if cat == "shield" else "armor"
    return "gear"


def default_weight(ch: Character, it: dict) -> tuple[Fraction, str]:
    """Usual weight for weapons/armor (armor: 1 stone per point of AC); otherwise the weight the templates use
    for that kind of gear (20 arrows = 1 item, 6 torches = 1 stone...), or 1 item if it isn't recognised."""
    w, a = ch.item_weapon(it), ch.item_armor(it)
    if w:
        return (Fraction(1) if w.size == "large" else w.enc), "stone"
    if a:
        return (Fraction(1) if a.category == "shield" else Fraction(max(a.ac, 1))), "stone"
    stone, known = templates.item_weight(it["name"])
    return (stone, "stone") if known else (Fraction(1), "items")


def stats_text(ch: Character, it: dict) -> str:
    w, a = ch.item_weapon(it), ch.item_armor(it)
    if w:
        dmg = w.damage + (f"/{w.damage_2h}" if w.damage_2h else "")
        bits = [dmg, w.size or "missile", w.category]
        if w.ranges:
            bits.append("/".join(map(str, w.ranges)) + "'")
        if w.thrown and w.melee:
            bits.append("thrown")
        label = "homebrew weapon" if it.get("custom") else f"weapon ({w.name})"
        return f" · {label}: {', '.join(bits)}"
    if a:
        label = "homebrew " if it.get("custom") else ""
        return f" · {label}{a.category}{' armor' if a.category != 'shield' else ''} AC {a.ac}"
    return ""


def status_line(ch: Character) -> str:
    sp = ch.speeds()
    return (f"-# Load {rules.fmt_stone(ch.encumbrance())} / {ch.max_encumbrance()} st · {sp['band']} "
            f"({sp['exploration']}' / {sp['combat']}') · AC {ch.ac()}")


def equip_summary(ch: Character) -> str:
    eq = ch.data["equipped"]
    parts = []
    for slot in ("main", "off", "missile", "armor", "shield"):
        it = ch.item(eq.get(slot))
        if it:
            label = SLOT_LABELS[slot]
            if slot == "main" and eq.get("two_handed"):
                label = "Both hands"
            parts.append(f"{label}: **{it['name']}**")
    return " · ".join(parts) or "nothing equipped"


def purse_line(ch: Character) -> str:
    p = ch.data["purse"]
    coins = ", ".join(f"{int(p.get(c, 0)):,} {c}" for c in rules.COIN_TYPES)
    return f"{coins} · worth {float(ch.purse_value_gp()):,.2f} gp".replace(".00 gp", " gp")


def equipped_slots(ch: Character, item_id: int) -> list[str]:
    return [s for s in ("main", "off", "missile", "armor", "shield") if ch.data["equipped"].get(s) == item_id]


# ---------------------------------------------------------------------------
# Items
# ---------------------------------------------------------------------------

def item_add(ix: discord.Interaction, ch: Character, name: str, quantity: int = 1, weight: float | None = None,
             unit: str = "items", base: str | None = None, magic: int = 0, notes: str | None = None,
             custom: dict | None = None) -> str:
    custom = custom or {}
    name = name.strip()
    if not name:
        raise UserError("The item needs a name.")
    ammo_too = None
    if base is None and not custom:
        split = supplies.split_weapon_and_ammo(name, rules.find_weapon)   # 'Sling with 30 bullets'
        if split:
            name, ammo_too = split[0], supplies.recognize(split[1])
        else:
            s = supplies.recognize(name)
            if s:
                line = add_supply(ch, s, quantity, weight, unit, magic, notes or "")
                save(ix, ch)
                return f"➕ **{ch.name}** adds {line}\n{status_line(ch)}"
    w, a = resolve_base(base, name if not custom else None)
    kind = kind_for(w, a, custom)
    base_key = (w or a).key if (w or a) else None
    it = {"kind": kind, "base": base_key, "custom": custom, "name": name}
    if weight is None:
        weight_val, unit = default_weight(ch, it)
    else:
        weight_val = Fraction(str(weight))
    it = ch.add_item(name, quantity, weight_val, unit, kind, base_key, magic, notes or "", custom or None)
    also = f"\nand {add_supply(ch, ammo_too, quantity, None, 'stone', 0, '')}" if ammo_too else ""
    save(ix, ch)
    each = ch.item_stone_each(it)
    desc = f"{quantity}× " if quantity != 1 else ""
    return (f"➕ **{ch.name}** adds {desc}**{name}**{f' {fmt_mod(magic)}' if magic else ''}{stats_text(ch, it)} "
            f"(#{it['id']}, {rules.fmt_stone(each * quantity)}){also}\n{status_line(ch)}"
            + ("\n-# Equip it with `/equip`." if kind != "gear" else ""))


def item_remove(ix: discord.Interaction, ch: Character, it: dict, quantity: int | None = None) -> str:
    removed, n = ch.remove_item(it["id"], quantity)
    save(ix, ch)
    left = f" ({removed['qty']} left)" if removed["qty"] > 0 else ""
    return f"➖ **{ch.name}** removes {n}× **{removed['name']}**{left}\n{status_line(ch)}"


def item_use(ix: discord.Interaction, ch: Character, it: dict, quantity: int = 1) -> str:
    if quantity > int(it["qty"]):
        raise UserError(f"**{ch.name}** only has {supplies.describe_qty(it) or '1 '}**{it['name']}**.")
    if it.get("kind") == "feed":
        raise UserError("Feed is eaten by an animal: give it to the animal and use `/animal feed`.")
    removed, n = ch.remove_item(it["id"], quantity)
    save(ix, ch)
    rations = it.get("kind") == "rations"
    used = f"eats {n} day{'s' if n != 1 else ''} of" if rations else f"uses {n}×"
    rest = int(removed["qty"])
    left = (f" ({rest} day{'s' if rest != 1 else ''} left)" if rations else f" ({rest} left)") if rest else \
        " (that was the last)"
    return f"➖ **{ch.name}** {used} **{removed['name']}**{left}\n{status_line(ch)}"


def eat(ix: discord.Interaction, ch: Character, days: int = 1) -> str:
    eaten, short = supplies.eat(ch, days)
    save(ix, ch)
    if not eaten:
        raise UserError(f"**{ch.name}** has no rations. Add some with `/item add name:Iron rations` (a week).")
    what = ", ".join(f"{n} day{'s' if n != 1 else ''} of {name}" for name, n in eaten)
    msg = f"🍞 **{ch.name}** eats {what}. **{supplies.ration_days(ch)}** day(s) of rations left."
    if short:
        msg += (f"\n⚠️ Short by {short} day{'s' if short != 1 else ''}: after a day with less than full "
                f"rations a character is **hungry** (-1 to attack throws, proficiency throws, and saves).")
    return f"{msg}\n{status_line(ch)}"


def item_edit(ix: discord.Interaction, ch: Character, it: dict, *, name: str | None = None,
              weight: float | None = None, unit: str | None = None, magic: int | None = None,
              notes: str | None = None, quantity: int | None = None, base: str | None = None,
              new_custom: dict | None = None, clear_stats: bool = False) -> str:
    new_custom = new_custom or {}
    was_equipped: list[str] = []
    reequipped: list[str] = []
    if base or new_custom or clear_stats:
        custom = {} if clear_stats else dict(it.get("custom") or {})
        custom.update(new_custom)
        if base:
            w, a = resolve_base(base, None)
        else:
            w, a = rules.WEAPONS.get(it.get("base") or ""), rules.ARMORS.get(it.get("base") or "")
        kind = kind_for(w, a, custom)
        was_equipped = equipped_slots(ch, it["id"])
        it["kind"], it["base"] = kind, ((w or a).key if (w or a) else None)
        if custom:
            it["custom"] = custom
        else:
            it.pop("custom", None)
        two_handed = ch.data["equipped"].get("two_handed")
        for slot in was_equipped:
            ch.data["equipped"][slot] = None
        for slot in was_equipped:   # put it back where it was, unless the new stats no longer fit there
            try:
                ch.equip(it["id"], "both" if slot == "main" and two_handed else slot)
                reequipped.append(slot)
            except ValueError:
                pass
    if name:
        it["name"] = name.strip()
    if weight is not None:
        it["weight"] = str(Fraction(str(weight)).limit_denominator(10000))
    if unit:
        it["unit"] = unit
    if magic is not None:
        it["magic"] = magic
    if notes is not None:
        it["notes"] = notes
    if quantity is not None:
        it["qty"] = quantity
    save(ix, ch)
    note = ""
    if len(reequipped) < len(was_equipped):
        note = "\n-# With its new stats it no longer fits the slot it was in, so it was unequipped."
    return f"📝 Updated **{it['name']}** (#{it['id']}){stats_text(ch, it)}.\n{status_line(ch)}{note}"


# ---------------------------------------------------------------------------
# Coins
# ---------------------------------------------------------------------------

def purse_add(ix: discord.Interaction, ch: Character, amount: int, coin: str = "gp") -> str:
    ch.data["purse"][coin] = int(ch.data["purse"].get(coin, 0)) + amount
    save(ix, ch)
    return f"💰 **{ch.name}** gains {amount:,} {coin}.\n{status_line(ch)}"


def purse_spend(ix: discord.Interaction, ch: Character, amount: int, coin: str = "gp",
                make_change: bool = True) -> str:
    try:
        broken, paid = ch.spend_coins(amount, coin, make_change)
    except ValueError as e:
        raise UserError(str(e)) from None
    save(ix, ch)
    parts = []
    if broken:
        into = sum((n * rules.COIN_VALUES_GP[c] for c, n in broken.items()), Fraction(0)) / rules.COIN_VALUES_GP[coin]
        parts.append("broke " + ", ".join(f"{n:,} {c}" for c, n in broken.items()) + f" into {int(into):,} {coin}")
    if paid:
        parts.append("paid " + ", ".join(f"{n:,} {c}" for c, n in paid.items()))
    if broken or paid:
        parts.append(f"{ch.data['purse'][coin]:,} {coin} left")
    note = f" ({'; '.join(parts)})" if parts else ""
    return f"💸 **{ch.name}** spends {amount:,} {coin}{note}.\n{status_line(ch)}"


def purse_set(ix: discord.Interaction, ch: Character, counts: dict[str, int | None]) -> str:
    for coin, val in counts.items():
        if val is not None:
            ch.data["purse"][coin] = max(0, val)
    save(ix, ch)
    p = ch.data["purse"]
    return f"💰 **{ch.name}**: " + ", ".join(f"{p[c]:,} {c}" for c in rules.COIN_TYPES) + f"\n{status_line(ch)}"


# ---------------------------------------------------------------------------
# Equipment
# ---------------------------------------------------------------------------

def guess_slot(ch: Character, it: dict) -> str:
    if it["kind"] == "armor":
        return "armor"
    if it["kind"] == "shield":
        return "shield"
    if it["kind"] == "weapon":
        w = ch.item_weapon(it)
        if w and w.size == "large":
            return "both"
        return "main" if w and w.melee else "missile"
    raise UserError(f"**{it['name']}** isn't a weapon, armor, or shield. Give it a `base` with "
                    f"`/item edit` to make it equippable.")


def equip(ix: discord.Interaction, ch: Character, it: dict, target: str | None = None) -> str:
    """`target` is a slot key (main, off, both, missile, armor, shield), or None to guess it."""
    target = target or guess_slot(ch, it)
    old_ac = ch.ac()
    try:
        notes = ch.equip(it["id"], target)
    except ValueError as e:
        raise UserError(str(e)) from e
    save(ix, ch)
    new_ac = ch.ac()
    msg = f"🛡️ **{ch.name}** equips **{it['name']}**"
    msg += {"main": " in the main hand", "off": " in the off hand", "both": " in both hands",
            "missile": " as a missile weapon", "armor": "", "shield": ""}[target]
    if notes:
        msg += f" ({'; '.join(notes)})"
    if new_ac != old_ac:
        msg += f"\nAC {old_ac} → **{new_ac}**"
    warn = ch.melee_nonproficiency() if target != "missile" else ch.missile_nonproficiency()
    if warn:
        msg += f"\n⚠️ Non-proficient: {'; '.join(warn)} — attacks as a 0th-level fighter."
    if it["kind"] == "shield" and "weapon_and_shield" not in ch.styles():
        msg += "\n⚠️ This class lacks the weapon & shield fighting style, so the shield gives no AC bonus."
    return msg + f"\n-# {equip_summary(ch)}"


def unequip(ix: discord.Interaction, ch: Character, key: str, label: str | None = None) -> str:
    """`key` is a slot key (main, off, missile, armor, shield) or 'all'."""
    old_ac = ch.ac()
    ch.unequip(key)
    save(ix, ch)
    msg = f"🧺 **{ch.name}** unequips {label or key}."
    if ch.ac() != old_ac:
        msg += f"\nAC {old_ac} → **{ch.ac()}**"
    return msg + f"\n-# {equip_summary(ch)}"
