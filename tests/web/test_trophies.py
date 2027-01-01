"""Trophées : chacun s'appuie sur un chiffre qui existe vraiment dans les profils."""
from pathlib import Path

from web.games.catalog import GAMES
from web.trophies import EVERY, TROPHIES, trophies


def test_every_trophy_uses_a_known_game_and_number():
    code = "".join(path.read_text(encoding="utf-8") for path in Path("web/games").glob("*.py"))
    assert len({name for *_, name, _ in TROPHIES}) == len(TROPHIES)
    for game, label, *_ in TROPHIES:
        assert game == EVERY or (game in GAMES and f'"{label}"' in code), (game, label)


def test_progress_and_unlocking():
    pages = [{"id": "quiz", "count": 2, "stats": [["Gagnées", "3"], ["Trouvées en Cash", "7"]]}, {"id": "bombe", "count": 1, "stats": [["Plus long mot", "anticonstitutionnel"]]},
             {"id": "imposteur", "count": 4, "stats": [["Manches gagnées", "2/4"]]}, {"id": "tarot", "count": 0, "stats": []}]
    found = {t["name"].split(" ", 1)[1]: t for t in trophies(pages)}
    assert found["Tête de la classe"]["done"] and found["Mot à rallonge"]["done"]
    assert not found["Cash machine"]["done"] and found["Cash machine"]["progress"] == "7 sur 20"
    assert found["Bonne meute"]["progress"] == "2 sur 5" and found["Touche-à-tout"]["progress"] == "3 sur 5"
    assert not any(t["done"] for t in trophies([]))
