from dataclasses import replace

import pytest

from game.achievements import ACHIEVEMENT_IDS, achievements_to_unlock, load_achievements
from game.engine.results import PlayerResult
from game.engine.results import RecentResult


def result(**changes):
    base = PlayerResult(1, "Alice", "serpentin", "serpentin", None, False, False, 0, (), 0)
    return replace(base, **changes)


def recent(*, unmasked=False, objective_done=False, won=True):
    return RecentResult(1, 1, "serpentin", "serpentin", None, objective_done, unmasked, 0, 0,
                        "2026-01-01T00:00:00+00:00", "2026-01-01T00:30:00+00:00", won)


def test_achievement_catalog_has_expected_french_definitions():
    definitions = load_achievements(__import__("pathlib").Path(__file__).parents[1] / "config" / "achievements.yaml")
    assert {item["id"] for item in definitions} == ACHIEVEMENT_IDS
    assert all(item.get("emoji") and item.get("nom") and item.get("description") for item in definitions)


@pytest.mark.parametrize("achievement,good,bad", [
    ("premiere_partie", dict(games_played=1), dict(games_played=0)),
    ("habitue", dict(games_played=10), dict(games_played=9)),
    ("veteran", dict(games_played=50), dict(games_played=49)),
    ("crime_parfait", dict(player=dict(initial_role_id="imposteur"), won=False), dict(player=dict(initial_role_id="imposteur", found_by=1), won=False)),
    ("escroc_royal", dict(player=dict(initial_role_id="escroc", imposteur_votes=4)), dict(player=dict(initial_role_id="escroc", imposteur_votes=3))),
    ("detective", dict(player=dict(correct_guesses=4)), dict(player=dict(correct_guesses=3))),
    ("flair", dict(impostor_found_total=5), dict(impostor_found_total=4)),
    ("fantome", dict(player=dict(found_by=0)), dict(player=dict(found_by=1))),
    ("grille", dict(history=[recent(unmasked=True)] * 3), dict(history=[recent(unmasked=True)] * 2 + [recent()])),
    ("amour_eternel", dict(player=dict(final_role_id="romeo", objective_done=True)), dict(player=dict(final_role_id="romeo", objective_done=False))),
    ("heros_de_la_faille", dict(player=dict(final_role_id="super_heros", objective_done=True)), dict(player=dict(final_role_id="super_heros", objective_done=False))),
    ("bon_petit_robot", dict(player=dict(final_role_id="droide", objective_done=True)), dict(player=dict(final_role_id="droide", objective_done=False))),
    ("main_dans_le_sac", dict(player=dict(initial_role_id="voleur", final_role_id="droide", objective_done=True)), dict(player=dict(initial_role_id="voleur", final_role_id="voleur", objective_done=True))),
    ("serie", dict(history=[recent(objective_done=True)] * 3), dict(history=[recent(objective_done=True)] * 2 + [recent()])),
    ("bilan_negatif", dict(player=dict(total=-1)), dict(player=dict(total=0))),
    ("mvp", dict(rank=1, player=dict(total=8)), dict(rank=2, player=dict(total=8))),
])
def test_each_achievement_positive_and_negative(achievement, good, bad):
    def evaluate(case):
        case = dict(case)
        player = result(**case.pop("player", {}))
        rank = case.pop("rank", 2)
        won = case.pop("won", True)
        history = case.pop("history", [recent()])
        count = case.pop("impostor_found_total", 0)
        games = case.pop("games_played", 1)
        return achievements_to_unlock(player, rank=rank, won=won, history=history,
                                      impostor_found_total=count, games_played=games)
    assert achievement in evaluate(good)
    assert achievement not in evaluate(bad)
