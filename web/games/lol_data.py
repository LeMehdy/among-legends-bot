"""Champions, objets, runes et sorts du patch actuel, tirés des données publiques de Riot.

`config/lol.json` est la copie livrée avec le site. Quand un nouveau patch sort, le site écrit la sienne à côté de sa base.
Les limites d'objets (« un seul Fluide vital ») n'existent que dans les fichiers du jeu, republiés par Community Dragon.
"""
from __future__ import annotations

import asyncio
import json
import logging
from pathlib import Path
from typing import Any

import aiohttp

LOGGER = logging.getLogger(__name__)
SHIPPED = Path(__file__).resolve().parents[2] / "config" / "lol.json"
DDRAGON = "https://ddragon.leagueoflegends.com"
CDRAGON = "https://raw.communitydragon.org/latest"
CDRAGON_FR = f"{CDRAGON}/plugins/rcp-be-lol-game-data/global/fr_fr/v1"
SMITE = "SummonerSmite"
MAGIC_BOOTS = 8304  # rune qui interdit d'acheter des bottes : l'ordre des objets serait impossible à suivre
STARTERS = {"jungle": ("1101", "1102", "1103"), "support": ("3865",)}
KEYS = "AZER"  # clavier français


def build(version: str, items: dict, champions: dict, summoners: dict, runes: list, perks: list, styles: dict, game_items: dict, damage: dict[str, str]) -> dict[str, Any]:
    """Réduit les fichiers de Riot à ce dont le tirage a besoin."""
    # Un groupe limité à un exemplaire interdit d'acheter deux de ses objets.
    single = {name for name, entry in game_items.items() if isinstance(entry, dict) and entry.get("__type") == "ItemGroup" and entry.get("mMaxGroupOwnable") == 1}
    rules = {str(entry["itemID"]): entry for entry in game_items.values() if isinstance(entry, dict) and "itemID" in entry}

    def image(key):
        return f"{DDRAGON}/cdn/{version}/img/item/{key}.png"

    legendary, boots = [], []
    for key, item in items.items():
        rule = rules.get(key)
        if rule is None or int(key) >= 10000 or not item["maps"].get("11") or not item["gold"]["purchasable"] or item.get("inStore") is False or item.get("hideFromAll"):
            continue
        if item.get("requiredChampion") or item.get("requiredAlly") or any(rule.get(k) for k in ("mRequiredBuffCurrencyName", "mRequiredSpellName", "mRequiredChampion")):
            continue
        groups = [group for group in rule.get("mItemGroups", []) if group in single]
        entry = {"id": key, "name": item["name"], "image": image(key), "tags": item["tags"]}
        if "Items/ItemGroups/Boots" in groups:
            if "1001" in item.get("from", []):
                boots.append(entry)
        elif not item.get("into") and item["gold"]["total"] >= 1500:
            legendary.append({**entry, "groups": groups, "ranged": "Ranged" in rule.get("mRequiredPurchaseIdentities", [])})
    shared = {group for item in legendary for group in item["groups"] if sum(group in other["groups"] for other in legendary) > 1}
    for item in legendary:
        item["groups"] = [group for group in item["groups"] if group in shared]
    perk = {entry["id"]: entry for entry in perks}
    shard_rows = [[{"name": perk[i]["name"], "image": f"{DDRAGON}/cdn/img/{perk[i]['iconPath'].split('/v1/')[1]}"} for i in slot["perks"]] for slot in styles["styles"][0]["slots"] if slot["type"] == "kStatMod"]
    data = {
        "version": version,
        "champions": [{"id": c["id"], "key": c["key"], "name": c["name"], "ranged": c["stats"]["attackrange"] >= 300, "tags": c["tags"], "mana": c["partype"] == "Mana", "damage": damage[c["key"]],
                       "spells": [{"key": KEYS[i], "name": s["name"], "image": f"{DDRAGON}/cdn/{version}/img/spell/{s['image']['full']}"} for i, s in enumerate(c["spells"]) if s["maxrank"] >= 5]} for c in champions.values()],
        "items": legendary, "boots": boots,
        "starters": {role: [{"id": key, "name": items[key]["name"], "image": image(key)} for key in keys if key in items] for role, keys in STARTERS.items()},
        "summoners": [{"id": s["id"], "name": s["name"], "image": f"{DDRAGON}/cdn/{version}/img/spell/{s['image']['full']}"} for s in summoners.values() if "CLASSIC" in s["modes"]],
        "runes": [{"key": tree["key"], "name": tree["name"], "slots": [[{"name": rune["name"], "image": f"{DDRAGON}/cdn/img/{rune['icon']}"} for rune in slot["runes"] if rune["id"] != MAGIC_BOOTS] for slot in tree["slots"]]} for tree in runes],
        "shards": shard_rows}
    check(data)
    return data


def check(data: dict[str, Any]) -> None:
    """Refuse des données incomplètes : mieux vaut garder l'ancien patch qu'un tirage cassé."""
    sound = (len(data["champions"]) > 150 and all(len(c["spells"]) >= 3 and c["tags"] and c["damage"] in ("kPhysical", "kMagic", "kMixed") for c in data["champions"]) and len(data["items"]) > 60 and len(data["boots"]) >= 5
             and any(item["groups"] for item in data["items"]) and len(data["summoners"]) >= 8 and any(s["id"] == SMITE for s in data["summoners"])
             and len(data["runes"]) == 5 and all(len(tree["slots"]) == 4 and all(tree["slots"]) for tree in data["runes"]) and len(data["shards"]) == 3 and all(data["starters"].values()))
    if not sound:
        raise ValueError("Données de Riot incomplètes")


def load(path: Path | None = None) -> dict[str, Any]:
    if path and path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            check(data)
            return data
        except (ValueError, KeyError, TypeError):
            LOGGER.exception("Copie des données de LoL illisible, je reprends celle du site")
    return json.loads(SHIPPED.read_text(encoding="utf-8"))


async def fetch(current: str) -> dict[str, Any] | None:
    """Données du dernier patch, ou None si `current` est déjà le dernier."""
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=120), raise_for_status=True) as session:
        async def get(url):
            async with session.get(url) as response:
                return json.loads(await response.read())
        version = (await get(f"{DDRAGON}/api/versions.json"))[0]
        if version == current:
            return None
        base = f"{DDRAGON}/cdn/{version}/data/fr_FR"
        items, champions, summoners, runes, perks, styles, game_items = await asyncio.gather(
            *(get(f"{base}/{name}.json") for name in ("item", "championFull", "summoner", "runesReforged")), get(f"{CDRAGON_FR}/perks.json"), get(f"{CDRAGON_FR}/perkstyles.json"), get(f"{CDRAGON}/game/items.cdtb.bin.json"))
        limit = asyncio.Semaphore(10)

        async def damage_type(key):
            async with limit:
                return key, (await get(f"{CDRAGON}/plugins/rcp-be-lol-game-data/global/default/v1/champions/{key}.json"))["tacticalInfo"]["damageType"]
        damage = dict(await asyncio.gather(*(damage_type(c["key"]) for c in champions["data"].values())))
    return await asyncio.to_thread(build, version, items["data"], champions["data"], summoners["data"], runes, perks, styles, game_items, damage)


def save(data: dict[str, Any], path: Path) -> None:
    draft = path.with_suffix(".tmp")
    draft.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    draft.replace(path)


if __name__ == "__main__":  # python -m web.games.lol_data : met à jour la copie livrée avec le site
    save(asyncio.run(fetch("")), SHIPPED)
