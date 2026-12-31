"""Copie de sécurité de la base du site : une par jour, les plus vieilles sont effacées."""
from __future__ import annotations

import asyncio
import datetime as dt
import logging
import shutil
import sqlite3
from contextlib import closing
from pathlib import Path

LOGGER = logging.getLogger(__name__)
KEPT = 14  # copies gardées par dossier
CHECK_SECONDS = 3600


def save(db_path: str, folder: Path, day: str) -> bool:
    """Copie la base dans `folder`, sauf si la copie du jour existe déjà. Marche pendant que le site tourne."""
    target = folder / f"site-{day}.db"
    if target.exists():
        return False
    folder.mkdir(parents=True, exist_ok=True)
    draft = folder / f"site-{day}.tmp"
    draft.unlink(missing_ok=True)
    with closing(sqlite3.connect(db_path)) as source:
        source.execute("VACUUM INTO ?", (str(draft),))
    with closing(sqlite3.connect(draft)) as copy:
        if copy.execute("PRAGMA quick_check").fetchone()[0] != "ok":
            raise sqlite3.DatabaseError("copie abîmée")
    draft.replace(target)
    # Les thèmes privés ne sont ni dans la base ni sur GitHub.
    for private in Path(db_path).parent.glob("*-prive.yaml"):
        shutil.copy2(private, folder / private.name)
    for old in sorted(folder.glob("site-????-??-??.db"))[:-KEPT]:
        old.unlink()
    return True


async def save_every_day(db_path: str, folders: list[Path]) -> None:
    while True:
        for folder in folders:
            try:
                if await asyncio.to_thread(save, db_path, folder, dt.date.today().isoformat()):
                    LOGGER.info("Sauvegarde du jour : %s", folder)
            except (OSError, sqlite3.Error) as error:
                LOGGER.warning("Sauvegarde impossible dans %s : %s", folder, error)
        await asyncio.sleep(CHECK_SECONDS)
