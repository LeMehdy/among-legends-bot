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
    test_mode: bool = False
    test_interval_seconds: int = 30


@dataclass(frozen=True)
class GameConfig:
    rules: GameRules
    roles: dict[str, RoleDef]
    timers: "TimerConfig"
    scoring: "ScoringConfig"
    side_quests: "SideQuestsConfig"


@dataclass(frozen=True)
class ScoringConfig:
    objective_points: dict[str, int]
    correct_guess: dict[str, int]
    found_penalty: int
    undetected_roles: tuple[str, ...]
    undetected_bonus: int
    loss_penalties: dict[str, int]
    auto_objectives: dict[str, str]
    escroc_votes: dict[str, int]
    messages: dict[str, str]
    side_quest: "SideQuestScoring"


@dataclass(frozen=True)
class DoubleFaceTimer:
    switch_min_minutes: int
    switch_max_minutes: int
    start: str
    messages: dict[str, tuple[str, ...]]


@dataclass(frozen=True)
class DroideTimer:
    first_order_min_minute: int
    first_order_max_minute: int
    every_min_minutes: int
    every_max_minutes: int
    orders: tuple[str, ...]
    items: tuple[str, ...] = ()  # tirés au sort pour remplacer {objet} dans un ordre


@dataclass(frozen=True)
class PuppetQuestConfig:
    chance: float
    max_orders: int
    max_length: int
    suggestions: tuple[str, ...]

@dataclass(frozen=True)
class SideQuestsConfig:
    puppet: PuppetQuestConfig

@dataclass(frozen=True)
class SideQuestScoring:
    guess_puppet: int
    puppet_finds_puppeteer: int
    puppeteer_hidden: int
    puppeteer_min_orders: int



@dataclass(frozen=True)
class VoleurTimer:
    window_start_minute: int
    window_end_minute: int
    victim_role_name: str
    victim_objective: str
    accuse_end_minute: int
    wrong_accusation_points: int
    curse_broken_points: int
    curse_offer_count: int
    cursed_role_name: str
    cursed_objective: str
    curses: tuple[str, ...]
    messages: dict[str, str]


@dataclass(frozen=True)
class TimerConfig:
    double_face: DoubleFaceTimer
    droide: DroideTimer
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

    def nonnegative_int(mapping: dict, key: str, label: str) -> int:
        value = _required(mapping, key, label)
        if type(value) is not int or value < 0:
            raise ConfigError(f"{label}.{key} doit être un entier supérieur ou égal à zéro.")
        return value

    def check_range(mapping: dict, minimum: str, maximum: str, label: str) -> tuple[int, int]:
        low = positive_int(mapping, minimum, label)
        high = positive_int(mapping, maximum, label)
        if low > high:
            raise ConfigError(f"{label}.{minimum} doit être inférieur ou égal à {maximum}.")
        return low, high

    def text_list(mapping: dict, key: str, label: str, minimum: int = 1) -> tuple[str, ...]:
        value = _required(mapping, key, label)
        if not isinstance(value, list) or len(value) < minimum or any(not isinstance(item, str) or not item.strip() for item in value):
            raise ConfigError(f"{label}.{key} doit être une liste non vide de textes.")
        return tuple(value)

    df = _mapping(_required(raw_timers, "double_face", "timers"), "timers.double_face")
    df_start = _required(df, "start", "timers.double_face")
    df_messages = _mapping(_required(df, "messages", "timers.double_face"), "timers.double_face.messages")
    if df_start not in ("random", "allie", "imposteur"):
        raise ConfigError("timers.double_face.start doit valoir 'random', 'allie' ou 'imposteur'.")
    df_messages = {k: text_list(df_messages, k, "timers.double_face.messages", 4) for k in ("allie", "imposteur")}
    dro = _mapping(_required(raw_timers, "droide", "timers"), "timers.droide")
    raw_sq = _mapping(_required(root, "side_quests", "configuration"), "side_quests")
    puppet = _mapping(_required(raw_sq, "puppet", "side_quests"), "side_quests.puppet")
    chance = _required(puppet, "chance", "side_quests.puppet")
    if type(chance) not in (int, float) or not 0 <= chance <= 1:
        raise ConfigError("side_quests.puppet.chance doit ?tre un nombre entre 0 et 1.")
    puppet_cfg = PuppetQuestConfig(float(chance), positive_int(puppet, "max_orders", "side_quests.puppet"), positive_int(puppet, "max_length", "side_quests.puppet"), text_list(puppet, "suggestions", "side_quests.puppet"))
    vol = _mapping(_required(raw_timers, "voleur", "timers"), "timers.voleur")
    start_min = nonnegative_int(vol, "window_start_minute", "timers.voleur")
    end_min = positive_int(vol, "window_end_minute", "timers.voleur")
    if start_min >= end_min:
        raise ConfigError("timers.voleur.window_start_minute doit être inférieur à window_end_minute.")
    vol_messages = _mapping(_required(vol, "messages", "timers.voleur"), "timers.voleur.messages")
    if any(not isinstance(vol_messages.get(k), str) or not vol_messages[k].strip() for k in ("window_open", "window_close", "victim", "accuse_right", "accuse_wrong", "cursed")):
        raise ConfigError("timers.voleur.messages doit contenir window_open, window_close et victim.")
    name = _required(vol, "victim_role_name", "timers.voleur")
    objective = _required(vol, "victim_objective", "timers.voleur")
    if not isinstance(name, str) or not name.strip() or not isinstance(objective, str) or not objective.strip():
        raise ConfigError("timers.voleur victim_role_name et victim_objective doivent être des textes non vides.")
    accuse_end = positive_int(vol, "accuse_end_minute", "timers.voleur")
    if accuse_end <= start_min: raise ConfigError("timers.voleur.accuse_end_minute doit être supérieur à window_start_minute.")
    wrong_points = _required(vol, "wrong_accusation_points", "timers.voleur")
    broken_points = _required(vol, "curse_broken_points", "timers.voleur")
    if type(wrong_points) is not int or wrong_points > 0 or type(broken_points) is not int or broken_points > 0:
        raise ConfigError("Les pénalités du voleur doivent être des entiers négatifs ou nuls.")
    curses = text_list(vol, "curses", "timers.voleur")
    offer_count = positive_int(vol, "curse_offer_count", "timers.voleur")
    if offer_count > len(curses): raise ConfigError("curse_offer_count ne peut dépasser le nombre de malédictions.")
    cursed_name = _required(vol, "cursed_role_name", "timers.voleur")
    cursed_objective = _required(vol, "cursed_objective", "timers.voleur")
    if not isinstance(cursed_name, str) or not cursed_name.strip() or not isinstance(cursed_objective, str) or not cursed_objective.strip(): raise ConfigError("Le rôle Maudit doit avoir un nom et un objectif.")
    df_min, df_max = check_range(df, "switch_min_minutes", "switch_max_minutes", "timers.double_face")
    d_first_min, d_first_max = check_range(dro, "first_order_min_minute", "first_order_max_minute", "timers.droide")
    d_every_min, d_every_max = check_range(dro, "every_min_minutes", "every_max_minutes", "timers.droide")
    item_orders = text_list(dro, "item_orders", "timers.droide", 1) if "item_orders" in dro else ()
    items = text_list(dro, "items", "timers.droide", 1) if item_orders else ()
    timers = TimerConfig(
        DoubleFaceTimer(df_min, df_max, df_start, df_messages),
        DroideTimer(d_first_min, d_first_max, d_every_min, d_every_max, text_list(dro, "orders", "timers.droide", 1) + item_orders, items),
        VoleurTimer(start_min, end_min, name, objective, accuse_end, wrong_points, broken_points, offer_count, cursed_name, cursed_objective, curses, dict(vol_messages)),
    )
    raw_scoring = _mapping(_required(root, "scoring", "configuration"), "scoring")
    def role_points(key: str) -> dict[str, int]:
        values = _mapping(_required(raw_scoring, key, "scoring"), f"scoring.{key}")
        if "default" not in values:
            raise ConfigError(f"scoring.{key}.default est obligatoire.")
        if any(r != "default" and (r not in roles or not roles[r].enabled) for r in values):
            raise ConfigError(f"scoring.{key} contient un rôle inconnu ou désactivé.")
        if any(type(v) is not int or v <= 0 for v in values.values()):
            raise ConfigError(f"scoring.{key} doit contenir des points entiers supérieurs à zéro.")
        return dict(values)
    objective_points = role_points("objective_points")
    correct_guess = role_points("correct_guess")
    found_penalty = _required(raw_scoring, "found_penalty", "scoring")
    if type(found_penalty) is not int or found_penalty > 0:
        raise ConfigError("scoring.found_penalty doit être un entier négatif ou nul.")
    bonus = _mapping(_required(raw_scoring, "undetected_bonus", "scoring"), "scoring.undetected_bonus")
    bonus_points = _required(bonus, "points", "scoring.undetected_bonus")
    bonus_roles = _required(bonus, "roles", "scoring.undetected_bonus")
    if type(bonus_points) is not int or bonus_points < 0 or not isinstance(bonus_roles, list) or any(r not in roles or not roles[r].enabled for r in bonus_roles):
        raise ConfigError("scoring.undetected_bonus invalide ou rôle inconnu/désactivé.")
    loss = _mapping(_required(raw_scoring, "loss_penalty", "scoring"), "scoring.loss_penalty")
    loss = {r: v for r, v in loss.items()}
    if any(r not in roles or not roles[r].enabled or type(v) is not int or v > 0 for r, v in loss.items()):
        raise ConfigError("scoring.loss_penalty contient un rôle invalide ou une pénalité positive.")
    auto = _mapping(_required(raw_scoring, "auto_objectives", "scoring"), "scoring.auto_objectives")
    if any(r not in roles or not roles[r].enabled or condition not in ("team_lost", "imposteur_votes") for r, condition in auto.items()):
        raise ConfigError("scoring.auto_objectives contient un rôle ou une condition invalide.")
    escroc_votes = _mapping(_required(raw_scoring, "escroc_votes", "scoring"), "scoring.escroc_votes")
    min_votes = positive_int(escroc_votes, "min_votes", "scoring.escroc_votes")
    base = positive_int(escroc_votes, "base", "scoring.escroc_votes")
    per_extra = nonnegative_int(escroc_votes, "per_extra", "scoring.escroc_votes")
    escroc_votes = {"min_votes": min_votes, "base": base, "per_extra": per_extra}
    messages_raw = {"objective_undeclared": "Objectif non déclaré", **_mapping(_required(raw_scoring, "messages", "scoring"), "scoring.messages")}
    message_keys = ("objective_success", "objective_failed", "objective_undeclared", "correct_guess", "found_penalty", "escroc_votes", "undetected_bonus", "loss_penalty", "wrong_accusation", "curse_kept", "curse_broken")
    if any(not isinstance(messages_raw.get(k), str) or not messages_raw[k].strip() for k in message_keys):
        raise ConfigError("scoring.messages doit fournir un texte non vide pour chaque ligne.")
    sqs = _mapping(_required(raw_scoring, "side_quest", "scoring"), "scoring.side_quest")
    sq_vals = [positive_int(sqs, key, "scoring.side_quest") for key in ("guess_puppet", "puppet_finds_puppeteer", "puppeteer_hidden")]
    min_orders = nonnegative_int(sqs, "puppeteer_min_orders", "scoring.side_quest")
    side_score = SideQuestScoring(*sq_vals, min_orders)
    side_message_keys = ("side_guess_puppet", "side_puppet_found", "side_puppeteer_hidden")
    if any(not isinstance(messages_raw.get(k), str) or not messages_raw[k].strip() for k in side_message_keys):
        raise ConfigError("scoring.messages doit fournir les messages de quête bonus.")
    scoring = ScoringConfig(objective_points, correct_guess, found_penalty, tuple(bonus_roles), bonus_points, loss, dict(auto), escroc_votes, {k: messages_raw[k] for k in (*message_keys, *side_message_keys)}, side_score)
    test_mode = game.get("test_mode", False)
    test_interval_seconds = game.get("test_interval_seconds", 30)
    if type(test_mode) is not bool:
        raise ConfigError("game.test_mode doit être un booléen.")
    if type(test_interval_seconds) is not int or test_interval_seconds <= 0:
        raise ConfigError("game.test_interval_seconds doit être un entier supérieur à zéro.")
    return GameConfig(GameRules(player_count, list(mandatory), unique, test_mode, test_interval_seconds), roles, timers, scoring, SideQuestsConfig(puppet_cfg))


def load_config(path: str | Path) -> GameConfig:
    try:
        with Path(path).open("r", encoding="utf-8") as file:
            data = yaml.safe_load(file)
    except (OSError, yaml.YAMLError) as exc:
        raise ConfigError(f"Impossible de charger la configuration : {exc}") from exc
    return parse_config(data)
