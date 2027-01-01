"""Réponse écrite par un joueur : juste ou non, sans tenir compte des accents, des petits mots et des fautes de frappe."""
from __future__ import annotations

import re
import unicodedata

SMALL = set("le la les l un une des du de d a au aux en dans sur c est ce the of".split())
TITLES = set("monsieur madame mr mme m professeur docteur dr princesse prince roi reine capitaine senatrice dame maitre saint sainte st ste lord".split())
NUMBERS = {word: str(i) for i, word in enumerate("zero un deux trois quatre cinq six sept huit neuf dix onze douze treize quatorze quinze seize".split())} | {"vingt": "20", "trente": "30", "quarante": "40", "cinquante": "50", "cent": "100", "mille": "1000"}
MAGNITUDES = ("million", "milliard")
ROMAN = re.compile(r"(?=[ivxlc])(xc|xl|l{0,1}x{0,3})(ix|iv|v{0,1}i{0,3})")
PERSON = re.compile(r"\bqui\b|personnage|act(eur|rice)|chant(eur|euse)|joueu|réalis|auteur|écrivain|romanci|poète|peintre|sculpteur|héro|inspecteur|scientifique|savant|inventeur|président|général|roi\b|reine|princesse|sélectionneur|entraîneur|gardien|attaquant|compositeur|humoriste|philosophe|basketteur|athlète|sportive|explorateur|nom de famille|champion|pourfendeur|ninja|pirate|mangaka", re.I)
THING = re.compile(r"(quel|quels|quelle|quelles) (premier |grand |célèbre )?(club|équipe|ville|pays|titre|film|jeu|série|chanson|album|groupe|tube|marque|lieu|stade)", re.I)
# Un prénom seul suffit pour un personnage (« Anakin »), pas pour une vedette qui le partage avec mille autres.
COMMON = set("adrien alain albert alexandre alfred alain andre antoine arthur auguste benjamin bernard blaise bruno charles christian christophe claude clint daniel david denis didier dominique edgar emile emma eric ernest eugene fabien francis francois frank fred frederic gaston gary georges george gerard gilles guy harrison henri henry herve hugo hugh isabelle jack jacques james jamie jason jean jennifer jeremy jerome jim joe john johnny joseph jules julia juliette julien justin karim kate keith kevin kim laurent leonard liam line lionel louis luc ludwig marc marcel marie mark martin mathieu maurice michael michel mick mike morgan nicolas nelly olivier oscar pablo pascal patrick paul peter philippe pierre quincy raymond remi rene richard robert robin roger roland romain samuel sean sophie stephen steve steven sylvie thierry thomas tim tom tony valerie victor vincent walt will william winston yves".split())


def _roman(word: str) -> str | None:
    found = ROMAN.fullmatch(word)
    if not found:
        return None
    values, total = [{"i": 1, "v": 5, "x": 10, "l": 50, "c": 100}[letter] for letter in word], 0
    for i, value in enumerate(values):
        total += -value if value < max(values[i:]) else value
    return str(total)


def words(text: str) -> list[str]:
    """Les mots qui comptent, en minuscules et sans accents, avec les nombres en chiffres."""
    text = unicodedata.normalize("NFKD", text.lower().replace("œ", "oe").replace("æ", "ae").replace("²", "2"))
    raw = re.findall(r"[a-z0-9]+", "".join(c for c in text if not unicodedata.combining(c)))
    kept = [word for i, word in enumerate(raw) if word not in SMALL or (len(word) == 1 and i and i == len(raw) - 1)] or raw  # « Vitamine A »
    out = []
    for i, word in enumerate(kept):
        century = re.fullmatch(r"([ivx]+)e(me)?", word) if len(kept) > 1 and i == 0 else None
        ordinal = re.fullmatch(r"(\d+)(e|eme|er|ere)", word)
        if century and _roman(century[1]):
            word = _roman(century[1])
        elif ordinal:
            word = ordinal[1]
        elif i and i == len(kept) - 1 and _roman(word):
            word = _roman(word)
        elif word in NUMBERS:
            word = NUMBERS[word]
        elif len(word) > 3 and word[-1] in "sx":
            word = word[:-1]
        out.append(word)
    return out


def _distance(a: str, b: str) -> int:
    """Fautes de frappe entre deux textes : lettre en trop, oubliée, changée, ou deux lettres inversées."""
    before, row = [], list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        line = [i]
        for j, y in enumerate(b, 1):
            cost = min(row[j] + 1, line[j - 1] + 1, row[j - 1] + (x != y))
            if i > 1 and j > 1 and x == b[j - 2] and a[i - 2] == y:
                cost = min(cost, before[j - 2] + 1)
            line.append(cost)
        before, row = row, line
    return row[-1]


def _forms(accepted: str, question: str, wrong: list[str]) -> set[str]:
    """Toutes les écritures valables d'une bonne réponse, sans espaces."""
    forms = set()
    for text in [accepted, re.sub(r"\(.*?\)", " ", accepted), *accepted.split(" ou ")]:
        parts = words(text)
        if not parts:
            continue
        forms.add("".join(parts))
        bare = [word for word in parts if word not in TITLES] if PERSON.search(question) else parts
        if bare:
            forms.add("".join(bare))
        if len(parts) == 2 and parts[0].isdigit() and parts[1].isalpha() and parts[1] not in MAGNITUDES:
            forms.add(parts[0])  # « 40 litres » : 40 suffit
        names = [word for word in re.findall(r"[^\W\d_][\w'’.-]*", text) if word.lower() not in SMALL]
        if PERSON.search(question) and not THING.search(question) and len(bare) > 1 and " et " not in text and all(name[0].isupper() for name in names):
            others = {word for item in wrong for word in words(item)}
            if len(bare[-1]) > 2 and bare[-1] not in others:
                forms.add(bare[-1])
            if len(bare) == 2 and len(bare[0]) > 2 and bare[0] not in others and names[0].lower() not in COMMON and bare[0] not in COMMON:
                forms.add(bare[0])
    return forms


def is_right(typed: str, accepted: list[str], wrong: list[str], question: str = "") -> bool:
    """`accepted` : la réponse et ses autres écritures. `wrong` : les réponses fausses proposées en Carré."""
    parts = words(typed)
    if not parts:
        return False
    said = {"".join(parts), "".join(word for word in parts if word not in TITLES) if PERSON.search(question) else ""} - {""}
    forms = set().union(*(_forms(text, question, wrong) for text in accepted))
    exact, traps = {"".join(words(text)) for text in accepted}, {"".join(words(text)) for text in wrong}
    if "".join(parts) in traps - exact:
        return False
    if said & forms:
        return True
    for text in said:
        near = min((_distance(text, form) for form in forms if _allowed(text, form)), default=99)
        if near < 99 and all(near < _distance(text, trap) for trap in traps):
            return True
    return False


def _allowed(text: str, form: str) -> bool:
    if re.sub(r"\D", "", text) != re.sub(r"\D", "", form):
        return False  # un chiffre faux n'est pas une faute de frappe
    size = min(len(text), len(form))
    return abs(len(text) - len(form)) <= 2 and _distance(text, form) <= (0 if size < 5 else 1 if size < 9 else 2)
