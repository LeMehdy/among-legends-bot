"""Serveur du site : comptes, salons et envoi en direct. Ne connaît les règles d'aucun jeu."""
from __future__ import annotations

import asyncio
import json
import logging
import secrets
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from aiohttp import WSCloseCode, WSMsgType, web

from game.storage import Storage
from web.accounts import INVITE_ALPHABET, SESSION_SECONDS, Account, AccountError, Accounts
from web.games.catalog import GAMES
from web.rooms import ActionError, RoomGame

LOGGER = logging.getLogger(__name__)
STATIC = Path(__file__).parent / "static"
COOKIE = "site_session"
LIVE_PER_SECOND = 60  # gestes en direct acceptés par page
IDLE_SECONDS = 24 * 3600  # un salon oublié disparaît
EMPTY_SECONDS = 180  # un salon où plus personne n'a la page ouverte disparaît
REFRESH_SECONDS = 6 * 3600
MAX_ROOMS_PER_HOST = 3
HEADERS = {
    "Content-Security-Policy": "default-src 'self'; img-src 'self' https://ddragon.leagueoflegends.com; frame-ancestors 'none'; base-uri 'none'; form-action 'self'",
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
    "Cache-Control": "no-cache",
}


@dataclass
class Room:
    code: str
    creator_id: int
    game: RoomGame
    touched_at: float
    empty_since: float | None = None  # pas gardé en base : le compte repart à zéro après un redémarrage
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)


@dataclass(eq=False)
class Client:
    ws: web.WebSocketResponse
    account: Account
    token: str
    room: str | None  # None : page d'accueil
    viewer: int = 0  # joueur affiché : soi-même, ou un joueur simulé dans sa partie de test
    gestures: tuple[int, int] = (0, 0)  # seconde en cours, gestes reçus pendant cette seconde
    outbox: dict | None = None  # dernier geste d'un autre joueur, pas encore envoyé
    sender: asyncio.Task | None = None


class Site:
    def __init__(self, storage: Storage, clock=time.time):
        self.storage, self.accounts, self.clock = storage, Accounts(storage), clock
        self.rooms: dict[str, Room] = {}
        self.clients: set[Client] = set()
        self._ticker: asyncio.Task | None = None
        self._refresher: asyncio.Task | None = None

    # ── Démarrage et arrêt ───────────────────────────────────────────────
    async def start(self) -> None:
        await self.accounts.setup()
        async with self.storage._lock:
            await self.storage._db.execute("CREATE TABLE IF NOT EXISTS rooms(code TEXT PRIMARY KEY, creator_id INTEGER NOT NULL, game_id TEXT NOT NULL, touched_at REAL NOT NULL, data TEXT NOT NULL)")
            await self.storage._db.commit()
        for game in GAMES.values():
            await game.setup(self.storage)
        for row in await (await self.storage._db.execute("SELECT * FROM rooms")).fetchall():
            try:
                game = GAMES[row["game_id"]].load(json.loads(row["data"]), self.storage)
            except Exception:
                LOGGER.exception("Salon %s illisible, ignoré", row["code"])
                continue
            self.rooms[row["code"]] = Room(row["code"], row["creator_id"], game, row["touched_at"])

    def start_ticker(self) -> None:
        self._ticker = asyncio.create_task(self._tick_forever())
        self._refresher = asyncio.create_task(self._refresh_forever())

    async def stop(self) -> None:
        tasks = [task for task in (self._ticker, self._refresher) if task]
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        for client in list(self.clients):
            await client.ws.close(code=WSCloseCode.GOING_AWAY, message=b"Server shutdown")

    async def _tick_forever(self) -> None:
        while True:
            await asyncio.sleep(1)
            try:
                await self.tick()
            except Exception:
                LOGGER.exception("Tick failed")

    async def _refresh_forever(self) -> None:
        while True:
            for game in GAMES.values():
                try:
                    await game.refresh()
                except Exception as error:
                    # Riot injoignable : le jeu garde ses données actuelles.
                    LOGGER.warning("%s : données pas mises à jour (%s)", game.game_name, error or type(error).__name__)
            await asyncio.sleep(REFRESH_SECONDS)

    async def tick(self) -> None:
        now = self.clock()
        for room in list(self.rooms.values()):
            try:
                async with room.lock:
                    room.empty_since = None if any(c.room == room.code for c in self.clients) else room.empty_since or now
                    if room.game.cancelled or now - room.touched_at > IDLE_SECONDS or (room.empty_since and now - room.empty_since >= EMPTY_SECONDS):
                        await self._remove(room)
                    elif room.game.tick(now):
                        await self._changed(room, now)
            except Exception:
                LOGGER.exception("Salon %s : minuteur en échec", room.code)

    # ── Salons ───────────────────────────────────────────────────────────
    async def create_room(self, account: Account, game_id: str, test: bool = False) -> Room:
        if game_id not in GAMES:
            raise ActionError("Ce jeu n'existe pas.")
        if test and not account.admin:
            raise ActionError("Les parties de test sont réservées à l'admin.")
        if sum(r.creator_id == account.id and not r.game.finished for r in self.rooms.values()) >= MAX_ROOMS_PER_HOST:
            raise ActionError("Tu as déjà plusieurs salons ouverts. Termine ou annule-en un d'abord.")
        code = next(c for c in iter(lambda: "".join(secrets.choice(INVITE_ALPHABET) for _ in range(5)), None) if c not in self.rooms)
        now = self.clock()
        room = self.rooms[code] = Room(code, account.id, GAMES[game_id].create(account.id, account.name, self.storage), now)
        if test:
            room.game.test = True
            room.game.add_simulated_players()
        async with room.lock:
            await self._changed(room, now)
        return room

    def open_room(self, code: str | None, account: Account) -> Room | None:
        """Le salon demandé. Une partie de test n'existe que pour l'admin qui l'a créée."""
        room = self.rooms.get(code or "")
        if room is None or (room.game.test and not (account.admin and room.creator_id == account.id)):
            return None
        return room

    def viewer(self, room: Room, account: Account, wanted: Any) -> int:
        """Joueur incarné : toujours soi-même, sauf dans une partie de test."""
        if room.game.test and isinstance(wanted, str) and wanted in {str(p["id"]) for p in room.game.view(account.id, self.clock())["players"]}:
            return int(wanted)
        return account.id

    async def act(self, room: Room, account: Account, action_id: str, data: dict[str, Any], wanted: Any = None, tool: bool = False) -> None:
        async with room.lock:
            now = self.clock()
            user_id = self.viewer(room, account, wanted)
            if tool and room.game.test:
                await room.game.act_test(user_id, action_id, data, now)
            else:
                await room.game.act(user_id, account.name, action_id, data, now)
            await self._changed(room, now)

    async def _changed(self, room: Room, now: float) -> None:
        room.touched_at = now
        # Les joueurs d'abord : un disque en panne ne doit pas retenir un ordre.
        await self.publish(room)
        try:
            async with self.storage._lock:
                await self.storage._db.execute("INSERT OR REPLACE INTO rooms VALUES(?,?,?,?,?)", (room.code, room.creator_id, room.game.game_id, now, json.dumps(room.game.dump())))
                await self.storage._db.commit()
        except Exception:
            LOGGER.exception("Salon %s : sauvegarde en échec", room.code)

    async def _remove(self, room: Room) -> None:
        self.rooms.pop(room.code, None)
        async with self.storage._lock:
            await self.storage._db.execute("DELETE FROM rooms WHERE code=?", (room.code,))
            await self.storage._db.commit()
        await self.publish(room)

    # ── Envoi en direct ──────────────────────────────────────────────────
    def snapshot(self, client: Client) -> dict[str, Any]:
        """Ce que doit afficher la page de ce joueur, et de lui seul."""
        now = self.clock()
        if client.room is None:
            # Les salons à rejoindre d'abord, les parties finies en dernier.
            shown = sorted((r for r in self.rooms.values() if not r.game.cancelled and self.open_room(r.code, client.account)), key=lambda r: (r.game.finished, not r.game.summary()["open"], -r.touched_at))
            rooms = [{"code": r.code, "game": r.game.game_name, "test": r.game.test, **r.game.summary()} for r in shown]
            return {"type": "home", "avatars": self.accounts.avatars, "rooms": rooms, "games": game_list()}
        room = self.open_room(client.room, client.account)
        if room is None:
            return {"type": "gone"}
        online = {c.account.id for c in self.clients if c.room == room.code}
        view = room.game.view(client.viewer, now)
        for player in view["players"]:
            player["online"] = player["id"] in online or player["id"] < 0
        if room.game.test:
            view["test"] = {"viewing": client.viewer, "actions": room.game.test_actions(client.viewer, now)}
        return {"type": "room", "avatars": self.accounts.avatars, "code": room.code, "game": room.game.game_name, "game_id": room.game.game_id, "messages": room.game.inbox(client.viewer, now), **view}

    async def publish(self, room: Room) -> None:
        await asyncio.gather(*(self._send(c) for c in list(self.clients) if c.room in (None, room.code)))

    async def _send(self, client: Client) -> None:
        try:
            # Une connexion bloquée ne doit pas retarder les autres joueurs.
            await asyncio.wait_for(client.ws.send_json(self.snapshot(client)), 5)
        except (ConnectionError, RuntimeError, asyncio.TimeoutError):
            pass  # si la connexion est morte, le heartbeat la ferme et la page se reconnecte
        except Exception:
            LOGGER.exception("Envoi impossible à un joueur")

    # ── Pages et API ─────────────────────────────────────────────────────
    async def account(self, request: web.Request) -> Account:
        account = await self.accounts.by_token(request.cookies.get(COOKIE, ""))
        if account is None:
            raise web.HTTPUnauthorized(text=json.dumps({"error": "Connecte-toi d'abord."}), content_type="application/json")
        return account

    async def _enter(self, request: web.Request, account: Account) -> web.Response:
        response = web.json_response({"name": account.name})
        secure = request.secure or request.headers.get("X-Forwarded-Proto") == "https"
        response.set_cookie(COOKIE, await self.accounts.open_session(account), max_age=SESSION_SECONDS, httponly=True, samesite="Strict", secure=secure)
        return response

    async def signup(self, request):
        data = await body(request, "name", "password", "invite")
        return await self._enter(request, await self.accounts.signup(data["name"], data["password"], data["invite"]))

    async def login(self, request):
        data = await body(request, "name", "password")
        return await self._enter(request, await self.accounts.login(data["name"], data["password"]))

    async def logout(self, request):
        token = request.cookies.get(COOKIE, "")
        await self.accounts.close_session(token)
        for client in [c for c in self.clients if c.token == token]:
            await client.ws.close(code=WSCloseCode.POLICY_VIOLATION)
        response = web.json_response({})
        response.del_cookie(COOKIE)
        return response

    async def me(self, request):
        account = await self.account(request)
        data = {"name": account.name, "admin": account.admin, "invite": await self.accounts.invite_code(), "avatars": self.accounts.avatars, "games": game_list()}
        if account.admin:
            data["players"] = await self.accounts.players()
        return web.json_response(data)

    async def create_reset(self, request):
        if not (await self.account(request)).admin:
            raise ActionError("Seul l'admin peut créer un lien de secours.")
        data = await body(request, "name")
        return web.json_response({"token": await self.accounts.create_reset(data["name"])})

    async def use_reset(self, request):
        data = await body(request, "token", "password")
        account = await self.accounts.use_reset(data["token"], data["password"])
        for client in [c for c in self.clients if c.account.id == account.id]:
            await client.ws.close(code=WSCloseCode.POLICY_VIOLATION)
        return await self._enter(request, account)

    async def post_room(self, request):
        account = await self.account(request)
        data = await body(request, "game")
        room = await self.create_room(account, data["game"], data.get("test") is True)
        return web.json_response({"code": room.code})

    async def post_action(self, request):
        account = await self.account(request)
        room = self.open_room(request.match_info["code"], account)
        if room is None:
            raise ActionError("Ce salon n'existe plus.")
        data = await body(request, "action")
        await self.act(room, account, data["action"], data.get("data") if isinstance(data.get("data"), dict) else {}, data.get("as"), data.get("tool") is True)
        return web.json_response({})

    async def scores(self, request):
        """Classement et dernières parties d'un jeu."""
        account = await self.account(request)
        return web.json_response(await GAMES.get(request.query.get("game"), GAMES["among-legends"]).score_page(self.storage, account.id))

    async def profile(self, request):
        """Profil d'un joueur, visible par tous les comptes."""
        account = await self.account(request)
        shown = await self.accounts.find(request.query.get("name") or account.name)
        pages = [await game.player_page(self.storage, shown.id) for game in GAMES.values()]
        return web.json_response({"name": shown.name, "mine": shown.id == account.id, "everyone": await self.accounts.everyone(), "pages": pages})

    async def set_avatar(self, request):
        account = await self.account(request)
        await self.accounts.set_avatar(account, (await body(request)).get("avatar"))
        await asyncio.gather(*(self._send(client) for client in list(self.clients)))
        return web.json_response({})

    async def websocket(self, request):
        if not same_origin(request):
            raise web.HTTPForbidden()
        account = await self.account(request)
        ws = web.WebSocketResponse(heartbeat=20, max_msg_size=1024)
        await ws.prepare(request)
        client = Client(ws, account, request.cookies[COOKIE], request.query.get("room") or None, account.id)
        if room := self.open_room(client.room, account):
            client.viewer = self.viewer(room, account, request.query.get("as"))
        self.clients.add(client)
        try:
            await self._announce(client)
            async for message in ws:  # la page n'envoie que des gestes en direct, tout le reste passe par l'API
                if message.type is WSMsgType.TEXT:
                    self._gesture(client, message.data)
        finally:
            self.clients.discard(client)
            if room := self.rooms.get(client.room or ""):
                await self.publish(room)
        return ws

    def _gesture(self, client: Client, text: str) -> None:
        """Montre tout de suite aux autres le geste d'un joueur, sans rien écrire en base."""
        now = self.clock()
        second, count = client.gestures
        client.gestures = (int(now), count + 1 if int(now) == second else 1)
        room = self.open_room(client.room, client.account)
        if room is None or client.gestures[1] > LIVE_PER_SECOND:
            return
        try:
            data = json.loads(text)
        except ValueError:
            return
        shown = room.game.live(client.viewer, data.get("live"), now) if isinstance(data, dict) else None
        if shown is None:
            return
        for other in self.clients:
            if other.room == room.code and other is not client:
                other.outbox = {"type": "live", **shown}
                if other.sender is None or other.sender.done():
                    other.sender = asyncio.create_task(self._flush(other))

    async def _flush(self, client: Client) -> None:
        """Une page lente saute des étapes au lieu de prendre du retard."""
        while client.outbox is not None:
            shown, client.outbox = client.outbox, None
            try:
                await asyncio.wait_for(client.ws.send_json(shown), 5)
            except (ConnectionError, RuntimeError, asyncio.TimeoutError):
                return

    async def _announce(self, client: Client) -> None:
        room = self.rooms.get(client.room or "")
        await (self.publish(room) if room else self._send(client))

    def app(self) -> web.Application:
        app = web.Application(middlewares=[guard], client_max_size=16 * 1024)
        app.add_routes([
            web.get("/", _page), web.get("/ws", self.websocket), web.get("/api/me", self.me), web.get("/api/scores", self.scores),
            web.get("/api/profile", self.profile), web.post("/api/avatar", self.set_avatar),
            web.post("/api/signup", self.signup), web.post("/api/login", self.login), web.post("/api/logout", self.logout),
            web.post("/api/resets", self.create_reset), web.post("/api/reset", self.use_reset),
            web.post("/api/rooms", self.post_room), web.post("/api/rooms/{code}/act", self.post_action), web.static("/static", STATIC)])

        async def shutdown(_):
            await self.stop()
        app.on_shutdown.append(shutdown)
        return app


def game_list() -> list[dict[str, str]]:
    return [{"id": game.game_id, "name": game.game_name} for game in GAMES.values()]


async def _page(_) -> web.FileResponse:
    return web.FileResponse(STATIC / "index.html")


async def body(request: web.Request, *required: str) -> dict[str, Any]:
    try:
        data = await request.json()
    except ValueError:
        data = None
    if not isinstance(data, dict) or any(not isinstance(data.get(key), str) for key in required):
        raise ActionError("Demande incomplète.")
    return data


def same_origin(request: web.Request) -> bool:
    return urlsplit(request.headers.get("Origin", "")).netloc.lower() == request.host.lower()


@web.middleware
async def guard(request: web.Request, handler):
    """Refuse les requêtes venues d'un autre site et transforme les refus en messages lisibles."""
    try:
        if request.method == "POST" and (not same_origin(request) or request.content_type != "application/json"):
            raise web.HTTPForbidden()
        response = await handler(request)
    except (ActionError, AccountError) as error:
        response = web.json_response({"error": str(error)}, status=400)
    except web.HTTPException as error:
        error.headers.update(HEADERS)
        raise
    if not response.prepared:
        response.headers.update(HEADERS)
    return response
