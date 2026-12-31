import pytest
from aiohttp import web

from riot.client import RiotClient, RiotError, RiotKeyError, RiotNotFound


@pytest.fixture
async def riot():
    seen, status = [], {"code": 200}

    async def handle(request):
        seen.append((request.raw_path, request.headers.get("X-Riot-Token")))
        return web.json_response({"puuid": "abc"}, status=status["code"])

    app = web.Application()
    app.router.add_get("/{path:.*}", handle)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    client = RiotClient("cle")
    client._account_host = client._match_host = f"http://127.0.0.1:{site._server.sockets[0].getsockname()[1]}"
    yield client, seen, status
    await client.close()
    await runner.cleanup()


async def test_requests_are_encoded_once_and_carry_the_key(riot):
    client, seen, _ = riot
    assert await client.puuid("Élo d'or", "EUW") == "abc"
    await client.match_ids("p1", 42)
    assert seen[0] == ("/riot/account/v1/accounts/by-riot-id/%C3%89lo%20d%27or/EUW", "cle")
    assert seen[1][0] == "/lol/match/v5/matches/by-puuid/p1/ids?startTime=42&count=20"


@pytest.mark.parametrize("code,error", [(401, RiotKeyError), (403, RiotKeyError), (404, RiotNotFound), (429, RiotError), (503, RiotError)])
async def test_errors(riot, code, error):
    client, _, status = riot
    status["code"] = code
    with pytest.raises(error):
        await client.puuid("Nom", "EUW")


async def test_private_match_is_not_a_key_problem(riot):
    client, _, status = riot
    status["code"] = 403
    with pytest.raises(RiotNotFound):
        await client.match("EUW1_1")
    with pytest.raises(RiotKeyError):
        await client.match_ids("p1", 1)


def test_sea_uses_asia_for_accounts():
    client = RiotClient("cle", "sea")
    assert "//asia." in client._account_host and "//sea." in client._match_host
