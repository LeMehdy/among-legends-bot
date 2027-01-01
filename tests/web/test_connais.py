"""Tu me connais ? : questions, secret des réponses, points, absents et profils."""
import json

from tests.web.test_rooms_life import offered, table
from tests.web.test_server import last, world  # noqa: F401
from web.games.connais import ALONE, CHANGES, FOUND, load_adult, load_questions


def test_questions_are_complete():
    assert not load_questions().keys() & load_adult().keys()
    items = [item for lines in [*load_questions().values(), *load_adult().values()] for item in lines]
    assert len(items) >= 100 and len({item[0] for item in items}) == len(items)
    for item in items:
        assert len(set(item)) == 5 and "{nom}" in item[0], item[0]
        assert not any("{nom}" in answer for answer in item[1:])


async def start(world, names=("Nox", "Kiwi", "Ami", "Zed"), laps="1", adult=()):
    room, people, pages, clock = await table(world, "connais", names)
    assert (await people[0].post(f"/api/rooms/{room.code}/act", action="start", data={"laps": laps, "packs": ["À table"], "adult": list(adult)}))[0] == 200
    return room, dict(zip(room.game.people(), people)), pages, clock


async def act(room, player, name, **data):
    return (await player.post(f"/api/rooms/{room.code}/act", action=name, data=data))[0]


async def test_answers_stay_secret_until_everyone_has_answered(world):
    room, people, *_ = await start(world)
    game = room.game
    others = [uid for uid in game.people() if uid != game.subject]
    assert await act(room, people[game.subject], "pick", choice="2") == 200
    for uid in others:
        quiz = game.view(uid, 0)["quiz"]
        assert quiz["picked"] is None and quiz["result"] is None and quiz["done"] == 1 and not quiz["mine"]
    assert await act(room, people[others[0]], "pick", choice="0") == 200
    assert await act(room, people[others[0]], "pick", choice="2") == 200  # il change d'avis
    assert await act(room, people[others[1]], "pick", choice="1") == 200
    assert game.phase == "ask"
    assert await act(room, people[others[2]], "pick", choice="3") == 200
    assert game.phase == "result" and game.total == {others[0]: FOUND + ALONE}
    result = game.view(others[1], 0)["quiz"]["result"]
    assert result["answer"] == 2 and result["picks"][2] == [[game._name(others[0]), FOUND + ALONE]]
    profile = await (await people[game.subject].client.get("/api/profile")).json()
    page = next(p for p in profile["pages"] if p["game"] == game.game_name)
    assert ["Te connaît le mieux", f"{game._name(others[0])}, 1 sur 1"] in page["stats"]
    scores = await (await people[others[0]].client.get("/api/scores?game=connais")).json()
    assert scores["board"][0]["points"] == FOUND + ALONE and scores["board"][0]["wins"] == 1 and len(scores["board"]) == 3
    stored = json.dumps([list(row) for table in ("connais_questions", "connais_guesses") for row in await (await game.storage._db.execute(f"SELECT * FROM {table}")).fetchall()], ensure_ascii=False)
    assert not any(answer in stored for answer in game.question[1:])


async def test_everyone_is_asked_as_often(world):
    room, people, *_ = await start(world, laps="2")
    game, seen, texts = room.game, [], []
    while game.phase != "over":
        seen.append(game.subject)
        texts.append(game.question[0])
        for player in people.values():
            assert await act(room, player, "pick", choice="0") == 200
        assert await act(room, people[game.host], "next" if game.queue else "finish") == 200
    assert sorted(seen) == sorted(game.people() * 2) and len(set(texts)) == 8
    assert all(points == 6 * FOUND for points in game.total.values())  # tout le monde trouve : pas de bonus


async def test_subject_can_change_question(world):
    room, people, *_ = await start(world)
    game = room.game
    other = next(uid for uid in game.people() if uid != game.subject)
    await act(room, people[other], "pick", choice="0")
    assert await act(room, people[other], "change") == 400
    for _ in range(CHANGES):
        before = game.question[0]
        assert await act(room, people[game.subject], "change") == 200
        assert game.question[0] != before and not game.picks
    assert "change" not in offered(room, game.subject)


async def test_a_silent_player_does_not_block(world):
    room, people, _, clock = await start(world)
    game, subject = room.game, room.game.subject
    for uid in game.people():
        if uid != subject:
            await act(room, people[uid], "pick", choice="0")
    host = next(uid for uid in game.people() if uid != subject)
    assert "skip" not in offered(room, host)
    clock[0] += 41
    await world[0].tick()
    assert await act(room, people[host], "skip") == 200
    assert game.subject != subject and game.asked == 2 and not game.total  # sans sa réponse, la question ne compte pas


async def test_late_player_is_asked_too_and_state_survives(world):
    room, people, *_ = await start(world)
    game = room.game
    for player in people.values():
        await act(room, player, "pick", choice="0")
    late = await world[1]("Tard")
    assert await act(room, late, "join") == 200
    assert game.queue[-1] == game.people()[-1] and game.size == 5
    copy = type(game).load(json.loads(json.dumps(game.dump())), game.storage)
    assert copy.queue == game.queue and copy.picks == game.picks and copy.view(1, 0)["quiz"] == game.view(1, 0)["quiz"]
    assert await act(room, late, "leave") == 200
    assert game.size == 4 and late not in game.queue


async def test_adult_themes_are_opt_in_shown_to_all_and_skippable(world):
    room, people, *_ = await start(world)
    game = room.game
    assert not game.adult and "18+" not in game.view(1, 0)["intro"]
    room, people, pages, _ = await table(world, "connais", ("Lou", "Sam", "Jo"))
    game, host = room.game, room.game.host
    form = {f["name"]: f for f in offered(room, host)["start"]["fields"]}
    assert form["adult"]["value"] == [] and not set(load_adult()) & {key for key, _ in form["packs"]["options"]}
    assert await act(room, people[0], "start", laps="3", packs=["Argent"], adult=["Hot"]) == 200
    people = dict(zip(game.people(), people))
    spicy = {item[0]: item for item in load_adult()["Hot"]}
    outsider = 999
    for uid in (*game.people(), outsider):
        assert "Hot" in game.view(uid, 0)["intro"]
    assert all("Hot" in game.inbox(uid, 0)[0]["text"] for uid in game.people())
    while not game.spicy:
        for player in people.values():
            await act(room, player, "pick", choice="0")
        assert await act(room, people[game.host], "next") == 200
    subject = game.subject
    text = next(iter(spicy))
    for _ in range(CHANGES + 3):
        game.question, game.spicy, game.changes = spicy[text], True, CHANGES
        assert await act(room, people[subject], "change") == 200
    assert game.subject == subject
    game.question, game.spicy = spicy[text], True
    for player in people.values():
        await act(room, player, "pick", choice="0")
    page = await (await people[subject].client.get("/api/scores?game=connais")).json()
    assert page["history"][0]["title"] == f"Une question 18+ sur {game._name(subject)}"


async def test_a_room_saved_before_an_update_still_loads(world):
    room, *_ = await start(world)
    old = {key: value for key, value in room.game.dump().items() if key not in ("adult", "spicy")}
    copy = type(room.game).load(json.loads(json.dumps(old)), room.game.storage)
    assert copy.adult == [] and copy.queue == room.game.queue
