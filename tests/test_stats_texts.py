from datetime import datetime, timezone
from types import SimpleNamespace
from pathlib import Path

from game.texts import Texts, achievements_spec, history_spec, leaderboard_spec, profile_spec, season_spec

ROOT = Path(__file__).parents[1]
TEXTS = Texts.load(ROOT / "config" / "mj.yaml")


def test_leaderboard_and_season_specs():
    season = SimpleNamespace(name="Saison 3", started_at="2026-01-02T00:00:00+00:00")
    entry = SimpleNamespace(name="Chloé", points=18, games=4, wins=3)
    rank = leaderboard_spec(season, [entry], TEXTS)
    assert "Saison 3" in rank.title and "Chloé" in rank.description and "18 pts" in rank.description
    assert "2026-01-02" in season_spec(season, TEXTS).description


def test_profile_history_and_achievement_specs():
    profile = SimpleNamespace(name="Chloé", games=4, wins=3, points=21, avg_points=5.25,
                              best_game_points=10, objectives_done=2, times_unmasked=1,
                              guess_accuracy=.75, roles_played={"droide": 2})
    spec = profile_spec(profile, {"droide": "Droïde"}, 2, TEXTS)
    assert spec.description == "Chloé"
    rendered = " ".join([n + v for n, v, _ in spec.fields])
    assert "3 (75%)" in rendered and "Droïde (2)" in rendered and "2" in rendered
    game = SimpleNamespace(started_at=datetime(2026, 1, 1, tzinfo=timezone.utc).isoformat(), won=True,
                           players=[(1, "Chloé", "droide", "serpentin", 8)])
    history = history_spec([game], {"droide": "Droïde", "serpentin": "Serpentin"}, TEXTS)
    assert "Chloé : Droïde → Serpentin (8)" in history.fields[0][1]
    achievements = achievements_spec([{"id": "mvp", "emoji": "🏆", "name": "MVP", "description": "Premier."}],
                                     [("mvp", "2026-01-01T00:00:00+00:00", 1)], TEXTS)
    assert "✅" in achievements.description and "MVP" in achievements.description
