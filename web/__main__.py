"""Point d'entrée du site : python -m web"""
from __future__ import annotations

import argparse
import asyncio
import getpass
import logging
import os
import socket
from pathlib import Path

from aiohttp import web
from dotenv import dotenv_values, find_dotenv, load_dotenv

from game.storage import Storage
from riot.client import RiotClient
from web.accounts import AccountError, Accounts
from web.awake import keep_awake
from web.backup import save_every_day
from web.riot_link import RiotLink
from web.server import Site

LOGGER = logging.getLogger("web")
ALREADY_OPEN = 3  # code de sortie lu par DOGaming.cmd : inutile de réessayer


def riot_client() -> RiotClient | None:
    """Relit la clé à chaque appel : elle peut changer dans le .env sans relancer le site. Ne jamais l'écrire dans un message."""
    values = {**os.environ, **{name: value for name, value in dotenv_values(find_dotenv()).items() if value}}
    key = values.get("RIOT_API_KEY", "").strip()
    return RiotClient(key, values.get("RIOT_REGION", "").strip().lower() or "europe") if key else None


async def run(host: str, port: int, db_path: str) -> None:
    async with await Storage.open(db_path) as storage:
        riot = RiotLink(storage, riot_client(), renew=riot_client)
        site = Site(storage, keep_awake=keep_awake, riot=riot)
        await site.start()
        runner = web.AppRunner(site.app(), access_log=None)
        await runner.setup()
        try:
            try:
                await web.TCPSite(runner, host, port).start()
            except OSError as error:
                LOGGER.error("Le port %s est déjà pris : le site tourne sûrement dans une autre fenêtre. (%s)", port, error.strerror)
                raise SystemExit(ALREADY_OPEN)
            site.start_ticker()
            LOGGER.info("Site ouvert sur http://localhost:%s", port)
            LOGGER.info("Missions LoL : %s", {"ok": "vérifiées avec Riot", "none": "sur déclaration, RIOT_API_KEY est absente", "refused": "sur déclaration, Riot refuse la clé", "down": "Riot ne répond pas pour l'instant"}[await riot.check()])
            LOGGER.info("Code d'invitation pour s'inscrire : %s", await site.accounts.invite_code())
            await save_every_day(db_path, [Path(db_path).parent / "sauvegardes", *([Path(extra)] if (extra := os.environ.get("SITE_BACKUP_DIR", "").strip()) else [])])
        finally:
            await runner.cleanup()


async def make_admin(name: str, db_path: str) -> None:
    async with await Storage.open(db_path) as storage:
        accounts = Accounts(storage)
        await accounts.setup()
        print(f"{await accounts.make_admin(name)} est maintenant admin. Recharge la page du site.")


async def change_password(name: str, db_path: str) -> None:
    async with await Storage.open(db_path) as storage:
        accounts = Accounts(storage)
        await accounts.setup()
        password = getpass.getpass("Nouveau mot de passe (rien ne s'affiche pendant la frappe) : ")
        if password != getpass.getpass("Encore une fois : "):
            raise AccountError("Les deux mots de passe sont différents. Rien n'a changé.")
        print(f"Mot de passe de {await accounts.set_password(name, password)} changé. Tu peux te connecter sur le site.")


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m web", description="Lance le site de jeux.")
    parser.add_argument("--admin", metavar="PSEUDO", help="donne les droits d'admin à un compte existant, puis s'arrête")
    parser.add_argument("--mot-de-passe", metavar="PSEUDO", help="change le mot de passe d'un compte, puis s'arrête")
    options = parser.parse_args()
    load_dotenv()
    db_path = os.environ.get("SITE_DB_PATH", "").strip() or "data/site.db"
    if options.admin or options.mot_de_passe:
        try:
            return asyncio.run(make_admin(options.admin, db_path) if options.admin else change_password(options.mot_de_passe, db_path))
        except AccountError as error:
            raise SystemExit(str(error))
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s : %(message)s")
    port = os.environ.get("SITE_PORT", "").strip() or "8080"
    if not port.isdigit():
        raise SystemExit("SITE_PORT doit être un nombre")
    try:
        socket.create_connection(("127.0.0.1", int(port)), 0.5).close()
        LOGGER.error("Le site tourne déjà sur le port %s, dans une autre fenêtre.", port)  # vérifié avant de toucher à la base
        raise SystemExit(ALREADY_OPEN)
    except OSError:
        pass  # personne ne répond : le port est libre
    try:
        # 127.0.0.1 : le site n'est visible que de ce PC, tant qu'on n'ouvre pas un tunnel.
        asyncio.run(run(os.environ.get("SITE_HOST", "").strip() or "127.0.0.1", int(port), db_path))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
