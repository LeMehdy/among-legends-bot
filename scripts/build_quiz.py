"""Fabrique config/quiz.json.gz depuis les fichiers JSON d'OpenQuizzDB (CC BY-SA 4.0).

    git clone https://github.com/Zeuh/OpenQuizzDB.git
    python -I scripts/build_quiz.py OpenQuizzDB/data config/quiz.json.gz

Seuls les quiz rangés dans THEMES sont gardés, sans les questions qui vieillissent mal (voir DATED)
ni celles de scripts/quiz-retirees.txt, écartées une par une à la relecture.
"""
import collections
import gzip
import json
import re
import sys
from pathlib import Path

THEMES = {
    "Culture générale": (1, 79, 119, 125, 129, 154, 155, 161, 165, 187, 190, 195, 200, 219, 249, 254, 259, 266),
    "Cinéma et séries": (3, 4, 5, 16, 36, 41, 59, 63, 89, 90, 163, 250, 256, 267),
    "Dessins animés": (2, 52, 93, 102, 114, 124, 177),
    "Musique": (39, 95, 136, 159, 236),
    "Sport": (26, 72, 153),
    "Foot": (84, 150, 264, 268, 272),
    "Géographie": (22, 91, 104, 115, 133, 174, 251),
    "Histoire": (8, 70, 98, 120, 123, 160),
    "Sciences et nature": (10, 50, 71, 116, 118, 145, 184),
    "Bouffe": (11, 17, 19, 80, 181),
    "Jeux et Internet": (20, 35, 40, 45, 204),
    "Mythes et mystères": (33, 122, 246, 405),
    "Livres et arts": (69, 86, 140),
}
TITLES = {"Héros Marvel": "Super-héros", "Foot d’antan": "Foot d'avant"}  # « Héros Marvel » parle aussi de Batman
REMOVED = {line.strip() for line in (Path(__file__).parent / "quiz-retirees.txt").read_text(encoding="utf-8").splitlines()}
LEVELS = {"débutant": 0, "confirmé": 1, "expert": 2}
DATED = re.compile(
    r"actuel|aujourd|désormais|en cours|record|à ce jour|derni[eè]r|récemm|plus titré|meilleur buteur|habitants|\bâge\b|\bâgée?\b|depuis (19|20)\d\d|prochain|toujours en|\bvient de\b"
    r"|cette année|à l'heure|en moyenne|environ combien|ci-dessous|suivant|photo|image|entend|monde compte|de nos jours|combien .*\b(compte|possède|existe|recense|vend)"
    r"|plus (haut|grand|longue?|haute|grande|peuplée?|riche|gros|vendue?s?|visité)", re.I)
# Le joueur doit pouvoir écrire la réponse sans voir les choix.
NEEDS_CHOICES = re.compile(r"(le|la|les)?quel(le)?s? (de|d'entre|parmi) (ces|les|eux)|parmi|intrus|\bces (quatre|personn|acteurs|actrices|pays|films|artistes|joueurs)|n'est pas|n'a (pas|jamais)|n'ont|ne (fait|figure|sont|contient|chante)|en quelle année|combien de (km|m[eè]tres|litres)|que risque|vrai ou faux|de ces|d'entre", re.I)
SENTENCE = re.compile(r"^(il|elle|ils|elles|on|parce|pour|avec|sans|en |par|se |s'|très|trop|pas |oui|non|aucun|tous|toutes|les deux)\b", re.I)
CP1252 = {code: bytes([code]).decode("cp1252", "ignore") for code in range(0x80, 0xA0)}


def clean(text: str) -> str:
    text = text.replace('\\"', '"').replace("\\'", "'").replace("\\/", "/").replace("\\n", " ").translate(CP1252)
    text = re.sub(r"<[^>]{1,12}>", "", text)
    text = re.sub(r"(?<![\w'])'([^']{2,60}?)'(?!\w)", r"« \1 »", text).replace("«  ", "« ")
    text = re.sub(r"(?<=\d)e si.cle", "e siècle", text)
    return re.sub(r"\s+", " ", text).strip()


def value(key: str, block: str) -> str:
    found = re.search(rf'"{key}"\s*:\s*"(.*?)"\s*,?\s*(?:\r?\n|$)', block, re.S)
    return clean(found[1]) if found else ""


def plain(text: str) -> str:
    return re.sub(r"[^a-z0-9à-ÿ]", "", text.lower())


def read(path: Path):
    """Les fichiers ne sont pas tous du JSON valable (« 4 / 5 », guillemets oubliés) : on lit les champs un par un."""
    raw = path.read_bytes()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("cp1252", "replace")
    other = re.search(r'"(en|de|es|it|nl)"\s*:', text)
    if other and '"fr"' in text:
        text = text[:other.start()]
    parts = re.split(r'"(débutant|confirmé|expert)"\s*:', text)
    for level, block in zip(parts[1::2], parts[2::2]):
        for item in re.split(r'"id"\s*:\s*\d+', block)[1:]:
            options = re.search(r'"propositions"\s*:\s*\[(.*?)\]\s*,', item, re.S)
            choices = [clean(line.strip().rstrip(",").strip()[1:-1]) for line in options[1].strip().splitlines()] if options else []
            yield value("thème", text).split(" (")[0], LEVELS[level], value("question", item), value("réponse", item), choices, value("anecdote", item)


def main(source: str, target: str) -> None:
    out, seen, dropped = {theme: [] for theme in THEMES}, set(), collections.Counter()
    for theme, numbers in THEMES.items():
        for number in numbers:
            for title, level, question, answer, choices, note in read(Path(source) / f"openquizzdb_{number}.json"):
                why = ("incomplète" if not question or len(choices) != 4 or len({plain(c) for c in choices}) != 4 or answer not in choices
                       else "datée" if DATED.search(question) else "abîmée" if "\ufffd" in question + answer + "".join(choices) else "trop longue" if len(question) > 130 or max(map(len, choices)) > 46
                       else "réponse donnée" if len(plain(answer)) > 3 and plain(answer) in plain(question + title) else "à choix" if NEEDS_CHOICES.search(question) or SENTENCE.match(answer) or len(answer) > 28 or len(answer.split()) > 4
                       else "retirée" if question in REMOVED else "en double" if plain(question) in seen else None)
                if why:
                    dropped[why] += 1
                    continue
                seen.add(plain(question))
                out[theme].append([level, TITLES.get(title, title), question, answer, *(c for c in choices if c != answer), "" if "\ufffd" in note else note])
    data = json.dumps(out, ensure_ascii=False, separators=(",", ":")).encode()
    Path(target).write_bytes(gzip.compress(data, 9, mtime=0))
    print({theme: len(items) for theme, items in out.items()}, sum(map(len, out.values())), dict(dropped))


if __name__ == "__main__":
    main(*sys.argv[1:3])
