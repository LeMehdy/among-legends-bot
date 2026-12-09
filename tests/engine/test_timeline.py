import random
from pathlib import Path

from game.engine import Game, load_config

CONFIG = load_config(Path(__file__).parents[2] / "config" / "roles.yaml")


def test_timeline_records_due_events_once_in_chronological_order():
    game = Game(CONFIG, 1)
    for i in range(1, 6): game.join(i, f"J{i}")
    game.assign_roles(random.Random(2))
    for player in game.players: player.role_id = player.initial_role_id = "serpentin"
    game.player(1).role_id = "droide"
    game.player(2).role_id = "double_face"
    game.player(3).role_id = "voleur"
    game._puppeteer_id, game._puppet_id = 4, 5
    game.start_match(0, random.Random(3))
    game.due_events(600)
    first = game.timeline()
    game.due_events(600)
    assert game.timeline() == first
    assert first and [row[0] for row in first] == sorted(row[0] for row in first)
    game.puppet_order(4, "Ordre secret", 700)
    game.steal_role(3, 1, 701)
    timeline = game.timeline()
    assert sum(kind == "droide" for _, kind, _ in timeline) == sum(kind == "droide" for _, kind, _ in first)
    assert sum(kind == "double_face" for _, kind, _ in timeline) >= 1
    assert sum(kind == "marionnettiste" for _, kind, _ in timeline) == 1
    assert sum(kind == "vol" for _, kind, _ in timeline) == 1
