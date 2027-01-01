"""Tarot à 3, 4 ou 5, avec les règles de la fédération. Des robots tiennent les places vides et celles des absents."""
from __future__ import annotations

import random
from typing import Any

from web.games import records, tarot_bot, tarot_rules as rules
from web.rooms import ActionError, PartyGame, action, field, together

ROBOTS = ("Robot Rex", "Robot Filou", "Robot Moka", "Robot Pixel")
ROUNDS = {"1": "Chacun distribue 1 fois", "2": "Chacun distribue 2 fois", "3": "Chacun distribue 3 fois", "0": "Sans fin"}
TABLES = {3: "À 3", 4: "À 4", 5: "À 5, avec l'appel au roi"}
MOVES = ("bid", "call", "dog", "play")  # phases où l'on attend un joueur précis
THINK, LOOK, DEAL = 1.0, 2.0, 3.0  # secondes : un robot réfléchit, un pli reste visible, les cartes sont distribuées
SLOW = 75  # secondes sans jouer, après quoi la table peut faire jouer un robot à la place du joueur


class Tarot(PartyGame):
    game_id, game_name = "tarot", "Tarot"
    MAX_PLAYERS = 5
    LABELS = {"lobby": "Lobby", "bid": "Les enchères", "call": "L'appel au roi", "dog": "Le chien", "play": "On joue", "result": "Les comptes", "over": "Classement final"}
    WAIT = {"result": 45}
    SAVED = ("size", "rounds", "limit", "names", "seats", "dealer", "turn", "hands", "dog", "bids", "bid", "taker", "called", "partner", "shown_partner", "aside", "fresh", "slam", "shown", "trick", "tricks", "act_at", "news", "result", "takes", "made", "ends", "slams", "last")
    KEPT = ("size", "rounds")

    def __init__(self, storage):
        super().__init__(storage)
        self.size, self.rounds = 4, "1"
        self.limit = 0  # donnes prévues, 0 sans fin
        self.names: dict[int, str] = {}
        self.seats: list[int] = []  # joueurs de la donne, dans l'ordre du jeu, même s'ils sont partis depuis
        self.dealer = self.turn = 0
        self.hands: dict[int, list[int]] = {}
        self.dog: list[int] = []
        self.bids: dict[int, int] = {}  # 0 : passe
        self.bid, self.taker = 0, 0
        self.called: int | None = None
        self.partner: int | None = None
        self.shown_partner = False
        self.aside: list[int] = []
        self.fresh: list[int] = []  # cartes venues du chien, signalées au preneur
        self.slam = False
        self.shown: dict[int, list] = {}  # poignées montrées : [niveau, cartes]
        self.trick: list[list[int]] = []
        self.tricks: list[list] = []  # [[[joueur, carte]…], gagnant]
        self.act_at = 0.0
        self.news = ""
        self.result: list[dict] = []  # les comptes de la donne, dans une liste pour survivre au passage en JSON
        self.takes: dict[int, int] = {}
        self.made: dict[int, int] = {}
        self.ends: dict[int, int] = {}  # petits au bout gagnés par son camp
        self.slams: dict[int, int] = {}
        self.last: dict[int, int] = {}  # points de la dernière donne
        self._unsaved = False

    @classmethod
    async def setup(cls, storage):
        await records.setup(storage)

    # ── Écrans ───────────────────────────────────────────────────────────
    def view(self, user_id, now):
        view = {"phase": self.LABELS[self.phase], "intro": self._intro(user_id), "calm": True, "elapsed": None, "players": [{"id": uid, "name": name, "tags": self._tags(uid)} for uid, name in self.players],
                "size": self.MAX_PLAYERS, "cards": [], "actions": self._actions(user_id), "tarot": self._table(user_id, now)}
        if self.phase == "over":
            view["scores"] = [{"name": name, "total": self.total.get(uid, 0), "detail": self._detail(uid), "lines": []} for uid, name in self._ranking()]
            view["table"], view["notes"] = None, []
        return view

    def _tags(self, user_id):
        tags = ["Hôte"] if user_id == self.host_id else ["Robot"] if user_id < 0 else []
        points = self.total.get(user_id, 0)
        return [*tags, f"{points} point{'s' if abs(points) > 1 else ''}"] if self.number else tags

    def _detail(self, uid: int) -> str:
        takes, made = self.takes.get(uid, 0), self.made.get(uid, 0)
        return f"{made} contrat{'s' if made > 1 else ''} réussi{'s' if made > 1 else ''} sur {takes}" if takes else "N'a jamais pris"

    def _intro(self, user_id):
        if self.phase == "lobby":
            return "Le vrai tarot, de 3 à 5. S'il manque du monde, des robots s'assoient à table."
        if self.phase == "over":
            return self._champions()
        return None if self._joined(user_id) else "Tu regardes cette partie. Tu pourras t'asseoir à la prochaine donne."

    def _side(self, uid: int) -> str:
        return "attack" if uid in (self.taker, self.partner) else "defense"

    def _table(self, user_id: int, now: float) -> dict[str, Any] | None:
        if self.phase in ("lobby", "over"):
            return None
        seated, step, ended = user_id in self.seats, self.phase, self.phase == "result"
        start = self.seats.index(user_id) if seated else 0
        order = self.seats[start:] + self.seats[:start]
        played = {uid for uid, _ in self.trick}
        knows_partner = self.shown_partner or ended or user_id == self.partner
        won = [taken for _, taken in self.tricks]
        mine = seated and step in MOVES and user_id == self.turn
        hand = rules.sort_hand(self.hands.get(user_id, [])) if seated else []
        keep = len(self.dog) if self.bid in (1, 2) else 0
        plain, trumps = rules.discardable(hand, keep) if mine and step == "dog" and keep else ([], [])
        contract = rules.BIDS.get(self.bid)
        return {"step": step, "deal": self.number, "deals": self.limit, "mine": mine, "me": user_id if seated else None, "turn": self.turn if step in MOVES else None,
                "waits": self.names.get(self.turn), "hand": hand, "fresh": self.fresh if step == "dog" and user_id == self.taker else [],
                "legal": self._legal() if mine and step == "play" else [], "firm": plain, "spare": trumps, "keep": keep,
                "seats": [{"id": uid, "name": self.names[uid], "cards": len(self.hands.get(uid, [])), "tricks": won.count(uid), "dealer": uid == self.dealer, "robot": self._auto(uid), "total": self.total.get(uid, 0),
                           "bid": rules.BIDS.get(self.bids[uid], "Passe") if uid in self.bids else None, "taker": bool(self.bid) and uid == self.taker and step != "bid", "ally": uid == self.partner and knows_partner,
                           "handful": [rules.HANDFUL_NAMES[self.shown[uid][0]], self.shown[uid][1] if len(self.tricks) < 2 or ended else []] if uid in self.shown else None} for uid in order],
                "trick": self.trick, "best": self.trick[rules.winner([c for _, c in self.trick])][0] if self.trick else None, "full": len(self.trick) == len(self.seats), "previous": self.tricks[-1][0] if self.tricks and len(self.trick) < len(self.seats) else [],
                "dog": self.dog if (step == "dog" and keep) or ended else [], "hidden": len(self.dog) if step in ("bid", "call") or (self.bid > 2 and not ended) else 0,
                "contract": contract, "slam": self.slam, "called": self.called, "called_name": rules.name(self.called) if self.called is not None else None,
                "camp": None if not seated or step != "play" else "taker" if user_id == self.taker else "ally" if user_id == self.partner else "defense",
                "bids": [[n, name] for n, name in rules.BIDS.items() if n > self.bid] if mine and step == "bid" else [], "calls": rules.callable_cards(hand) if mine and step == "call" else [],
                "handful": self._handful(user_id), "news": self.news, "played": user_id in played, "result": self.result[0] if ended and self.result else None, "own": ["bid", "call", "discard", "play", "handful"]}

    def summary(self):
        humans = [name for uid, name in self.players if uid > 0]
        return {**super().summary(), "players": humans, "open": self._between_rounds and len(humans) < self.MAX_PLAYERS}

    # ── Actions proposées ────────────────────────────────────────────────
    def _legal(self) -> list[int]:
        fresh = len(self.trick) == len(self.seats)
        return rules.legal(self.hands[self.turn], [] if fresh else [card for _, card in self.trick], not self.tricks, self.called)

    def _handful(self, uid: int) -> list | None:
        """Poignée que ce joueur peut encore montrer : avant sa première carte."""
        if self.phase != "play" or self.tricks or uid not in self.seats or uid in self.shown or uid in {who for who, _ in self.trick}:
            return None
        level = rules.handful(self.hands[uid], len(self.seats))
        return None if level is None else [rules.HANDFUL_NAMES[level], rules.HANDFUL_POINTS[level], rules.handful_cards(self.hands[uid], len(self.seats), level)]

    def _actions(self, user_id):
        host, out = user_id == self.host_id, []
        if not self._joined(user_id):
            return [action("join", "Rejoindre la table", kind="primary")] if self.summary()["open"] else []
        humans = sum(uid > 0 for uid in self.people())
        if self.phase == "lobby" and host:
            sizes = [size for size in TABLES if size >= humans]
            out.append(action("start", "Distribuer les cartes", kind="primary", note="Les places vides sont tenues par des robots." if humans < 5 else None, fields=[
                field("size", "Quelle table ?", [(str(size), TABLES[size]) for size in sizes], str(max(self.size, sizes[0]))), field("rounds", "Combien de donnes ?", list(ROUNDS.items()), self.rounds)]))
        elif self.phase == "result" and (host or self.stalled):
            out.append(action("next", "Classement final" if self._finished_deals() else "Donne suivante", kind="primary"))
        mine = self.phase in MOVES and user_id == self.turn
        if mine and self.phase == "bid":
            out.append(action("bid", "Annoncer", fields=[field("bid", "Contrat", [("0", "Passe"), *((str(n), name) for n, name in rules.BIDS.items() if n > self.bid)])]))
        elif mine and self.phase == "call":
            out.append(action("call", "Appeler", fields=[field("card", "Carte appelée", [(str(c), rules.name(c)) for c in rules.callable_cards(self.hands[user_id])])]))
        elif mine and self.phase == "dog":
            out.append(action("discard", "Écarter", fields=[field("cards", "Cartes écartées", max=40, optional=True), field("slam", "Chelem", [("no", "Non"), ("yes", "Chelem annoncé")], "no")]))
        elif mine and self.phase == "play":
            out.append(action("play", "Jouer", fields=[field("card", "Carte", [(str(c), rules.name(c)) for c in self._legal()])]))
        if self._handful(user_id):
            out.append(action("handful", "Montrer ma poignée"))
        if self.phase in MOVES and self.stalled and not mine:
            out.append(action("nudge", f"Faire jouer un robot pour {self.names[self.turn]}", note=f"{self.names[self.turn]} réfléchit depuis un moment."))
        if self.phase != "over":
            out.append(action("leave", "Quitter la table", confirm=None if self._between_rounds else "Un robot finira la donne à ta place. Quitter ?"))
        if host and self.phase not in ("lobby", "over"):
            out.append(action("finish", "Terminer la partie", kind="danger", confirm="Afficher le classement final ? La donne en cours ne comptera pas."))
        if host and self.phase == "lobby":
            out.append(action("cancel", "Annuler la partie", kind="danger", confirm="Annuler la partie et fermer le salon ?"))
        return out + self._host_actions(user_id)

    # ── La donne ─────────────────────────────────────────────────────────
    async def _do_start(self, user_id, name, values, now):
        self.size, self.rounds = int(values["size"]), values["rounds"]
        for uid in self.people():
            if uid > 0 and uid != user_id:
                self.tell(uid, "🃏 Le tarot commence", "Les cartes sont distribuées, viens voir ton jeu.", now)
        self._seat()
        self.limit = int(self.rounds) * len(self.players)
        self._deal(now)

    def _seat(self) -> None:
        """Les joueurs présents, puis des robots jusqu'à la taille voulue."""
        humans = [p for p in self.players if p[0] > 0]
        robots = [p for p in self.players if p[0] < 0]
        robots += [[uid, ROBOTS[-uid - 1]] for uid in (-1, -2, -3, -4) if uid not in [p[0] for p in robots]]
        wanted = [*humans, *robots[:max(0, max(self.size, 3) - len(humans))]]
        kept = [p for p in self.players if p in wanted]
        self.players = [*kept, *(p for p in wanted if p not in kept)]

    def _deal(self, now: float, again: str = "") -> None:
        self._seat()
        self.seats, self.names = self.people(), {uid: name for uid, name in self.players}
        size = len(self.seats)
        self.dealer = self.seats[(self.seats.index(self.dealer) + 1) % size] if self.dealer in self.seats else random.choice(self.seats)
        self.number += 1
        while True:
            pack = random.sample(range(78), 78)
            count = rules.HAND_SIZE[size]
            self.hands = {uid: pack[i * count:(i + 1) * count] for i, uid in enumerate(self.seats)}
            if not any(rules.lonely_petit(hand) for hand in self.hands.values()):
                break  # Petit seul sans autre atout : la donne est annulée et refaite
        self.dog = pack[size * count:]
        self.bids, self.bid, self.taker, self.called, self.partner, self.shown_partner, self.aside, self.fresh, self.slam = {}, 0, 0, None, None, False, [], [], False
        self.shown, self.trick, self.tricks, self.result, self.news = {}, [], [], [], again
        self.turn = self._after(self.dealer)
        self._go("bid", now, DEAL)

    def _after(self, uid: int) -> int:
        return self.seats[(self.seats.index(uid) + 1) % len(self.seats)]

    def _go(self, phase: str, now: float, pause: float = THINK) -> None:
        """Passe à une étape ou au joueur suivant ; un robot attend `pause` avant d'agir."""
        self._step(phase, now)
        self.act_at = now + pause

    async def _do_bid(self, user_id, name, values, now):
        self._bid(int(values["bid"]), now)

    def _bid(self, bid: int, now: float) -> None:
        uid = self.turn
        self.bids[uid] = bid
        self.news = f"{self.names[uid]} passe." if not bid else f"{self.names[uid]} annonce : {rules.BIDS[bid]}."
        if bid:
            self.bid, self.taker = bid, uid
        if len(self.bids) < len(self.seats) and bid < 4:
            self.turn = self._after(uid)
            return self._go("bid", now)
        if not self.bid:
            self.number -= 1
            return self._deal(now, "Tout le monde a passé : on redistribue.")
        self.turn = self.taker
        self.takes[self.taker] = self.takes.get(self.taker, 0) + 1
        self.news = f"{self.names[self.taker]} prend avec : {rules.BIDS[self.bid]}."
        if len(self.seats) == 5:
            return self._go("call", now, LOOK)
        self._open_dog(now)

    async def _do_call(self, user_id, name, values, now):
        self._call(int(values["card"]), now)

    def _call(self, card: int, now: float) -> None:
        self.called = card
        self.partner = next((uid for uid, hand in self.hands.items() if card in hand and uid != self.taker), None)
        self.news = f"{self.names[self.taker]} appelle {rules.name(card)}."
        self._open_dog(now)

    def _open_dog(self, now: float) -> None:
        if self.bid < 3:
            self.hands[self.taker] += self.dog
            self.fresh = list(self.dog)
        else:
            self.aside = list(self.dog)
        self._go("dog", now, 4.0 if self.bid < 3 else LOOK)

    async def _do_discard(self, user_id, name, values, now):
        try:
            cards = [int(part) for part in values["cards"].split(",") if part]
        except ValueError:
            raise ActionError("Choisis les cartes à écarter.") from None
        self._discard(cards, values["slam"] == "yes", now)

    def _discard(self, cards: list[int], slam: bool, now: float) -> None:
        if self.bid < 3:
            if error := rules.discard_error(self.hands[self.taker], cards, len(self.dog)):
                raise ActionError(error)
            self.hands[self.taker] = [c for c in self.hands[self.taker] if c not in cards]
            self.aside = cards
        self.slam, self.fresh = slam, []
        taker, trumps = self.names[self.taker], [rules.name(c) for c in cards if rules.is_trump(c)]
        self.news = f"{taker} annonce le chelem !" if slam else f"{taker} a dû écarter {together(trumps)}." if trumps else f"{taker} a fait son écart." if self.bid < 3 else "Le chien reste caché."
        self.turn = self.taker if slam else self._after(self.dealer)
        self._go("play", now, LOOK)

    async def _do_handful(self, user_id, name, values, now):
        self._show(user_id)

    def _show(self, uid: int) -> None:
        level = rules.handful(self.hands[uid], len(self.seats))
        self.shown[uid] = [level, rules.handful_cards(self.hands[uid], len(self.seats), level)]
        self.news = f"{self.names[uid]} montre une {rules.HANDFUL_NAMES[level].lower()}."

    async def _do_play(self, user_id, name, values, now):
        self._play(int(values["card"]), now)

    def _play(self, card: int, now: float) -> None:
        uid = self.turn
        if len(self.trick) == len(self.seats):
            self.trick = []
        self.hands[uid].remove(card)
        self.trick.append([uid, card])
        self.news = ""
        if card == self.called and uid == self.partner:
            self.shown_partner = True
            self.news = f"{self.names[uid]} joue avec {self.names[self.taker]} !"
        if len(self.trick) < len(self.seats):
            self.turn = self._after(uid)
            return self._go("play", now)
        self.turn = self.trick[rules.winner([c for _, c in self.trick])][0]
        self.tricks.append([self.trick, self.turn])
        self._go("play", now, LOOK + THINK)

    def _count(self, now: float) -> None:
        attack = {self.taker} | ({self.partner} if self.partner is not None else set())
        deal = rules.count_deal(attack, self.tricks, "defense" if self.bid == 4 else "attack", self.aside)
        prize = sum(rules.HANDFUL_POINTS[level] for level, _ in self.shown.values())
        score = rules.score(len(self.seats), self.bid, deal, self.partner is not None, prize, self.slam)
        self.last = {uid: score["taker"] if uid == self.taker else score["partner"] if uid == self.partner else -score["each"] for uid in self.seats}
        self._count_points(self.last)
        if score["won"]:
            self.made[self.taker] = self.made.get(self.taker, 0) + 1
        for uid in self.seats:
            self.ends[uid] = self.ends.get(uid, 0) + (deal["petit"] == self._side(uid))
            self.slams[uid] = self.slams.get(uid, 0) + (deal["slam"] == self._side(uid))
        half = lambda n: f"{n // 2}{',5' if n % 2 else ''}"
        pair = self.names[self.taker] + (f" et {self.names[self.partner]}" if self.partner is not None else "")
        bouts = {0: "sans bout", 1: "avec 1 bout"}.get(deal["bouts"], f"avec {deal['bouts']} bouts")
        self.result = [{"won": score["won"], "title": f"{pair} {'réussi' if score['won'] else 'chute'}{('ssent' if score['won'] else 'nt') if self.partner is not None else ('t' if score['won'] else '')}", "points": half(deal["points"]), "target": score["target"] // 2, "bouts": bouts,
                        "contract": rules.BIDS[self.bid], "lines": score["lines"], "each": score["each"], "aside": rules.sort_hand(self.aside), "kept": "Le chien" if self.bid > 2 else "L'écart",
                        "gains": [[self.names[uid], self.last[uid], self.total[uid], self._side(uid) == "attack"] for uid in sorted(self.seats, key=lambda uid: -self.last[uid])]}]
        self.news, self.trick = "", []
        self._go("result", now)

    def _finished_deals(self) -> bool:
        return bool(self.limit) and self.number >= self.limit

    async def _do_next(self, user_id, name, values, now):
        if self._finished_deals():
            self._end(now)
            return await self.settle(now)
        self._deal(now)

    # ── Robots et absents ────────────────────────────────────────────────
    def _auto(self, uid: int) -> bool:
        return uid < 0 or uid in self.absent or not self._joined(uid)

    async def _do_nudge(self, user_id, name, values, now):
        self._robot(now)

    def _mates(self, uid: int) -> set[int]:
        """Coéquipiers que ce joueur connaît vraiment."""
        attack = {self.taker, self.partner} - {None}
        if uid in attack and (self.shown_partner or uid == self.partner):
            return attack - {uid}
        if uid == self.taker or (len(self.seats) == 5 and not self.shown_partner):
            return set()
        return set(self.seats) - attack - {uid}

    def _robot(self, now: float) -> None:
        uid, size = self.turn, len(self.seats)
        hand = self.hands[uid]
        if self.phase == "bid":
            return self._bid(tarot_bot.choose_bid(hand, size, self.bid), now)
        if self.phase == "call":
            return self._call(tarot_bot.choose_call(hand), now)
        if self.phase == "dog":
            return self._discard(tarot_bot.choose_discard(hand, len(self.dog), self.called) if self.bid < 3 else [], False, now)
        trick = [] if len(self.trick) == size else self.trick
        if uid < 0 and self._handful(uid):
            self._show(uid)
        open_dog = self.bid < 3  # le chien a été montré, puis remplacé par l'écart que seul le preneur connaît
        partner = self.partner if self.shown_partner or uid == self.partner else None
        card = tarot_bot.think(hand, trick, self._legal(), uid, self.seats, self.taker, partner, self.tricks, self.bid, self.called, self.dog if open_dog else (), self.aside if open_dog and uid == self.taker else (), self._mates(uid))
        self._play(card, now)

    def tick(self, now):
        if self.phase not in MOVES:
            return super().tick(now)
        full = len(self.trick) == len(self.seats)
        if self.phase == "play" and full and not any(self.hands.values()):
            if now - self.step_at < LOOK:
                return False
            self._count(now)
            return True
        if self._auto(self.turn) and now >= self.act_at:
            self._robot(now)
            return True
        if not self.stalled and now - self.step_at >= SLOW:
            self.stalled = True
            return True
        return False

    # ── Entrées, sorties et fin ──────────────────────────────────────────
    async def _do_join(self, user_id, name, values, now):
        robots = [p for p in self.players if p[0] < 0]
        if robots and not self.test:  # le nouveau prend la place d'un robot, avec des points à zéro
            self.players[self.players.index(robots[-1])] = [user_id, name]
        else:
            self.players.append([user_id, name])

    async def _do_finish(self, user_id, name, values, now):
        if self.phase in MOVES:  # la donne en cours ne compte pas
            self.number -= 1
            if self.phase != "bid":
                self.takes[self.taker] -= 1
        self._end(now)
        await self.settle(now)

    def _end(self, now: float) -> None:
        humans = [uid for uid in self.people() if uid > 0]
        self._unsaved = not self.test and len(humans) > 1 and self.number > 0  # seul contre des robots, ça ne compte pas
        self._step("over", now)

    async def settle(self, now):
        if not self._unsaved:
            return
        self._unsaved = False
        best = max(self.total.get(uid, 0) for uid in self.people())
        rows = [{"user_id": uid, "name": name, "points": self.total.get(uid, 0), "won": self.total.get(uid, 0) == best, "detail": self._detail(uid),
                 "stats": {"Contrats pris": self.takes.get(uid, 0), "Contrats réussis": self.made.get(uid, 0), "Petits au bout": self.ends.get(uid, 0), "Chelems": self.slams.get(uid, 0)}} for uid, name in self.players if uid > 0]
        await records.save(self.storage, self.game_id, now, f"{self.number} donne{'s' if self.number > 1 else ''} à {len(self.seats)}", rows)

    def add_simulated_players(self):
        self.players += [[-i, ROBOTS[i - 1]] for i in range(1, 4)]

    @classmethod
    async def score_page(cls, storage, user_id):
        return await records.score_page(storage, cls, user_id)

    @classmethod
    async def player_page(cls, storage, user_id):
        return await records.player_page(storage, cls, user_id)
