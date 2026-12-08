def test_game_cog_imports_and_registers_commands():
    from game.cog import GameCog, setup

    assert callable(setup)
    assert hasattr(__import__("game.cog", fromlist=["VoteView"]), "VoteView")
    assert hasattr(__import__("game.cog", fromlist=["SideQuestView"]), "SideQuestView")
    class Bot: pass
    cog = GameCog(Bot())
    assert cog.role_view_for("marionnettiste") is None
    names = {command.name for command in GameCog.__cog_app_commands__}
    assert {"partie", "role", "statut", "annuler"} <= names
