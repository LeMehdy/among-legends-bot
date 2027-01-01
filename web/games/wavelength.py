"""Wavelength : un joueur voit où se cache la cible entre deux extrêmes et donne un indice, les autres y amènent le curseur."""
from __future__ import annotations

import logging
import math
import random
from pathlib import Path
from typing import Any

import yaml

from web.rooms import ActionError, PartyGame, action, field

LOGGER = logging.getLogger(__name__)
CARDS = Path(__file__).resolve().parents[2] / "config" / "wavelength.yaml"
TEAMS, TOGETHER = "teams", "together"
MODES = {TEAMS: "Deux équipes", TOGETHER: "Tous ensemble"}
TEAM_NAMES = ("Croquettes", "Papouilles")
TEAMS_MIN = 4
GOAL = 10  # points d'équipe pour gagner
TOGETHER_ROUNDS = 7
# Écart maximal avec le centre de la cible, sur une échelle de 0 à 100, et points gagnés.
ZONES = ((2.5, 4), (7.5, 3), (12.5, 2))
BET_POINTS = 1
MAX_CLUE = 60
HOLD_SECONDS = 0.7  # tant qu'un joueur bouge le curseur, personne ne le lui prend
VERDICTS = {4: "En plein dans le mille !", 3: "Tout près !", 2: "Dans la zone !", 0: "Raté !"}


def load_cards() -> dict[str, list[list[str]]]:
    raw = yaml.safe_load(CARDS.read_text(encoding="utf-8"))
    return {name: [card.split(" / ") for card in cards] for name, cards in raw.items()}


def dial_points(value: float, target: float) -> int:
    return next((points for reach, points in ZONES if abs(value - target) <= reach), 0)


class Wavelength(PartyGame):
    game_id = "wavelength"
    game_name = "Wavelength"
    MAX_PLAYERS = 10
    LABELS = {"lobby": "Lobby", "clue": "Indice", "dial": "Curseur", "bet": "Pari", "result": "Révélation", "over": "Terminé"}
    WAIT = {"clue": 150, "dial": 180, "bet": 60, "result": 60}
    SAVED = ("mode", "packs", "sides", "seats", "led", "turn", "psychic", "card", "swapped", "target", "clue", "value", "bet", "gains", "match", "played", "used", "holder")
    KEPT = ("mode", "packs", "sides", "used")

    def __init__(self, storage) -> None:
        super().__init__(storage)
        self.mode, self.packs = TEAMS, list(load_cards())
        self.sides: dict[int, int] = {}  # équipe de chaque joueur
        self.seats: list[int] = []  # joueurs de la manche en cours
        self.led: dict[int, int] = {}  # nombre de fois où chacun a donné l'indice
        self.turn = random.randrange(2)  # équipe qui tient le curseur
        self.psychic = 0
        self.card: list[str] = ["", ""]
        self.swapped = False
        self.target, self.value = 50.0, 50.0
        self.clue, self.bet = "", ""
        self.gains = [0, 0]  # points de la manche, par équipe
        self.match = [0, 0]  # points de la partie en cours, par équipe
        self.played = 0  # manches de la partie en cours
        self.used: list[str] = []
        self.holder, self._held_at = 0, 0.0

    @classmethod
    def create(cls, host_id, host_name, storage):
        room = super().create(host_id, host_name, storage)
        room.sides[host_id] = 0
        return room

    @classmethod
    async def setup(cls, storage):
        async with storage._lock:
            await storage._db.execute("CREATE TABLE IF NOT EXISTS wavelength_rounds(id INTEGER PRIMARY KEY, played_at REAL NOT NULL, mode TEXT NOT NULL, card TEXT NOT NULL, clue TEXT NOT NULL, target REAL NOT NULL, value REAL NOT NULL, dial_points INTEGER NOT NULL)")
            await storage._db.execute("CREATE TABLE IF NOT EXISTS wavelength_players(round_id INTEGER NOT NULL, user_id INTEGER NOT NULL, name TEXT NOT NULL, part TEXT NOT NULL, points INTEGER NOT NULL, PRIMARY KEY(round_id,user_id))")
            await storage._db.commit()

    # ── Équipes ──────────────────────────────────────────────────────────
    def _members(self, side: int) -> list[int]:
        return [uid for uid, _ in self.players if self.sides[uid] == side]

    @property
    def _in_teams(self) -> bool:
        return self.mode == TEAMS and len(self.seats) >= TEAMS_MIN

    def _moves(self, user_id: int) -> bool:
        """Peut bouger le curseur : l'équipe qui joue, sauf celui qui connaît la cible."""
        return user_id in self.seats and user_id != self.psychic and (not self._in_teams or self.sides[user_id] == self.turn)

    @property
    def _winner(self) -> int | None:
        """Équipe qui a gagné la partie en cours. À égalité, on continue."""
        return self.match.index(max(self.match)) if self._in_teams and max(self.match) >= GOAL and self.match[0] != self.match[1] else None

    @property
    def _match_done(self) -> bool:
        return self._winner is not None or (not self._in_teams and self.played >= TOGETHER_ROUNDS)

    # ── Écrans ───────────────────────────────────────────────────────────
    def view(self, user_id, now):
        view = {"phase": self.LABELS[self.phase], "intro": self._intro(user_id), "headline": self._headline(user_id), "calm": True, "elapsed": None, "players": self._players(), "size": self.MAX_PLAYERS,
                "cards": [], "actions": self._actions(user_id), "dial": self._dial(user_id), "board": self._team_board()}
        if self.phase == "over":
            view["scores"] = [{"name": name, "total": self.total.get(uid, 0), "detail": f"{self.led.get(uid, 0)} indice{'s' if self.led.get(uid, 0) > 1 else ''} donné{'s' if self.led.get(uid, 0) > 1 else ''}", "lines": []} for uid, name in self._ranking()]
            view["table"], view["notes"] = None, []
        return view

    def _intro(self, user_id: int) -> str:
        psychic = self._name(self.psychic)
        if self.phase == "lobby":
            return "Une cible se cache entre deux extrêmes. Un joueur la voit et donne un indice, les autres y amènent le curseur."
        if self.phase == "clue":
            return "Trouve quelque chose qui se situe pile à cet endroit entre les deux extrêmes." if user_id == self.psychic else f"{psychic} voit la cible et cherche un indice."
        if self.phase == "dial":
            return "Regarde-les faire, sans rien dire !" if user_id == self.psychic else "Fais glisser le chien. Tout le monde le voit bouger en direct." if self._moves(user_id) else f"Les {TEAM_NAMES[self.turn]} placent le curseur. Votre pari arrive juste après."
        if self.phase == "bet":
            return f"Les {TEAM_NAMES[1 - self.turn]} parient : la cible est-elle à gauche ou à droite du curseur ?"
        if self.phase == "result":
            return "Partie finie ! Une autre ?" if self._match_done else "La cible est dévoilée."
        return "Partie terminée. Voici le classement final. L'hôte peut relancer une partie avec tout le monde."

    def _headline(self, user_id: int) -> str | None:
        if self.phase == "clue" and user_id == self.psychic:
            return "C'est toi qui donnes l'indice !"
        if self.phase == "dial" and self._moves(user_id):
            return "À vous de placer le curseur !"
        if self.phase == "bet" and user_id in self.seats and self.sides[user_id] != self.turn:
            return "Gauche ou droite ?"
        return None

    def _players(self):
        rows = []
        for uid, name in self.players:
            tags = self._tags(uid)
            if self.mode == TEAMS and len(self.players) >= TEAMS_MIN:
                tags.append(TEAM_NAMES[self.sides[uid]])
            if self.phase in ("clue", "dial", "bet") and uid == self.psychic:
                tags.append("Donne l'indice")
            rows.append({"id": uid, "name": name, "tags": tags})
        return rows

    def _team_board(self):
        if not self.seats or self.phase == "over":
            return None
        if not self._in_teams:
            return {"title": f"Manche {min(self.played + (self.phase != 'result'), TOGETHER_ROUNDS)} sur {TOGETHER_ROUNDS}", "label": "Équipe", "head": ["Points"], "rows": [{"name": "La meute", "active": False, "out": None, "cells": [f"{self.match[0]} sur {4 * TOGETHER_ROUNDS}"]}]}
        return {"title": f"Premiers à {GOAL} points", "label": "Équipe", "head": ["Points"], "rows": [{"name": name, "active": side == self.turn and self.phase != "result", "out": None, "cells": [str(self.match[side])]} for side, name in enumerate(TEAM_NAMES)]}

    def _dial(self, user_id: int) -> dict[str, Any] | None:
        """Tout ce que dessine le cadran. La cible n'est envoyée qu'à celui qui donne l'indice, puis à tous à la fin."""
        if self.phase in ("lobby", "over"):
            return None
        shown = self.phase == "result"
        return {"round": self.number, "left": self.card[0], "right": self.card[1], "value": self.value, "target": self.target if shown or user_id == self.psychic else None, "zones": [list(zone) for zone in ZONES],
                "clue": self.clue, "author": self._name(self.psychic), "by": self._name(self.holder) if self.holder else None, "team": self.turn if self._in_teams else None,
                "can_move": self.phase == "dial" and self._moves(user_id), "moving": self.phase == "dial", "verdict": self._verdict() if shown else None}

    def _verdict(self) -> dict[str, Any]:
        points = dial_points(self.value, self.target)
        lines = []
        if self._in_teams:
            lines = [f"Les {TEAM_NAMES[side]} marquent {gain} point{'s' if gain > 1 else ''}." for side, gain in enumerate(self.gains) if gain] or ["Personne ne marque."]
            if self._winner is not None:
                lines.append(f"Les {TEAM_NAMES[self._winner]} gagnent la partie, {max(self.match)} à {min(self.match)} !")
        elif self._match_done:
            total = self.match[0]
            lines = [f"{total} points sur {4 * TOGETHER_ROUNDS}. " + ("Vous lisez dans les pensées !" if total >= 22 else "Belle meute !" if total >= 15 else "Peut mieux faire !" if total >= 8 else "Vous vous connaissez vraiment ?")]
        return {"points": points, "title": VERDICTS[points], "text": " ".join(lines)}

    # ── Actions proposées ────────────────────────────────────────────────
    def _actions(self, user_id):
        host, seated, out = user_id == self.host_id, user_id in self.seats, []
        if not self._joined(user_id):
            return [action("join", "Rejoindre la partie", kind="primary")] if self.summary()["open"] else []
        if self._between_rounds:
            start = "Lancer la partie" if self.phase == "lobby" else "Nouvelle partie" if self._match_done else "Manche suivante"
            if host and (self.phase == "lobby" or self._match_done):
                packs = load_cards()
                options = [(key, name) for key, name in MODES.items() if key != TEAMS or len(self.players) >= TEAMS_MIN]
                out.append(action("start", start, kind="primary", ready=len(self.players) > 1, fields=[field("mode", "Mode", options, self.mode if len(options) > 1 else TOGETHER), field("packs", "Cartes", [(name, name) for name in packs], [p for p in self.packs if p in packs], multiple=True)],
                                  note=None if len(options) > 1 else "Il faut au moins 2 joueurs." if len(self.players) < 2 else f"Le mode Deux équipes demande {TEAMS_MIN} joueurs."))
            elif host or self.stalled:
                out.append(action("next", start, kind="primary"))
            if self.mode == TEAMS and len(self.players) >= TEAMS_MIN:
                out.append(action("switch", f"Passer chez les {TEAM_NAMES[1 - self.sides[user_id]]}"))
            out.append(action("leave", "Quitter le salon"))
        if self.phase == "clue" and user_id == self.psychic:
            out.append(action("clue", "Donner cet indice", kind="primary", note="Pas de nombre, et n'utilise pas les mots de la carte.", fields=[field("text", "Ton indice", max=MAX_CLUE)]))
            if not self.swapped:
                out.append(action("swap", "Changer de carte (1 fois)"))
        if self.phase == "dial" and (self._moves(user_id) or (seated and self.stalled)):
            out.append(action("lock", "Valider la position", kind="primary", confirm="Tout le monde est d'accord ? Le curseur ne bougera plus."))
        if self.phase == "bet" and seated and self.sides[user_id] != self.turn:
            out += [action("left", "⬅ Plus à gauche", kind="primary"), action("right", "Plus à droite ➡", kind="primary")]
        if self.stalled and seated and self.phase in ("clue", "bet"):
            out.append(action("skip", "Passer cette manche" if self.phase == "clue" else "Dévoiler sans pari", confirm="On continue sans attendre ?"))
        if host and self.phase == "result":
            out.append(action("finish", "Terminer et voir le classement", confirm="Afficher le classement final et arrêter là ?"))
        if host and self.phase not in ("result", "over"):
            out.append(action("cancel", "Annuler la partie", kind="danger", confirm="Annuler la partie et fermer le salon ?"))
        return out + self._host_actions(user_id)

    def _awaited(self):
        return {"clue": [self.psychic], "dial": [uid for uid in self.seats if self._moves(uid)], "bet": [uid for uid in self.seats if self.sides[uid] != self.turn]}.get(self.phase, [])

    # ── Déroulé ──────────────────────────────────────────────────────────
    async def _do_join(self, user_id, name, values, now):
        self.sides[user_id] = int(len(self._members(0)) > len(self._members(1)))
        await super()._do_join(user_id, name, values, now)

    async def _do_switch(self, user_id, name, values, now):
        self.sides[user_id] = 1 - self.sides[user_id]

    async def _do_start(self, user_id, name, values, now):
        self._need_two_teams(values["mode"])
        self.mode, self.packs = values["mode"], values["packs"]
        self.match, self.played = [0, 0], 0
        self._deal(now)

    async def _do_next(self, user_id, name, values, now):
        self._need_two_teams(self.mode)
        if self._match_done:
            self.match, self.played = [0, 0], 0
        self._deal(now)

    def _need_two_teams(self, mode: str) -> None:
        if len(self.players) < 2:
            raise ActionError("Il faut au moins 2 joueurs.")
        if mode == TEAMS and len(self.players) >= TEAMS_MIN and min(len(self._members(0)), len(self._members(1))) < 2:
            raise ActionError("Il faut au moins 2 joueurs dans chaque équipe.")

    def _deal(self, now: float) -> None:
        teams = self._in_teams
        self.seats = [uid for uid, _ in self.players]
        if teams != self._in_teams:  # on est passé sous 4 joueurs, ou repassé au-dessus : les points ne se comparent plus
            self.match, self.played = [0, 0], 0
        if self._in_teams:
            self.turn = 1 - self.turn
        able = [uid for uid in self.seats if not self._in_teams or self.sides[uid] == self.turn]
        self.psychic = min(able, key=lambda uid: (self.led.get(uid, 0), random.random()))
        self.led[self.psychic] = self.led.get(self.psychic, 0) + 1
        self._draw_card()
        self.target, self.value = round(random.uniform(3, 97), 2), 50.0
        self.clue, self.bet, self.swapped, self.gains, self.holder = "", "", False, [0, 0], 0
        self.number += 1
        self._step("clue", now)
        self.tell(self.psychic, "🎯 À toi", "Tu vois la cible : donne un indice sur le site.", now)

    def _draw_card(self) -> None:
        packs = load_cards()
        cards = [card for name in self.packs for card in packs.get(name, ())] or [card for pack in packs.values() for card in pack]
        fresh = [card for card in cards if " / ".join(card) not in self.used]
        if not fresh:
            self.used, fresh = [], cards
        self.card = random.choice(fresh)
        self.used.append(" / ".join(self.card))

    async def _do_swap(self, user_id, name, values, now):
        self.swapped = True
        self._draw_card()

    async def _do_clue(self, user_id, name, values, now):
        self.clue = values["text"][:MAX_CLUE]
        self._step("dial", now)

    def live(self, user_id, value, now):
        if self.phase != "dial" or not self._moves(user_id) or isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            return None
        if self.holder not in (0, user_id) and now - self._held_at < HOLD_SECONDS:
            return None
        self.holder, self._held_at = user_id, now
        self.value = round(min(100.0, max(0.0, value)), 2)
        return {"round": self.number, "value": self.value, "by": self._name(user_id)}

    async def _do_lock(self, user_id, name, values, now):
        if self._in_teams:
            self._step("bet", now)
        else:
            await self._reveal(now)

    async def _do_left(self, user_id, name, values, now):
        self.bet = "left"
        await self._reveal(now)

    async def _do_right(self, user_id, name, values, now):
        self.bet = "right"
        await self._reveal(now)

    async def _do_skip(self, user_id, name, values, now):
        if self.phase == "bet":
            await self._reveal(now)
        else:
            self.turn = 1 - self.turn if self._in_teams else self.turn  # la même équipe rejoue, avec quelqu'un d'autre
            self._deal(now)

    async def _reveal(self, now):
        points = dial_points(self.value, self.target)
        self.gains = [0, 0]
        self.gains[self.turn if self._in_teams else 0] = points
        # En plein dans le mille, le pari ne rapporte rien.
        if self.bet and points != ZONES[0][1] and (self.target < self.value) == (self.bet == "left"):
            self.gains[1 - self.turn] = BET_POINTS
        self.match = [total + gain for total, gain in zip(self.match, self.gains)]
        self.played += 1
        earned = {uid: self.gains[self.sides[uid] if self._in_teams else 0] for uid in self.seats}
        self._count_points(earned)
        self._step("result", now)
        if not self.test:
            try:
                await self._record(points, earned, now)
            except Exception:
                LOGGER.exception("Manche de Wavelength non enregistrée")

    async def _record(self, points: int, earned: dict[int, int], now: float) -> None:
        async with self.storage._lock:
            row = await self.storage._db.execute("INSERT INTO wavelength_rounds(played_at,mode,card,clue,target,value,dial_points) VALUES(?,?,?,?,?,?,?)", (now, TEAMS if self._in_teams else TOGETHER, " / ".join(self.card), self.clue, self.target, self.value, points))
            await self.storage._db.executemany("INSERT INTO wavelength_players VALUES(?,?,?,?,?)", [(row.lastrowid, uid, self._name(uid), "psychic" if uid == self.psychic else "dial" if self._moves(uid) else "bet", gain) for uid, gain in earned.items()])
            await self.storage._db.commit()

    # ── Parties de test ──────────────────────────────────────────────────
    def add_simulated_players(self):
        for number in range(1, 5):
            self.players.append([-number, f"Robot {number}"])
            self.sides[-number] = number % 2

    def test_actions(self, user_id, now):
        waiting = (self.phase == "clue" and self.psychic < 0) or (self.phase == "dial" and any(self._moves(uid) for uid in self.seats if uid < 0)) or (self.phase == "bet" and any(self.sides[uid] != self.turn for uid in self.seats if uid < 0))
        return [action("robots", "Faire jouer les robots", note="Ils donnent un indice, placent le curseur au hasard ou parient.")] if waiting else []

    async def act_test(self, user_id, action_id, data, now):
        if not self.test or action_id not in {a["id"] for a in self.test_actions(user_id, now)}:
            return await super().act_test(user_id, action_id, data, now)
        if self.phase == "clue":
            await self._do_clue(self.psychic, "", {"text": f"Indice de robot, vers {round(self.target)} sur 100"}, now)
        elif self.phase == "dial":
            self.holder = next(uid for uid in self.seats if uid < 0 and self._moves(uid))
            self.value = round(min(100.0, max(0.0, random.gauss(self.target, 9))), 2)
        else:
            self.bet = random.choice(("left", "right"))
            await self._reveal(now)

    # ── Pages des scores et des profils ──────────────────────────────────
    @classmethod
    async def score_page(cls, storage, user_id: int) -> dict[str, Any]:
        db = storage._db
        rows = await (await db.execute("SELECT user_id,MAX(name) name,SUM(points) points,COUNT(*) games,SUM(points>0) wins FROM wavelength_players GROUP BY user_id ORDER BY points DESC,name COLLATE NOCASE LIMIT 50")).fetchall()
        history = []
        for item in await (await db.execute("SELECT * FROM wavelength_rounds ORDER BY id DESC LIMIT 12")).fetchall():
            players = await (await db.execute("SELECT * FROM wavelength_players WHERE round_id=? ORDER BY points DESC,name", (item["id"],))).fetchall()
            history.append({"date": item["played_at"] * 1000, "won": item["dial_points"] > 0, "title": f"{item['card']} : « {item['clue']} »", "players": [{"name": p["name"], "role": {"psychic": "indice", "dial": "curseur", "bet": "pari"}[p["part"]], "points": p["points"]} for p in players]})
        return {"game": cls.game_name, "season": "Classement", "unit": "Manches", "board": [{**dict(row), "me": row["user_id"] == user_id} for row in rows], "history": history}

    @classmethod
    async def player_page(cls, storage, user_id: int) -> dict[str, Any]:
        rows = await (await storage._db.execute("SELECT p.*,r.played_at,r.card,r.dial_points,ABS(r.target-r.value) gap FROM wavelength_players p JOIN wavelength_rounds r ON r.id=p.round_id WHERE p.user_id=? ORDER BY r.id DESC", (user_id,))).fetchall()
        clues = [row for row in rows if row["part"] == "psychic"]
        stats = [] if not rows else [["Manches", str(len(rows))], ["Points", str(sum(row["points"] for row in rows))], ["Dans le mille", str(sum(row["part"] != "bet" and row["dial_points"] == 4 for row in rows))], ["Indices donnés", str(len(clues))],
                                     ["Indices réussis", f"{sum(row['dial_points'] > 0 for row in clues)}/{len(clues)}"], ["Écart moyen de tes indices", f"{sum(row['gap'] for row in clues) / len(clues):.0f} sur 100" if clues else "–"]]
        history = [{"date": row["played_at"] * 1000, "won": row["points"] > 0, "role": row["card"], "points": row["points"]} for row in rows[:8]]
        return {"game": cls.game_name, "stats": stats, "roles": [], "history": history, "badges": [], "count": len(rows)}
