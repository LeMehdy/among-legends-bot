"""Machine à états pure du jeu Among Legends."""

import random
from dataclasses import dataclass
from enum import Enum, auto

from .config import GameConfig, RoleDef
from .events import Accusation, CurseCast, DoubleFaceSwitch, DroidOrder, PuppetOrder, RoleStolen, ThiefWindow
from .results import GameResults, PlayerResult, ScoreLine


class Phase(Enum):
    LOBBY = auto()
    ROLES_ASSIGNED = auto()
    IN_GAME = auto()
    DEBATE = auto()
    VOTE = auto()
    RESULTS = auto()
    CANCELLED = auto()


@dataclass
class Player:
    user_id: int
    name: str
    role_id: str | None = None
    target_id: int | None = None
    initial_role_id: str | None = None


class GameError(Exception):
    """Action impossible dans l'état actuel de la partie."""


class Game:
    def __init__(self, config: GameConfig, host_id: int):
        self.config = config
        self.host_id = host_id
        self.phase = Phase.LOBBY
        self.players: list[Player] = []
        self.started_at: float | None = None
        self._rng = random.Random()
        self._due_index = {"double_face": 0, "droide": 0, "voleur": 0}
        self._droid_cycle: list[str] = []
        self._puppet_orders: dict[int, int] = {}
        self._puppeteer_id: int | None = None
        self._puppet_id: int | None = None
        self._side_guesses: dict[int, int] = {}
        self._stolen = False
        self._thief_id: int | None = None
        self._detective_id: int | None = None
        self._accused = False
        self._wrong_accusation = False
        self._curse_offer: tuple[str, ...] = ()
        self._curse_chosen = False
        self._role_state: dict[int, dict] = {}
        self._double_times: list[float] = []
        self._double_start = "allie"
        self._droid_times: list[float] = []
        self._votes: dict[int, dict[int, str]] = {}
        self._objectives: dict[int, bool] = {}
        self._won: bool | None = None
        self._timeline: list[tuple[float, str, dict]] = []
        self._host_claims: list[int] = []
        # Événements déjà survenus mais pas encore reçus par leur destinataire.
        self.pending: list = []

    def timeline(self) -> list[tuple[float, str, dict]]:
        """Événements secrets horodatés depuis le début de la partie."""
        return sorted(((s, k, dict(d)) for s, k, d in self._timeline), key=lambda row: row[0])

    def mark_received(self, event, now: float) -> None:
        """Note quand le joueur a vraiment reçu un ordre ou un changement de camp (MP retardé, bot coupé)."""
        if isinstance(event, DroidOrder):
            kind, key, value = "droide", "order", event.order
        elif isinstance(event, DoubleFaceSwitch):
            kind, key, value = "double_face", "allegiance", event.allegiance
        else:
            return
        for _, row_kind, data in reversed(self._timeline):
            if row_kind == kind and data[key] == value and "received" not in data:
                data["received"] = max(0.0, now - self.started_at)
                return

    def join(self, user_id: int, name: str) -> Player:
        if self.phase is not Phase.LOBBY:
            raise GameError("Le lobby est fermé.")
        if any(player.user_id == user_id for player in self.players):
            raise GameError("Ce joueur est déjà dans le lobby.")
        if len(self.players) >= self.config.rules.player_count:
            raise GameError("Le lobby est complet.")
        player = Player(user_id, name)
        self.players.append(player)
        return player

    def leave(self, user_id: int) -> None:
        if self.phase is not Phase.LOBBY:
            raise GameError("Un joueur ne peut quitter que pendant le lobby.")
        index = next((i for i, player in enumerate(self.players) if player.user_id == user_id), None)
        if index is None:
            raise GameError("Ce joueur n'est pas dans le lobby.")
        self.players.pop(index)
        if user_id == self.host_id and self.players:
            self.host_id = self.players[0].user_id
        if not self.players:
            self.phase = Phase.CANCELLED

    def claim_host(self, user_id: int) -> bool:
        """Demande à remplacer un hôte absent. Au deuxième joueur d'accord, le premier devient hôte."""
        if self.phase in (Phase.RESULTS, Phase.CANCELLED):
            raise GameError("La partie est terminée.")
        self.player(user_id)
        if user_id == self.host_id:
            raise GameError("Tu es déjà l'hôte.")
        present = [uid for uid in self._host_claims if any(p.user_id == uid for p in self.players)]
        if user_id in present:
            raise GameError("Ta demande est déjà prise en compte : il faut qu'un autre joueur clique aussi.")
        if not present:
            self._host_claims = [user_id]
            return False
        self.host_id = present[0]
        self._host_claims = []
        return True

    def host_is_active(self) -> None:
        """L'hôte vient d'agir : les demandes de remplacement tombent."""
        self._host_claims = []

    def assign_roles(self, rng: random.Random) -> None:
        if self.phase is not Phase.LOBBY:
            raise GameError("Les rôles ne peuvent être tirés que dans le lobby.")
        if len(self.players) != self.config.rules.player_count:
            raise GameError("Le lobby doit être complet avant le tirage des rôles.")
        rules = self.config.rules
        selected = list(rules.mandatory_roles)
        if rules.unique_roles and len(set(selected)) != len(selected):
            raise GameError("La liste des rôles obligatoires contient un doublon.")
        enabled = [role_id for role_id, role in self.config.roles.items() if role.enabled]
        if rules.unique_roles:
            selected_set = set(selected)
            available = [role_id for role_id in enabled if role_id not in selected_set]
            needed = len(self.players) - len(selected)
            if needed > len(available):
                raise GameError("Il n'y a pas assez de rôles disponibles pour le tirage.")
            selected.extend(rng.sample(available, needed))
        else:
            available = [role_id for role_id in enabled if role_id not in selected]
            if not available and len(selected) < len(self.players):
                raise GameError("Aucun rôle activé n'est disponible pour compléter le tirage.")
            while len(selected) < len(self.players):
                selected.append(rng.choice(available or enabled))
        rng.shuffle(selected)
        for player, role_id in zip(self.players, selected):
            player.role_id = role_id
            player.initial_role_id = role_id
            player.target_id = None
            if self.config.roles[role_id].target == "other_player":
                player.target_id = rng.choice([p.user_id for p in self.players if p.user_id != player.user_id])
        self.phase = Phase.ROLES_ASSIGNED
        if rng.random() < self.config.side_quests.puppet.chance:
            self._puppeteer_id, self._puppet_id = rng.sample([p.user_id for p in self.players], 2)

    @property
    def puppeteer_id(self): return self._puppeteer_id
    @property
    def puppet_id(self): return self._puppet_id
    @property
    def side_quest_active(self): return self._puppeteer_id is not None

    def side_quest_role(self, user_id):
        self.player(user_id)
        return "puppeteer" if user_id == self._puppeteer_id else "puppet" if user_id == self._puppet_id else None

    def side_question(self, voter_id):
        role = self.side_quest_role(voter_id)
        return None if role == "puppeteer" else "who_is_puppeteer" if role == "puppet" else "who_is_puppet"

    def _transition(self, expected: Phase, target: Phase, message: str) -> None:
        if self.phase is not expected:
            raise GameError(message)
        self.phase = target

    def start_match(self, now: float, rng: random.Random | None = None) -> None:
        self._transition(Phase.ROLES_ASSIGNED, Phase.IN_GAME, "La partie ne peut commencer qu'après le tirage des rôles.")
        self.started_at = float(now)
        self._rng = rng if rng is not None else random.Random()
        dt = self.config.timers.double_face
        self._double_start = self._rng.choice(("allie", "imposteur")) if dt.start == "random" else dt.start
        self._double_times = [0.0]
        interval = self.config.rules.test_interval_seconds
        for _ in range(1000):
            delta = interval if self.config.rules.test_mode else self._rng.uniform(dt.switch_min_minutes * 60, dt.switch_max_minutes * 60)
            self._double_times.append(self._double_times[-1] + delta)
        dro = self.config.timers.droide
        self._droid_times = [interval if self.config.rules.test_mode else self._rng.uniform(dro.first_order_min_minute * 60, dro.first_order_max_minute * 60)]
        while self._droid_times[-1] < 3 * 3600:  # couvre largement une partie de LoL
            delta = interval if self.config.rules.test_mode else self._rng.uniform(dro.every_min_minutes * 60, dro.every_max_minutes * 60)
            self._droid_times.append(self._droid_times[-1] + delta)
        for p in self.players:
            self._role_state[p.user_id] = {"allegiance": self._double_start}

    def start_debate(self) -> None:
        self._transition(Phase.IN_GAME, Phase.DEBATE, "Le débat ne peut commencer qu'après la partie.")

    def start_vote(self) -> None:
        self._transition(Phase.DEBATE, Phase.VOTE, "Le vote ne peut commencer qu'après le débat.")

    def set_match_result(self, won: bool) -> None:
        if self.phase not in (Phase.DEBATE, Phase.VOTE) or type(won) is not bool:
            raise GameError("Le résultat de partie se règle pendant le débat ou le vote.")
        self._won = won

    def _auto_done(self, player: Player) -> bool:
        condition = self.config.scoring.auto_objectives.get(player.role_id)
        if condition == "team_lost":
            return self._won is False
        if condition == "imposteur_votes":
            return self._imposteur_votes(player) >= self.config.scoring.escroc_votes["min_votes"]
        return False

    def _imposteur_votes(self, player: Player) -> int:
        return sum(self._votes[v].get(player.user_id) == "imposteur" for v in self._votes if v != player.user_id)

    def declare_objective(self, user_id: int, done: bool) -> None:
        if self.phase not in (Phase.DEBATE, Phase.VOTE) or type(done) is not bool:
            raise GameError("Les objectifs se déclarent pendant le débat ou le vote.")
        # Les rôles à objectif automatique déclarent aussi, pour ne pas se trahir ; leur réponse est ignorée.
        self.player(user_id)
        self._objectives[user_id] = done

    def missing_declarations(self) -> list[int]:
        return [p.user_id for p in self.players if p.user_id not in self._objectives]

    def submit_vote(self, voter_id: int, guesses: dict[int, str], side_guess: int | None = None) -> None:
        if self.phase is not Phase.VOTE:
            raise GameError("Le vote est disponible uniquement pendant la phase VOTE.")
        self.player(voter_id)
        expected = {p.user_id for p in self.players if p.user_id != voter_id}
        if not isinstance(guesses, dict) or set(guesses) != expected:
            raise GameError("Le vote doit contenir exactement les autres joueurs.")
        if any(not isinstance(r, str) or r not in self.config.roles or not self.config.roles[r].enabled for r in guesses.values()):
            raise GameError("Le vote contient un rôle inconnu ou non devinable.")
        question = self.side_question(voter_id)
        if question is None:
            if side_guess is not None: raise GameError("Le marionnettiste ne peut pas répondre à la question bonus.")
        elif question == "who_is_puppeteer":
            if type(side_guess) is not int or side_guess == 0 or side_guess == voter_id or side_guess not in expected:
                raise GameError("La marionnette doit désigner un autre joueur comme marionnettiste.")
        elif type(side_guess) is not int or (side_guess != 0 and side_guess not in expected):
            raise GameError("Désignez un autre joueur ou 0 pour personne.")
        self._votes[voter_id] = dict(guesses)
        if side_guess is not None: self._side_guesses[voter_id] = side_guess

    def side_guesses(self): return dict(self._side_guesses)

    def missing_voters(self) -> list[int]:
        return [p.user_id for p in self.players if p.user_id not in self._votes]

    def votes(self) -> dict[int, dict[int, str]]:
        """Return a defensive copy of submitted guesses (voter -> target -> role)."""
        return {voter_id: dict(guesses) for voter_id, guesses in self._votes.items()}

    def all_voted(self) -> bool:
        return not self.missing_voters()

    def match_result_known(self) -> bool:
        return self._won is not None

    def show_results(self, force: bool = False) -> None:
        """Clôt le vote. Avec force, les votes et déclarations manquants ne bloquent plus."""
        if self.phase is not Phase.VOTE:
            raise GameError("Les résultats ne peuvent être montrés qu'après le vote.")
        if self._won is None or (not force and (not self.all_voted() or self.missing_declarations())):
            raise GameError("Il manque des votes, des déclarations ou le résultat de la partie.")
        self.phase = Phase.RESULTS

    def compute_results(self) -> GameResults:
        if self.phase is not Phase.RESULTS:
            raise GameError("Les résultats sont disponibles après leur affichage.")
        cfg, rows = self.config.scoring, []
        for p in self.players:
            # Nombre de votants qui ont trouvé le rôle de p (pénalité, démasqué).
            found_by = sum(self._votes[v].get(p.user_id) in (p.initial_role_id, p.role_id) for v in self._votes if v != p.user_id)
            imposteur_votes = sum(self._votes[v].get(p.user_id) == "imposteur" for v in self._votes if v != p.user_id)
            unmasked = found_by > (len(self.players) - 1) / 2
            # Rôles que p a bien devinés chez les autres (points de devinette).
            mine = self._votes.get(p.user_id, {})
            guessed_right = [mine[o.user_id] for o in self.players if o.user_id != p.user_id and mine.get(o.user_id) in (o.initial_role_id, o.role_id)]
            correct = len(guessed_right)
            done = self._auto_done(p) if p.role_id in cfg.auto_objectives else self._objectives.get(p.user_id, False)
            lines = []
            def add(key, points):
                lines.append(ScoreLine(key, cfg.messages[key], points))
            if p.role_id not in cfg.auto_objectives and p.user_id not in self._objectives:
                # Résultats forcés sans sa déclaration : ni points d'objectif, ni pénalité.
                add("objective_undeclared", 0)
            elif p.role_id == "maudit":
                # Sans malédiction choisie, rien à rompre : le Maudit ne marque pas de points d'objectif.
                broken = self._curse_chosen and not done
                add("curse_broken" if broken else "curse_kept", self.config.timers.voleur.curse_broken_points if broken else 0)
            elif cfg.auto_objectives.get(p.role_id) == "imposteur_votes":
                if done:
                    ev = cfg.escroc_votes
                    add("escroc_votes", ev["base"] + (self._imposteur_votes(p) - ev["min_votes"]) * ev["per_extra"])
                else:
                    add("objective_failed", 0)
            else:
                add("objective_success" if done else "objective_failed", cfg.objective_points.get(p.role_id, cfg.objective_points["default"]) if done else 0)
            if p.user_id == self._detective_id and self._wrong_accusation:
                add("wrong_accusation", self.config.timers.voleur.wrong_accusation_points)
            if guessed_right:
                add("correct_guess", sum(cfg.correct_guess.get(role, cfg.correct_guess["default"]) for role in guessed_right))
            if found_by: add("found_penalty", found_by * cfg.found_penalty)
            if not unmasked and p.role_id in cfg.undetected_roles: add("undetected_bonus", cfg.undetected_bonus)
            if not self._won and p.role_id in cfg.loss_penalties: add("loss_penalty", cfg.loss_penalties[p.role_id])
            if self.side_question(p.user_id) == "who_is_puppet" and self._side_guesses.get(p.user_id) == (self._puppet_id if self.side_quest_active else 0):
                add("side_guess_puppet", cfg.side_quest.guess_puppet)
            if p.user_id == self._puppet_id and self._side_guesses.get(p.user_id) == self._puppeteer_id:
                add("side_puppet_found", cfg.side_quest.puppet_finds_puppeteer)
            if p.user_id == self._puppeteer_id and (self._side_guesses.get(self._puppet_id) != self._puppeteer_id) and self.orders_sent(p.user_id) >= cfg.side_quest.puppeteer_min_orders:
                add("side_puppeteer_hidden", cfg.side_quest.puppeteer_hidden)
            rows.append(PlayerResult(p.user_id, p.name, p.initial_role_id, p.role_id, p.target_id, done, unmasked, correct, tuple(lines), sum(x.points for x in lines), found_by, imposteur_votes))
        return GameResults(tuple(rows), tuple(sorted(rows, key=lambda x: (-x.total, x.name))), self._puppeteer_id, self._puppet_id)

    def cancel(self) -> None:
        if self.phase in (Phase.RESULTS, Phase.CANCELLED):
            raise GameError("Cette partie ne peut plus être annulée.")
        self.phase = Phase.CANCELLED

    def player(self, user_id: int) -> Player:
        for player in self.players:
            if player.user_id == user_id:
                return player
        raise GameError("Ce joueur ne fait pas partie de la partie.")

    def role_of(self, user_id: int) -> RoleDef:
        player = self.player(user_id)
        if player.role_id is None:
            raise GameError("Ce joueur n'a pas encore reçu de rôle.")
        if player.role_id == "vole":
            t = self.config.timers.voleur
            return RoleDef("vole", t.victim_role_name, t.victim_objective, "none", False, "")
        if player.role_id == "maudit":
            t = self.config.timers.voleur
            return RoleDef("maudit", t.cursed_role_name, t.cursed_objective, "none", False, "")
        return self.config.roles[player.role_id]

    def _holder(self, role_id: str) -> Player | None:
        return next((p for p in self.players if p.role_id == role_id), None)

    def due_events(self, now: float) -> list:
        if self.phase is not Phase.IN_GAME or self.started_at is None:
            return []
        elapsed = max(0.0, now - self.started_at)
        due = []
        t = self.config.timers
        # Candidate tuples retain scheduled time for stable chronological ordering.
        holder = self._holder("double_face")
        while holder and self._due_index["double_face"] < len(self._double_times) and self._double_times[self._due_index["double_face"]] <= elapsed:
            i = self._due_index["double_face"]
            allegiance = self._double_start if i % 2 == 0 else ("imposteur" if self._double_start == "allie" else "allie")
            self._role_state.setdefault(holder.user_id, {})["allegiance"] = allegiance
            self._timeline.append((self._double_times[i], "double_face", {"player": holder.name, "allegiance": allegiance}))
            due.append((self._double_times[i], DoubleFaceSwitch(holder.user_id, self._rng.choice(t.double_face.messages[allegiance]), allegiance)))
            self._due_index["double_face"] += 1
            holder = self._holder("double_face")
        holder = self._holder("droide")
        while holder and self._due_index["droide"] < len(self._droid_times) and self._droid_times[self._due_index["droide"]] <= elapsed:
            if not self._droid_cycle:
                self._droid_cycle = list(t.droide.orders)
                self._rng.shuffle(self._droid_cycle)
            order = self._droid_cycle.pop()
            if "{objet}" in order:
                order = order.replace("{objet}", self._rng.choice(t.droide.items))
            at = self._droid_times[self._due_index["droide"]]
            due.append((at, DroidOrder(holder.user_id, order, order)))
            self._timeline.append((at, "droide", {"player": holder.name, "order": order}))
            self._due_index["droide"] += 1
            holder = self._holder("droide")
        holder = self._holder("voleur")
        if holder:
            for kind, minute, key in ((True, t.voleur.window_start_minute, "open"), (False, t.voleur.window_end_minute, "close")):
                idx = 0 if kind else 1
                bit = 1 << idx
                if not self._stolen and not self._due_index["voleur"] & bit and elapsed >= minute * 60:
                    due.append((minute * 60, ThiefWindow(holder.user_id, t.voleur.messages["window_open" if kind else "window_close"], kind)))
                    self._due_index["voleur"] |= bit
        return [event for _, event in sorted(due, key=lambda x: x[0])]

    def current_allegiance(self, user_id: int, now: float | None = None) -> str:
        p = self.player(user_id)
        if self.phase is not Phase.IN_GAME or p.role_id != "double_face" or self.started_at is None:
            raise GameError("Ce joueur ne détient pas le rôle double-face en partie.")
        if now is None:
            state = self._role_state.get(user_id, {})
            return state.get("allegiance", self.config.timers.double_face.start)
        elapsed = max(0, now - self.started_at)
        count = sum(at <= elapsed for at in self._double_times) - 1
        return self._double_start if count % 2 == 0 else ("imposteur" if self._double_start == "allie" else "allie")

    def orders_sent(self, user_id: int) -> int:
        return self._puppet_orders.get(user_id, 0) if user_id == self._puppeteer_id else 0

    def suggest_puppet_orders(self, user_id: int, k: int = 3) -> list[str]:
        if self.phase is not Phase.IN_GAME or user_id != self._puppeteer_id:
            raise GameError("Seul le marionnettiste peut demander des suggestions en partie.")
        suggestions = self.config.side_quests.puppet.suggestions
        return self._rng.sample(suggestions, min(max(0, k), len(suggestions)))

    def puppet_order(self, user_id: int, text: str, now: float) -> PuppetOrder:
        if self.phase is not Phase.IN_GAME:
            raise GameError("Cette action est disponible seulement en partie.")
        p = self.player(user_id)
        if user_id != self._puppeteer_id:
            raise GameError("Ce joueur n'est pas le marionnettiste.")
        cfg = self.config.side_quests.puppet
        if self.orders_sent(user_id) >= cfg.max_orders:
            raise GameError("Le nombre maximal d'ordres est atteint.")
        if not isinstance(text, str) or not text.strip() or len(text.strip()) > cfg.max_length:
            raise GameError(f"L'ordre doit contenir entre 1 et {cfg.max_length} caractères.")
        if self._puppet_id is None: raise GameError("La quête bonus n'est pas active.")
        self._puppet_orders[user_id] = self.orders_sent(user_id) + 1
        order = text.strip()
        self._timeline.append((max(0.0, now - (self.started_at or now)), "marionnettiste", {"order": order}))
        return PuppetOrder(self._puppet_id, order, order)

    def steal_role(self, user_id: int, target_id: int, now: float) -> RoleStolen:
        if self.phase is not Phase.IN_GAME:
            raise GameError("Cette action est disponible seulement en partie.")
        thief = self.player(user_id)
        victim = self.player(target_id)
        cfg = self.config.timers.voleur
        elapsed = now - self.started_at if self.started_at is not None else -1
        if thief.role_id != "voleur":
            raise GameError("Ce joueur n'est pas le voleur.")
        if target_id == user_id:
            raise GameError("Tu ne peux pas te voler toi-même.")
        if not (cfg.window_start_minute * 60 <= elapsed < cfg.window_end_minute * 60):
            raise GameError("Le vol est hors de sa fenêtre.")
        if self._stolen:
            raise GameError("Le rôle a déjà été volé.")
        old_role, old_target = thief.role_id, thief.target_id
        victim_role, victim_target = victim.role_id, victim.target_id
        self._timeline.append((max(0.0, now - (self.started_at or now)), "vol", {"thief": thief.name, "victim": victim.name, "role": victim_role}))
        thief_state = self._role_state.pop(user_id, {})
        victim_state = self._role_state.pop(target_id, {})
        thief.role_id, thief.target_id = victim_role, victim_target
        victim.role_id, victim.target_id = "vole", None
        if thief.target_id == user_id:
            thief.target_id = target_id
        self._role_state[user_id] = victim_state
        self._role_state[target_id] = thief_state
        self._stolen = True
        self._thief_id, self._detective_id = user_id, target_id
        return RoleStolen(target_id, cfg.messages["victim"], "vole")


    def can_accuse(self, user_id: int, now: float) -> bool:
        return (self.phase is Phase.IN_GAME and self._stolen and not self._accused
                and user_id == self._detective_id and self.started_at is not None
                and now - self.started_at < self.config.timers.voleur.accuse_end_minute * 60
                and self.player(user_id).role_id == "vole")

    def accuse(self, user_id: int, suspect_id: int, now: float) -> Accusation:
        if self.phase is not Phase.IN_GAME: raise GameError("L'accusation est disponible seulement pendant la partie.")
        if not self._stolen: raise GameError("Aucun rôle n'a encore été volé.")
        detective = self.player(user_id); suspect = self.player(suspect_id)
        if user_id != self._detective_id or detective.role_id != "vole": raise GameError("Seul le Détective peut accuser.")
        if self._accused: raise GameError("Tu as déjà utilisé ton unique accusation.")
        if suspect_id == user_id: raise GameError("Tu ne peux pas t'accuser toi-même.")
        if self.started_at is None or now - self.started_at >= self.config.timers.voleur.accuse_end_minute * 60: raise GameError("Le délai pour accuser est dépassé.")
        self._accused = True
        correct = suspect_id == self._thief_id
        curses: tuple[str, ...] = ()
        cfg = self.config.timers.voleur
        elapsed = max(0.0, now - self.started_at)
        self._timeline.append((elapsed, "accusation", {"detective": detective.name, "suspect": suspect.name, "correct": correct}))
        if correct:
            thief = self.player(self._thief_id)
            old_role, old_target = thief.role_id, thief.target_id
            detective_role, detective_target = detective.role_id, detective.target_id
            thief_state = self._role_state.pop(thief.user_id, {})
            detective_state = self._role_state.pop(detective.user_id, {})
            thief.role_id, thief.target_id = detective_role, detective_target
            detective.role_id, detective.target_id = old_role, old_target
            if detective.target_id == detective.user_id: detective.target_id = thief.user_id
            thief.role_id, thief.target_id = "maudit", None
            self._role_state[thief.user_id] = {}
            # Le voleur détenait l'état du rôle volé (ex. camp du Double-face) : il revient au Détective.
            self._role_state[detective.user_id] = thief_state
            curses = tuple(self._rng.sample(cfg.curses, cfg.curse_offer_count))
            self._curse_offer = curses
            text = cfg.messages["accuse_right"]
        else:
            self._wrong_accusation = True
            text = cfg.messages["accuse_wrong"]
        return Accusation(user_id, text, correct, curses)

    @property
    def thief_id(self): return self._thief_id

    def pending_curses(self, user_id: int) -> tuple[str, ...]:
        """Malédictions que ce joueur doit encore départager."""
        if self.phase is Phase.IN_GAME and user_id == self._detective_id and not self._curse_chosen:
            return self._curse_offer
        return ()

    def choose_curse(self, user_id: int, curse: str, now: float) -> CurseCast:
        if self.phase is not Phase.IN_GAME: raise GameError("La malédiction se choisit seulement pendant la partie.")
        if user_id != self._detective_id: raise GameError("Seul le Détective peut choisir la malédiction.")
        if not self._curse_offer: raise GameError("Aucune malédiction n'est à choisir.")
        if self._curse_chosen: raise GameError("La malédiction a déjà été choisie.")
        if curse not in self._curse_offer: raise GameError("Cette malédiction ne faisait pas partie des choix proposés.")
        self._curse_chosen = True
        thief = self.player(self._thief_id)
        elapsed = max(0.0, now - (self.started_at or now))
        self._timeline.append((elapsed, "malediction", {"thief": thief.name, "curse": curse}))
        return CurseCast(thief.user_id, self.config.timers.voleur.messages["cursed"].format(curse=curse), curse)
