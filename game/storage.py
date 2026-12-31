"""Asynchronous SQLite persistence for Among Legends."""
from __future__ import annotations

import asyncio
import json

from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from .engine.results import RecentResult

import aiosqlite


@dataclass(frozen=True)
class Season:
    id: int
    name: str
    started_at: str
    ended_at: str | None


@dataclass(frozen=True)
class LeaderboardEntry:
    user_id: int
    name: str
    points: int
    games: int
    wins: int


@dataclass(frozen=True)
class Profile:
    name: str
    games: int
    wins: int
    points: int
    avg_points: float
    times_unmasked: int
    correct_guesses: int
    guesses_total: int
    guess_accuracy: float
    roles_played: dict[str, int]
    best_game_points: int
    objectives_done: int


@dataclass(frozen=True)
class GameSummary:
    game_id: int
    started_at: str
    ended_at: str
    won: bool
    players: list[tuple[int, str, str, str, int]]


MIGRATIONS = [
    """
    CREATE TABLE players(user_id INTEGER PRIMARY KEY, name TEXT NOT NULL, first_seen TEXT NOT NULL);
    CREATE TABLE seasons(id INTEGER PRIMARY KEY, name TEXT NOT NULL, started_at TEXT NOT NULL, ended_at TEXT);
    CREATE TABLE games(id INTEGER PRIMARY KEY, season_id INTEGER NOT NULL REFERENCES seasons(id), guild_id INTEGER NOT NULL, started_at TEXT NOT NULL, ended_at TEXT NOT NULL, won INTEGER NOT NULL);
    CREATE TABLE game_players(game_id INTEGER NOT NULL REFERENCES games(id), user_id INTEGER NOT NULL REFERENCES players(user_id), initial_role TEXT NOT NULL, final_role TEXT NOT NULL, target_id INTEGER, objective_done INTEGER NOT NULL, unmasked INTEGER NOT NULL, correct_guesses INTEGER NOT NULL, total INTEGER NOT NULL, PRIMARY KEY(game_id,user_id));
    CREATE TABLE score_lines(game_id INTEGER NOT NULL, user_id INTEGER NOT NULL, reason_key TEXT NOT NULL, points INTEGER NOT NULL, FOREIGN KEY(game_id,user_id) REFERENCES game_players(game_id,user_id));
    CREATE TABLE votes(game_id INTEGER NOT NULL, voter_id INTEGER NOT NULL, target_id INTEGER NOT NULL, guessed_role TEXT NOT NULL, correct INTEGER NOT NULL, FOREIGN KEY(game_id,voter_id) REFERENCES game_players(game_id,user_id), FOREIGN KEY(game_id,target_id) REFERENCES game_players(game_id,user_id));
    CREATE TABLE achievements(user_id INTEGER NOT NULL REFERENCES players(user_id), achievement_id TEXT NOT NULL, game_id INTEGER REFERENCES games(id), unlocked_at TEXT NOT NULL, PRIMARY KEY(user_id,achievement_id));
    CREATE INDEX idx_game_players_user_id ON game_players(user_id);
    CREATE INDEX idx_games_season_id ON games(season_id);
    """,
    """
    ALTER TABLE games ADD COLUMN puppeteer_id INTEGER;
    ALTER TABLE games ADD COLUMN puppet_id INTEGER;
    CREATE TABLE side_guesses(game_id INTEGER NOT NULL REFERENCES games(id), voter_id INTEGER NOT NULL, guessed_id INTEGER NOT NULL, correct INTEGER NOT NULL);
    """,
    """
    CREATE TABLE active_game(id INTEGER PRIMARY KEY CHECK(id=1), data TEXT NOT NULL);
    """,
]


def _iso(value: datetime) -> str:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("Les dates doivent être timezone-aware.")
    return value.astimezone(timezone.utc).isoformat()


class Storage:
    def __init__(self, db: aiosqlite.Connection):
        self._db = db
        # Une seule connexion : une sauvegarde de partie ne doit pas s'intercaler dans la transaction de record_game.
        self._lock = asyncio.Lock()

    @classmethod
    async def open(cls, path: str) -> Storage:
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        db = await aiosqlite.connect(path)
        db.row_factory = aiosqlite.Row
        await db.execute("PRAGMA foreign_keys = ON")
        cur = await db.execute("PRAGMA user_version")
        version = (await cur.fetchone())[0]
        for index in range(version, len(MIGRATIONS)):
            await db.executescript(MIGRATIONS[index])
            await db.execute(f"PRAGMA user_version = {index + 1}")
            await db.commit()
        return cls(db)

    async def close(self) -> None:
        async with self._lock:  # laisse finir une sauvegarde en cours
            await self._db.close()

    async def __aenter__(self) -> Storage:
        return self

    async def __aexit__(self, *_: Any) -> None:
        await self.close()

    @staticmethod
    def _season(row: aiosqlite.Row) -> Season:
        return Season(row["id"], row["name"], row["started_at"], row["ended_at"])

    async def _current_season(self, now: datetime) -> Season:
        row = await (await self._db.execute("SELECT * FROM seasons WHERE ended_at IS NULL ORDER BY id DESC LIMIT 1")).fetchone()
        if row:
            return self._season(row)
        stamp = _iso(now)
        cur = await self._db.execute("SELECT COALESCE(MAX(id),0)+1 FROM seasons")
        number = (await cur.fetchone())[0]
        cur = await self._db.execute("INSERT INTO seasons(name,started_at) VALUES(?,?)", (f"Saison {number}", stamp))
        await self._db.commit()
        return Season(cur.lastrowid, f"Saison {number}", stamp, None)

    async def current_season(self, now: datetime) -> Season:
        return await self._current_season(now)

    async def season(self, season_id: int) -> Season | None:
        row = await (await self._db.execute("SELECT * FROM seasons WHERE id=?", (season_id,))).fetchone()
        return self._season(row) if row else None

    async def start_new_season(self, name: str, now: datetime) -> tuple[Season, list[LeaderboardEntry]]:
        stamp = _iso(now)
        old = await (await self._db.execute("SELECT * FROM seasons WHERE ended_at IS NULL ORDER BY id DESC LIMIT 1")).fetchone()
        podium: list[LeaderboardEntry] = []
        if old:
            podium = await self.leaderboard(old["id"], 3)
            await self._db.execute("UPDATE seasons SET ended_at=? WHERE id=?", (stamp, old["id"]))
        cur = await self._db.execute("INSERT INTO seasons(name,started_at) VALUES(?,?)", (name, stamp))
        await self._db.commit()
        row = await (await self._db.execute("SELECT * FROM seasons WHERE id=?", (cur.lastrowid,))).fetchone()
        return self._season(row), podium

    async def save_active_game(self, data: dict[str, Any]) -> None:
        """Conserve la partie en cours pour survivre à un redémarrage."""
        await self._write_active("INSERT INTO active_game(id,data) VALUES(1,?) ON CONFLICT(id) DO UPDATE SET data=excluded.data", (json.dumps(data),))

    async def clear_active_game(self) -> None:
        await self._write_active("DELETE FROM active_game", ())

    async def _write_active(self, sql: str, args: tuple) -> None:
        async def write() -> None:
            async with self._lock:
                await self._db.execute(sql, args)
                await self._db.commit()
        # shield : l'arrêt du minuteur ne doit pas laisser une transaction ouverte.
        await asyncio.shield(write())

    async def load_active_game(self) -> dict[str, Any] | None:
        row = await (await self._db.execute("SELECT data FROM active_game")).fetchone()
        return json.loads(row["data"]) if row else None

    async def record_game(self, game: Any, results: Any, guild_id: int, started_at: datetime, ended_at: datetime) -> int:
        """Enregistre la partie terminée et efface sa sauvegarde, dans la même transaction."""
        async with self._lock:
            return await self._record_game(game, results, guild_id, started_at, ended_at)

    async def _record_game(self, game: Any, results: Any, guild_id: int, started_at: datetime, ended_at: datetime) -> int:
        from .engine import Phase
        if game.phase is not Phase.RESULTS:
            raise ValueError("La partie doit être en phase RESULTS.")
        start, end = _iso(started_at), _iso(ended_at)
        try:
            await self._db.execute("BEGIN")
            cur = await self._db.execute("SELECT id FROM seasons WHERE ended_at IS NULL ORDER BY id DESC LIMIT 1")
            row = await cur.fetchone()
            if row is None:
                cur = await self._db.execute("SELECT COALESCE(MAX(id),0)+1 FROM seasons")
                num = (await cur.fetchone())[0]
                cur = await self._db.execute("INSERT INTO seasons(name,started_at) VALUES(?,?)", (f"Saison {num}", start))
                season_id = cur.lastrowid
            else:
                season_id = row["id"]
            won = int(bool(game._won))
            cur = await self._db.execute("INSERT INTO games(season_id,guild_id,started_at,ended_at,won,puppeteer_id,puppet_id) VALUES(?,?,?,?,?,?,?)", (season_id, guild_id, start, end, won, game.puppeteer_id, game.puppet_id))
            game_id = cur.lastrowid
            for player in results.players:
                await self._db.execute("INSERT INTO players(user_id,name,first_seen) VALUES(?,?,?) ON CONFLICT(user_id) DO UPDATE SET name=excluded.name", (player.user_id, player.name, start))
                await self._db.execute("INSERT INTO game_players VALUES(?,?,?,?,?,?,?,?,?)", (game_id, player.user_id, player.initial_role_id, player.final_role_id, player.target_id, int(player.objective_done), int(player.unmasked), player.correct_guesses, player.total))
                for line in player.lines:
                    await self._db.execute("INSERT INTO score_lines VALUES(?,?,?,?)", (game_id, player.user_id, line.reason_key, line.points))
            players = {p.user_id: p for p in results.players}
            for voter, guesses in game.votes().items():
                for target, role in guesses.items():
                    target_result = players[target]
                    correct = int(role in (target_result.initial_role_id, target_result.final_role_id))
                    await self._db.execute("INSERT INTO votes VALUES(?,?,?,?,?)", (game_id, voter, target, role, correct))
            for voter, guessed in game.side_guesses().items():
                correct = (guessed == game.puppeteer_id if voter == game.puppet_id else
                           guessed == game.puppet_id if game.side_quest_active else guessed == 0)
                await self._db.execute("INSERT INTO side_guesses VALUES(?,?,?,?)", (game_id, voter, guessed, int(correct)))
            await self._db.execute("DELETE FROM active_game")
            await self._db.commit()
            return game_id
        except Exception:
            await self._db.rollback()
            raise

    async def _season_id(self, season_id: int | None) -> int | None:
        if season_id is not None:
            return season_id
        row = await (await self._db.execute("SELECT id FROM seasons WHERE ended_at IS NULL ORDER BY id DESC LIMIT 1")).fetchone()
        return row[0] if row else None

    async def leaderboard(self, season_id: int | None = None, limit: int = 10) -> list[LeaderboardEntry]:
        sid = await self._season_id(season_id)
        if sid is None:
            return []
        rows = await (await self._db.execute("SELECT gp.user_id,p.name,COALESCE(SUM(gp.total),0) points,COUNT(*) games,SUM(g.won) wins FROM game_players gp JOIN players p USING(user_id) JOIN games g ON g.id=gp.game_id WHERE g.season_id=? GROUP BY gp.user_id ORDER BY points DESC,p.name COLLATE NOCASE LIMIT ?", (sid, limit))).fetchall()
        return [LeaderboardEntry(r["user_id"], r["name"], r["points"], r["games"], r["wins"]) for r in rows]

    async def profile(self, user_id: int, season_id: int | None = None) -> Profile | None:
        sql = "SELECT p.name,COUNT(*) games,SUM(g.won) wins,SUM(gp.total) points,AVG(gp.total) avg_points,SUM(gp.unmasked) times_unmasked,SUM(gp.correct_guesses) correct_guesses,SUM((SELECT COUNT(*) FROM votes v WHERE v.game_id=gp.game_id AND v.voter_id=gp.user_id)) guesses_total,MAX(gp.total) best_game_points,SUM(gp.objective_done) objectives_done FROM game_players gp JOIN games g ON g.id=gp.game_id JOIN players p USING(user_id) WHERE gp.user_id=?"
        args: list[Any] = [user_id]
        if season_id is not None:
            sql += " AND g.season_id=?"; args.append(season_id)
        row = await (await self._db.execute(sql, args)).fetchone()
        if row is None or not row["games"]:  # COUNT(*) vaut 0 (pas NULL) sans partie
            return None
        roles = await (await self._db.execute("SELECT gp.initial_role,COUNT(*) n FROM game_players gp JOIN games g ON g.id=gp.game_id WHERE gp.user_id=?" + (" AND g.season_id=?" if season_id is not None else "") + " GROUP BY gp.initial_role", args)).fetchall()
        guesses = row["guesses_total"] or 0
        return Profile(row["name"], row["games"], row["wins"] or 0, row["points"] or 0, row["avg_points"] or 0.0, row["times_unmasked"] or 0, row["correct_guesses"] or 0, guesses, (row["correct_guesses"] or 0) / guesses if guesses else 0.0, {r["initial_role"]: r["n"] for r in roles}, row["best_game_points"] or 0, row["objectives_done"] or 0)

    async def history(self, limit: int = 10, user_id: int | None = None) -> list[GameSummary]:
        sql = "SELECT DISTINCT g.* FROM games g"
        args: list[Any] = []
        if user_id is not None:
            sql += " JOIN game_players f ON f.game_id=g.id WHERE f.user_id=?"; args.append(user_id)
        sql += " ORDER BY g.started_at DESC,g.id DESC LIMIT ?"; args.append(limit)
        games = await (await self._db.execute(sql, args)).fetchall()
        out = []
        for g in games:
            ps = await (await self._db.execute("SELECT gp.user_id,p.name,gp.initial_role,gp.final_role,gp.total FROM game_players gp JOIN players p USING(user_id) WHERE gp.game_id=? ORDER BY gp.user_id", (g["id"],))).fetchall()
            out.append(GameSummary(g["id"], g["started_at"], g["ended_at"], bool(g["won"]), [(p["user_id"], p["name"], p["initial_role"], p["final_role"], p["total"]) for p in ps]))
        return out

    async def recent_results(self, user_id: int, limit: int) -> list[RecentResult]:
        rows = await (await self._db.execute("SELECT gp.*,g.started_at,g.ended_at,g.won FROM game_players gp JOIN games g ON g.id=gp.game_id WHERE gp.user_id=? ORDER BY g.started_at DESC,g.id DESC LIMIT ?", (user_id, limit))).fetchall()
        return [RecentResult(r["game_id"], r["user_id"], r["initial_role"], r["final_role"], r["target_id"], bool(r["objective_done"]), bool(r["unmasked"]), r["correct_guesses"], r["total"], r["started_at"], r["ended_at"], bool(r["won"])) for r in rows]

    async def impostor_found_count(self, user_id: int) -> int:
        row = await (await self._db.execute("""SELECT COUNT(*) FROM votes v
            JOIN game_players voter ON voter.game_id=v.game_id AND voter.user_id=v.voter_id
            JOIN game_players target ON target.game_id=v.game_id AND target.user_id=v.target_id
            WHERE v.voter_id=? AND v.correct=1 AND voter.initial_role!='imposteur' AND voter.final_role!='imposteur'
            AND (target.initial_role='imposteur' OR target.final_role='imposteur')""", (user_id,))).fetchone()
        return int(row[0])

    async def unlock_achievement(self, user_id: int, achievement_id: str, now: datetime, game_id: int | None = None) -> bool:
        cur = await self._db.execute("INSERT OR IGNORE INTO achievements VALUES(?,?,?,?)", (user_id, achievement_id, game_id, _iso(now)))
        await self._db.commit()
        return cur.rowcount == 1

    async def achievements_of(self, user_id: int) -> list[tuple[str, str, int | None]]:
        rows = await (await self._db.execute("SELECT achievement_id,unlocked_at,game_id FROM achievements WHERE user_id=? ORDER BY unlocked_at,achievement_id", (user_id,))).fetchall()
        return [(r["achievement_id"], r["unlocked_at"], r["game_id"]) for r in rows]
