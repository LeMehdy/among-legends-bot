"""Classement à l'aveugle, en duel : dix noms arrivent un par un, chacun les place de 1 à 10 sans connaître la suite."""
from __future__ import annotations

import logging
import random
from pathlib import Path
from typing import Any

import yaml

from web.games.imposteur import WordImpostor, load_themes
from web.rooms import ActionError, PartyGame, action, check_action, field

LOGGER = logging.getLogger(__name__)
CONFIG = Path(__file__).resolve().parents[2] / "config"
SIZE = 10
TOPS, OPINION = "tops", "avis"
KINDS = {TOPS: "Vrais top 10", OPINION: "Nos avis"}
POINTS = (3, 2, 1)  # à la bonne place, à une place près, à deux places près
BEST = SIZE * POINTS[0]
WORST_GAP = SIZE * SIZE // 2  # écart total entre deux classements opposés
DEFAULT_QUESTION = "Du meilleur au pire"
PRIVATE_THEME = "Notre groupe"


def load_tops() -> list[dict[str, Any]]:
    raw = yaml.safe_load((CONFIG / "tops.yaml").read_text(encoding="utf-8"))
    return [{**top, "items": [[part.strip() for part in item.split("|")] if "|" in item else [item, ""] for item in top["items"]]} for top in raw]


def load_opinions() -> dict[str, list[str]]:
    """Éléments à classer, par thème de L'Imposteur. Les thèmes trop courts sont écartés."""
    themes = {name: sorted({word for pair in pairs for word in pair}) for name, pairs in load_themes(WordImpostor.private).items()}
    return {name: words for name, words in themes.items() if len(words) >= SIZE}


def places(items: list[list[str]]) -> dict[str, set[int]]:
    """Places acceptées pour chaque élément : plusieurs en cas d'égalité."""
    return {text: {i for i, (_, other) in enumerate(items) if i == rank or (value and other == value)} for rank, (text, value) in enumerate(items)}


def gap(at: int, right: set[int]) -> int:
    return min(abs(at - place) for place in right)


def worth(distance: int) -> int:
    return POINTS[distance] if distance < len(POINTS) else 0


class BlindRanking(PartyGame):
    game_id = "classement"
    game_name = "Classement à l'aveugle"
    MAX_PLAYERS = 2
    LABELS = {"lobby": "Lobby", "place": "Classement", "result": "Révélation", "over": "Terminé"}
    WAIT = {"place": 45, "result": 60}
    SAVED = ("kind", "families", "themes", "title", "hint", "source", "truth", "order", "step", "boards", "seats", "points", "wins", "used")
    KEPT = ("kind", "families", "themes", "used")

    def __init__(self, storage) -> None:
        super().__init__(storage)
        self.kind = TOPS
        self.families = list(dict.fromkeys(top["family"] for top in load_tops()))
        self.themes = [name for name in load_opinions()]
        self.title = self.hint = self.source = ""
        self.truth: list[list[str]] = []  # [élément, valeur] du 1er au 10e, vide pour un avis
        self.order: list[str] = []  # ordre d'arrivée, le même pour les deux joueurs
        self.step = 0
        self.boards: dict[int, list[str | None]] = {}
        self.seats: list[int] = []
        self.points: dict[int, int] = {}  # de la manche
        self.wins: dict[int, int] = {}
        self.used: list[str] = []

    @classmethod
    async def setup(cls, storage):
        async with storage._lock:
            await storage._db.execute("CREATE TABLE IF NOT EXISTS classement_rounds(id INTEGER PRIMARY KEY, played_at REAL NOT NULL, kind TEXT NOT NULL, title TEXT NOT NULL, affinity INTEGER NOT NULL)")
            await storage._db.execute("CREATE TABLE IF NOT EXISTS classement_players(round_id INTEGER NOT NULL, user_id INTEGER NOT NULL, name TEXT NOT NULL, points INTEGER NOT NULL, exact INTEGER NOT NULL, won INTEGER NOT NULL, PRIMARY KEY(round_id,user_id))")
            await storage._db.commit()

    # ── Écrans ───────────────────────────────────────────────────────────
    def view(self, user_id, now):
        view = {"phase": self.LABELS[self.phase], "intro": self._intro(user_id), "calm": True, "elapsed": None, "players": self._players(), "size": self.MAX_PLAYERS, "cards": [],
                "actions": self._actions(user_id), "ladder": self._ladder(user_id)}
        if self.phase == "over":
            view["scores"] = [{"name": name, "total": self.total.get(uid, 0), "detail": f"{self.wins.get(uid, 0)} manche{'s' if self.wins.get(uid, 0) > 1 else ''} gagnée{'s' if self.wins.get(uid, 0) > 1 else ''}", "lines": []} for uid, name in self._ranking()]
            view["table"], view["notes"] = None, []
        return view

    def _intro(self, user_id: int) -> str:
        if self.phase == "lobby":
            return "Un duel : dix noms arrivent un par un, et tu les places de 1 à 10 sans connaître la suite." if self._joined(user_id) or len(self.players) < 2 else "Ce duel est complet. Tu peux le regarder."
        if self.phase == "place":
            return "Une place choisie ne se change plus." if user_id in self.seats else "Tu regardes ce duel. Les classements s'affichent à la fin."
        if self.phase == "result":
            return "Les classements sont dévoilés."
        return "Partie terminée. L'hôte peut relancer une partie."

    def _players(self):
        rows = []
        for uid, name in self.players:
            tags = self._tags(uid)
            if self.phase == "result":  # le score se découvre à la fin de la révélation
                tags = [tag for tag in tags if "point" not in tag]
            if self.phase == "place":
                tags.append("Réfléchit" if uid in self._awaited() else "A placé")
            rows.append({"id": uid, "name": name, "tags": tags})
        return rows

    def _ladder(self, user_id: int) -> dict[str, Any] | None:
        """L'échelle à dix places. Le classement de l'autre et la vraie réponse n'arrivent qu'à la fin."""
        if self.phase in ("lobby", "over"):
            return None
        data = {"round": self.number, "kind": self.kind, "title": self.title, "hint": self.hint}
        if self.phase == "result":
            return {**data, "result": self._result()}
        waiting = [self._name(uid) for uid in self._awaited()]
        return {**data, "step": self.step, "size": SIZE, "item": self.order[self.step], "slots": self.boards.get(user_id), "can_place": user_id in self._awaited(), "waiting": waiting}

    def _result(self) -> dict[str, Any]:
        names = [self._name(uid) for uid in self.seats]
        if self.kind == OPINION:
            rows = [{"cells": [self.boards[uid][i] for uid in self.seats], "same": len({self.boards[uid][i] for uid in self.seats}) == 1} for i in range(SIZE)]
            affinity = self._affinity()
            text = "Vous êtes la même personne ?" if affinity >= 85 else "Vous vous entendez bien !" if affinity >= 60 else "Il y a débat." if affinity >= 35 else "Vous n'êtes d'accord sur rien !"
            return {"names": names, "rows": rows, "title": f"{affinity} % d'accord", "text": text, "source": "", "scores": None}
        right = places(self.truth)
        rows = []
        for text, value in self.truth:
            marks = []
            for uid in self.seats:
                at = self.boards[uid].index(text)
                marks.append({"at": at + 1, "points": worth(gap(at, right[text]))})
            rows.append({"text": text, "value": value, "marks": marks})
        best = max(self.points.values())
        winners = [self._name(uid) for uid in self.seats if self.points[uid] == best]
        text = "Sans faute, c'est énorme !" if best == BEST else f"Score total : {' et '.join(f'{self._name(uid)} {self.total.get(uid, 0)}' for uid in self.seats)}."
        return {"names": names, "rows": rows, "title": f"{winners[0]} gagne !" if len(winners) == 1 else "Égalité !", "text": text, "source": self.source, "scores": [self.points[uid] for uid in self.seats], "best": BEST}

    # ── Actions proposées ────────────────────────────────────────────────
    def _actions(self, user_id):
        host, out = user_id == self.host_id, []
        if not self._joined(user_id):
            return [action("join", "Rejoindre le duel", kind="primary")] if self.summary()["open"] else []
        if self._between_rounds:
            if host:
                families, themes = list(dict.fromkeys(top["family"] for top in load_tops())), load_opinions()
                out.append(action("start", "Lancer le duel" if self.phase == "lobby" else "Manche suivante", kind="primary", ready=len(self.players) > 1, note="Il manque un adversaire." if len(self.players) < 2 else None, fields=[
                    field("kind", "Qu'est-ce qu'on classe ?", list(KINDS.items()), self.kind),
                    field("families", "Les vrais top 10, tirés au hasard dans", [(name, name) for name in families], [name for name in self.families if name in families], multiple=True),
                    field("themes", "Vos avis sur", [(name, name) for name in themes], [name for name in self.themes if name in themes], multiple=True)]))
            elif self.phase == "result" and self.stalled:
                out.append(action("next", "Lancer la manche suivante", kind="primary"))
            out.append(action("leave", "Quitter le salon"))
        if self.phase == "place" and user_id in self.seats:
            if user_id in self._awaited():
                out.append(action("place", "Placer", fields=[field("slot", "Place", [(i, str(i + 1)) for i, text in enumerate(self.boards[user_id]) if text is None], look="ladder")]))
            elif self.stalled:
                late = " et ".join(self._name(uid) for uid in self._awaited())
                out.append(action("skip", f"Placer au hasard pour {late}", confirm=f"{late} ne répond plus ? Le nom ira sur une place libre au hasard."))
        if host and self.phase == "result":
            out.append(action("finish", "Terminer la partie", confirm="Afficher le classement final et arrêter là ?"))
        if host and self.phase not in ("result", "over"):
            out.append(action("cancel", "Annuler la partie", kind="danger", confirm="Annuler la partie et fermer le salon ?"))
        return out + self._host_actions(user_id)

    def _awaited(self):
        return [uid for uid in self.seats if self.order[self.step] not in self.boards[uid]] if self.phase == "place" else []

    # ── Déroulé ──────────────────────────────────────────────────────────
    async def _do_start(self, user_id, name, values, now):
        self.kind, self.families, self.themes = values["kind"], values["families"], values["themes"]
        await self._new_round(now)

    async def _do_next(self, user_id, name, values, now):
        await self._new_round(now)

    async def _new_round(self, now):
        if len(self.players) < 2:
            raise ActionError("Il faut 2 joueurs. Invite un pote !")
        if self.kind == TOPS:
            tops = {top["name"]: top for top in load_tops() if top["family"] in self.families}
            top = tops[await self._least_seen(list(tops))]
            self.title, self.hint, self.source, self.truth = top["name"], f"{top['hint']}. Le 1er en haut.", top["source"], top["items"]
            self.order = [text for text, _ in top["items"]]
        else:
            opinions = load_opinions()
            questions = yaml.safe_load((CONFIG / "avis.yaml").read_text(encoding="utf-8"))
            wanted = {f"{theme} : {question}": theme for theme in self.themes if theme in opinions for question in questions.get(theme, [DEFAULT_QUESTION])}
            if not wanted:
                raise ActionError("Choisis au moins un thème.")
            title = await self._least_seen(list(wanted))
            self.title, self.hint, self.source, self.truth = title, "Pas de bonne réponse. Le 1er en haut.", "", []
            self.order = random.sample(opinions[wanted[title]], SIZE)
        random.shuffle(self.order)
        self.used.append(self.title)
        self.seats = self.people()
        self.boards, self.points, self.step = {uid: [None] * SIZE for uid in self.seats}, {}, 0
        self.number += 1
        self._step("place", now)
        for uid in self.seats:
            self.tell(uid, "🏆 Le duel commence", "Le premier nom est arrivé sur le site.", now)

    async def _least_seen(self, titles: list[str]) -> str:
        """Au hasard parmi ce qui n'a pas encore servi, sinon ce qui est sorti il y a le plus longtemps."""
        rows = await (await self.storage._db.execute("SELECT title FROM classement_rounds ORDER BY id DESC LIMIT 300")).fetchall()
        seen = {title: rank for rank, title in enumerate([*(row["title"] for row in reversed(rows)), *self.used])}
        fresh = [title for title in titles if title not in seen]
        if not fresh:
            return min(titles, key=seen.get)
        # La famille ou le thème d'abord : un thème à trois questions ne sort pas trois fois plus.
        groups: dict[str, list[str]] = {}
        families = {top["name"]: top["family"] for top in load_tops()}
        for title in fresh:
            groups.setdefault(families.get(title) or title.split(" : ")[0], []).append(title)
        return random.choice(random.choice(list(groups.values())))

    async def _do_place(self, user_id, name, values, now):
        self.boards[user_id][int(values["slot"])] = self.order[self.step]
        if self.test:
            for uid in self._awaited():
                if uid < 0:
                    self._place_anywhere(uid)
        await self._go_on(now)

    def _place_anywhere(self, user_id: int) -> None:
        board = self.boards[user_id]
        board[random.choice([i for i, text in enumerate(board) if text is None])] = self.order[self.step]

    async def _do_skip(self, user_id, name, values, now):
        for uid in self._awaited():
            self._place_anywhere(uid)
        await self._go_on(now)

    async def _go_on(self, now):
        if self._awaited():
            return
        if self.step + 1 < SIZE:
            self.step += 1
            self._step("place", now)
        else:
            await self._end_round(now)

    def _exact(self, user_id: int) -> int:
        right = places(self.truth)
        return sum(at in right[text] for at, text in enumerate(self.boards[user_id])) if self.truth else 0

    def _affinity(self) -> int:
        one, two = (self.boards[uid] for uid in self.seats)
        return round(100 * (1 - sum(abs(at - two.index(text)) for at, text in enumerate(one)) / WORST_GAP))

    async def _end_round(self, now):
        won: list[int] = []
        if self.kind == TOPS:
            right = places(self.truth)
            self.points = {uid: sum(worth(gap(at, right[text])) for at, text in enumerate(self.boards[uid])) for uid in self.seats}
            self._count_points(self.points)
            best = max(self.points.values())
            won = [uid for uid in self.seats if self.points[uid] == best]
            won = won if len(won) == 1 else []
            for uid in won:
                self.wins[uid] = self.wins.get(uid, 0) + 1
        self._step("result", now)
        if not self.test:
            try:
                async with self.storage._lock:
                    row = await self.storage._db.execute("INSERT INTO classement_rounds(played_at,kind,title,affinity) VALUES(?,?,?,?)", (now, self.kind, self.title, self._affinity()))
                    await self.storage._db.executemany("INSERT INTO classement_players VALUES(?,?,?,?,?,?)", [(row.lastrowid, uid, self._name(uid), self.points.get(uid, 0), self._exact(uid), uid in won) for uid in self.seats])
                    await self.storage._db.commit()
            except Exception:
                LOGGER.exception("Duel de classement non enregistré")

    # ── Parties de test ──────────────────────────────────────────────────
    def add_simulated_players(self):
        self.players.append([-1, "Robot 1"])

    def test_actions(self, user_id, now):
        return [action("robots", "Finir la manche au hasard", note="Tout le monde place le reste au hasard. Sinon, le robot joue juste après toi.")] if self.phase == "place" else []

    async def act_test(self, user_id, action_id, data, now):
        check_action(self.test_actions(user_id, now) if self.test else [], action_id, data)
        while self.phase == "place":
            await self._do_skip(user_id, "", {}, now)

    # ── Pages des scores et des profils ──────────────────────────────────
    @classmethod
    async def score_page(cls, storage, user_id: int) -> dict[str, Any]:
        db = storage._db
        rows = await (await db.execute("SELECT p.user_id,MAX(p.name) name,SUM(p.points) points,COUNT(*) games,SUM(p.won) wins FROM classement_players p JOIN classement_rounds r ON r.id=p.round_id WHERE r.kind=? GROUP BY p.user_id ORDER BY points DESC,name COLLATE NOCASE LIMIT 50", (TOPS,))).fetchall()
        history = []
        for item in await (await db.execute("SELECT * FROM classement_rounds ORDER BY id DESC LIMIT 12")).fetchall():
            players = await (await db.execute("SELECT * FROM classement_players WHERE round_id=? ORDER BY points DESC,name", (item["id"],))).fetchall()
            history.append({"date": item["played_at"] * 1000, "won": True, "title": item["title"], "players": [{"name": p["name"], "role": f"{p['exact']} place{'s' if p['exact'] > 1 else ''} exacte{'s' if p['exact'] > 1 else ''}" if item["kind"] == TOPS else f"{item['affinity']} % d'accord", "points": p["points"]} for p in players]})
        return {"game": cls.game_name, "season": "Classement", "unit": "Manches", "board": [{**dict(row), "me": row["user_id"] == user_id} for row in rows], "history": history}

    @classmethod
    async def player_page(cls, storage, user_id: int) -> dict[str, Any]:
        rows = await (await storage._db.execute("SELECT p.*,r.played_at,r.kind,r.title,r.affinity,(SELECT MAX(o.name) FROM classement_players o WHERE o.round_id=r.id AND o.user_id<>p.user_id) rival FROM classement_players p JOIN classement_rounds r ON r.id=p.round_id WHERE p.user_id=? ORDER BY r.id DESC", (user_id,))).fetchall()
        tops, opinions = [row for row in rows if row["kind"] == TOPS], [row for row in rows if row["kind"] == OPINION]
        stats = [] if not rows else [["Duels", str(len(tops))], ["Duels gagnés", str(sum(row["won"] for row in tops))], ["Meilleur score", f"{max(row['points'] for row in tops)} sur {BEST}" if tops else "–"], ["Places exactes", str(sum(row["exact"] for row in tops))]]
        if opinions:
            match = max(opinions, key=lambda row: row["affinity"])
            stats.append(["Meilleure entente", f"{match['rival']}, {match['affinity']} %"])
        history = [{"date": row["played_at"] * 1000, "won": bool(row["won"]), "role": row["title"], "points": row["points"]} for row in tops[:8]]
        return {"game": cls.game_name, "stats": stats, "roles": [], "history": history, "badges": [], "count": len(tops) + len(opinions)}
