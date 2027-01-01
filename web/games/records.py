"""Parties terminées des jeux récents : une seule paire de tables, et les pages des scores et des profils qui vont avec."""
from __future__ import annotations

import json
import logging
from typing import Any

LOGGER = logging.getLogger(__name__)


async def setup(storage) -> None:
    async with storage._lock:
        await storage._db.execute("CREATE TABLE IF NOT EXISTS party_games(id INTEGER PRIMARY KEY, game TEXT NOT NULL, played_at REAL NOT NULL, title TEXT NOT NULL)")
        await storage._db.execute("CREATE TABLE IF NOT EXISTS party_players(party_id INTEGER NOT NULL, user_id INTEGER NOT NULL, name TEXT NOT NULL, points INTEGER NOT NULL, won INTEGER NOT NULL, detail TEXT NOT NULL, stats TEXT NOT NULL, PRIMARY KEY(party_id,user_id))")
        await storage._db.execute("CREATE INDEX IF NOT EXISTS party_players_user ON party_players(user_id)")
        await storage._db.commit()


async def save(storage, game_id: str, now: float, title: str, rows: list[dict[str, Any]]) -> None:
    """`rows` : user_id, name, points, won, detail (phrase courte) et stats (nombres qui s'additionnent sur le profil)."""
    try:
        async with storage._lock:
            party = await storage._db.execute("INSERT INTO party_games(game,played_at,title) VALUES(?,?,?)", (game_id, now, title))
            await storage._db.executemany("INSERT INTO party_players VALUES(?,?,?,?,?,?,?)", [(party.lastrowid, row["user_id"], row["name"], row["points"], row["won"], row["detail"], json.dumps(row["stats"], ensure_ascii=False)) for row in rows])
            await storage._db.commit()
    except Exception:
        LOGGER.exception("Partie de %s non enregistrée", game_id)


async def score_page(storage, game, user_id: int) -> dict[str, Any]:
    db = storage._db
    rows = await (await db.execute("SELECT p.user_id,MAX(p.name) name,SUM(p.points) points,COUNT(*) games,SUM(p.won) wins FROM party_players p JOIN party_games g ON g.id=p.party_id WHERE g.game=? GROUP BY p.user_id ORDER BY points DESC,wins DESC,name COLLATE NOCASE LIMIT 50", (game.game_id,))).fetchall()
    history = []
    for item in await (await db.execute("SELECT * FROM party_games WHERE game=? ORDER BY id DESC LIMIT 12", (game.game_id,))).fetchall():
        players = await (await db.execute("SELECT * FROM party_players WHERE party_id=? ORDER BY points DESC,name", (item["id"],))).fetchall()
        history.append({"date": item["played_at"] * 1000, "won": True, "title": item["title"], "players": [{"name": p["name"], "role": p["detail"], "points": p["points"]} for p in players]})
    return {"game": game.game_name, "season": "Classement", "unit": "Parties", "board": [{**dict(row), "me": row["user_id"] == user_id} for row in rows], "history": history}


async def player_page(storage, game, user_id: int) -> dict[str, Any]:
    rows = await (await storage._db.execute("SELECT p.*,g.played_at,g.title FROM party_players p JOIN party_games g ON g.id=p.party_id WHERE g.game=? AND p.user_id=? ORDER BY g.id DESC", (game.game_id, user_id))).fetchall()
    sums: dict[str, int] = {}
    for row in rows:
        for name, count in json.loads(row["stats"]).items():
            sums[name] = sums.get(name, 0) + count
    stats = [["Parties", str(len(rows))], ["Gagnées", str(sum(row["won"] for row in rows))], *([name, str(count)] for name, count in sums.items())] if rows else []
    history = [{"date": row["played_at"] * 1000, "won": bool(row["won"]), "role": row["detail"], "points": row["points"]} for row in rows[:8]]
    return {"game": game.game_name, "stats": stats, "roles": [], "history": history, "badges": [], "count": len(rows)}
