"""Among Legends sur le site : relie les règles de `game/engine` aux écrans, sans Discord."""
from __future__ import annotations

import asyncio
import datetime as dt
import logging
import random
import re
from pathlib import Path
from typing import Any

import yaml

from game.achievements import achievements_to_unlock, load_achievements
from game.engine import DoubleFaceSwitch, DroidOrder, Game, GameConfig, GameError, Phase, ThiefUnmasked, dump_game, load_game, parse_config
from game.texts import EmbedSpec, Texts, event_spec, role_dm_spec, side_options, spectator_reveal_spec, vote_options
from riot.checks import Verdict, verify
from riot.client import RiotError, RiotKeyError
from web.rooms import ActionError, RoomGame, action, check_action, field, remove_action, replay_action

ROOT = Path(__file__).resolve().parents[2]
LOGGER = logging.getLogger(__name__)
SITE_GUILD = 0  # la base des scores demande un serveur Discord ; le site n'en a pas
NUDGE_SECONDS = 60
RIOT_EVERY, RIOT_GIVE_UP = 45, 600  # secondes entre deux recherches de la partie, puis avant d'abandonner
# config/roles.yaml parle encore du bot et des MP, car le bot s'en sert aussi.
WORDING = (
    ("chaque ordre que le bot t'envoie en MP", "chaque ordre que tu reçois"),
    ("Le bot va t'envoyer des ordres", "Tu vas recevoir des ordres"),
    ("Le bot te prévient en MP à chaque changement", "Tu es prévenu à chaque changement"),
    ("Le bot t'a désigné une Juliette", "Une Juliette t'a été désignée"),
    ("avec le bouton de ton MP", "depuis cette page"),
    ("Utilise le bouton de ton MP de rôle.", "Tout se passe sur le site."),
)
INTROS = {
    Phase.LOBBY: "On attend que le salon soit complet. L'hôte tire ensuite les rôles.",
    Phase.ROLES_ASSIGNED: "Les rôles sont distribués. Faites la draft, puis l'hôte lance la partie.",
    Phase.IN_GAME: "Partie en cours. Garde cette page ouverte et ton casque sur les oreilles.",
    Phase.DEBATE: "Place au débat. Chacun déclare son objectif, puis on passe au vote.",
    Phase.VOTE: "Devine le rôle de chacun, et pense à déclarer ton objectif.",
    Phase.RESULTS: "Partie terminée. Le verdict est tombé. L'hôte peut relancer une partie avec tout le monde.",
    Phase.CANCELLED: "Partie annulée.",
}


def load_site_config() -> GameConfig:
    text = (ROOT / "config" / "roles.yaml").read_text(encoding="utf-8")
    for old, new in WORDING:
        text = text.replace(old, new)
    return parse_config(yaml.safe_load(text))


def role_names():
    names = {key: role.name for key, role in load_site_config().roles.items()} | {"vole": "Détective", "maudit": "Maudit"}
    return lambda first, last: names.get(first, first) + ("" if first == last else f" → {names.get(last, last)}")


def plain(text: str) -> str:
    """Retire la mise en forme de Discord."""
    return re.sub(r"\*\*|__|`", "", text)


def card(spec: EmbedSpec) -> dict[str, Any]:
    return {"title": plain(spec.title), "text": plain(spec.description), "fields": [[plain(n), plain(v)] for n, v, _ in spec.fields]}


class AmongLegends(RoomGame):
    game_id = "among-legends"
    game_name = "Among Legends"

    def __init__(self, game: Game, storage, texts: Texts):
        super().__init__()
        self.game, self.storage, self.texts = game, storage, texts
        self.recorded = False
        self.unlocked: list[str] = []
        self.last_nudge = 0.0
        self.catching_up = False
        self.check: dict[str, Any] = {}  # vérification par Riot : état, heure de fin, résultat, verdicts
        self._search: asyncio.Task | None = None
        self.later: list[list] = []  # messages d'essai programmés : [heure, joueur]

    @classmethod
    def create(cls, host_id, host_name, storage):
        room = cls(Game(load_site_config(), host_id), storage, Texts.load(ROOT / "config" / "mj.yaml"))
        room.game.join(host_id, host_name)
        return room

    # ── Sauvegarde ───────────────────────────────────────────────────────
    def dump(self):
        return {"game": dump_game(self.game), "messages": self.dump_messages(), "recorded": self.recorded, "unlocked": self.unlocked, "test": self.test, "later": self.later, "check": self.check}

    @classmethod
    def load(cls, data, storage):
        room = cls(load_game(load_site_config(), data["game"]), storage, Texts.load(ROOT / "config" / "mj.yaml"))
        room.load_messages(data["messages"])
        room.recorded, room.unlocked, room.catching_up = data["recorded"], data["unlocked"], True
        room.test, room.later = data.get("test", False), data.get("later", [])
        room.check = data.get("check", {})
        return room

    @property
    def finished(self):
        return self.game.phase is Phase.RESULTS

    @property
    def cancelled(self):
        return self.game.phase is Phase.CANCELLED

    @property
    def host(self):
        return self.game.host_id

    def people(self):
        return [p.user_id for p in self.game.players]

    def pass_host(self, user_id, now):
        self.game.host_id = user_id
        self.game.host_is_active()
        # Pendant la partie LoL, le grand texte et la voix sont réservés aux ordres.
        if self.game.phase is not Phase.IN_GAME:
            self.tell(user_id, "👑 Tu es l'hôte", "L'hôte est parti : c'est à toi de lancer la suite.", now)

    # ── Écrans ───────────────────────────────────────────────────────────
    def _is_player(self, user_id: int) -> bool:
        return any(p.user_id == user_id for p in self.game.players)

    def _phase_label(self) -> str:
        return self.texts.get("phase_" + self.game.phase.name.lower())

    def summary(self):
        size = self.game.config.rules.player_count
        return {"phase": self._phase_label(), "players": [p.name for p in self.game.players], "size": size,
                "open": self.game.phase is Phase.LOBBY and len(self.game.players) < size}

    def view(self, user_id, now):
        game, phase = self.game, self.game.phase
        playing = self._is_player(user_id)
        view = {"phase": self._phase_label(), "intro": INTROS[phase], "players": self._players(), "size": game.config.rules.player_count,
                "elapsed": max(0.0, now - game.started_at) if phase is Phase.IN_GAME else None,
                "cards": self._cards(user_id, now) if playing else [], "actions": self._actions(user_id, now)}
        if phase is Phase.RESULTS:
            view.update(self._results())
        return view

    def _players(self):
        game, rows = self.game, []
        for p in game.players:
            tags = ["Hôte"] if p.user_id == game.host_id else ["Simulé"] if p.user_id < 0 else []
            if game.phase in (Phase.DEBATE, Phase.VOTE):
                tags.append("Objectif déclaré" if p.user_id in game._objectives else "Objectif à déclarer")
            if game.phase is Phase.VOTE:
                tags.append("A voté" if p.user_id in game._votes else "Vote en attente")
            if game.phase in (Phase.LOBBY, Phase.ROLES_ASSIGNED) and self._riot_on and p.user_id > 0:
                tags.append("LoL relié" if self.riot.name(p.user_id) else "LoL pas relié")
            rows.append({"id": p.user_id, "name": p.name, "tags": tags})
        return rows

    def _cards(self, user_id, now):
        game = self.game
        player = game.player(user_id)
        if player.role_id is None:
            return []
        role = card(role_dm_spec(game, user_id, game.config, self.texts))
        if player.role_id == "double_face" and game.phase is Phase.IN_GAME:
            camp = self.texts.get("camp_" + game.current_allegiance(user_id, now))
            role["fields"].append(["Ton camp actuel", plain(camp)])
        cards = [role]
        side = game.side_quest_role(user_id)
        if side == "puppeteer":
            left = game.config.side_quests.puppet.max_orders - game.orders_sent(user_id)
            cards.append({"title": "🧵 Quête bonus : marionnettiste", "fields": [["Ta marionnette", game.player(game.puppet_id).name], ["Ordres restants", str(left)]],
                          "text": "Envoie des ordres anonymes à ta marionnette. Au vote, elle devra deviner qui tu es : reste discret."})
        elif side == "puppet":
            cards.append({"title": "🧵 Quête bonus : marionnette", "fields": [], "text": plain(self.texts.get("side_puppet_dm"))})
        if news := self._riot_card(user_id):
            cards.append(news)
        return cards

    # ── Vérification par Riot ────────────────────────────────────────────
    @property
    def _riot_on(self) -> bool:
        return not self.test and self.riot is not None and self.riot.ready

    def _verdict(self, user_id: int) -> Verdict:
        return Verdict(*self.check["verdicts"][str(user_id)])

    def _riot_card(self, user_id) -> dict[str, Any] | None:
        """Ce que Riot dit de la mission de CE joueur. Les autres ne le voient qu'aux résultats."""
        state = self.check.get("state")
        if state is None or self.game.phase not in (Phase.DEBATE, Phase.VOTE):
            return None
        if state != "found":
            text = {"search": "Je cherche votre partie chez Riot. Ça prend en général une ou deux minutes après la fin.",
                    "missing": "Je n'ai pas trouvé votre partie chez Riot. Les parties personnalisées n'y figurent pas. L'hôte indique le résultat, et chacun déclare son objectif.",
                    "refused": "La clé Riot du site est refusée ou a expiré. L'hôte indique le résultat, et chacun déclare son objectif."}[state]
            return {"title": "Vérification par Riot", "text": text, "fields": []}
        verdict = self._verdict(user_id)
        text = {True: "Mission remplie, d'après Riot.", False: "Mission ratée, d'après Riot.", None: "Riot ne peut pas juger ta mission : ta déclaration comptera."}[verdict.done]
        if verdict.done is not None:
            text += " Déclare quand même ton objectif, pour ne pas te trahir : c'est Riot qui comptera."
        return {"title": "Vérification par Riot", "text": text, "fields": [["Votre partie", "Victoire" if self.check["won"] else "Défaite"], ["Détail", verdict.detail]]}

    def _follow_riot(self, now) -> bool:
        """Cherche la partie en arrière-plan. Renvoie True quand l'écran doit changer."""
        game, check = self.game, self.check
        if not self._riot_on or game.phase not in (Phase.DEBATE, Phase.VOTE) or not any(self.riot.name(p.user_id) for p in game.players):
            return False
        if not check:
            self.check = {"state": "search", "ended": now, "next": now}
            return True
        if self._search is not None and self._search.done():
            task, self._search = self._search, None
            if (error := task.exception()) is None:
                if data := task.result():
                    self._take_match(data, now)
                    return True
            elif isinstance(error, RiotKeyError):
                LOGGER.error("%s", error)
                check["state"] = "refused"
                return True
            elif isinstance(error, RiotError):
                LOGGER.warning("Riot : %s", error)
            else:
                LOGGER.error("Recherche de la partie chez Riot en échec", exc_info=error)
        if check["state"] != "search" or self._search is not None or now < check["next"]:
            return False
        if now - check["ended"] > RIOT_GIVE_UP:
            check["state"] = "missing"
            return True
        check["next"] = now + RIOT_EVERY
        self._search = asyncio.create_task(self.riot.find(self.people(), game.started_at, check["ended"]))
        return False

    def _take_match(self, data, now):
        verdicts = verify(self.game, data, int(self.game.started_at * 1000), self.riot.order_checks)
        self.check.update(state="found", won=data.won, verdicts={str(uid): [v.done, v.detail] for uid, v in verdicts.items()})
        if not self.game.match_result_known():
            self.game.set_match_result(data.won)
        self._tell_all("🔎 Partie retrouvée", "Riot confirme votre résultat. Regarde le verdict de ta mission sur le site.", now)

    def _apply_riot(self):
        """Juste avant les résultats : les verdicts certains remplacent les déclarations."""
        if self.check.get("state") != "found":
            return
        game = self.game
        self.check["overridden"] = game._won != self.check["won"]
        if self.check["overridden"]:
            return
        lied = []
        for p in game.players:
            done = self._verdict(p.user_id).done
            if done is None or p.role_id in game.config.scoring.auto_objectives:
                continue
            if game._objectives.get(p.user_id, done) != done:
                lied.append(p.user_id)
            game.declare_objective(p.user_id, done)
        self.check["lied"] = lied

    def _riot_note(self) -> dict[str, Any] | None:
        if self.check.get("state") != "found":
            return None
        if self.check.get("overridden"):
            return {"title": "Missions vérifiées par Riot", "text": "L'hôte a indiqué un autre résultat que Riot : les déclarations des joueurs ont été gardées."}
        lines = []
        for p in self.game.players:
            verdict = self._verdict(p.user_id)
            said = {True: "remplie", False: "ratée", None: "sur déclaration"}[verdict.done]
            lines.append(f"{p.name}, {self.game.role_of(p.user_id).name} : {said}. {verdict.detail[:1].upper()}{verdict.detail[1:]}." + (" Avait déclaré le contraire !" if p.user_id in self.check.get("lied", ()) else ""))
        return {"title": "Missions vérifiées par Riot", "text": "\n".join(lines)}

    def _others(self, user_id):
        return [(p.user_id, p.name) for p in self.game.players if p.user_id != user_id]

    def _actions(self, user_id, now):
        game, phase = self.game, self.game.phase
        size = game.config.rules.player_count
        if not self._is_player(user_id):
            full = len(game.players) >= size
            return [action("join", "Rejoindre la partie", kind="primary")] if phase is Phase.LOBBY and not full else []
        host, out = user_id == game.host_id, []
        if phase is Phase.LOBBY:
            if host and len(game.players) == size:
                out.append(action("draw", "Tirer les rôles", kind="primary"))
            if gone := [(p.user_id, p.name) for p in game.players if host and p.user_id in self.absent and p.user_id != user_id]:
                out.append(remove_action(gone))
            out.append(action("leave", "Quitter le salon"))
        elif phase is Phase.ROLES_ASSIGNED and host:
            out.append(action("start", "La partie LoL commence", kind="primary", note="Clique au début de la partie : les ordres sont minutés à partir de là."))
        elif phase is Phase.IN_GAME:
            out += self._in_game_actions(user_id, now)
            if host:
                out.append(action("finish", "La partie LoL est finie", confirm="Terminer la partie pour tout le monde ?"))
        elif phase in (Phase.DEBATE, Phase.VOTE):
            out += self._ending_actions(user_id, host)
        elif phase is Phase.RESULTS and not self.recorded:
            out.append(action("save_scores", "Enregistrer les scores", kind="primary", note="Les scores n'ont pas pu être enregistrés. Réessaie."))
        elif phase is Phase.RESULTS and host:
            out.append(replay_action())
        if phase in (Phase.LOBBY, Phase.ROLES_ASSIGNED) and self._riot_on and user_id > 0 and not self.riot.name(user_id):
            out.append(action("link", "Relier mon compte", note="Le site vérifiera ta mission tout seul après la partie. Tu peux le changer dans ton profil.", fields=[field("riot", "Ton pseudo LoL, avec ce qui suit le #", max=24)]))
        if phase not in (Phase.RESULTS, Phase.CANCELLED):
            if host:
                out.append(action("cancel", "Annuler la partie", kind="danger", confirm="Annuler la partie ? Personne ne marquera de points."))
            else:
                claimed = user_id in game._host_claims
                out.append(action("claim_host", "Remplacer l'hôte", note="Ta demande est notée. Il faut qu'un autre joueur clique aussi." if claimed else "Si l'hôte est absent, deux joueurs qui cliquent suffisent."))
        return out

    def _in_game_actions(self, user_id, now):
        game, out = self.game, []
        player, timers = game.player(user_id), game.config.timers.voleur
        elapsed = now - game.started_at
        if player.role_id == "voleur" and not game._stolen and timers.window_start_minute * 60 <= elapsed < timers.window_end_minute * 60:
            out.append(action("steal", "Voler ce rôle", kind="primary", confirm="Tu ne peux voler qu'une fois. On y va ?", fields=[field("target", "Ta victime", self._others(user_id))]))
        if game.can_accuse(user_id, now):
            out.append(action("accuse", "Accuser", kind="primary", confirm="Tu n'as qu'un seul essai. On y va ?", fields=[field("suspect", "Qui t'a volé ton rôle ?", self._others(user_id))]))
        if curses := game.pending_curses(user_id):
            out.append(action("curse", "Lancer cette malédiction", kind="primary", fields=[field("curse", "Malédiction pour le Voleur", [(c, c) for c in curses])]))
        puppet = game.config.side_quests.puppet
        if game.side_quest_role(user_id) == "puppeteer" and game.orders_sent(user_id) < puppet.max_orders:
            out.append(action("order", "Envoyer l'ordre", kind="primary", fields=[field("text", "Ordre pour ta marionnette", max=puppet.max_length, suggestions=list(puppet.suggestions))]))
        return out

    def _ending_actions(self, user_id, host):
        game, out = self.game, []
        declared = game._objectives.get(user_id)
        out.append(action("declare", "Déclarer" if declared is None else "Changer ma réponse", kind="primary" if declared is None else "plain",
                          fields=[field("done", "As-tu rempli ton objectif ?", [("yes", "Oui, objectif rempli"), ("no", "Non, objectif raté")], None if declared is None else "yes" if declared else "no")]))
        if game.phase is Phase.VOTE:
            mine = game._votes.get(user_id, {})
            fields = [field(f"p{uid}", f"Rôle de {name}", roles, mine.get(uid)) for uid, name, roles in vote_options(game, user_id, game.config)]
            question, players = side_options(game, user_id, self.texts)
            if question:
                guess = game._side_guesses.get(user_id)
                fields.append(field("side", self.texts.get("side_question_" + question), players, None if guess is None else str(guess)))
            out.append(action("vote", "Changer mon vote" if mine else "Voter", kind="plain" if mine else "primary", fields=fields))
            if game.missing_voters() or game.missing_declarations():
                out.append(action("nudge", "Relancer les retardataires"))
        if host:
            result = {True: "win", False: "loss", None: None}[game._won]
            out.append(action("result", "Enregistrer le résultat", kind="primary" if result is None else "plain", fields=[field("won", "Résultat de la partie LoL", [("win", "Victoire"), ("loss", "Défaite")], result)]))
            if game.phase is Phase.DEBATE:
                out.append(action("start_vote", "Ouvrir le vote"))
            else:
                late = {*game.missing_voters(), *game.missing_declarations()}
                names = ", ".join(p.name for p in game.players if p.user_id in late)
                out.append(action("results", "Afficher les résultats", confirm=f"Il manque encore : {names}. Un vote manquant ne rapporte rien et un objectif non déclaré vaut 0 point. Afficher quand même ?" if late else None))
        return out

    def _results(self):
        game, config = self.game, self.game.config
        results = game.compute_results()
        scores = []
        for row in results.ranking:
            first, last = config.roles[row.initial_role_id].name, game.role_of(row.user_id).name
            lines = [[line.text, line.points] for line in row.lines]
            scores.append({"name": row.name, "total": row.total, "detail": first if first == last else f"{first} → {last}", "lines": lines})
        rows = []
        for voter in game.players:
            guesses, cells = game.votes().get(voter.user_id, {}), []
            for target in game.players:
                role = guesses.get(target.user_id)
                cells.append({"text": config.roles[role].name if role else "", "good": role is not None and role in (target.initial_role_id, target.role_id)})
            rows.append({"name": voter.name, "cells": cells})
        puppet = plain(self.texts.get("recap_no_puppet")) if results.puppeteer_id is None else plain(self.texts.get("recap_puppet", puppeteer=game.player(results.puppeteer_id).name, puppet=game.player(results.puppet_id).name))
        notes = [{"title": "Quête bonus", "text": puppet}, {"title": "Les coulisses", "text": plain(spectator_reveal_spec(game, results, config, self.texts).description)}]
        if note := self._riot_note():
            notes.insert(0, note)
        if self.unlocked:
            notes.insert(0, {"title": "Succès débloqués", "text": "\n".join(self.unlocked)})
        return {"intro": "Victoire sur la Faille." if game._won else "Défaite sur la Faille.", "scores": scores,
                "table": {"title": "Qui a deviné qui", "head": [p.name for p in game.players], "rows": rows}, "notes": notes}

    # ── Actions ──────────────────────────────────────────────────────────
    async def act(self, user_id, name, action_id, data, now):
        # L'écran d'un joueur ne propose que ce qu'il a le droit de faire : la même liste sert de contrôle.
        values = check_action(self._actions(user_id, now), action_id, data)
        try:
            await getattr(self, "_do_" + action_id)(user_id, name, values, now)
        except GameError as error:
            raise ActionError(str(error)) from error
        if user_id == self.game.host_id and action_id != "claim_host":
            self.game.host_is_active()

    def _tell_all(self, title, text, now, only=None):
        for p in self.game.players:
            if only is None or p.user_id in only:
                self.tell(p.user_id, title, text, now)

    def _tell_event(self, event, now):
        spec = event_spec(event, self.texts)
        self.tell(event.recipient_id, plain(spec.title), plain(spec.description), now)

    async def _do_join(self, user_id, name, values, now):
        self.game.join(user_id, name)

    async def _do_link(self, user_id, name, values, now):
        await self.riot.link(user_id, values["riot"])

    async def _do_leave(self, user_id, name, values, now):
        self.game.leave(user_id)

    async def _do_remove(self, user_id, name, values, now):
        self.game.leave(int(values["who"]))

    async def _do_again(self, user_id, name, values, now):
        """Une nouvelle partie dans le même salon, avec les joueurs encore là."""
        staying = [p for p in self.game.players if p.user_id == user_id or p.user_id not in self.absent]
        self.game = Game(load_site_config(), user_id)
        for p in staying:
            self.game.join(p.user_id, p.name)
        # Les rôles et les ordres de la partie d'avant ne doivent plus s'afficher.
        self.messages, self.recorded, self.unlocked, self.later, self.last_nudge = [], False, [], [], 0.0
        self.check, self._search = {}, None
        self._tell_all("🔁 On rejoue", f"{name} relance une partie. Reviens dans le salon.", now, {p.user_id for p in staying} - {user_id})

    async def _do_draw(self, user_id, name, values, now):
        self.game.assign_roles(random.Random())
        self._tell_all("🎲 Rôles distribués", "Ton rôle t'attend sur le site. Et fais semblant de rien.", now)

    async def _do_start(self, user_id, name, values, now):
        self.game.start_match(now)
        self.tick(now)

    async def _do_finish(self, user_id, name, values, now):
        self.game.start_debate()
        self._tell_all("⚖️ Place au débat", "La partie est finie. Déclare ton objectif sur le site.", now)

    async def _do_cancel(self, user_id, name, values, now):
        self.game.cancel()

    async def _do_claim_host(self, user_id, name, values, now):
        self.game.claim_host(user_id)

    async def _do_steal(self, user_id, name, values, now):
        event = self.game.steal_role(user_id, int(values["target"]), now)
        self._tell_event(event, now)

    async def _do_accuse(self, user_id, name, values, now):
        result = self.game.accuse(user_id, int(values["suspect"]), now)
        self._tell_event(result, now)
        if result.correct:
            self._tell_event(ThiefUnmasked(self.game.thief_id, self.texts.get("thief_unmasked")), now)

    async def _do_curse(self, user_id, name, values, now):
        self._tell_event(self.game.choose_curse(user_id, values["curse"], now), now)

    async def _do_order(self, user_id, name, values, now):
        self._tell_event(self.game.puppet_order(user_id, values["text"], now), now)

    async def _do_declare(self, user_id, name, values, now):
        self.game.declare_objective(user_id, values["done"] == "yes")

    async def _do_vote(self, user_id, name, values, now):
        side = values.pop("side", None)
        self.game.submit_vote(user_id, {int(key[1:]): role for key, role in values.items()}, None if side is None else int(side))

    async def _do_nudge(self, user_id, name, values, now):
        if now - self.last_nudge < NUDGE_SECONDS:
            raise ActionError("Ils viennent d'être relancés. Laisse-leur une minute.")
        self.last_nudge = now
        self._tell_all("🔔 On t'attend", "Il te reste un vote ou un objectif à déclarer sur le site.", now, {*self.game.missing_voters(), *self.game.missing_declarations()})

    async def _do_result(self, user_id, name, values, now):
        self.game.set_match_result(values["won"] == "win")

    async def _do_start_vote(self, user_id, name, values, now):
        self.game.start_vote()
        self._tell_all("🗳️ Le vote est ouvert", "Devine le rôle de chacun sur le site.", now)

    async def _do_results(self, user_id, name, values, now):
        if not self.game.match_result_known():
            raise ActionError("Indique d'abord le résultat LoL : victoire ou défaite.")
        self._apply_riot()
        self.game.show_results(force=True)
        self._tell_all("🏁 Résultats", "Le verdict est tombé. Tout est sur le site.", now)
        await self._record(now)

    async def _do_save_scores(self, user_id, name, values, now):
        await self._record(now)

    async def _record(self, now):
        """Enregistre les scores. En cas d'échec, les joueurs gardent un bouton pour réessayer."""
        if self.recorded:
            return
        if self.test:
            self.recorded = True  # rien ne va au classement
            return
        results = self.game.compute_results()
        ended = dt.datetime.fromtimestamp(now, dt.timezone.utc)
        self.recorded = True  # avant l'attente : deux clics ne doivent pas compter la partie deux fois
        try:
            game_id = await self.storage.record_game(self.game, results, SITE_GUILD, dt.datetime.fromtimestamp(self.game.started_at, dt.timezone.utc), ended)
        except Exception:
            self.recorded = False
            LOGGER.exception("Could not save game statistics")
            return
        try:
            names = {item["id"]: f"{item['emoji']} {item['nom']}" for item in load_achievements(ROOT / "config" / "achievements.yaml")}
            for rank, player in enumerate(results.ranking, 1):
                profile = await self.storage.profile(player.user_id)
                ids = achievements_to_unlock(player, rank=rank, won=bool(self.game._won), history=await self.storage.recent_results(player.user_id, 50),
                                             impostor_found_total=await self.storage.impostor_found_count(player.user_id), games_played=profile.games if profile else 0)
                for achievement_id in sorted(ids):
                    if await self.storage.unlock_achievement(player.user_id, achievement_id, ended, game_id):
                        self.unlocked.append(f"{player.name} : {names[achievement_id]}")
        except Exception:
            LOGGER.exception("Could not evaluate achievements")

    # ── Ordres minutés ───────────────────────────────────────────────────
    def tick(self, now):
        events = self.game.due_events(now)
        if self.catching_up:
            # Après une coupure, seul le dernier événement de chaque sorte compte encore.
            events = list({(type(event), event.recipient_id): event for event in events}.values())
            self.catching_up = False
        due = [uid for at, uid in self.later if at <= now]
        self.later = [row for row in self.later if row[0] > now]
        for user_id in due:
            self.tell(user_id, "🔊 Message d'essai", "Si tu m'entends, la voix marche pendant ta partie.", now)
        for event in events:
            self._tell_event(event, now)
            if isinstance(event, (DroidOrder, DoubleFaceSwitch)):
                self.game.mark_received(event, now)
        return self._follow_riot(now) or bool(events or due)

    # ── Parties de test ──────────────────────────────────────────────────
    def add_simulated_players(self):
        for number in range(1, self.game.config.rules.player_count - len(self.game.players) + 1):
            self.game.join(-number, f"Robot {number}")

    def test_actions(self, user_id, now):
        game, phase, out = self.game, self.game.phase, []
        names = [(p.user_id, p.name) for p in game.players]
        if phase in (Phase.ROLES_ASSIGNED, Phase.IN_GAME):
            if not game._stolen:
                roles = [(key, role.name) for key, role in game.config.roles.items() if role.enabled]
                out.append(action("role", "Donner ce rôle", note="Si un autre joueur l'a déjà, ils échangent.", fields=[field("role", f"Rôle de {game.player(user_id).name}", roles, game.player(user_id).role_id)]))
            out.append(action("puppet", "Activer la quête bonus", fields=[field("puppeteer", "Marionnettiste", names, str(game.puppeteer_id)), field("puppet", "Marionnette", names, str(game.puppet_id))]))
        if phase is Phase.IN_GAME:
            for role_id, action_id, label in (("droide", "droid", "Envoyer un ordre au Droïde"), ("double_face", "switch", "Faire changer de camp Double-face")):
                if holder := game._holder(role_id):
                    out.append(action(action_id, label, note=f"C'est {holder.name} qui le reçoit."))
            out.append(action("skip", "Avancer le temps", fields=[field("minutes", "Durée", [(m, f"{m} minutes") for m in (1, 5, 15, 30)], "5")]))
        if phase in (Phase.DEBATE, Phase.VOTE):
            out.append(action("robots", "Faire répondre les robots", note="Ils déclarent leur objectif, et votent au hasard si le vote est ouvert."))
        if phase is not Phase.RESULTS:
            out.append(action("sound", "Programmer un message d'essai", note="Pour vérifier la voix et la notification pendant une vraie partie de LoL.",
                              fields=[field("delay", "Quand", [("0", "Maintenant"), ("30", "Dans 30 secondes"), ("120", "Dans 2 minutes"), ("360", "Dans 6 minutes")], "30")]))
        return out

    async def act_test(self, user_id, action_id, data, now):
        if not self.test:
            raise ActionError("Ces outils sont réservés aux parties de test.")
        values, game = check_action(self.test_actions(user_id, now), action_id, data), self.game
        if action_id == "role":
            self._give_role(user_id, values["role"])
        elif action_id == "puppet":
            if values["puppeteer"] == values["puppet"]:
                raise ActionError("Choisis deux joueurs différents.")
            game._puppeteer_id, game._puppet_id = int(values["puppeteer"]), int(values["puppet"])
        elif action_id == "droid":
            game._droid_times[game._due_index["droide"]] = now - game.started_at
        elif action_id == "switch":
            game._double_times[game._due_index["double_face"]] = now - game.started_at
        elif action_id == "skip":
            game.started_at -= int(values["minutes"]) * 60
            self.catching_up = True  # un seul message par sorte, pas toute la file
        elif action_id == "robots":
            self._robots_answer()
        elif action_id == "sound":
            self.later.append([now + int(values["delay"]), user_id])
        self.tick(now)

    def _give_role(self, user_id, role_id):
        game, player = self.game, self.game.player(user_id)
        if other := next((p for p in game.players if p.role_id == role_id and p is not player), None):
            other.role_id = player.role_id
        player.role_id = role_id
        for p in game.players:
            p.initial_role_id = p.role_id
            needs_target = game.config.roles[p.role_id].target == "other_player"
            if not needs_target:
                p.target_id = None
            elif p.target_id is None:
                p.target_id = random.choice([uid for uid, _ in self._others(p.user_id)])
        self.catching_up = True

    def _robots_answer(self):
        game = self.game
        for p in game.players:
            if p.user_id >= 0:
                continue
            if p.user_id not in game._objectives:
                game.declare_objective(p.user_id, random.random() < 0.5)
            if game.phase is Phase.VOTE and p.user_id not in game._votes:
                guesses = {uid: random.choice(roles)[0] for uid, _, roles in vote_options(game, p.user_id, game.config)}
                question, players = side_options(game, p.user_id, self.texts)
                game.submit_vote(p.user_id, guesses, random.choice(players)[0] if question else None)

    # ── Pages des scores et des profils ──────────────────────────────────────────────────
    @classmethod
    async def score_page(cls, storage, user_id: int) -> dict[str, Any]:
        role = role_names()
        season = await storage.current_season(dt.datetime.now(dt.timezone.utc))
        board = [{"name": e.name, "points": e.points, "games": e.games, "wins": e.wins, "user_id": e.user_id, "me": e.user_id == user_id} for e in await storage.leaderboard(season.id, 50)]
        history = []
        for item in await storage.history(10):
            players = [{"name": name, "role": role(first, last), "points": points} for _, name, first, last, points in item.players]
            history.append({"date": item.started_at, "won": item.won, "players": sorted(players, key=lambda p: -p["points"])})
        return {"game": cls.game_name, "season": season.name, "board": board, "history": history}

    @classmethod
    async def player_page(cls, storage, user_id: int) -> dict[str, Any]:
        """Tout ce que le site montre d'un joueur, depuis sa première partie."""
        role, profile = role_names(), await storage.profile(user_id)
        stats = [] if profile is None else [
            ["Parties", str(profile.games)], ["Victoires", f"{profile.wins / profile.games:.0%}"], ["Points", str(profile.points)], ["Moyenne", f"{profile.avg_points:.1f}".replace(".", ",")],
            ["Meilleure partie", str(profile.best_game_points)], ["Objectifs remplis", f"{profile.objectives_done}/{profile.games}"], ["Rôles bien devinés", f"{profile.guess_accuracy:.0%}"], ["Fois démasqué", str(profile.times_unmasked)]]
        played = [] if profile is None else [[role(key, key), count] for key, count in sorted(profile.roles_played.items(), key=lambda item: -item[1])]
        history = [{"date": r.started_at, "won": r.won, "role": role(r.initial_role, r.final_role), "points": r.total} for r in await storage.recent_results(user_id, 8)]
        done = {row[0] for row in await storage.achievements_of(user_id)}
        badges = [{"name": f"{a['emoji']} {a['nom']}", "text": a["description"], "done": a["id"] in done} for a in load_achievements(ROOT / "config" / "achievements.yaml")]
        return {"game": cls.game_name, "stats": stats, "roles": played, "history": history, "badges": badges, "count": profile.games if profile else 0}
