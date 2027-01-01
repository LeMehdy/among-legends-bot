"""Règles du tarot à 3, 4 et 5 joueurs, sans rien savoir du site. Les points de cartes sont comptés en demi-points.

Une carte est un nombre : 0 l'Excuse, 1 à 21 les atouts, puis 14 cartes par couleur (as à roi) à partir de 22.
"""
from __future__ import annotations

from math import ceil

EXCUSE, PETIT, MONDE, TRUMP = 0, 1, 21, 4  # TRUMP : « couleur » des atouts, après les quatre vraies
SUITS = ("pique", "cœur", "carreau", "trèfle")
RANKS = {1: "As", 11: "Valet", 12: "Cavalier", 13: "Dame", 14: "Roi"}
BOUTS = (EXCUSE, PETIT, MONDE)
TARGETS = {0: 112, 1: 102, 2: 82, 3: 72}  # 56, 51, 41 et 36 points
HAND_SIZE, DOG_SIZE = {3: 24, 4: 18, 5: 15}, {3: 6, 4: 6, 5: 3}
BIDS = {1: "Petite", 2: "Garde", 3: "Garde sans", 4: "Garde contre"}
TIMES = {1: 1, 2: 2, 3: 4, 4: 6}
HANDFULS = {3: (13, 15, 18), 4: (10, 13, 15), 5: (8, 10, 13)}
HANDFUL_NAMES, HANDFUL_POINTS = ("Poignée", "Double poignée", "Triple poignée"), (20, 30, 40)


# Tables : les robots posent ces questions des milliers de fois par carte jouée.
_SUIT = [None if card == EXCUSE else TRUMP if card <= MONDE else (card - 22) // 14 for card in range(78)]
_RANK = [card if card <= MONDE else (card - 22) % 14 + 1 for card in range(78)]
_VALUE = [9 if card in BOUTS else 1 if card <= MONDE else {14: 9, 13: 7, 12: 5, 11: 3}.get(_RANK[card], 1) for card in range(78)]


def suit(card: int) -> int | None:
    return _SUIT[card]


def rank(card: int) -> int:
    return _RANK[card]


def card_of(color: int, value: int) -> int:
    return 21 + 14 * color + value


def is_trump(card: int) -> bool:
    return card <= MONDE


def name(card: int) -> str:
    if card == EXCUSE:
        return "l'Excuse"
    if is_trump(card):
        return {PETIT: "le Petit"}.get(card, f"le {card} d'atout")
    value = RANKS.get(rank(card), str(rank(card)))
    article = "la " if rank(card) == 13 else "l'" if rank(card) == 1 else "le "
    return f"{article}{value.lower()} de {SUITS[suit(card)]}"


def value(card: int) -> int:
    """Valeur en demi-points : 9 pour un bout ou un roi, 7, 5, 3, et 1 pour les autres."""
    return _VALUE[card]


def sort_hand(cards) -> list[int]:
    """Comme on tient ses cartes : noires et rouges alternées, puis les atouts à droite, Excuse au bout."""
    place = {0: 0, 1: 1, 3: 2, 2: 3, TRUMP: 4}
    return sorted(cards, key=lambda c: (5, 0) if c == EXCUSE else (place[suit(c)], rank(c)))


def lonely_petit(cards) -> bool:
    return [c for c in cards if is_trump(c)] == [PETIT]


# ── Le pli ───────────────────────────────────────────────────────────────
def led(cards) -> int | None:
    """Couleur demandée. L'Excuse n'en demande pas : la carte suivante décide."""
    return next((suit(c) for c in cards if c != EXCUSE), None)


def legal(hand, trick, first: bool = False, called: int | None = None) -> list[int]:
    """Cartes jouables. `trick` : cartes déjà posées. `first` : premier pli, où la couleur appelée ne s'entame pas, sauf avec la carte appelée."""
    asked = led(trick)
    if asked is None:
        if first and called is not None and not trick:
            allowed = [c for c in hand if suit(c) != suit(called) or c == called]
            return allowed or list(hand)
        return list(hand)
    free = [c for c in hand if c == EXCUSE]
    if asked != TRUMP and (same := [c for c in hand if suit(c) == asked]):
        return same + free
    trumps = [c for c in hand if suit(c) == TRUMP]
    if trumps:
        best = max((c for c in trick if suit(c) == TRUMP), default=0)
        return ([c for c in trumps if c > best] or trumps) + free
    return list(hand)


def winner(cards) -> int:
    """Position de la carte qui remporte le pli."""
    asked = led(cards)
    strength = [-1 if c == EXCUSE else 100 + c if suit(c) == TRUMP else rank(c) if suit(c) == asked else 0 for c in cards]
    return strength.index(max(strength))


# ── Le chien ─────────────────────────────────────────────────────────────
def discardable(cards, count: int) -> tuple[list[int], list[int]]:
    """Cartes qu'on peut écarter, et atouts permis seulement parce qu'il n'y a pas assez d'autres cartes."""
    plain = [c for c in cards if not is_trump(c) and rank(c) != 14]
    return plain, [] if len(plain) >= count else [c for c in cards if is_trump(c) and c not in BOUTS]


def discard_error(cards, chosen, count: int) -> str | None:
    if len(set(chosen)) != count or not set(chosen) <= set(cards):
        return f"Choisis exactement {count} cartes."
    plain, trumps = discardable(cards, count)
    if any(c not in plain and c not in trumps for c in chosen):
        return "On n'écarte ni roi, ni bout, ni atout quand on a d'autres cartes."
    if trumps and sum(c in trumps for c in chosen) > count - len(plain):
        return "Écarte d'abord toutes les cartes qui ne sont pas des atouts."
    return None


def callable_cards(hand) -> list[int]:
    """À cinq : un roi. Avec les quatre rois en main, une dame, et ainsi de suite."""
    for value_ in (14, 13, 12, 11):
        cards = [card_of(color, value_) for color in range(4)]
        if not set(cards) <= set(hand):
            return cards
    return cards


def handful(hand, size: int) -> int | None:
    """Plus grosse poignée possible : 0, 1, 2, ou None."""
    count = sum(is_trump(c) for c in hand)
    return max((i for i, need in enumerate(HANDFULS[size]) if count >= need), default=None)


def handful_cards(hand, size: int, level: int) -> list[int]:
    """Atouts montrés : les plus forts. L'Excuse ne sort que s'il le faut, car elle dit qu'on n'en cache aucun autre."""
    trumps = sorted((c for c in hand if is_trump(c) and c != EXCUSE), reverse=True)
    need = HANDFULS[size][level]
    return trumps[:need] if len(trumps) >= need else [*trumps, EXCUSE]


# ── Les comptes ──────────────────────────────────────────────────────────
def count_deal(attack: set[int], tricks, dog_side: str, aside) -> dict:
    """Résultat d'une donne. `tricks` : plis dans l'ordre, chacun ([[joueur, carte], …], gagnant).

    `dog_side` : camp qui reçoit `aside` (l'écart, ou le chien en garde sans et en garde contre).
    """
    points, bouts, won = {"attack": 0, "defense": 0}, 0, {"attack": 0, "defense": 0}
    side = lambda uid: "attack" if uid in attack else "defense"
    other = {"attack": "defense", "defense": "attack"}
    points[dog_side] += sum(map(value, aside))
    bouts += sum(c in BOUTS for c in aside) if dog_side == "attack" else 0
    petit = None
    for i, (cards, taken_by) in enumerate(tricks):
        last, camp = i == len(tricks) - 1, side(taken_by)
        sweep = last and won[camp] == 0 and won[other[camp]] == i  # l'autre camp avait tout gagné jusque-là
        excuse = next((uid for uid, card in cards if card == EXCUSE), None)
        if sweep and excuse is not None and side(excuse) == other[camp]:
            camp = other[camp]  # chelem : l'Excuse gardée pour la fin gagne le dernier pli
        won[camp] += 1
        for uid, card in cards:
            if card != EXCUSE:
                points[camp] += value(card)
                bouts += card in BOUTS and camp == "attack"
                continue
            home = side(uid)
            if last and won[home] != len(tricks):
                keeper = other[home]  # jouée au dernier pli, elle change de camp
            else:
                keeper = home
            points[keeper] += value(card)
            bouts += keeper == "attack"
            if keeper != camp:  # celui qui garde l'Excuse rend une petite carte
                points[keeper] -= 1
                points[camp] += 1
        if any(card == PETIT for _, card in cards):
            petit = camp if last else ("waits", camp, i)
    if isinstance(petit, tuple):  # avant-dernier pli : ne compte que si le chelem se finit avec l'Excuse
        _, camp, i = petit
        sealed = i == len(tricks) - 2 and won[camp] == len(tricks) and any(card == EXCUSE and side(uid) == camp for uid, card in tricks[-1][0])
        petit = camp if sealed else None
    return {"points": points["attack"], "bouts": bouts, "petit": petit, "tricks": won, "slam": next((camp for camp, n in won.items() if n == len(tricks)), None)}


def score(size: int, bid: int, deal: dict, partner: bool, handful_points: int = 0, announced: bool = False) -> dict:
    """Ce que gagne ou perd chaque défenseur (`each`, vu du preneur), et les parts du preneur et de son allié."""
    target = TARGETS[deal["bouts"]]
    won = deal["points"] >= target
    gap = ceil(abs(deal["points"] - target) / 2)  # le demi-point va au camp qui gagne la donne
    sign, times = 1 if won else -1, TIMES[bid]
    lines = [["Contrat", sign * 25 * times], ["Écart de points", sign * gap * times]]
    if deal["petit"]:
        lines.append(["Petit au bout", (10 if deal["petit"] == "attack" else -10) * times])
    if handful_points:
        lines.append(["Poignée", sign * handful_points])
    if deal["slam"] == "attack":
        lines.append(["Chelem annoncé" if announced else "Chelem", 400 if announced else 200])
    elif announced:
        lines.append(["Chelem annoncé et raté", -200])
    elif deal["slam"] == "defense":
        lines.append(["Aucun pli pour l'attaque", -200])
    each = sum(points for _, points in lines)
    defenders = size - 1 - partner
    return {"won": won, "target": target, "gap": gap, "lines": lines, "each": each, "taker": each * (defenders - partner), "partner": each if partner else 0}
