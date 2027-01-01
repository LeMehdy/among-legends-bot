"""Comptes, sessions et code d'invitation du site, communs à tous les jeux."""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import secrets
import time
import unicodedata
from dataclasses import dataclass

from game.storage import Storage

SESSION_SECONDS = 60 * 24 * 3600
RESET_SECONDS = 24 * 3600
MAX_FAILURES, FAILURE_WINDOW = 10, 300
AVATARS = (*range(12), *range(14, 26))  # images static/art/dog<numéro>.png ; 12 est le SadDoggo et 13 le démon des cartes
INVITE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


class AccountError(Exception):
    """Inscription ou connexion refusée ; le message est montré tel quel."""


@dataclass(frozen=True)
class Account:
    id: int
    name: str
    admin: bool = False


def _hash_password(password: str, salt: bytes) -> bytes:
    return hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1)


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def clean_name(raw: str) -> str:
    name = " ".join("".join(c for c in unicodedata.normalize("NFKC", raw) if c.isprintable()).split())
    if not 2 <= len(name) <= 20:
        raise AccountError("Le pseudo doit faire entre 2 et 20 caractères.")
    return name


async def _new_password(password: str) -> tuple[bytes, bytes]:
    if not 8 <= len(password) <= 200:
        raise AccountError("Le mot de passe doit faire au moins 8 caractères.")
    salt = secrets.token_bytes(16)
    return salt, await asyncio.to_thread(_hash_password, password, salt)


def _new_code() -> str:
    return "".join(secrets.choice(INVITE_ALPHABET) for _ in range(8))


class Accounts:
    def __init__(self, storage: Storage):
        # Connexion partagée avec les scores : chaque écriture prend le même verrou.
        self._db, self._lock = storage._db, storage._lock
        self._failures: dict[str, list[float]] = {}
        self.invite = ""  # code d'invitation, envoyé avec chaque état
        self.avatars: dict[str, int] = {}  # pseudo -> photo choisie ; gardé en mémoire car envoyé avec chaque état

    async def setup(self) -> None:
        async with self._lock:
            await self._db.execute("CREATE TABLE IF NOT EXISTS accounts(id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, lookup TEXT NOT NULL UNIQUE, salt BLOB NOT NULL, password BLOB NOT NULL)")
            await self._db.execute("CREATE TABLE IF NOT EXISTS sessions(token_hash TEXT PRIMARY KEY, account_id INTEGER NOT NULL, expires_at REAL NOT NULL)")
            await self._db.execute("CREATE TABLE IF NOT EXISTS site_settings(key TEXT PRIMARY KEY, value TEXT NOT NULL)")
            await self._db.execute("CREATE TABLE IF NOT EXISTS admins(account_id INTEGER PRIMARY KEY)")
            await self._db.execute("CREATE TABLE IF NOT EXISTS resets(token_hash TEXT PRIMARY KEY, account_id INTEGER NOT NULL UNIQUE, expires_at REAL NOT NULL)")
            await self._db.execute("CREATE TABLE IF NOT EXISTS avatars(account_id INTEGER PRIMARY KEY, avatar INTEGER NOT NULL)")
            await self._db.execute("INSERT OR IGNORE INTO site_settings VALUES('invite_code',?)", (_new_code(),))
            await self._db.execute("DELETE FROM sessions WHERE expires_at<?", (time.time(),))
            await self._db.commit()
        self.invite = (await (await self._db.execute("SELECT value FROM site_settings WHERE key='invite_code'")).fetchone())[0]
        self.avatars = {row["name"]: row["avatar"] for row in await (await self._db.execute("SELECT name,avatar FROM avatars JOIN accounts ON id=account_id")).fetchall()}

    async def invite_code(self) -> str:
        return self.invite

    async def renew_invite(self) -> None:
        """Nouveau code : l'ancien et les liens déjà envoyés ne marchent plus. Les comptes existants ne changent pas."""
        code = _new_code()
        async with self._lock:
            await self._db.execute("UPDATE site_settings SET value=? WHERE key='invite_code'", (code,))
            await self._db.commit()
        self.invite = code

    async def make_admin(self, name: str) -> str:
        """Donne les droits d'admin. Appelé seulement depuis ce PC (python -m web --admin), jamais par le site."""
        row = await self._find(name)
        async with self._lock:
            await self._db.execute("INSERT OR IGNORE INTO admins VALUES(?)", (row["id"],))
            await self._db.commit()
        return row["name"]

    async def _find(self, name: str):
        row = await (await self._db.execute("SELECT id,name,lookup,id IN (SELECT account_id FROM admins) admin FROM accounts WHERE lookup=?", (clean_name(name).casefold(),))).fetchone()
        if row is None:
            raise AccountError(f"Aucun compte ne s'appelle « {name} ».")
        return row

    # ── Profils ──────────────────────────────────────────────────────────
    async def everyone(self) -> list[str]:
        return [row["name"] for row in await (await self._db.execute("SELECT name FROM accounts ORDER BY lookup")).fetchall()]

    async def ids(self) -> set[int]:
        return {row["id"] for row in await (await self._db.execute("SELECT id FROM accounts")).fetchall()}

    async def delete(self, name: str) -> int:
        """Supprime un compte pour toujours. Ses parties restent dans l'historique des autres, mais il quitte les classements."""
        row = await self._find(name)
        if row["admin"]:
            raise AccountError("Le compte d'un admin ne se supprime pas depuis le site.")
        async with self._lock:
            for table, column in (("sessions", "account_id"), ("resets", "account_id"), ("avatars", "account_id"), ("accounts", "id")):
                await self._db.execute(f"DELETE FROM {table} WHERE {column}=?", (row["id"],))
            await self._db.commit()
        self.avatars.pop(row["name"], None)
        return row["id"]

    async def find(self, name: str) -> Account:
        row = await self._find(name)
        return Account(row["id"], row["name"], bool(row["admin"]))

    async def set_avatar(self, account: Account, avatar) -> None:
        if type(avatar) is not int or avatar not in AVATARS:
            raise AccountError("Cette photo n'existe pas.")
        async with self._lock:
            await self._db.execute("INSERT OR REPLACE INTO avatars VALUES(?,?)", (account.id, avatar))
            await self._db.commit()
        self.avatars[account.name] = avatar

    # ── Mot de passe oublié ──────────────────────────────────────────────
    async def players(self) -> list[str]:
        """Comptes que l'admin peut dépanner depuis le site. Ceux des admins se dépannent seulement depuis ce PC."""
        return [row["name"] for row in await (await self._db.execute("SELECT name FROM accounts WHERE id NOT IN (SELECT account_id FROM admins) ORDER BY lookup")).fetchall()]

    async def create_reset(self, name: str) -> str:
        """Secret du lien de secours. Un nouveau lien annule le précédent."""
        row = await self._find(name)
        if row["admin"]:
            raise AccountError("Le mot de passe d'un admin se change seulement depuis le PC du site.")
        token = secrets.token_urlsafe(32)
        async with self._lock:
            await self._db.execute("INSERT OR REPLACE INTO resets VALUES(?,?,?)", (_token_hash(token), row["id"], time.time() + RESET_SECONDS))
            await self._db.commit()
        return token

    async def use_reset(self, token: str, password: str) -> Account:
        salt, digest = await _new_password(password)
        async with self._lock:
            row = await (await self._db.execute("SELECT a.id,a.name,a.lookup FROM resets r JOIN accounts a ON a.id=r.account_id WHERE r.token_hash=? AND r.expires_at>? AND a.id NOT IN (SELECT account_id FROM admins)", (_token_hash(token), time.time()))).fetchone()
            if row is None:
                raise AccountError("Ce lien a déjà servi ou n'est plus valable. Demande-en un autre à l'admin.")
            await self._change_password(row, salt, digest)
        return Account(row["id"], row["name"])

    async def set_password(self, name: str, password: str) -> str:
        """Appelé seulement depuis ce PC (python -m web --mot-de-passe), jamais par le site."""
        row = await self._find(name)
        salt, digest = await _new_password(password)
        async with self._lock:
            await self._change_password(row, salt, digest)
        return row["name"]

    async def _change_password(self, row, salt: bytes, digest: bytes) -> None:
        """Verrou déjà pris. Déconnecte partout : l'ancien mot de passe a pu être volé."""
        await self._db.execute("UPDATE accounts SET salt=?,password=? WHERE id=?", (salt, digest, row["id"]))
        await self._db.execute("DELETE FROM sessions WHERE account_id=?", (row["id"],))
        await self._db.execute("DELETE FROM resets WHERE account_id=?", (row["id"],))
        await self._db.commit()
        self._failures.pop("login:" + row["lookup"], None)

    # ── Limite d'essais ──────────────────────────────────────────────────
    def _check_attempts(self, key: str) -> None:
        now = time.time()
        # Le ménage évite aussi qu'un robot remplisse la mémoire de pseudos inventés.
        self._failures = {k: kept for k, times in self._failures.items() if (kept := [t for t in times if t > now - FAILURE_WINDOW])}
        if len(self._failures.get(key, ())) >= MAX_FAILURES:
            raise AccountError("Trop d'essais. Réessaie dans cinq minutes.")

    def _fail(self, key: str, message: str) -> AccountError:
        self._failures.setdefault(key, []).append(time.time())
        return AccountError(message)

    # ── Inscription et connexion ─────────────────────────────────────────
    async def signup(self, name: str, password: str, invite: str) -> Account:
        self._check_attempts("signup")
        if not hmac.compare_digest(invite.strip().upper().encode(), (await self.invite_code()).encode()):
            raise self._fail("signup", "Ce code d'invitation n'est pas le bon.")
        name = clean_name(name)
        salt, digest = await _new_password(password)
        async with self._lock:
            cur = await self._db.execute("INSERT OR IGNORE INTO accounts(name,lookup,salt,password) VALUES(?,?,?,?)", (name, name.casefold(), salt, digest))
            await self._db.commit()
        if cur.rowcount != 1:
            raise AccountError("Ce pseudo est déjà pris.")
        return Account(cur.lastrowid, name)

    async def login(self, name: str, password: str) -> Account:
        lookup = " ".join(unicodedata.normalize("NFKC", name).split()).casefold()[:20]
        self._check_attempts("login:" + lookup)
        row = await (await self._db.execute("SELECT * FROM accounts WHERE lookup=?", (lookup,))).fetchone()
        # Même calcul pour un pseudo inconnu, pour ne pas révéler lesquels existent.
        digest = await asyncio.to_thread(_hash_password, password[:200], row["salt"] if row else b"0" * 16)
        if row is None or not hmac.compare_digest(digest, row["password"]):
            raise self._fail("login:" + lookup, "Pseudo ou mot de passe incorrect.")
        self._failures.pop("login:" + lookup, None)
        return Account(row["id"], row["name"])

    # ── Sessions ─────────────────────────────────────────────────────────
    async def open_session(self, account: Account) -> str:
        token = secrets.token_urlsafe(32)
        async with self._lock:
            await self._db.execute("INSERT INTO sessions VALUES(?,?,?)", (_token_hash(token), account.id, time.time() + SESSION_SECONDS))
            await self._db.commit()
        return token

    async def by_token(self, token: str) -> Account | None:
        row = await (await self._db.execute("SELECT a.id,a.name,a.id IN (SELECT account_id FROM admins) admin FROM sessions s JOIN accounts a ON a.id=s.account_id WHERE s.token_hash=? AND s.expires_at>?", (_token_hash(token), time.time()))).fetchone()
        return Account(row["id"], row["name"], bool(row["admin"])) if row else None

    async def close_session(self, token: str) -> None:
        async with self._lock:
            await self._db.execute("DELETE FROM sessions WHERE token_hash=?", (_token_hash(token),))
            await self._db.commit()
