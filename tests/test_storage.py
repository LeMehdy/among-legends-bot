import random
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from game.engine import Game, Phase, load_config
from game.storage import Storage

CONFIG = load_config(Path(__file__).parents[1] / "config" / "roles.yaml")
T0 = datetime(2026, 1, 1, tzinfo=timezone.utc)


@pytest.fixture
async def storage():
    db = await Storage.open(":memory:")
    yield db
    await db.close()


@pytest.fixture
async def file_storage(tmp_path):
    path = tmp_path / "games.sqlite"
    db = await Storage.open(str(path))
    yield db, path
    await db.close()


async def play(db, day=0, won=True, names=None, first_id=1):
    """Joue une vraie partie avec le moteur et l'enregistre. Les joueurs ont les ids first_id..first_id+4."""
    g = Game(CONFIG, first_id)
    names = names or [f"J{i + 1}" for i in range(5)]
    for i, name in enumerate(names):
        g.join(first_id + i, name)
    g.assign_roles(random.Random(4))
    g._puppeteer_id = g._puppet_id = None
    for p in g.players:
        p.role_id = p.initial_role_id = "serpentin"
        p.target_id = None
    g.start_match(0, random.Random(5))
    g.start_debate()
    g.start_vote()
    for p in g.players:
        g.submit_vote(p.user_id, {q.user_id: "serpentin" for q in g.players if q.user_id != p.user_id}, 0)
    for p in g.players:
        g.declare_objective(p.user_id, True)
    g.set_match_result(won)
    g.show_results()
    result = g.compute_results()
    gid = await db.record_game(g, result, 42, T0 + timedelta(days=day), T0 + timedelta(days=day, minutes=30))
    return g, result, gid


async def count(db, table):
    return (await (await db._db.execute(f"SELECT COUNT(*) FROM {table}")).fetchone())[0]


async def test_migrations_and_file_reopen(file_storage):
    db, path = file_storage
    version = await (await db._db.execute("PRAGMA user_version")).fetchone()
    assert version[0] == 3
    await play(db)
    await db.close()
    reopened = await Storage.open(str(path))
    assert len(await reopened.history()) == 1
    assert (await (await reopened._db.execute("PRAGMA user_version")).fetchone())[0] == 3
    await reopened.close()


async def test_record_game_votes_lines_and_rejection(storage):
    g, results, gid = await play(storage)
    rows = await (await storage._db.execute("SELECT * FROM game_players WHERE game_id=?", (gid,))).fetchall()
    assert len(rows) == 5
    assert {r["user_id"]: r["total"] for r in rows} == {p.user_id: p.total for p in results.players}
    lines = await (await storage._db.execute("SELECT reason_key,points FROM score_lines WHERE game_id=?", (gid,))).fetchall()
    assert len(lines) == sum(map(lambda p: len(p.lines), results.players))
    votes = await (await storage._db.execute("SELECT correct FROM votes WHERE game_id=?", (gid,))).fetchall()
    assert len(votes) == 20 and all(r[0] == 1 for r in votes)
    copy = g.votes()
    copy[1].clear()
    assert len(g.votes()[1]) == 4
    lobby = Game(CONFIG, 1)
    with pytest.raises(ValueError):
        await storage.record_game(lobby, results, 42, T0, T0)


async def test_record_transaction_rolls_back(storage):
    g, results, _ = await play(storage)
    before = {t: await count(storage, t) for t in ("games", "game_players", "score_lines", "votes", "players")}
    # user_id -1 n'a pas voté : les votes référencent un game_players absent -> violation de clé étrangère
    broken = replace(results, players=(replace(results.players[0], user_id=-1), *results.players[1:]))
    with pytest.raises(Exception):
        await storage.record_game(g, broken, 42, T0 + timedelta(days=2), T0 + timedelta(days=2, minutes=30))
    assert {t: await count(storage, t) for t in before} == before


async def test_leaderboard_seasons_and_profile(storage):
    _, first, _ = await play(storage, names=["Zed", "Amy", "Bo", "Cy", "Dee"])
    # Deuxième partie : mêmes ids 1..5, perdue
    _, second, _ = await play(storage, day=1, won=False, names=["Zed", "Amy", "Bo", "Cy", "Dee"])
    board = await storage.leaderboard()
    totals = {p.user_id: p.total for p in first.players}
    for p in second.players:
        totals[p.user_id] += p.total
    assert [e.points for e in board] == sorted(totals.values(), reverse=True)
    # tous à égalité de points : départage par nom
    assert [e.name for e in board] == ["Amy", "Bo", "Cy", "Dee", "Zed"]
    assert all(e.games == 2 and e.wins == 1 for e in board)
    prof = await storage.profile(1)
    assert prof.name == "Zed" and prof.games == 2 and prof.wins == 1
    assert prof.guesses_total == 8 and prof.correct_guesses == 8 and prof.guess_accuracy == 1.0
    assert prof.roles_played == {"serpentin": 2} and prof.objectives_done == 2
    assert prof.points == totals[1] and prof.best_game_points == first.players[0].total
    assert await storage.profile(999) is None

    old_season = (await storage.current_season(T0)).id
    season, podium = await storage.start_new_season("Saison suivante", T0 + timedelta(days=20))
    assert season.name == "Saison suivante" and season.ended_at is None
    assert [e.name for e in podium] == ["Amy", "Bo", "Cy"]
    assert await storage.leaderboard() == []
    assert len(await storage.leaderboard(old_season)) == 5
    await play(storage, day=30, names=["Zed", "Amy", "Bo", "Cy", "Dee"])
    assert len(await storage.leaderboard()) == 5
    assert (await storage.profile(1, season.id)).games == 1
    assert (await storage.profile(1)).games == 3


async def test_names_are_updated(storage):
    await play(storage, names=["A", "B", "C", "D", "E"])
    await play(storage, day=1, names=["Nouveau", "B", "C", "D", "E"])
    assert (await storage.profile(1)).name == "Nouveau"


async def test_history_recent_results_and_achievements(storage):
    await play(storage)
    await play(storage, day=1, first_id=3)   # joueurs 3..7 : le joueur 1 n'y est pas
    await play(storage, day=2)
    games = await storage.history()
    assert len(games) == 3
    assert [g.started_at for g in games] == sorted([g.started_at for g in games], reverse=True)
    mine = await storage.history(user_id=1)
    assert len(mine) == 2 and all(any(p[0] == 1 for p in g.players) for g in mine)
    assert len(mine[0].players) == 5
    assert len(await storage.history(limit=1)) == 1
    recent = await storage.recent_results(1, 1)
    assert len(recent) == 1 and recent[0].game_id == games[0].game_id
    assert await storage.unlock_achievement(1, "first", T0, recent[0].game_id)
    assert not await storage.unlock_achievement(1, "first", T0 + timedelta(days=1))
    assert await storage.achievements_of(1) == [("first", T0.isoformat(), recent[0].game_id)]


async def test_impostor_found_count(storage):
    _, _, gid = await play(storage)
    await storage._db.execute("UPDATE game_players SET initial_role='imposteur' WHERE game_id=? AND user_id=5", (gid,))
    await storage._db.execute("UPDATE votes SET guessed_role='imposteur',correct=1 WHERE game_id=? AND voter_id=1 AND target_id=5", (gid,))
    await storage._db.commit()
    assert await storage.impostor_found_count(1) == 1
    assert await storage.impostor_found_count(5) == 0


async def test_v1_database_migrates_to_latest(tmp_path):
    import aiosqlite
    from game.storage import MIGRATIONS
    path = tmp_path / "v1.sqlite"
    db = await aiosqlite.connect(path)
    await db.executescript(MIGRATIONS[0])
    await db.execute("PRAGMA user_version=1")
    await db.commit()
    await db.close()
    storage = await Storage.open(str(path))
    assert (await (await storage._db.execute("PRAGMA user_version")).fetchone())[0] == 3
    columns = {row[1] for row in await (await storage._db.execute("PRAGMA table_info(games)")).fetchall()}
    assert {"puppeteer_id", "puppet_id"} <= columns
    assert await (await storage._db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='side_guesses'")).fetchone()
    await storage.close()


async def test_record_game_saves_active_side_quest(file_storage):
    db, _ = file_storage
    g = Game(CONFIG, 1)
    for i in range(1, 6): g.join(i, f"J{i}")
    g.assign_roles(random.Random(4))
    g._puppeteer_id, g._puppet_id = 1, 2
    for p in g.players:
        p.role_id = p.initial_role_id = "serpentin"
        p.target_id = None
    g.start_match(0, random.Random(5)); g.start_debate(); g.start_vote()
    for p in g.players:
        side = 1 if p.user_id == 2 else 2
        if p.user_id == 1: side = None
        g.submit_vote(p.user_id, {q.user_id: "serpentin" for q in g.players if q.user_id != p.user_id}, side)
    for p in g.players: g.declare_objective(p.user_id, True)
    g.set_match_result(True); g.show_results(); results = g.compute_results()
    gid = await db.record_game(g, results, 42, T0, T0 + timedelta(minutes=30))
    row = await (await db._db.execute("SELECT puppeteer_id,puppet_id FROM games WHERE id=?", (gid,))).fetchone()
    assert tuple(row) == (1, 2)
    guesses = await (await db._db.execute("SELECT voter_id,guessed_id,correct FROM side_guesses WHERE game_id=?", (gid,))).fetchall()
    assert len(guesses) == 4
    assert all(r[2] == 1 for r in guesses)
