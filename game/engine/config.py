"""Chargement et validation de la configuration du moteur de jeu."""

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml


class ConfigError(Exception):
    """Configuration de jeu invalide."""


@dataclass(frozen=True)
class RoleDef:
    id: str
    name: str
    objective: str
    target: str
    enabled: bool
    mj_intro: str


@dataclass(frozen=True)
class GameRules:
    player_count: int
    mandatory_roles: list[str]
    unique_roles: bool


@dataclass(frozen=True)
class GameConfig:
    rules: GameRules
    roles: dict[str, RoleDef]


def _mapping(value: Any, label: str) -> dict:
    if not isinstance(value, dict):
        raise ConfigError(f"{label} doit être un objet de configuration.")
    return value


def _required(mapping: dict, key: str, label: str) -> Any:
    if key not in mapping:
        raise ConfigError(f"Champ manquant : {label}.{key}.")
    return mapping[key]


def parse_config(data: dict) -> GameConfig:
    root = _mapping(data, "La configuration")
    game = _mapping(_required(root, "game", "configuration"), "game")
    player_count = _required(game, "player_count", "game")
    mandatory = _required(game, "mandatory_roles", "game")
    unique = _required(game, "unique_roles", "game")
    if type(player_count) is not int:
        raise ConfigError("game.player_count doit être un entier.")
    if player_count < 2:
        raise ConfigError("game.player_count doit être au moins égal à 2.")
    if not isinstance(mandatory, list) or any(not isinstance(item, str) for item in mandatory):
        raise ConfigError("game.mandatory_roles doit être une liste de rôles (textes).")
    if type(unique) is not bool:
        raise ConfigError("game.unique_roles doit être un booléen.")

    raw_roles = _mapping(_required(root, "roles", "configuration"), "roles")
    roles: dict[str, RoleDef] = {}
    for role_id, raw in raw_roles.items():
        if not isinstance(role_id, str) or not role_id:
            raise ConfigError("Chaque identifiant de rôle doit être un texte non vide.")
        role = _mapping(raw, f"roles.{role_id}")
        values = {key: _required(role, key, f"roles.{role_id}") for key in
                  ("name", "objective", "target", "enabled", "mj_intro")}
        for key in ("name", "objective", "mj_intro"):
            if not isinstance(values[key], str):
                raise ConfigError(f"roles.{role_id}.{key} doit être un texte.")
        if values["target"] not in ("none", "other_player") or not isinstance(values["target"], str):
            raise ConfigError(f"roles.{role_id}.target doit valoir 'none' ou 'other_player'.")
        if type(values["enabled"]) is not bool:
            raise ConfigError(f"roles.{role_id}.enabled doit être un booléen.")
        roles[role_id] = RoleDef(id=role_id, **values)

    for role_id in mandatory:
        if role_id not in roles or not roles[role_id].enabled:
            raise ConfigError(f"Le rôle obligatoire '{role_id}' est inconnu ou désactivé.")
    if unique and sum(role.enabled for role in roles.values()) < player_count:
        raise ConfigError("Le nombre de rôles activés est inférieur au nombre de joueurs.")
    return GameConfig(GameRules(player_count, list(mandatory), unique), roles)


def load_config(path: str | Path) -> GameConfig:
    try:
        with Path(path).open("r", encoding="utf-8") as file:
            data = yaml.safe_load(file)
    except (OSError, yaml.YAMLError) as exc:
        raise ConfigError(f"Impossible de charger la configuration : {exc}") from exc
    return parse_config(data)
