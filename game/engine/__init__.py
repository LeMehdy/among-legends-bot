"""API publique du moteur de jeu, sans dépendance Discord."""

from .config import ConfigError, GameConfig, GameRules, RoleDef, load_config, parse_config
from .game import Game, GameError, Phase, Player

__all__ = ["ConfigError", "GameConfig", "GameRules", "RoleDef", "load_config", "parse_config",
           "Game", "GameError", "Phase", "Player"]
