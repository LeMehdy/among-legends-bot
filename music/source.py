"""Résolution yt-dlp et construction des sources audio Discord."""
import asyncio

class MusicSourceError(Exception): pass

def ytdlp_options(*, playlist=False, flat=False):
    opts={"format":"bestaudio/best","noplaylist":not playlist,"quiet":True,"default_search":"ytsearch","js_runtimes":{"deno":{},"node":{}}}
    if flat: opts["extract_flat"] = True
    return opts

def track_from_info(info, requester_id, requester_name):
    from music.queue import Track
    if "entries" in info: raise MusicSourceError("Cette recherche contient plusieurs résultats ; choisis une piste.")
    url=info.get("webpage_url") or info.get("original_url") or info.get("url")
    if not url: raise MusicSourceError("Impossible de trouver le lien de cette piste.")
    return Track(info.get("title") or "Titre inconnu", url, None, int(info["duration"]) if info.get("duration") is not None else None, requester_id, requester_name)

def _extract(query, playlist=False, flat=False):
    import yt_dlp
    with yt_dlp.YoutubeDL(ytdlp_options(playlist=playlist, flat=flat)) as ydl: return ydl.extract_info(query, download=False)

async def resolve(query, requester_id, requester_name):
    search=query if query.startswith(("http://","https://")) else "ytsearch1:"+query
    try:
        info=await asyncio.to_thread(_extract, search)
        if info.get("entries"): info=info["entries"][0]
        return track_from_info(info, requester_id, requester_name)
    except MusicSourceError: raise
    except Exception as exc: raise MusicSourceError("Recherche audio impossible. Vérifie le lien ou réessaie dans un instant.") from exc

async def resolve_stream(track):
    try:
        info=await asyncio.to_thread(_extract, track.webpage_url)
        if not info.get("url"): raise MusicSourceError("Flux audio indisponible pour cette piste.")
        # YouTube refuse (403) que ffmpeg lise l'URL directe : c'est yt-dlp qui télécharge, voir create_audio_source.
        return track.webpage_url
    except MusicSourceError: raise
    except Exception as exc: raise MusicSourceError("Impossible de récupérer le flux audio de cette piste.") from exc

def create_audio_source(page_url, settings, volume=0.5):
    """yt-dlp télécharge vers stdout, ffmpeg lit ce pipe."""
    import subprocess, sys, discord
    downloader=subprocess.Popen([sys.executable,"-m","yt_dlp","-q","--no-warnings","--no-part","-f","bestaudio/best","--js-runtimes","node","--js-runtimes","deno","-o","-",page_url], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)

    class _PipedAudio(discord.FFmpegPCMAudio):
        def cleanup(self):
            try: super().cleanup()
            finally:
                if downloader.poll() is None: downloader.kill()

    audio=_PipedAudio(downloader.stdout, pipe=True, executable=settings.ffmpeg_path, options="-vn")
    return discord.PCMVolumeTransformer(audio, volume=volume)

async def resolve_playlist(query, requester_id, requester_name, limit=25):
    """Extrait au plus 25 entrées sans résoudre les flux expirables."""
    from music.queue import Track
    try:
        info=await asyncio.to_thread(_extract, query, True, True)
        entries=(info.get("entries") or [])[:limit]
        tracks=[]
        for entry in entries:
            url=entry.get("webpage_url") or entry.get("url")
            if not url: continue
            if not url.startswith("http"):
                url="https://www.youtube.com/watch"+chr(63)+"v="+url
            tracks.append(Track(entry.get("title") or "Titre inconnu",url,None,int(entry["duration"]) if entry.get("duration") is not None else None,requester_id,requester_name))
        return tracks
    except Exception as exc:
        raise MusicSourceError("Impossible de lire cette playlist.") from exc
