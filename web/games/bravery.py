"""Ultimate Bravery : le site tire un champion et un build au hasard, à jouer sur la Faille quoi qu'il arrive."""
from __future__ import annotations

import json
import logging
import random
from pathlib import Path
from typing import Any

from web.games import lol_data
from web.rooms import PartyGame, action, field

LOGGER = logging.getLogger(__name__)
ROLES = {"top": "Top", "jungle": "Jungle", "mid": "Mid", "bot": "Bot", "support": "Support"}
OK, HARD, HELL = "ok", "hard", "enfer"
LEVELS = {OK: "OK", HARD: "Hard", HELL: "Enfer"}
RANDOM = "random"
RESPECT_POINTS = 1
WIN_POINTS = {OK: 1, HARD: 2, HELL: 3}
REROLLS = 1
# Classes de champions qui ont leur place à chaque rôle. La première classe d'un champion est la principale.
FITS = {"top": {"Fighter", "Tank"}, "jungle": {"Fighter", "Assassin", "Tank"}, "mid": {"Mage", "Assassin"}, "bot": {"Marksman"}, "support": {"Support", "Tank"}}
TREES = {"kPhysical": {"Precision", "Domination"}, "kMagic": {"Sorcery", "Domination"}, "tank": {"Resolve"}}
ABOUT = {RANDOM: "Le site choisit pour toi", OK: "Un build jouable", HARD: "Tout au hasard", HELL: "Mauvais rôle, pires objets"}
RULES = "\n".join(("Achète les objets dans l'ordre, sans en changer.", "Mets tous tes points dans la première compétence, puis la deuxième, puis la troisième.", "Prends les sorts d'invocateur et les runes du tirage.",
                   "N'achète pas de balise. La relique gratuite est autorisée.", "L'objet de départ de la jungle ou du support se vend quand il te faut la place.", "Interdit de voter la reddition."))


def fits(champion: dict, role: str) -> bool:
    return champion["tags"][0] in FITS[role] or (role == "support" and "Support" in champion["tags"])


def is_magic(item: dict) -> bool:
    return "SpellDamage" in item["tags"]


def is_physical(item: dict) -> bool:
    return bool({"Damage", "CriticalStrike"} & set(item["tags"])) or ("AttackSpeed" in item["tags"] and not is_magic(item))


def item_pools(data: dict, champion: dict, level: str) -> list[tuple[int, list[dict]]]:
    """Réserves où piocher, dans l'ordre : [(taille du build à atteindre, objets)]."""
    items = data["items"]
    if level == HARD:
        return [(6, items)]
    magic = champion["damage"] == "kMagic"  # les champions mixtes comptent comme physiques
    good, bad = (is_magic, is_physical) if magic else (is_physical, is_magic)
    if level == HELL:
        return [(6, [item for item in items if bad(item) and not good(item)])]
    # Jouable : les bons dégâts, un peu de défense pour ceux qui vont au contact, et pas de mana inutile.
    usable = [item for item in items if champion["mana"] or "Mana" not in item["tags"]]
    if "Support" not in champion["tags"]:
        usable = [item for item in usable if "ManaRegen" not in item["tags"]]
    damage, defence = [item for item in usable if good(item)], [item for item in usable if not is_magic(item) and not is_physical(item)]
    main = champion["tags"][0]
    return [(1 + (3 if main == "Tank" else random.choice((1, 2)) if main in ("Fighter", "Support") else 0), defence), (6, damage)]


def draw_boots(data: dict, champion: dict, level: str) -> dict:
    """Jouable : sans les bottes de l'autre type de dégâts. Enfer : justement celles-là."""
    wrong = "AttackSpeed" if champion["damage"] == "kMagic" else "MagicPenetration"
    return random.choice([b for b in data["boots"] if level == HARD or (wrong in b["tags"]) == (level == HELL)] or data["boots"])


def draw_items(data: dict, champion: dict, level: str, kept: list[dict] | None = None) -> list[dict]:
    """Bottes, puis cinq objets que la boutique accepte de vendre ensemble. `kept` : objets déjà tirés, à compléter."""
    kept = list(kept) if kept else [draw_boots(data, champion, level)]
    # La réserve complète ne sert que si les autres sont épuisées.
    for goal, pool in [*item_pools(data, champion, level), (6, data["items"])]:
        for item in random.sample(pool, len(pool)):
            if len(kept) >= goal:
                break
            taken = {group for other in kept for group in other.get("groups", ())}
            if item["id"] not in {other["id"] for other in kept} and not taken & set(item["groups"]) and (champion["ranged"] or not item["ranged"]):
                kept.append(item)
    return [kept[0], *random.sample(kept[1:], len(kept) - 1)]


def draw_runes(data: dict, champion: dict, level: str) -> dict[str, Any]:
    trees = data["runes"]
    wanted = TREES["tank" if champion["tags"][0] == "Tank" else "kMagic" if champion["damage"] == "kMagic" else "kPhysical"]
    first = random.choice([tree for tree in trees if tree["key"] in wanted] if level == OK else [tree for tree in trees if tree["key"] not in wanted] if level == HELL else trees)
    second = random.choice([tree for tree in trees if tree is not first])
    rows = sorted(random.sample((1, 2, 3), 2))
    return {"first": first["name"], "main": [random.choice(slot) for slot in first["slots"]], "second": second["name"], "extra": [random.choice(second["slots"][row]) for row in rows],
            "shards": [random.choice(row) for row in data["shards"]]}


def draw_spells(data: dict, role: str, level: str) -> list[dict]:
    spells = {spell["id"]: spell for spell in data["summoners"]}
    smite = spells.pop(lol_data.SMITE)
    chosen = [smite] if role == "jungle" else []
    flash = spells.pop("SummonerFlash")
    if level == OK:
        chosen.append(flash)
    elif level == HARD:
        spells[flash["id"]] = flash
    return chosen + random.sample(list(spells.values()), 2 - len(chosen))


def pick_champion(data: dict, role: str, level: str, avoid: set[str], like: dict | None = None) -> dict:
    """`like` : garder le même type de dégâts, pour que les objets déjà tirés restent jouables (OK) ou absurdes (Enfer)."""
    pool = data["champions"] if level == HARD else [c for c in data["champions"] if fits(c, role) == (level == OK) and (not like or (c["damage"] == "kMagic") == (like["damage"] == "kMagic"))]
    return random.choice([c for c in pool if c["id"] not in avoid] or pool)


def draw(data: dict, role: str, level: str, avoid: set[str]) -> dict[str, Any]:
    champion = pick_champion(data, role, level, avoid)
    starters = data["starters"].get(role)
    return {"version": data["version"], "role": role, "level": level, "champion": champion, "items": draw_items(data, champion, level), "max": random.sample(champion["spells"], 3),
            "spells": draw_spells(data, role, level), "runes": draw_runes(data, champion, level), "starter": random.choice(starters) if starters else None}


def change_champion(data: dict, build: dict, avoid: set[str]) -> dict[str, Any]:
    """Même tirage avec un autre champion. Seuls les objets qu'il ne peut pas acheter sont remplacés."""
    champion = pick_champion(data, build["role"], build["level"], avoid, build["champion"])
    items = [item for item in build["items"] if champion["ranged"] or not item.get("ranged")]
    return {**build, "champion": champion, "max": random.sample(champion["spells"], 3), "items": build["items"] if len(items) == 6 else draw_items(data, champion, build["level"], items)}


class UltimateBravery(PartyGame):
    game_id = "ultimate-bravery"
    game_name = "Ultimate Bravery"
    MAX_PLAYERS = 5
    LABELS = {"lobby": "Lobby", "draw": "Tirage", "playing": "En jeu", "declare": "Bilan", "result": "Résultats", "over": "Terminé"}
    WAIT = {"declare": 120, "result": 60}
    SAVED = ("wishes", "builds", "seats", "rerolls", "seen", "won", "declared", "points")
    KEPT = ("wishes", "seen")
    data: dict[str, Any] | None = None  # champions et objets, partagés par tous les salons
    path: Path | None = None

    def __init__(self, storage):
        super().__init__(storage)
        self.wishes: dict[int, list[str]] = {}  # [rôle, difficulté] demandés
        self.builds: dict[int, dict] = {}
        self.seats: list[int] = []  # joueurs de la partie en cours
        self.rerolls: dict[int, int] = {}  # relances restantes
        self.seen: list[str] = []  # champions déjà sortis dans ce salon
        self.won = False
        self.declared: dict[int, bool] = {}  # tirage respecté ou non
        self.points: dict[int, int] = {}  # de la partie

    @classmethod
    async def setup(cls, storage):
        async with storage._lock:
            await storage._db.execute("CREATE TABLE IF NOT EXISTS bravery_games(id INTEGER PRIMARY KEY, played_at REAL NOT NULL, won INTEGER NOT NULL)")
            await storage._db.execute("CREATE TABLE IF NOT EXISTS bravery_players(game_id INTEGER NOT NULL, user_id INTEGER NOT NULL, name TEXT NOT NULL, champion TEXT NOT NULL, role TEXT NOT NULL, level TEXT NOT NULL, respected INTEGER NOT NULL, points INTEGER NOT NULL, build TEXT NOT NULL, PRIMARY KEY(game_id,user_id))")
            await storage._db.commit()
        cls.path = Path((await (await storage._db.execute("PRAGMA database_list")).fetchone())["file"] or ".").parent / "lol.json"
        cls.data = lol_data.load(cls.path)

    @classmethod
    async def refresh(cls):
        fresh = await lol_data.fetch(cls.data["version"])
        if fresh:
            cls.data = fresh
            lol_data.save(fresh, cls.path)
            LOGGER.info("Ultimate Bravery : patch %s chargé", fresh["version"])

    # ── Écrans ───────────────────────────────────────────────────────────
    def _wish(self, user_id: int) -> list[str]:
        return self.wishes.get(user_id, [RANDOM, RANDOM])

    def view(self, user_id, now):
        build = self.builds.get(user_id) if self.phase != "lobby" else None
        view = {"phase": self.LABELS[self.phase], "intro": self._intro(), "headline": None if self._between_rounds else self._headline(build), "calm": True, "players": self._players(), "size": self.MAX_PLAYERS, "elapsed": None,
                "cards": [{"title": "Les règles du tirage", "text": RULES, "fields": []}] if self.phase in ("draw", "playing") else [], "actions": self._actions(user_id),
                "sheet": self._sheet(user_id) if build and not self._between_rounds else None, "sheets": [] if self._between_rounds else [self._sheet(uid) for uid in self.seats if uid != user_id and self._joined(uid)]}
        if self.phase in ("result", "over"):
            view["scores"], view["table"], view["notes"] = self._scores(), None, []
        return view

    def _intro(self) -> str:
        return {"lobby": "Seul ou jusqu'à 5. Chacun choisit son rôle et sa difficulté, puis l'hôte lance le tirage.",
                "draw": "Vous avez une relance chacun. Quand tout le monde a son champion, lancez la game.",
                "playing": "Jouez votre tirage jusqu'au bout. Revenez ici après la game.",
                "declare": f"{'Victoire' if self.won else 'Défaite'} ! Dites si vous avez respecté votre tirage.",
                "result": f"{'Victoire' if self.won else 'Défaite'} ! Changez de rôle ou de difficulté si vous voulez, puis relancez un tirage.",
                "over": "Partie terminée. Voici le classement final. L'hôte peut relancer une partie avec tout le monde."}[self.phase]

    def _headline(self, build) -> str | None:
        return f"{build['champion']['name']}, {ROLES[build['role']]}" if build else None

    def _players(self):
        rows = []
        for uid, name in self.players:
            tags = self._tags(uid)
            if self._between_rounds:
                role, level = self._wish(uid)
                tags.append("Au hasard" if role == level == RANDOM else f"{ROLES.get(role, 'Rôle au hasard')}, {LEVELS.get(level, 'Random')}")
            elif uid in self.seats:
                build = self.builds[uid]
                tags += [build["champion"]["name"], LEVELS[build["level"]]]
                if self.phase == "declare":
                    tags.append("A répondu" if uid in self.declared else "Réponse en attente")
            rows.append({"id": uid, "name": name, "tags": tags})
        return rows

    def _sheet(self, user_id: int) -> dict[str, Any]:
        """Le tirage d'un joueur, public."""
        build, runes = self.builds[user_id], self.builds[user_id]["runes"]
        champion = build["champion"]

        # Images qui défilent pendant le tirage : toujours les mêmes pour un champion, sinon la fiche changerait à chaque envoi.
        dice = random.Random(champion["id"])

        def icons(entries):
            return [{"name": entry["name"], "image": entry["image"]} for entry in entries]

        def reel(entries, count=8):
            return [entry["image"] for entry in dice.sample(entries, min(count, len(entries)))]
        every_rune = [rune for tree in self.data["runes"] for slot in tree["slots"] for rune in slot]
        reels = {"items": reel(self.data["items"]), "spells": reel(self.data["summoners"]), "runes": reel(every_rune), "max": [image for c in dice.sample(self.data["champions"], 4) for image in (s["image"] for s in c["spells"][:2])]}
        groups = [{"label": "Objets, dans cet ordre", "icons": icons(build["items"]), "ordered": True, "reel": reels["items"]},
                  {"label": "Compétences à monter", "icons": [{"name": f"{s['key']} · {s['name']}", "image": s["image"]} for s in build["max"]], "ordered": True, "reel": reels["max"]},
                  {"label": "Sorts d'invocateur", "icons": icons(build["spells"]), "reel": reels["spells"]},
                  *([{"label": "Objet de départ", "icons": icons([build["starter"]])}] if build["starter"] else []),
                  {"label": f"Runes principales : {runes['first']}", "icons": icons(runes["main"]), "extra": True, "reel": reels["runes"]},
                  {"label": f"Runes secondaires : {runes['second']}", "icons": icons(runes["extra"]), "extra": True, "reel": reels["runes"]},
                  {"label": "Fragments", "icons": icons(runes["shards"]), "small": True, "extra": True}]
        # Format des sets d'objets du client LoL : Collection, Objets, Importer.
        blocks = [{"type": f"{n}. {item['name']}", "items": [{"id": item["id"], "count": 1}]} for n, item in enumerate(build["items"], 1)]
        if build["starter"]:
            blocks.insert(0, {"type": "Départ", "items": [{"id": build["starter"]["id"], "count": 1}]})
        item_set = {"title": f"Bravery {champion['name']}", "associatedMaps": [11], "associatedChampions": [int(champion["key"])], "blocks": blocks}
        return {"id": user_id, "name": self._name(user_id), "title": champion["name"], "tags": [ROLES[build["role"]], LEVELS[build["level"]]], "level": build["level"],
                "image": f"{lol_data.DDRAGON}/cdn/img/champion/centered/{champion['id']}_0.jpg", "groups": groups,
                "reel": [f"{lol_data.DDRAGON}/cdn/{self.data['version']}/img/champion/{c['id']}.png" for c in dice.sample(self.data["champions"], 12)] + [f"{lol_data.DDRAGON}/cdn/{self.data['version']}/img/champion/{champion['id']}.png"],
                "copy": {"label": "Copier les objets pour LoL", "text": json.dumps(item_set, ensure_ascii=False), "done": "Copié. Dans le client LoL : Collection, Objets, Importer un set, puis colle."}}

    def _scores(self):
        rows = []
        for uid, name in self._ranking():
            lines, detail = [], "N'a pas joué cette partie"
            if uid in self.seats:
                build = self.builds[uid]
                detail = f"{build['champion']['name']}, {LEVELS[build['level']]}"
                respected = self.declared.get(uid, False)
                lines = [["Tirage respecté" if respected else "Tirage pas respecté", RESPECT_POINTS if respected else 0]]
                if self.won:
                    lines.append([f"Victoire en {LEVELS[build['level']]}", self.points[uid] - RESPECT_POINTS if respected else 0])
            rows.append({"name": name, "total": self.total.get(uid, 0), "detail": detail, "lines": lines})
        return rows

    # ── Actions proposées ────────────────────────────────────────────────
    def _actions(self, user_id):
        host, playing, out = user_id == self.host_id, user_id in self.seats, []
        if not self._joined(user_id):
            return [action("join", "Rejoindre la partie", kind="primary")] if self.summary()["open"] else []
        if self.phase == "declare" and playing:
            mine = self.declared.get(user_id)
            out.append(action("declare", "Répondre" if mine is None else "Changer ma réponse", kind="primary" if mine is None else "plain",
                              fields=[field("respected", "As-tu respecté ton tirage ?", [("yes", "Oui, du début à la fin"), ("no", "Non")], None if mine is None else "yes" if mine else "no")]))
            if self.stalled:
                out.append(action("close", "Compter sans attendre", confirm="Ceux qui n'ont pas répondu ne marqueront rien. On continue ?"))
        if self._between_rounds:
            role, level = self._wish(user_id)
            taken = {self._wish(uid)[0] for uid, _ in self.players if uid != user_id}
            roles = [(RANDOM, "Au hasard"), *((key, name) for key, name in ROLES.items() if key not in taken)]
            # `look` : l'écran montre une carte et des images. Les rôles pris restent dessinés, mais sont refusés s'ils sont envoyés.
            out.append(action("choose", "Valider mon choix", fields=[
                field("role", "Ton rôle", roles, role, look="map", spots=[(RANDOM, "Au hasard"), *ROLES.items()], others=[[self._name(uid), self._wish(uid)[0]] for uid, _ in self.players if uid != user_id]),
                field("level", "Difficulté du build", [*LEVELS.items(), (RANDOM, "Random")], level, about=ABOUT, bonus={key: f"+{points}" for key, points in WIN_POINTS.items()})]))
            if host:
                out.append(action("start", "Tirer les builds" if self.phase == "lobby" else "Nouveau tirage", kind="primary"))
            elif self.phase == "result" and self.stalled:
                out.append(action("start", "Nouveau tirage", kind="primary"))
            out.append(action("leave", "Quitter le salon"))
        if self.phase == "draw" and playing:
            out.append(action("begin", "La partie LoL commence", kind="primary", confirm="Plus personne ne pourra changer son tirage. C'est parti ?"))
            if self.rerolls.get(user_id):
                out.append(action("reroll", "Tout relancer (1 fois)", confirm="Tu perds ce tirage et tu ne pourras plus relancer. On y va ?"))
            out.append(action("champion", "Changer seulement de champion", confirm="À utiliser si tu n'as pas ce champion, ou s'il est banni ou déjà pris. On en tire un autre ?"))
        if self.phase == "playing" and playing:
            out.append(action("report", "Enregistrer le résultat", kind="primary", fields=[field("result", "La game est finie ?", [("win", "Victoire"), ("loss", "Défaite")])]))
        if host and self.phase == "result":
            out.append(action("finish", "Terminer la partie", confirm="Afficher le classement final et arrêter là ?"))
        if host and self.phase not in ("result", "over"):
            out.append(action("cancel", "Annuler la partie", kind="danger", confirm="Annuler la partie et fermer le salon ?"))
        return out + self._host_actions(user_id)

    # ── Déroulé ──────────────────────────────────────────────────────────
    def _awaited(self):
        return [uid for uid in self.seats if uid not in self.declared] if self.phase == "declare" else []

    def _drop(self, user_id):
        super()._drop(user_id)
        self.wishes.pop(user_id, None)

    async def _do_choose(self, user_id, name, values, now):
        self.wishes[user_id] = [values["role"], values["level"]]

    async def _do_start(self, user_id, name, values, now):
        self.seats = [uid for uid, _ in self.players]
        self.builds, self.declared, self.points = {}, {}, {}
        self.rerolls = dict.fromkeys(self.seats, REROLLS)
        free = [role for role in ROLES if role not in {self._wish(uid)[0] for uid in self.seats}]
        random.shuffle(free)
        for uid in self.seats:
            role, level = self._wish(uid)
            self._deal(uid, free.pop() if role == RANDOM else role, random.choice(list(LEVELS)) if level == RANDOM else level)
        self.number += 1
        self._step("draw", now)
        for uid in self.seats:
            self.tell(uid, "🎲 Ton tirage est prêt", self._headline(self.builds[uid]) + ". Tout est sur le site.", now)

    def _avoid(self) -> set[str]:
        """Champions de l'équipe, et ceux sortis récemment dans ce salon."""
        return {build["champion"]["id"] for build in self.builds.values()} | set(self.seen[-40:])

    def _deal(self, user_id: int, role: str, level: str) -> None:
        self.builds[user_id] = draw(self.data, role, level, self._avoid())
        self.seen.append(self.builds[user_id]["champion"]["id"])

    async def _do_reroll(self, user_id, name, values, now):
        self.rerolls[user_id] -= 1
        self._deal(user_id, self.builds[user_id]["role"], self.builds[user_id]["level"])

    async def _do_champion(self, user_id, name, values, now):
        self.builds[user_id] = change_champion(self.data, self.builds[user_id], self._avoid())
        self.seen.append(self.builds[user_id]["champion"]["id"])

    async def _do_begin(self, user_id, name, values, now):
        self._step("playing", now)

    async def _do_report(self, user_id, name, values, now):
        self.won = values["result"] == "win"
        self._step("declare", now)
        for uid in self.seats:
            self.tell(uid, "📝 Bilan", "Dis sur le site si tu as respecté ton tirage.", now)

    async def _do_declare(self, user_id, name, values, now):
        self.declared[user_id] = values["respected"] == "yes"
        if len(self.declared) == len(self.seats):
            await self._end(now)

    async def _do_close(self, user_id, name, values, now):
        await self._end(now)

    async def _end(self, now):
        self.points = {uid: RESPECT_POINTS + (WIN_POINTS[self.builds[uid]["level"]] if self.won else 0) if self.declared.get(uid) else 0 for uid in self.seats}
        self._count_points(self.points)
        self._step("result", now)
        if not self.test:
            try:
                await self._record(now)
            except Exception:
                LOGGER.exception("Partie d'Ultimate Bravery non enregistrée")

    async def _record(self, now):
        async with self.storage._lock:
            row = await self.storage._db.execute("INSERT INTO bravery_games(played_at,won) VALUES(?,?)", (now, self.won))
            await self.storage._db.executemany("INSERT INTO bravery_players VALUES(?,?,?,?,?,?,?,?,?)", [
                (row.lastrowid, uid, self._name(uid), build["champion"]["name"], build["role"], build["level"], self.declared.get(uid, False), self.points[uid], json.dumps([item["name"] for item in build["items"]], ensure_ascii=False))
                for uid, build in self.builds.items()])
            await self.storage._db.commit()

    # ── Parties de test ──────────────────────────────────────────────────
    def add_simulated_players(self):
        self.players += [[-number, f"Robot {number}"] for number in range(1, 5)]

    def test_actions(self, user_id, now):
        return [action("robots", "Faire répondre les robots", note="Ils disent au hasard s'ils ont respecté leur tirage.")] if self.phase == "declare" else []

    async def act_test(self, user_id, action_id, data, now):
        if not self.test or not self.test_actions(user_id, now):
            return await super().act_test(user_id, action_id, data, now)
        for uid in self.seats:
            if uid < 0:
                self.declared[uid] = random.random() < 0.7
        if len(self.declared) == len(self.seats):
            await self._end(now)

    # ── Pages des scores et des profils ──────────────────────────────────
    @classmethod
    async def score_page(cls, storage, user_id: int) -> dict[str, Any]:
        db = storage._db
        rows = await (await db.execute("SELECT p.user_id,MAX(p.name) name,SUM(p.points) points,COUNT(*) games,SUM(g.won) wins FROM bravery_players p JOIN bravery_games g ON g.id=p.game_id GROUP BY p.user_id ORDER BY points DESC,name COLLATE NOCASE LIMIT 50")).fetchall()
        history = []
        for item in await (await db.execute("SELECT * FROM bravery_games ORDER BY id DESC LIMIT 12")).fetchall():
            players = await (await db.execute("SELECT * FROM bravery_players WHERE game_id=? ORDER BY points DESC,name", (item["id"],))).fetchall()
            history.append({"date": item["played_at"] * 1000, "won": bool(item["won"]), "players": [{"name": p["name"], "role": f"{p['champion']} {ROLES[p['role']]}, {LEVELS[p['level']]}", "points": p["points"]} for p in players]})
        return {"game": cls.game_name, "season": "Classement", "board": [{**dict(row), "me": row["user_id"] == user_id} for row in rows], "history": history}

    @classmethod
    async def player_page(cls, storage, user_id: int) -> dict[str, Any]:
        rows = await (await storage._db.execute("SELECT p.*,g.played_at,g.won FROM bravery_players p JOIN bravery_games g ON g.id=p.game_id WHERE p.user_id=? ORDER BY g.id DESC", (user_id,))).fetchall()
        hell = [row for row in rows if row["level"] == HELL]
        stats = [] if not rows else [["Parties", str(len(rows))], ["Victoires", str(sum(row["won"] for row in rows))], ["Points", str(sum(row["points"] for row in rows))], ["Tirages respectés", f"{sum(row['respected'] for row in rows)}/{len(rows)}"],
                                     ["Victoires en Enfer", f"{sum(row['won'] and row['respected'] for row in hell)}/{len(hell)}"], ["Champions différents", str(len({row['champion'] for row in rows}))]]
        history = [{"date": row["played_at"] * 1000, "won": bool(row["won"]), "role": f"{row['champion']} {ROLES[row['role']]}, {LEVELS[row['level']]}", "points": row["points"]} for row in rows[:8]]
        return {"game": cls.game_name, "stats": stats, "roles": [], "history": history, "badges": [], "count": len(rows)}
