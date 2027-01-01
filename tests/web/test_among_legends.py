"""Une partie complète sur le site, sans navigateur ni Discord."""
import json
import re
from pathlib import Path

import pytest

from game.engine import Phase
from game.storage import Storage
from web.games.among_legends import AmongLegends, load_site_config
from web.rooms import ActionError

NAMES = {1: "Nox", 2: "Lila", 3: "Sam", 4: "Kiwi", 5: "Max"}
T0 = 1_800_000_000.0


@pytest.fixture
async def storage():
    async with await Storage.open(":memory:") as storage:
        yield storage


def actions(room, uid, now=T0):
    return {a["id"]: a for a in room.view(uid, now)["actions"]}


async def act(room, uid, action_id, now=T0, **data):
    await room.act(uid, NAMES[uid], action_id, data, now)


async def in_game(storage, **roles):
    room = AmongLegends.create(1, NAMES[1], storage)
    for uid in range(2, 6):
        await act(room, uid, "join")
    await act(room, 1, "draw")
    game = room.game
    game._puppeteer_id = game._puppet_id = None
    for p in game.players:
        p.role_id = p.initial_role_id = roles.get(f"j{p.user_id}", "serpentin")
        p.target_id = None
    await act(room, 1, "start")
    return room


async def in_vote(storage, **roles):
    room = await in_game(storage, **roles)
    await act(room, 1, "finish")
    await act(room, 1, "result", won="win")
    await act(room, 1, "start_vote")
    return room


def test_texts_never_mention_the_bot_or_private_messages():
    config = load_site_config()
    texts = [t for r in config.roles.values() for t in (r.objective, r.mj_intro)] + [config.timers.voleur.victim_objective, *config.timers.voleur.messages.values()]
    assert not [t for t in texts if re.search(r"\bbot\b|\bMP\b", t)]


async def test_only_the_host_draws_and_only_when_full(storage):
    room = AmongLegends.create(1, "Nox", storage)
    assert "draw" not in actions(room, 1) and "join" in actions(room, 2)
    for uid in range(2, 6):
        await act(room, uid, "join")
    assert "draw" in actions(room, 1) and "draw" not in actions(room, 2)
    with pytest.raises(ActionError):
        await act(room, 2, "draw")
    assert actions(room, 9) == {}


async def test_order_reaches_only_its_player(storage):
    room = await in_game(storage, j2="droide", j1="imposteur")
    late = T0 + 9 * 60
    assert room.tick(late)
    title = room.inbox(2, late)[0]
    assert title["title"] == "🤖 Nouvel ordre" and title["age"] == 0
    order = title["text"]
    for uid in (1, 3, 4, 5, 9):
        everything = json.dumps([room.view(uid, late), room.inbox(uid, late), room.summary()], ensure_ascii=False)
        assert order not in everything and "Droïde" not in everything


async def test_a_role_is_only_visible_to_its_owner_before_results(storage):
    room = await in_vote(storage, j1="imposteur", j2="droide", j3="escroc", j4="romeo", j5="pacifiste")
    for uid in NAMES:
        view = room.view(uid, T0)
        assert len(view["cards"]) == 1 and "scores" not in view
    assert room.view(9, T0)["cards"] == []


async def test_steal_accuse_and_curse(storage):
    room = await in_game(storage, j1="voleur", j2="droide")
    now = T0 + 60
    with pytest.raises(ActionError):
        await act(room, 3, "steal", now, target="2")
    with pytest.raises(ActionError, match="Réponse inconnue"):
        await act(room, 1, "steal", now, target="1")
    await act(room, 1, "steal", now, target="2")
    assert room.view(1, now)["cards"][0]["title"].endswith("Droïde")
    assert "volé" in room.inbox(2, now)[0]["text"]
    await act(room, 2, "accuse", now, suspect="1")
    assert "accuse" not in actions(room, 2, now)
    curse = actions(room, 2, now)["curse"]["fields"][0]["options"][0][0]
    await act(room, 2, "curse", now, curse=curse)
    assert curse in room.inbox(1, now)[0]["text"]
    assert room.view(1, now)["cards"][0]["title"].endswith("Maudit")


async def test_puppet_order(storage):
    room = await in_game(storage)
    room.game._puppeteer_id, room.game._puppet_id = 3, 4
    await act(room, 3, "order", text="Dis banane")
    assert room.inbox(4, T0)[0]["text"] == "Dis banane"
    assert all("Dis banane" not in json.dumps(room.view(uid, T0)) for uid in (1, 2, 4, 5))
    with pytest.raises(ActionError):
        await act(room, 4, "order", text="Et toi ?")


async def play_votes(room, voters=NAMES):
    for uid in voters:
        guesses = {f["name"]: "serpentin" for f in actions(room, uid)["vote"]["fields"] if f["name"] != "side"}
        await act(room, uid, "vote", side="0", **guesses)
        await act(room, uid, "declare", done="yes")


async def test_full_game_records_scores_once(storage):
    room = await in_vote(storage, j1="imposteur")
    await play_votes(room)
    assert actions(room, 1)["results"]["confirm"] is None
    await act(room, 1, "results")
    view = room.view(5, T0)
    assert len(view["scores"]) == 5 and view["table"]["rows"][0]["name"] == "Nox"
    assert room.recorded and "save_scores" not in actions(room, 1)
    page = await AmongLegends.score_page(storage, 2)
    assert len(page["board"]) == 5 and len(page["history"]) == 1
    profile = await AmongLegends.player_page(storage, 2)
    assert [b for b in profile["badges"] if b["done"]] and profile["stats"][0] == ["Parties", "1"]
    assert len(profile["roles"]) == len(profile["history"]) == 1
    assert (await AmongLegends.player_page(storage, 99))["stats"] == []
    assert "None" not in json.dumps(view, ensure_ascii=False)


async def test_results_can_be_forced_without_a_missing_player(storage):
    room = await in_vote(storage)
    await play_votes(room, (1, 2, 3, 4))
    assert "Max" in actions(room, 1)["results"]["confirm"]
    await act(room, 2, "nudge")
    assert room.inbox(5, T0)[0]["title"] == "🔔 On t'attend" and room.inbox(4, T0)[0]["title"] != "🔔 On t'attend"
    with pytest.raises(ActionError, match="minute"):
        await act(room, 3, "nudge")
    await act(room, 1, "results")
    assert room.game.phase is Phase.RESULTS


async def test_failed_save_can_be_retried(storage, monkeypatch):
    room = await in_vote(storage)
    await play_votes(room)
    real = storage.record_game

    async def broken(*_):
        raise OSError("disque plein")
    monkeypatch.setattr(storage, "record_game", broken)
    await act(room, 1, "results")
    assert not room.recorded
    monkeypatch.setattr(storage, "record_game", real)
    await act(room, 4, "save_scores")
    assert room.recorded and len(await storage.history()) == 1


@pytest.mark.parametrize("phase", ["lobby", "in_game", "vote", "results"])
async def test_restart_keeps_everything(storage, phase):
    if phase == "lobby":
        room = AmongLegends.create(1, "Nox", storage)
    elif phase == "in_game":
        room = await in_game(storage, j2="droide")
        room.tick(T0 + 9 * 60)
    else:
        room = await in_vote(storage)
        await play_votes(room)
        if phase == "results":
            await act(room, 1, "results")
    now = T0 + 9 * 60
    again = AmongLegends.load(json.loads(json.dumps(room.dump())), storage)
    for uid in NAMES:
        assert again.view(uid, now) == room.view(uid, now) and again.inbox(uid, now) == room.inbox(uid, now)


def test_rules_page_matches_the_config():
    rules = (Path(__file__).parents[2] / "web" / "static" / "rules.js").read_text(encoding="utf-8")
    config = load_site_config()
    assert sorted(re.findall(r'name: "([^"]+)", dog:', rules)) == sorted(r.name for r in config.roles.values() if r.enabled)
    droid, double, thief, puppet = config.timers.droide, config.timers.double_face, config.timers.voleur, config.side_quests.puppet
    for text in (f"toutes les {droid.every_min_minutes} à {droid.every_max_minutes} minutes", f"toutes les {double.switch_min_minutes} à {double.switch_max_minutes} minutes",
                 f"{thief.window_end_minute} premières minutes", f"avant la {thief.accuse_end_minute}e minute", f"jusqu'à {puppet.max_orders} ordres"):
        assert text in rules, text
