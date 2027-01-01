"""Pseudos LoL des comptes du site et recherche des parties chez Riot. Sans clé, tout reste sur déclaration."""
from __future__ import annotations

import logging
from pathlib import Path

import yaml

from riot.client import RiotClient, RiotError, RiotKeyError, RiotNotFound
from riot.finder import find_match
from riot.store import RiotId, TagStore, TagTaken, parse_riot_id
from web.rooms import ActionError

LOGGER = logging.getLogger(__name__)
ROOT = Path(__file__).resolve().parents[1]


class RiotLink:
    def __init__(self, storage, client: RiotClient | None = None, renew=None):
        self.store, self.client, self._db = TagStore(storage), client, storage._db
        self._renew = renew  # donne un client avec la clé du moment
        self.names: dict[int, RiotId] = {}  # gardé en mémoire : chaque écran de salon en a besoin
        self.order_checks: dict[str, dict] = {}

    @property
    def ready(self) -> bool:
        return self.client is not None

    async def setup(self) -> None:
        await self.store.setup()
        self.order_checks = yaml.safe_load((ROOT / "config" / "riot.yaml").read_text(encoding="utf-8"))["order_checks"]
        self.names = {row["user_id"]: RiotId(row["game_name"], row["tag_line"]) for row in await (await self._db.execute("SELECT * FROM riot_ids")).fetchall()}

    async def close(self) -> None:
        if self.client:
            await self.client.close()

    async def check(self) -> str:
        """Essaie la clé du moment chez Riot : ok, none (absente), refused (refusée) ou down (pas de réponse)."""
        if self._renew:
            old, self.client = self.client, self._renew()
            if old:
                await old.close()
        if self.client is None:
            return "none"
        try:
            await self.client.puuid("Riot", "EUW")
        except RiotNotFound:
            pass  # Riot a répondu : la clé marche
        except RiotKeyError:
            return "refused"
        except RiotError:
            return "down"
        return "ok"

    def name(self, user_id: int) -> str | None:
        return str(self.names[user_id]) if user_id in self.names else None

    async def link(self, user_id: int, text: str) -> str:
        """Enregistre un pseudo LoL et renvoie ce qu'il faut dire au joueur."""
        riot_id = parse_riot_id(text)
        if riot_id is None:
            raise ActionError("Écris ton pseudo LoL complet, comme dans le client : Pseudo#TAG, par exemple Faker#KR1.")
        said = f"{riot_id} est relié à ton compte."
        if self.client:
            try:
                await self.client.puuid(riot_id.game_name, riot_id.tag_line)
            except RiotNotFound:
                raise ActionError(f"Riot ne connaît pas {riot_id}. Vérifie le pseudo et ce qui suit le #.") from None
            except RiotError as error:
                LOGGER.warning("Pseudo LoL non vérifié : %s", error)
                said = f"{riot_id} est relié. Riot ne répond pas pour l'instant, alors relis bien ton pseudo."
        try:
            await self.store.set(user_id, riot_id)
        except TagTaken:
            raise ActionError(f"{riot_id} est déjà relié à un autre compte du site.") from None
        self.names[user_id] = riot_id
        return said

    async def unlink(self, user_id: int) -> None:
        await self.store.remove(user_id)
        self.names.pop(user_id, None)

    async def find(self, user_ids: list[int], started: float, finished: float):
        """Données de la partie LoL commune à ces joueurs, ou None si Riot ne la montre pas (encore)."""
        puuids = {}
        for uid in user_ids:
            if riot_id := self.names.get(uid):
                try:
                    puuids[uid] = await self.client.puuid(riot_id.game_name, riot_id.tag_line)
                except RiotNotFound:
                    LOGGER.warning("Pseudo LoL introuvable pour le compte %s", uid)
        return await find_match(self.client, puuids, int(started * 1000), int(finished * 1000))
