"""Tags LoL (Riot ID) des joueurs et suivi de la vérification, dans leurs propres tables."""
from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from game.storage import Storage


@dataclass(frozen=True)
class RiotId:
    game_name: str
    tag_line: str

    def __str__(self) -> str:
        return f"{self.game_name}#{self.tag_line}"


class TagTaken(Exception):
    """Un autre joueur a déjà enregistré ce tag."""


def parse_riot_id(text: str) -> RiotId | None:
    """Lit « Pseudo#TAG » ; None si le format est mauvais."""
    # Le client LoL glisse des caractères invisibles de direction quand on copie son tag.
    cleaned = "".join(c for c in text if c.isprintable()).strip()
    name, sep, tag = cleaned.partition("#")
    name, tag = name.strip(), tag.strip()
    if not sep or "#" in tag or not 3 <= len(name) <= 16 or not 3 <= len(tag) <= 5 or not tag.isalnum():
        return None
    return RiotId(name, tag)


class TagStore:
    def __init__(self, storage: Storage):
        # Connexion partagée avec le jeu : chaque écriture prend le même verrou.
        self._db, self._lock = storage._db, storage._lock

    async def setup(self) -> None:
        async with self._lock:
            await self._db.execute("CREATE TABLE IF NOT EXISTS riot_ids(user_id INTEGER PRIMARY KEY, game_name TEXT NOT NULL, tag_line TEXT NOT NULL, lookup TEXT NOT NULL UNIQUE)")
            await self._db.execute("CREATE TABLE IF NOT EXISTS riot_check(id INTEGER PRIMARY KEY CHECK(id=1), game_key TEXT NOT NULL, data TEXT NOT NULL)")
            await self._db.commit()

    async def load_check(self, game_key: str) -> dict[str, Any] | None:
        row = await (await self._db.execute("SELECT data FROM riot_check WHERE game_key=?", (game_key,))).fetchone()
        return json.loads(row[0]) if row else None

    async def save_check(self, game_key: str, data: dict[str, Any]) -> None:
        """Seule la vérification de la partie en cours est gardée."""
        async with self._lock:
            await self._db.execute("INSERT OR REPLACE INTO riot_check VALUES(1,?,?)", (game_key, json.dumps(data)))
            await self._db.commit()

    async def get(self, user_id: int) -> RiotId | None:
        row = await (await self._db.execute("SELECT game_name,tag_line FROM riot_ids WHERE user_id=?", (user_id,))).fetchone()
        return RiotId(row[0], row[1]) if row else None

    async def set(self, user_id: int, riot_id: RiotId) -> None:
        lookup = str(riot_id).casefold()
        async with self._lock:
            row = await (await self._db.execute("SELECT user_id FROM riot_ids WHERE lookup=?", (lookup,))).fetchone()
            if row and row[0] != user_id:
                raise TagTaken(str(riot_id))
            await self._db.execute("INSERT INTO riot_ids VALUES(?,?,?,?) ON CONFLICT(user_id) DO UPDATE SET game_name=excluded.game_name,tag_line=excluded.tag_line,lookup=excluded.lookup", (user_id, riot_id.game_name, riot_id.tag_line, lookup))
            await self._db.commit()

    async def remove(self, user_id: int) -> bool:
        async with self._lock:
            cur = await self._db.execute("DELETE FROM riot_ids WHERE user_id=?", (user_id,))
            await self._db.commit()
        return cur.rowcount > 0
