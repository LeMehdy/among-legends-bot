"""Quiz DOGaming : chacun choisit Cash, Carré ou Duo, et le site corrige tout seul après chaque question."""
from __future__ import annotations

import functools
import gzip
import json
import logging
import random
import re
from pathlib import Path
from typing import Any

import yaml

from web.games.answers import is_right
from web.rooms import ActionError, PartyGame, action, check_action, field

LOGGER = logging.getLogger(__name__)
CONFIG = Path(__file__).resolve().parents[2] / "config"
WORTH = {"cash": 5, "carre": 3, "duo": 1}  # la vitesse ne compte jamais
MODES = {"cash": "Cash", "carre": "Carré", "duo": "Duo"}
LEVELS = {"mix": "De plus en plus dur", "0": "Facile", "1": "Moyen", "2": "Difficile"}
LEVEL_NAMES = ["Facile", "Moyen", "Difficile"]
LENGTHS = {"10": "10 questions", "20": "20 questions", "30": "30 questions"}
MAX_ANSWER = 60


@functools.cache
def load_questions() -> dict[str, list[dict[str, Any]]]:
    """Par thème : niveau (0 à 2), quiz d'origine, question, réponses acceptées, trois réponses fausses, anecdote."""
    out: dict[str, list[dict[str, Any]]] = {}
    for theme, block in yaml.safe_load((CONFIG / "quiz-maison.yaml").read_text(encoding="utf-8")).items():
        for line in block.strip().splitlines():
            level, text, answer, *rest = [part.strip() for part in line.split("|")]
            out.setdefault(theme, []).append({"level": int(level) - 1, "title": "", "text": text, "good": [part.strip() for part in answer.split(" = ")], "bad": rest[:3], "note": rest[3] if len(rest) > 3 else "", "ours": True})
    for theme, items in json.loads(gzip.decompress((CONFIG / "quiz.json.gz").read_bytes())).items():
        for level, title, text, answer, *bad, note in items:
            title = re.sub(r" \d+$", "", title)
            title = "" if title == theme or title.startswith(("Culture", "Question")) else title
            out.setdefault(theme, []).append({"level": level, "title": title, "text": text, "good": [answer], "bad": bad, "note": note, "ours": False})
    return out


def _found(found: int, asked: int, cash: int) -> str:
    return f"{found} sur {asked}" + (f", dont {cash} en Cash" if cash else "")


class Quiz(PartyGame):
    game_id = "quiz"
    game_name = "Quiz DOGaming"
    MAX_PLAYERS = 10
    LABELS = {"lobby": "Lobby", "ask": "Question", "result": "Réponse", "over": "Terminé"}
    WAIT = {"ask": 60, "result": 30}
    SAVED = ("themes", "level", "length", "deck", "at", "four", "two", "modes", "answers", "right", "counted", "voided", "found", "cash", "stats", "asked", "used")
    KEPT = ("themes", "level", "length", "used")

    def __init__(self, storage) -> None:
        super().__init__(storage)
        self.themes, self.level, self.length = list(load_questions()), "mix", "20"
        self.deck: list[dict[str, Any]] = []  # questions de la partie
        self.at = 0  # place de la question en cours
        self.four: list[str] = []  # choix du Carré et du Duo, les mêmes pour tous
        self.two: list[str] = []
        self.modes: dict[int, str] = {}
        self.answers: dict[int, str] = {}
        self.right: list[int] = []
        self.counted: list[int] = []  # joueurs présents à la correction : un nouveau venu n'est pas concerné
        self.voided = False  # question retirée par l'hôte
        self.found: dict[int, int] = {}  # bonnes réponses de chacun, et celles en Cash
        self.cash: dict[int, int] = {}
        self.stats: dict[int, dict[str, list[int]]] = {}  # par thème : [bonnes réponses, questions]
        self.asked: dict[int, int] = {}
        self.used: list[str] = []

    @classmethod
    async def setup(cls, storage):
        load_questions()
        async with storage._lock:
            for table in ("quiz_games(id INTEGER PRIMARY KEY, played_at REAL NOT NULL, questions INTEGER NOT NULL)",
                          "quiz_players(game_id INTEGER NOT NULL, user_id INTEGER NOT NULL, name TEXT NOT NULL, points INTEGER NOT NULL, found INTEGER NOT NULL, cash INTEGER NOT NULL, asked INTEGER NOT NULL, won INTEGER NOT NULL, PRIMARY KEY(game_id,user_id))",
                          "quiz_themes(user_id INTEGER NOT NULL, theme TEXT NOT NULL, found INTEGER NOT NULL, asked INTEGER NOT NULL, PRIMARY KEY(user_id,theme))",
                          "quiz_seen(question TEXT PRIMARY KEY, seen_at REAL NOT NULL, removed INTEGER NOT NULL DEFAULT 0)"):
                await storage._db.execute(f"CREATE TABLE IF NOT EXISTS {table}")
            await storage._db.commit()

    # ── Écrans ───────────────────────────────────────────────────────────
    def view(self, user_id, now):
        view = {"phase": self.LABELS[self.phase], "intro": self._intro(user_id), "calm": True, "elapsed": None, "players": self._players(), "size": self.MAX_PLAYERS, "cards": [],
                "actions": self._actions(user_id), "trivia": self._trivia(user_id)}
        if self.phase == "over":
            view["scores"] = [{"name": name, "total": self.total.get(uid, 0), "detail": _found(self.found.get(uid, 0), self.asked.get(uid, 0), self.cash.get(uid, 0)), "lines": []} for uid, name in self._ranking()]
            view["table"], view["notes"] = None, []
        return view

    def _intro(self, user_id: int) -> str | None:
        if self.phase == "lobby":
            return "Cash, Carré ou Duo : moins tu prends d'aide, plus tu marques. Aucun chrono."
        if self.phase == "over":
            best = max(self.total.values(), default=0)
            first = [name for uid, name in self.players if best and self.total.get(uid, 0) == best]
            return f"{first[0]} gagne le quiz !" if len(first) == 1 else f"Égalité ! {', '.join(first[:-1])} et {first[-1]} gagnent ensemble." if first else "Personne n'a marqué. On s'entraîne et on recommence ?"
        return None if self._joined(user_id) else "Tu regardes cette partie. Tu peux la rejoindre quand tu veux."

    def _players(self):
        rows = []
        for uid, name in self.players:
            tags = self._tags(uid)
            if self.phase == "ask":
                tags.append("A répondu" if uid in self.answers else "Réfléchit")
            rows.append({"id": uid, "name": name, "tags": tags})
        return rows

    def _trivia(self, user_id: int) -> dict[str, Any] | None:
        """La question en cours. Les choix ne partent que chez ceux qui les ont demandés, et la réponse à la fin."""
        if self.phase in ("lobby", "over"):
            return None
        item, mode = self.deck[self.at], self.modes.get(user_id)
        data = {"number": self.at + 1, "size": len(self.deck), "theme": item["theme"], "title": item["title"], "level": LEVEL_NAMES[item["level"]], "question": item["text"], "worth": WORTH, "max": MAX_ANSWER,
                "mode": mode, "choices": self._choices(mode), "answer": self.answers.get(user_id), "can": self.phase == "ask" and self._joined(user_id) and user_id not in self.answers,
                "waiting": [self._name(uid) for uid in self._awaited()], "result": None}
        if self.phase == "result":
            rows = [{"id": uid, "name": name, "mode": self.modes.get(uid) if uid in self.answers else None, "text": self.answers.get(uid), "right": uid in self.right, "gain": self._gain(uid), "total": self.total.get(uid, 0)} for uid, name in self._ranking()]
            data["result"] = {"answer": item["good"][0], "note": item["note"], "voided": self.voided, "ours": item["ours"], "rows": rows, "host": user_id == self.host_id}
        return data

    def _choices(self, mode: str | None) -> list[str]:
        return self.four if mode == "carre" else self.two if mode == "duo" else []

    def _gain(self, user_id: int) -> int:
        return WORTH[self.modes[user_id]] if user_id in self.right and not self.voided else 0

    def summary(self):
        # On peut arriver à n'importe quel moment avant la fin.
        return {**super().summary(), "open": self.phase != "over" and len(self.players) < self.MAX_PLAYERS}

    # ── Actions proposées ────────────────────────────────────────────────
    def _actions(self, user_id):
        host, out = user_id == self.host_id, []
        if not self._joined(user_id):
            return [action("join", "Rejoindre", kind="primary")] if self.summary()["open"] else []
        if self.phase == "lobby" and host:
            known = load_questions()
            out.append(action("start", "C'est parti", kind="primary", ready=len(self.players) > 1, note="Il faut au moins 2 joueurs." if len(self.players) < 2 else None, fields=[
                field("count", "Combien de questions ?", list(LENGTHS.items()), self.length),
                field("level", "Quel niveau ?", list(LEVELS.items()), self.level),
                field("themes", "Quels thèmes ?", [(name, name) for name in known], [name for name in self.themes if name in known], multiple=True)]))
        if self.phase == "ask":
            if user_id not in self.answers:
                mode = self.modes.get(user_id)
                if mode is None:
                    out.append(action("cash", "Répondre", fields=[field("answer", "Ta réponse", look="trivia", max=MAX_ANSWER)]))
                    out.append(action("help", "Voir des choix", fields=[field("mode", "Aide", [("carre", "Carré"), ("duo", "Duo")], look="trivia")]))
                else:
                    out.append(action("choose", "Répondre", fields=[field("choice", "Réponse", [(i, text) for i, text in enumerate(self._choices(mode))], look="trivia")]))
            late = self._awaited()
            if late and (user_id in self.answers or host) and (self.stalled or self.absent.issuperset(late)):
                out.append(action("skip", f"Continuer sans {' et '.join(self._name(uid) for uid in late)}" if len(late) < 3 else "Continuer sans attendre"))
        if self.phase == "result":
            last = self.at + 1 == len(self.deck)
            if host or self.stalled:
                out.append(action("finish", "Voir le classement", kind="primary") if last else action("next", "Question suivante", kind="primary"))
            if host and not self.voided:
                typed = [(uid, self._name(uid)) for uid, mode in self.modes.items() if mode == "cash" and uid in self.answers and uid not in self.right and self._joined(uid)]
                if typed:
                    out.append(action("accept", "Compter juste", fields=[field("who", "Réponse", typed, look="trivia")]))
                out.append(action("void", "Question fausse ?", confirm="Annuler cette question ? Ses points sont retirés à tout le monde et elle ne sortira plus jamais sur le site."))
            if host and not last:
                out.append(action("stop", "Terminer la partie", confirm="Afficher le classement final et arrêter là ?"))
        if self.phase != "over":
            out.append(action("leave", "Quitter le salon"))
        if host and self.phase in ("lobby", "ask"):
            out.append(action("cancel", "Annuler la partie", kind="danger", confirm="Annuler la partie et fermer le salon ?"))
        return out + self._host_actions(user_id)

    def _awaited(self):
        return [uid for uid in self.people() if uid not in self.answers] if self.phase == "ask" else []

    # ── Déroulé ──────────────────────────────────────────────────────────
    async def _do_start(self, user_id, name, values, now):
        if len(self.players) < 2:
            raise ActionError("Il faut au moins 2 joueurs. Invite un pote !")
        self.themes, self.level, self.length = values["themes"], values["level"], values["count"]
        rows = await (await self.storage._db.execute("SELECT question,seen_at,removed FROM quiz_seen")).fetchall()
        self.deck = self._draw({row["question"]: row["seen_at"] for row in rows}, {row["question"] for row in rows if row["removed"]})
        self.number = 1
        for uid in self.people():
            self.tell(uid, "🧠 Le quiz commence", "La première question est sur le site.", now)
        await self._ask(0, now)

    def _draw(self, seen: dict[str, float], removed: set[str]) -> list[dict[str, Any]]:
        """Autant de questions par thème que possible, jamais vues d'abord, puis les plus anciennes."""
        count = int(self.length)
        levels = [0] * (count - 2 * (count // 3)) + [1] * (count // 3) + [2] * (count // 3) if self.level == "mix" else [int(self.level)] * count
        piles = {}
        for theme in self.themes:
            items = [item for item in load_questions()[theme] if item["text"] not in removed]
            random.shuffle(items)
            items.sort(key=lambda item: self.used.index(item["text"]) + 1e12 if item["text"] in self.used else seen.get(item["text"], 0))
            piles[theme] = items
        deck, order = [], []
        for level in levels:
            order = order or random.sample(self.themes, len(self.themes))
            # Le thème dont c'est le tour, sinon un autre ; et le niveau voulu, sinon le plus proche.
            theme = next((name for name in order if piles[name]), None) or next((name for name in self.themes if piles[name]), None)
            if theme is None:
                break
            if theme in order:
                order.remove(theme)
            item = min(piles[theme], key=lambda one: abs(one["level"] - level))  # le premier à égalité : le moins vu
            piles[theme].remove(item)
            deck.append({**item, "theme": theme})
        return sorted(deck, key=lambda item: item["level"]) if self.level == "mix" else deck

    async def _ask(self, at: int, now: float) -> None:
        item = self.deck[at]
        self.at, self.modes, self.answers, self.right, self.voided = at, {}, {}, [], False
        self.four = random.sample([item["good"][0], *item["bad"]], 4)
        trap = random.choice(item["bad"])
        self.two = [text for text in self.four if text in (item["good"][0], trap)]
        self.used = [*(text for text in self.used if text != item["text"]), item["text"]]
        self._step("ask", now)
        await self._write([("INSERT INTO quiz_seen(question,seen_at) VALUES(?,?) ON CONFLICT(question) DO UPDATE SET seen_at=excluded.seen_at", (item["text"], now))])

    async def _do_next(self, user_id, name, values, now):
        await self._ask(self.at + 1, now)

    async def _do_cash(self, user_id, name, values, now):
        self.modes[user_id] = "cash"
        self._answer(user_id, values["answer"][:MAX_ANSWER], now)

    async def _do_help(self, user_id, name, values, now):
        self.modes[user_id] = values["mode"]

    async def _do_choose(self, user_id, name, values, now):
        self._answer(user_id, self._choices(self.modes[user_id])[int(values["choice"])], now)

    def _answer(self, user_id: int, text: str, now: float) -> None:
        self.answers[user_id] = text
        if self.test:
            self._robots()
        if not self._awaited():
            self._reveal(now)

    def _robots(self) -> None:
        item = self.deck[self.at]
        for uid in self._awaited():
            if uid < 0:
                self.modes[uid] = random.choice(list(MODES))
                self.answers[uid] = random.choice([item["good"][0], *item["bad"]] if self.modes[uid] == "cash" else self._choices(self.modes[uid]))

    async def _do_skip(self, user_id, name, values, now):
        self._reveal(now)

    def _reveal(self, now: float) -> None:
        item = self.deck[self.at]
        self.right = [uid for uid, text in self.answers.items() if (is_right(text, item["good"], item["bad"], item["text"]) if self.modes[uid] == "cash" else text == item["good"][0])]
        self.counted = self.people()
        self._tally(1)
        self._step("result", now)

    def _tally(self, sign: int, only: int | None = None) -> None:
        """Compte la question pour ceux qui étaient là ; `sign` -1 la décompte."""
        theme = self.deck[self.at]["theme"]
        for uid in self.counted:
            if only not in (None, uid):
                continue
            good = uid in self.right
            line = self.stats.setdefault(uid, {}).setdefault(theme, [0, 0])
            line[0] += sign * good
            line[1] += sign
            self.asked[uid] = self.asked.get(uid, 0) + sign
            self.found[uid] = self.found.get(uid, 0) + sign * good
            self.cash[uid] = self.cash.get(uid, 0) + sign * (good and self.modes[uid] == "cash")
            self.total[uid] = self.total.get(uid, 0) + sign * (WORTH[self.modes[uid]] if good else 0)

    async def _do_accept(self, user_id, name, values, now):
        who = int(values["who"])
        self._tally(-1, who)
        self.right.append(who)
        self._tally(1, who)

    async def _do_void(self, user_id, name, values, now):
        self._tally(-1)
        self.voided = True
        await self._write([("UPDATE quiz_seen SET removed=1 WHERE question=?", (self.deck[self.at]["text"],))])

    async def _do_leave(self, user_id, name, values, now):
        await super()._do_leave(user_id, name, values, now)
        if self.phase == "ask" and self.players and not self._awaited():
            self._reveal(now)

    async def _do_stop(self, user_id, name, values, now):
        await self._do_finish(user_id, name, values, now)

    async def _do_finish(self, user_id, name, values, now):
        self._step("over", now)
        played = [uid for uid in self.people() if self.asked.get(uid, 0) > 0]
        best = max((self.total.get(uid, 0) for uid in played), default=0)
        if not played or self.test:
            return
        try:
            async with self.storage._lock:
                db = self.storage._db
                row = await db.execute("INSERT INTO quiz_games(played_at,questions) VALUES(?,?)", (now, self.at + 1))
                await db.executemany("INSERT INTO quiz_players VALUES(?,?,?,?,?,?,?,?)", [(row.lastrowid, uid, self._name(uid), self.total.get(uid, 0), self.found.get(uid, 0), self.cash.get(uid, 0), self.asked[uid], best > 0 and self.total.get(uid, 0) == best) for uid in played])
                await db.executemany("INSERT INTO quiz_themes VALUES(?,?,?,?) ON CONFLICT(user_id,theme) DO UPDATE SET found=found+excluded.found,asked=asked+excluded.asked", [(uid, theme, *line) for uid in played for theme, line in self.stats.get(uid, {}).items() if line[1]])
                await db.commit()
        except Exception:
            LOGGER.exception("Quiz non enregistré")

    async def _write(self, queries: list[tuple[str, tuple]]) -> None:
        if self.test:
            return
        try:
            async with self.storage._lock:
                for query, values in queries:
                    await self.storage._db.execute(query, values)
                await self.storage._db.commit()
        except Exception:
            LOGGER.exception("Question de quiz non enregistrée")

    # ── Parties de test ──────────────────────────────────────────────────
    def add_simulated_players(self):
        self.players += [[-i, f"Robot {i}"] for i in range(1, 5)]

    def test_actions(self, user_id, now):
        return [action("robots", "Tout le monde répond au hasard", note="Sinon, les robots répondent juste après toi.")] if self.phase == "ask" else []

    async def act_test(self, user_id, action_id, data, now):
        check_action(self.test_actions(user_id, now) if self.test else [], action_id, data)
        self._robots()
        self._reveal(now)

    # ── Pages des scores et des profils ──────────────────────────────────
    @classmethod
    async def score_page(cls, storage, user_id: int) -> dict[str, Any]:
        db = storage._db
        rows = await (await db.execute("SELECT user_id,MAX(name) name,SUM(points) points,COUNT(*) games,SUM(won) wins FROM quiz_players GROUP BY user_id ORDER BY points DESC,name COLLATE NOCASE LIMIT 50")).fetchall()
        history = []
        for item in await (await db.execute("SELECT * FROM quiz_games ORDER BY id DESC LIMIT 12")).fetchall():
            players = await (await db.execute("SELECT * FROM quiz_players WHERE game_id=? ORDER BY points DESC,name", (item["id"],))).fetchall()
            history.append({"date": item["played_at"] * 1000, "won": True, "title": f"{item['questions']} question{'s' if item['questions'] > 1 else ''}", "players": [{"name": p["name"], "role": _found(p['found'], p['asked'], p['cash']), "points": p["points"]} for p in players]})
        return {"game": cls.game_name, "season": "Classement", "unit": "Parties", "board": [{**dict(row), "me": row["user_id"] == user_id} for row in rows], "history": history}

    @classmethod
    async def player_page(cls, storage, user_id: int) -> dict[str, Any]:
        db = storage._db
        rows = await (await db.execute("SELECT p.*,g.played_at,(SELECT COUNT(*) FROM quiz_players o WHERE o.game_id=g.id) size FROM quiz_players p JOIN quiz_games g ON g.id=p.game_id WHERE p.user_id=? ORDER BY g.id DESC", (user_id,))).fetchall()
        themes = await (await db.execute("SELECT theme,found,asked FROM quiz_themes WHERE user_id=? AND asked>=3 ORDER BY 1.0*found/asked DESC,asked DESC", (user_id,))).fetchall()
        stats = [["Parties", str(len(rows))], ["Gagnées", str(sum(row["won"] for row in rows))], ["Bonnes réponses", f"{sum(row['found'] for row in rows)} sur {sum(row['asked'] for row in rows)}"], ["Trouvées en Cash", str(sum(row["cash"] for row in rows))]] if rows else []
        if themes and themes[0]["found"]:
            stats.append(["Meilleur thème", f"{themes[0]['theme']}, {themes[0]['found']} sur {themes[0]['asked']}"])
        history = [{"date": row["played_at"] * 1000, "won": bool(row["won"]), "role": f"À {row['size']} joueurs", "points": row["points"]} for row in rows[:8]]
        return {"game": cls.game_name, "stats": stats, "roles": [], "history": history, "badges": [], "count": len(rows)}
