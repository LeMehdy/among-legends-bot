"""Point d'entrée : python main.py"""

from __future__ import annotations

import logging

from dotenv import load_dotenv

from core.bot import AmongLegendsBot
from core.settings import load_settings


def main() -> None:
    load_dotenv()
    settings = load_settings()
    bot = AmongLegendsBot(settings)
    # root_logger=True : affiche aussi nos logs (core.*, game.*), pas seulement ceux de discord.py
    bot.run(settings.token, log_level=logging.INFO, root_logger=True)


if __name__ == "__main__":
    main()
