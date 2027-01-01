"""Changer de jeu dans un salon : qui peut le faire, qui suit, et les victoires de la soirée."""
import pytest

from tests.web.test_rooms_life import ALL, table
from tests.web.test_server import last, world  # noqa: F401
from web.server import Site


@pytest.mark.parametrize("game", ALL)
async def test_everyone_follows_the_host_to_another_game(world, game):
    first = "quiz" if game != "quiz" else "tarot"
    room, people, pages, _ = await table(world, first, ("Nox", "Kiwi"))
    url, nox = f"/api/rooms/{room.code}/game", room.game.host
    before = room.game.people()
    assert (await people[1].post(url, game=game))[0] == 400  # pas l'hôte
    assert (await people[0].post(url, game="rien"))[0] == 400
    assert (await people[0].post(url, game=game))[0] == 200
    assert room.game.game_id == game and room.game.people() == before and room.game.host == nox
    state = await last(pages[1])
    assert state["game_id"] == game and state["messages"][0]["title"] == "🎲 On change de jeu" and state["evening"]["games"] == []
    assert len((await last(pages[0]))["evening"]["games"]) == len(ALL) - 1


async def test_not_in_the_middle_nor_with_too_many_players(world):
    room, people, _, _ = await table(world, "tarot")
    url = f"/api/rooms/{room.code}"
    assert (await people[0].post(url + "/game", game="classement"))[0] == 400  # deux joueurs au plus
    assert (await people[0].post(url + "/act", action="start", data={"size": "3", "rounds": "1"}))[0] == 200
    assert (await people[0].post(url + "/game", game="quiz"))[0] == 400 and room.game.game_id == "tarot"


async def test_wins_add_up_across_games_and_survive_a_restart(world):
    site = world[0]
    room, people, pages, clock = await table(world, "tarot")
    url, uids = f"/api/rooms/{room.code}", room.game.people()
    for count, game in enumerate(("tarot", "dessin"), 1):
        room.game.total = {uids[0]: 3, uids[1]: 9, uids[2]: 1}
        room.game._step("over", clock[0])
        await site._changed(room, clock[0])
        await site._changed(room, clock[0])  # la même partie ne compte qu'une fois
        assert room.crowns == {uids[1]: count}
        if count == 1:
            assert (await people[0].post(url + "/game", game="dessin"))[0] == 200
    assert (await last(pages[2]))["evening"]["crowns"] == [["Kiwi", 2]]
    again = Site(site.storage, site.clock)
    await again.start()
    assert again.rooms[room.code].crowns == {uids[1]: 2} and again.rooms[room.code].crowned
