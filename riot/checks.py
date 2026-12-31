"""Vérification pure des missions à partir des données de match de Riot.

Un verdict n'est rendu que s'il est certain ; sinon `done` vaut None et la déclaration du joueur compte.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from typing import Any

ROMEO_WINDOW_MS = 60_000
ORDER_GRACE_MS = 30_000  # le temps de lire le MP


@dataclass(frozen=True)
class Verdict:
    done: bool | None
    detail: str


@dataclass(frozen=True)
class MatchData:
    match: dict
    timeline: dict | None
    team_id: int
    participants: dict[int, dict]  # identifiant Discord -> participant Riot

    @property
    def won(self) -> bool:
        return any(p["win"] for p in self.team)

    @property
    def team(self) -> list[dict]:
        return [p for p in self.match["info"]["participants"] if p["teamId"] == self.team_id]

    def events(self, kind: str) -> list[dict]:
        if self.timeline is None:
            return []
        return [e for frame in self.timeline["info"]["frames"] for e in frame["events"] if e["type"] == kind]


def match_overlaps(match: dict, started_ms: int, finished_ms: int) -> bool:
    """La partie s'est-elle jouée entre « Partie lancée » et « Partie finie » ? Les remakes sont exclus."""
    info = match["info"]
    if any(p.get("gameEndedInEarlySurrender") for p in info["participants"]):
        return False
    return info["gameEndTimestamp"] >= started_ms and info["gameStartTimestamp"] <= finished_ms


def locate(match: dict, puuids: dict[int, str]) -> tuple[int, dict[int, dict]] | None:
    """Trouve l'équipe des joueurs ; il faut y voir plus de la moitié des tags enregistrés."""
    by_puuid = {p["puuid"]: p for p in match["info"]["participants"]}
    present = {uid: by_puuid[puuid] for uid, puuid in puuids.items() if puuid in by_puuid}
    if not present:
        return None
    team_id, count = Counter(p["teamId"] for p in present.values()).most_common(1)[0]
    if count * 2 <= len(puuids):
        return None
    return team_id, {uid: p for uid, p in present.items() if p["teamId"] == team_id}


def verify(game: Any, data: MatchData, started_ms: int, order_checks: dict[str, dict]) -> dict[int, Verdict]:
    """Rend un verdict pour chaque joueur de la partie."""
    return {p.user_id: _verify_player(game, p, data, started_ms, order_checks) for p in game.players}


def _verify_player(game, player, data: MatchData, started_ms: int, order_checks) -> Verdict:
    role, won = player.role_id, data.won
    result = "partie gagnée" if won else "partie perdue"
    # Rôles jugés sur le seul résultat de l'équipe : le tag du joueur est inutile.
    if role == "imposteur":
        return Verdict(not won, result)
    if role == "vole":
        return Verdict(won, result)
    if role == "double_face":
        return _double_face(game, data, started_ms, result)
    if role == "escroc":
        return Verdict(None, "ce sont les votes qui décident")
    if role in ("serpentin", "pacifiste", "super_heros", "droide") and not won:
        return Verdict(False, result)
    if role not in ("serpentin", "pacifiste", "super_heros", "droide", "romeo"):
        return Verdict(None, "les données de Riot ne montrent pas cette mission")
    me = data.participants.get(player.user_id)
    if me is None:
        return Verdict(None, "tag LoL absent ou introuvable dans la partie")
    if role == "romeo":
        return _romeo(game, player, me, data)
    if role == "droide":
        return _droide(game, player, me, data, started_ms, order_checks)
    return _team_stats(role, me, data.team)


def _team_stats(role: str, me: dict, team: list[dict]) -> Verdict:
    """À égalité avec un coéquipier, « le plus » et « le moins » sont acquis."""
    def best(key, pick=max):
        return me[key] == pick(p[key] for p in team)

    damage = "totalDamageDealtToChampions"
    score = f"{me['kills']}/{me['deaths']}/{me['assists']}"
    if role == "serpentin":
        return Verdict(best("deaths") and best(damage), f"{me['deaths']} morts (max de l'équipe : {max(p['deaths'] for p in team)}), {me[damage]} dégâts (max : {max(p[damage] for p in team)})")
    if role == "pacifiste":
        return Verdict(me["kills"] <= 3 and best("assists") and best("deaths", min), f"score {score}, max d'assists de l'équipe : {max(p['assists'] for p in team)}, min de morts : {min(p['deaths'] for p in team)}")
    return Verdict(best(damage) and best("kills") and best("assists"), f"score {score}, {me[damage]} dégâts (max de l'équipe : {max(p[damage] for p in team)})")


def _double_face(game, data: MatchData, started_ms: int, result: str) -> Verdict:
    """Compare le résultat au dernier camp annoncé au joueur avant la chute du Nexus."""
    ended = (data.match["info"]["gameEndTimestamp"] - started_ms) / 1000
    camps = [(d["received"], d["allegiance"]) for _, kind, d in game.timeline() if kind == "double_face" and d.get("received", ended + 1) <= ended]
    if not camps:
        return Verdict(None, "camp de fin de partie inconnu")
    camp = max(camps)[1]
    label = "allié" if camp == "allie" else "imposteur"
    return Verdict(data.won == (camp == "allie"), f"camp {label} à la fin, {result}")


def _romeo(game, player, me: dict, data: MatchData) -> Verdict:
    if data.timeline is None:
        return Verdict(None, "chronologie de la partie indisponible")
    if player.initial_role_id != "romeo":
        return Verdict(None, "rôle reçu en cours de partie")
    juliette = data.participants.get(player.target_id)
    if juliette is None:
        return Verdict(None, "tag LoL de Juliette absent ou introuvable dans la partie")
    kills = data.events("CHAMPION_KILL")
    mine = [e["timestamp"] for e in kills if e["victimId"] == me["participantId"]]
    hers = [e["timestamp"] for e in kills if e["victimId"] == juliette["participantId"]]
    end = data.timeline["info"]["frames"][-1]["timestamp"]
    followed, missed, unclear = 0, 0, 0
    for at in hers:
        if any(at <= t <= at + ROMEO_WINDOW_MS for t in mine):
            followed += 1
        elif at + ROMEO_WINDOW_MS > end or any(at - ROMEO_WINDOW_MS <= t < at for t in mine):
            unclear += 1  # partie finie avant la minute, ou Roméo sans doute déjà mort
        else:
            missed += 1
    detail = f"Juliette est morte {len(hers)} fois, suivie {followed} fois dans la minute"
    if missed:
        return Verdict(False, detail)
    if unclear:
        return Verdict(None, f"{detail}, {unclear} cas indécidables")
    return Verdict(True, detail)


def _droide(game, player, me: dict, data: MatchData, started_ms: int, order_checks) -> Verdict:
    info = data.match["info"]
    offset = started_ms - info["gameStartTimestamp"]  # du chrono du bot vers celui de la partie
    unproven = 0
    for _, kind, event in game.timeline():
        if kind != "droide" or event["player"] != player.name:
            continue
        if "received" not in event:
            unproven += 1  # MP jamais arrivé : on ne peut rien reprocher au joueur
            continue
        at = int(event["received"] * 1000) + offset
        end = info["gameEndTimestamp"] - info["gameStartTimestamp"]
        if at >= end:
            continue  # ordre reçu après la fin de la partie
        check = order_checks.get(event["order"])
        if check is None or data.timeline is None or at < 0:
            unproven += 1
            continue
        limit = at + check["minutes"] * 60_000 + ORDER_GRACE_MS
        takedown = any(at <= e["timestamp"] <= limit and me["participantId"] in (e.get("killerId"), *e.get("assistingParticipantIds", ())) for e in data.events("CHAMPION_KILL"))
        if takedown:
            continue
        if limit > end:
            unproven += 1
        else:
            return Verdict(False, f"ordre non exécuté : « {event['order']} »")
    if unproven:
        return Verdict(None, f"partie gagnée, mais {unproven} ordre(s) invisibles dans les données de Riot")
    return Verdict(True, "partie gagnée, tous les ordres exécutés")
