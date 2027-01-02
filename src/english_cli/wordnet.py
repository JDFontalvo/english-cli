from __future__ import annotations

import functools
import re
import zipfile
from pathlib import Path


_ARCHIVE = Path(__file__).with_name("data") / "wordnet-3.0.zip"
_PARTS_OF_SPEECH = ("n", "v", "a", "r")
_POS_LABELS = {"n": "noun", "v": "verb", "a": "adjective", "r": "adverb"}
_POS_FILES = {"n": "noun", "v": "verb", "a": "adj", "r": "adv"}
_MORPHOLOGICAL_RULES = {
    "n": (
        ("s", ""),
        ("ses", "s"),
        ("ves", "f"),
        ("xes", "x"),
        ("zes", "z"),
        ("ches", "ch"),
        ("shes", "sh"),
        ("men", "man"),
        ("ies", "y"),
    ),
    "v": (
        ("s", ""),
        ("ies", "y"),
        ("es", "e"),
        ("es", ""),
        ("ed", "e"),
        ("ed", ""),
        ("ing", "e"),
        ("ing", ""),
    ),
    "a": (
        ("er", ""),
        ("est", ""),
        ("er", "e"),
        ("est", "e"),
    ),
    "r": (),
}


class WordNetDictionary:
    """Read WordNet 3.0 directly from the bundled corpus archive."""

    def __init__(self, archive: Path = _ARCHIVE) -> None:
        if not archive.is_file():
            raise RuntimeError(f"Bundled WordNet data is missing: {archive}")
        self._archive = zipfile.ZipFile(archive)

    @functools.lru_cache(maxsize=4)
    def _index(self, pos: str) -> dict[str, tuple[int, ...]]:
        entries: dict[str, tuple[int, ...]] = {}
        with self._archive.open(f"wordnet/index.{_POS_FILES[pos]}") as source:
            for raw_line in source:
                try:
                    fields = raw_line.decode("ascii").split()
                    if len(fields) < 6 or fields[1] != pos:
                        continue
                    synset_count = int(fields[2])
                    pointer_count = int(fields[3])
                    offset_start = 4 + pointer_count + 2
                    offsets = tuple(
                        int(value) for value in fields[offset_start:offset_start + synset_count]
                    )
                    if len(offsets) == synset_count:
                        entries[fields[0]] = offsets
                except (UnicodeDecodeError, ValueError):
                    continue
        return entries

    @functools.lru_cache(maxsize=4)
    def _data(self, pos: str) -> bytes:
        with self._archive.open(f"wordnet/data.{_POS_FILES[pos]}") as source:
            return source.read()

    @functools.lru_cache(maxsize=4)
    def _exceptions(self, pos: str) -> dict[str, tuple[str, ...]]:
        entries = {}
        with self._archive.open(f"wordnet/{_POS_FILES[pos]}.exc") as source:
            for raw_line in source:
                fields = raw_line.decode("ascii").split()
                if len(fields) > 1:
                    entries[fields[0]] = tuple(fields[1:])
        return entries

    def _lemmas(self, word: str, pos: str) -> tuple[str, ...]:
        index = self._index(pos)
        if word in index:
            return (word,)
        candidates = list(self._exceptions(pos).get(word, ()))
        for suffix, replacement in _MORPHOLOGICAL_RULES[pos]:
            if word.endswith(suffix) and len(word) > len(suffix):
                candidates.append(word[:-len(suffix)] + replacement)
        return tuple(dict.fromkeys(candidate for candidate in candidates if candidate in index))

    @functools.lru_cache(maxsize=2048)
    def lookup(self, word: str, limit: int = 8) -> tuple[dict[str, str], ...]:
        normalized = word.strip().lower().replace(" ", "_")
        if not normalized:
            return ()

        meanings: list[dict[str, str]] = []
        for pos in _PARTS_OF_SPEECH:
            offsets = (
                offset
                for lemma in self._lemmas(normalized, pos)
                for offset in self._index(pos)[lemma]
            )
            data = self._data(pos)
            meanings_for_pos = 0
            for offset in offsets:
                line_end = data.find(b"\n", offset)
                if line_end < 0:
                    continue
                line = data[offset:line_end]
                if b" | " not in line:
                    continue
                record, raw_gloss = line.split(b" | ", 1)
                fields = record.split()
                if len(fields) < 3:
                    continue
                synset_pos = fields[2].decode("ascii", errors="ignore")
                definition = raw_gloss.decode("utf-8", errors="replace").strip()
                definition = re.split(r";\s+\"", definition, maxsplit=1)[0].strip()
                if definition:
                    label = _POS_LABELS.get(synset_pos, _POS_LABELS[pos])
                    meanings.append({"pos": label, "definition": definition})
                    meanings_for_pos += 1
                if len(meanings) >= limit:
                    return tuple(meanings)
                if meanings_for_pos >= 2:
                    break
        return tuple(meanings)


@functools.lru_cache(maxsize=1)
def get_wordnet() -> WordNetDictionary:
    return WordNetDictionary()


def lookup_meanings(word: str, limit: int = 8) -> list[dict[str, str]]:
    return list(get_wordnet().lookup(word, limit))
