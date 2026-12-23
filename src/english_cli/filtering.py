from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterable


STOPWORDS = {
    "the", "and", "that", "have", "for", "not", "with", "you", "this", "but",
    "his", "from", "they", "say", "her", "she", "will", "one", "all", "would",
    "there", "their", "what", "out", "about", "who", "get", "which", "when",
    "make", "can", "like", "time", "just", "him", "know", "take", "into", "your",
    "good", "some", "could", "them", "see", "other", "than", "then", "now", "look",
    "only", "come", "its", "over", "think", "also", "back", "after", "use", "two",
}


def find_candidates(
    text: str,
    dict_words: Iterable[str] = (),
    known_words: Iterable[str] = (),
    limit: int | None = None,
    min_len: int = 3,
) -> list[tuple[str, int]]:
    dict_set = {word.lower() for word in dict_words}
    known_set = {word.lower() for word in known_words}
    raw_tokens = re.findall(r"\b[a-zA-Z]{%d,}\b" % min_len, text)

    lower_counts = Counter()
    capitalized_counts = Counter()
    for token in raw_tokens:
        word = token.lower()
        lower_counts[word] += 1
        if token[0].isupper():
            capitalized_counts[word] += 1

    filtered = {}
    for word, count in lower_counts.items():
        if word in STOPWORDS or word in dict_set or word in known_set:
            continue
        if capitalized_counts[word] / count > 0.8:
            continue
        filtered[word] = count

    candidates = Counter(filtered).most_common()
    return candidates if limit is None else candidates[:limit]


find_candidate_words = find_candidates
