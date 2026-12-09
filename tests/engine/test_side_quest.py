import random
from dataclasses import replace
from pathlib import Path

import pytest

from game.engine import Game, GameError, load_config

BASE = load_config(Path(__file__).parents[2] / "config" / "roles.yaml")

def config(chance=0.5):
    return replace(BASE, side_quests=replace(BASE.side_quests, puppet=replace(BASE.side_quests.puppet, chance=chance)))

def game(seed, chance=0.5):
    g = Game(config(chance), 1)
    for uid in range(1, 6): g.join(uid, f"J{uid}")
    g.assign_roles(random.Random(seed))
    return g

def test_assignment_probability_distinct_and_seeded():
    assert not game(1, 0).side_quest_active
    assert game(1, 1).side_quest_active
    first = game(89, 1); second = game(89, 1)
    assert (first.puppeteer_id, first.puppet_id) == (second.puppeteer_id, second.puppet_id)
    assert first.puppeteer_id != first.puppet_id
    active = sum(game(seed).side_quest_active for seed in range(300))
    assert 0.35 <= active / 300 <= 0.65

def test_order_authorship_limit_and_non_transfer():
    g = game(9, 0); g._puppeteer_id, g._puppet_id = 1, 2; g.start_match(0, random.Random(1))
    ev = g.puppet_order(1, "  avance  ", 1)
    assert ev.recipient_id == 2 and ev.order == "avance" and "1" not in ev.text
    assert g.orders_sent(1) == 1 and g.orders_sent(2) == 0
    with pytest.raises(GameError): g.puppet_order(2, "non", 1)
    with pytest.raises(GameError): g.puppet_order(1, " ", 1)
    with pytest.raises(GameError): g.puppet_order(1, "x" * 201, 1)
    for _ in range(4): g.puppet_order(1, "ok", 1)
    with pytest.raises(GameError): g.puppet_order(1, "encore", 1)

def test_side_guess_validation_and_inactive_person():
    g = game(7, 0); g.start_match(0); g.start_debate(); g.start_vote()
    rows = lambda uid: {j: "imposteur" for j in range(1, 6) if j != uid}
    with pytest.raises(GameError): g.submit_vote(1, rows(1))
    g.submit_vote(1, rows(1), side_guess=0)
    assert g.side_guesses() == {1: 0}
    g._puppeteer_id, g._puppet_id = 2, 3
    with pytest.raises(GameError): g.submit_vote(2, rows(2), side_guess=0)
    with pytest.raises(GameError): g.submit_vote(3, rows(3), side_guess=3)
    g.submit_vote(3, rows(3), side_guess=2)
    assert g.side_question(2) is None and g.side_question(3) == "who_is_puppeteer"


def test_side_quest_score_lines_and_order_threshold():
    g = game(3, 0)
    g._puppeteer_id, g._puppet_id = 1, 2
    g.start_match(0, random.Random(1))
    for _ in range(2): g.puppet_order(1, "ok", 1)
    g.start_debate(); g.start_vote()
    for uid in range(1, 6):
        rows = {j: "imposteur" for j in range(1, 6) if j != uid}
        side = None if uid == 1 else 3 if uid == 2 else 2
        g.submit_vote(uid, rows, side_guess=side)
    for uid in range(1, 6):
        if g.player(uid).role_id not in g.config.scoring.auto_objectives: g.declare_objective(uid, False)
    g.set_match_result(True); g.show_results()
    result = {p.user_id: p for p in g.compute_results().players}
    assert "side_puppet_found" not in {x.reason_key for x in result[2].lines}
    assert "side_guess_puppet" in {x.reason_key for x in result[3].lines}
    assert "side_puppeteer_hidden" in {x.reason_key for x in result[1].lines}
    assert g.compute_results().puppeteer_id == 1 and g.compute_results().puppet_id == 2

    h = game(3, 0); h._puppeteer_id, h._puppet_id = 1, 2
    h.start_match(0, random.Random(1)); h.puppet_order(1, "ok", 1)
    assert h.orders_sent(1) == 1
    h.start_debate(); h.start_vote()
    for uid in range(1, 6):
        rows = {j: "imposteur" for j in range(1, 6) if j != uid}
        h.submit_vote(uid, rows, side_guess=None if uid == 1 else 1 if uid == 2 else 0)
    for uid in range(1, 6):
            if h.player(uid).role_id not in h.config.scoring.auto_objectives: h.declare_objective(uid, False)
    h.set_match_result(True); h.show_results()
    hidden = next(p for p in h.compute_results().players if p.user_id == 1)
    assert "side_puppeteer_hidden" not in {x.reason_key for x in hidden.lines}


def _finish(g, side_for, declare=False):
    """Vote de rôles neutre, side_guess donné par side_for(uid), puis résultats."""
    g.start_debate(); g.start_vote()
    for uid in range(1, 6):
        g.submit_vote(uid, {j: "imposteur" for j in range(1, 6) if j != uid}, side_guess=side_for(uid))
    for uid in range(1, 6):
        if g.player(uid).role_id not in g.config.scoring.auto_objectives:
            g.declare_objective(uid, declare)
    g.set_match_result(True); g.show_results()
    return {p.user_id: {l.reason_key: l.points for l in p.lines} for p in g.compute_results().players}


def test_puppet_finds_puppeteer_gets_points_and_puppeteer_loses_bonus():
    g = game(3, 0); g._puppeteer_id, g._puppet_id = 1, 2
    g.start_match(0, random.Random(1))
    for _ in range(3): g.puppet_order(1, "ok", 1)
    lines = _finish(g, lambda uid: None if uid == 1 else 1 if uid == 2 else 2)
    sq = BASE.scoring.side_quest
    assert lines[2]["side_puppet_found"] == sq.puppet_finds_puppeteer
    assert "side_puppeteer_hidden" not in lines[1]
    assert all(lines[uid]["side_guess_puppet"] == sq.guess_puppet for uid in (3, 4, 5))


def test_nobody_answer_is_right_only_when_quest_inactive():
    inactive = game(3, 0)
    inactive.start_match(0, random.Random(1))
    lines = _finish(inactive, lambda uid: 0)
    assert all("side_guess_puppet" in lines[uid] for uid in range(1, 6))

    active = game(3, 0); active._puppeteer_id, active._puppet_id = 1, 2
    active.start_match(0, random.Random(1))
    lines = _finish(active, lambda uid: None if uid == 1 else 3 if uid == 2 else 0)
    assert all("side_guess_puppet" not in lines[uid] for uid in (3, 4, 5))


def test_steal_does_not_transfer_the_quest():
    g = game(3, 0); g._puppeteer_id, g._puppet_id = 1, 2
    for p in g.players:
        p.role_id, p.target_id = "serpentin", None
    g.player(3).role_id = "voleur"
    g.start_match(0, random.Random(1))
    g.steal_role(3, 1, 60)
    assert g.side_quest_role(1) == "puppeteer" and g.side_quest_role(3) is None
    assert g.puppet_order(1, "toujours moi", 61).recipient_id == 2
    with pytest.raises(GameError):
        g.puppet_order(3, "je vole aussi la quête ?", 62)


def test_marionnettiste_is_no_longer_a_role():
    assert "marionnettiste" not in BASE.roles
