def test_game_cog_imports_and_registers_commands():
    from game.cog import AccuseView, CurseView, DetectiveView, GameCog, PanelView, setup, to_embed

    assert callable(setup)
    assert callable(to_embed)
    assert PanelView is not None
    assert AccuseView and CurseView and DetectiveView
    assert hasattr(__import__("game.cog", fromlist=["VoteView"]), "VoteView")
    assert hasattr(__import__("game.cog", fromlist=["SideQuestView"]), "SideQuestView")
    class Bot: pass
    cog = GameCog(Bot())
    assert cog.role_view_for("marionnettiste") is None
    assert isinstance(cog.role_view_for("vole"), DetectiveView)
    names = {command.name for command in GameCog.__cog_app_commands__}
    assert {"partie", "role", "statut", "annuler"} <= names


def test_to_embed_converts_spec_without_asyncio_loop():
    import discord
    from game.cog import to_embed
    from game.texts import EmbedSpec

    spec = EmbedSpec("Titre", "Description", "lobby", [("Champ", "Valeur", False)], "Pied")
    embed = to_embed(spec)

    assert isinstance(embed, discord.Embed)
    assert embed.color.value == 0x3498DB
    assert embed.fields[0].name == "Champ"
    assert embed.fields[0].value == "Valeur"
    assert embed.footer.text == "Pied"


def test_music_cog_imports_and_registers_commands():
    from music.cog import MusicCog, setup, to_embed
    assert callable(setup) and callable(to_embed)
    names = {command.name for command in MusicCog.__cog_app_commands__}
    assert {"play", "pause", "reprendre", "skip", "stop", "file", "enlever", "melanger", "boucle", "volume", "enlecture"} <= names
