"""Tarot : règles du pli, écart, comptes, secret des mains, robots, absents et reprise après redémarrage."""
import json
import random

import pytest

from tests.web.test_rooms_life import offered, table
from tests.web.test_server import world  # noqa: F401
from web.games import tarot_bot, tarot_rules as r
from web.games.tarot import MOVES, SLOW, Tarot

P, C, K, T = (lambda v, s=s: r.card_of(s, v) for s in range(4))  # pique, cœur, carreau, trèfle


def test_pack_is_worth_91_points():
    assert sum(map(r.value, range(78))) == 182
    assert r.name(P(14)) == "le roi de pique" and r.name(C(1)) == "l'as de cœur" and r.name(K(13)) == "la dame de carreau" and r.name(21) == "le 21 d'atout"


@pytest.mark.parametrize("hand,trick,expected", [
    ([P(2), P(14), C(3), 5, 0], [P(9)], [P(2), P(14), 0]),  # fournir, ou l'Excuse
    ([C(3), 5, 12, 0], [P(9)], [5, 12, 0]),  # couper
    ([C(3), 5, 12], [P(9), 8], [12]),  # surcouper
    ([C(3), 5, 7], [P(9), 8], [5, 7]),  # pisser dessous
    ([C(3), K(4), 0], [P(9)], [C(3), K(4), 0]),  # défausse
    ([C(3), 5, 12], [0, 8], [12]),  # l'Excuse entame : la deuxième carte décide
    ([C(3), 5], [0], [C(3), 5]),
])
def test_what_can_be_played(hand, trick, expected):
    assert sorted(r.legal(hand, trick)) == sorted(expected)


def test_called_suit_is_not_led_on_the_first_trick():
    assert r.legal([C(3), P(2), 4], [], True, C(14)) == [P(2), 4]
    assert r.legal([C(3), C(14), 4], [], True, C(14)) == [C(14), 4]
    assert r.legal([C(3), C(5)], [], True, C(14)) == [C(3), C(5)] and r.legal([C(3), 4], [], False, C(14)) == [C(3), 4]


def test_who_wins_the_trick():
    assert r.winner([P(9), C(14), P(10), 0]) == 2
    assert r.winner([P(14), 1, 3, P(2)]) == 2
    assert r.winner([0, K(2), P(14), K(5)]) == 3


def test_discard_rules():
    hand = [P(14), 0, 1, 21, 4, 5, 6, C(2), C(3)]
    assert r.discard_error(hand, [C(2), C(3), 4], 3) is None
    assert r.discard_error(hand, [C(2), 5, 4], 3) and r.discard_error(hand, [C(2), C(3), 1], 3) and r.discard_error(hand, [C(2), C(3), P(14)], 3) and r.discard_error(hand, [C(2), C(3)], 3)
    assert r.discard_error([*hand, C(4)], [C(2), C(3), 4], 3)  # assez de petites cartes : pas d'atout


def test_call_a_queen_with_four_kings():
    kings = [r.card_of(s, 14) for s in range(4)]
    assert r.callable_cards([kings[0], 5]) == kings and r.callable_cards(kings) == [r.card_of(s, 13) for s in range(4)]


def test_handfuls():
    hand = [0, *range(3, 12)]
    assert r.handful(hand, 4) == 0 and r.handful(hand, 3) is None and r.handful(hand, 5) == 1
    assert r.handful_cards(hand, 4, 0)[-1] == 0 and 0 not in r.handful_cards([*hand, 15], 4, 0)


def test_excuse_keeps_its_points_but_changes_side_on_the_last_trick():
    # Le preneur (1) joue l'Excuse au premier pli, gagné par la défense.
    deal = r.count_deal({1}, [([[1, 0], [2, P(2)], [3, P(14)]], 3), ([[3, P(3)], [1, 21], [2, P(4)]], 1)], "attack", [])
    assert deal["bouts"] == 2 and deal["points"] == (9 - 1) + 11 and deal["tricks"] == {"attack": 1, "defense": 1}
    last = r.count_deal({1}, [([[1, P(5)], [2, P(6)], [3, P(7)]], 3), ([[1, 21], [2, 2], [3, 3]], 1), ([[2, P(14)], [3, P(3)], [1, 0]], 2)], "attack", [])
    assert last["bouts"] == 1 and last["points"] == 11 and last["slam"] is None


def test_slam_finished_with_the_excuse():
    deal = r.count_deal({1}, [([[1, 21], [2, 2], [3, 3]], 1), ([[1, 1], [2, P(2)], [3, P(3)]], 1), ([[1, 0], [2, P(4)], [3, P(5)]], 2)], "attack", [])
    assert deal["slam"] == "attack" and deal["bouts"] == 3 and deal["petit"] == "attack" and deal["points"] == 9 * 3 + 6


@pytest.mark.parametrize("size,bid,deal,partner,extra,each,taker,ally", [
    (4, 2, dict(points=98, bouts=2, petit=None, slam=None), False, 0, 66, 198, 0),  # 49 pour 41 : (25+8)x2
    (4, 2, dict(points=98, bouts=2, petit="attack", slam=None), False, 20, 106, 318, 0),
    (4, 1, dict(points=100, bouts=1, petit="attack", slam=None), False, 20, -36, -108, 0),  # chute d'un point, petit au bout gagné, poignée perdue
    (3, 1, dict(points=83, bouts=2, petit=None, slam=None), False, 0, 26, 52, 0),  # le demi-point va au gagnant
    (3, 1, dict(points=81, bouts=2, petit=None, slam=None), False, 0, -26, -52, 0),
    (5, 4, dict(points=102, bouts=1, petit=None, slam=None), True, 0, 150, 300, 150),
    (5, 1, dict(points=102, bouts=1, petit=None, slam=None), False, 0, 25, 100, 0),
])
def test_scores(size, bid, deal, partner, extra, each, taker, ally):
    found = r.score(size, bid, deal, partner, extra)
    assert (found["each"], found["taker"], found["partner"]) == (each, taker, ally)
    assert taker + ally == each * (size - 1 - partner)


def test_robot_reads_what_the_tricks_showed():
    king, low = r.card_of(0, 14), r.card_of(0, 2)
    tricks = [([[1, low], [2, r.card_of(1, 3)], [3, 9], [4, 5]], 3)]
    empty, highest = tarot_bot._limits(tricks, [])
    assert empty == {2: {0, r.TRUMP}, 3: {0}, 4: {0}} and highest == {4: 9}
    dealt = tarot_bot._imagine([king, 20, 30], {1: 1, 2: 1, 3: 1}, {king: [1], 20: [1, 3], 30: [1, 2, 3]})
    assert dealt == {1: [king], 2: [30], 3: [20]}


def test_slam_bonus():
    full = dict(points=182, bouts=3, petit=None, slam="attack")
    assert r.score(4, 1, full, False, 0, True)["each"] - r.score(4, 1, full, False)["each"] == 200
    assert ["Chelem annoncé et raté", -200] in r.score(4, 1, {**full, "slam": None}, False, 0, True)["lines"]


@pytest.mark.parametrize("size", [3, 4, 5])
async def test_robots_play_whole_deals(size, monkeypatch):
    monkeypatch.setattr(tarot_bot, "WORLDS", 2)  # assez pour passer par le calcul, sans y rester des minutes
    random.seed(size)
    room, now, results = Tarot(None), 1000.0, 0
    room.size, room.host_id, room.players, room.test = size, 1, [[1, "Nox"]], True
    room.absent = {1}
    room._deal(now)
    while results < 25:
        now += 1
        room.tick(now)
        if room.phase in MOVES:
            held = sum(map(len, room.hands.values())) + sum(len(cards) for cards, _ in room.tricks) + (len(room.trick) if len(room.trick) < size else 0)
            assert held + (len(room.dog) if room.phase in ("bid", "call") or room.bid > 2 else len(room.aside)) == 78
        if room.phase == "result":
            results += 1
            assert sum(room.total.values()) == 0 and room.result[0]["lines"]
            room = Tarot.load(json.loads(json.dumps(room.dump())), None)
            room.absent = {1}
            room._deal(now)


async def start(world, names=("Nox", "Kiwi", "Ami"), size="4", rounds="1"):
    room, people, pages, clock = await table(world, "tarot", names)
    assert (await people[0].post(f"/api/rooms/{room.code}/act", action="start", data={"size": size, "rounds": rounds}))[0] == 200
    return room, dict(zip([uid for uid in room.game.people() if uid > 0], people)), clock


async def act(room, player, name, **data):
    return (await player.post(f"/api/rooms/{room.code}/act", action=name, data=data))[0]


async def test_hands_stay_secret_and_a_human_deal_reaches_the_scores(world):
    site = world[0]
    room, people, clock = await start(world)
    game = room.game
    assert len(game.players) == 4 and sum(uid < 0 for uid in game.people()) == 1
    steps = 0
    while game.phase != "result":
        steps += 1
        assert steps < 900
        uid = game.turn
        for who in people:
            seen = game.view(who, clock[0])["tarot"]
            assert seen["hand"] == r.sort_hand(game.hands[who]) and (seen["dog"] == [] or game.phase == "dog")
            assert all("hand" not in seat for seat in seen["seats"])
        ready = game.phase == "play" and not any(game.hands.values())
        if uid < 0 or ready:
            clock[0] += 3
            await site.tick()
        elif game.phase == "bid":
            assert await act(room, people[uid], "bid", bid="2" if not game.bid else "0") == 200
        elif game.phase == "dog":
            wrong = next(c for c in game.hands[uid] if r.is_trump(c) or r.rank(c) == 14)
            assert await act(room, people[uid], "discard", cards=str(wrong), slam="no") == 400
            cards = tarot_bot.choose_discard(game.hands[uid], 6)
            assert await act(room, people[uid], "discard", cards=",".join(map(str, cards)), slam="no") == 200
        else:
            other = next(p for who, p in people.items() if who != uid)
            assert await act(room, other, "play", card=str(game.hands[uid][0])) == 400
            forbidden = [c for c in game.hands[uid] if c not in game._legal()]
            if forbidden:
                assert await act(room, people[uid], "play", card=str(forbidden[0])) == 400
            assert await act(room, people[uid], "play", card=str(game._legal()[0])) == 200
    shown = game.view(next(iter(people)), clock[0])["tarot"]["result"]
    assert sum(points for _, points, *_ in shown["gains"]) == 0
    nox = next(iter(people.values()))
    assert await act(room, nox, "finish") == 200 and game.phase == "over"
    page = await (await nox.client.get("/api/scores?game=tarot")).json()
    assert len(page["board"]) == 3 and page["history"][0]["title"] == "1 donne à 4"


async def test_partner_is_secret_until_the_king_falls():
    room = Tarot(None)
    room.size, room.host_id, room.players = 5, 1, [[i, f"J{i}"] for i in range(1, 6)]
    room._deal(0)
    room._bid(2, 0)
    for _ in range(4):
        room._bid(0, 0)
    assert room.phase == "call"
    king = next(c for c in r.callable_cards(room.hands[room.taker]) if c not in room.hands[room.taker] and c not in room.dog)
    room._call(king, 0)
    ally = room.partner
    assert king in room.hands[ally] and room._mates(room.taker) == set() and room._mates(ally) == {room.taker}
    for uid in room.seats:
        assert [seat["id"] for seat in room.view(uid, 0)["tarot"]["seats"] if seat["ally"]] == ([ally] if uid == ally else [])


async def test_leaving_absent_and_slow_players_never_block(world):
    room, people, clock = await start(world, ("Nox", "Kiwi"), size="3")
    site, game = world[0], room.game
    nox, kiwi = people
    while game.turn < 0:
        clock[0] += 4
        await site.tick()
    waiting, other = (nox, kiwi) if game.turn == nox else (kiwi, nox)
    clock[0] += SLOW + 1
    await site.tick()
    assert "nudge" in offered(room, other) and "nudge" not in offered(room, waiting)
    before = game.turn, len(game.bids)
    assert await act(room, people[other], "nudge") == 200 and (game.turn, len(game.bids)) != before
    assert await act(room, people[kiwi], "leave") == 200
    assert kiwi in game.seats and game._auto(kiwi) and not game._auto(nox)
    game.absent = {nox}
    for _ in range(400):
        clock[0] += 4
        game.tick(clock[0])
        if game.phase == "result":
            break
    assert game.phase == "result"
    await game.act(nox, "Nox", "next", {}, clock[0])
    assert len(game.players) == 3 and kiwi not in game.people()


def test_trumps_sit_on_the_right_of_the_hand():
    hand = r.sort_hand(range(78))
    assert all(r.suit(c) != r.TRUMP for c in hand[:56]) and hand[56:] == [*range(1, 22), r.EXCUSE]
