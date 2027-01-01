"""Gribouille : chacun son tour dessine un mot, les autres l'écrivent le plus vite possible."""
from __future__ import annotations

import functools
import random
from pathlib import Path
from typing import Any

import yaml

from web.games import records
from web.games.answers import _distance
from web.games.words import plain
from web.rooms import ActionError, PartyGame, action, check_action, field, together

CONFIG = Path(__file__).resolve().parents[2] / "config" / "dessin.yaml"
PICK_SECONDS, REVEAL_SECONDS = 15, 9
DURATIONS = {"60": "60 secondes", "80": "80 secondes", "110": "110 secondes", "150": "150 secondes"}
ROUNDS = {"1": "1 tour", "2": "2 tours", "3": "3 tours", "4": "4 tours"}
GAINS = (5, 4, 3)  # premier, deuxième, troisième à trouver ; les suivants marquent LATE
LATE = 2
HINTS = (.45, .62, .76, .88)  # moments où une lettre apparaît
COLORS, SIZES, WIDTH, HEIGHT = 18, 5, 1600, 1000
MAX_NUMBERS = 16000  # taille d'un dessin
MAX_CHAT, MAX_GUESS, MAX_CUSTOM = 40, 60, 600
ARTICLES = ("le ", "la ", "les ", "l'", "l’", "un ", "une ", "des ", "du ")
OURS = "Nos mots"


@functools.cache
def load_words() -> dict[str, list[str]]:
    data = yaml.safe_load(CONFIG.read_text(encoding="utf-8"))
    return {theme: [word.strip() for word in text.split(",") if word.strip()] for theme, text in data.items()}


def same_word(typed: str, word: str) -> int:
    """0 si c'est le mot, 1 s'il ne manque presque rien, 2 sinon. L'article et le pluriel ne comptent pas."""
    forms = [[plain(text), *(plain(text[len(a):]) for a in ARTICLES if text.lower().startswith(a))] for text in (typed.strip(), word)]
    forms = [{form for form in group if form} | {form[:-1] for form in group if len(form) > 3 and form[-1] in "sx"} for group in forms]
    if not forms[0]:
        return 2
    if forms[0] & forms[1]:
        return 0
    return 1 if any(len(b) > 3 and _distance(a, b) <= (1 if len(b) < 8 else 2) for a in forms[0] for b in forms[1]) else 2


class Sketch(PartyGame):
    game_id = "dessin"
    game_name = "Gribouille"
    MAX_PLAYERS = 12
    LABELS = {"lobby": "Lobby", "pick": "Choix du mot", "draw": "À vos crayons", "reveal": "Le mot", "over": "Terminé"}
    SAVED = ("themes", "seconds", "rounds", "custom", "round", "queue", "drawer", "turn", "choices", "word", "theme", "hints", "ops", "ends_at", "found", "chat", "gains", "likes", "hearts", "right", "used", "why")
    KEPT = ("themes", "seconds", "rounds", "custom", "used")

    def __init__(self, storage) -> None:
        super().__init__(storage)
        self.themes, self.seconds, self.rounds, self.custom = list(load_words()), "80", "2", ""
        self.round = 0
        self.queue: list[int] = []  # ceux qui doivent encore dessiner dans ce tour
        self.drawer, self.turn = 0, 0
        self.choices: list[list[str]] = []  # [mot, thème]
        self.word, self.theme = "", ""
        self.hints: list[int] = []  # lettres déjà montrées
        self.ops: list[list] = []  # le dessin : ["l", couleur, taille, x, y, x, y…] ou ["f", couleur, x, y]
        self.ends_at = 0.0
        self.found: list[int] = []  # dans l'ordre
        self.chat: list[list] = []  # [auteur, texte, genre] : say, found, near (pour lui seul), inside (entre ceux qui savent)
        self.gains: dict[int, int] = {}
        self.likes: list[int] = []  # cœurs donnés au dessin en cours
        self.hearts: dict[int, int] = {}  # cœurs reçus
        self.right: dict[int, int] = {}  # mots trouvés
        self.used: list[str] = []
        self.why = ""
        self._unsaved = False

    @classmethod
    async def setup(cls, storage):
        load_words()
        await records.setup(storage)

    # ── Écrans ───────────────────────────────────────────────────────────
    def view(self, user_id, now):
        view = {"phase": self.LABELS[self.phase], "intro": self._intro(user_id), "calm": True, "elapsed": None, "players": self._players(), "size": self.MAX_PLAYERS, "cards": [],
                "actions": self._actions(user_id), "sketch": self._sketch(user_id, now)}
        if self.phase == "over":
            view["scores"] = [{"name": name, "total": self.total.get(uid, 0), "detail": self._detail(uid), "lines": []} for uid, name in self._ranking()]
            best = max(self.hearts.values(), default=0)
            stars = [self._name(uid) for uid, count in self.hearts.items() if count == best and self._joined(uid)]
            view["table"], view["notes"] = None, [{"title": "Le crayon préféré de la meute", "text": f"{together(stars)}, avec {best} cœur{'s' if best > 1 else ''}."}] if best and stars else []
        return view

    def _detail(self, uid: int) -> str:
        right, hearts = self.right.get(uid, 0), self.hearts.get(uid, 0)
        return f"{right} mot{'s' if right > 1 else ''} trouvé{'s' if right > 1 else ''}, {hearts} cœur{'s' if hearts > 1 else ''}"

    def _intro(self, user_id: int) -> str | None:
        if self.phase == "lobby":
            return "Chacun son tour, tu dessines un mot et les autres l'écrivent. Les premiers à trouver marquent le plus."
        if self.phase == "over":
            best = max(self.total.values(), default=0)
            first = [name for uid, name in self.players if best and self.total.get(uid, 0) == best]
            return f"{together(first)} gagne{'nt' if len(first) > 1 else ''} la partie !" if first else "Personne n'a trouvé un seul mot. Respect."
        return None if self._joined(user_id) else "Tu regardes cette partie. Tu peux la rejoindre quand tu veux."

    def _players(self):
        return [{"id": uid, "name": name, "tags": self._tags(uid)} for uid, name in self.players]

    def _knows(self, user_id: int) -> bool:
        return user_id == self.drawer or user_id in self.found

    def _sketch(self, user_id: int, now: float) -> dict[str, Any] | None:
        if self.phase in ("lobby", "over"):
            return None
        mine, knows = user_id == self.drawer, self._knows(user_id) or self.phase == "reveal"
        joined = self._joined(user_id)
        shown = None if self.phase == "pick" else list(self.word) if knows else [c if not c.isalnum() or i in self.hints else None for i, c in enumerate(self.word)]
        chat = [[self._name(uid), text, kind] for uid, text, kind in self.chat if kind in ("say", "found") or (kind == "near" and uid == user_id) or (kind == "inside" and knows)]
        data = {"step": self.phase, "turn": self.turn, "round": self.round, "rounds": int(self.rounds), "drawer": self._name(self.drawer), "mine": mine, "left": max(0.0, self.ends_at - now), "theme": self.theme if self.phase != "pick" else None,
                "choices": [word for word, _ in self.choices] if mine and self.phase == "pick" else [], "themes": [theme for _, theme in self.choices] if mine and self.phase == "pick" else [],
                "word": shown, "knows": knows, "can": joined and not mine and self.phase == "draw", "max": MAX_GUESS, "chat": chat[-MAX_CHAT:],
                "ranks": [{"name": name, "total": self.total.get(uid, 0), "found": uid in self.found, "draws": uid == self.drawer, "gain": self.gains.get(uid, 0) if self.phase == "reveal" else None} for uid, name in self._ranking()],
                "likes": len(self.likes), "liked": user_id in self.likes, "like": self.phase == "reveal" and joined and not mine and bool(self.ops), "why": self.why if self.phase == "reveal" else "",
                "own": ["pick", "guess", "like"]}
        return data

    def summary(self):
        return {**super().summary(), "open": self.phase != "over" and len(self.players) < self.MAX_PLAYERS}

    def scene(self, user_id, now):
        return {"turn": self.turn, "s": "all", "v": self.ops} if self.phase in ("draw", "reveal") else None

    # ── Actions proposées ────────────────────────────────────────────────
    def _actions(self, user_id):
        host, out = user_id == self.host_id, []
        if not self._joined(user_id):
            return [action("join", "Rejoindre", kind="primary")] if self.summary()["open"] else []
        if self.phase == "lobby" and host:
            known = load_words()
            out.append(action("start", "À vos crayons", kind="primary", ready=len(self.players) > 1, note="Il faut au moins 2 joueurs. C'est mieux à partir de 3." if len(self.players) < 3 else None, fields=[
                field("rounds", "Combien de dessins chacun ?", list(ROUNDS.items()), self.rounds), field("seconds", "Combien de temps par dessin ?", list(DURATIONS.items()), self.seconds),
                field("themes", "Quels mots ?", [(name, name) for name in known], [name for name in self.themes if name in known], multiple=True),
                field("custom", "Vos mots à vous, séparés par des virgules (facultatif)", value=self.custom, max=MAX_CUSTOM, optional=True, wide=True)]))
        if self.phase == "pick" and user_id == self.drawer:
            out.append(action("pick", "Choisir", fields=[field("word", "Mot", [(i, word) for i, (word, _) in enumerate(self.choices)])]))
        if self.phase == "draw" and user_id != self.drawer:
            out.append(action("guess", "Envoyer", fields=[field("text", "Ta réponse", max=MAX_GUESS)]))
        if self.phase == "reveal" and user_id != self.drawer and user_id not in self.likes and self.ops:
            out.append(action("like", "J'adore ce dessin"))
        if self.phase != "over":
            out.append(action("leave", "Quitter le salon"))
        if host and self.phase not in ("lobby", "over"):
            out.append(action("finish", "Terminer la partie", kind="danger", confirm="Afficher le classement final et arrêter là ?"))
        if host and self.phase == "lobby":
            out.append(action("cancel", "Annuler la partie", kind="danger", confirm="Annuler la partie et fermer le salon ?"))
        return out + self._host_actions(user_id)

    # ── Le dessin en direct ──────────────────────────────────────────────
    def live(self, user_id, value, now):
        """Un trait, sa suite, un remplissage, un retour en arrière ou tout effacer. Les autres pages rejouent le même geste."""
        if self.phase != "draw" or user_id != self.drawer or not isinstance(value, dict) or value.get("turn") != self.turn:
            return None
        kind, v = value.get("s"), value.get("v", [])
        if not isinstance(v, list) or len(v) > 80 or not all(type(n) is int and 0 <= n <= WIDTH for n in v):
            return None
        if sum(map(len, self.ops)) > MAX_NUMBERS and kind not in ("u", "c"):
            return None
        if kind == "l" and len(v) == 4 and v[0] < COLORS and v[1] < SIZES:
            self.ops.append(["l", *v])
        elif kind == "+" and v and len(v) % 2 == 0 and self.ops and self.ops[-1][0] == "l":
            self.ops[-1] += v
        elif kind == "f" and len(v) == 3 and v[0] < COLORS:
            self.ops.append(["f", *v])
        elif kind == "u" and self.ops:
            self.ops.pop()
        elif kind == "c":
            self.ops = []
        else:
            return None
        return {"turn": self.turn, "s": kind, "v": v, "every": True}

    # ── Déroulé ──────────────────────────────────────────────────────────
    async def _do_start(self, user_id, name, values, now):
        if len(self.players) < 2:
            raise ActionError("Il faut au moins 2 joueurs. Invite un pote !")
        self.themes, self.seconds, self.rounds, self.custom = values["themes"], values["seconds"], values["rounds"], values["custom"][:MAX_CUSTOM]
        self.number, self.round = 1, 0
        for uid in self.people():
            self.tell(uid, "✏️ Gribouille commence", "Prépare tes crayons, le premier dessin arrive.", now)
        self._next_turn(now)

    def _next_turn(self, now: float) -> None:
        present = [uid for uid in self.people() if uid not in self.absent]
        self.queue = [uid for uid in self.queue if uid in present]
        if not self.queue:
            if self.round >= int(self.rounds) or len(present) < 2:
                return self._end(now)
            self.round += 1
            self.queue = random.sample(present, len(present))
            if len(self.queue) > 1 and self.queue[0] == self.drawer:
                self.queue.append(self.queue.pop(0))  # personne ne dessine deux fois de suite
        self.drawer = self.queue.pop(0)
        self.turn += 1
        self.word, self.theme, self.hints, self.ops, self.found, self.chat, self.gains, self.likes, self.why = "", "", [], [], [], [], {}, [], ""
        self.choices = self._draw()
        self.ends_at = now + PICK_SECONDS
        self._step("pick", now)
        self.tell(self.drawer, "✏️ À toi de dessiner", "Choisis ton mot sur le site.", now)

    def _draw(self) -> list[list[str]]:
        """Trois mots de thèmes différents si possible, pas encore sortis. Un des vôtres est toujours proposé."""
        words = load_words()
        ours = [word for word in dict.fromkeys(part.strip()[:40] for part in self.custom.split(",")) if plain(word)]
        fresh = {theme: [word for word in words[theme] if word not in self.used] or words[theme] for theme in self.themes if theme in words}
        out = [[random.choice(mine), OURS]] if (mine := [word for word in ours if word not in self.used]) else []
        themes = random.sample(list(fresh), len(fresh))
        while len(out) < 3:
            theme = themes[len(out) % len(themes)]
            word = random.choice(fresh[theme])
            if word not in [known for known, _ in out]:
                out.append([word, theme])
        return random.sample(out, 3)

    async def _do_pick(self, user_id, name, values, now):
        self._begin(int(values["word"]), now)

    def _begin(self, index: int, now: float) -> None:
        self.word, self.theme = self.choices[index]
        self.used = [*self.used[-400:], self.word]
        self.ends_at = now + int(self.seconds)
        self._step("draw", now)

    async def _do_guess(self, user_id, name, values, now):
        text = values["text"][:MAX_GUESS]
        if now >= self.ends_at:
            return self._reveal("", now)
        self._guess(user_id, text, now)

    def _guess(self, user_id: int, text: str, now: float) -> None:
        if self._knows(user_id):
            return self._say(user_id, text, "inside")
        near = same_word(text, self.word)
        if near == 0:
            self.found.append(user_id)
            self.right[user_id] = self.right.get(user_id, 0) + 1
            self._say(user_id, "", "found")
            if not self._searching():
                self._reveal("Tout le monde a trouvé !", now)
        else:
            self._say(user_id, text, "near" if near == 1 else "say")

    def _say(self, user_id: int, text: str, kind: str) -> None:
        self.chat = [*self.chat[-120:], [user_id, text, kind]]

    def _searching(self) -> list[int]:
        return [uid for uid in self.people() if not self._knows(uid) and uid not in self.absent]

    def _reveal(self, why: str, now: float) -> None:
        for place, uid in enumerate(self.found):
            self.gains[uid] = GAINS[place] if place < len(GAINS) else LATE
        others = [uid for uid in self.people() if uid != self.drawer and (uid not in self.absent or uid in self.found)]
        if self.found and self._joined(self.drawer):
            self.gains[self.drawer] = max(1, round(5 * len(self.found) / max(1, len(others))))
        self._count_points(self.gains)
        self.why = why or ("Temps écoulé." if self.found else "Personne n'a trouvé.")
        self.ends_at = now + REVEAL_SECONDS
        self._step("reveal", now)

    async def _do_like(self, user_id, name, values, now):
        self.likes.append(user_id)
        self.hearts[self.drawer] = self.hearts.get(self.drawer, 0) + 1

    async def _do_join(self, user_id, name, values, now):
        await super()._do_join(user_id, name, values, now)
        if self.phase != "lobby":
            self.queue.append(user_id)

    def _drop(self, user_id):
        super()._drop(user_id)
        self.queue = [uid for uid in self.queue if uid != user_id]
        self.found = [uid for uid in self.found if uid != user_id]
        self.chat = [line for line in self.chat if line[0] != user_id]

    async def _do_leave(self, user_id, name, values, now):
        await super()._do_leave(user_id, name, values, now)
        if self._cancelled or self.phase in ("lobby", "over"):
            return
        if len(self.players) < 2:
            self._end(now)
        elif self.phase in ("pick", "draw") and user_id == self.drawer:
            self._next_turn(now)
        elif self.phase == "draw" and not self._searching():
            self._reveal("Tout le monde a trouvé !" if self.found else "", now)
        await self.settle(now)

    async def _do_finish(self, user_id, name, values, now):
        self._end(now)
        await self.settle(now)

    def _end(self, now: float) -> None:
        self._unsaved = not self.test and any(self.total.values())
        self._step("over", now)

    def tick(self, now):
        if self.phase in ("pick", "draw") and self.drawer in self.absent:
            if self.phase == "draw" and self.ops:
                self._reveal(f"{self._name(self.drawer)} est parti.", now)
            else:
                self._next_turn(now)
            return True
        if self.phase == "pick":
            if now >= self.ends_at or (self.drawer < 0 and now - self.step_at >= 2):
                self._begin(random.randrange(3), now)
                return True
        elif self.phase == "draw":
            if now >= self.ends_at:
                self._reveal("", now)
                return True
            if self.test and self._robot(now):
                return True
            part = 1 - (self.ends_at - now) / int(self.seconds)
            letters = [i for i, c in enumerate(self.word) if c.isalnum() and i not in self.hints]
            wanted = min(sum(part >= moment for moment in HINTS), sum(c.isalnum() for c in self.word) // 3)
            if len(self.hints) < wanted:
                self.hints.append(random.choice(letters))
                return True
        elif self.phase == "reveal" and now >= self.ends_at:
            self._next_turn(now)
            return True
        return False

    async def settle(self, now):
        if not self._unsaved:
            return
        self._unsaved = False
        best = max(self.total.get(uid, 0) for uid in self.people())
        await records.save(self.storage, self.game_id, now, f"{self.round} tour{'s' if self.round > 1 else ''}", [
            {"user_id": uid, "name": name, "points": self.total.get(uid, 0), "won": best > 0 and self.total.get(uid, 0) == best, "detail": self._detail(uid), "stats": {"Mots trouvés": self.right.get(uid, 0), "Cœurs reçus": self.hearts.get(uid, 0)}} for uid, name in self.players])

    # ── Parties de test ──────────────────────────────────────────────────
    def add_simulated_players(self):
        self.players += [[-i, f"Robot {i}"] for i in range(1, 5)]

    def _robot(self, now: float) -> bool:
        robots = [uid for uid in self._searching() if uid < 0]
        if not robots or random.random() > .12:
            return False
        self._guess(random.choice(robots), self.word if random.random() < .3 else random.choice(random.choice(list(load_words().values()))), now)
        return True

    def test_actions(self, user_id, now):
        return [action("found", "Tous les robots trouvent"), action("end", "Finir ce dessin")] if self.phase == "draw" else []

    async def act_test(self, user_id, action_id, data, now):
        check_action(self.test_actions(user_id, now) if self.test else [], action_id, data)
        for uid in self._searching() if action_id == "found" else []:
            if uid < 0 and self.phase == "draw":
                self._guess(uid, self.word, now)
        if action_id == "end":
            self._reveal("", now)

    @classmethod
    async def score_page(cls, storage, user_id: int) -> dict[str, Any]:
        return await records.score_page(storage, cls, user_id)

    @classmethod
    async def player_page(cls, storage, user_id: int) -> dict[str, Any]:
        return await records.player_page(storage, cls, user_id)
