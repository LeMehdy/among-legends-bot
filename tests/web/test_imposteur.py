"""Le jeu de l'imposteur, sans navigateur."""
import json

import pytest

from game.storage import Storage
from web.games.imposteur import IMPOSTEUR, MEUTE, SADDOGGO, WAIT, WordImpostor, gives_the_word_away, is_the_word, load_themes, simple
from web.rooms import ActionError

NAMES = {1: "Nox", 2: "Lila", 3: "Sam", 4: "Kiwi", 5: "Max", 6: "Zoé"}
T0 = 1_800_000_000.0


@pytest.fixture
async def storage():
    async with await Storage.open(":memory:") as storage:
        await WordImpostor.setup(storage)
        WordImpostor.private = None
        yield storage


def offered(room, uid):
    return {a["id"]: a for a in room.view(uid, T0)["actions"]}


async def act(room, uid, action_id, now=T0, **data):
    await room.act(uid, NAMES[uid], action_id, data, now)


async def started(storage, players=4, turns="1", sad=None, impostor=2):
    room = WordImpostor.create(1, "Nox", storage)
    for uid in range(2, players + 1):
        await act(room, uid, "join")
    await act(room, 1, "start", themes=["Animaux"], turns=turns, saddoggo="yes" if sad else "no")
    room.roles = {uid: IMPOSTEUR if uid == impostor else SADDOGGO if uid == sad else MEUTE for uid in room.seats}
    room.word, room.other, room.theme = "Lion", "Tigre", "Animaux"
    return room


async def give_clues(room):
    while room.phase == "clues":
        await act(room, room.queue[0][0], "clue", text=f"indice{len(room.clues)}")


async def vote(room, **who):
    for uid, target in who.items():
        await act(room, int(uid[1:]), "vote", who=str(target))


def test_themes_have_enough_pairs_of_different_words():
    themes = load_themes()
    assert len(themes) >= 18 and "League of Legends" in themes and "Smash Bros" in themes
    for name, pairs in themes.items():
        words = [w for pair in pairs for w in pair]
        assert len(pairs) >= 25 and all(len(pair) == 2 for pair in pairs), name
        assert len({simple(w) for w in words}) == len(words), name
        assert all(is_the_word(a, a, words) and not is_the_word(b, a, words) for a, b in pairs), name


def test_private_theme_pairs_every_word_together(tmp_path):
    path = tmp_path / "prive.yaml"
    path.write_text("Les copains: [Ana, Bob, Cléo]", encoding="utf-8")
    assert load_themes(path)["Les copains"] == [("Ana", "Bob"), ("Ana", "Cléo"), ("Bob", "Cléo")]
    path.write_text("[cassé", encoding="utf-8")
    assert load_themes(path) == load_themes()


async def test_three_to_six_players(storage):
    room = WordImpostor.create(1, "Nox", storage)
    await act(room, 2, "join")
    settings = dict(themes=["Animaux", "Marques"], turns="2", saddoggo="no")
    with pytest.raises(ActionError, match="3 joueurs"):
        await act(room, 1, "start", **settings)
    await act(room, 3, "join")
    with pytest.raises(ActionError, match="4 joueurs"):
        await act(room, 1, "start", **{**settings, "saddoggo": "yes"})
    for uid in (4, 5, 6):
        await act(room, uid, "join")
    assert "join" not in offered(room, 7)
    for wrong in ([], ["Inconnu"], "Animaux", None):
        with pytest.raises(ActionError):
            await act(room, 1, "start", **{**settings, "themes": wrong})
    with pytest.raises(ActionError):
        await act(room, 2, "start", **settings)
    await act(room, 1, "start", **{**settings, "saddoggo": "yes"})
    assert room.theme in ("Animaux", "Marques") and len(room.queue) == 12
    assert sorted(room.roles.values()) == [IMPOSTEUR] + [MEUTE] * 4 + [SADDOGGO]


async def test_nothing_tells_the_impostor_who_they_are(storage):
    room = await started(storage, players=5, sad=5)
    for phase in ("clues", "vote"):
        def screen(uid):
            return json.dumps([room.view(uid, T0), [m["title"] for m in room.inbox(uid, T0) if "À toi" not in m["title"]]], ensure_ascii=False)
        assert screen(2).replace("Tigre", "Lion").replace('"1"', "").replace('"2"', "").lower().count("imposteur") == screen(3).lower().count("imposteur") == 0
        assert room.view(2, T0)["headline"] == "Tigre" and room.view(3, T0)["headline"] == "Lion"
        assert room.view(2, T0)["headline_image"] is None and room.view(5, T0)["headline_image"]
        assert "Lion" not in screen(2) and "Tigre" not in screen(3)
        for uid in (5, 9):  # le SadDoggo et un visiteur ne voient aucun mot
            assert "Lion" not in screen(uid) and "Tigre" not in screen(uid)
        assert not any(word in m.text for m in room.messages for word in ("Lion", "Tigre", "imposteur"))
        if phase == "clues":
            await give_clues(room)


async def test_saddoggo_never_starts(storage):
    for _ in range(30):
        room = await started(storage)
        room.saddoggo = True
        room._deal()
        assert room.roles[room.seats[0]] != SADDOGGO and len(set(room.seats)) == 4


async def test_clue_rules(storage):
    room = await started(storage, players=4, sad=4)
    room.queue = [[1, 0], [2, 0], [4, 0], [3, 0]]
    for wrong in ("lions", "deux mots", "...", "x" * 30):
        with pytest.raises(ActionError):
            await act(room, 1, "clue", text=wrong)
    with pytest.raises(ActionError):
        await act(room, 3, "clue", text="crinière")
    await act(room, 1, "clue", text="Tigre")  # pas de refus : ce n'est pas son mot
    with pytest.raises(ActionError, match="déjà"):
        await act(room, 2, "clue", text="tigre")
    await act(room, 2, "clue", text="savane")
    await act(room, 4, "clue", text="lion")
    assert [seat["clues"] for seat in room.view(9, T0)["circle"]["seats"] if seat["id"] == 2] == [[["Tour 1", "savane"]]]


async def test_pack_wins_when_the_impostor_is_out(storage):
    room = await started(storage)
    await give_clues(room)
    await vote(room, p1=2, p2=1, p3=2, p4=2)
    assert room.phase == "guess" and "imposteur" in room.news
    await act(room, 2, "guess", text="puma")
    assert (room.phase, room.outcome, room.points) == ("result", MEUTE, {1: 3, 3: 3, 4: 3})
    assert "Tigre" in room.view(3, T0)["headline"]
    board = (await WordImpostor.score_page(storage, 1))["board"]
    assert {row["user_id"]: row["points"] for row in board} == {1: 3, 2: 0, 3: 3, 4: 3}
    page = await WordImpostor.player_page(storage, 1)
    assert page["stats"][0] == ["Manches gagnées", "1/1"] and page["stats"][-1][1] == "1/1" and page["history"]


async def test_wrong_votes_go_on_until_one_is_left(storage):
    room = await started(storage)
    await give_clues(room)
    await vote(room, p1=3, p2=3, p3=2, p4=3)
    assert room.phase == "clues" and "était dans la meute" in room.view(1, T0)["intro"] and room.columns == ["Tour 1", "Tour 2"]
    assert "Lion" not in json.dumps(room.view(2, T0)) and offered(room, 3) == {}
    await give_clues(room)
    await vote(room, p1=4, p2=4, p4=2)
    assert room.outcome == "infiltres" and room.points == {2: 4, 3: 1}  # deux éliminations évitées, et un bon flair chez Sam


@pytest.mark.parametrize("answer,wins", [("le lion", True), ("lionn", True), ("tigre", False)])
async def test_saddoggo_gets_one_guess(storage, answer, wins):
    room = await started(storage, players=5, sad=5)
    await give_clues(room)
    await vote(room, p1=5, p2=5, p3=5, p4=5, p5=1)
    assert room.phase == "guess" and "guess" not in offered(room, 1)
    await act(room, 5, "guess", text=answer)
    if wins:
        assert room.outcome == SADDOGGO and room.points == {5: 3, 2: 1, 1: 1, 3: 1, 4: 1}
    else:
        assert room.phase == "clues" and room._alive and 5 not in [uid for uid, _ in room.queue]


async def test_impostor_and_saddoggo_can_win_together(storage):
    room = await started(storage, players=4, sad=4)
    await give_clues(room)
    await vote(room, p1=3, p2=3, p3=1, p4=3)
    assert room.points == {2: 3, 4: 3} and "gagnent" in room.view(1, T0)["headline"]


async def test_finding_the_impostor_is_not_enough_with_a_saddoggo(storage):
    room = await started(storage, players=5, sad=5)
    await give_clues(room)
    await vote(room, p1=2, p2=1, p3=2, p4=2, p5=2)
    assert room.phase == "guess" and "guess" in offered(room, 2)
    await act(room, 2, "guess", text="lion")
    assert room.phase == "clues" and "était l'imposteur" in room.news and "lion" not in json.dumps(room.view(5, T0), ensure_ascii=False).lower()  # le SadDoggo ne l'apprend pas
    await give_clues(room)
    await vote(room, p1=5, p3=5, p4=5, p5=1)
    await act(room, 5, "guess", text="puma")
    assert room.outcome == MEUTE and room.points[2] == 1 and room.points[1] == 3
    assert {row["user_id"]: row["wins"] for row in (await WordImpostor.score_page(storage, 1))["board"]} == {1: 1, 2: 0, 3: 1, 4: 1, 5: 0}


async def test_old_scores_keep_their_wins(tmp_path):
    async with await Storage.open(str(tmp_path / "s.db")) as old:
        await old._db.execute("CREATE TABLE imposteur_players(round_id INTEGER NOT NULL, user_id INTEGER NOT NULL, name TEXT NOT NULL, role TEXT NOT NULL, good_votes INTEGER NOT NULL, votes INTEGER NOT NULL, points INTEGER NOT NULL, PRIMARY KEY(round_id,user_id))")
        await old._db.execute("INSERT INTO imposteur_players VALUES(1,1,'Nox','meute',1,1,2),(1,2,'Lila','imposteur',0,1,0)")
        for _ in range(2):
            await WordImpostor.setup(old)
        assert {row["name"]: row["wins"] for row in (await WordImpostor.score_page(old, 1))["board"]} == {"Nox": 1, "Lila": 0}


async def test_two_ties_eliminate_nobody(storage):
    room = await started(storage)
    await give_clues(room)
    await vote(room, p1=2, p2=1, p3=2, p4=1)
    assert room.phase == "clues" and {uid for uid, _ in room.queue} == {1, 2}
    await give_clues(room)
    assert {value for value, _ in offered(room, 3)["vote"]["fields"][0]["options"]} == {"1", "2"}
    await vote(room, p1=2, p2=1, p3=2, p4=1)
    assert room.phase == "clues" and not room.out and len(room.queue) == 4 and room.columns == ["Tour 1", "Égalité", "Tour 2"]


async def test_an_absent_player_does_not_block_the_game(storage):
    room = await started(storage, players=3, impostor=3)
    absent = room.queue[0][0]
    other = next(uid for uid in room.seats if uid != absent)
    assert "skip" not in offered(room, other) and not room.tick(T0 + 5)
    late = T0
    while room.phase != "vote":
        late += 61
        assert room.tick(late) and not room.tick(late)
        await act(room, other, "skip", now=late)
    await act(room, other, "vote", now=late, who=str(absent))
    assert room.tick(late + WAIT["vote"])
    await act(room, other, "skip", now=late)
    if room.phase == "guess":  # l'absent était l'imposteur : sa dernière chance passe aussi
        room.tick(late + 1)
        late += 200
        room.tick(late)
        await act(room, other, "skip", now=late)
    assert room.phase == "result"
    room.tick(late + 200)
    await act(room, next(uid for uid in room.seats if uid != room.host_id), "next", now=late + 200)
    assert room.number == 2 and room.phase == "clues"


async def test_players_come_and_go_between_rounds(storage):
    room = await started(storage, players=3)
    assert offered(room, 4) == {} and "leave" not in offered(room, 1)
    await give_clues(room)
    await vote(room, p1=3, p2=3, p3=1)
    await act(room, 4, "join")
    await act(room, 1, "leave")
    assert room.host_id == 2
    room.view(2, T0), room.view(4, T0)
    await act(room, 2, "start", themes=["Animaux"], turns="1", saddoggo="no")
    assert sorted(room.seats) == [2, 3, 4]


async def test_restart_keeps_the_round(storage):
    room = await started(storage, players=5, sad=5)
    for step in range(4):
        again = WordImpostor.load(json.loads(json.dumps(room.dump())), storage)
        assert again.dump() == room.dump()
        assert all(again.view(uid, T0) == room.view(uid, T0) for uid in NAMES)
        room = again
        if step == 0:
            await give_clues(room)
        elif step == 1:
            await vote(room, p1=5, p2=5, p3=5, p4=5)
        elif step == 2:
            await vote(room, p5=1)


async def test_pairs_do_not_come_back_before_the_theme_is_used_up(storage):
    room = await started(storage, players=3)
    keys = []
    for _ in range(25):
        room.used = []  # seule la base s'en souvient, comme dans un nouveau salon
        await room._new_round(T0)
        keys.append(room._key((room.word, room.other)))
        await room._end_round(MEUTE, T0)
    assert len(set(keys)) == 25
    await room._new_round(T0)
    assert room._key((room.word, room.other)) == keys[0]


def test_word_comparison():
    assert gives_the_word_away("dent", "Brosse à dents") and gives_the_word_away("Potter", "Harry Potter")
    assert not gives_the_word_away("mur", "Requin") and not gives_the_word_away("roi", "Couronne")
    assert not is_the_word("l'eponge bob", "Bob l'éponge", []) and is_the_word("bob l eponge", "Bob l'éponge", [])
    assert not is_the_word("Acteur", "Facteur", ["Acteur", "Facteur"]) and not is_the_word("", "Riz", [])


async def test_robots_play_whole_rounds_without_touching_scores(storage):
    room = WordImpostor.create(1, "Nox", storage)
    room.test = True
    room.add_simulated_players()
    for _ in range(12):
        await act(room, 1, "start", themes=["Marques"], turns="2", saddoggo="yes")
        await room.act_test(1, "impostor", {"who": "-1"}, T0)
        for step in range(200):
            if room.phase == "result":
                break
            await room.act_test(1, "robots", {}, T0)
            if room.phase == "clues" and room.queue[0][0] == 1:
                await act(room, 1, "clue", text=f"moi{step}")
            elif room.phase == "vote" and 1 not in room.votes and 1 in room._alive:
                await act(room, 1, "vote", who=str(next(s for s in room.suspects if s != 1)))
            elif room.phase == "guess" and room.out[-1] == 1:
                await act(room, 1, "guess", text="rien")
        assert room.phase == "result"
    assert (await WordImpostor.score_page(storage, 1))["board"] == []
