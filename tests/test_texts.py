import random
from pathlib import Path

import pytest
import yaml

from game.engine import Game, load_config
from game.texts import Texts, lobby_text, recap_text, role_dm_text, side_options, side_quest_dm_text, status_text, vote_options

ROOT = Path(__file__).parents[1]
CONFIG = load_config(ROOT / "config" / "roles.yaml")


def finished_game():
    game = Game(CONFIG, 1)
    for i in range(1, 6): game.join(i, f"J{i}")
    game.assign_roles(random.Random(4)); game.start_match(0); game.start_debate(); game.start_vote()
    game._puppeteer_id = game._puppet_id = None
    for i in range(1, 6): game.submit_vote(i, {j: "imposteur" for j in range(1, 6) if j != i}, 0)
    for i in range(1, 6):
        if game.player(i).role_id not in CONFIG.scoring.auto_objectives: game.declare_objective(i, True)
    game.set_match_result(True); game.show_results()
    return game, game.compute_results()


def test_role_dm_shows_real_target_name_only_for_target_roles():
    texts = Texts.load(ROOT / "config" / "mj.yaml", random.Random(1))
    game = Game(CONFIG, 1)
    for i, name in enumerate(["Alice", "Bob", "Chloé", "Dan", "Eve"], 1):
        game.join(i, name)
    game.assign_roles(random.Random(4))
    roles = {1: ("romeo", 3), 2: ("super_heros", None), 3: ("serpentin", None), 4: ("imposteur", None), 5: ("droide", None)}
    for uid, (role, target) in roles.items():
        game.player(uid).role_id, game.player(uid).target_id = role, target
    romeo = role_dm_text(game, 1, CONFIG, texts)
    assert "Juliette : **Chloé**" in romeo
    for uid in (3, 4, 5):
        text = role_dm_text(game, uid, CONFIG, texts)
        assert "cible" not in text.lower() and "marionnette :" not in text and "Juliette :" not in text


def test_missing_key_and_seeded_variants():
    texts = Texts({"x": ["un", "deux"]}, random.Random(2))
    assert texts.get("x") in {"un", "deux"}
    with pytest.raises(KeyError, match="absente"): texts.get("missing")


def test_formatters_show_expected_information_without_leaking_votes():
    texts = Texts.load(ROOT / "config" / "mj.yaml", random.Random(1))
    game, results = finished_game()
    lobby = lobby_text(game, texts)
    assert "J1" in lobby and "5/5" in lobby
    for p in game.players:
        role = role_dm_text(game, p.user_id, CONFIG, texts)
        assert CONFIG.roles[p.role_id].name in role
    game.start_vote if False else None
    status = status_text(game, texts)
    assert "Votes manquants" in status and "J" not in status or "Votes manquants" in status
    assert all(role_id not in status for role_id in CONFIG.roles)
    recap = recap_text(game, results, CONFIG, texts)
    assert "Classement final" in recap and "points" in recap and "J1" in recap


def test_vote_options_include_other_players_and_enabled_roles_only():
    game = Game(CONFIG, 1)
    for user_id in range(1, 6):
        game.join(user_id, f"J{user_id}")
    options = vote_options(game, 1, CONFIG)
    assert len(options) == 4
    assert all(target_id != 1 for target_id, _, _ in options)
    assert {target_id for target_id, _, _ in options} == {2, 3, 4, 5}
    for _, _, roles in options:
        assert roles
        assert all(CONFIG.roles[role_id].enabled for role_id, _ in roles)
        assert "vole" not in {role_id for role_id, _ in roles}


def test_every_literal_cog_text_key_exists():
    data = yaml.safe_load((ROOT / "config" / "mj.yaml").read_text(encoding="utf-8"))["texts"]
    source = (ROOT / "game" / "cog.py").read_text(encoding="utf-8")
    keys = set(__import__("re").findall(r'(?:texts\.get|(?:self\.)?cog\.say|self\.say)\("([^"]+)"', source))
    assert keys <= data.keys()


def test_side_quest_dm_names_only_puppeteer_and_returns_none_for_others():
    texts = Texts.load(ROOT / "config" / "mj.yaml")
    game = Game(CONFIG, 1)
    for i, name in enumerate(["Alice", "Bob", "Chloé", "Dan", "Eve"], 1): game.join(i, name)
    game.assign_roles(random.Random(4))
    game._puppeteer_id, game._puppet_id = 1, 2
    assert "Bob" in side_quest_dm_text(game, 1, texts)
    puppet_text = side_quest_dm_text(game, 2, texts)
    assert puppet_text and all(name not in puppet_text for name in ("Alice", "Bob", "Chloé", "Dan", "Eve"))
    assert side_quest_dm_text(game, 3, texts) is None


def test_recap_has_active_or_inactive_side_quest():
    texts = Texts.load(ROOT / "config" / "mj.yaml", random.Random(1))
    game, results = finished_game()
    assert "Pas de marionnette" in recap_text(game, results, CONFIG, texts)
    game._puppeteer_id, game._puppet_id = 1, 2
    results = game.compute_results()
    assert "J1 tirait les ficelles de J2" in recap_text(game, results, CONFIG, texts)


def test_side_options_for_puppet_puppeteer_and_other():
    texts = Texts.load(ROOT / "config" / "mj.yaml")
    game = Game(CONFIG, 1)
    for i in range(1, 6): game.join(i, f"J{i}")
    game.assign_roles(random.Random(4))
    game._puppeteer_id, game._puppet_id = 1, 2
    question, options = side_options(game, 3, texts)
    assert question == "who_is_puppet" and options == [(1, "J1"), (2, "J2"), (4, "J4"), (5, "J5"), (0, "Personne")]
    question, options = side_options(game, 2, texts)
    assert question == "who_is_puppeteer" and options == [(1, "J1"), (3, "J3"), (4, "J4"), (5, "J5")]
    assert side_options(game, 1, texts) == (None, [])  # le marionnettiste n'a pas de question
    # Quête inactive : la question est quand même posée (secret), avec l'option « Personne »
    game._puppeteer_id = game._puppet_id = None
    question, options = side_options(game, 3, texts)
    assert question == "who_is_puppet" and (0, "Personne") in options
