import random
from pathlib import Path

import pytest

from game.engine import ConfigError, Game, GameError, Phase, load_config, parse_config


CONFIG_PATH = Path(__file__).parents[2] / "config" / "roles.yaml"


@pytest.fixture
def config():
    return load_config(CONFIG_PATH)


def config_data():
    return {
        "game": {"player_count": 2, "mandatory_roles": ["alpha"], "unique_roles": True},
        "timers": {"double_face": {"switch_min_minutes": 4, "switch_max_minutes": 10, "start": "allie", "messages": {"allie": ["a"]*4, "imposteur": ["b"]*4}}, "droide": {"first_order_min_minute": 2, "first_order_max_minute": 5, "every_min_minutes": 2, "every_max_minutes": 6, "orders": ["o"] * 12}, "marionnettiste": {"max_orders": 5, "max_length": 200, "suggestions": ["o"] * 10}, "voleur": {"window_start_minute": 8, "window_end_minute": 15, "victim_role_name": "Volé", "victim_objective": "Gagner", "accuse_end_minute": 30, "wrong_accusation_points": -1, "curse_broken_points": -2, "curse_offer_count": 1, "cursed_role_name": "Maudit", "cursed_objective": "Gagner", "curses": ["mal"], "messages": {"window_open": "a", "window_close": "b", "victim": "c", "accuse_right": "d", "accuse_wrong": "e", "cursed": "f {curse}"}}},
        "roles": {
            "alpha": {"name": "A", "objective": "A", "target": "none", "enabled": True, "mj_intro": "A"},
            "beta": {"name": "B", "objective": "B", "target": "other_player", "enabled": True, "mj_intro": "B"},
        },
        "side_quests": {"puppet": {"chance": 0, "max_orders": 5, "max_length": 200, "suggestions": ["o"]}},
        "scoring": {
            "side_quest": {"guess_puppet": 1, "puppet_finds_puppeteer": 2, "puppeteer_hidden": 2, "puppeteer_min_orders": 2},
            "objective_points": {"default": 3}, "correct_guess": {"default": 1}, "found_penalty": -1,
            "undetected_bonus": {"roles": ["alpha"], "points": 2}, "loss_penalty": {}, "auto_objectives": {},
            "escroc_votes": {"min_votes": 2, "base": 3, "per_extra": 1},
            "messages": {"objective_success": "ok", "objective_failed": "non", "correct_guess": "juste", "found_penalty": "trouvé", "escroc_votes": "votes", "undetected_bonus": "caché", "loss_penalty": "perdu", "side_guess_puppet": "x", "side_puppet_found": "y", "side_puppeteer_hidden": "z", "wrong_accusation": "wa", "curse_kept": "ck", "curse_broken": "cb"},
        },
    }


def test_real_yaml_loads_nine_roles(config):
    assert len(config.roles) == 9
    assert config.rules.player_count == 5
    assert config.rules.mandatory_roles == ["imposteur"]


@pytest.mark.parametrize("mutate", [
    lambda d: d.pop("game"),
    lambda d: d["game"].pop("player_count"),
    lambda d: d["game"].update(player_count=True),
    lambda d: d["game"].update(player_count=1),
    lambda d: d["game"].update(mandatory_roles="alpha"),
    lambda d: d["game"].update(unique_roles=1),
    lambda d: d["roles"]["alpha"].pop("name"),
    lambda d: d["roles"]["alpha"].update(objective=4),
    lambda d: d["roles"]["alpha"].update(target="self"),
    lambda d: d["roles"]["alpha"].update(enabled="yes"),
    lambda d: d["roles"].pop("alpha"),
    lambda d: d["roles"]["alpha"].update(enabled=False),
    lambda d: d["game"].update(player_count=3),
])
def test_config_validation_errors(mutate):
    data = config_data()
    mutate(data)
    with pytest.raises(ConfigError, match="."):
        parse_config(data)


def test_scoring_defaults_and_validation():
    data = config_data()
    scoring = data["scoring"]
    assert parse_config(data).scoring.objective_points["default"] == 3
    invalid = [
        lambda s: s["objective_points"].pop("default"),
        lambda s: s["objective_points"].update(default=0),
        lambda s: s["objective_points"].update(unknown=4),
        lambda s: s["correct_guess"].update(default=-1),
        lambda s: s.update(found_penalty=1),
        lambda s: s["escroc_votes"].update(min_votes=0),
        lambda s: s["escroc_votes"].update(base=0),
        lambda s: s["escroc_votes"].update(per_extra=-1),
    ]
    for mutate in invalid:
        import copy
        broken = copy.deepcopy(data)
        mutate(broken["scoring"])
        with pytest.raises(ConfigError, match="scoring"):
            parse_config(broken)


def make_game(config):
    game = Game(config, host_id=1)
    for user_id in range(1, config.rules.player_count + 1):
        game.join(user_id, f"Joueur {user_id}")
    return game


def test_lobby_join_leave_host_and_cancel(config):
    game = Game(config, 1)
    for uid in range(1, 6):
        game.join(uid, str(uid))
    assert [p.user_id for p in game.players] == [1, 2, 3, 4, 5]
    with pytest.raises(GameError):
        game.join(1, "doublon")
    with pytest.raises(GameError):
        game.join(6, "plein")
    game.leave(1)
    assert game.host_id == 2
    game.leave(2)
    assert game.host_id == 3
    game2 = Game(config, 1)
    game2.join(1, "seul")
    game2.leave(1)
    assert game2.phase is Phase.CANCELLED
    with pytest.raises(GameError):
        game2.leave(1)


def test_assignment_invariants_over_many_seeds(config):
    for seed in range(200):
        game = make_game(config)
        game.assign_roles(random.Random(seed))
        assert game.phase is Phase.ROLES_ASSIGNED
        assert len(game.players) == 5
        assert all(player.role_id for player in game.players)
        assert "imposteur" in [player.role_id for player in game.players]
        assert len({player.role_id for player in game.players}) == 5
        for player in game.players:
            if config.roles[player.role_id].target == "other_player":
                assert player.target_id in {p.user_id for p in game.players if p.user_id != player.user_id}
            else:
                assert player.target_id is None


def test_assignment_same_seed_and_not_full(config):
    first, second = make_game(config), make_game(config)
    first.assign_roles(random.Random(345))
    second.assign_roles(random.Random(345))
    assert [(p.role_id, p.target_id) for p in first.players] == [(p.role_id, p.target_id) for p in second.players]
    partial = Game(config, 1)
    partial.join(1, "seul")
    with pytest.raises(GameError):
        partial.assign_roles(random.Random(1))


def test_player_and_role_lookup(config):
    game = make_game(config)
    with pytest.raises(GameError):
        game.player(999)
    with pytest.raises(GameError):
        game.role_of(1)
    game.assign_roles(random.Random(1))
    assert game.role_of(1).id == game.player(1).role_id


def test_transitions_and_invalid_transitions(config):
    game = make_game(config)
    with pytest.raises(GameError):
        game.start_match(0)
    game.assign_roles(random.Random(2))
    game.start_match(0)
    with pytest.raises(GameError):
        game.start_match(0)
    game.start_debate()
    with pytest.raises(GameError):
        game.show_results()
    game.start_vote()
    game._puppeteer_id = game._puppet_id = None  # le tirage dépend de la liste des rôles
    for voter in range(1, 6):
        game.submit_vote(voter, {target: "serpentin" for target in range(1, 6) if target != voter}, side_guess=0)
    for player in game.players:
        game.declare_objective(player.user_id, True)
    game.set_match_result(True)
    game.show_results()
    assert game.phase is Phase.RESULTS
    with pytest.raises(GameError):
        game.cancel()


@pytest.mark.parametrize("phase", list(Phase)[:-2])
def test_cancel_available_before_terminal_phases(config, phase):
    game = Game(config, 1)
    game.phase = phase
    game.cancel()
    assert game.phase is Phase.CANCELLED
    with pytest.raises(GameError):
        game.cancel()

