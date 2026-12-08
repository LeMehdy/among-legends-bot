"""Machine à états pure du jeu Among Legends."""

import random
from dataclasses import dataclass
from enum import Enum, auto

from .config import GameConfig, RoleDef


class Phase(Enum):
    LOBBY = auto()
    ROLES_ASSIGNED = auto()
    IN_GAME = auto()
    DEBATE = auto()
    VOTE = auto()
    RESULTS = auto()
    CANCELLED = auto()


@dataclass
class Player:
    user_id: int
    name: str
    role_id: str | None = None
    target_id: int | None = None


class GameError(Exception):
    """Action impossible dans l'état actuel de la partie."""


class Game:
    def __init__(self, config: GameConfig, host_id: int):
        self.config = config
        self.host_id = host_id
        self.phase = Phase.LOBBY
        self.players: list[Player] = []

    def join(self, user_id: int, name: str) -> Player:
        if self.phase is not Phase.LOBBY:
            raise GameError("Le lobby est fermé.")
        if any(player.user_id == user_id for player in self.players):
            raise GameError("Ce joueur est déjà dans le lobby.")
        if len(self.players) >= self.config.rules.player_count:
            raise GameError("Le lobby est complet.")
        player = Player(user_id, name)
        self.players.append(player)
        return player

    def leave(self, user_id: int) -> None:
        if self.phase is not Phase.LOBBY:
            raise GameError("Un joueur ne peut quitter que pendant le lobby.")
        index = next((i for i, player in enumerate(self.players) if player.user_id == user_id), None)
        if index is None:
            raise GameError("Ce joueur n'est pas dans le lobby.")
        self.players.pop(index)
        if user_id == self.host_id and self.players:
            self.host_id = self.players[0].user_id
        if not self.players:
            self.phase = Phase.CANCELLED

    def assign_roles(self, rng: random.Random) -> None:
        if self.phase is not Phase.LOBBY:
            raise GameError("Les rôles ne peuvent être tirés que dans le lobby.")
        if len(self.players) != self.config.rules.player_count:
            raise GameError("Le lobby doit être complet avant le tirage des rôles.")
        rules = self.config.rules
        selected = list(rules.mandatory_roles)
        if rules.unique_roles and len(set(selected)) != len(selected):
            raise GameError("La liste des rôles obligatoires contient un doublon.")
        enabled = [role_id for role_id, role in self.config.roles.items() if role.enabled]
        if rules.unique_roles:
            selected_set = set(selected)
            available = [role_id for role_id in enabled if role_id not in selected_set]
            needed = len(self.players) - len(selected)
            if needed > len(available):
                raise GameError("Il n'y a pas assez de rôles disponibles pour le tirage.")
            selected.extend(rng.sample(available, needed))
        else:
            available = [role_id for role_id in enabled if role_id not in selected]
            if not available and len(selected) < len(self.players):
                raise GameError("Aucun rôle activé n'est disponible pour compléter le tirage.")
            while len(selected) < len(self.players):
                selected.append(rng.choice(available or enabled))
        rng.shuffle(selected)
        for player, role_id in zip(self.players, selected):
            player.role_id = role_id
            player.target_id = None
            if self.config.roles[role_id].target == "other_player":
                player.target_id = rng.choice([p.user_id for p in self.players if p.user_id != player.user_id])
        self.phase = Phase.ROLES_ASSIGNED

    def _transition(self, expected: Phase, target: Phase, message: str) -> None:
        if self.phase is not expected:
            raise GameError(message)
        self.phase = target

    def start_match(self) -> None:
        self._transition(Phase.ROLES_ASSIGNED, Phase.IN_GAME, "La partie ne peut commencer qu'après le tirage des rôles.")

    def start_debate(self) -> None:
        self._transition(Phase.IN_GAME, Phase.DEBATE, "Le débat ne peut commencer qu'après la partie.")

    def start_vote(self) -> None:
        self._transition(Phase.DEBATE, Phase.VOTE, "Le vote ne peut commencer qu'après le débat.")

    def show_results(self) -> None:
        self._transition(Phase.VOTE, Phase.RESULTS, "Les résultats ne peuvent être montrés qu'après le vote.")

    def cancel(self) -> None:
        if self.phase in (Phase.RESULTS, Phase.CANCELLED):
            raise GameError("Cette partie ne peut plus être annulée.")
        self.phase = Phase.CANCELLED

    def player(self, user_id: int) -> Player:
        for player in self.players:
            if player.user_id == user_id:
                return player
        raise GameError("Ce joueur ne fait pas partie de la partie.")

    def role_of(self, user_id: int) -> RoleDef:
        player = self.player(user_id)
        if player.role_id is None:
            raise GameError("Ce joueur n'a pas encore reçu de rôle.")
        return self.config.roles[player.role_id]
