"""Les mots français acceptés par le site, et les groupes de lettres qu'on y trouve.

config/mots.txt.gz est fabriqué par scripts/build_words.py. Première ligne : « ion:5120 tra:4300… », le nombre de mots
qui contiennent chaque groupe. Ensuite, un mot par ligne avec ses accents ; « + » marque ceux que le site peut donner en exemple.
"""
from __future__ import annotations

import gzip
import random
import unicodedata
from functools import lru_cache
from pathlib import Path

FILE = Path(__file__).resolve().parents[2] / "config" / "mots.txt.gz"


def plain(text: str) -> str:
    """Un mot tel qu'on le compare : minuscules, sans accent, trait d'union ni apostrophe."""
    text = unicodedata.normalize("NFD", text.lower().replace("œ", "oe").replace("æ", "ae"))
    return "".join(letter for letter in text if "a" <= letter <= "z")


class Dictionary:
    def __init__(self, lines: list[str]) -> None:
        self.groups = {name: int(count) for name, count in (item.split(":") for item in lines[0].split())}
        self.words = {plain(line): line.removeprefix("+") for line in lines[1:]}
        self.shown = [plain(line) for line in lines[1:] if line.startswith("+")]

    def __contains__(self, word: str) -> bool:
        return plain(word) in self.words

    def pick(self, least: int, avoid: list[str]) -> str:
        """Un groupe de lettres présent dans au moins `least` mots, si possible pas vu récemment."""
        known = [name for name, count in self.groups.items() if count >= least] or list(self.groups)
        return random.choice([name for name in known if name not in avoid] or known)

    def examples(self, letters: str, said: list[str], size: int = 3) -> list[str]:
        """Des mots qu'on aurait pu dire, ni trop courts ni trop longs."""
        found = sorted((word for word in self.shown if letters in word and word not in said), key=lambda word: abs(len(word) - 7))[:60]
        return [self.words[word] for word in random.sample(found, min(size, len(found)))]


@lru_cache
def dictionary() -> Dictionary:
    return Dictionary(gzip.decompress(FILE.read_bytes()).decode("utf-8").splitlines())
