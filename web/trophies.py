"""Trophées des jeux de DOGaming, calculés depuis les chiffres du profil : rien à enregistrer, et les anciennes parties comptent.

Ajouter un trophée : une ligne (jeu, chiffre du profil, nombre à atteindre, emoji, nom, explication).
"""
from __future__ import annotations

import re
from typing import Any

EVERY = "tous"
TROPHIES = (
    ("imposteur", "Manches gagnées", 5, "🕵️", "Bonne meute", "Gagne 5 manches de L'Imposteur."),
    ("imposteur", "Gagnées en imposteur", 1, "🎭", "Même pas vu", "Gagne une manche en étant l'imposteur."),
    ("imposteur", "Gagnées en SadDoggo", 1, "😿", "Larmes de joie", "Gagne une manche en SadDoggo."),
    ("ultimate-bravery", "Victoires", 1, "🎲", "Ça passe", "Gagne une game avec un build tiré au sort."),
    ("ultimate-bravery", "Tirages respectés", 5, "🫡", "Parole de chien", "Joue 5 tirages sans tricher."),
    ("wavelength", "Dans le mille", 3, "🎯", "Télépathe", "Tombe 3 fois dans le mille."),
    ("wavelength", "Dans le mille", 15, "🔮", "Voyant diplômé", "Tombe 15 fois dans le mille."),
    ("classement", "Duels gagnés", 3, "⚔️", "Sens du classement", "Gagne 3 duels de Classement à l'aveugle."),
    ("classement", "Places exactes", 20, "📏", "Pile au bon endroit", "Trouve 20 places exactes dans les vrais top 10."),
    ("bombe", "Gagnées", 3, "💣", "Démineur", "Survis à 3 manches de Bomb Party."),
    ("bombe", "Mots trouvés", 100, "📖", "Dico sur pattes", "Trouve 100 mots avant l'explosion."),
    ("bombe", "Plus long mot", 14, "🦒", "Mot à rallonge", "Place un mot de 14 lettres ou plus."),
    ("connais", "Bonnes réponses", 25, "🫂", "Meilleur pote", "Devine 25 réponses de tes amis."),
    ("quiz", "Gagnées", 3, "🧠", "Tête de la classe", "Gagne 3 parties de quiz."),
    ("quiz", "Trouvées en Cash", 20, "💰", "Cash machine", "Trouve 20 réponses en Cash."),
    ("dessin", "Mots trouvés", 30, "👀", "Œil de lynx", "Devine 30 dessins."),
    ("dessin", "Cœurs reçus", 10, "🎨", "Chien artiste", "Reçois 10 cœurs pour tes dessins."),
    ("tarot", "Contrats réussis", 1, "🃏", "Première prise", "Réussis un contrat au tarot."),
    ("tarot", "Contrats réussis", 15, "👑", "Roi de la table", "Réussis 15 contrats au tarot."),
    ("tarot", "Petits au bout", 1, "🐾", "Petit mais costaud", "Gagne le dernier pli avec le Petit dedans."),
    ("tarot", "Chelems", 1, "🌟", "Le grand chelem", "Gagne tous les plis d'une donne."),
    (EVERY, "jeux", 5, "🎡", "Touche-à-tout", "Joue à 5 jeux différents."),
    (EVERY, "manches", 100, "🦴", "Chien de canapé", "Joue 100 manches, tous jeux confondus."),
)


def _number(label: str, text: str) -> int:
    """« 12 sur 40 » et « 12/40 » valent 12 ; un mot vaut sa longueur."""
    found = re.match(r"\d+", text)
    return int(found[0]) if found else len(text) if label == "Plus long mot" and text != "–" else 0


def trophies(pages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Trophées d'un joueur à partir des pages de son profil."""
    have = {(page["id"], label): _number(label, text) for page in pages for label, text in page["stats"]}
    have |= {(EVERY, "jeux"): sum(page["count"] > 0 for page in pages), (EVERY, "manches"): sum(page["count"] for page in pages)}
    out = []
    for game, label, need, emoji, name, text in TROPHIES:
        count = min(have.get((game, label), 0), need)
        out.append({"name": f"{emoji} {name}", "text": text, "done": count >= need, "progress": f"{count} sur {need}" if need > 1 else None, "near": count / need})
    return out
