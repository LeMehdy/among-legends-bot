"""Le jeu de l'imposteur : la meute a le même mot, l'imposteur a un mot proche sans le savoir, le SadDoggo n'en a aucun. Se joue entièrement sur le site."""
from __future__ import annotations

import logging
import random
import re
import unicodedata
from collections import Counter
from difflib import SequenceMatcher
from itertools import combinations
from pathlib import Path
from typing import Any

import yaml

from web.rooms import ActionError, PartyGame, action, check_action, field, together

ROOT = Path(__file__).resolve().parents[2]
LOGGER = logging.getLogger(__name__)
MIN_PLAYERS, MAX_PLAYERS = 3, 6
WAIT = {"clues": 60, "vote": 120, "guess": 60, "result": 60}  # après ce délai, tout le monde peut débloquer la partie
RECENT_ROUNDS = 300  # un mot ne revient pas avant ce nombre de manches, sauf si les thèmes choisis sont épuisés
MAX_CLUE = 25
MEUTE, IMPOSTEUR, SADDOGGO = "meute", "imposteur", "saddoggo"
WIN, FLAIR, SURVIVED, LASTED, STOLEN, CONSOLED = 2, 1, 1, 2, 3, 1  # meute gagnante, infiltré visé dès le premier vote, élimination évitée, encore là à la fin, mot deviné par le SadDoggo, par l'imposteur
SADDOGGO_MIN = 4
LABELS = {"lobby": "Lobby", "clues": "Indices", "vote": "Vote", "guess": "Dernière chance", "result": "Résultat", "over": "Terminé"}
WAS = {MEUTE: "était dans la meute", IMPOSTEUR: "était l'imposteur", SADDOGGO: "était le SadDoggo"}
ROLES = {MEUTE: "Meute", IMPOSTEUR: "Imposteur", SADDOGGO: "SadDoggo"}
PRIVATE_THEMES = "imposteur-prive.yaml"  # à côté de la base du site, jamais envoyé sur GitHub
ROBOT_CLUES = ("rond", "grand", "connu", "bizarre", "chaud", "rapide", "souvent", "dehors", "week-end", "enfant", "bruit", "cher", "drôle", "couleur", "vieux", "maison", "petit", "léger", "dangereux", "soir",
               "partout", "vacances", "ami", "rouge", "froid", "classique", "important", "simple", "long", "beau")


def load_themes(private: Path | None = None) -> dict[str, list[tuple[str, str]]]:
    """Paires « mot / mot proche » par thème. Un thème écrit sans « / » associe tous ses mots entre eux."""
    raw = yaml.safe_load((ROOT / "config" / "imposteur.yaml").read_text(encoding="utf-8"))
    if private and private.exists():
        try:
            raw = {**(yaml.safe_load(private.read_text(encoding="utf-8")) or {}), **raw}
        except (yaml.YAMLError, TypeError):
            LOGGER.exception("Thèmes privés illisibles, ignorés")
    return {theme: [tuple(p.split(" / ")) for p in words] if all(" / " in p for p in words) else list(combinations(words, 2)) for theme, words in raw.items()}


def simple(text: str) -> str:
    """Pour comparer deux mots sans tenir compte des accents, des majuscules ni des espaces."""
    return re.sub(r"[^a-z0-9]", "", unicodedata.normalize("NFD", text.lower().replace("œ", "oe")))


def without_article(text: str) -> str:
    return simple(re.sub(r"^\s*(?:(?:les?|la|une?|des|du)\s+|l['’])", "", text.lower()))


def is_the_word(answer: str, word: str, others: list[str]) -> bool:
    """Accepte une petite faute, sauf si la réponse ressemble encore plus à un autre mot du thème."""
    said = without_article(answer)

    def closeness(target):
        return SequenceMatcher(None, said, without_article(target)).ratio()
    return bool(said) and closeness(word) >= 0.85 and all(closeness(word) > closeness(other) for other in others if other != word)


def gives_the_word_away(clue: str, word: str) -> bool:
    said = simple(clue)
    parts = [simple(word), *(p for p in map(simple, word.split()) if len(p) >= 4)]
    return any(part in said or (len(said) >= 4 and said in part) for part in parts)


class WordImpostor(PartyGame):
    game_id = "imposteur"
    game_name = "L'Imposteur"
    MAX_PLAYERS, LABELS, WAIT = MAX_PLAYERS, LABELS, WAIT
    SAVED = ("themes", "turns", "saddoggo", "word", "other", "theme", "roles", "seats", "out", "columns", "queue", "clues", "suspects", "votes", "tally", "guesses", "found", "outcome",
             "gains", "used", "news", "ballot", "survived", "sharp")
    KEPT = ("themes", "turns", "saddoggo", "used")

    def __init__(self, storage):
        super().__init__(storage)
        self.themes, self.turns, self.saddoggo = ["Animaux", "Nourriture", "Objets du quotidien"], 1, False
        self.word = self.other = self.theme = self.outcome = self.news = ""
        self.roles: dict[int, str] = {}
        self.seats: list[int] = []  # joueurs de la manche, dans l'ordre de passage
        self.out: list[int] = []  # éliminés
        self.columns: list[str] = []  # un titre par tour d'indices
        self.queue: list[list[int]] = []  # [joueur, colonne] : qui doit encore donner un indice
        self.clues: list[list] = []  # [joueur, colonne, mot]
        self.suspects: list[int] = []  # joueurs contre qui on peut voter
        self.votes: dict[int, int] = {}
        self.tally: dict[int, list[int]] = {}  # [bons votes, votes] de la manche
        self.gains: dict[int, list[list]] = {}  # [raison, points] de la manche
        self.guesses: dict[int, str] = {}  # mot tenté par un infiltré éliminé
        self.found: list[int] = []  # ceux qui ont trouvé
        self.ballot: dict[int, int] = {}  # le dernier vote compté
        self.survived: dict[int, int] = {}  # éliminations évitées par chaque infiltré
        self.sharp: list[int] = []  # membres de la meute qui ont visé un infiltré dès le premier vote
        self.used: list[str] = []

    @classmethod
    async def setup(cls, storage):
        async with storage._lock:
            await storage._db.execute("CREATE TABLE IF NOT EXISTS imposteur_rounds(id INTEGER PRIMARY KEY, played_at REAL NOT NULL, theme TEXT NOT NULL, word TEXT NOT NULL, other TEXT NOT NULL, outcome TEXT NOT NULL)")
            await storage._db.execute("CREATE TABLE IF NOT EXISTS imposteur_players(round_id INTEGER NOT NULL, user_id INTEGER NOT NULL, name TEXT NOT NULL, role TEXT NOT NULL, good_votes INTEGER NOT NULL, votes INTEGER NOT NULL, points INTEGER NOT NULL, PRIMARY KEY(round_id,user_id))")
            columns = [row["name"] for row in await (await storage._db.execute("PRAGMA table_info(imposteur_players)")).fetchall()]
            if "won" not in columns:  # avant, marquer des points voulait dire gagner
                await storage._db.execute("ALTER TABLE imposteur_players ADD COLUMN won INTEGER NOT NULL DEFAULT 0")
                await storage._db.execute("UPDATE imposteur_players SET won=points>0")
            await storage._db.commit()
        cls.private = Path((await (await storage._db.execute("PRAGMA database_list")).fetchone())["file"] or ".").parent / PRIVATE_THEMES

    private: Path | None = None

    # ── Joueurs ──────────────────────────────────────────────────────────
    @property
    def _alive(self) -> list[int]:
        return [uid for uid in self.seats if uid not in self.out]

    @property
    def points(self) -> dict[int, int]:
        return {uid: sum(n for _, n in lines) for uid, lines in self.gains.items() if lines}

    def _holder(self, role: str) -> int | None:
        return next((uid for uid in self.seats if self.roles[uid] == role), None)

    # ── Écrans ───────────────────────────────────────────────────────────
    def view(self, user_id, now):
        # L'imposteur ne doit pas savoir qui il est : rien ici ne distingue son écran de ceux de la meute.
        ended = self.phase in ("result", "over")
        sad = not ended and self.roles.get(user_id) == SADDOGGO and user_id in self.seats
        view = {"phase": LABELS[self.phase], "intro": self._intro(), "headline": self._headline(user_id), "headline_image": "dog12" if sad else None, "calm": True,
                "players": self._players(), "size": MAX_PLAYERS, "elapsed": None, "cards": [], "actions": self._actions(user_id), "circle": self._circle(user_id)}
        if ended:
            view.update(self._results())
        return view

    def _intro(self) -> str:
        if self.phase == "lobby":
            return f"Il faut {MIN_PLAYERS} à {MAX_PLAYERS} joueurs. L'hôte choisit les thèmes et lance la manche."
        if self.phase == "result":
            return f"Manche {self.number} terminée. Un nouveau joueur peut entrer avant la suivante."
        if self.phase == "over":
            return "Partie terminée. Voici le classement final. L'hôte peut relancer une partie avec tout le monde."
        lines = [self.news, f"Thème : {self.theme}." + (" Un SadDoggo se cache parmi vous." if self._holder(SADDOGGO) is not None and self._holder(SADDOGGO) not in self.out else "")]
        if self.phase == "clues":
            lines.append(f"C'est à {self._name(self.queue[0][0])} de donner un indice.")
        elif self.phase == "vote":
            lines.append("Débattez, puis votez pour éliminer quelqu'un." if len(self.suspects) == len(self._alive) else "Votez à nouveau, seulement parmi les suspects.")
        else:
            lines.append(f"{self._name(self.out[-1])} a une dernière chance : deviner le mot de la meute.")
        return "\n".join(line for line in lines if line)

    def _headline(self, user_id: int) -> str | None:
        if self.phase in ("result", "over"):
            sad, fake = self._holder(SADDOGGO), self._name(self._holder(IMPOSTEUR))
            won = {MEUTE: "La meute gagne !", "infiltres": f"{together([self._name(uid) for uid in self._alive if self.roles[uid] != MEUTE])} gagne{'nt' if sum(self.roles[uid] != MEUTE for uid in self._alive) > 1 else ''} !",
                   SADDOGGO: f"{self._name(sad)} a deviné le mot et gagne !"}[self.outcome]
            return f"{won}\nLa meute avait « {self.word} ».\n{fake} avait « {self.other} »."
        if self.phase == "lobby" or user_id not in self.seats:
            return None
        return {MEUTE: self.word, IMPOSTEUR: self.other, SADDOGGO: "Tu es le SadDoggo : tu n'as pas de mot !"}[self.roles[user_id]]

    def _players(self):
        rows = []
        for uid, name in self.players:
            tags = self._tags(uid)
            if self.phase in ("clues", "vote", "guess"):
                if uid not in self.seats:
                    tags.append("Jouera à la prochaine manche")
                elif uid in self.out:
                    tags.append("En train de deviner" if self.phase == "guess" and uid == self.out[-1] else "Éliminé")
                elif self.phase == "clues" and self.queue[0][0] == uid:
                    tags.append("Donne son indice")
                elif self.phase == "vote":
                    tags.append("A voté" if uid in self.votes else "Vote en attente")
            rows.append({"id": uid, "name": name, "tags": tags})
        return rows

    def _circle(self, user_id: int):
        """La table : chacun sa place, ses indices en bulles, et le dernier vote. `own` : les actions faites sur la table."""
        if not self.seats or self.phase in ("lobby", "over"):
            return None
        ended, offered = self.phase == "result", self._actions(user_id)
        can = next((a["id"] for a in offered if a["id"] in ("clue", "vote", "guess")), None)
        role = self.roles.get(user_id) if user_id in self.seats else None
        speaking = self.queue[0][0] if self.queue else None
        seats = [{"id": uid, "name": self._name(uid), "me": uid == user_id, "speaking": uid == speaking, "clues": [[self.columns[c], text] for who, c, text in self.clues if who == uid],
                  "out": uid in self.out, "role": self.roles[uid] if ended or uid in self.out else None, "guessing": self.phase == "guess" and uid == self.out[-1],
                  "voted": self.phase == "vote" and uid in self.votes, "choice": can == "vote" and uid in self.suspects and uid != user_id,
                  "against": [self._name(voter) for voter, target in self.ballot.items() if target == uid]} for uid in self.seats]
        return {"number": self.number, "step": self.phase, "turn": self.columns[-1], "theme": self.theme, "news": self.news, "sad": role == SADDOGGO,
                "word": {MEUTE: self.word, IMPOSTEUR: self.other}.get(role), "can": can, "mine": self.votes.get(user_id), "max": 60 if can == "guess" else MAX_CLUE, "seats": seats, "own": ["clue", "vote", "guess"]}

    def _results(self):
        scores = []
        for uid, name in self._ranking():
            played = uid in self.seats
            scores.append({"name": name, "total": self.total.get(uid, 0), "detail": ROLES[self.roles[uid]] if played else "N'a pas joué cette manche", "lines": self.gains.get(uid) or [["Cette manche", 0]] if played else []})
        notes = [{"title": f"La dernière chance de {self._name(uid)}", "text": f"A proposé « {text} » : {'trouvé !' if uid in self.found else 'raté.'}"} for uid, text in self.guesses.items()]
        return {"scores": scores, "table": None, "notes": notes}

    # ── Actions proposées ────────────────────────────────────────────────
    def _settings(self):
        themes = load_themes(self.private)
        return [field("themes", "Thèmes", [(name, name) for name in themes], [t for t in self.themes if t in themes], multiple=True),
                field("saddoggo", f"SadDoggo (dès {SADDOGGO_MIN} joueurs)", [("no", "Sans SadDoggo"), ("yes", "Avec un SadDoggo")], "yes" if self.saddoggo else "no"),
                field("turns", "Indices avant chaque vote", [("1", "1 indice chacun"), ("2", "2 indices chacun"), ("3", "3 indices chacun")], str(self.turns))]

    def _actions(self, user_id):
        host, out = user_id == self.host_id, []
        if not self._joined(user_id):
            return [action("join", "Rejoindre la partie", kind="primary")] if self.summary()["open"] else []
        if self._between_rounds:
            if host:
                missing = MIN_PLAYERS - len(self.players)
                note = f"Il manque encore {missing} joueur{'s' if missing > 1 else ''}." if missing > 0 else None
                out.append(action("start", "Lancer la manche" if self.phase == "lobby" else "Manche suivante", kind="primary", ready=missing <= 0, note=note, fields=self._settings()))
            elif self.phase == "result" and self.stalled:
                out.append(action("next", "Lancer la manche suivante", kind="primary"))
            out.append(action("leave", "Quitter le salon"))
        elif user_id in self.seats:
            alive = user_id not in self.out
            if self.phase == "clues" and self.queue[0][0] == user_id:
                out.append(action("clue", "Donner cet indice", kind="primary", note="Assez précis pour te faire reconnaître par la meute, assez vague pour ne pas donner le mot.", fields=[field("text", "Ton indice, en un seul mot", max=MAX_CLUE)]))
            if self.phase == "vote" and alive:
                mine = self.votes.get(user_id)
                out.append(action("vote", "Voter" if mine is None else "Changer mon vote", kind="primary" if mine is None else "plain",
                                  fields=[field("who", "Qui veux-tu éliminer ?", [(uid, self._name(uid)) for uid in self.suspects if uid != user_id], None if mine is None else str(mine))]))
            if self.phase == "guess" and user_id == self.out[-1]:
                out.append(action("guess", "Tenter ma chance", kind="primary", note=f"Un seul essai, pour {STOLEN if self.roles[user_id] == SADDOGGO else CONSOLED} point{'s' if self.roles[user_id] == SADDOGGO else ''}. Les petites fautes sont acceptées.", fields=[field("text", "Quel est le mot de la meute ?", max=60)]))
            if self.stalled:
                out.append(action("skip", {"clues": f"Passer le tour de {self._name(self.queue[0][0]) if self.queue else ''}", "vote": "Compter les votes sans attendre", "guess": "Continuer sans attendre"}[self.phase],
                                  confirm="On continue sans attendre ?"))
        if host and self.phase == "result":
            out.append(action("finish", "Terminer la partie", confirm="Afficher le classement final et arrêter là ?"))
        if host and self.phase not in ("result", "over"):
            out.append(action("cancel", "Annuler la partie", kind="danger", confirm="Annuler la partie et fermer le salon ?"))
        return out + self._host_actions(user_id)

    def _awaited(self):
        return {"clues": [self.queue[0][0]] if self.queue else [], "vote": [uid for uid in self._alive if uid not in self.votes], "guess": self.out[-1:]}.get(self.phase, [])

    # ── Déroulé ──────────────────────────────────────────────────────────
    async def _do_start(self, user_id, name, values, now):
        self.themes, self.turns, self.saddoggo = values["themes"], int(values["turns"]), values["saddoggo"] == "yes"
        await self._new_round(now)

    async def _do_next(self, user_id, name, values, now):
        await self._new_round(now)

    async def _new_round(self, now):
        if len(self.players) < MIN_PLAYERS:
            raise ActionError(f"Il faut au moins {MIN_PLAYERS} joueurs.")
        if self.saddoggo and len(self.players) < SADDOGGO_MIN:
            raise ActionError(f"Le SadDoggo ne joue qu'à partir de {SADDOGGO_MIN} joueurs.")
        self.theme, pair = await self._pick_pair()
        self.used.append(self._key(pair))
        self.word, self.other = random.sample(pair, 2)
        self.seats = [uid for uid, _ in self.players]
        random.shuffle(self.seats)
        self._deal()
        self.out, self.columns, self.clues, self.votes, self.tally, self.gains = [], [], [], {}, {}, {}
        self.guesses, self.found, self.ballot, self.survived, self.sharp = {}, [], {}, {}, []
        self.outcome = self.news = ""
        self.number += 1
        self._ask_clues(now, "🎭 Nouvelle manche", "Regarde ta carte sur le site.")

    def _deal(self, impostor: int | None = None):
        impostor = impostor or random.choice(self.seats)
        self.roles = {uid: IMPOSTEUR if uid == impostor else MEUTE for uid in self.seats}
        if self.saddoggo:
            self.roles[random.choice([uid for uid in self.seats if uid != impostor])] = SADDOGGO
            # Sans mot ni indice à écouter, ouvrir la manche serait injouable.
            if self.roles[self.seats[0]] == SADDOGGO:
                self.seats.append(self.seats.pop(0))

    @staticmethod
    def _key(pair) -> str:
        return " / ".join(sorted(pair))

    async def _pick_pair(self):
        themes = load_themes(self.private)
        pairs = [(theme, pair) for theme in self.themes for pair in themes.get(theme, ())]
        if not pairs:
            raise ActionError("Choisis au moins un thème.")
        rows = await (await self.storage._db.execute("SELECT word,other FROM imposteur_rounds ORDER BY id DESC LIMIT ?", (RECENT_ROUNDS,))).fetchall()
        # Du plus ancien au plus récent : si tout a déjà servi, on reprend la paire jouée il y a le plus longtemps.
        seen = {key: rank for rank, key in enumerate([*(self._key((row["word"], row["other"])) for row in reversed(rows)), *self.used])}
        fresh = [item for item in pairs if self._key(item[1]) not in seen]
        if not fresh:
            return min(pairs, key=lambda item: seen[self._key(item[1])])
        # Le thème d'abord : ils sortent aussi souvent les uns que les autres.
        theme = random.choice(sorted({theme for theme, _ in fresh}))
        return random.choice([item for item in fresh if item[0] == theme])

    def _ask_clues(self, now, title, text, only=None):
        """Ouvre un ou plusieurs tours d'indices. Seuls les joueurs `only` parlent en cas d'égalité."""
        first = len(self.columns)
        self.columns += ["Égalité"] if only else [f"Tour {sum(c != 'Égalité' for c in self.columns) + n}" for n in range(1, self.turns + 1)]
        speakers = only or self._alive
        self.queue = [[uid, column] for column in range(first, len(self.columns)) for uid in speakers]
        self.suspects, self.votes = list(speakers), {}
        self._step("clues", now)
        self._announce_turn(now, title, text)

    def _announce_turn(self, now, title=None, text=None):
        """La voix ne dit jamais le mot : les joueurs peuvent être dans la même pièce."""
        first = self.queue[0][0]
        for uid in self.seats:
            if uid == first:
                self.tell(uid, "🎤 À toi", f"{text + ' ' if text else ''}C'est ton tour de donner un indice.", now)
            elif title:
                self.tell(uid, title, text, now)

    async def _do_clue(self, user_id, name, values, now):
        text = values["text"].strip(" .,;:!?\"")
        if not simple(text) or len(text) > MAX_CLUE or len(text.split()) != 1:
            raise ActionError(f"Un seul mot, de {MAX_CLUE} lettres maximum.")
        if simple(text) in {simple(clue) for *_, clue in self.clues if clue}:
            raise ActionError("Ce mot a déjà été donné. Trouves-en un autre.")
        # Chacun est comparé à SON mot : un refus sur l'autre mot dirait à l'imposteur qui il est.
        mine = {MEUTE: self.word, IMPOSTEUR: self.other}.get(self.roles[user_id])
        if mine and gives_the_word_away(text, mine):
            raise ActionError("Cet indice contient ton mot. Trouves-en un autre.")
        self._next_clue(text, now)

    def _next_clue(self, text, now):
        uid, column = self.queue.pop(0)
        self.clues.append([uid, column, text])
        if self.queue:
            self._step("clues", now)
            self._announce_turn(now)
        else:
            self._step("vote", now)
            for player in self._alive:
                self.tell(player, "🗳️ Place au vote", "Débattez, puis vote pour éliminer quelqu'un.", now)

    async def _do_vote(self, user_id, name, values, now):
        self.votes[user_id] = int(values["who"])
        if len(self.votes) == len(self._alive):
            await self._count_votes(now)

    async def _count_votes(self, now):
        for voter, target in self.votes.items():
            good, votes = self.tally.get(voter, [0, 0])
            self.tally[voter] = [good + (self.roles[target] != MEUTE), votes + 1]
        if not self.ballot:
            self.sharp = [voter for voter, target in self.votes.items() if self.roles[voter] == MEUTE and self.roles[target] != MEUTE]
        self.ballot = dict(self.votes)
        counts = Counter(self.votes.values())
        top = [uid for uid in self.seats if counts[uid] and counts[uid] == max(counts.values())]
        if len(top) > 1 and self.columns[-1] != "Égalité":
            self.news = f"Égalité entre {together([self._name(uid) for uid in top])} : un indice de plus chacun."
            self._ask_clues(now, "⚖️ Égalité", "Les suspects donnent un indice de plus.", top)
        elif len(top) != 1:
            self.news = "Personne n'est éliminé. On repart pour un tour."
            self._ask_clues(now, "🎤 Nouveau tour", "Personne n'est éliminé.")
        else:
            self.out.append(top[0])
            self.news = f"{self._name(top[0])} est éliminé et {WAS[self.roles[top[0]]]}."
            for uid in self._alive:
                if self.roles[uid] != MEUTE:
                    self.survived[uid] = self.survived.get(uid, 0) + 1
            if self.roles[top[0]] != MEUTE:
                self._step("guess", now)
                self.tell(top[0], "🔎 Démasqué", "Il te reste une chance : devine le mot de la meute.", now)
            else:
                await self._go_on(now)

    async def _go_on(self, now):
        """Après une élimination : fin de la manche, ou nouveau tour d'indices."""
        left = Counter(self.roles[uid] == MEUTE for uid in self._alive)
        if not left[False]:
            await self._end_round(MEUTE, now)
        elif left[True] <= 1:
            await self._end_round("infiltres", now)
        else:
            self._ask_clues(now, "🎤 Nouveau tour", self.news)

    async def _do_guess(self, user_id, name, values, now):
        text, role = values["text"][:60], self.roles[user_id]
        self.guesses[user_id] = text
        others = [word for pair in load_themes(self.private).get(self.theme, []) for word in pair]
        if right := is_the_word(text, self.word, others):
            self.found.append(user_id)
        if right and role == SADDOGGO:
            await self._end_round(SADDOGGO, now)
            return
        # Le bon mot ne s'affiche pas tout de suite : un SadDoggo encore en jeu n'aurait qu'à le lire.
        self.news += f" Il a proposé « {text} » : raté." if role == SADDOGGO else " Il a tenté un mot : réponse à la fin de la manche."
        await self._go_on(now)

    async def _do_skip(self, user_id, name, values, now):
        if self.phase == "clues":
            self._next_clue("", now)
        elif self.phase == "vote":
            await self._count_votes(now)
        else:
            await self._go_on(now)

    async def _end_round(self, outcome, now):
        self.outcome = outcome
        self.gains = {uid: [] for uid in self.seats}
        for uid in self.seats:
            lines = self.gains[uid]
            if self.roles[uid] == MEUTE:
                if outcome == MEUTE:
                    lines.append(["La meute gagne", WIN])
                if uid in self.sharp:
                    lines.append(["Bon flair au premier vote", FLAIR])
                continue
            if times := self.survived.get(uid, 0):
                lines.append([f"{times} élimination{'s' if times > 1 else ''} évitée{'s' if times > 1 else ''}", times * SURVIVED])
            if uid in self.found:
                lines.append(["Mot de la meute deviné", STOLEN if self.roles[uid] == SADDOGGO else CONSOLED])
            elif outcome == "infiltres" and uid not in self.out:
                lines.append(["Encore là à la fin", LASTED])
        self._count_points(self.points)
        self._step("result", now)
        for uid in self.seats:
            self.tell(uid, "🏁 Résultat", "La manche est finie. Tout est sur le site.", now)
        if not self.test:
            try:
                await self._record(now)
            except Exception:
                LOGGER.exception("Manche de l'imposteur non enregistrée")

    def _won(self, user_id: int) -> bool:
        role = self.roles[user_id]
        return role == self.outcome or (self.outcome == "infiltres" and role != MEUTE and user_id not in self.out)

    async def _record(self, now):
        async with self.storage._lock:
            row = await self.storage._db.execute("INSERT INTO imposteur_rounds(played_at,theme,word,other,outcome) VALUES(?,?,?,?,?)", (now, self.theme, self.word, self.other, self.outcome))
            await self.storage._db.executemany("INSERT INTO imposteur_players(round_id,user_id,name,role,good_votes,votes,points,won) VALUES(?,?,?,?,?,?,?,?)", [(row.lastrowid, uid, self._name(uid), self.roles[uid], *self.tally.get(uid, [0, 0]), self.points.get(uid, 0), self._won(uid)) for uid in self.seats])
            await self.storage._db.commit()

    # ── Parties de test ──────────────────────────────────────────────────
    def add_simulated_players(self):
        self.players += [[-number, f"Robot {number}"] for number in range(1, 5)]

    def test_actions(self, user_id, now):
        if self.phase not in ("clues", "vote", "guess"):
            return []
        out = [action("robots", "Faire jouer les robots", note="Ils donnent leurs indices jusqu'à ton tour, votent, ou tentent de deviner.")]
        if not self.clues:
            out.append(action("impostor", "Choisir l'imposteur", note="Lui-même ne le saura pas.", fields=[field("who", "Imposteur", [(uid, self._name(uid)) for uid in self.seats], str(self._holder(IMPOSTEUR)))]))
        return out

    async def act_test(self, user_id, action_id, data, now):
        values = check_action(self.test_actions(user_id, now) if self.test else [], action_id, data)
        if action_id == "impostor":
            self._deal(int(values["who"]))
            self.queue = [[uid, column] for column in range(len(self.columns)) for uid in self.seats]
        elif self.phase == "clues":
            while self.phase == "clues" and self.queue[0][0] < 0:
                said = {clue for *_, clue in self.clues}
                self._next_clue(random.choice([c for c in ROBOT_CLUES if c not in said] or [f"mot{len(self.clues)}"]), now)
        elif self.phase == "vote":
            for uid in self._alive:
                if uid < 0:
                    self.votes[uid] = random.choice([s for s in self.suspects if s != uid])
            if len(self.votes) == len(self._alive):
                await self._count_votes(now)
        elif self.out[-1] < 0:
            await self._do_guess(self.out[-1], "", {"text": random.choice([self.word, "aucune idée"])}, now)

    # ── Pages des scores et des profils ──────────────────────────────────
    @classmethod
    async def score_page(cls, storage, user_id: int) -> dict[str, Any]:
        db = storage._db
        rows = await (await db.execute("SELECT user_id,MAX(name) name,SUM(points) points,COUNT(*) games,SUM(won) wins FROM imposteur_players GROUP BY user_id ORDER BY points DESC,name COLLATE NOCASE LIMIT 50")).fetchall()
        history = []
        for item in await (await db.execute("SELECT * FROM imposteur_rounds ORDER BY id DESC LIMIT 12")).fetchall():
            players = await (await db.execute("SELECT name,role,points FROM imposteur_players WHERE round_id=? ORDER BY points DESC,name", (item["id"],))).fetchall()
            history.append({"date": item["played_at"] * 1000, "title": f"{item['word']} ou {item['other']}", "players": [{"name": p["name"], "role": ROLES[p["role"]], "points": p["points"]} for p in players]})
        return {"game": cls.game_name, "season": "Classement", "unit": "Manches", "board": [{**dict(row), "me": row["user_id"] == user_id} for row in rows], "history": history}

    @classmethod
    async def player_page(cls, storage, user_id: int) -> dict[str, Any]:
        rows = await (await storage._db.execute("SELECT p.*,r.played_at,r.word FROM imposteur_players p JOIN imposteur_rounds r ON r.id=p.round_id WHERE p.user_id=? ORDER BY r.id DESC", (user_id,))).fetchall()
        by_role = {role: [row for row in rows if row["role"] == role] for role in ROLES}

        def won(some):
            return f"{sum(row['won'] for row in some)}/{len(some)}"
        stats = [] if not rows else [["Manches gagnées", won(rows)], ["Points", str(sum(row["points"] for row in rows))], ["Gagnées en imposteur", won(by_role[IMPOSTEUR])], ["Gagnées en SadDoggo", won(by_role[SADDOGGO])],
                                     ["Bons votes dans la meute", f"{sum(row['good_votes'] for row in by_role[MEUTE])}/{sum(row['votes'] for row in by_role[MEUTE])}"]]
        history = [{"date": row["played_at"] * 1000, "won": bool(row["won"]), "role": f"{row['word']}, {ROLES[row['role']]}", "points": row["points"]} for row in rows[:8]]
        return {"game": cls.game_name, "stats": stats, "roles": [], "history": history, "badges": [], "count": len(rows)}
