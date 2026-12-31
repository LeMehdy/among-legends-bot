"""API publique du moteur de jeu, sans dépendance Discord."""

from .config import ConfigError, GameConfig, GameRules, RoleDef, TimerConfig, ScoringConfig, PuppetQuestConfig, SideQuestsConfig, SideQuestScoring, load_config, parse_config
from .game import Game, GameError, Phase, Player
from .results import GameResults, PlayerResult, ScoreLine
from .events import Accusation, CurseCast, DoubleFaceSwitch, DroidOrder, PuppetOrder, RoleStolen, ThiefUnmasked, ThiefWindow
from .snapshot import dump_game, load_game

__all__ = ["ConfigError", "GameConfig", "GameRules", "RoleDef", "TimerConfig", "ScoringConfig", "PuppetQuestConfig", "SideQuestsConfig", "SideQuestScoring", "GameResults", "PlayerResult", "ScoreLine", "load_config", "parse_config",
           "Accusation", "CurseCast", "Game", "GameError", "Phase", "Player", "DoubleFaceSwitch", "DroidOrder", "PuppetOrder", "RoleStolen", "ThiefUnmasked", "ThiefWindow", "dump_game", "load_game"]
