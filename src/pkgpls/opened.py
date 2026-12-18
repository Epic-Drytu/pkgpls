"""Find libraries that Python code opens by name, which no native file declares."""

from __future__ import annotations

import re
from pathlib import Path

_MAX_SIZE = 4 << 20  # far above any source file that people write
_LOADERS = re.compile(rb"dlopen|CDLL|LoadLibrary|find_library")
_SONAME = re.compile(rb"""["']lib([\w+.-]+)\.so((?:\.\d+)*)["']""")
_FILE = re.compile(r"\.(?:so|dll|dylib)\b")
_PLAIN = re.compile(rb"""(?:find_library|dlopen)\(\s*(?:\w+,\s*)?["']([\w+-][\w.+-]*)["']""")


def names_opened(path: Path) -> set[str]:
    """Names such as libcairo.so.2, or only cairo when the code leaves the version open."""
    with path.open("rb") as file:
        code = file.read(_MAX_SIZE)
    if not _LOADERS.search(code):
        return set()
    names = {name.decode() for name in _PLAIN.findall(code)}
    names = {name for name in names if not _FILE.search(name)}
    for name, version in _SONAME.findall(code):
        names.add(f"lib{name.decode()}.so{version.decode()}" if version else name.decode())
    return names - {"objc"}  # a guard for macOS
