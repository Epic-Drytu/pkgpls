"""Find libraries that code opens by name at run time, which no native file declares."""

from __future__ import annotations

import mmap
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


# A library name as a native file keeps it, alone or at the end of a path: "libcudnn.so.9".
# It starts with the literal "lib", which lets the search skip ahead: a lookbehind is 45 times
# slower on a 280 MB library. What comes before is checked on each match instead.
_NATIVE = re.compile(rb"lib[\w+-]{1,80}(?:\.[\w+-]{1,40}){0,4}?\.so(?:\.\d{1,6}){0,4}(?=\0)")


def names_in_native(path: Path) -> set[str]:
    """The library names written in a native file that imports dlopen. It may open them."""
    with path.open("rb") as file:
        try:
            data = mmap.mmap(file.fileno(), 0, access=mmap.ACCESS_READ)
        except ValueError:  # empty
            return set()
        with data:
            return {
                match[0].decode("utf-8", "surrogateescape")
                for match in _NATIVE.finditer(data)
                if match.start() and data[match.start() - 1] in b"\0/"
            }
