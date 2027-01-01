"""Jeux proposés par le site."""
from web.games.among_legends import AmongLegends
from web.games.bombe import BombParty
from web.games.bravery import UltimateBravery
from web.games.classement import BlindRanking
from web.games.connais import KnowMe
from web.games.dessin import Sketch
from web.games.imposteur import WordImpostor
from web.games.quiz import Quiz
from web.games.tarot import Tarot
from web.games.wavelength import Wavelength

GAMES = {game.game_id: game for game in (AmongLegends, WordImpostor, UltimateBravery, Wavelength, BlindRanking, BombParty, KnowMe, Quiz, Sketch, Tarot)}
