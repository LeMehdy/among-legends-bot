import random
from pathlib import Path

import pytest

from game.engine import Game, GameError, Phase, load_config, parse_config


CONFIG = load_config(Path(__file__).parents[2] / "config" / "roles.yaml")


def game_with(**roles):
    game = Game(CONFIG, 1)
    for uid in range(1, 6):
        game.join(uid, f"J{uid}")
    game.assign_roles(random.Random(2))
    for p in game.players:
        p.role_id, p.target_id = "serpentin", None
    for uid, role in roles.items():
        p = game.player(int(uid))
        p.role_id = role
        if role in ("romeo", "marionnettiste"):
            p.target_id = 2 if int(uid) != 2 else 3
    game.start_match(100.0, random.Random(44))
    return game


def test_double_face_catchup_and_allegiance():
    g = game_with(**{"1": "double_face"})
    assert g.due_events(100) [0].allegiance == "allie"
    events = g.due_events(100 + 21 * 60)
    assert [e.allegiance for e in events] == ["imposteur", "allie", "imposteur"]
    assert g.current_allegiance(1, 100 + 21 * 60) == "imposteur"
    assert g.due_events(100 + 21 * 60) == []


def test_droid_schedule_unique_and_deterministic():
    a, b = game_with(**{"1": "droide"}), game_with(**{"1": "droide"})
    times = (3, 8, 13, 18)
    x = [a.due_events(100 + m * 60)[-1].order for m in times]
    y = [b.due_events(100 + m * 60)[-1].order for m in times]
    assert x == y and len(set(x)) == len(x)


def test_thief_window_and_swap_double_face_redirect():
    g = game_with(**{"1": "voleur", "2": "double_face"})
    with pytest.raises(GameError):
        g.steal_role(1, 2, 100 + 7 * 60)
    e = g.due_events(100 + 8 * 60)
    assert e[-1].open is True
    stolen = g.steal_role(1, 2, 100 + 8 * 60)
    assert stolen.recipient_id == 2 and g.player(1).role_id == "double_face"
    assert g.player(2).role_id == "vole" and g.role_of(2).name == "Vol" + chr(233)
    assert g.due_events(100 + 14 * 60)[-1].recipient_id == 1
    with pytest.raises(GameError):
        g.steal_role(1, 3, 100 + 9 * 60)


def test_romeo_target_repaired_and_self_steal_refused():
    g = game_with(**{"1": "voleur", "2": "romeo"})
    g.player(2).target_id = 1
    with pytest.raises(GameError):
        g.steal_role(1, 1, 100 + 8 * 60)
    g.steal_role(1, 2, 100 + 8 * 60)
    assert g.player(1).role_id == "romeo" and g.player(1).target_id == 2


def test_puppet_cooldown_limit_and_blind_recipient():
    g = game_with(**{"1": "marionnettiste"})
    g.player(1).target_id = 2
    event = g.puppet_order(1, 0, 100)
    assert event.recipient_id == 2 and "J1" not in event.text
    assert g.orders_sent(1) == 1
    with pytest.raises(GameError):
        g.puppet_order(1, 1, 101)
    for n in range(1, 5):
        g.puppet_order(1, n, 100 + n * 121)
    with pytest.raises(GameError):
        g.puppet_order(1, 0, 1000)
    with pytest.raises(GameError):
        g.puppet_order(2, 0, 1000)
    with pytest.raises(GameError):
        g.puppet_order(1, 99, 2000)


def test_thief_window_closes_if_unused():
    g = game_with(**{"1": "voleur"})
    events = [e for e in g.due_events(100 + 16 * 60) if hasattr(e, "open")]
    assert [e.open for e in events] == [True, False]
    with pytest.raises(GameError):
        g.steal_role(1, 2, 100 + 15 * 60)


def test_no_close_message_after_steal():
    g = game_with(**{"1": "voleur"})
    g.due_events(100 + 8 * 60)
    g.steal_role(1, 2, 100 + 9 * 60)
    assert not [e for e in g.due_events(100 + 16 * 60) if hasattr(e, "open")]


def test_puppet_counter_follows_stolen_role():
    g = game_with(**{"1": "voleur", "3": "marionnettiste"})
    g.puppet_order(3, 0, 100)
    g.steal_role(1, 3, 100 + 8 * 60)
    assert g.orders_sent(1) == 1
    assert g.puppet_order(1, 1, 100 + 9 * 60).recipient_id == 2


def test_phase_gates():
    g = Game(CONFIG, 1)
    assert g.due_events(100) == []
    for i in range(1, 6):
        g.join(i, str(i))
    g.assign_roles(random.Random(1))
    g.start_match(0)
    g.start_debate()
    assert g.due_events(10000) == []
    with pytest.raises(GameError):
        g.puppet_order(1, 0, 10000)


@pytest.mark.parametrize("path,value", [
    ("double_face", 0), ("droide", 0), ("marionnettiste", 0), ("voleur", 0),
])
def test_timer_numeric_validation(path, value):
    import copy
    data = {"game": {"player_count": 2, "mandatory_roles": ["alpha"], "unique_roles": True},
            "roles": {"alpha": {"name": "a", "objective": "a", "target": "none", "enabled": True, "mj_intro": "a"},
                      "beta": {"name": "b", "objective": "b", "target": "none", "enabled": True, "mj_intro": "b"}},
            "timers": {"double_face": {"switch_every_minutes": 1, "start": "allie", "messages": {"allie": "a", "imposteur": "b"}},
                       "droide": {"first_order_minute": 1, "every_minutes": 1, "orders": ["x"] * 12},
                       "marionnettiste": {"max_orders": 1, "cooldown_minutes": 1, "orders": ["x"] * 10},
                       "voleur": {"window_start_minute": 1, "window_end_minute": 2, "victim_role_name": "v", "victim_objective": "o", "messages": {"window_open": "a", "window_close": "b", "victim": "c"}}}}
    d = copy.deepcopy(data)
    key = {"double_face": "switch_every_minutes", "droide": "every_minutes", "marionnettiste": "max_orders", "voleur": "window_start_minute"}[path]
    d["timers"][path][key] = value
    with pytest.raises(Exception):
        parse_config(d)

