"""Formatage pur des textes du maître du jeu."""
from __future__ import annotations

import random
from pathlib import Path
from typing import Any

import yaml


class Texts:
    def __init__(self, data: dict[str, Any], rng: random.Random | None = None):
        self.data = data
        self.rng = rng or random.Random()

    @classmethod
    def load(cls, path: str | Path, rng: random.Random | None = None) -> "Texts":
        with Path(path).open(encoding="utf-8") as f:
            data = yaml.safe_load(f) or {}
        return cls(data.get("texts", data), rng)

    def get(self, key: str, **fmt: Any) -> str:
        if key not in self.data:
            raise KeyError(f"Clé de texte absente : {key}")
        value = self.data[key]
        if isinstance(value, list):
            value = self.rng.choice(value)
        return str(value).format(**fmt)


def lobby_text(game, texts: Texts) -> str:
    return texts.get("lobby", host=game.player(game.host_id).name,
                     names=", ".join(p.name for p in game.players), count=len(game.players), max=game.config.rules.player_count)


def role_dm_text(game, user_id: int, config, texts: Texts) -> str:
    player = game.player(user_id)
    role = game.role_of(user_id)
    text = texts.get("role_dm", role=role.name, mj_intro=role.mj_intro, objective=role.objective)
    if player.target_id is not None:
        target = game.player(player.target_id).name
        key = f"role_target_{player.role_id}"
        if key not in texts.data:
            key = "role_target_default"
        text += "\n" + texts.get(key, target=target)
    return text


def side_quest_dm_text(game, user_id: int, texts: Texts) -> str | None:
    role = game.side_quest_role(user_id)
    if role == "puppeteer":
        puppet = game.player(game.puppet_id).name
        return texts.get("side_puppeteer_dm", puppet=puppet, max_orders=game.config.side_quests.puppet.max_orders)
    if role == "puppet":
        return texts.get("side_puppet_dm")
    return None


def vote_options(game, voter_id: int, config) -> list[tuple[int, str, list[tuple[str, str]]]]:
    roles = [(role_id, role.name) for role_id, role in config.roles.items() if role.enabled]
    return [
        (player.user_id, player.name, list(roles))
        for player in game.players
        if player.user_id != voter_id
    ]


def side_options(game, voter_id: int, texts: Texts) -> tuple[str | None, list[tuple[int, str]]]:
    # Même sans quête active, tout le monde (sauf le marionnettiste) reçoit la question :
    # sinon on devinerait qu'il n'y a pas de marionnette, et le moteur exige une réponse.
    question = game.side_question(voter_id)
    if question is None:
        return None, []
    players = [(p.user_id, p.name) for p in game.players if p.user_id != voter_id]
    if question == "who_is_puppet":
        return question, players + [(0, texts.get("side_nobody"))]
    return question, players


def status_text(game, texts: Texts) -> str:
    phase = texts.get("phase_" + game.phase.name.lower())
    missing_votes = ", ".join(game.player(uid).name for uid in game.missing_voters()) if game.phase.name in ("VOTE", "DEBATE") else "personne"
    missing_decl = ", ".join(game.player(uid).name for uid in game.missing_declarations()) if game.phase.name in ("VOTE", "DEBATE") else "personne"
    won = getattr(game, "_won", None)
    result = texts.get("result_win") if won is True else texts.get("result_loss") if won is False else texts.get("result_unknown")
    return texts.get("status", phase=phase, missing_votes=missing_votes or "personne", missing_declarations=missing_decl or "personne", result=result)


def recap_text(game, results, config, texts: Texts) -> str:
    rows = {r.user_id: r for r in results.players}
    medals = ("🥇", "🥈", "🥉")
    out = [texts.get("recap_title")]
    for r in results.players:
        initial = config.roles[r.initial_role_id].name
        final = game.role_of(r.user_id).name
        target = next((p.name for p in game.players if p.user_id == r.target_id), "aucune") if r.target_id else "aucune"
        out.append(texts.get("recap_player", player=r.name, initial=initial, final=final, target=target))
        out.extend(texts.get("score_line", text=line.text, points=line.points) for line in r.lines)
    if results.puppeteer_id is None:
        out.append(texts.get("recap_no_puppet"))
    else:
        out.append(texts.get("recap_puppet", puppeteer=game.player(results.puppeteer_id).name, puppet=game.player(results.puppet_id).name))
    out.append(texts.get("ranking_title"))
    out.extend(texts.get("rank_line", medal=medals[i] if i < 3 else f"{i+1}.", player=r.name, points=r.total) for i, r in enumerate(results.ranking))
    return "\n".join(out)
