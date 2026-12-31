"""Ce qu'un jeu doit fournir au site. Le site s'occupe des comptes, de l'envoi en direct, de la voix et des notifications.

Un jeu décrit son écran avec des données simples (voir `RoomGame.view`) : la page sait déjà les afficher.
Ajouter un jeu revient donc à écrire une classe et à l'inscrire dans `web/games/catalog.py`.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import asdict, dataclass
from typing import Any

MAX_MESSAGES = 30  # messages gardés par joueur


class ActionError(Exception):
    """Action refusée ; le message est montré tel quel au joueur."""


@dataclass(frozen=True)
class Message:
    """Message adressé à un seul joueur : affiché, lu par la voix et notifié sur ses appareils."""
    id: int
    user_id: int
    title: str
    text: str
    at: float


def field(name: str, label: str, options=None, value=None, *, multiple=False, **extra) -> dict[str, Any]:
    """Champ d'une action : une liste si `options` est donné ([(valeur, libellé)]), des cases à cocher avec `multiple`, un texte sinon."""
    data = {"name": name, "label": label, "type": "text" if options is None else "checks" if multiple else "select", "value": value, **extra}
    if options is not None:
        data["options"] = [[str(key), text] for key, text in options]
    return data


def action(action_id: str, label: str, *, kind="plain", note=None, confirm=None, fields=()) -> dict[str, Any]:
    """Bouton ou petit formulaire. `kind` vaut primary, plain ou danger."""
    return {"id": action_id, "label": label, "kind": kind, "note": note, "confirm": confirm, "fields": list(fields)}


def check_action(offered: list[dict[str, Any]], action_id: str, data: dict[str, Any]) -> dict[str, Any]:
    """Réponses nettoyées d'une action proposée au joueur. Ce qui n'est pas proposé est refusé."""
    found = next((item for item in offered if item["id"] == action_id), None)
    if found is None:
        raise ActionError("Cette action n'est plus disponible.")
    values = {}
    for item in found["fields"]:
        value = data.get(item["name"])
        if item["type"] == "checks":
            known = [key for key, _ in item["options"]]
            if not isinstance(value, list) or not value or any(choice not in known for choice in value):
                raise ActionError(f"Coche au moins une case : {item['label']}")
            values[item["name"]] = [key for key in known if key in value]
            continue
        if not isinstance(value, str) or not value.strip():
            raise ActionError(f"Il manque une réponse : {item['label']}")
        if item["type"] == "select" and value not in [key for key, _ in item["options"]]:
            raise ActionError(f"Réponse inconnue : {item['label']}")
        values[item["name"]] = value.strip()
    return values


class RoomGame(ABC):
    game_id: str
    game_name: str

    def __init__(self) -> None:
        self.messages: list[Message] = []
        self._next_message = 1
        self.test = False  # partie de test d'un admin : joueurs simulés (identifiants négatifs), scores jamais enregistrés

    def tell(self, user_id: int, title: str, text: str, now: float) -> None:
        """Adresse un message secret à un joueur."""
        self.messages.append(Message(self._next_message, user_id, title, text, now))
        self._next_message += 1
        mine = [m for m in self.messages if m.user_id == user_id]
        if len(mine) > MAX_MESSAGES:
            self.messages.remove(mine[0])

    def inbox(self, user_id: int, now: float) -> list[dict[str, Any]]:
        """Messages d'un joueur, du plus récent au plus ancien. L'âge évite de dépendre de l'heure de son PC."""
        return [{"id": m.id, "title": m.title, "text": m.text, "age": max(0.0, now - m.at)} for m in reversed(self.messages) if m.user_id == user_id]

    def dump_messages(self) -> dict[str, Any]:
        return {"next": self._next_message, "items": [asdict(m) for m in self.messages]}

    def load_messages(self, data: dict[str, Any]) -> None:
        self._next_message, self.messages = data["next"], [Message(**item) for item in data["items"]]

    @abstractmethod
    def summary(self) -> dict[str, Any]:
        """Ligne publique de l'accueil : phase (texte), players (noms), size, open (bool)."""

    @abstractmethod
    def view(self, user_id: int, now: float) -> dict[str, Any]:
        """Tout ce que CE joueur a le droit de voir, et rien d'autre.

        Clés lues par la page : phase, intro, elapsed, players [{id, name, tags}], cards [{title, text, fields}],
        actions (voir `action`), headline (phrase en grand), board {title, head, rows} (tableau public),
        calm (vrai si la voix est un simple confort), scores [{name, total, detail, lines}], table {title, head, rows}, notes [{title, text}].
        """

    @abstractmethod
    async def act(self, user_id: int, name: str, action_id: str, data: dict[str, Any], now: float) -> None:
        """Exécute une action, ou lève ActionError."""

    def tick(self, now: float) -> bool:
        """Appelé chaque seconde. Renvoie True si quelque chose a changé."""
        return False

    @property
    @abstractmethod
    def finished(self) -> bool:
        """Vrai quand la partie est jouée ; le salon reste visible pour relire les résultats."""

    @property
    @abstractmethod
    def cancelled(self) -> bool:
        """Vrai si le salon peut disparaître tout de suite."""

    @abstractmethod
    def dump(self) -> dict[str, Any]:
        """État complet, compatible JSON, pour survivre à un redémarrage."""

    def test_actions(self, user_id: int, now: float) -> list[dict[str, Any]]:
        """Outils réservés aux parties de test, en plus des actions du joueur affiché."""
        return []

    async def act_test(self, user_id: int, action_id: str, data: dict[str, Any], now: float) -> None:
        raise ActionError("Ce jeu n'a pas d'outils de test.")

    def add_simulated_players(self) -> None:
        """Complète le salon d'une partie de test."""

    @classmethod
    async def setup(cls, storage) -> None:
        """Appelé au démarrage du site : crée les tables du jeu s'il en a."""

    @classmethod
    @abstractmethod
    async def score_page(cls, storage, user_id: int) -> dict[str, Any]:
        """Page des scores : game, season, board, history."""

    @classmethod
    @abstractmethod
    async def player_page(cls, storage, user_id: int) -> dict[str, Any]:
        """Profil d'un joueur : game, stats, roles, history, badges."""

    @classmethod
    @abstractmethod
    def load(cls, data: dict[str, Any], storage) -> RoomGame: ...

    @classmethod
    @abstractmethod
    def create(cls, host_id: int, host_name: str, storage) -> RoomGame: ...
