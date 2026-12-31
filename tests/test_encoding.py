"""Garde-fou : des outils sous Windows remplacent parfois les accents par « ? »."""

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[1]
FILES = sorted(
    [*ROOT.glob("config/*.yaml"), *ROOT.glob("core/**/*.py"), *ROOT.glob("game/**/*.py"), *ROOT.glob("music/**/*.py"), *ROOT.glob("riot/**/*.py"), *ROOT.glob("web/**/*.py")]
)
# une lettre collée à un « ? » suivi d'une lettre : « r?le », « d?bat »…
BROKEN = re.compile(r"\w\?\w")


@pytest.mark.parametrize("path", FILES, ids=lambda p: str(p.relative_to(ROOT)))
def test_no_broken_accents(path):
    text = path.read_text(encoding="utf-8")
    bad = [f"{n}: {line.strip()}" for n, line in enumerate(text.splitlines(), 1) if BROKEN.search(line)]
    assert not bad, "accents cassés :\n" + "\n".join(bad)
