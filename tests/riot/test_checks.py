from pathlib import Path

import pytest
import yaml

from game.engine import DoubleFaceSwitch, DroidOrder, Game, Phase, load_config
from riot.checks import MatchData, locate, match_overlaps, verify

ROOT = Path(__file__).parents[2]
CONFIG = load_config(ROOT / "config" / "roles.yaml")
REAL_CHECKS = yaml.safe_load((ROOT / "config" / "riot.yaml").read_text(encoding="utf-8"))["order_checks"]
ORDERS = {"Prends un kill ou un assist dans les 3 prochaines minutes.": {"type": "takedown", "minutes": 3}}
START = 1_000_000_000
TAKEDOWN = next(iter(ORDERS))


def make_game(*roles):
    game = Game(CONFIG, 1)
    for uid in range(1, 6):
        game.join(uid, f"J{uid}")
    for player, role in zip(game.players, [*roles, *["voleur"] * 5]):
        player.role_id = player.initial_role_id = role
    game.phase = Phase.DEBATE
    return game


def participant(n, **stats):
    base = dict(participantId=n, puuid=f"p{n}", teamId=100 if n <= 5 else 200, win=n <= 5, kills=5, deaths=5, assists=5, totalDamageDealtToChampions=100)
    return base | stats


def make_data(stats=(), won=True, kills=(), minutes=30, timeline=True):
    people = [participant(n) for n in range(1, 11)]
    for p in people:
        p["win"] = (p["teamId"] == 100) == won
    for n, values in dict(stats).items():
        people[n - 1].update(values)
    match = {"info": {"participants": people, "gameStartTimestamp": START, "gameEndTimestamp": START + minutes * 60_000}}
    events = [{"type": "CHAMPION_KILL", "timestamp": int(at * 1000), "victimId": victim, "killerId": killer} for at, victim, killer in kills]
    line = {"info": {"frames": [{"timestamp": 0, "events": events}, {"timestamp": minutes * 60_000, "events": []}]}}
    return MatchData(match, line if timeline else None, 100, {n: people[n - 1] for n in range(1, 6)})


def verdict(game, data):
    return verify(game, data, START, ORDERS)[1].done


def test_order_checks_match_real_orders():
    assert set(REAL_CHECKS) <= set(CONFIG.timers.droide.orders)


@pytest.mark.parametrize("role,won,expected", [
    ("imposteur", False, True), ("imposteur", True, False), ("vole", True, True), ("vole", False, False),
    ("escroc", True, None), ("voleur", True, None), ("maudit", False, None), ("serpentin", False, False), ("droide", False, False)])
def test_result_only_roles(role, won, expected):
    assert verdict(make_game(role), make_data(won=won)) is expected


@pytest.mark.parametrize("stats,expected", [
    (dict(deaths=9, totalDamageDealtToChampions=200), True), (dict(deaths=9, totalDamageDealtToChampions=50), False),
    (dict(deaths=2, totalDamageDealtToChampions=200), False)])
def test_serpentin(stats, expected):
    assert verdict(make_game("serpentin"), make_data({1: stats})) is expected


@pytest.mark.parametrize("stats,expected", [
    (dict(kills=3, assists=9, deaths=1), True), (dict(kills=4, assists=9, deaths=1), False),
    (dict(kills=0, assists=4, deaths=1), False), (dict(kills=0, assists=9, deaths=6), False)])
def test_pacifiste(stats, expected):
    assert verdict(make_game("pacifiste"), make_data({1: stats})) is expected


def test_enemy_stats_are_ignored():
    data = make_data({1: dict(deaths=9, totalDamageDealtToChampions=200), 6: dict(deaths=20, totalDamageDealtToChampions=900)})
    assert verdict(make_game("serpentin"), data) is True


@pytest.mark.parametrize("kills,expected", [
    ([], True),
    ([(100, 2, 6), (159, 1, 6)], True),
    ([(100, 2, 6), (161, 1, 6)], False),
    ([(100, 2, 6)], False),
    ([(90, 1, 6), (100, 2, 6)], None),  # Roméo était déjà mort
    ([(1790, 2, 6)], None),  # la partie se termine avant la minute
])
def test_romeo(kills, expected):
    game = make_game("romeo")
    game.player(1).target_id = 2
    assert verdict(game, make_data(kills=kills)) is expected


def test_romeo_without_timeline_or_juliette_tag_is_unknown():
    game = make_game("romeo")
    game.player(1).target_id = 2
    assert verdict(game, make_data(timeline=False)) is None
    data = make_data()
    del data.participants[2]
    assert verdict(game, data) is None


@pytest.mark.parametrize("won,expected", [(True, False), (False, True)])
def test_double_face_uses_camp_at_nexus_fall_not_at_host_click(won, expected):
    game = make_game("double_face")
    game._timeline = [(t, "double_face", {"allegiance": camp, "received": t}) for t, camp in ((0, "allie"), (1200, "imposteur"), (1801, "allie"))]
    assert verdict(game, make_data(won=won)) is expected


@pytest.mark.parametrize("order,kills,expected", [
    (TAKEDOWN, [(700, 6, 1)], True), (TAKEDOWN, [(500, 6, 1)], False), (TAKEDOWN, [(700, 6, 2)], False), ("Autre ordre", [], None)])
def test_droide_orders(order, kills, expected):
    game = make_game("droide")
    game._timeline = [(600, "droide", {"player": "J1", "order": order, "received": 600})]
    assert verdict(game, make_data(kills=kills)) is expected


def test_droide_order_at_the_very_end_does_not_fail():
    game = make_game("droide")
    game._timeline = [(1750, "droide", {"player": "J1", "order": TAKEDOWN, "received": 1750})]
    assert verdict(game, make_data()) is None


def test_late_or_lost_dms_are_not_held_against_the_player():
    game = make_game("droide")
    game.started_at = 0
    game._timeline = [(600, "droide", {"player": "J1", "order": TAKEDOWN})]
    assert verdict(game, make_data()) is None
    game.mark_received(DroidOrder(1, TAKEDOWN, TAKEDOWN), 900)
    assert verdict(game, make_data(kills=[(1000, 6, 1)])) is True
    game = make_game("double_face")
    game.started_at = 0
    game._timeline = [(0, "double_face", {"allegiance": "allie", "received": 0}), (1200, "double_face", {"allegiance": "imposteur"})]
    game.mark_received(DoubleFaceSwitch(1, "", "imposteur"), 1900)  # reçu après la fin
    assert verdict(game, make_data(won=True)) is True


def test_match_selection():
    match = make_data().match
    end = START + 30 * 60_000
    assert match_overlaps(match, START + 60_000, end + 5000)
    assert not match_overlaps(match, end + 1, end + 5000)  # partie d'avant
    assert not match_overlaps(match, START - 5000, START - 1)  # partie d'après
    match["info"]["participants"][0]["gameEndedInEarlySurrender"] = True
    assert not match_overlaps(match, START, end)


def test_locate_needs_a_majority_on_one_team():
    match = make_data().match
    team, found = locate(match, {1: "p1", 2: "p2", 3: "inconnu"})
    assert team == 100 and set(found) == {1, 2}
    assert locate(match, {1: "p1", 2: "x", 3: "y"}) is None
    assert locate(match, {1: "p1", 2: "p6"}) is None
