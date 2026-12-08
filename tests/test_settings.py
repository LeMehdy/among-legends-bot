import pytest

from core.settings import SettingsError, load_settings


def test_load_settings_ok():
    s = load_settings({"DISCORD_TOKEN": "abc", "GUILD_ID": "123"})
    assert s.token == "abc"
    assert s.guild_id == 123


def test_guild_id_optional():
    assert load_settings({"DISCORD_TOKEN": "abc"}).guild_id is None


def test_missing_token():
    with pytest.raises(SettingsError):
        load_settings({})


def test_invalid_guild_id():
    with pytest.raises(SettingsError):
        load_settings({"DISCORD_TOKEN": "abc", "GUILD_ID": "pas-un-nombre"})


async def test_extensions_import():
    import importlib

    from core.bot import EXTENSIONS

    for ext in EXTENSIONS:
        assert hasattr(importlib.import_module(ext), "setup")
