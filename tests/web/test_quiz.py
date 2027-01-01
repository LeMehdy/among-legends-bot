"""Quiz DOGaming : correction des réponses écrites, secret des choix, points, questions retirées, absents et profils."""
import json

import pytest

from tests.web.test_rooms_life import offered, table
from tests.web.test_server import last, world  # noqa: F401
from web.games.answers import is_right
from web.games.quiz import WORTH, Quiz, load_questions


def test_questions_are_complete():
    themes = load_questions()
    items = [item for lines in themes.values() for item in lines]
    assert len(items) >= 2000 and min(len(lines) for lines in themes.values()) >= 20
    assert len({item["text"] for item in items}) == len(items)
    for item in items:
        choices = [item["good"][0], *item["bad"]]
        assert len(choices) == 4 == len({c.lower() for c in choices}) and all(choices) and item["level"] in (0, 1, 2), item["text"]


def test_every_answer_is_accepted_and_every_trap_refused():
    for item in (item for lines in load_questions().values() for item in lines):
        for good in item["good"]:
            assert is_right(good, item["good"], item["bad"], item["text"]), (item["text"], good)
        for bad in item["bad"]:
            assert not is_right(bad, item["good"], item["bad"], item["text"]), (item["text"], item["good"], bad)


@pytest.mark.parametrize("typed,good,bad,question", [
    ("ramses 2", "Ramsès II", ["Toutânkhamon", "Khéops", "Séthi Ier"], "Quel pharaon ?"),
    ("zidane", "Zinédine Zidane", ["Thierry Henry", "Didier Deschamps", "Lilian Thuram"], "Qui a marqué ?"),
    ("anakin", "Anakin Skywalker", ["Dark Maul", "Yoda", "Han Solo"], "Qui est le padawan ?"),
    ("sept", "7", ["5", "9", "12"], "Combien de boules ?"), ("7", "Sept", ["Cinq", "Neuf", "Douze"], "Combien ?"),
    ("40", "40 litres", ["30 litres", "50 litres", "60 litres"], "Combien ?"), ("3000", "3 000", ["2 000", "4 000", "5 000"], "Combien ?"),
    ("pacman", "Pac-Man", ["Kirby", "Sonic", "Mario"], "Quel jeu ?"), ("un crocodyle", "Le crocodile", ["Un lion", "Un tigre", "Un chat"], "Quel animal ?"),
    ("19e siecle", "XIXe siècle", ["XVIIe siècle", "XVIIIe siècle", "XXe siècle"], "Quel siècle ?"), ("padme", "Sénatrice Padmé", ["Leia", "Rey", "Jyn"], "Avec qui ?"),
    ("L", "L", ["Near", "Mello", "Conan"], "Quel détective ?"), ("œuf", "Un oeuf", ["Lait", "Sel", "Eau"], "Quoi ?")])
def test_forgiving_answers(typed, good, bad, question):
    assert is_right(typed, [good], bad, question)


@pytest.mark.parametrize("typed,good,bad,question", [
    ("1941", "1940", ["1942", "1943", "1944"], "Quand ?"), ("irak", "Iran", ["Syrie", "Oman", "Qatar"], "Quel pays ?"), ("", "Rome", ["Milan", "Turin", "Pise"], "Où ?"), ("le", "Rome", ["Milan", "Turin", "Pise"], "Où ?"),
    ("jean", "Jean Reno", ["Omar Sy", "Dany Boon", "Gad Elmaleh"], "Quel acteur ?"), ("dupont", "Jacques Dupont", ["Marie Dupont", "Omar Sy", "Dany Boon"], "Qui ?"), ("3", "2,4 milliards", ["1 milliard", "3 milliards", "5 milliards"], "Combien ?")])
def test_refused_answers(typed, good, bad, question):
    assert not is_right(typed, [good], bad, question)


async def start(world, names=("Nox", "Kiwi", "Ami"), **values):
    room, people, pages, clock = await table(world, "quiz", names)
    data = {"count": "10", "level": "mix", "themes": list(load_questions()), **values}
    assert (await people[0].post(f"/api/rooms/{room.code}/act", action="start", data=data))[0] == 200
    return room, dict(zip(room.game.people(), people)), pages, clock


async def act(room, player, name, **data):
    return (await player.post(f"/api/rooms/{room.code}/act", action=name, data=data))[0]


def good(game):
    return game.deck[game.at]["good"][0]


async def test_cash_carre_duo(world):
    room, people, *_ = await start(world)
    game, (nox, kiwi, ami) = room.game, room.game.people()
    assert [item["level"] for item in game.deck] == sorted(item["level"] for item in game.deck) and len(game.deck) == 10
    assert await act(room, people[kiwi], "help", mode="carre") == 200
    assert await act(room, people[ami], "help", mode="duo") == 200
    views = {uid: game.view(uid, 0)["trivia"] for uid in people}
    assert views[nox]["choices"] == [] and len(views[kiwi]["choices"]) == 4 and len(views[ami]["choices"]) == 2
    assert views[nox]["result"] is None and good(game) in views[ami]["choices"]
    assert await act(room, people[kiwi], "cash", answer="x") == 400  # l'aide prise, plus de Cash
    assert await act(room, people[kiwi], "help", mode="duo") == 400
    assert await act(room, people[nox], "cash", answer=good(game).upper()) == 200
    assert await act(room, people[nox], "cash", answer="autre") == 400  # une seule réponse
    assert await act(room, people[kiwi], "choose", choice=str(game.four.index(good(game)))) == 200
    assert game.phase == "ask" and good(game) not in json.dumps({**game.view(nox, 0), "trivia": {**game.view(nox, 0)["trivia"], "answer": ""}}, ensure_ascii=False).replace(game.deck[0]["text"], "")
    assert await act(room, people[ami], "choose", choice=str(game.two.index(good(game)))) == 200
    assert game.phase == "result" and game.total == {nox: WORTH["cash"], kiwi: WORTH["carre"], ami: WORTH["duo"]}


async def test_host_corrects_and_removes_a_question(world):
    room, people, *_ = await start(world)
    game, (nox, kiwi, ami) = room.game, room.game.people()
    await act(room, people[nox], "cash", answer=good(game))
    await act(room, people[kiwi], "cash", answer="n'importe quoi du tout")
    await act(room, people[ami], "cash", answer="zzzzzzzzzz")
    assert "accept" not in offered(room, kiwi) and await act(room, people[nox], "accept", who=str(nox)) == 400
    assert await act(room, people[nox], "accept", who=str(kiwi)) == 200
    assert game.total == {nox: 5, kiwi: 5, ami: 0} and game.cash == {nox: 1, kiwi: 1, ami: 0} and game.asked == {nox: 1, kiwi: 1, ami: 1}
    assert await act(room, people[nox], "void") == 200
    assert set(game.total.values()) == {0} == set(game.asked.values()) and await act(room, people[nox], "void") == 400
    text = game.deck[0]["text"]
    rows = await (await game.storage._db.execute("SELECT question FROM quiz_seen WHERE removed=1")).fetchall()
    assert [row["question"] for row in rows] == [text]
    game.themes, game.length = [game.deck[0]["theme"]], "30"
    assert text not in [item["text"] for item in game._draw({}, {text})]


async def test_join_leave_absent_and_finish(world):
    room, people, pages, clock = await start(world, ("Nox", "Kiwi", "Ami"))
    site, player, *_ = world
    game, (nox, kiwi, ami) = room.game, room.game.people()
    late = await player("Zed")
    assert await act(room, late, "join") == 200 and game.phase == "ask"
    await act(room, people[nox], "cash", answer=good(game))
    await act(room, people[kiwi], "cash", answer=good(game))
    assert await act(room, late, "leave") == 200 and game.phase == "ask"
    assert "skip" not in offered(room, nox)
    game.absent = {ami}
    assert await act(room, people[nox], "skip") == 200 and game.phase == "result"
    assert await act(room, people[nox], "next") == 200 and game.at == 1
    await act(room, people[nox], "cash", answer="zzzzzzzzzz")
    await act(room, people[kiwi], "cash", answer="zzzzzzzzzz")
    assert await act(room, people[ami], "leave") == 200 and game.phase == "result"  # plus personne à attendre
    assert await act(room, people[nox], "stop") == 200
    assert "gagnent ensemble" in game.view(nox, 0)["intro"]  # à égalité, tout le monde gagne
    page = await Quiz.score_page(game.storage, nox)
    assert [(row["points"], row["wins"]) for row in page["board"]] == [(5, 1), (5, 1)] and page["history"][0]["title"] == "2 questions"
    assert ["Trouvées en Cash", "1"] in (await Quiz.player_page(game.storage, nox))["stats"]


async def test_seen_questions_come_last_and_room_survives_a_restart(world):
    room, people, *_ = await start(world, themes=["Foot"], count="30", level="0")
    game = room.game
    assert len({item["text"] for item in game.deck}) == 30 and {item["theme"] for item in game.deck} == {"Foot"}
    seen = {item["text"]: 5.0 for item in load_questions()["Foot"][:60]}
    game.level = "1"
    fresh = [item for item in load_questions()["Foot"] if item["level"] == 1 and item["text"] not in seen]
    game.length = str(min(10, len(fresh)))
    game.used = []
    assert not seen.keys() & {item["text"] for item in game._draw(seen, set())}
    nox = game.people()[0]
    await act(room, people[nox], "help", mode="carre")
    again = Quiz.load(json.loads(json.dumps(game.dump())), game.storage)
    assert again.view(nox, 0)["trivia"] == game.view(nox, 0)["trivia"] and again.modes == {nox: "carre"}
