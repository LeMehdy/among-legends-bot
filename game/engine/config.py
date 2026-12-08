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
    timers: "TimerConfig"


@dataclass(frozen=True)
class DoubleFaceTimer:
    switch_every_minutes: int
    start: str
    messages: dict[str, str]


@dataclass(frozen=True)
class DroideTimer:
    first_order_minute: int
    every_minutes: int
    orders: tuple[str, ...]


@dataclass(frozen=True)
class MarionnettisteTimer:
    max_orders: int
    cooldown_minutes: int
    orders: tuple[str, ...]


@dataclass(frozen=True)
class VoleurTimer:
    window_start_minute: int
    window_end_minute: int
    victim_role_name: str
    victim_objective: str
    messages: dict[str, str]


@dataclass(frozen=True)
class TimerConfig:
    double_face: DoubleFaceTimer
    droide: DroideTimer
    marionnettiste: MarionnettisteTimer
    voleur: VoleurTimer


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
    raw_timers = _mapping(_required(root, "timers", "configuration"), "timers")

    def positive_int(mapping: dict, key: str, label: str) -> int:
        value = _required(mapping, key, label)
        if type(value) is not int or value <= 0:
            raise ConfigError(f"{label}.{key} doit être un entier supérieur à zéro.")
        return value

    def text_list(mapping: dict, key: str, label: str, minimum: int = 1) -> tuple[str, ...]:
        value = _required(mapping, key, label)
        if not isinstance(value, list) or len(value) < minimum or any(not isinstance(item, str) or not item.strip() for item in value):
            raise ConfigError(f"{label}.{key} doit être une liste non vide de textes.")
        return tuple(value)

    df = _mapping(_required(raw_timers, "double_face", "timers"), "timers.double_face")
    df_start = _required(df, "start", "timers.double_face")
    df_messages = _mapping(_required(df, "messages", "timers.double_face"), "timers.double_face.messages")
    if df_start not in ("allie", "imposteur"):
        raise ConfigError("timers.double_face.start doit valoir 'allie' ou 'imposteur'.")
    if any(not isinstance(df_messages.get(k), str) or not df_messages[k].strip() for k in ("allie", "imposteur")):
        raise ConfigError("timers.double_face.messages doit contenir les textes allie et imposteur.")
    dro = _mapping(_required(raw_timers, "droide", "timers"), "timers.droide")
    mar = _mapping(_required(raw_timers, "marionnettiste", "timers"), "timers.marionnettiste")
    vol = _mapping(_required(raw_timers, "voleur", "timers"), "timers.voleur")
    start_min = positive_int(vol, "window_start_minute", "timers.voleur")
    end_min = positive_int(vol, "window_end_minute", "timers.voleur")
    if start_min >= end_min:
        raise ConfigError("timers.voleur.window_start_minute doit être inférieur à window_end_minute.")
    vol_messages = _mapping(_required(vol, "messages", "timers.voleur"), "timers.voleur.messages")
    if any(not isinstance(vol_messages.get(k), str) or not vol_messages[k].strip() for k in ("window_open", "window_close", "victim")):
        raise ConfigError("timers.voleur.messages doit contenir window_open, window_close et victim.")
    name = _required(vol, "victim_role_name", "timers.voleur")
    objective = _required(vol, "victim_objective", "timers.voleur")
    if not isinstance(name, str) or not name.strip() or not isinstance(objective, str) or not objective.strip():
        raise ConfigError("timers.voleur victim_role_name et victim_objective doivent être des textes non vides.")
    timers = TimerConfig(
        DoubleFaceTimer(positive_int(df, "switch_every_minutes", "timers.double_face"), df_start, dict(df_messages)),
        DroideTimer(positive_int(dro, "first_order_minute", "timers.droide"), positive_int(dro, "every_minutes", "timers.droide"), text_list(dro, "orders", "timers.droide", 12)),
        MarionnettisteTimer(positive_int(mar, "max_orders", "timers.marionnettiste"), positive_int(mar, "cooldown_minutes", "timers.marionnettiste"), text_list(mar, "orders", "timers.marionnettiste", 10)),
        VoleurTimer(start_min, end_min, name, objective, dict(vol_messages)),
    )
    return GameConfig(GameRules(player_count, list(mandatory), unique), roles, timers)


def load_config(path: str | Path) -> GameConfig:
    try:
        with Path(path).open("r", encoding="utf-8") as file:
            data = yaml.safe_load(file)
    except (OSError, yaml.YAMLError) as exc:
        raise ConfigError(f"Impossible de charger la configuration : {exc}") from exc
    return parse_config(data)
