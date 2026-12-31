"""Fabrique config/mots.txt.gz, le dictionnaire de Bomb Party, depuis le dictionnaire français de Grammalecte (MPL 2.0).

    python -I scripts/build_words.py dossier/index.aff dossier/index.dic config/mots.txt.gz

Les deux fichiers viennent du paquet npm « dictionary-fr » (3.0.0). Chaque mot est décliné avec les règles du fichier .aff :
pluriels, féminins, verbes conjugués. Les noms propres, sigles et symboles sont écartés.
"""
import gzip
import re
import sys
import unicodedata
from collections import Counter

LETTERS = re.compile(r"[a-zà-öø-ÿœæ]+(?:[-'][a-zà-öø-ÿœæ]+)*")
SHORTEST, LONGEST = 3, 30
RARE, FEW = 100, 15  # un groupe de lettres trouvé dans moins de mots, ou de formes de base, n'est jamais demandé
# Ces mots sont acceptés quand un joueur les écrit, mais le site ne les donne pas en exemple.
RUDE = re.compile("|".join(("^p[eé]d[eé]", "n[eè]gr", "youp", "bougnoul", "bicot", "salop", "^put", "encul", "^couill", "^bit", "^chatt", "^gouin", "^tapett", "^tant?ouz", "^tarlouz", "^viol", "suicid", "n[ie]acou", "chinetoqu", "rital", "^merd", "^chi", "^baise", "^nazi", "^con[aen]", "^foutr", "^branl", "^pip", "^sodom", "^zob", "^nichon", "^triso", "^mongol", "^attard", "^goudou", "^pouff", "^enfoir", "^boch", "^schleu", "^raton", "^melon", "^crouill", "^cul$", "^inceste", "^cadavr", "^p[eé]ni", "^vagin", "^anus", "^anal", "^sexu", "^porno", "^f[eé]cal", "^caca", "^esclav", "^g[eé]nocid", "^sperm", "^vulv", "^clitor", "^test[ie]c", "^scrot")))


def plain(text):  # même règle que web/games/words.py ; un test vérifie qu'elles restent d'accord
    text = unicodedata.normalize("NFD", text.lower().replace("œ", "oe").replace("æ", "ae"))
    return "".join(letter for letter in text if "a" <= letter <= "z")


def read_rules(path):
    """Suffixes du fichier .aff : {drapeau: [(fin retirée, fin ajoutée, condition)]}. Les préfixes ne sont que des élisions (l', d', qu')."""
    rules = {}
    for line in open(path, encoding="utf-8"):
        parts = line.split()
        if len(parts) >= 5 and parts[0] == "SFX":
            _, flag, strip, add, condition = parts[:5]
            add = add.split("/")[0]
            rules.setdefault(flag, []).append(("" if strip == "0" else strip, "" if add == "0" else add, None if condition == "." else re.compile(condition + "$")))
    return rules


def main(aff, dic, target):
    rules, words = read_rules(aff), {}  # mot comparé -> (forme de base ?, mot affiché)

    def keep(word, base):
        key = plain(word)
        if LETTERS.fullmatch(word) and SHORTEST <= len(key) <= LONGEST and (key not in words or (base and not words[key][0])):
            words[key] = (base, word)

    for line in list(open(dic, encoding="utf-8"))[1:]:
        entry, _, flags = line.strip().partition("/")
        flags = [flags[i:i + 2] for i in range(0, len(flags), 2)]
        if "||" in flags or "--" in flags:  # unités, ordinaux, abréviations
            continue
        if "()" not in flags:  # sinon le mot n'existe qu'avec une terminaison
            keep(entry, not RUDE.search(entry) and "-" not in entry)
        for flag in flags:
            for strip, add, condition in rules.get(flag, []):
                if entry.endswith(strip) and (condition is None or condition.search(entry)):
                    keep(entry[:len(entry) - len(strip)] + add, False)

    def count(chosen):
        return Counter(group for word in chosen for group in {word[i:i + size] for size in (2, 3) for i in range(len(word) - size + 1)})

    groups, simple = count(words), count(word for word, (base, _) in words.items() if base)
    lines = [" ".join(f"{group}:{total}" for group, total in sorted(groups.items()) if total >= RARE and simple[group] >= FEW)]
    lines += [("+" if base else "") + word for _, (base, word) in sorted(words.items())]
    with open(target, "wb") as file:
        file.write(gzip.compress("\n".join(lines).encode("utf-8"), 9, mtime=0))
    print(f"{len(words)} mots, {sum(base for base, _ in words.values())} formes de base, {len(lines[0].split())} groupes de lettres")


if __name__ == "__main__":
    main(*sys.argv[1:4])
