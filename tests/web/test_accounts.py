import time

import pytest

from game.storage import Storage
from web.accounts import MAX_FAILURES, RESET_SECONDS, AccountError, Accounts


@pytest.fixture
async def accounts():
    async with await Storage.open(":memory:") as storage:
        accounts = Accounts(storage)
        await accounts.setup()
        yield accounts


async def test_signup_login_and_session(accounts):
    created = await accounts.signup("  Le   Mehdi ", "motdepasse", (await accounts.invite_code()).lower())
    assert created.name == "Le Mehdi" and created.id > 0
    assert await accounts.login("le mehdi", "motdepasse") == created
    token = await accounts.open_session(created)
    assert await accounts.by_token(token) == created
    await accounts.close_session(token)
    assert await accounts.by_token(token) is None


async def test_signup_refusals(accounts):
    code = await accounts.invite_code()
    for name, password, invite in (("Nox", "motdepasse", "FAUX"), ("N", "motdepasse", code), ("Nox", "court", code)):
        with pytest.raises(AccountError):
            await accounts.signup(name, password, invite)
    await accounts.signup("Nox", "motdepasse", code)
    with pytest.raises(AccountError, match="déjà pris"):
        await accounts.signup("NOX", "motdepasse", code)


async def test_login_is_limited_after_too_many_failures(accounts):
    await accounts.signup("Nox", "motdepasse", await accounts.invite_code())
    for _ in range(MAX_FAILURES):
        with pytest.raises(AccountError, match="incorrect"):
            await accounts.login("Nox", "mauvais mot")
    with pytest.raises(AccountError, match="Trop d'essais"):
        await accounts.login("Nox", "motdepasse")


async def test_secrets_are_not_stored_in_clear_and_invite_survives(accounts):
    account = await accounts.signup("Nox", "motdepasse", await accounts.invite_code())
    token = await accounts.open_session(account)
    code = await accounts.invite_code()
    await accounts.setup()
    assert await accounts.invite_code() == code
    dump = "\n".join([line async for line in accounts._db.iterdump()])
    assert "motdepasse" not in dump and token not in dump


async def test_reset_link_works_once_and_logs_out_everywhere(accounts):
    nox = await accounts.signup("Nox", "motdepasse", await accounts.invite_code())
    session = await accounts.open_session(nox)
    replaced, token = await accounts.create_reset("nox"), await accounts.create_reset("Nox")
    assert token not in "\n".join([line async for line in accounts._db.iterdump()])
    with pytest.raises(AccountError, match="8 caractères"):
        await accounts.use_reset(token, "court")
    with pytest.raises(AccountError, match="plus valable"):
        await accounts.use_reset(replaced, "nouveau-mot")
    assert await accounts.use_reset(token, "nouveau-mot") == nox
    assert await accounts.by_token(session) is None
    assert await accounts.login("Nox", "nouveau-mot") == nox
    for used, password in ((accounts.login("Nox", "motdepasse"), "incorrect"), (accounts.use_reset(token, "encore-un-mot"), "plus valable")):
        with pytest.raises(AccountError, match=password):
            await used


async def test_reset_link_expires(accounts, monkeypatch):
    await accounts.signup("Nox", "motdepasse", await accounts.invite_code())
    token, now = await accounts.create_reset("Nox"), time.time()
    monkeypatch.setattr("web.accounts.time.time", lambda: now + RESET_SECONDS + 1)
    with pytest.raises(AccountError, match="plus valable"):
        await accounts.use_reset(token, "nouveau-mot")


async def test_admin_password_changes_only_from_this_pc(accounts):
    await accounts.signup("Nox", "motdepasse", await accounts.invite_code())
    token = await accounts.create_reset("Nox")
    await accounts.make_admin("Nox")
    with pytest.raises(AccountError, match="depuis le PC"):
        await accounts.create_reset("Nox")
    with pytest.raises(AccountError, match="plus valable"):
        await accounts.use_reset(token, "nouveau-mot")
    assert await accounts.players() == []
    assert await accounts.set_password("nox", "nouveau-mot") == "Nox"
    assert (await accounts.login("Nox", "nouveau-mot")).name == "Nox"
