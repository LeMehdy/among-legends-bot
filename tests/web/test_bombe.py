"""Bomb Party : mots acceptés, tours, explosions, fin de manche et enregistrement."""
import json

import pytest

from tests.web.test_rooms_life import offered, table
from tests.web.test_server import last, world  # noqa: F401
from web.games import bombe
from web.games.bombe import ABSENT_SECONDS, BONUS, BOOM_SECONDS, LIVES, MAX_LIVES
from scripts.build_words import plain as plain_when_built
from web.games.words import Dictionary, dictionary, plain

WORDS = ["Avion".lower(), "lionne", "addition", "élève", "œuf", "porte-clé", "champion", "camion", "million", "action"]


@pytest.fixture(autouse=True)
def few_words(monkeypatch):
    known = Dictionary(["ion:9000", *(f"+{word}" for word in WORDS)])
    monkeypatch.setattr(bombe, "dictionary", lambda: known)
    return known


def test_words_ignore_accents_and_hyphens(few_words):
    assert plain("Œuf") == "oeuf" and plain("Porte-Clé") == "portecle" and plain("l'été") == "lete"
    assert "ELEVE" in few_words and "porte clé" in few_words and "zzz" not in few_words
    assert all("ion" in plain(word) for word in few_words.examples("ion", ["avion"])) and "avion" not in few_words.examples("ion", ["avion"], 9)


def test_the_real_dictionary_fits_every_level():
    real = dictionary()
    assert len(real.words) > 300_000
    for word in ("avion", "mangeons", "chevaux", "élève", "cœur", "peut-être", "kebab", "allâmes"):
        assert word in real and plain(word) == plain_when_built(word)
    for word in ("blorpion", "zzz", "mehdy"):
        assert word not in real
    assert not any(word in real.shown for word in ("putain", "merde"))
    for _, least, seconds, floor in bombe.LEVELS.values():
        groups = [name for name, count in real.groups.items() if count >= least]
        assert len(groups) > 100 and seconds[0] > floor
        assert all(real.examples(name, []) for name in groups)


async def start(world, names=("Nox", "Kiwi", "Ami")):
    room, people, pages, clock = await table(world, "bombe", names)
    assert (await people[0].post(f"/api/rooms/{room.code}/act", action="start", data={"level": "normal"}))[0] == 200
    return room, dict(zip(room.game.people(), people)), pages, clock


def say(room, people, word):
    return people[room.game.turn].post(f"/api/rooms/{room.code}/act", action="word", data={"word": word})


async def explode(world, room, clock):
    clock[0] = max(clock[0], room.game.ends_at)
    await world[0].tick()
    assert room.game.phase == "boom"
    clock[0] += BOOM_SECONDS
    await world[0].tick()


async def test_words_pass_the_bomb(world):
    room, people, _, clock = await start(world)
    game = room.game
    first, second, _ = game.seats
    assert "word" in offered(room, first) and "word" not in offered(room, second)
    ends = game.ends_at
    for word, why in (("zzz", "Il manque ION"), ("blionk", "Pas dans le dictionnaire")):
        assert (await say(room, people, word))[0] == 200
        assert game.turn == first and game.view(second, clock[0])["bomb"]["miss"][1:] == [word, why]
    assert (await people[second].post(f"/api/rooms/{room.code}/act", action="word", data={"word": "avion"}))[0] == 400
    assert (await say(room, people, "AVION"))[0] == 200
    assert game.turn == second and game.ends_at >= ends and game.last[first] == "avion"
    await say(room, people, "avion")
    assert game.turn == second and game.miss[2] == "Déjà dit"


async def test_the_page_never_learns_when_it_explodes(world):
    room, people, *_ = await start(world)
    game = room.game
    for uid in game.seats:
        view = game.view(uid, game.lit_at + 2)["bomb"]
        assert view["lit"] == 2 and str(game.ends_at) not in json.dumps(view) and "ends_at" not in view and view["examples"] == []


async def test_a_late_word_is_too_late(world):
    room, people, _, clock = await start(world)
    game, holder = room.game, room.game.turn
    clock[0] = game.ends_at
    assert (await say(room, people, "avion"))[0] == 200
    assert game.phase == "boom" and game.lives[holder] == LIVES - 1


async def test_last_one_alive_wins_and_it_is_saved_once(world):
    room, people, _, clock = await start(world)
    game = room.game
    winner = game.seats[0]
    while game.phase != "result":
        if game.turn == winner:
            game.said.clear()
            await say(room, people, "avion")
        await explode(world, room, clock)
    assert game.points == {game.out[0]: 0, game.out[1]: 1, winner: 2} and game.total == game.points
    await world[0].tick()
    page = await (await people[winner].client.get("/api/scores?game=bombe")).json()
    assert len(page["history"]) == 1 and [row["points"] for row in page["board"]] == [2, 1, 0] and page["board"][0]["wins"] == 1
    mine = next(p for p in (await (await people[winner].client.get("/api/profile")).json())["pages"] if p["game"] == "Bomb Party")
    assert ["Plus long mot", "avion"] in mine["stats"]
    copy = type(game).load(json.loads(json.dumps(game.dump())), game.storage)
    assert copy.points == game.points and copy.lives == game.lives


async def test_all_bonus_letters_give_a_life(world):
    room, people, *_ = await start(world)
    game, holder = room.game, room.game.turn
    game.alphabet[holder] = "".join(set(BONUS) - set("avion"))
    await say(room, people, "avion")
    assert game.lives[holder] == MAX_LIVES and game.alphabet[holder] == ""


async def test_absent_player_does_not_hold_the_table(world):
    room, people, _, clock = await start(world)
    game = room.game
    game.absent = {game.seats[1]}
    await say(room, people, "avion")
    assert game.ends_at == clock[0] + ABSENT_SECONDS


async def test_restart_gives_the_bomb_more_time(world):
    room, _, _, clock = await start(world)
    copy = type(room.game).load(json.loads(json.dumps(room.game.dump())), room.game.storage)
    assert copy.tick(clock[0] + 500) and copy.phase == "play" and copy.ends_at > clock[0] + 500


async def test_others_see_the_word_being_typed(world):
    room, people, pages, _ = await start(world)
    game = room.game
    page = dict(zip(game.people(), pages))
    other = next(uid for uid in game.seats if uid != game.turn)
    for each in pages:
        await last(each)
    await page[other].send_json({"live": "triche"})
    await page[game.turn].send_json({"live": "avi"})
    assert await page[other].receive_json(timeout=2) == {"type": "live", "by": game._name(game.turn), "turn": game.turns, "text": "avi"}
