"""File musicale et votes, sans dépendance Discord."""
from dataclasses import dataclass
import math

@dataclass
class Track:
    title: str
    webpage_url: str
    stream_url: str | None
    duration_s: int | None
    requester_id: int
    requester_name: str

class MusicQueue:
    LIMIT = 100
    def __init__(self):
        self._items = []
        self._current = None
        self.loop_mode = "off"
    def add(self, track):
        if len(self._items) + (self._current is not None) >= self.LIMIT: raise ValueError("La file est pleine (100 pistes maximum).")
        self._items.append(track); return len(self._items) + (1 if self._current else 0)
    def next(self, skip=False):
        """Passe à la piste suivante ; skip=True ignore la boucle sur la piste."""
        if self.loop_mode == "piste" and self._current is not None and not skip: return self._current
        if self._current is not None and self.loop_mode == "file": self._items.append(self._current)
        self._current = self._items.pop(0) if self._items else None
        return self._current
    @property
    def current(self): return self._current
    @property
    def upcoming(self): return list(self._items)
    def remove(self, index):
        if index < 1 or index > len(self._items): raise IndexError("Position invalide dans la file.")
        return self._items.pop(index-1)
    def clear(self):
        items = self._items[:]; self._items.clear(); self._current = None; return items
    def shuffle(self, rng): rng.shuffle(self._items)
    def __len__(self): return len(self._items) + (1 if self._current else 0)

class SkipVote:
    def __init__(self, requester_id=None): self.requester_id=requester_id; self.votes=set()
    def add(self, user_id, listeners):
        listeners=set(listeners); needed=max(1, math.ceil(len(listeners)/2))
        self.votes.intersection_update(listeners)
        if user_id == self.requester_id: return len(self.votes), needed, True
        if user_id in listeners: self.votes.add(user_id)
        return len(self.votes), needed, len(self.votes)>=needed
    def reset(self, requester_id=None): self.requester_id=requester_id; self.votes.clear()

def format_duration(seconds):
    if seconds is None: return "inconnue"
    seconds=max(0,int(seconds)); h, rem=divmod(seconds,3600); m,s=divmod(rem,60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"
