"""Case-insensitive, literal description matching for compiled Excel rules."""
from functools import lru_cache


@lru_cache(maxsize=24)
def _index(words):
    buckets = {}
    for pos, raw in enumerate(words):
        word = raw.strip()
        if word:
            folded = word.casefold()
            buckets.setdefault(folded[:2], []).append((pos, word, folded))
    return buckets


def description_matcher(words):
    """Return original terms in rule order, including overlapping matches."""
    buckets = _index(tuple(words))

    def matches(description):
        value = description.casefold()
        found = {}
        for i, char in enumerate(value):
            for pos, word, folded in buckets.get(char, ()):
                found[pos] = word
            if i + 1 < len(value):
                for pos, word, folded in buckets.get(value[i:i + 2], ()):
                    if value.startswith(folded, i):
                        found[pos] = word
        return [found[pos] for pos in sorted(found)]

    return matches
