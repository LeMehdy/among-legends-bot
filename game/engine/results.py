"""Résultats immuables et détails du calcul des points."""
from dataclasses import dataclass


@dataclass(frozen=True)
class ScoreLine:
    reason_key: str
    text: str
    points: int


@dataclass(frozen=True)
class PlayerResult:
    user_id: int
    name: str
    initial_role_id: str
    final_role_id: str
    target_id: int | None
    objective_done: bool
    unmasked: bool
    correct_guesses: int
    lines: tuple[ScoreLine, ...]
    total: int
    found_by: int = 0  # nombre de votants qui ont trouvé le rôle du joueur


@dataclass(frozen=True)
class GameResults:
    players: tuple[PlayerResult, ...]
    ranking: tuple[PlayerResult, ...]
    puppeteer_id: int | None = None
    puppet_id: int | None = None
