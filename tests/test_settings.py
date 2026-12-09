import pytest

from core.settings import SettingsError, load_settings


def test_load_settings_ok():
    s = load_settings({"DISCORD_TOKEN": "abc", "GUILD_ID": "123"})
    assert s.token == "abc"
    assert s.guild_id == 123


def test_guild_id_optional():
    settings = load_settings({"DISCORD_TOKEN": "abc"})
    assert settings.guild_id is None
    assert settings.db_path == "data/among_legends.db"


def test_db_path_from_environment():
    assert load_settings({"DISCORD_TOKEN": "abc", "DB_PATH": "custom.sqlite"}).db_path == "custom.sqlite"


def test_missing_token():
    with pytest.raises(SettingsError):
        load_settings({})


def test_invalid_guild_id():
    with pytest.raises(SettingsError):
        load_settings({"DISCORD_TOKEN": "abc", "GUILD_ID": "pas-un-nombre"})


def test_spectator_channel_optional_and_validated():
    assert load_settings({"DISCORD_TOKEN": "abc"}).spectator_channel_id is None
    assert load_settings({"DISCORD_TOKEN": "abc", "SPECTATOR_CHANNEL_ID": "456"}).spectator_channel_id == 456
    with pytest.raises(SettingsError):
        load_settings({"DISCORD_TOKEN": "abc", "SPECTATOR_CHANNEL_ID": "salon"})


async def test_extensions_import():
    import importlib

    from core.bot import EXTENSIONS

    for ext in EXTENSIONS:
        assert hasattr(importlib.import_module(ext), "setup")


def test_music_settings_defaults_and_validation():
    settings = load_settings({"DISCORD_TOKEN": "abc"})
    assert settings.ffmpeg_path == "ffmpeg" and settings.music_idle_minutes == 5
    settings = load_settings({"DISCORD_TOKEN": "abc", "FFMPEG_PATH": "C:/ffmpeg.exe", "MUSIC_IDLE_MINUTES": "7"})
    assert settings.ffmpeg_path == "C:/ffmpeg.exe" and settings.music_idle_minutes == 7
    for value in ("0", "-1", "abc"):
        with pytest.raises(SettingsError): load_settings({"DISCORD_TOKEN": "abc", "MUSIC_IDLE_MINUTES": value})
