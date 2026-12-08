def test_game_cog_imports_and_registers_commands():
    from game.cog import GameCog, setup

    assert callable(setup)
    names = {command.name for command in GameCog.__cog_app_commands__}
    assert {"partie", "role", "statut", "annuler"} <= names
