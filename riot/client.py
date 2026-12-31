"""Client minimal de l'API de Riot (account-v1 et match-v5)."""
from __future__ import annotations

from typing import Any
from urllib.parse import quote

import aiohttp
from yarl import URL


class RiotError(Exception):
    """Riot ne répond pas correctement ; on peut réessayer plus tard."""


class RiotKeyError(RiotError):
    """Clé API absente, expirée ou refusée."""


class RiotNotFound(RiotError):
    """La ressource demandée n'existe pas ou n'est pas publique."""


class RiotClient:
    def __init__(self, api_key: str, region: str = "europe"):
        self._key = api_key
        self._match_host = f"https://{region}.api.riotgames.com"
        # account-v1 n'est pas servi par la région « sea » ; n'importe quelle autre région convient.
        self._account_host = f"https://{'asia' if region == 'sea' else region}.api.riotgames.com"
        self._session: aiohttp.ClientSession | None = None

    async def close(self) -> None:
        if self._session is not None:
            await self._session.close()

    async def _get(self, url: str, params: dict[str, Any] | None = None) -> Any:
        if self._session is None:
            self._session = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=15), trust_env=True)
        # Les chemins sont déjà encodés : yarl ne doit pas les encoder une seconde fois.
        target = URL(url, encoded=True).with_query(params) if params else URL(url, encoded=True)
        try:
            async with self._session.get(target, headers={"X-Riot-Token": self._key}) as response:
                if response.status == 200:
                    return await response.json()
                status = response.status
        except (aiohttp.ClientError, TimeoutError, ValueError) as error:
            raise RiotError(f"Riot injoignable : {type(error).__name__}") from error
        if status == 401:
            raise RiotKeyError("Clé Riot refusée (401)")
        if status == 403:
            # Sur un match précis, 403 signale une partie privée ; ailleurs, une clé expirée.
            if "/matches/" in url and "/by-puuid/" not in url:
                raise RiotNotFound("Partie privée (403)")
            raise RiotKeyError("Clé Riot refusée (403)")
        if status == 404:
            raise RiotNotFound("Introuvable chez Riot (404)")
        raise RiotError(f"Réponse {status} de Riot")

    async def puuid(self, game_name: str, tag_line: str) -> str:
        path = f"/riot/account/v1/accounts/by-riot-id/{quote(game_name, safe='')}/{quote(tag_line, safe='')}"
        return (await self._get(self._account_host + path))["puuid"]

    async def match_ids(self, puuid: str, start_time: int) -> list[str]:
        return await self._get(f"{self._match_host}/lol/match/v5/matches/by-puuid/{puuid}/ids", {"startTime": start_time, "count": 20})

    async def match(self, match_id: str) -> dict:
        return await self._get(f"{self._match_host}/lol/match/v5/matches/{match_id}")

    async def timeline(self, match_id: str) -> dict:
        return await self._get(f"{self._match_host}/lol/match/v5/matches/{match_id}/timeline")
