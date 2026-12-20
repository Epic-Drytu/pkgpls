"""Error messages in another language, put back in English for the patterns in survey.py.

The words come from the catalogs of bash, glibc, GCC and ld, see tools/build_translations.py.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

TRANSLATIONS = Path(__file__).parent / "translations.txt"


@lru_cache(maxsize=1)
def _pairs() -> list[tuple[str, str]]:
    lines = TRANSLATIONS.read_text(encoding="utf-8").splitlines()
    pairs = [(local, english) for local, _, english in (line.partition("\t") for line in lines)]
    # Longer words first: "erro fatal" is inside nothing else, but one language's words can be.
    return sorted(
        ((local, english) for local, english in pairs if english), key=lambda p: -len(p[0])
    )


def in_english(text: str) -> str:
    translated = text
    for local, english in _pairs():
        if local in translated:
            translated = translated.replace(local, english)
    # Chinese and Japanese messages use a full-width colon.
    return translated.replace("\uff1a", ": ") if translated != text else text
