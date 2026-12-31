import asyncio

import pytest
from aiohttp import WSServerHandshakeError
from aiohttp.test_utils import TestClient, TestServer

from game.storage import Storage
from web.server import Site


class Player:
    def __init__(self, client, origin):
        self.client, self.headers = client, {"Origin": origin}

    async def post(self, path, **data):
        response = await self.client.post(path, json=data, headers=self.headers)
        return response.status, await response.json()

    async def ws(self, room=""):
        return await self.client.ws_connect(f"/ws?room={room}", headers=self.headers)


@pytest.fixture
async def world(tmp_path):
    clock = [1_800_000_000.0]
    storage = await Storage.open(str(tmp_path / "site.db"))
    site = Site(storage, lambda: clock[0])
    await site.start()
    server = TestServer(site.app())
    await server.start_server()
    clients = []

    async def player(name=None):
        client = TestClient(server)
        clients.append(client)
        me = Player(client, str(server.make_url("/")).rstrip("/"))
        if name:
            assert (await me.post("/api/signup", name=name, password="motdepasse", invite=await site.accounts.invite_code()))[0] == 200
        return me
    yield site, player, clock, storage
    for client in clients:
        await client.close()
    await storage.close()


async def last(ws):
    """Dernier état reçu."""
    state = await ws.receive_json(timeout=2)
    while True:
        try:
            state = await ws.receive_json(timeout=0.1)
        except asyncio.TimeoutError:
            return state


async def test_everything_needs_an_account(world):
    site, player, *_ = world
    stranger = await player()
    assert (await stranger.client.get("/")).status == 200
    for path in ("/api/me", "/api/scores"):
        assert (await stranger.client.get(path)).status == 401
    assert (await stranger.post("/api/rooms", game="among-legends"))[0] == 401
    with pytest.raises(WSServerHandshakeError):
        await stranger.ws()


async def test_requests_from_another_site_are_refused(world):
    _, player, *_ = world
    nox = await player("Nox")
    evil = {"Origin": "https://ailleurs.example"}
    assert (await nox.client.post("/api/rooms", json={"game": "among-legends"}, headers=evil)).status == 403
    with pytest.raises(WSServerHandshakeError):
        await nox.client.ws_connect("/ws", headers=evil)
    assert (await nox.client.post("/api/rooms", data='{"game":"among-legends"}', headers=nox.headers)).status == 403


async def test_live_order_goes_to_one_player_only(world):
    site, player, clock, storage = world
    players = [await player(name) for name in ("Nox", "Lila", "Sam", "Kiwi", "Max")]
    _, created = await players[0].post("/api/rooms", game="among-legends")
    path = f"/api/rooms/{created['code']}/act"
    for p in players[1:]:
        assert (await p.post(path, action="join"))[0] == 200
    assert (await players[1].post(path, action="draw"))[0] == 400
    await players[0].post(path, action="draw")
    room = site.rooms[created["code"]]
    game = room.game.game
    for p, role in zip(game.players, ("imposteur", "droide", "escroc", "pacifiste", "serpentin")):
        p.role_id = p.initial_role_id = role
    await players[0].post(path, action="start")
    sockets = [await p.ws(created["code"]) for p in players]
    before = [await last(ws) for ws in sockets]
    assert all(row["online"] for row in before[-1]["players"])
    clock[0] += 9 * 60
    await site.tick()
    states = [await last(ws) for ws in sockets]
    order = states[1]["messages"][0]
    assert order["title"] == "🤖 Nouvel ordre"
    assert all(order["text"] not in str(s) for i, s in enumerate(states) if i != 1)

    # Redémarrage : le salon, les rôles et les messages reviennent de la base.
    again = Site(storage, lambda: clock[0])
    await again.start()
    assert again.rooms[created["code"]].game.inbox(game.players[1].user_id, clock[0])[0]["text"] == order["text"]


async def test_logout_closes_the_live_page(world):
    _, player, *_ = world
    nox = await player("Nox")
    ws = await nox.ws()
    assert (await ws.receive_json())["type"] == "home"
    await nox.post("/api/logout")
    await ws.receive(timeout=2)
    assert ws.closed and (await nox.client.get("/api/me")).status == 401


async def test_forgotten_room_disappears(world):
    site, player, clock, _ = world
    nox = await player("Nox")
    _, created = await nox.post("/api/rooms", game="among-legends")
    ws = await nox.ws(created["code"])
    clock[0] += 25 * 3600
    await site.tick()
    assert (await last(ws))["type"] == "gone" and not site.rooms


@pytest.mark.parametrize("payload", [{"action": "vote"}, {"action": "__init__"}, {"action": 3}, [], {"action": "join", "data": [1]}])
async def test_bad_actions_are_refused_politely(world, payload):
    _, player, *_ = world
    nox = await player("Nox")
    _, created = await nox.post("/api/rooms", game="among-legends")
    response = await nox.client.post(f"/api/rooms/{created['code']}/act", json=payload, headers=nox.headers)
    assert response.status == 400 and (await response.json())["error"]
