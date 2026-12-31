"""Sauvegarde et restauration d'une partie en cours, sous forme de données JSON."""
from dataclasses import asdict

from . import events as event_types
from .config import GameConfig
from .game import Game, Phase, Player

VERSION = 1
# Attributs copiés tels quels, puis ceux dont les clés sont des identifiants de joueurs
# (JSON transforme les clés entières en texte : il faut les reconvertir).
PLAIN = ("host_id", "started_at", "_due_index", "_droid_cycle", "_puppeteer_id", "_puppet_id", "_stolen", "_thief_id",
         "_detective_id", "_accused", "_wrong_accusation", "_curse_chosen", "_double_times", "_double_start",
         "_droid_times", "_won", "_host_claims")
BY_PLAYER = ("_puppet_orders", "_side_guesses", "_role_state", "_objectives")
EVENTS = {name: getattr(event_types, name) for name in ("DoubleFaceSwitch", "DroidOrder", "PuppetOrder", "ThiefWindow", "RoleStolen", "CurseCast", "ThiefUnmasked")}


def dump_game(game: Game) -> dict:
    """Décrit toute la partie avec des types compatibles JSON."""
    data = {name: getattr(game, name) for name in (*PLAIN, *BY_PLAYER, "_votes")}
    data.update(version=VERSION, phase=game.phase.name, players=[asdict(p) for p in game.players],
                curse_offer=list(game._curse_offer), timeline=[list(row) for row in game._timeline],
                pending=[{"type": type(event).__name__, **asdict(event)} for event in game.pending])
    return data


def load_game(config: GameConfig, data: dict) -> Game:
    """Reconstruit une partie. Lève une exception si la sauvegarde est incompatible."""
    if data["version"] != VERSION:
        raise ValueError(f"Version de sauvegarde inconnue : {data['version']}")
    game = Game(config, data["host_id"])
    for name in PLAIN:
        setattr(game, name, data[name])
    for name in BY_PLAYER:
        setattr(game, name, {int(uid): value for uid, value in data[name].items()})
    game._votes = {int(voter): {int(uid): role for uid, role in guesses.items()} for voter, guesses in data["_votes"].items()}
    game.phase = Phase[data["phase"]]
    game.players = [Player(**player) for player in data["players"]]
    game._curse_offer = tuple(data["curse_offer"])
    game._timeline = [tuple(row) for row in data["timeline"]]
    game.pending = [EVENTS[item["type"]](**{key: value for key, value in item.items() if key != "type"}) for item in data["pending"]]
    unknown = {p.role_id for p in game.players} - set(config.roles) - {None, "vole", "maudit"}
    if unknown:
        raise ValueError(f"Rôles absents de la configuration : {', '.join(sorted(unknown))}")
    return game
