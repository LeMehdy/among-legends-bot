"""Commandes Discord du lecteur musical."""
from __future__ import annotations
import asyncio, logging, random, time
from pathlib import Path
import discord
from discord import app_commands
from discord.ext import commands
from game.texts import Texts
from music.queue import MusicQueue, SkipVote, format_duration
from music.source import resolve, resolve_stream, create_audio_source, MusicSourceError, resolve_playlist
from music.texts import message_spec, now_playing_spec, queue_spec
LOGGER=logging.getLogger(__name__)
ROOT=Path(__file__).resolve().parents[1]
COLORS={"in_game":0xE67E22}
def to_embed(spec):
    embed=discord.Embed(title=spec.title,description=spec.description,color=COLORS[spec.color])
    for name,value,inline in spec.fields: embed.add_field(name=name,value=value,inline=inline)
    return embed
class MusicCog(commands.Cog):
    def __init__(self,bot):
        self.bot=bot; self.queue=MusicQueue(); self.votes=SkipVote(); self.volume=.5; self.started=0; self.empty_since=None; self.alone_since=None; self._lock=asyncio.Lock(); self._skip=False
        self.texts=Texts.load(ROOT/"config"/"mj.yaml"); self._idle_task=asyncio.create_task(self._idle_watch())
    def say(self,key,**fmt): return self.texts.get("music_"+key,**fmt)
    async def reply(self,i,key,**fmt): await i.response.send_message(embed=to_embed(message_spec("music_"+key,self.texts,**fmt)))
    async def controls(self,i):
        vc=i.guild.voice_client
        if not vc or not i.user.voice or i.user.voice.channel != vc.channel: await i.response.send_message(self.say("same_voice"),ephemeral=True); return None
        return vc
    async def start_next(self,guild):
        # Verrou : deux /play simultanés ne doivent pas consommer deux pistes.
        async with self._lock:
            await self._start_next(guild)
    async def _start_next(self,guild):
        vc=guild.voice_client
        if not vc or vc.is_playing() or vc.is_paused(): return
        track=self.queue.next(skip=self._skip); self._skip=False; self.votes.reset(track.requester_id if track else None)
        if not track: self.empty_since=time.monotonic(); return
        try:
            stream=await resolve_stream(track); source=create_audio_source(stream,self.bot.settings,self.volume); self.started=time.monotonic()
            loop=asyncio.get_running_loop()
            def after(error):
                if error: LOGGER.error("Erreur de lecture audio: %s",error)
                asyncio.run_coroutine_threadsafe(self.start_next(guild),loop)
            vc.play(source,after=after)
        except Exception:
            LOGGER.exception("Impossible de lire la piste")
            self._skip=True
            await self._start_next(guild)
    async def _idle_watch(self):
        await self.bot.wait_until_ready()
        while not self.bot.is_closed():
            await asyncio.sleep(10)
            for guild in self.bot.guilds:
                vc=guild.voice_client
                if not vc: continue
                humans=[m for m in vc.channel.members if not m.bot]
                if not humans:
                    self.alone_since=self.alone_since or time.monotonic()
                    if time.monotonic()-self.alone_since>=60: await vc.disconnect(); self.queue.clear(); self.alone_since=None
                else: self.alone_since=None
                if not len(self.queue) and self.empty_since and time.monotonic()-self.empty_since>=self.bot.settings.music_idle_minutes*60:
                    await vc.disconnect(); self.empty_since=None
    @commands.Cog.listener()
    async def on_voice_state_update(self,member,before,after):
        if member.bot: return
        vc=member.guild.voice_client
        if vc and before.channel==vc.channel and not [m for m in vc.channel.members if not m.bot]: self.alone_since=time.monotonic()
    @app_commands.command(name="play",description="Ajoute une piste à la file")
    @app_commands.guild_only()
    async def play(self,i:discord.Interaction,recherche:str):
        if not i.user.voice: return await i.response.send_message(self.say("not_voice"),ephemeral=True)
        vc=i.guild.voice_client
        if vc and vc.channel!=i.user.voice.channel: return await i.response.send_message(self.say("other_voice"),ephemeral=True)
        await i.response.defer()
        try:
            if not vc: vc=await i.user.voice.channel.connect()
            
            if "list=" in recherche:
                tracks=await resolve_playlist(recherche,i.user.id,i.user.display_name,25)
                if not tracks: raise MusicSourceError("Cette playlist ne contient aucune piste exploitable.")
                for track in tracks: self.queue.add(track)
                pos=len(tracks); title=self.say("playlist_added",count=len(tracks))
            else:
                track=await resolve(recherche,i.user.id,i.user.display_name); pos=self.queue.add(track); title=self.say("track_added",title=track.title,position=pos)
            self.empty_since=None
            await i.followup.send(embed=to_embed(message_spec("music_added",self.texts,title=title,position=pos)))
            await self.start_next(i.guild)
        except Exception as e:
            LOGGER.exception("Commande play échouée"); await i.followup.send(str(e) if isinstance(e,MusicSourceError) else self.say("error"),ephemeral=True)
    @app_commands.command(name="pause",description="Met la musique en pause")
    @app_commands.guild_only()
    async def pause(self,i:discord.Interaction):
        vc=await self.controls(i)
        if vc: vc.pause(); await self.reply(i,"paused")
    @app_commands.command(name="reprendre",description="Reprend la musique")
    @app_commands.guild_only()
    async def reprendre(self,i:discord.Interaction):
        vc=await self.controls(i)
        if vc: vc.resume(); await self.reply(i,"resumed")
    @app_commands.command(name="skip",description="Vote pour passer la piste")
    @app_commands.guild_only()
    async def skip(self,i:discord.Interaction):
        vc=await self.controls(i)
        if not vc:return
        humans={m.id for m in vc.channel.members if not m.bot}; votes,needed,passed=self.votes.add(i.user.id,humans)
        if passed: self._skip=True; vc.stop(); await i.response.send_message(embed=to_embed(message_spec("music_skipped",self.texts)))
        else: await i.response.send_message(embed=to_embed(message_spec("music_votes",self.texts,votes=votes,needed=needed)))
    @app_commands.command(name="stop",description="Vide la file et déconnecte le bot")
    @app_commands.guild_only()
    async def stop(self,i:discord.Interaction):
        vc=await self.controls(i)
        if not vc:return
        humans=[m for m in vc.channel.members if not m.bot]
        if i.user.id!=getattr(self.queue.current,"requester_id",None) and not i.user.guild_permissions.manage_channels and not (len(humans)==1 and humans[0].id==i.user.id): return await i.response.send_message(self.say("stop_denied"),ephemeral=True)
        self.queue.clear(); vc.stop(); await vc.disconnect(); await self.reply(i,"stopped")
    @app_commands.command(name="file",description="Affiche la file musicale")
    @app_commands.guild_only()
    async def file(self,i:discord.Interaction):
        total=sum(t.duration_s or 0 for t in self.queue.upcoming)+(self.queue.current.duration_s or 0 if self.queue.current else 0)
        await i.response.send_message(embed=to_embed(queue_spec(self.queue.current,self.queue.upcoming,total,self.texts)))
    @app_commands.command(name="enlever",description="Retire une piste")
    @app_commands.guild_only()
    async def enlever(self,i:discord.Interaction,position:int):
        try:self.queue.remove(position); await self.reply(i,"removed")
        except IndexError: await i.response.send_message(self.say("bad_position"),ephemeral=True)
    @app_commands.command(name="melanger",description="Mélange la file")
    @app_commands.guild_only()
    async def melanger(self,i:discord.Interaction): self.queue.shuffle(random); await self.reply(i,"shuffled")
    @app_commands.command(name="boucle",description="Change le mode de boucle")
    @app_commands.guild_only()
    @app_commands.choices(mode=[app_commands.Choice(name=x,value=x) for x in ("off","piste","file")])
    async def boucle(self,i:discord.Interaction,mode:app_commands.Choice[str]): self.queue.loop_mode=mode.value; await self.reply(i,"loop",mode=mode.value)
    @app_commands.command(name="volume",description="Règle le volume (0 à 150 %)")
    @app_commands.guild_only()
    async def volume_cmd(self,i:discord.Interaction,pourcent:app_commands.Range[int,0,150]):
        self.volume=pourcent/100; vc=i.guild.voice_client
        if vc and vc.source and hasattr(vc.source,"volume"): vc.source.volume=self.volume
        await self.reply(i,"volume",volume=pourcent)
    @app_commands.command(name="enlecture",description="Affiche la piste en cours")
    @app_commands.guild_only()
    async def enlecture(self,i:discord.Interaction):
        t=self.queue.current
        if not t:return await i.response.send_message(self.say("nothing_playing"),ephemeral=True)
        await i.response.send_message(embed=to_embed(now_playing_spec(t,self.texts,int(time.monotonic()-self.started))))
    def cog_unload(self): self._idle_task.cancel()
async def setup(bot): await bot.add_cog(MusicCog(bot))
