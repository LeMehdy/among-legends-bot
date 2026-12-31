"""Jeux proposés par le site."""
from web.games.among_legends import AmongLegends

GAMES = {game.game_id: game for game in (AmongLegends,)}
