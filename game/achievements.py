"""Évaluation déterministe des succès, sans accès à Discord ou à la base."""
from __future__ import annotations

from typing import TYPE_CHECKING
from pathlib import Path

import yaml
if TYPE_CHECKING:
    from game.storage import RecentResult

ACHIEVEMENT_IDS = frozenset({
    "premiere_partie", "habitue", "veteran", "crime_parfait", "escroc_royal", "detective", "flair", "fantome",
    "grille", "amour_eternel", "heros_de_la_faille", "bon_petit_robot", "main_dans_le_sac", "serie", "bilan_negatif", "mvp",
})


def load_achievements(path: str | Path) -> list[dict[str, str]]:
    with Path(path).open(encoding="utf-8") as source:
        definitions = (yaml.safe_load(source) or {}).get("achievements", [])
    ids = [item.get("id") for item in definitions]
    if len(ids) != 16 or set(ids) != ACHIEVEMENT_IDS:
        raise ValueError("achievements.yaml doit définir exactement les 16 succès attendus.")
    if any(not all(item.get(key) for key in ("emoji", "nom", "description")) for item in definitions):
        raise ValueError("Chaque succès doit avoir un emoji, un nom et une description.")
    return definitions


def achievements_to_unlock(result, *, rank: int, won: bool, history: list[RecentResult],
                           impostor_found_total: int, games_played: int) -> set[str]:
    ids: set[str] = set()
    if games_played >= 1: ids.add("premiere_partie")
    if games_played >= 10: ids.add("habitue")
    if games_played >= 50: ids.add("veteran")
    if result.initial_role_id == "imposteur" and not won and result.found_by == 0: ids.add("crime_parfait")
    if result.initial_role_id == "escroc" and result.imposteur_votes >= 4: ids.add("escroc_royal")
    if result.correct_guesses >= 4: ids.add("detective")
    if impostor_found_total >= 5: ids.add("flair")
    if result.found_by == 0: ids.add("fantome")
    if len(history) >= 3 and all(item.unmasked for item in history[:3]): ids.add("grille")
    if result.final_role_id == "romeo" and result.objective_done: ids.add("amour_eternel")
    if result.final_role_id == "super_heros" and result.objective_done: ids.add("heros_de_la_faille")
    if result.final_role_id == "droide" and result.objective_done: ids.add("bon_petit_robot")
    if result.initial_role_id == "voleur" and result.final_role_id != "voleur" and result.objective_done: ids.add("main_dans_le_sac")
    if len(history) >= 3 and all(item.objective_done for item in history[:3]): ids.add("serie")
    if result.total < 0: ids.add("bilan_negatif")
    if rank == 1 and result.total >= 8: ids.add("mvp")
    return ids
