"""Write src/pkgpls/translations.txt: error messages in other languages, back to English.

On a machine set to another language, bash, the dynamic loader, GCC and ld write their errors in
it. The words come from the catalogs those projects publish through the Translation Project.

    PYTHONPATH=src python tools/build_translations.py
"""

from __future__ import annotations

import ast
import re
import urllib.error
import urllib.request
from collections.abc import Mapping
from pathlib import Path

OUT = Path(__file__).parent.parent / "src" / "pkgpls" / "translations.txt"
CATALOG = "https://translationproject.org/latest/{domain}/{language}.po"
LANGUAGES = (
    "pt_BR", "pt", "es", "fr", "de", "it", "nl", "pl", "ru", "uk",
    "tr", "sv", "cs", "zh_CN", "zh_TW", "ja", "ko", "vi", "id",
)  # fmt: skip
# The messages that the error patterns in survey.py are written around.
MESSAGES = {
    "bash": ["%s: command not found", "command not found"],  # older and newer bash
    "libc": [
        "cannot open shared object file",
        "error while loading shared libraries",
        "No such file or directory",
    ],
    "gcc": ["fatal error: "],
    "ld": ["%P: cannot find %s: %E\n"],
}
# The Translation Project has no Brazilian GCC catalog; Ubuntu's language pack has this one.
EXTRA = {"pt_BR": {"gcc": {"fatal error: ": "erro fatal: "}}}
_FORMAT = re.compile(r"%[0-9$]*[a-zA-Z]|\n")
_ENTRY = re.compile(r'(#[^\n]*\n)*msgid ((?:"[^\n]*"\s*)+)msgstr ((?:"[^\n]*"\s*)+)')


def parse_po(text: str) -> dict[str, str]:
    """Translated messages of a .po catalog, without the fuzzy ones, which may be wrong."""
    messages = {}
    for entry in _ENTRY.finditer(text):
        if "fuzzy" in (entry[0].partition("msgid")[0]):
            continue
        msgid, msgstr = (_join(part) for part in (entry[2], entry[3]))
        if msgid and msgstr:
            messages[msgid] = msgstr
    return messages


def _join(quoted: str) -> str:
    return "".join(ast.literal_eval(line) for line in quoted.split("\n") if line.strip())


def words(message: str) -> str:
    """The longest run of fixed words: what is left once %s, %E and the like are taken out."""
    parts = (part.strip(" :\uff1a.\u3002") for part in _FORMAT.split(message))
    return max(parts, key=len)


def build(catalogs: Mapping[str, Mapping[str, str]]) -> dict[str, str]:
    """Translated words -> English words, for the messages of each domain."""
    pairs = {}
    for domain, messages in catalogs.items():
        for message in MESSAGES.get(domain, []):
            translated = messages.get(message)
            english = words(message)
            local = words(translated) if translated else ""
            # Short words could stand for something else in a log.
            if len(local) >= 4 and local != english and "\t" not in local:
                pairs[local] = english
    return pairs


def main() -> None:
    pairs: dict[str, str] = {}
    for language in LANGUAGES:
        catalogs: dict[str, dict[str, str]] = {}
        for domain in MESSAGES:
            url = CATALOG.format(domain=domain, language=language)
            try:
                with urllib.request.urlopen(url, timeout=60) as response:  # noqa: S310
                    catalogs[domain] = parse_po(response.read().decode())
            except urllib.error.HTTPError:
                catalogs[domain] = {}
            catalogs[domain] |= EXTRA.get(language, {}).get(domain, {})
        found = build(catalogs)
        print(f"{language}: {len(found)} messages")
        pairs |= found
    lines = [f"{local}\t{english}" for local, english in sorted(pairs.items())]
    OUT.write_text("\n".join(lines) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
