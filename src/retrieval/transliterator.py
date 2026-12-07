"""
Latin → Cyrillic transliteration for romanized Macedonian queries.

Why this exists: the EnhancedLanguageDetector correctly labels "objasni AVL drva"
as Macedonian, but multilingual-e5-base was trained on Cyrillic Macedonian and
embeds the Latin string as low-signal text. Measured on the 14 Cyrillic queries
of the manual-30 set (papers/ieas_merged/exp_translit.py): mechanical romanization
drops top-1 similarity 0.696 → 0.624 and keeps only 47% of the native top-7;
mapping back to Cyrillic before embedding restores the native ranking exactly.

The query shown to the LLM and logged stays as the student typed it; only the
string handed to the embedder is transliterated.
"""
import re
from typing import Iterable, Optional

# Digraphs first so "sh" → ш before "s" → с, "dzh" → џ before "dz" → ѕ.
_DIGRAPHS = [
    ("dzh", "џ"), ("zh", "ж"), ("ch", "ч"), ("sh", "ш"),
    ("gj", "ѓ"), ("kj", "ќ"), ("lj", "љ"), ("nj", "њ"), ("dz", "ѕ"),
]
_SINGLES = {
    "a": "а", "b": "б", "v": "в", "g": "г", "d": "д", "e": "е", "z": "з",
    "i": "и", "j": "ј", "k": "к", "l": "л", "m": "м", "n": "н", "o": "о",
    "p": "п", "r": "р", "s": "с", "t": "т", "u": "у", "f": "ф", "h": "х",
    "c": "ц",
    # Informal spellings that have no standard-map letter of their own.
    "q": "ќ", "w": "в", "x": "кс", "y": "ј",
}

# Tokens that are conventionally written in Latin inside Macedonian technical
# text. Compared lower-cased. Extend as the corpus vocabulary grows.
TECHNICAL_KEEP = {
    "avl", "bst", "bfs", "dfs", "fifo", "lifo", "big", "o", "big-o", "theta", "omega",
    "greedy", "hash", "hashmap", "hashtable", "heap", "heapsort", "stack", "queue",
    "deque", "array", "arraylist", "linkedlist", "list", "tree", "trie", "graph",
    "node", "null", "int", "void", "boolean", "string", "java", "python", "c", "c++",
    "code", "quicksort", "mergesort", "merge", "sort", "dijkstra", "kruskal", "prim",
    "bellman", "ford", "floyd", "warshall", "huffman", "knapsack", "dp", "b-tree",
    "red-black", "rb", "trie", "api", "pdf", "docx", "faq", "github", "moodle",
    "zoom", "teams", "email", "mail", "laptop", "pc", "ram", "cpu", "gpu",
}

_TOKEN = re.compile(r"[A-Za-z][A-Za-z\-\+]*|[^A-Za-z]+")


def _keep(token: str) -> bool:
    low = token.lower()
    if low in TECHNICAL_KEEP:
        return True
    # Acronyms and identifiers with an internal capital (AVL, BNode, getNext) stay Latin.
    if len(token) >= 2 and token.isupper():
        return True
    if re.search(r"[A-Z]", token[1:]):
        return True
    return False


def _translit_word(word: str) -> str:
    out = []
    i = 0
    low = word.lower()
    while i < len(low):
        for lat, cyr in _DIGRAPHS:
            if low.startswith(lat, i):
                out.append(cyr.upper() if word[i].isupper() else cyr)
                i += len(lat)
                break
        else:
            ch = low[i]
            cyr = _SINGLES.get(ch, word[i])
            out.append(cyr.upper() if word[i].isupper() else cyr)
            i += 1
    return "".join(out)


def to_cyrillic(text: str, keep: Optional[Iterable[str]] = None) -> str:
    """
    Transliterate the Latin-script words of `text` to Macedonian Cyrillic.

    Non-letter runs (spaces, punctuation, digits, existing Cyrillic) pass through.
    Words in TECHNICAL_KEEP, all-caps acronyms, camel-case identifiers and any
    extra `keep` tokens are left unchanged.
    """
    extra = {k.lower() for k in keep} if keep else set()
    parts = []
    for m in _TOKEN.finditer(text):
        tok = m.group(0)
        if not tok[0].isalpha() or _keep(tok) or tok.lower() in extra:
            parts.append(tok)
        else:
            parts.append(_translit_word(tok))
    return "".join(parts)


# Detector `method` values that mean "Latin-script Macedonian": only these
# queries are transliterated. Cyrillic, mixed-script and English pass through.
ROMANIZED_METHODS = {"latin_macedonian_words", "weak_macedonian_signal"}


def is_romanized(debug_info: dict) -> bool:
    return debug_info.get("method") in ROMANIZED_METHODS
