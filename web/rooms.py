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
    """Champ d'une action : une liste si `options` est donné ([(valeur, libellé)]), des cases à cocher avec `multiple` (au moins une, sauf avec `optional`), un texte sinon (qui peut rester vide avec `optional`)."""
    data = {"name": name, "label": label, "type": "text" if options is None else "checks" if multiple else "select", "value": value, **extra}
    if options is not None:
        data["options"] = [[str(key), text] for key, text in options]
    return data


def action(action_id: str, label: str, *, kind="plain", note=None, confirm=None, fields=(), ready=True) -> dict[str, Any]:
    """Bouton ou petit formulaire. `kind` vaut primary, plain ou danger. `ready` faux grise le bouton ; la note dit alors ce qui manque."""
    return {"id": action_id, "label": label, "kind": kind, "note": note, "confirm": confirm, "fields": list(fields), "ready": ready}


def together(names: list[str]) -> str:
    """« Nox », « Nox et Kiwi », « Nox, Kiwi et Ami »."""
    return " et ".join([", ".join(names[:-1]), names[-1]]) if len(names) > 1 else "".join(names)


def remove_action(gone: list[tuple[int, str]]) -> dict[str, Any]:
    return action("remove", "Retirer du salon", note="Il pourra revenir s'il reste une place.", fields=[field("who", "Un joueur est parti", gone, str(gone[0][0]))])


def replay_action() -> dict[str, Any]:
    return action("again", "Rejouer", kind="primary", note="Tout le monde reste dans le salon et les points repartent de zéro.")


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
            if value in (None, []) and item.get("optional"):
                values[item["name"]] = []
                continue
            if not isinstance(value, list) or not value or any(choice not in known for choice in value):
                raise ActionError(f"Coche au moins une case : {item['label']}")
            values[item["name"]] = [key for key in known if key in value]
            continue
        if item.get("optional") and value in (None, ""):
            values[item["name"]] = ""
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
    riot = None  # pseudos LoL et API de Riot (web/riot_link.py), posés par le site au démarrage

    def __init__(self) -> None:
        self.messages: list[Message] = []
        self._next_message = 1
        self.absent: set[int] = set()  # joueurs partis depuis un moment, tenu à jour par le site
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

    @property
    @abstractmethod
    def host(self) -> int:
        """Joueur qui lance les manches."""

    @abstractmethod
    def people(self) -> list[int]:
        """Joueurs du salon, dans l'ordre d'arrivée."""

    @abstractmethod
    def pass_host(self, user_id: int, now: float) -> None:
        """Le site donne la main à ce joueur quand l'hôte est parti."""

    @abstractmethod
    def summary(self) -> dict[str, Any]:
        """Ligne publique de l'accueil : phase (texte), players (noms), size, open (bool)."""

    @abstractmethod
    def view(self, user_id: int, now: float) -> dict[str, Any]:
        """Tout ce que CE joueur a le droit de voir, et rien d'autre.

        Clés lues par la page : phase, intro, elapsed, players [{id, name, tags}], cards [{title, text, fields}],
        actions (voir `action`), headline (phrase en grand), board {title, label, head, rows} (tableau public),
        sheet (grande fiche illustrée du joueur) et sheets (celles des autres) {name, title, tags, level, image, groups [{label, icons [{name, image}], ordered, extra : replié chez les autres}], copy},
        ladder (classement à l'aveugle, voir web/static/ladder.js),
        dial (cadran à curseur, voir web/static/dial.js),
        bomb (Bomb Party, voir web/static/bomb.js),
        sketch (dessin à deviner, voir web/static/sketch.js),
        circle (tour de table avec indices et vote, voir web/static/den.js),
        trivia (Cash, Carré ou Duo, voir web/static/trivia.js),
        quiz (question à quatre réponses, voir web/static/quiz.js),
        calm (vrai pour un jeu sans voix ni son), scores [{name, total, detail, lines}], table {title, head, rows}, notes [{title, text}].
        """

    @abstractmethod
    async def act(self, user_id: int, name: str, action_id: str, data: dict[str, Any], now: float) -> None:
        """Exécute une action, ou lève ActionError."""

    def tick(self, now: float) -> bool:
        """Appelé chaque seconde. Renvoie True si quelque chose a changé."""
        return False

    async def settle(self, now: float) -> None:
        """Appelé après un `tick` qui a changé quelque chose : enregistre une manche finie sans action d'un joueur."""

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

    def live(self, user_id: int, value: Any, now: float) -> dict[str, Any] | None:
        """Geste continu envoyé pendant qu'un joueur bouge quelque chose. Renvoie ce que les autres doivent voir tout de suite, ou None s'il est refusé.

        Une page lente ne reçoit que le dernier geste. Avec `every: True`, elle les reçoit tous, dans l'ordre.
        """
        return None

    def scene(self, user_id: int, now: float) -> dict[str, Any] | None:
        """Envoyé comme un geste en direct, une seule fois, à une page qui arrive : ce qui s'est accumulé avant elle."""
        return None

    @classmethod
    async def refresh(cls) -> None:
        """Appelé au démarrage puis plusieurs fois par jour : met à jour les données venues d'Internet, si le jeu en a."""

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


class PartyGame(RoomGame):
    """Socle des jeux par manches : on entre et on sort entre deux manches, l'hôte lance la suivante, les points s'additionnent.

    Chaque action `xxx` proposée est exécutée par la méthode `_do_xxx(user_id, name, values, now)`.
    """
    MAX_PLAYERS: int
    LABELS: dict[str, str]  # nom affiché de chaque phase
    WAIT: dict[str, int] = {}  # secondes par phase, après quoi tout le monde peut débloquer la partie
    SAVED: tuple[str, ...] = ()  # attributs propres au jeu, à garder après un redémarrage
    KEPT: tuple[str, ...] = ()  # ceux qu'on garde en plus quand on rejoue : réglages, cartes déjà vues
    _SHARED = ("host_id", "players", "phase", "total", "number", "step_at", "stalled")

    def __init__(self, storage) -> None:
        super().__init__()
        self.storage = storage
        self.host_id = 0
        self.players: list[list] = []  # [identifiant, nom]
        self.phase = "lobby"
        self.total: dict[int, int] = {}
        self.number = 0  # manches lancées
        self.step_at, self.stalled = 0.0, False
        self._cancelled = False

    @classmethod
    def create(cls, host_id, host_name, storage):
        room = cls(storage)
        room.host_id, room.players = host_id, [[host_id, host_name]]
        return room

    def dump(self):
        return {**{key: getattr(self, key) for key in (*self._SHARED, *self.SAVED)}, "messages": self.dump_messages(), "test": self.test}

    @classmethod
    def load(cls, data, storage):
        room = cls(storage)
        for key in (*cls._SHARED, *cls.SAVED):
            if key not in data:
                continue  # salon enregistré avant une mise à jour du jeu
            value = data[key]
            # JSON transforme les identifiants de joueurs en textes.
            setattr(room, key, {int(k): v for k, v in value.items()} if isinstance(value, dict) else value)
        room.load_messages(data["messages"])
        room.test = data["test"]
        return room

    @property
    def finished(self):
        return self.phase == "over"

    @property
    def cancelled(self):
        return self._cancelled

    @property
    def host(self):
        return self.host_id

    def people(self):
        return [uid for uid, _ in self.players]

    def pass_host(self, user_id, now):
        self.host_id = user_id
        self.tell(user_id, "👑 Tu es l'hôte", "L'hôte est parti : c'est à toi de lancer la suite.", now)

    @property
    def _between_rounds(self) -> bool:
        return self.phase in ("lobby", "result")

    def _name(self, user_id: int) -> str:
        return next((name for uid, name in self.players if uid == user_id), "?")

    def _joined(self, user_id: int) -> bool:
        return any(uid == user_id for uid, _ in self.players)

    def _tags(self, user_id: int) -> list[str]:
        """Début de la ligne d'un joueur : hôte ou robot, puis ses points."""
        tags = ["Hôte"] if user_id == self.host_id else ["Simulé"] if user_id < 0 else []
        if self.number:
            points = self.total.get(user_id, 0)
            tags.append(f"{points} point{'s' if points > 1 else ''}")
        return tags

    def _ranking(self) -> list[list]:
        return sorted(self.players, key=lambda p: (-self.total.get(p[0], 0), p[1]))

    def _champions(self) -> str:
        """Annonce de la fin : le ou les premiers du classement."""
        scores = {name: self.total.get(uid, 0) for uid, name in self._ranking()}
        best = max(scores.values())
        if min(scores.values()) == best and len(scores) > 1:
            return "Égalité parfaite !"
        first = [name for name, points in scores.items() if points == best]
        return f"{together(first)} gagne{'nt' if len(first) > 1 else ''} la partie !"

    def _count_points(self, points: dict[int, int]) -> None:
        for uid, gained in points.items():
            self.total[uid] = self.total.get(uid, 0) + gained

    def summary(self):
        return {"phase": self.LABELS[self.phase], "players": [name for _, name in self.players], "size": self.MAX_PLAYERS, "open": self._between_rounds and len(self.players) < self.MAX_PLAYERS}

    @abstractmethod
    def _actions(self, user_id: int) -> list[dict[str, Any]]:
        """Actions proposées à ce joueur maintenant."""

    def _awaited(self) -> list[int]:
        """Joueurs que la phase en cours attend. S'ils sont tous partis, on peut continuer sans patienter."""
        return []

    def _host_actions(self, user_id: int) -> list[dict[str, Any]]:
        """Ce que l'hôte peut faire dans tous les jeux : retirer un absent entre deux manches, et rejouer à la fin."""
        if user_id != self.host_id:
            return []
        if self.phase == "over":
            return [replay_action()]
        gone = [(uid, name) for uid, name in self.players if uid in self.absent and uid != user_id]
        return [remove_action(gone)] if gone and self._between_rounds else []

    async def act(self, user_id, name, action_id, data, now):
        values = check_action(self._actions(user_id), action_id, data)
        await getattr(self, "_do_" + action_id)(user_id, name, values, now)

    def _step(self, phase: str, now: float) -> None:
        self.phase, self.step_at, self.stalled = phase, now, False

    def tick(self, now):
        if self.stalled or self.phase not in self.WAIT:
            return False
        awaited = self._awaited()
        if now - self.step_at < self.WAIT[self.phase] and not (awaited and self.absent.issuperset(awaited)):
            return False
        self.stalled = True
        return True

    async def _do_join(self, user_id, name, values, now):
        self.players.append([user_id, name])

    def _drop(self, user_id: int) -> None:
        self.players = [p for p in self.players if p[0] != user_id]

    async def _do_remove(self, user_id, name, values, now):
        self._drop(int(values["who"]))

    async def _do_again(self, user_id, name, values, now):
        """Retour au salon avec les joueurs encore là. Les points repartent de zéro."""
        fresh = type(self)(self.storage)
        for key in (*self._SHARED, *self.SAVED):
            if key not in ("host_id", "players", *self.KEPT):
                setattr(self, key, getattr(fresh, key))
        self.players = [p for p in self.players if p[0] == user_id or p[0] not in self.absent]
        self._step("lobby", now)
        for uid in self.people():
            if uid != user_id:
                self.tell(uid, "🔁 On rejoue", f"{name} relance une partie. Reviens dans le salon.", now)

    async def _do_leave(self, user_id, name, values, now):
        self._drop(user_id)
        humans = [uid for uid, _ in self.players if uid > 0]
        self._cancelled = not humans
        if humans and user_id == self.host_id:
            self.host_id = humans[0]

    async def _do_cancel(self, user_id, name, values, now):
        self._cancelled = True

    async def _do_finish(self, user_id, name, values, now):
        self._step("over", now)
