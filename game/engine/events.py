"""Événements purs destinés à être envoyés par la couche Discord."""
from dataclasses import dataclass


@dataclass(frozen=True)
class DoubleFaceSwitch:
    recipient_id: int
    text: str
    allegiance: str


@dataclass(frozen=True)
class DroidOrder:
    recipient_id: int
    text: str
    order: str


@dataclass(frozen=True)
class PuppetOrder:
    recipient_id: int
    text: str
    order: str


@dataclass(frozen=True)
class ThiefWindow:
    recipient_id: int
    text: str
    open: bool


@dataclass(frozen=True)
class RoleStolen:
    recipient_id: int
    text: str
    new_role_id: str


@dataclass(frozen=True)
class Accusation:
    recipient_id: int
    text: str
    correct: bool
    curses: tuple[str, ...]


@dataclass(frozen=True)
class CurseCast:
    recipient_id: int
    text: str
    curse: str


@dataclass(frozen=True)
class ThiefUnmasked:
    recipient_id: int
    text: str
