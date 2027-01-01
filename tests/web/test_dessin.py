"""Gribouille : secret du mot, dessin partagé en direct, points, indices, absents et mots maison."""
import json

import pytest

from tests.web.test_rooms_life import offered, table
from tests.web.test_server import last, world  # noqa: F401
from web.games.dessin import OURS, Sketch, load_words, same_word


@pytest.mark.parametrize("typed,word,near", [("Un chien", "chien", 0), ("champignons", "champignon", 0), ("l'ile", "île", 0), ("blitzcrank", "Blitzcrank", 0), ("chein", "chien", 1), ("chien", "chat", 2), ("", "chat", 2), ("blitzkrank", "Blitzcrank", 1),
                                             ("les dents de la mer", "Les Dents de la mer", 0), ("lion", "lit", 2)])
def test_forgiving_words(typed, word, near):
    assert same_word(typed, word) == near


def test_words_are_drawable():
    for theme, words in load_words().items():
        assert len(words) >= 40 and len(words) == len(set(words)), theme
        assert all(2 <= len(word) <= 50 for word in words), theme


async def start(world, names=("Nox", "Kiwi", "Ami"), **values):
    room, people, pages, clock = await table(world, "dessin", names)
    data = {"rounds": "1", "seconds": "80", "themes": ["Facile"], "custom": "", **values}
    assert (await people[0].post(f"/api/rooms/{room.code}/act", action="start", data=data))[0] == 200
    return room, dict(zip(room.game.people(), people)), dict(zip(room.game.people(), pages)), clock


async def act(room, player, name, **data):
    return (await player.post(f"/api/rooms/{room.code}/act", action=name, data=data))[0]


async def test_word_stays_secret_and_points_follow_the_order(world):
    room, people, _, clock = await start(world, custom="le chapeau de Nox, , banane violette")
    game = room.game
    drawer = game.drawer
    a, b = [uid for uid in people if uid != drawer]
    assert OURS in [theme for _, theme in game.choices] and game.view(a, clock[0])["sketch"]["choices"] == []
    assert await act(room, people[a], "pick", word="0") == 400
    assert await act(room, people[drawer], "pick", word="1") == 200
    assert game.word not in json.dumps(game.view(a, clock[0]), ensure_ascii=False)
    assert await act(room, people[drawer], "guess", text=game.word) == 400
    assert await act(room, people[a], "guess", text="zzzzzzzz") == 200
    assert await act(room, people[a], "guess", text=game.word) == 200
    assert await act(room, people[a], "guess", text=f"trop facile {game.word}") == 200  # visible seulement par ceux qui savent
    assert game.word not in json.dumps(game.view(b, clock[0]), ensure_ascii=False) and game.word in json.dumps(game.view(drawer, clock[0]), ensure_ascii=False)
    assert await act(room, people[b], "guess", text=game.word.upper()) == 200
    assert game.phase == "reveal" and game.total == {a: 5, b: 4, drawer: 5}


async def test_drawing_is_shared_live_and_replayed_to_latecomers(world):
    room, people, pages, clock = await start(world)
    site, game = world[0], room.game
    drawer = game.drawer
    other = next(uid for uid in people if uid != drawer)
    await act(room, people[drawer], "pick", word="0")
    await last(pages[other])
    send = lambda uid, kind, v, turn=None: pages[uid].send_json({"live": {"turn": turn or game.turn, "s": kind, "v": v}})
    await send(other, "l", [1, 1, 5, 5])  # pas le dessinateur
    await send(drawer, "l", [1, 1, 10, 20])
    await send(drawer, "+", [30, 40, 50, 60])
    await send(drawer, "l", [99, 1, 10, 20])  # couleur inconnue
    await send(drawer, "+", [30, -4])
    await send(drawer, "f", [4, 100, 100])
    got = [await pages[other].receive_json(timeout=2) for _ in range(3)]
    assert [(m["s"], m["v"]) for m in got] == [("l", [1, 1, 10, 20]), ("+", [30, 40, 50, 60]), ("f", [4, 100, 100])]
    assert game.ops == [["l", 1, 1, 10, 20, 30, 40, 50, 60], ["f", 4, 100, 100]]
    page = await people[other].ws(room.code)
    seen = [await page.receive_json(timeout=2), await page.receive_json(timeout=2)]
    assert seen[0]["type"] == "room" and seen[1]["s"] == "all" and seen[1]["v"] == game.ops
    await send(drawer, "u", [])
    assert (await page.receive_json(timeout=2))["s"] == "u" and len(game.ops) == 1
    again = Sketch.load(json.loads(json.dumps(game.dump())), site.storage)
    assert again.ops == game.ops and again.view(other, clock[0])["sketch"] == game.view(other, clock[0])["sketch"]


async def test_clock_hints_and_end(world):
    room, people, _, clock = await start(world, names=("Nox", "Kiwi"))
    site, game = world[0], room.game
    clock[0] += 15
    await site.tick()
    assert game.phase == "draw"  # mot choisi par le site
    game.word = "parapluie"
    clock[0] += 75
    for _ in range(5):
        await site.tick()
    guesser = next(uid for uid in people if uid != game.drawer)
    assert len(game.hints) == 3 and sum(c is not None for c in game.view(guesser, clock[0])["sketch"]["word"]) == 3
    clock[0] += 5
    await site.tick()
    assert game.phase == "reveal" and not any(game.total.values())
    clock[0] += 9
    await site.tick()
    assert game.phase == "pick" and game.drawer == guesser
    await act(room, people[guesser], "pick", word="0")
    other = next(uid for uid in people if uid != guesser)
    await act(room, people[other], "guess", text=game.word)
    game.ops = [["l", 1, 1, 1, 1]]
    assert await act(room, people[other], "like") == 200 and await act(room, people[other], "like") == 400
    clock[0] += 9
    await site.tick()
    assert game.phase == "over"
    page = await Sketch.score_page(game.storage, other)
    assert [(row["points"], row["wins"]) for row in page["board"]] == [(5, 1), (5, 1)]
    assert ["Cœurs reçus", "1"] in (await Sketch.player_page(game.storage, guesser))["stats"]


async def test_absent_or_gone_drawer_is_skipped(world):
    room, people, _, clock = await start(world)
    game = room.game
    first = game.drawer
    game.absent = {first}
    assert game.tick(clock[0]) and game.drawer != first and game.phase == "pick"
    game.absent = set()
    second = game.drawer
    assert await act(room, people[second], "leave") == 200
    assert game.phase in ("pick", "over") and game.drawer != second
    assert "join" in offered(room, second) or game.phase == "over"
