"""Empêche Windows de se mettre en veille. L'écran, lui, peut s'éteindre."""
from __future__ import annotations

import sys

ES_CONTINUOUS, ES_SYSTEM_REQUIRED = 0x80000000, 0x00000001


def keep_awake(on: bool) -> None:
    """À appeler toujours depuis le même fil : Windows oublie la demande quand ce fil s'arrête."""
    if sys.platform == "win32":
        import ctypes
        ctypes.windll.kernel32.SetThreadExecutionState(ES_CONTINUOUS | (ES_SYSTEM_REQUIRED if on else 0))
