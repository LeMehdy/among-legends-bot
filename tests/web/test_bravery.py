"""Ultimate Bravery : le tirage respecte les règles de LoL, et la partie se déroule sans navigateur."""
import copy
import json

import pytest

from game.storage import Storage
from web.games import lol_data
from web.games.bravery import HARD, HELL, LEVELS, OK, RANDOM, ROLES, UltimateBravery, change_champion, draw, fits, is_magic, is_physical
from web.rooms import ActionError

NAMES = {1: "Nox", 2: "Lila", 3: "Sam", 4: "Kiwi", 5: "Max", 6: "Zoé"}
T0 = 1_800_000_000.0
DATA = lol_data.load()


@pytest.fixture
async def storage():
    async with await Storage.open(":memory:") as storage:
        await UltimateBravery.setup(storage)
        yield storage


def offered(room, uid):
    return {a["id"]: a for a in room.view(uid, T0)["actions"]}


async def act(room, uid, action_id, now=T0, **data):
    await room.act(uid, NAMES[uid], action_id, data, now)


async def drawn(storage, *levels):
    room = UltimateBravery.create(1, "Nox", storage)
    for uid in range(2, len(levels) + 1):
        await act(room, uid, "join")
    for uid, level in enumerate(levels, 1):
        await act(room, uid, "choose", role=RANDOM, level=level)
    await act(room, 1, "start")
    return room


def assert_buyable(build):
    items, champion = build["items"], build["champion"]
    assert len({item["id"] for item in items}) == 6 and items[0] in DATA["boots"] and not any(item in DATA["boots"] for item in items[1:])
    groups = [group for item in items for group in item.get("groups", ())]
    assert len(groups) == len(set(groups)), [item["name"] for item in items]
    assert champion["ranged"] or not any(item.get("ranged") for item in items)
    assert len({spell["key"] for spell in build["max"]}) == 3 and all(spell in champion["spells"] for spell in build["max"])
    assert len({spell["id"] for spell in build["spells"]}) == 2 and (lol_data.SMITE in {spell["id"] for spell in build["spells"]}) == (build["role"] == "jungle")
    assert bool(build["starter"]) == (build["role"] in ("jungle", "support"))
    runes = build["runes"]
    second = next(tree for tree in DATA["runes"] if tree["name"] == runes["second"])
    rows = [next(i for i, slot in enumerate(second["slots"]) if rune in slot) for rune in runes["extra"]]
    assert runes["first"] != runes["second"] and len(runes["main"]) == 4 and len(runes["shards"]) == 3 and rows == sorted(set(rows)) and 0 not in rows


@pytest.mark.parametrize("level", LEVELS)
@pytest.mark.parametrize("role", ROLES)
def test_every_draw_can_be_played(level, role):
    for _ in range(150):
        build = draw(DATA, role, level, set())
        assert_buyable(build)
        champion, spells = build["champion"], {spell["id"] for spell in build["spells"]}
        if level == OK:
            assert fits(champion, role) and "SummonerFlash" in spells
        if level == HELL:
            wrong = is_physical if champion["damage"] == "kMagic" else is_magic
            assert not fits(champion, role) and "SummonerFlash" not in spells and all(wrong(item) for item in build["items"][1:])
        other = change_champion(DATA, build, {champion["id"]})
        assert_buyable(other)
        assert level == HARD or (other["champion"]["damage"] == "kMagic") == (champion["damage"] == "kMagic")
        assert other["champion"] != champion and other["runes"] == build["runes"] and other["spells"] == build["spells"]
        if other["champion"]["ranged"] or not any(item.get("ranged") for item in build["items"]):
            assert other["items"] == build["items"]


def test_incomplete_data_is_refused(tmp_path):
    broken = copy.deepcopy(DATA)
    broken["items"] = broken["items"][:10]
    with pytest.raises(ValueError):
        lol_data.check(broken)
    path = tmp_path / "lol.json"
    lol_data.save(broken, path)
    assert lol_data.load(path) == DATA
    path.write_text("{")
    assert lol_data.load(path) == DATA


async def test_refresh_keeps_the_new_patch(storage, tmp_path, monkeypatch):
    async def fetch(current):
        return {**DATA, "version": "99.1.1"}
    monkeypatch.setattr(lol_data, "fetch", fetch)
    monkeypatch.setattr(UltimateBravery, "path", tmp_path / "lol.json")
    monkeypatch.setattr(UltimateBravery, "data", DATA)
    await UltimateBravery.refresh()
    assert UltimateBravery.data["version"] == lol_data.load(tmp_path / "lol.json")["version"] == "99.1.1"


async def test_everyone_picks_a_different_role_and_sees_all_draws(storage):
    room = UltimateBravery.create(1, "Nox", storage)
    for uid in range(2, 6):
        await act(room, uid, "join")
    with pytest.raises(ActionError):
        await act(room, 6, "join")
    await act(room, 1, "choose", role="mid", level=HELL)
    with pytest.raises(ActionError):
        await act(room, 2, "choose", role="mid", level=OK)
    await act(room, 2, "choose", role="top", level=RANDOM)
    await act(room, 1, "start")
    assert {b["role"] for b in room.builds.values()} == set(ROLES) and len({b["champion"]["id"] for b in room.builds.values()}) == 5
    assert (room.builds[1]["role"], room.builds[1]["level"], room.builds[2]["role"]) == ("mid", HELL, "top")
    view = room.view(3, T0)
    assert view["sheet"]["id"] == 3 and {s["id"] for s in view["sheets"]} == {1, 2, 4, 5}
    assert len(room.inbox(4, T0)) == 1


async def test_one_reroll_then_only_the_champion(storage):
    room = await drawn(storage, OK, HARD)
    before = copy.deepcopy(room.builds)
    await act(room, 1, "reroll")
    assert room.builds[1] != before[1] and room.builds[2] == before[2]
    assert (room.builds[1]["role"], room.builds[1]["level"]) == (before[1]["role"], OK)
    with pytest.raises(ActionError):
        await act(room, 1, "reroll")
    champion = room.builds[1]["champion"]
    await act(room, 1, "champion")
    assert room.builds[1]["champion"] != champion and "reroll" in offered(room, 2)
    await act(room, 2, "begin")
    assert not {"reroll", "champion"} & set(offered(room, 2))


async def test_points_and_scores(storage):
    room = await drawn(storage, HELL, HARD, OK)
    await act(room, 1, "begin")
    await act(room, 2, "report", result="win")
    await act(room, 1, "declare", respected="yes")
    await act(room, 2, "declare", respected="no")
    await act(room, 3, "declare", respected="yes")
    assert room.phase == "result" and room.total == {1: 4, 2: 0, 3: 2}
    page = await UltimateBravery.score_page(storage, 1)
    assert [(r["name"], r["points"], r["wins"]) for r in page["board"]] == [("Nox", 4, 1), ("Sam", 2, 1), ("Lila", 0, 1)]
    assert len(page["history"][0]["players"]) == 3
    assert dict((await UltimateBravery.player_page(storage, 2))["stats"])["Tirages respectés"] == "0/1"
    await act(room, 1, "start")
    await act(room, 1, "begin")
    await act(room, 1, "report", result="loss")
    for uid in (1, 2, 3):
        await act(room, uid, "declare", respected="yes")
    assert room.total == {1: 5, 2: 1, 3: 3}
    await act(room, 1, "finish")
    assert room.finished and [row["name"] for row in room.view(2, T0)["scores"]] == ["Nox", "Sam", "Lila"]


async def test_a_silent_player_never_blocks(storage):
    room = await drawn(storage, OK, OK)
    await act(room, 1, "begin")
    await act(room, 1, "report", result="win")
    await act(room, 1, "declare", respected="yes")
    assert "close" not in offered(room, 1) and room.tick(T0 + 120)
    await act(room, 1, "close")
    assert room.total == {1: 2, 2: 0}


async def test_restart_and_departures(storage):
    room = await drawn(storage, OK, HELL)
    again = UltimateBravery.load(json.loads(json.dumps(room.dump())), storage)
    assert again.view(2, T0) == room.view(2, T0)
    await act(again, 1, "begin")
    await act(again, 1, "report", result="loss")
    for uid in (1, 2):
        await act(again, uid, "declare", respected="yes")
    await act(again, 1, "leave")
    assert again.host_id == 2 and [s["id"] for s in again.view(2, T0)["sheets"]] == []
    again.view(3, T0)
    await act(again, 2, "leave")
    assert again.cancelled


async def test_robots_play_without_touching_the_scores(storage):
    room = UltimateBravery.create(1, "Nox", storage)
    room.test = True
    room.add_simulated_players()
    await act(room, 1, "start")
    await act(room, 1, "begin")
    await act(room, 1, "report", result="win")
    await act(room, 1, "declare", respected="yes")
    await room.act_test(1, "robots", {}, T0)
    assert room.phase == "result" and not (await UltimateBravery.score_page(storage, 1))["board"]


async def test_map_shows_everyone_and_the_reels_never_change(storage):
    game = UltimateBravery.create(1, "Nox", storage)
    await game.act(2, "Kiwi", "join", {}, 0)
    await game.act(2, "Kiwi", "choose", {"role": "mid", "level": "ok"}, 0)
    role = next(a for a in game.view(1, 0)["actions"] if a["id"] == "choose")["fields"][0]
    assert role["others"] == [["Kiwi", "mid"]]
    assert "mid" in dict(role["spots"]) and "mid" not in dict(role["options"])
    await game.act(1, "Nox", "start", {}, 0)
    sheet = game.view(1, 0)["sheet"]
    assert sheet == game.view(1, 0)["sheet"] and sheet["reel"][-1].endswith(f"/{game.builds[1]['champion']['id']}.png")
