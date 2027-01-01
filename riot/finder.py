"""Retrouve chez Riot la partie que plusieurs joueurs ont faite ensemble. Partagé par le bot et par le site."""
from __future__ import annotations

from collections import Counter

from riot.checks import MatchData, locate, match_overlaps
from riot.client import RiotNotFound


async def find_match(client, puuids: dict[int, str], started_ms: int, finished_ms: int) -> MatchData | None:
    """La partie jouée entre ces deux instants par plus de la moitié des joueurs ayant un tag."""
    if not puuids:
        return None
    # L'hôte peut cliquer sur « Partie lancée » bien après le vrai début.
    since, seen = started_ms // 1000 - 3600, Counter()
    for puuid in puuids.values():
        seen.update(await client.match_ids(puuid, since))
    found = []
    for match_id, count in seen.items():
        if count * 2 <= len(puuids):
            continue
        try:
            match = await client.match(match_id)
        except RiotNotFound:
            continue
        if match_overlaps(match, started_ms, finished_ms) and (place := locate(match, puuids)):
            found.append((match["info"]["gameStartTimestamp"], match_id, match, place))
    if not found:
        return None
    _, match_id, match, (team_id, participants) = min(found, key=lambda row: row[0])
    try:
        timeline = await client.timeline(match_id)
    except RiotNotFound:
        timeline = None
    return MatchData(match, timeline, team_id, participants)
