"""Classement à l'aveugle : données, points, secret du duel et enregistrement."""
import pytest

from tests.web.test_server import last, world  # noqa: F401
from tests.web.test_rooms_life import offered, table
from web.games.classement import BEST, SIZE, load_opinions, load_tops, places, worth


def test_every_top_has_ten_items_and_a_source():
    tops = load_tops()
    assert len({top["name"] for top in tops}) == len(tops) >= 25
    for top in tops:
        assert len({text for text, _ in top["items"]}) == SIZE, top["name"]
        assert top["source"] and top["hint"] and top["family"] and top["url"].startswith("https://")
        values = [value for _, value in top["items"]]
        for i, value in enumerate(values):  # une égalité est toujours formée de voisins
            assert not value or values.count(value) == 1 or value in (values[i - 1] if i else None, values[i + 1] if i + 1 < SIZE else None)
    assert len(load_opinions()) >= 15


def test_ties_accept_both_places():
    right = places([["a", "9"], ["b", "7"], ["c", "7"], ["d", ""], ["e", ""]])
    assert right == {"a": {0}, "b": {1, 2}, "c": {1, 2}, "d": {3}, "e": {4}}
    assert [worth(n) for n in range(5)] == [3, 2, 1, 0, 0]


async def start(world, kind="tops", names=("Nox", "Kiwi")):
    room, people, pages, clock = await table(world, "classement", names)
    form = offered(room, room.game.host)["start"]
    data = {f["name"]: f["value"] for f in form["fields"]} | {"kind": kind}
    assert (await people[0].post(f"/api/rooms/{room.code}/act", action="start", data=data))[0] == 200
    return room, people, clock


async def test_duel_is_secret_then_scored(world):
    room, people, _ = await start(world)
    game, url = room.game, f"/api/rooms/{room.code}/act"
    nox, kiwi = game.people()
    truth = [text for text, _ in game.truth]
    for step in range(SIZE):
        item = game.order[step]
        assert game.view(nox, 0)["ladder"]["item"] == item
        assert (await people[0].post(url, action="place", data={"slot": str(truth.index(item))}))[0] == 200
        assert "place" not in offered(room, nox)  # on attend l'autre
        seen = str({key: value for key, value in game.view(kiwi, 0).items() if key != "actions"})
        assert "result" not in seen and game.source not in seen
        assert game.view(kiwi, 0)["ladder"]["slots"] == game.boards[kiwi]
        for later in game.order[step + 1:]:
            assert f"'{later}'" not in seen
        free = SIZE - 1 - truth.index(item)
        assert (await people[1].post(url, action="place", data={"slot": str(free)}))[0] == 200
        if step < SIZE - 1:
            assert (await people[1].post(url, action="place", data={"slot": str(free)}))[0] == 400  # place prise
    result = game.view(kiwi, 0)["ladder"]["result"]
    assert game.phase == "result" and result["scores"][0] == BEST and result["scores"][1] < BEST and result["title"] == "Nox gagne !"
    assert not any("point" in tag for p in game.view(nox, 0)["players"] for tag in p["tags"])
    scores = (await (await people[0].client.get("/api/scores?game=classement")).json())
    assert scores["board"][0]["name"] == "Nox" and scores["board"][0]["points"] == BEST and scores["board"][0]["wins"] == 1
    page = next(p for p in (await (await people[0].client.get("/api/profile?name=Nox")).json())["pages"] if p["game"] == game.game_name)
    assert ["Meilleur score", "30 sur 30"] in page["stats"]


async def test_opinions_compare_without_points(world):
    room, people, _ = await start(world, "avis")
    game = room.game
    for _ in range(SIZE):
        slot = game.boards[game.people()[0]].index(None)
        for p in people:
            assert (await p.post(f"/api/rooms/{room.code}/act", action="place", data={"slot": str(slot)}))[0] == 200
    result = game.view(0, 0)["ladder"]["result"]
    assert result["title"] == "100 % d'accord" and result["scores"] is None and all(row["same"] for row in result["rows"])
    assert not any(game.total.values())
    scores = (await (await people[0].client.get("/api/scores?game=classement")).json())
    assert scores["board"] == [] and len(scores["history"]) == 1


async def test_only_two_play_and_a_silent_player_does_not_block(world):
    room, people, clock = await start(world)
    third = await world[1]("Ami")
    assert (await third.post(f"/api/rooms/{room.code}/act", action="join"))[0] == 400
    game, (nox, kiwi) = room.game, room.game.people()
    await people[0].post(f"/api/rooms/{room.code}/act", action="place", data={"slot": "4"})
    assert "skip" not in offered(room, nox)
    clock[0] += 46
    await world[0].tick()
    assert (await people[0].post(f"/api/rooms/{room.code}/act", action="skip"))[0] == 200
    assert game.step == 1 and sum(text is not None for text in game.boards[kiwi]) == 1
    copy = type(game).load(game.dump(), game.storage)
    assert copy.boards == game.boards and copy.order == game.order


async def test_a_top_does_not_come_back_before_the_others(world):
    room, *_ = await start(world)
    names = {top["name"] for top in load_tops()}
    game = room.game
    for _ in range(len(names) - 1):
        await game._new_round(0)
    assert set(game.used) == names


async def test_absent_host_leaves_the_room_to_the_other(world):
    from web.server import ABSENT_SECONDS
    room, people, pages, clock = await table(world, "classement", ("Nox", "Kiwi"))
    nox, kiwi = room.game.people()
    await pages[0].close()
    await last(pages[1])
    await world[0].tick()
    clock[0] += ABSENT_SECONDS
    await world[0].tick()
    assert room.game.host == kiwi
    assert (await people[1].post(f"/api/rooms/{room.code}/act", action="remove", data={"who": str(nox)}))[0] == 200
    assert room.game.people() == [kiwi]
