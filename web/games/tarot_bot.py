"""Le joueur automatique du tarot : complète la table ou remplace un absent. Il ne se sert que de ce que son joueur voit."""
from __future__ import annotations

from collections import Counter
from random import choices, random
from time import perf_counter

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
    gone = lambda c: c in seen or c in hand or c in cards
    if friendly and (last or top == r.MONDE or (r.suit(top) == r.TRUMP and all(map(gone, range(top + 1, 22))))):
        return max(play, key=lambda c: (r.value(c), -r.rank(c))) if r.PETIT not in play else r.PETIT
    wins = [c for c in play if r.winner([*cards, c]) == len(cards)]
    worth = sum(map(r.value, cards))
    if wins:
        if last:
            if r.PETIT in wins:
                return r.PETIT
            return max(wins, key=lambda c: (r.value(c), -r.rank(c))) if r.suit(wins[0]) != r.TRUMP else min(wins)
        if r.suit(wins[0]) != r.TRUMP:
            master = [c for c in wins if all(gone(r.card_of(r.suit(c), v)) for v in range(r.rank(c) + 1, 15))]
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


# ── Réfléchir ────────────────────────────────────────────────────────────
# Le robot imagine plusieurs répartitions des cartes qu'il ne voit pas, compatibles avec ce qui s'est passé,
# finit la donne dans chacune avec `choose_card`, et garde la carte qui rapporte le plus en moyenne.
# Mesuré sur les mêmes donnes contre `choose_card` seul : 5 à 10 points de mieux en attaque, 1 à 3 en défense.
WORLDS = 24
CAUTION = 1.0  # il ne quitte la carte de `choose_card` que si l'écart dépasse le hasard des tirages
PATIENCE = .12  # secondes de calcul au plus par carte : le serveur ne fait rien d'autre pendant ce temps


def _limits(tricks, trick) -> tuple[dict[int, set[int]], dict[int, int]]:
    """Ce que les plis ont révélé : couleurs où un joueur n'a plus rien, et plus gros atout qu'il peut avoir."""
    empty: dict[int, set[int]] = {}
    highest: dict[int, int] = {}
    for cards in [*(cards for cards, _ in tricks), trick]:
        asked, top = None, 0
        for uid, card in cards:
            color = r.suit(card)
            if color is None:
                continue
            if asked is None:
                asked = color
            elif color != asked:
                empty.setdefault(uid, set()).add(asked)
                if color != r.TRUMP:
                    empty[uid].add(r.TRUMP)
            if color == r.TRUMP:
                if card < top:
                    highest[uid] = min(highest.get(uid, 22), top)
                top = max(top, card)
    return empty, highest


def _imagine(unknown, room: dict, allowed: dict) -> dict | None:
    """Distribue au hasard les cartes inconnues. `room` : places de chacun, `allowed` : qui peut avoir chaque carte."""
    room, hands = dict(room), {who: [] for who in room}
    for card in sorted(unknown, key=lambda c: (len(allowed[c]), random())):
        open_ = [who for who in allowed[card] if room[who]]
        if not open_:
            return None
        who = choices(open_, [room[w] for w in open_])[0] if len(open_) > 1 else open_[0]
        hands[who].append(card)
        room[who] -= 1
    return hands


def _distinct(hand, legal) -> list[int]:
    """Une seule carte par groupe de voisines équivalentes."""
    out: list[int] = []
    for card in sorted(legal):
        before = out and out[-1]
        if before and card - 1 in legal and r.suit(card) == r.suit(card - 1) and r.value(card) == r.value(card - 1) and card - 1 != r.PETIT:
            continue
        out.append(card)
    return out


def think(hand, trick, legal, me: int, seats, taker: int, partner: int | None, tricks, bid: int, called: int | None = None, dog=(), aside=(), mates=frozenset(), worlds: int | None = None, patience: float = PATIENCE) -> int:
    """La meilleure carte. `partner` : allié du preneur s'il est connu de ce joueur. `dog` : chien montré à tous. `aside` : son écart, s'il l'a fait. `mates` : coéquipiers connus."""
    options, worlds = _distinct(hand, legal), WORLDS if worlds is None else worlds
    if len(options) == 1:
        return options[0]
    size, played = len(seats), {uid for uid, _ in trick}
    seen = [card for cards, _ in tricks for _, card in cards]
    known = {*hand, *seen, *(card for _, card in trick), *aside}
    unknown = [c for c in range(78) if c not in known]
    room = {uid: len(hand) - (uid in played) for uid in seats if uid != me}
    if not aside:
        room["dog"] = r.DOG_SIZE[size]
    empty, highest = _limits(tricks, trick)
    allowed = {}
    for card in unknown:
        color = r.suit(card)
        if card in dog:  # montrée à tous : le preneur l'a gardée ou écartée
            who = [taker] if card <= r.MONDE or r.rank(card) == 14 else [taker, "dog"]
        else:
            who = [uid for uid in room if uid == "dog" or not (color in empty.get(uid, ()) or (color == r.TRUMP and card > highest.get(uid, 22)))]
            if "dog" in who and bid < 3 and (card <= r.MONDE or r.rank(card) == 14 or card == called):
                who.remove("dog")
            if card == called and taker in who and bid < 3:
                who.remove(taker)
        allowed[card] = who
    usual = choose_card(hand, trick, legal, me, taker, mates, size, seen, len(hand), not tricks)
    usual = next((c for c in reversed(options) if c <= usual and r.suit(c) == r.suit(usual)), usual)
    results, tries, done, end = {card: [] for card in options}, 0, 0, perf_counter() + patience
    while done < worlds and tries < worlds * 4 and (not done or perf_counter() < end):
        tries += 1
        drawn = [deal for _ in range(2) if (deal := _imagine(unknown, room, allowed))]
        if not drawn:
            continue
        # Le preneur a pris : parmi deux tirages, celui où il est le plus fort est le plus crédible.
        deal = max(drawn, key=lambda d: sum(c <= r.MONDE for c in d[taker])) if me != taker else drawn[0]
        done += 1
        friend = partner
        if called is not None and friend is None:
            friend = me if called in hand else next((uid for uid, cards in deal.items() if called in cards and uid not in (taker, "dog")), None)
        attack = {taker} | ({friend} if friend is not None else set())
        hidden = aside or deal["dog"]
        for card in options:
            results[card].append(_finish({**{uid: deal[uid] for uid in seats if uid != me}, me: hand}, trick, card, me, seats, taker, attack, tricks, seen, bid, called, hidden))
    sign = 1 if me == taker or me == partner or called in hand else -1

    def better(card: int) -> float:
        """Avance sur la carte habituelle, moins la part due au hasard des tirages."""
        gaps = [sign * (a - b) for a, b in zip(results[card], results[usual])]
        mean = sum(gaps) / done
        return mean - CAUTION * (sum((gap - mean) ** 2 for gap in gaps) / (done - 1) / done) ** .5

    best = max(options, key=better) if done > 1 else usual
    return best if done > 1 and better(best) > 0 else usual


def _finish(hands, trick, card: int, me: int, seats, taker: int, attack: set, tricks, seen, bid: int, called, hidden) -> float:
    """Termine la donne après `card` et donne le résultat de l'attaque."""
    hands = {uid: list(cards) for uid, cards in hands.items()}
    size, trick, tricks, seen = len(seats), list(trick), list(tricks), list(seen)
    sides = {uid: (attack if uid in attack else set(seats) - attack) - {uid} for uid in seats}
    at = seats.index(me)
    while True:
        uid = seats[at]
        if card is None:
            legal = r.legal(hands[uid], [c for _, c in trick], not tricks, called)
            card = choose_card(hands[uid], trick, legal, uid, taker, sides[uid], size, seen, len(hands[uid]), not tricks)
        hands[uid].remove(card)
        trick.append([uid, card])
        card, at = None, (at + 1) % size
        if len(trick) == size:
            winner = trick[r.winner([c for _, c in trick])][0]
            tricks.append((trick, winner))
            seen += [c for _, c in trick]
            trick, at = [], seats.index(winner)
            if not hands[winner]:
                break
    deal = r.count_deal(attack, tricks, "defense" if bid == 4 else "attack", hidden)
    gap = (deal["points"] - r.TARGETS[deal["bouts"]]) / 2
    return gap + max(-15, min(15, gap * 2)) + {"attack": 10, "defense": -10, None: 0}[deal["petit"]]
