"""Wavelength, sans navigateur."""
import json

import pytest

from game.storage import Storage
from web.games.wavelength import TEAMS, TOGETHER, Wavelength, dial_points, load_cards
from web.rooms import ActionError

NAMES = {uid: f"J{uid}" for uid in range(1, 12)}
T0 = 1_800_000_000.0
PACKS = list(load_cards())


@pytest.fixture
async def storage():
    async with await Storage.open(":memory:") as storage:
        await Wavelength.setup(storage)
        yield storage


def offered(room, uid):
    return {a["id"]: a for a in room.view(uid, T0)["actions"]}


async def act(room, uid, action_id, now=T0, **data):
    await room.act(uid, NAMES[uid], action_id, data, now)


async def started(storage, players=4, mode=TEAMS):
    room = Wavelength.create(1, "J1", storage)
    for uid in range(2, players + 1):
        await act(room, uid, "join")
    await act(room, 1, "start", mode=mode, packs=PACKS)
    return room


def crew(room):
    """Un joueur au curseur et un parieur."""
    return next(u for u in room.seats if room._moves(u)), next((u for u in room.seats if room.sides[u] != room.turn), None)


async def play(room, gap, bet=None):
    """Joue une manche avec le curseur à `gap` de la cible."""
    room.target = 50.0
    await act(room, room.psychic, "clue", text="un sauna")
    mover, bettor = crew(room)
    assert room.live(mover, 50 + gap, T0) and room.value == 50 + gap
    await act(room, mover, "lock")
    if room.phase == "bet":
        await act(room, bettor, bet or "left")


def test_cards_are_clean():
    cards = [card for pack in load_cards().values() for card in pack]
    assert len(PACKS) == 4 and len(cards) >= 120 and all(len(card) == 2 and all(len(side) <= 50 for side in card) for card in cards)
    assert len({" / ".join(card) for card in cards}) == len(cards)


@pytest.mark.parametrize("gap,points", [(0, 4), (2.5, 4), (2.6, 3), (-7.5, 3), (12.5, 2), (12.6, 0), (-60, 0)])
def test_zones(gap, points):
    assert dial_points(60 + gap, 60) == points


async def test_only_the_psychic_sees_the_target(storage):
    room = await started(storage, 5)
    for phase in ("clue", "dial", "bet"):
        assert room.phase == phase
        for uid in room.seats:
            dial = room.view(uid, T0)["dial"]
            assert (dial["target"] is not None) == (uid == room.psychic) and dial["verdict"] is None
            if uid != room.psychic:
                assert str(room.target) not in json.dumps(room.view(uid, T0))
        assert room.view(99, T0)["dial"]["target"] is None
        if phase == "clue":
            await act(room, room.psychic, "clue", text="x" * 200)
            assert len(room.clue) == 60
        elif phase == "dial":
            await act(room, crew(room)[0], "lock")


async def test_who_moves_the_dial(storage):
    room = await started(storage, 6)
    mover, bettor = crew(room)
    assert room.live(mover, 10, T0) is None  # pas encore d'indice
    await act(room, room.psychic, "clue", text="un sauna")
    other = next(u for u in room.seats if room._moves(u) and u != mover)
    for value in (True, None, "3", float("nan"), float("inf"), [1]):
        assert room.live(mover, value, T0) is None
    assert room.live(room.psychic, 10, T0) is None and room.live(bettor, 10, T0) is None and room.live(99, 10, T0) is None
    assert room.live(mover, 250, T0) == {"round": 1, "value": 100.0, "by": NAMES[mover]}
    assert room.live(other, 10, T0 + 0.3) is None  # l'autre le tient encore
    assert room.live(other, 10, T0 + 1)["value"] == 10
    await act(room, other, "lock")
    assert room.live(other, 60, T0 + 2) is None and room.value == 10


async def test_team_points_and_bets(storage):
    room = await started(storage)
    playing = room.turn
    await play(room, 5, "left")  # la cible est à gauche du curseur
    assert (room.gains[playing], room.gains[1 - playing]) == (3, 1)
    assert all(room.total[u] == room.gains[room.sides[u]] for u in room.seats)
    await act(room, 1, "next")
    assert room.turn == 1 - playing
    await play(room, 0, "left")
    assert (room.gains[room.turn], room.gains[1 - room.turn]) == (4, 0)
    await act(room, 1, "next")
    await play(room, -30, "left")
    assert room.gains == [0, 0]


async def test_first_team_to_ten_wins_then_the_match_restarts(storage):
    room = await started(storage)
    room.match = [9, 9]
    await play(room, 0)
    winner = room.turn
    assert room._winner == winner and "gagnent la partie" in room.view(1, T0)["dial"]["verdict"]["text"]
    before = dict(room.total)
    assert "start" in offered(room, 1) and "next" not in offered(room, 1)
    await act(room, 1, "start", mode=TEAMS, packs=PACKS[:1])
    assert room.match == [0, 0] and room.total == before and room.card in load_cards()[PACKS[0]]


async def test_a_tie_goes_on(storage):
    room = await started(storage)
    room.match[room.turn], room.match[1 - room.turn] = 7, 9
    await play(room, 5, "left")
    assert room.match == [10, 10] and room._winner is None and "next" in offered(room, 1)


async def test_together_everyone_scores_and_everyone_gives_a_clue(storage):
    room = await started(storage, 3, TOGETHER)
    psychics = []
    for number in range(7):
        psychics.append(room.psychic)
        assert "switch" not in offered(room, 1)
        await play(room, 5)
        assert room.phase == "result" and room.gains == [3, 0]
        if number < 6:
            await act(room, 1, "next")
    assert sorted(psychics[:3]) == [1, 2, 3] and room.match[0] == 21 and set(room.total.values()) == {21}
    assert "21 points sur 28" in room.view(1, T0)["dial"]["verdict"]["text"] and "start" in offered(room, 1)


async def test_teams_must_be_balanced(storage):
    room = Wavelength.create(1, "J1", storage)
    with pytest.raises(ActionError):
        await act(room, 1, "start", mode=TOGETHER, packs=PACKS)
    for uid in (2, 3, 4):
        await act(room, uid, "join")
    assert sorted(room.sides.values()) == [0, 0, 1, 1]
    await act(room, 2, "switch")
    with pytest.raises(ActionError):
        await act(room, 1, "start", mode=TEAMS, packs=PACKS)
    await act(room, 2, "switch")
    await act(room, 1, "start", mode=TEAMS, packs=PACKS)
    assert room.phase == "clue"


async def test_card_can_change_once(storage):
    room = await started(storage)
    before = list(room.card)
    await act(room, room.psychic, "swap")
    assert room.card != before
    with pytest.raises(ActionError):
        await act(room, room.psychic, "swap")


async def test_absent_players_never_block(storage):
    room = await started(storage)
    psychic, turn = room.psychic, room.turn
    witness = next(u for u in room.seats if u != psychic)
    assert "skip" not in offered(room, witness) and room.tick(T0 + 150)
    await act(room, witness, "skip")
    assert room.turn == turn and room.psychic != psychic and room.phase == "clue"
    await act(room, room.psychic, "clue", text="un sauna")
    assert room.tick(T0 + 180)
    await act(room, crew(room)[1], "lock")
    assert room.tick(T0 + 240)
    await act(room, room.psychic, "skip")
    assert room.phase == "result"


async def test_restart_and_departures(storage):
    room = await started(storage)
    await play(room, 5, "left")
    again = Wavelength.load(json.loads(json.dumps(room.dump())), storage)
    assert again.view(1, T0) == room.view(1, T0)
    await act(again, 1, "leave")
    again.view(2, T0)
    await act(again, again.host_id, "next")  # à trois, on passe tous ensemble
    assert again.phase == "clue" and not again._in_teams and again.match == [0, 0]


async def test_scores_and_profiles(storage):
    room = await started(storage)
    psychic = room.psychic
    await play(room, 5, "right")
    page = await Wavelength.score_page(storage, psychic)
    assert sorted(row["points"] for row in page["board"]) == [0, 0, 3, 3] and "un sauna" in page["history"][0]["title"]
    stats = dict((await Wavelength.player_page(storage, psychic))["stats"])
    assert stats["Indices réussis"] == "1/1" and stats["Écart moyen de tes indices"] == "5 sur 100"
    assert (await Wavelength.player_page(storage, 99))["stats"] == []


async def test_robots_play_without_touching_the_scores(storage):
    room = Wavelength.create(1, "J1", storage)
    room.test = True
    room.add_simulated_players()
    await act(room, 1, "start", mode=TEAMS, packs=PACKS)
    for _ in range(12):
        if room.phase == "result":
            await act(room, 1, "next")
        elif room.test_actions(1, T0):
            await room.act_test(1, "robots", {}, T0)
            if room.phase == "dial" and "lock" in offered(room, 1):
                await act(room, 1, "lock")
            elif room.phase == "dial":
                await room.act(next(u for u in room.seats if room._moves(u)), "", "lock", {}, T0)
        else:
            await act(room, 1, "clue", text="moi")
    assert room.number > 1 and not (await Wavelength.score_page(storage, 1))["board"]
