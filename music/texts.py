"""Spécifications pures des embeds musicaux."""
from game.texts import EmbedSpec, Texts

def now_playing_spec(track, texts, elapsed_s=0):
    """Piste en cours avec une barre de progression de 20 cases."""
    total = track.duration_s or 0
    filled = min(19, int(min(elapsed_s, total) / max(total, 1) * 20))
    bar = "▬" * filled + "🔘" + "▬" * (19 - filled)
    return EmbedSpec(texts.get("music_now_title"), texts.get("music_now", title=track.title, url=track.webpage_url, progress=bar, elapsed=duration(elapsed_s), duration=duration(track.duration_s)), "in_game", [])
def queue_spec(current, tracks, total_s, texts):
    fields=[]
    if current: fields.append((texts.get("music_current"), f"[{current.title}]({current.webpage_url}) · {duration(current.duration_s)}", False))
    upcoming=tracks[:10]
    if upcoming: fields.append((texts.get("music_upcoming"), "\n".join(f"{i}. [{t.title}]({t.webpage_url}) · {duration(t.duration_s)}" for i,t in enumerate(upcoming,1)), False))
    return EmbedSpec(texts.get("music_queue_title"), texts.get("music_empty") if not current and not tracks else texts.get("music_total", duration=duration(total_s)), "in_game", fields)
def message_spec(key, texts, **fmt): return EmbedSpec(texts.get("music_title"), texts.get(key, **fmt), "in_game", [])
def duration(value):
    if value is None: return "—"
    h, r=divmod(max(0,int(value)),3600); m,s=divmod(r,60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"
