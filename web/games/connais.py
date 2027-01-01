"""Tu me connais ? : une question sur un joueur, il répond en secret et les autres devinent sa réponse."""
from __future__ import annotations

import logging
import random
from pathlib import Path
from typing import Any

import yaml

from web.rooms import ActionError, PartyGame, action, check_action, field

LOGGER = logging.getLogger(__name__)
CONFIG = Path(__file__).resolve().parents[2] / "config"
FOUND, ALONE = 2, 1  # points d'une bonne réponse, et bonus quand on est seul à l'avoir trouvée
ALONE_FROM = 3  # nombre de joueurs qui devinent à partir duquel le bonus existe
LAPS = {"1": "1 question chacun", "2": "2 questions chacun", "3": "3 questions chacun"}
CHANGES = 2  # questions qu'un joueur peut refuser à son tour


def load_questions(file: str = "connais.yaml") -> dict[str, list[list[str]]]:
    """Par catégorie : [question, réponse, réponse, réponse, réponse]."""
    raw = yaml.safe_load((CONFIG / file).read_text(encoding="utf-8"))
    return {name: [[part.strip() for part in line.split("|")] for line in lines] for name, lines in raw.items()}


def load_adult() -> dict[str, list[list[str]]]:
    """Thèmes 18+, jamais cochés d'avance."""
    return load_questions("connais-adultes.yaml")


class KnowMe(PartyGame):
    game_id = "connais"
    game_name = "Tu me connais ?"
    MAX_PLAYERS = 10
    LABELS = {"lobby": "Lobby", "ask": "Question", "result": "Réponse", "over": "Terminé"}
    WAIT = {"ask": 40, "result": 25}
    SAVED = ("packs", "adult", "spicy", "laps", "queue", "size", "asked", "subject", "question", "picks", "gains", "found", "changes", "used")
    KEPT = ("packs", "adult", "laps", "used")

    def __init__(self, storage) -> None:
        super().__init__(storage)
        self.packs, self.laps = list(load_questions()), "2"
        self.adult: list[str] = []  # thèmes 18+ choisis par l'hôte
        self.spicy = False  # la question en cours est 18+
        self.queue: list[int] = []  # joueurs dont ce sera le tour
        self.size, self.asked = 0, 0  # questions de la partie, et numéro de celle en cours
        self.subject = 0
        self.question: list[str] = []
        self.picks: dict[int, int] = {}  # réponse choisie par chacun, celle du joueur dont on parle comprise
        self.gains: dict[int, int] = {}
        self.found: dict[int, int] = {}  # bonnes réponses de chacun
        self.changes = 0
        self.used: list[str] = []

    @classmethod
    async def setup(cls, storage):
        # La réponse n'est pas gardée : seul le nombre de bonnes réponses compte.
        async with storage._lock:
            await storage._db.execute("CREATE TABLE IF NOT EXISTS connais_questions(id INTEGER PRIMARY KEY, played_at REAL NOT NULL, subject_id INTEGER NOT NULL, subject TEXT NOT NULL, question TEXT NOT NULL)")
            await storage._db.execute("CREATE TABLE IF NOT EXISTS connais_guesses(question_id INTEGER NOT NULL, user_id INTEGER NOT NULL, name TEXT NOT NULL, found INTEGER NOT NULL, points INTEGER NOT NULL, PRIMARY KEY(question_id,user_id))")
            await storage._db.commit()

    # ── Écrans ───────────────────────────────────────────────────────────
    def view(self, user_id, now):
        view = {"phase": self.LABELS[self.phase], "intro": self._intro(user_id), "calm": True, "elapsed": None, "players": self._players(), "size": self.MAX_PLAYERS, "cards": [],
                "actions": self._actions(user_id), "quiz": self._quiz(user_id)}
        if self.phase == "over":
            view["scores"] = [{"name": name, "total": self.total.get(uid, 0), "detail": f"{self.found.get(uid, 0)} bonne{'s' if self.found.get(uid, 0) > 1 else ''} réponse{'s' if self.found.get(uid, 0) > 1 else ''}", "lines": []} for uid, name in self._ranking()]
            view["table"], view["notes"] = None, []
        return view

    def _intro(self, user_id: int) -> str:
        if self.phase != "over" and self.adult and self.number:
            return f"{self._step_intro(user_id)} Thèmes 18+ dans cette partie : {', '.join(self.adult)}."
        return self._step_intro(user_id)

    def _step_intro(self, user_id: int) -> str:
        if self.phase == "lobby":
            return "Une question tombe sur l'un de vous, qui répond en secret. Les autres devinent sa réponse."
        if self.phase == "ask":
            return "Tu peux changer d'avis tant que tout le monde n'a pas répondu." if self._joined(user_id) else "Tu regardes cette question."
        if self.phase == "result":
            return "C'était la dernière question !" if not self.queue else f"Il reste {len(self.queue)} question{'s' if len(self.queue) > 1 else ''}."
        return "Partie terminée. L'hôte peut relancer une partie."

    def _players(self):
        rows = []
        for uid, name in self.players:
            tags = self._tags(uid)
            if self.phase == "ask":
                tags.append("A répondu" if uid in self.picks else "Réfléchit")
            rows.append({"id": uid, "name": name, "tags": tags})
        return rows

    def _quiz(self, user_id: int) -> dict[str, Any] | None:
        """La question en cours. Les réponses de chacun n'arrivent que lorsque tout le monde a répondu."""
        if self.phase in ("lobby", "over"):
            return None
        name = self._name(self.subject)
        data = {"number": self.asked, "size": self.size, "subject": name, "mine": user_id == self.subject, "adult": self.spicy, "question": self.question[0].replace("{nom}", name), "options": self.question[1:], "picked": self.picks.get(user_id), "can": self.phase == "ask" and self._joined(user_id),
                "done": len(self.picks), "waiting": [self._name(uid) for uid in self._awaited()], "result": None}
        if self.phase == "result":
            answer = self.picks[self.subject]
            guessers = [uid for uid in self.picks if uid != self.subject]
            right = [self._name(uid) for uid in guessers if self.picks[uid] == answer]
            title = f"Personne ne connaît {name} !" if not right else f"Tout le monde connaît {name} !" if len(right) == len(guessers) and len(right) > 1 else f"{' et '.join(right)} connaî{'t' if len(right) == 1 else 'ssent'} bien {name} !" if len(right) < 3 else f"{len(right)} sur {len(guessers)} ont trouvé !"
            data["result"] = {"answer": answer, "title": title, "picks": [[[self._name(uid), self.gains.get(uid, 0)] for uid in guessers if self.picks[uid] == i] for i in range(len(self.question) - 1)]}
        return data

    # ── Actions proposées ────────────────────────────────────────────────
    def _actions(self, user_id):
        host, out = user_id == self.host_id, []
        if not self._joined(user_id):
            return [action("join", "Rejoindre", kind="primary")] if self.summary()["open"] else []
        if self.phase == "lobby" and host:
            packs = load_questions()
            out.append(action("start", "C'est parti", kind="primary", ready=len(self.players) > 1, note="Il faut au moins 2 joueurs. À partir de 4, c'est encore plus drôle." if len(self.players) < 2 else None, fields=[
                field("laps", "Combien de questions ?", list(LAPS.items()), self.laps),
                field("packs", "Quels sujets ?", [(name, name) for name in packs], [name for name in self.packs if name in packs], multiple=True),
                field("adult", "Thèmes 18+, seulement si toute la table est d'accord", [(name, name) for name in load_adult()], [name for name in self.adult if name in load_adult()], multiple=True, optional=True)]))
        if self.phase == "ask":
            out.append(action("pick", "Répondre", fields=[field("choice", "Réponse", [(i, text) for i, text in enumerate(self.question[1:])], look="quiz")]))
            if user_id == self.subject and (self.spicy or self.changes < CHANGES):  # une question 18+ se passe autant qu'on veut
                out.append(action("change", "Passer cette question" if self.spicy else "Changer de question", note="Sans te justifier, et sans perdre de points." if self.spicy else "Aucune réponse ne te va ? Tout le monde recommence avec une autre."))
            if self.stalled and user_id not in self._awaited():
                late = self._awaited()
                out.append(action("skip", f"Passer le tour de {self._name(self.subject)}" if self.subject in late else f"Continuer sans {' et '.join(self._name(uid) for uid in late)}"))
        if self.phase == "result":
            if self.queue and (host or self.stalled):
                out.append(action("next", "Question suivante", kind="primary"))
            elif not self.queue and (host or self.stalled):
                out.append(action("finish", "Voir le classement", kind="primary"))
            if host and self.queue:
                out.append(action("finish", "Terminer la partie", confirm="Afficher le classement final et arrêter là ?"))
        if self._between_rounds:
            out.append(action("leave", "Quitter le salon"))
        if host and self.phase in ("lobby", "ask"):
            out.append(action("cancel", "Annuler la partie", kind="danger", confirm="Annuler la partie et fermer le salon ?"))
        return out + self._host_actions(user_id)

    def _awaited(self):
        return [uid for uid in self.people() if uid not in self.picks] if self.phase == "ask" else []

    # ── Déroulé ──────────────────────────────────────────────────────────
    async def _do_start(self, user_id, name, values, now):
        if len(self.players) < 2:
            raise ActionError("Il faut au moins 2 joueurs. Invite un pote !")
        self.packs, self.laps, self.adult = values["packs"], values["laps"], values["adult"]
        order = random.sample(self.people(), len(self.players))
        self.queue = order * int(self.laps)
        self.size, self.asked, self.number = len(self.queue), 0, 1
        for uid in order:
            self.tell(uid, "❓ La partie commence", f"La première question est sur le site.{f' Thèmes 18+ choisis : {chosen}.' if (chosen := ', '.join(self.adult)) else ''}", now)
        self._ask(now)

    async def _do_next(self, user_id, name, values, now):
        if len(self.players) < 2:
            raise ActionError("Il faut au moins 2 joueurs. Invite un pote !")
        self._ask(now)

    def _ask(self, now: float) -> None:
        self.subject, self.queue = self.queue[0], self.queue[1:]
        self.asked, self.changes = self.asked + 1, 0
        self._draw(now)

    def _draw(self, now: float) -> None:
        """Une question pas encore posée dans ce salon, sinon la plus ancienne."""
        adult = {item[0]: item for name, items in load_adult().items() if name in self.adult for item in items}
        known = {item[0]: item for name, items in load_questions().items() if name in self.packs for item in items} | adult
        fresh = [text for text in known if text not in self.used]
        text = random.choice(fresh) if fresh else min(known, key=self.used.index)
        self.used = [*(old for old in self.used if old != text), text]
        self.question, self.picks, self.gains, self.spicy = known[text], {}, {}, text in adult
        self._step("ask", now)

    async def _do_change(self, user_id, name, values, now):
        self.changes += not self.spicy
        self._draw(now)

    async def _do_pick(self, user_id, name, values, now):
        self.picks[user_id] = int(values["choice"])
        if self.test:
            for uid in self._awaited():
                if uid < 0:
                    self.picks[uid] = random.randrange(len(self.question) - 1)
        if not self._awaited():
            await self._reveal(now)

    async def _do_skip(self, user_id, name, values, now):
        if self.subject in self.picks and len(self.picks) > 1:
            return await self._reveal(now)
        # Sans la réponse du joueur, ou sans personne pour deviner, la question ne vaut rien.
        if self.queue:
            self._ask(now)
        else:
            self._step("over", now)

    async def _reveal(self, now):
        guessers = [uid for uid in self.picks if uid != self.subject]
        right = [uid for uid in guessers if self.picks[uid] == self.picks[self.subject]]
        worth = FOUND + (ALONE if len(right) == 1 and len(guessers) >= ALONE_FROM else 0)
        self.gains = dict.fromkeys(right, worth)
        self._count_points(self.gains)
        for uid in right:
            self.found[uid] = self.found.get(uid, 0) + 1
        self._step("result", now)
        if not self.test:
            try:
                async with self.storage._lock:
                    row = await self.storage._db.execute("INSERT INTO connais_questions(played_at,subject_id,subject,question) VALUES(?,?,?,?)", (now, self.subject, self._name(self.subject), "Une question 18+ sur {nom}" if self.spicy else self.question[0]))  # les scores sont visibles par tout le site
                    await self.storage._db.executemany("INSERT INTO connais_guesses VALUES(?,?,?,?,?)", [(row.lastrowid, uid, self._name(uid), uid in right, self.gains.get(uid, 0)) for uid in guessers])
                    await self.storage._db.commit()
            except Exception:
                LOGGER.exception("Question non enregistrée")

    async def _do_join(self, user_id, name, values, now):
        await super()._do_join(user_id, name, values, now)
        if self.phase == "result" and self.queue:  # il arrive en cours de partie : une question sur lui aussi
            self.queue.append(user_id)
            self.size += 1

    def _drop(self, user_id):
        super()._drop(user_id)
        self.size -= self.queue.count(user_id)
        self.queue = [uid for uid in self.queue if uid != user_id]

    # ── Parties de test ──────────────────────────────────────────────────
    def add_simulated_players(self):
        self.players += [[-i, f"Robot {i}"] for i in range(1, 5)]

    def test_actions(self, user_id, now):
        return [action("robots", "Tout le monde répond au hasard", note="Sinon, les robots répondent juste après toi.")] if self.phase == "ask" else []

    async def act_test(self, user_id, action_id, data, now):
        check_action(self.test_actions(user_id, now) if self.test else [], action_id, data)
        for uid in self._awaited():
            self.picks[uid] = random.randrange(len(self.question) - 1)
        await self._reveal(now)

    # ── Pages des scores et des profils ──────────────────────────────────
    @classmethod
    async def score_page(cls, storage, user_id: int) -> dict[str, Any]:
        db = storage._db
        rows = await (await db.execute("SELECT user_id,MAX(name) name,SUM(points) points,COUNT(*) games,SUM(found) wins FROM connais_guesses GROUP BY user_id ORDER BY points DESC,name COLLATE NOCASE LIMIT 50")).fetchall()
        history = []
        for item in await (await db.execute("SELECT * FROM connais_questions ORDER BY id DESC LIMIT 12")).fetchall():
            guesses = await (await db.execute("SELECT * FROM connais_guesses WHERE question_id=? ORDER BY points DESC,name", (item["id"],))).fetchall()
            history.append({"date": item["played_at"] * 1000, "won": True, "title": item["question"].replace("{nom}", item["subject"]), "players": [{"name": g["name"], "role": "A trouvé" if g["found"] else "Raté", "points": g["points"]} for g in guesses]})
        return {"game": cls.game_name, "season": "Classement", "unit": "Questions", "won": "trouvée", "board": [{**dict(row), "me": row["user_id"] == user_id} for row in rows], "history": history}

    @classmethod
    async def player_page(cls, storage, user_id: int) -> dict[str, Any]:
        db = storage._db
        pairs = "SELECT MAX({who}) name,SUM(g.found) found,COUNT(*) asked FROM connais_guesses g JOIN connais_questions q ON q.id=g.question_id WHERE {me}=? GROUP BY {other} ORDER BY 1.0*SUM(g.found)/COUNT(*) DESC,COUNT(*) DESC"
        friends = await (await db.execute(pairs.format(who="g.name", me="q.subject_id", other="g.user_id"), (user_id,))).fetchall()
        known = await (await db.execute(pairs.format(who="q.subject", me="g.user_id", other="q.subject_id"), (user_id,))).fetchall()
        stats = []
        if friends or known:
            stats = [["Bonnes réponses", f"{sum(row['found'] for row in known)} sur {sum(row['asked'] for row in known)}"]]
            stats += [["Tu connais le mieux", f"{known[0]['name']}, {known[0]['found']} sur {known[0]['asked']}"]] if known and known[0]["found"] else []
            stats += [["Te connaît le mieux", f"{friends[0]['name']}, {friends[0]['found']} sur {friends[0]['asked']}"]] if friends and friends[0]["found"] else []
        rows = await (await db.execute("SELECT g.found,g.points,q.played_at,q.question,q.subject FROM connais_guesses g JOIN connais_questions q ON q.id=g.question_id WHERE g.user_id=? ORDER BY q.id DESC LIMIT 8", (user_id,))).fetchall()
        history = [{"date": row["played_at"] * 1000, "won": bool(row["found"]), "role": row["question"].replace("{nom}", row["subject"]), "points": row["points"]} for row in rows]
        return {"game": cls.game_name, "stats": stats, "roles": [], "history": history, "badges": [], "count": sum(row["asked"] for row in known)}
