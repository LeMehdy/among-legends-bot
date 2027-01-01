"""Le joueur automatique du tarot : complète la table ou remplace un absent. Il ne se sert que de ce que son joueur voit."""
from __future__ import annotations

from collections import Counter

from web.games import tarot_rules as r

# Force minimale de la main pour chaque contrat, selon le nombre de joueurs.
NEEDED = {3: (60, 74, 98, 116), 4: (43, 54, 71, 86), 5: (33, 44, 60, 72)}


def strength(hand) -> float:
    trumps, suits = [c for c in hand if r.suit(c) == r.TRUMP], Counter(r.suit(c) for c in hand if not r.is_trump(c))
    points = 2.0 * len(trumps) + 2 * sum(c > 15 for c in trumps) + (10 if r.MONDE in hand else 0) + (8 if r.EXCUSE in hand else 0)
    if r.PETIT in hand:
        points += {1: 0, 2: 0, 3: 0, 4: 4, 5: 7}.get(len(trumps), 9)
    for color in range(4):
        cards = {r.rank(c) for c in hand if r.suit(c) == color}
        points += 6 * (14 in cards) + 3 * (13 in cards) + 2 * (12 in cards) + (11 in cards) + 4 * ({13, 14} <= cards)
        points += {0: 5, 1: 3}.get(suits[color], max(0, suits[color] - 4) * 3)
    return points


def choose_bid(hand, size: int, highest: int) -> int:
    """Le contrat choisi, ou 0 pour passer."""
    force = strength(hand)
    wanted = sum(force >= need for need in NEEDED[size])
    return wanted if wanted > highest else 0


def choose_call(hand) -> int:
    """Le roi d'une couleur courte qu'on n'a pas, de préférence avec la dame."""
    options = [c for c in r.callable_cards(hand) if c not in hand]
    length = lambda c: sum(r.suit(x) == r.suit(c) for x in hand)
    return max(options, key=lambda c: (length(c) > 0, c - 1 in hand, length(c)))


def choose_discard(cards, count: int, called: int | None = None) -> list[int]:
    """Se faire des coupes : on vide les couleurs courtes sans roi, et on met les dames à l'abri."""
    plain, trumps = r.discardable(cards, count)
    if len(plain) <= count:
        return [*plain, *sorted(trumps)[:count - len(plain)]]
    groups = {color: [c for c in plain if r.suit(c) == color] for color in range(4)}
    kings = {r.suit(c) for c in cards if not r.is_trump(c) and r.rank(c) == 14}
    out: list[int] = []
    for color in sorted(groups, key=lambda s: (s in kings, called is not None and r.suit(called) == s, len(groups[s]), -sum(map(r.value, groups[s])))):
        group = sorted(groups[color], key=r.value, reverse=True)
        room = count - len(out)
        out += group[:room]
        if len(out) == count:
            break
    return out


def choose_card(hand, trick, legal, me: int, taker: int, mates: set[int], size: int, seen, left: int, first: bool) -> int:
    """`trick` : [[joueur, carte]…]. `mates` : coéquipiers connus de ce joueur. `seen` : cartes déjà tombées. `left` : cartes encore en main."""
    if len(legal) == 1:
        return legal[0]
    play = [c for c in legal if c != r.EXCUSE]
    cheap = lambda c: (r.value(c), r.suit(c) == r.TRUMP, r.rank(c))
    safe_petit = lambda cards: [c for c in cards if c != r.PETIT] or cards
    if r.EXCUSE in legal and left <= 3:  # elle ne doit pas rester pour le dernier pli
        return r.EXCUSE
    cards = [card for _, card in trick]
    if r.led(cards) is None:
        return _lead(hand, play, me == taker or taker in mates, me == taker, seen, cheap)
    asked, best, last = r.led(cards), r.winner(cards), len(trick) == size - 1
    friendly, top = trick[best][0] in mates, cards[best]
    fallen = set(seen) | set(hand) | set(cards)
    boss = top == r.MONDE or (r.suit(top) == r.TRUMP and all(t in fallen for t in range(top + 1, 22)))
    if friendly and (last or boss):
        return max(play, key=lambda c: (r.value(c), -r.rank(c))) if r.PETIT not in play else r.PETIT
    wins = [c for c in play if r.winner([*cards, c]) == len(cards)]
    worth = sum(map(r.value, cards))
    if wins:
        if last:
            if r.PETIT in wins:
                return r.PETIT
            return max(wins, key=lambda c: (r.value(c), -r.rank(c))) if r.suit(wins[0]) != r.TRUMP else min(wins)
        if r.suit(wins[0]) != r.TRUMP:
            master = [c for c in wins if all(r.card_of(r.suit(c), v) in fallen for v in range(r.rank(c) + 1, 15))]
            early = sum(r.suit(c) == asked for c in seen) <= size
            if master and early:
                return max(master)
        else:
            return min(safe_petit(wins)) if worth < 12 else max(wins) if worth > 20 else min(safe_petit(wins))
    low = min(safe_petit(play), key=cheap)
    if r.EXCUSE in legal and r.value(low) > 3:
        return r.EXCUSE
    if r.EXCUSE in legal and r.suit(low) == r.TRUMP and low > 14 and not wins:
        return r.EXCUSE
    return low


def _lead(hand, play, attacking: bool, taker: bool, seen, cheap) -> int:
    trumps = sorted(c for c in play if r.suit(c) == r.TRUMP)
    plain = [c for c in play if r.suit(c) != r.TRUMP]
    if not plain:
        return next((c for c in trumps if c != r.PETIT), trumps[0]) if not (trumps and trumps[-1] == r.MONDE) else trumps[-1]
    if taker and len(trumps) >= 7 and (strong := [c for c in trumps if c != r.PETIT]):
        return strong[len(strong) // 2]  # il fait tomber les atouts
    length = Counter(r.suit(c) for c in plain)
    opened = Counter(r.suit(c) for c in seen if r.suit(c) not in (None, r.TRUMP))
    masters = [c for c in plain if r.rank(c) == 14 and opened[r.suit(c)] == 0 and length[r.suit(c)] <= 4]
    if masters and not taker:
        return masters[0]
    color = max(length, key=lambda s: (length[s] if attacking else length[s] + opened[s] * .5, -s))
    return min((c for c in plain if r.suit(c) == color), key=cheap)
