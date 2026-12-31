"""Point d'entrée du site : python -m web"""
from __future__ import annotations

import asyncio
import logging
import os

from aiohttp import web
from dotenv import load_dotenv

from game.storage import Storage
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


def main() -> None:
    load_dotenv()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s : %(message)s")
    port = os.environ.get("SITE_PORT", "").strip() or "8080"
    if not port.isdigit():
        raise SystemExit("SITE_PORT doit être un nombre")
    try:
        # 127.0.0.1 : le site n'est visible que de ce PC, tant qu'on n'ouvre pas un tunnel.
        asyncio.run(run(os.environ.get("SITE_HOST", "").strip() or "127.0.0.1", int(port), os.environ.get("SITE_DB_PATH", "").strip() or "data/site.db"))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
