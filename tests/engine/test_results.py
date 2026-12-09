import random
from pathlib import Path
import pytest
from dataclasses import replace
from game.engine import Game, GameError, Phase, load_config, parse_config, ConfigError

_BASE_CONFIG = load_config(Path(__file__).parents[2] / "config" / "roles.yaml")
CONFIG = replace(_BASE_CONFIG, side_quests=replace(_BASE_CONFIG.side_quests, puppet=replace(_BASE_CONFIG.side_quests.puppet, chance=0)))

def make_game(**roles):
    g = Game(CONFIG, 1)
    for i in range(1, 6): g.join(i, f"J{i}")
    g.assign_roles(random.Random(4))
    for p in g.players: p.role_id, p.initial_role_id, p.target_id = "serpentin", "serpentin", None
    for k, role in roles.items(): g.player(int(k)).role_id = role; g.player(int(k)).initial_role_id = role
    g.start_match(0); g.start_debate()
    return g

def guesses(role="serpentin"):
    return {i: role for i in range(2, 6)}

def ready(g, votes=None):
    g.start_vote()
    for i in range(1, 6): g.submit_vote(i, votes.get(i, {j: "serpentin" for j in range(1,6) if j != i}) if votes else {j: "serpentin" for j in range(1,6) if j != i}, side_guess=0)
    for i in range(1, 6):
        if g.player(i).role_id not in g.config.scoring.auto_objectives: g.declare_objective(i, True)
    g.set_match_result(True)
    g.show_results()

def test_vote_validation_replacement_and_phase():
    g = make_game(); g.start_vote()
    with pytest.raises(GameError): g.submit_vote(1, {1:"serpentin",2:"serpentin",3:"serpentin",4:"serpentin"})
    with pytest.raises(GameError): g.submit_vote(1, {2:"bogus",3:"serpentin",4:"serpentin",5:"serpentin"})
    with pytest.raises(GameError): g.submit_vote(1, {2:"vole",3:"serpentin",4:"serpentin",5:"serpentin"})
    g.submit_vote(1,{2:"serpentin",3:"serpentin",4:"serpentin",5:"serpentin"},side_guess=0)
    g.submit_vote(1,{2:"imposteur",3:"serpentin",4:"serpentin",5:"serpentin"},side_guess=0)
    assert g.missing_voters()==[2,3,4,5] and not g.all_voted()
    h=make_game()
    with pytest.raises(GameError): h.submit_vote(1,{})

def test_results_require_inputs_and_escroc_auto():
    g=make_game(**{"1":"escroc"}); g.start_vote()
    with pytest.raises(GameError): g.declare_objective(1,True)
    with pytest.raises(GameError): g.show_results()
    for i in range(1,6): g.submit_vote(i,{j:"serpentin" for j in range(1,6) if j!=i},side_guess=0)
    for i in range(2,6): g.declare_objective(i,True)
    with pytest.raises(GameError): g.show_results()
    g.set_match_result(True); g.show_results()
    assert not g.compute_results().players[0].objective_done

def test_scoring_majority_steal_and_loss():
    g=make_game(**{"1":"voleur","2":"super_heros","3":"imposteur","4":"escroc"})
    g.player(1).initial_role_id="voleur"; g.player(1).role_id="double_face"
    g.player(2).initial_role_id="super_heros"
    g.player(3).initial_role_id="imposteur"
    g.player(4).initial_role_id="escroc"
    g.start_vote()
    # 3 of 4 correctly identify player 1 through either initial or final role.
    for voter in range(1,6):
        g.submit_vote(voter,{target: ("voleur" if voter in (2,3,4) and target==1 else "serpentin") for target in range(1,6) if target!=voter},side_guess=0)
    for i in (1,2,5): g.declare_objective(i, i != 2)
    g.set_match_result(False); g.show_results()
    result={p.user_id:p for p in g.compute_results().players}
    assert result[1].found_by==3 and result[1].unmasked
    # J2 : objectif raté 0, défaite -1, devine J1 (voleur) et J5 (serpentin) +2, question bonus « personne » +1.
    assert result[2].total==2
    assert result[1].initial_role_id=="voleur" and result[1].final_role_id=="double_face"
    assert [r.total for r in g.compute_results().ranking] == sorted([r.total for r in result.values()],reverse=True)

def test_scoring_validation_unknown_role():
    import yaml
    raw=yaml.safe_load((Path(__file__).parents[2]/"config"/"roles.yaml").read_text(encoding="utf-8"))
    raw["scoring"]["undetected_bonus"]["roles"].append("introuvable")
    with pytest.raises(ConfigError): parse_config(raw)


def score_game(roles, votes, objectives=None, won=True):
    """Build and score a deterministic five-player game from explicit inputs."""
    g = make_game(**{str(i): role for i, role in enumerate(roles, 1)})
    g.start_vote()
    for voter in range(1, 6):
        g.submit_vote(voter, votes[voter], side_guess=0)
    objectives = objectives or {}
    for i in range(1, 6):
        if g.player(i).role_id not in CONFIG.scoring.auto_objectives:
            g.declare_objective(i, objectives.get(i, False))
    g.set_match_result(won)
    g.show_results()
    return {p.user_id: p for p in g.compute_results().players}, g.compute_results()


def vote_rows(default="droide"):
    return {i: {j: default for j in range(1, 6) if j != i} for i in range(1, 6)}


def only_target_guesses(target, correct_voters, correct_role, default="droide"):
    votes = vote_rows(default)
    for voter in correct_voters:
        votes[voter][target] = correct_role
    return votes


def test_objective_success_and_failure_lines_exact_points():
    cfg = CONFIG.scoring
    votes = vote_rows()
    results, _ = score_game(["imposteur", "droide", "serpentin", "double_face", "super_heros"], votes, {1: True, 2: True, 3: False, 4: False, 5: False})
    assert not any(line.reason_key == "objective_success" for line in results[1].lines)
    assert next(line.points for line in results[2].lines if line.reason_key == "objective_success") == cfg.objective_points["droide"]


@pytest.mark.parametrize("count", [0, 1, 2, 4])
def test_correct_guesses_exact_points(count):
    cfg = CONFIG.scoring
    votes = only_target_guesses(1, range(2, 2 + count), "imposteur")
    results, _ = score_game(["imposteur", "droide", "serpentin", "double_face", "super_heros"], votes)
    assert results[1].found_by == count
    # Le vote par défaut « droide » trouve aussi J2 (droide) pour les votants 3 à 5.
    for voter in range(2, 6):
        found = voter < 2 + count
        droid = voter != 2
        line = next((line for line in results[voter].lines if line.reason_key == "correct_guess"), None)
        assert results[voter].correct_guesses == found + droid
        assert (line.points if line else 0) == found * cfg.correct_guess["imposteur"] + droid * cfg.correct_guess["default"]


@pytest.mark.parametrize("count,unmasked", [(0, False), (2, False), (3, True), (4, True)])
def test_unmasked_majority_boundary_and_exact_penalty(count, unmasked):
    cfg = CONFIG.scoring
    votes = only_target_guesses(1, range(2, 2 + count), "imposteur")
    results, _ = score_game(["imposteur", "droide", "serpentin", "double_face", "super_heros"], votes)
    player = results[1]
    penalty = next((line.points for line in player.lines if line.reason_key == "found_penalty"), 0)
    assert player.unmasked is unmasked
    assert penalty == count * cfg.found_penalty


@pytest.mark.parametrize("count,bonus,penalty", [(0, True, False), (2, True, False), (3, False, True), (4, False, True)])
def test_impostor_detection_controls_bonus_and_malus(count, bonus, penalty):
    cfg = CONFIG.scoring
    votes = only_target_guesses(1, range(2, 2 + count), "imposteur")
    results, _ = score_game(["imposteur", "droide", "serpentin", "double_face", "super_heros"], votes)
    lines = {line.reason_key: line.points for line in results[1].lines}
    assert lines.get("undetected_bonus", 0) == (cfg.undetected_bonus if bonus else 0)
    assert lines.get("found_penalty", 0) == count * cfg.found_penalty


@pytest.mark.parametrize("count", [0, 1, 2, 3, 4])
def test_escroc_auto_objective(count):
    votes = only_target_guesses(1, range(2, 2 + count), "imposteur")
    results, _ = score_game(["escroc", "droide", "serpentin", "double_face", "super_heros"], votes)
    player = results[1]
    success = count >= CONFIG.scoring.escroc_votes["min_votes"]
    assert player.objective_done is success
    line = next(line for line in player.lines if line.reason_key == ("escroc_votes" if success else "objective_failed"))
    assert line.points == (3 + max(0, count - 2) if success else 0)
    assert not any(line.reason_key == "undetected_bonus" for line in player.lines)


def test_superhero_loss_penalty_only_on_loss():
    cfg = CONFIG.scoring
    roles = ["imposteur", "super_heros", "serpentin", "droide", "double_face"]
    for won, expected in [(False, cfg.loss_penalties["super_heros"]), (True, 0)]:
        results, _ = score_game(roles, vote_rows(), won=won)
        assert next((line.points for line in results[2].lines if line.reason_key == "loss_penalty"), 0) == expected
        assert not any(line.reason_key == "loss_penalty" for line in results[3].lines)


def test_steal_guess_aliases_victim_initial_role_and_final_role_scoring():
    cfg = CONFIG.scoring
    roles = ["voleur", "imposteur", "droide", "serpentin", "super_heros"]
    g = make_game(**{str(i): role for i, role in enumerate(roles, 1)})
    # Player 1 stole imposteur from player 2; scoring follows final roles.
    g.player(1).initial_role_id, g.player(1).role_id = "voleur", "imposteur"
    g.player(2).initial_role_id, g.player(2).role_id = "imposteur", "vole"
    votes = vote_rows()
    votes[2][1] = "voleur"  # thief is identifiable by either role
    votes[3][1] = "imposteur"
    votes[4][2] = "imposteur"  # victim is identifiable by initial role
    votes[5][2] = "imposteur"
    g.start_vote()
    for i in range(1, 6): g.submit_vote(i, votes[i], side_guess=0)
    for i in (2, 3, 4, 5):
        if g.player(i).role_id not in g.config.scoring.auto_objectives: g.declare_objective(i, False)
    g.set_match_result(True); g.show_results()
    result = {p.user_id: p for p in g.compute_results().players}
    assert result[1].found_by == 2 and result[2].found_by == 2
    # Player 1's final imposteur role is undetected, so it receives the role bonus.
    assert next(line.points for line in result[1].lines if line.reason_key == "undetected_bonus") == cfg.undetected_bonus
    assert next(line.points for line in result[2].lines if line.reason_key == "found_penalty") == -2


def test_full_five_player_score_totals_and_name_tiebreak():
    # Calcul manuel, ligne par ligne (points lus dans la configuration):
    # Totaux recalculés ligne par ligne avec les objectifs automatiques et le nouveau barème.
    roles = ["imposteur", "escroc", "super_heros", "droide", "serpentin"]
    votes = vote_rows("double_face")
    # guesses map target -> role; four votes per target are set to yield counts [1,3,3,1,2].
    # Correct votes are selected explicitly, with remaining guesses set to double_face.
    desired = {1: (1, "imposteur"), 2: (3, "escroc"), 3: (3, "super_heros"), 4: (1, "droide"), 5: (2, "serpentin")}
    for target, (count, role) in desired.items():
        eligible = [v for v in range(1, 6) if v != target]
        # Prefer actual voters and update only enough entries to get the specified count.
        for voter in eligible[:count]: votes[voter][target] = role
    results, result = score_game(roles, votes, {1: True, 3: True, 4: False, 5: True}, won=False)
    # Défaite. Devinettes propres : J1 trouve J2..J5 (+4), J2 trouve J1 imposteur (+2), J3 et J5 (+2),
    # J3 trouve J2 (+1), J4 trouve J2 et J3 (+2), J5 rien. Trouvés par : 1,3,3,1,2. Question bonus +1 chacun.
    # J1 imposteur : 3 + 4 - 1 + 2 (caché) + 1 = 9 ; J2 escroc (0 vote imposteur) : 0 + 4 - 3 + 1 = 2
    # J3 super-héros : 5 + 1 - 3 - 1 + 1 = 3 ; J4 droïde raté : 0 + 2 - 1 + 1 = 2 ; J5 serpentin : 4 + 0 - 2 + 1 = 3
    expected = {1: 9, 2: 2, 3: 3, 4: 2, 5: 3}
    assert {uid: player.total for uid, player in results.items()} == expected
    assert [(p.total, p.name) for p in result.ranking] == sorted([(v, f"J{k}") for k,v in expected.items()], key=lambda row: (-row[0], row[1]))


def test_each_score_line_has_configured_nonempty_message():
    results, _ = score_game(["imposteur", "droide", "serpentin", "double_face", "super_heros"], vote_rows(), {1: True, 2: True, 3: True, 4: True, 5: True})
    for player in results.values():
        for line in player.lines:
            assert line.text
            assert line.text == CONFIG.scoring.messages[line.reason_key]



def test_maudit_curse_kept_and_broken_scores():
    for done, expected_key, expected_points in ((True, "curse_kept", 0), (False, "curse_broken", -2)):
        g = Game(CONFIG, 1)
        for uid in range(1, 6): g.join(uid, f"J{uid}")
        g.assign_roles(random.Random(4))
        for player in g.players: player.role_id = player.initial_role_id = "serpentin"
        g.player(1).role_id = g.player(1).initial_role_id = "voleur"
        g.player(2).role_id = g.player(2).initial_role_id = "droide"
        g.start_match(0); g.steal_role(1, 2, 60)
        accusation = g.accuse(2, 1, 100)
        g.choose_curse(2, accusation.curses[0], 110)
        g.start_debate(); g.start_vote()
        for voter in range(1, 6): g.submit_vote(voter, {target: "serpentin" for target in range(1, 6) if target != voter}, side_guess=0)
        for player in g.players:
            if player.role_id not in g.config.scoring.auto_objectives: g.declare_objective(player.user_id, done if player.user_id == 1 else True)
        g.set_match_result(True); g.show_results()
        scored = {p.user_id:p for p in g.compute_results().players}[1]
        reasons = {line.reason_key:line.points for line in scored.lines}
        assert reasons[expected_key] == expected_points
        assert "objective_success" not in reasons and "objective_failed" not in reasons


def test_wrong_accusation_scores_penalty_in_addition_to_objective():
    g = Game(CONFIG, 1)
    for uid in range(1, 6): g.join(uid, f"J{uid}")
    g.assign_roles(random.Random(4))
    for player in g.players: player.role_id = player.initial_role_id = "serpentin"
    g.player(1).role_id = g.player(1).initial_role_id = "voleur"
    g.start_match(0); g.steal_role(1, 2, 60); g.accuse(2, 3, 100)
    g.start_debate(); g.start_vote()
    for voter in range(1, 6): g.submit_vote(voter, {target: "serpentin" for target in range(1, 6) if target != voter}, side_guess=0)
    for player in g.players:
        if player.role_id not in g.config.scoring.auto_objectives: g.declare_objective(player.user_id, True)
    g.set_match_result(True); g.show_results()
    lines = {line.reason_key:line.points for line in {p.user_id:p for p in g.compute_results().players}[2].lines}
    assert lines["objective_success"] == 3 and lines["wrong_accusation"] == -1


def test_pacifiste_objective_scores_five_points():
    results, _ = score_game(["pacifiste", "droide", "serpentin", "double_face", "super_heros"], vote_rows(), {1: True, 2: True, 3: True, 4: True, 5: True})
    lines = {line.reason_key:line.points for line in results[1].lines}
    assert lines["objective_success"] == 5


def test_maudit_without_chosen_curse_scores_nothing_even_if_declared_done():
    g = Game(CONFIG, 1)
    for uid in range(1, 6): g.join(uid, f"J{uid}")
    g.assign_roles(random.Random(4))
    for player in g.players: player.role_id = player.initial_role_id = "serpentin"
    g.player(1).role_id = g.player(1).initial_role_id = "voleur"
    g.start_match(0); g.steal_role(1, 2, 60); g.accuse(2, 1, 100)
    g.start_debate(); g.start_vote()
    for voter in range(1, 6): g.submit_vote(voter, {target: "serpentin" for target in range(1, 6) if target != voter}, side_guess=0)
    for player in g.players:
        if player.role_id not in g.config.scoring.auto_objectives: g.declare_objective(player.user_id, True)
    g.set_match_result(True); g.show_results()
    lines = {line.reason_key: line.points for line in {p.user_id: p for p in g.compute_results().players}[1].lines}
    assert lines["curse_kept"] == 0 and "objective_success" not in lines
