import asyncio

import pytest
from aiohttp import WSServerHandshakeError
from aiohttp.test_utils import TestClient, TestServer

from game.storage import Storage
from web.accounts import AVATARS
from web.games.catalog import GAMES
from web.server import STATIC, Site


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
    for path in ("/api/me", "/api/scores", "/api/profile"):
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


async def test_empty_room_disappears_after_three_minutes(world):
    site, player, clock, storage = world
    nox = await player("Nox")
    _, created = await nox.post("/api/rooms", game="among-legends")
    code = created["code"]
    ws = await nox.ws(code)
    clock[0] += 600
    await site.tick()
    assert code in site.rooms  # quelqu'un regarde
    await ws.close()
    await site.tick()
    clock[0] += 179
    await site.tick()
    assert code in site.rooms
    ws = await nox.ws(code)  # revenir remet le compte à zéro
    await last(ws)
    await site.tick()
    await ws.close()
    await site.tick()
    clock[0] += 179
    await site.tick()
    assert code in site.rooms
    # Un redémarrage aussi, même après un long arrêt.
    clock[0] += 3600
    again = Site(storage, lambda: clock[0])
    await again.start()
    await again.tick()
    assert code in again.rooms
    clock[0] += 180
    await again.tick()
    assert not again.rooms


@pytest.mark.parametrize("payload", [{"action": "vote"}, {"action": "__init__"}, {"action": 3}, [], {"action": "join", "data": [1]}])
async def test_bad_actions_are_refused_politely(world, payload):
    _, player, *_ = world
    nox = await player("Nox")
    _, created = await nox.post("/api/rooms", game="among-legends")
    response = await nox.client.post(f"/api/rooms/{created['code']}/act", json=payload, headers=nox.headers)
    assert response.status == 400 and (await response.json())["error"]


# ── Admin et parties de test ─────────────────────────────────────────────

async def admin_room(world):
    site, player, clock, storage = world
    boss = await player("Boss")
    await site.accounts.make_admin("boss")
    status, created = await boss.post("/api/rooms", game="among-legends", test=True)
    assert status == 200
    path = f"/api/rooms/{created['code']}/act"

    async def act(action, tool=False, who=None, **data):
        status, answer = await boss.post(path, action=action, tool=tool, data=data, **({"as": str(who)} if who else {}))
        assert status == 200, answer
    return boss, created["code"], act


async def test_only_an_admin_can_open_a_test_game(world):
    site, player, *_ = world
    nox = await player("Nox")
    assert (await nox.post("/api/rooms", game="among-legends", test=True))[0] == 400
    assert not (await (await nox.client.get("/api/me")).json())["admin"] and not site.rooms


async def test_a_test_game_is_invisible_to_everyone_else(world):
    site, player, *_ = world
    _, code, _ = await admin_room(world)
    nox = await player("Nox")
    assert (await last(await nox.ws()))["rooms"] == []
    assert (await last(await nox.ws(code)))["type"] == "gone"
    assert (await nox.post(f"/api/rooms/{code}/act", action="skip", tool=True, data={"minutes": "5"}))[0] == 400


async def test_admin_gets_no_power_in_a_real_game(world):
    site, player, *_ = world
    boss, _, _ = await admin_room(world)
    others = [await player(name) for name in ("Nox", "Lila", "Sam", "Kiwi", "Max")]
    _, created = await others[0].post("/api/rooms", game="among-legends")
    path = f"/api/rooms/{created['code']}/act"
    for p in others[1:]:
        await p.post(path, action="join")
    await others[0].post(path, action="draw")
    victim = str(site.rooms[created["code"]].game.game.players[1].user_id)
    ws = await boss.client.ws_connect(f"/ws?room={created['code']}&as={victim}", headers=boss.headers)
    state = await last(ws)
    assert state["cards"] == [] and state["messages"] == [] and "test" not in state
    for tool in (True, False):
        assert (await boss.post(path, action="start", tool=tool, **{"as": victim}))[0] == 400
    assert (await boss.post(path, action="role", tool=True, data={"role": "droide"}, **{"as": victim}))[0] == 400


async def test_admin_plays_every_feature_alone_without_touching_scores(world):
    site, _, clock, storage = world
    boss, code, act = await admin_room(world)
    room = site.rooms[code].game
    game = room.game
    me = game.host_id

    def inbox(uid): return room.inbox(uid, clock[0])
    await act("draw")
    await act("role", tool=True, role="droide")
    await act("role", tool=True, who=-1, role="voleur")
    await act("role", tool=True, who=-2, role="double_face")
    await act("puppet", tool=True, puppeteer="-3", puppet=str(me))
    await act("start")
    await act("droid", tool=True)
    assert inbox(me)[0]["title"] == "🤖 Nouvel ordre"
    before = len(inbox(-2))
    await act("switch", tool=True)
    assert len(inbox(-2)) == before + 1
    await act("order", who=-3, text="Dis banane")
    assert inbox(me)[0]["text"] == "Dis banane"
    await act("steal", who=-1, target=str(me))
    await act("accuse", suspect="-1")
    await act("curse", curse=game.pending_curses(me)[0])
    assert "Maudit" in inbox(-1)[0]["text"]
    await act("skip", tool=True, minutes="15")
    await act("sound", tool=True, delay="30")
    clock[0] += 31
    await site.tick()
    assert any(m["title"] == "🔊 Message d'essai" for m in inbox(me))
    await act("finish")
    await act("result", won="loss")
    await act("start_vote")
    await act("robots", tool=True)
    assert game.missing_voters() == [me] == game.missing_declarations()
    ws = await boss.client.ws_connect(f"/ws?room={code}&as=-1", headers=boss.headers)
    state = await last(ws)
    assert state["test"]["viewing"] == -1 and "Maudit" in state["cards"][0]["title"]
    await act("results")
    assert len(room.view(me, clock[0])["scores"]) == 5
    assert await storage.history() == [] and await storage.leaderboard() == []

    again = Site(storage, lambda: clock[0])
    await again.start()
    assert again.rooms[code].game.test


async def test_every_role_can_be_tested(world):
    site, _, clock, _ = world
    _, code, act = await admin_room(world)
    await act("draw")
    await act("start")
    game = site.rooms[code].game.game
    for role_id, role in game.config.roles.items():
        if role.enabled:
            await act("role", tool=True, role=role_id)
            assert game.player(game.host_id).role_id == role_id
            assert len({p.role_id for p in game.players}) == 5
            for p in game.players:
                assert (p.target_id is not None) == (p.role_id == "romeo") and p.target_id != p.user_id


async def test_only_the_admin_can_rescue_a_player(world):
    site, player, *_ = world
    chef, nox = await player("Chef"), await player("Nox")
    await site.accounts.make_admin("Chef")
    assert "players" not in await (await nox.client.get("/api/me")).json()
    assert (await (await chef.client.get("/api/me")).json())["players"] == ["Nox"]
    assert (await nox.post("/api/resets", name="Nox"))[0] == 400
    assert (await (await player()).post("/api/resets", name="Nox"))[0] == 401
    token = (await chef.post("/api/resets", name="Nox"))[1]["token"]
    live = await nox.ws()
    await last(live)
    phone = await player()
    assert (await phone.post("/api/reset", token=token, password="nouveau-mot"))[0] == 200
    assert (await (await phone.client.get("/api/me")).json())["name"] == "Nox"
    assert (await live.receive(timeout=2)).type.name in ("CLOSE", "CLOSED")
    assert (await nox.client.get("/api/me")).status == 401
    assert (await phone.post("/api/reset", token=token, password="encore-un-mot"))[0] == 400


async def test_impostor_round_with_three_accounts_counts_in_its_own_scores(world):
    site, player, clock, storage = world
    players = [await player(name) for name in ("Nox", "Lila", "Sam")]
    nox = players[0]
    code = (await nox.post("/api/rooms", game="imposteur"))[1]["code"]
    url = f"/api/rooms/{code}/act"
    for other in players[1:]:
        assert (await other.post(url, action="join", data={}))[0] == 200
    assert (await nox.post(url, action="start", data={"themes": [], "turns": "1", "saddoggo": "no"}))[0] == 400
    assert (await nox.post(url, action="start", data={"themes": ["Smash Bros", "Manga"], "turns": "1", "saddoggo": "no"}))[0] == 200
    game = site.rooms[code].game
    by_name = dict(zip(("Nox", "Lila", "Sam"), players))
    while game.phase == "clues":
        assert (await by_name[game._name(game.queue[0][0])].post(url, action="clue", data={"text": f"indice{len(game.clues)}"}))[0] == 200
    impostor = game._holder("imposteur")
    for uid in game.seats:
        target = impostor if uid != impostor else next(other for other in game.seats if other != uid)
        assert (await by_name[game._name(uid)].post(url, action="vote", data={"who": str(target)}))[0] == 200
    assert (await by_name[game._name(impostor)].post(url, action="guess", data={"text": "aucune idée"}))[0] == 200
    assert game.outcome == "meute"
    scores = await (await nox.client.get("/api/scores?game=imposteur")).json()
    assert scores["game"] == "L'Imposteur" and sorted(row["points"] for row in scores["board"]) == [0, 3, 3]
    for other in ("among-legends", "inconnu"):
        page = await (await nox.client.get(f"/api/scores?game={other}")).json()
        assert page["game"] == "Among Legends" and page["board"] == []
    assert [page["game"] for page in (await (await nox.client.get("/api/profile")).json())["pages"]] == [game.game_name for game in GAMES.values()]


async def test_profile_picture_reaches_everyone_and_survives_a_restart(world):
    site, player, clock, storage = world
    nox, lila = await player("Nox"), await player("Lila")
    ws = await lila.ws()
    assert (await last(ws))["avatars"] == {}
    assert (await nox.post("/api/avatar", avatar=7))[0] == 200
    assert (await last(ws))["avatars"] == {"Nox": 7}
    for wrong in (AVATARS, -1, True, "3", None):
        assert (await nox.post("/api/avatar", avatar=wrong))[0] == 400
    seen = await (await lila.client.get("/api/profile?name=nox")).json()
    assert seen["name"] == "Nox" and not seen["mine"] and seen["everyone"] == ["Lila", "Nox"]
    assert (await (await lila.client.get("/api/profile")).json())["mine"]
    assert (await lila.client.get("/api/profile?name=Fantome")).status == 400
    again = Site(storage, lambda: clock[0])
    await again.start()
    assert again.accounts.avatars == {"Nox": 7}


def test_every_picture_exists():
    assert all((STATIC / "art" / f"dog{i}.png").exists() for i in range(AVATARS))


async def test_the_dial_moves_live_for_the_others(world):
    site, player, clock, storage = world
    players = {name: await player(name) for name in ("Nox", "Lila", "Sam")}
    nox = players["Nox"]
    code = (await nox.post("/api/rooms", game="wavelength"))[1]["code"]
    url = f"/api/rooms/{code}/act"
    for name in ("Lila", "Sam"):
        assert (await players[name].post(url, action="join", data={}))[0] == 200
    assert (await nox.post(url, action="start", data={"mode": "together", "packs": ["Classique"]}))[0] == 200
    game = site.rooms[code].game
    psychic = game._name(game.psychic)
    assert (await players[psychic].post(url, action="clue", data={"text": "un sauna"}))[0] == 200
    mover, watcher = [name for name in players if name != psychic]
    sockets = {name: await p.ws(code) for name, p in players.items()}
    for ws in sockets.values():
        await last(ws)
    saved = game.dump()["value"]
    for text in ("pas du json", "[1]", '{"live": "x"}', '{"live": NaN}', "3"):
        await sockets[mover].send_str(text)
    await sockets[psychic].send_json({"live": 1})
    await sockets[mover].send_json({"live": 72.5})
    for name in (psychic, watcher):
        assert await sockets[name].receive_json(timeout=2) == {"type": "live", "round": 1, "value": 72.5, "by": mover}
    assert saved == 50 and game.value == 72.5
    # Trop de gestes dans la même seconde : le surplus est ignoré.
    for value in range(200):
        await sockets[mover].send_json({"live": value / 4})
    async with asyncio.timeout(3):
        while max(client.gestures[1] for client in site.clients) < 200:
            await asyncio.sleep(0.01)
    assert game.value < 15
    clock[0] += 1
    await sockets[mover].send_json({"live": 33})
    seen = None
    while seen != 33:
        seen = (await sockets[watcher].receive_json(timeout=2))["value"]
    assert game.value == 33
