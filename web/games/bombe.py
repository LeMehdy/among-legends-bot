"""Bomb Party : trouve un mot qui contient les lettres imposées, et la bombe passe au joueur suivant."""
from __future__ import annotations

import logging
import random
from typing import Any

from web.games.words import dictionary, plain
from web.rooms import ActionError, PartyGame, action, check_action, field

LOGGER = logging.getLogger(__name__)
# Niveau : libellé, nombre de mots qui contiennent les lettres, durée d'une bombe, temps garanti quand on la reçoit.
LEVELS = {"calme": ("Tranquille", 5000, (17, 32), 9), "normal": ("Normal", 1500, (12, 25), 7), "chaud": ("Ça chauffe", 300, (8, 18), 5)}
LIVES = 3
MAX_LIVES = LIVES + 1
BONUS = "abcdefghijlmnopqrstuv"  # toutes ces lettres dans tes mots : une vie en plus
BOOM_SECONDS = 4
ABSENT_SECONDS = 3  # la bombe d'un joueur parti explose tout de suite
MAX_WORD = 30


class BombParty(PartyGame):
    game_id = "bombe"
    game_name = "Bomb Party"
    MAX_PLAYERS = 10
    LABELS = {"lobby": "Lobby", "play": "La bombe tourne", "boom": "Boum !", "result": "Fin de manche", "over": "Terminé"}
    WAIT = {"result": 60}
    SAVED = ("level", "seats", "lives", "letters", "recent", "turn", "turns", "lit_at", "ends_at", "said", "last", "alphabet", "miss", "examples", "out", "counts", "longest", "points", "wins")
    KEPT = ("level",)

    def __init__(self, storage) -> None:
        super().__init__(storage)
        self.level = "normal"
        self.seats: list[int] = []  # joueurs de la manche, dans l'ordre du cercle
        self.lives: dict[int, int] = {}
        self.letters = ""
        self.recent: list[str] = []
        self.turn, self.turns = 0, 0  # joueur qui a la bombe, et nombre de fois où elle a changé de mains
        self.lit_at, self.ends_at = 0.0, 0.0
        self.said: list[str] = []
        self.last: dict[int, str] = {}  # dernier mot de chacun
        self.alphabet: dict[int, str] = {}  # lettres bonus déjà utilisées
        self.miss: list = [0, "", ""]  # numéro, mot refusé, raison
        self.examples: list[str] = []
        self.out: list[int] = []  # éliminés, du premier au dernier
        self.counts: dict[int, int] = {}
        self.longest: dict[int, str] = {}
        self.points: dict[int, int] = {}
        self.wins: dict[int, int] = {}
        self._unsaved = False

    @classmethod
    async def setup(cls, storage):
        dictionary()  # une seconde de lecture, au démarrage plutôt qu'en pleine partie
        async with storage._lock:
            await storage._db.execute("CREATE TABLE IF NOT EXISTS bombe_rounds(id INTEGER PRIMARY KEY, played_at REAL NOT NULL, level TEXT NOT NULL)")
            await storage._db.execute("CREATE TABLE IF NOT EXISTS bombe_players(round_id INTEGER NOT NULL, user_id INTEGER NOT NULL, name TEXT NOT NULL, points INTEGER NOT NULL, words INTEGER NOT NULL, longest TEXT NOT NULL, won INTEGER NOT NULL, PRIMARY KEY(round_id,user_id))")
            await storage._db.commit()

    @classmethod
    def load(cls, data, storage):
        room = super().load(data, storage)
        if room.phase == "play":
            room.ends_at = 0.0  # le site a redémarré : la bombe repart avec du temps
        return room

    # ── Écrans ───────────────────────────────────────────────────────────
    def view(self, user_id, now):
        view = {"phase": self.LABELS[self.phase], "intro": self._intro(user_id), "calm": True, "elapsed": None, "players": self._players(), "size": self.MAX_PLAYERS, "cards": [],
                "actions": self._actions(user_id), "bomb": self._bomb(user_id, now)}
        if self.phase == "over":
            view["scores"] = [{"name": name, "total": self.total.get(uid, 0), "detail": f"{self.wins.get(uid, 0)} manche{'s' if self.wins.get(uid, 0) > 1 else ''} gagnée{'s' if self.wins.get(uid, 0) > 1 else ''}", "lines": []} for uid, name in self._ranking()]
            view["table"], view["notes"] = None, []
        return view

    def _intro(self, user_id: int) -> str:
        if self.phase == "lobby":
            return "Trouve un mot qui contient les lettres de la bombe avant qu'elle explose. Le dernier en vie gagne."
        if self.phase in ("play", "boom"):
            return "Tu regardes cette manche. Tu pourras jouer la suivante." if user_id not in self.seats else "Tu n'as plus de vie. Regarde qui va craquer !" if user_id in self.out else "Un mot ne sert qu'une fois. Les accents ne comptent pas."
        if self.phase == "result":
            return "La manche est finie."
        return "Partie terminée. L'hôte peut relancer une partie."

    def _players(self):
        return [{"id": uid, "name": name, "tags": self._tags(uid)} for uid, name in self.players]

    def _bomb(self, user_id: int, now: float) -> dict[str, Any] | None:
        if self.phase in ("lobby", "over"):
            return None
        seats = [{"name": self._name(uid), "lives": self.lives[uid], "word": self.last.get(uid, "")} for uid in self.seats]
        data = {"round": self.number, "step": self.phase, "seats": seats}
        if self.phase == "result":
            order = sorted(self.seats, key=lambda uid: -self.points[uid])
            best = max(self.seats, key=lambda uid: len(plain(self.longest.get(uid, ""))))
            return {**data, "title": f"{self._name(order[0])} gagne !", "ranks": [{"name": self._name(uid), "points": self.points[uid], "words": self.counts.get(uid, 0)} for uid in order],
                    "text": f"Le plus long mot : {self.longest[best]}, par {self._name(best)}." if best in self.longest else ""}
        return {**data, "turn": self.turns, "who": self._name(self.turn), "mine": user_id == self.turn and self.phase == "play", "letters": self.letters, "lit": max(0.0, now - self.lit_at), "miss": self.miss, "examples": self.examples if self.phase == "boom" else [],
                "alphabet": [[letter, letter in self.alphabet.get(user_id, "")] for letter in BONUS] if user_id in self._alive() else None, "max": MAX_WORD}

    # ── Actions proposées ────────────────────────────────────────────────
    def _actions(self, user_id):
        host, out = user_id == self.host_id, []
        if not self._joined(user_id):
            return [action("join", "Rejoindre", kind="primary")] if self.summary()["open"] else []
        if self._between_rounds:
            if host:
                out.append(action("start", "Allumer la mèche" if self.phase == "lobby" else "Manche suivante", kind="primary", ready=len(self.players) > 1, note="Il faut au moins 2 joueurs." if len(self.players) < 2 else None, fields=[field("level", "Quel niveau ?", [(key, level[0]) for key, level in LEVELS.items()], self.level)]))
            elif self.phase == "result" and self.stalled:
                out.append(action("next", "Lancer la manche suivante", kind="primary"))
            out.append(action("leave", "Quitter le salon"))
        if self.phase == "play" and user_id == self.turn:
            out.append(action("word", "Envoyer", fields=[field("word", "Ton mot", look="bomb", max=MAX_WORD)]))
        if host and self.phase == "result":
            out.append(action("finish", "Terminer la partie", confirm="Afficher le classement final et arrêter là ?"))
        if host and self.phase not in ("result", "over"):
            out.append(action("cancel", "Annuler la partie", kind="danger", confirm="Annuler la partie et fermer le salon ?"))
        return out + self._host_actions(user_id)

    def live(self, user_id, value, now):
        """Les autres voient le mot s'écrire."""
        if self.phase != "play" or user_id != self.turn or not isinstance(value, str) or len(value) > MAX_WORD:
            return None
        return {"by": self._name(user_id), "turn": self.turns, "text": value}

    # ── Déroulé ──────────────────────────────────────────────────────────
    def _alive(self) -> list[int]:
        return [uid for uid in self.seats if uid not in self.out]

    async def _do_start(self, user_id, name, values, now):
        self.level = values["level"]
        await self._do_next(user_id, name, values, now)

    async def _do_next(self, user_id, name, values, now):
        if len(self.players) < 2:
            raise ActionError("Il faut au moins 2 joueurs. Invite un pote !")
        self.seats = random.sample(self.people(), len(self.players))
        self.lives = dict.fromkeys(self.seats, LIVES)
        self.said, self.out, self.examples, self.last, self.alphabet, self.counts, self.longest, self.points = [], [], [], {}, {}, {}, {}, {}
        self.number += 1
        self._light(now)
        self._give(self.seats[0], now)
        for uid in self.seats:
            self.tell(uid, "💣 La mèche est allumée", "La manche commence sur le site.", now)

    def _light(self, now: float) -> None:
        self.lit_at, self.ends_at = now, now + random.uniform(*LEVELS[self.level][2])

    def _give(self, user_id: int, now: float) -> None:
        """La bombe arrive chez ce joueur, avec de nouvelles lettres."""
        _, least, _, floor = LEVELS[self.level]
        self.turn, self.turns = user_id, self.turns + 1
        self.letters = dictionary().pick(least, self.recent)
        self.recent = [*self.recent[-15:], self.letters]
        self.miss = [self.miss[0], "", ""]
        self.ends_at = now + ABSENT_SECONDS if user_id in self.absent else max(self.ends_at, now + floor)
        self._step("play", now)

    def _next_player(self) -> int:
        at = self.seats.index(self.turn)
        return next(uid for uid in [*self.seats[at + 1:], *self.seats[:at + 1]] if uid not in self.out)

    async def _do_word(self, user_id, name, values, now):
        if self.ends_at and now >= self.ends_at:
            return self._explode(now)
        self._say(user_id, values["word"][:MAX_WORD], now)

    def _say(self, user_id: int, typed: str, now: float) -> None:
        word = plain(typed)
        why = f"Il manque {self.letters.upper()}" if self.letters not in word else "Pas dans le dictionnaire" if word not in dictionary().words else "Déjà dit" if word in self.said else None
        if why:
            self.miss = [self.miss[0] + 1, typed, why]
            return
        self.said.append(word)
        shown = self.last[user_id] = dictionary().words[word]
        self.counts[user_id] = self.counts.get(user_id, 0) + 1
        if len(word) > len(plain(self.longest.get(user_id, ""))):
            self.longest[user_id] = shown
        used = set(self.alphabet.get(user_id, "")) | (set(word) & set(BONUS))
        if len(used) == len(BONUS):
            used = set()
            self.lives[user_id] = min(MAX_LIVES, self.lives[user_id] + 1)
            self.tell(user_id, "❤️ Une vie en plus", "Tu as utilisé toutes les lettres bonus.", now)
        self.alphabet[user_id] = "".join(sorted(used))
        self._give(self._next_player(), now)

    def _explode(self, now: float) -> None:
        self.lives[self.turn] -= 1
        if not self.lives[self.turn]:
            self.points[self.turn] = len(self.out)  # un point par joueur éliminé avant lui
            self.out.append(self.turn)
        self.examples = dictionary().examples(self.letters, self.said)
        self._step("boom", now)

    def tick(self, now):
        if self.phase == "play":
            if not self.ends_at:
                self._light(now)
            elif now >= self.ends_at:
                self._explode(now)
            elif self.turn < 0 and now - self.step_at >= 2:  # robot d'une partie de test
                words = dictionary().examples(self.letters, self.said, 1)
                if not words or random.random() < .15:
                    self.ends_at = now
                    self._explode(now)
                else:
                    self._say(self.turn, words[0], now)
            else:
                return False
            return True
        if self.phase == "boom" and now - self.step_at >= BOOM_SECONDS:
            if len(self._alive()) > 1:
                self._light(now)
                self._give(self._next_player(), now)
            else:
                self._end_round(now)
            return True
        return super().tick(now)

    def _end_round(self, now: float) -> None:
        winner = self._alive()[0]
        self.points[winner] = len(self.out)
        self.wins[winner] = self.wins.get(winner, 0) + 1
        self._count_points(self.points)
        self._unsaved = not self.test
        self._step("result", now)

    async def settle(self, now):
        if not self._unsaved:
            return
        self._unsaved = False
        try:
            async with self.storage._lock:
                row = await self.storage._db.execute("INSERT INTO bombe_rounds(played_at,level) VALUES(?,?)", (now, self.level))
                await self.storage._db.executemany("INSERT INTO bombe_players VALUES(?,?,?,?,?,?,?)", [(row.lastrowid, uid, self._name(uid), self.points[uid], self.counts.get(uid, 0), self.longest.get(uid, ""), uid not in self.out) for uid in self.seats])
                await self.storage._db.commit()
        except Exception:
            LOGGER.exception("Manche de Bomb Party non enregistrée")

    # ── Parties de test ──────────────────────────────────────────────────
    def add_simulated_players(self):
        self.players += [[-i, f"Robot {i}"] for i in range(1, 8)]

    def test_actions(self, user_id, now):
        return [action("boom", "Faire exploser la bombe", note="Les robots jouent tout seuls après deux secondes."), action("hint", "Jouer un mot valable")] if self.phase == "play" else []

    async def act_test(self, user_id, action_id, data, now):
        check_action(self.test_actions(user_id, now) if self.test else [], action_id, data)
        words = dictionary().examples(self.letters, self.said, 1) if action_id == "hint" else []
        if words:
            self._say(self.turn, words[0], now)
        else:
            self._explode(now)

    # ── Pages des scores et des profils ──────────────────────────────────
    @classmethod
    async def score_page(cls, storage, user_id: int) -> dict[str, Any]:
        db = storage._db
        rows = await (await db.execute("SELECT user_id,MAX(name) name,SUM(points) points,COUNT(*) games,SUM(won) wins FROM bombe_players GROUP BY user_id ORDER BY points DESC,name COLLATE NOCASE LIMIT 50")).fetchall()
        history = []
        for item in await (await db.execute("SELECT * FROM bombe_rounds ORDER BY id DESC LIMIT 12")).fetchall():
            players = await (await db.execute("SELECT * FROM bombe_players WHERE round_id=? ORDER BY points DESC,name", (item["id"],))).fetchall()
            history.append({"date": item["played_at"] * 1000, "won": True, "title": f"Niveau {LEVELS[item['level']][0].lower()}" if item["level"] != "chaud" else LEVELS["chaud"][0], "players": [{"name": p["name"], "role": f"{p['words']} mot{'s' if p['words'] > 1 else ''}" + (f", dont {p['longest']}" if p["longest"] else ""), "points": p["points"]} for p in players]})
        return {"game": cls.game_name, "season": "Classement", "unit": "Manches", "board": [{**dict(row), "me": row["user_id"] == user_id} for row in rows], "history": history}

    @classmethod
    async def player_page(cls, storage, user_id: int) -> dict[str, Any]:
        rows = await (await storage._db.execute("SELECT p.*,r.played_at,(SELECT COUNT(*) FROM bombe_players o WHERE o.round_id=r.id) size FROM bombe_players p JOIN bombe_rounds r ON r.id=p.round_id WHERE p.user_id=? ORDER BY r.id DESC", (user_id,))).fetchall()
        longest = max((row["longest"] for row in rows), key=lambda word: len(plain(word)), default="")
        stats = [["Manches", str(len(rows))], ["Gagnées", str(sum(row["won"] for row in rows))], ["Mots trouvés", str(sum(row["words"] for row in rows))], ["Plus long mot", longest or "–"]] if rows else []
        history = [{"date": row["played_at"] * 1000, "won": bool(row["won"]), "role": f"À {row['size']} joueurs", "points": row["points"]} for row in rows[:8]]
        return {"game": cls.game_name, "stats": stats, "roles": [], "history": history, "badges": [], "count": len(rows)}
