"""Point d'entrée du site : python -m web"""
from __future__ import annotations

import argparse
import asyncio
import getpass
import logging
import os

from aiohttp import web
from dotenv import load_dotenv

from game.storage import Storage
from web.accounts import AccountError, Accounts
from web.server import Site

LOGGER = logging.getLogger("web")


async def run(host: str, port: int, db_path: str) -> None:
    async with await Storage.open(db_path) as storage:
        site = Site(storage)
        await site.start()
        runner = web.AppRunner(site.app(), access_log=None)
        await runner.setup()
        try:
            await web.TCPSite(runner, host, port).start()
            site.start_ticker()
            LOGGER.info("Site ouvert sur http://localhost:%s", port)
            LOGGER.info("Code d'invitation pour s'inscrire : %s", await site.accounts.invite_code())
            await asyncio.Event().wait()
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
        # 127.0.0.1 : le site n'est visible que de ce PC, tant qu'on n'ouvre pas un tunnel.
        asyncio.run(run(os.environ.get("SITE_HOST", "").strip() or "127.0.0.1", int(port), db_path))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
