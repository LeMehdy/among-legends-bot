"""API publique du moteur de jeu, sans dépendance Discord."""

from .config import ConfigError, GameConfig, GameRules, RoleDef, TimerConfig, load_config, parse_config
from .game import Game, GameError, Phase, Player
from .events import DoubleFaceSwitch, DroidOrder, PuppetOrder, RoleStolen, ThiefWindow

__all__ = ["ConfigError", "GameConfig", "GameRules", "RoleDef", "TimerConfig", "load_config", "parse_config",
           "Game", "GameError", "Phase", "Player", "DoubleFaceSwitch", "DroidOrder", "PuppetOrder", "RoleStolen", "ThiefWindow"]
