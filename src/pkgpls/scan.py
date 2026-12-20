"""Find which shared libraries a set of files expects the system to provide."""

from __future__ import annotations

import errno
import os
import re
import stat
from collections import defaultdict
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from fnmatch import fnmatchcase
from pathlib import Path

from .elf import Elf, ElfError, read_elf
from .opened import names_in_native, names_opened

_GLIBC = {
    "libc.so.6", "libm.so.6", "libdl.so.2", "libpthread.so.0", "librt.so.1", "libutil.so.1",
    "libresolv.so.2", "libanl.so.1", "libmvec.so.1",
}  # fmt: skip

_SYMBOL_VERSION = re.compile(r"(GLIBC|GLIBCXX|CXXABI|GCC)_(\d+(?:\.\d+)+)")
_NAMED_VERSIONS = {"GLIBC_ABI_DT_RELR": "GLIBC_2.36"}  # the release that introduced it

Version = tuple[int, ...]


def parse_version(text: str) -> Version:
    return tuple(int(part) for part in text.split("."))


@dataclass
class ScanResult:
    needs: dict[str, list[Path]] = field(default_factory=dict)
    """Library name -> files that need it, for libraries not found among the scanned files."""
    versions: dict[str, dict[Path, str]] = field(default_factory=dict)
    """GLIBC, GLIBCXX, CXXABI or GCC -> file -> newest version of it that the file needs."""
    opened: dict[str, list[Path]] = field(default_factory=dict)
    """Name -> Python files that open this library by name. It can be optional."""
    scanned: int = 0
    skipped_arch: int = 0
    skipped_libc: int = 0
    unreadable: list[Path] = field(default_factory=list)

    @property
    def wrong_libc(self) -> bool:
        """Every candidate was built for the other C library, so nothing here can run."""
        return self.skipped_libc > 0 and self.scanned == 0


def scan(paths: Iterable[Path], *, arch: str, libc: str, ignore: Sequence[str] = ()) -> ScanResult:
    result = ScanResult()
    queue: list[tuple[Path, Elf, list[Path]]] = []
    bundled: set[str] = set()
    seen: set[Path] = set()

    def load(path: Path, inherited: list[Path]) -> None:
        try:
            elf = read_elf(path)
        except (ElfError, OSError):
            result.unreadable.append(path)
            return
        if elf is None:
            return
        if elf.arch != arch:
            result.skipped_arch += 1
        elif _libc_of(elf) not in (None, libc):
            result.skipped_libc += 1
        else:
            bundled.update({path.name, elf.soname or path.name})
            real = path.resolve()
            # A link only adds a name. Its target counts when it is itself among the files.
            if real not in seen and not path.is_symlink():
                seen.add(real)
                queue.append((path, elf, [*_origin_directories(real, elf), *inherited]))

    opened: dict[str, list[Path]] = defaultdict(list)
    for path in _files(paths, result.unreadable):
        if path.suffix != ".py":
            load(path, [])
        elif not _matches(str(path), ignore):
            try:
                for name in names_opened(path):
                    opened[name].append(path)
            except OSError:
                result.unreadable.append(path)

    result.unreadable = [p for p in result.unreadable if not _matches(str(p), ignore)]

    needs: dict[str, list[Path]] = defaultdict(list)
    for path, elf, directories in queue:  # grows while bundled libraries are followed
        result.scanned += 1
        if _matches(str(path), ignore):
            continue
        if elf.opens:
            try:
                carried = names_in_native(path)
            except OSError:
                result.unreadable.append(path)
                carried = set()
            for name in carried - {*elf.needed, elf.soname, path.name}:
                opened[name].append(path)
        for family, version in _newest_versions(elf).items():
            result.versions.setdefault(family, {})[path] = version
        for library in elf.needed:
            if library in bundled or _is_libc(library) or _matches(library, ignore):
                continue
            found = _locate(library, directories, arch)
            if found:
                bundled.add(library)
                load(found.resolve(), directories)
            else:
                needs[library].append(path)
    if "libstdc++.so.6" in bundled:
        result.versions.pop("GLIBCXX", None)
        result.versions.pop("CXXABI", None)
    if "libgcc_s.so.1" in bundled:
        result.versions.pop("GCC", None)
    result.needs = {
        library: sorted(needs[library]) for library in sorted(needs) if library not in bundled
    }
    stems = {_stem(name) for name in bundled}
    result.opened = {
        name: sorted(opened[name])
        for name in sorted(opened)
        if not (name in bundled or _stem(name) in stems or _is_libc(name) or _matches(name, ignore))
    }
    return result


# auditwheel and delocate bundle libSDL2-2.0.so.0 as libSDL2-2-1667c208.0.so.0.2800.4
_RENAMED = re.compile(r"-[0-9a-f]{8}(?=[.-])")
_VERSION_TAIL = re.compile(r"-\d[\d.]*$")


def _stem(name: str) -> str:
    """libSDL2 for libSDL2-2.0.so.0 and its bundled copy; libdw for libdw.so.1, libdw-0.176.so."""
    return _VERSION_TAIL.sub("", _RENAMED.sub("", name, count=1).partition(".so")[0])


def _newest_versions(elf: Elf) -> dict[str, str]:
    newest: dict[str, str] = {}
    for name in elf.versions:
        match = _SYMBOL_VERSION.fullmatch(_NAMED_VERSIONS.get(name, name))
        if match:
            family, version = match.groups()
            if parse_version(version) > parse_version(newest.get(family, "0")):
                newest[family] = version
    return newest


def find_too_new(
    versions: Mapping[str, Mapping[Path, str]], provided: Mapping[str, str]
) -> dict[str, list[Path]]:
    """Symbol versions, such as GLIBC_2.38, that are newer than what a system provides."""
    too_new: dict[str, list[Path]] = defaultdict(list)
    for family, files in versions.items():
        if family in provided:
            limit = parse_version(provided[family])
            for path, version in files.items():
                if parse_version(version) > limit:
                    too_new[f"{family}_{version}"].append(path)
    return {name: sorted(too_new[name]) for name in sorted(too_new)}


def find_missing(
    needs: Mapping[str, list[Path]], *, arch: str, directories: Sequence[Path]
) -> dict[str, list[Path]]:
    """Keep only the needs this machine cannot satisfy."""
    missing = {}
    for library, files in needs.items():
        if _locate(library, directories, arch):
            continue
        unsatisfied = [f for f in files if not _locate(library, _absolute_directories(f), arch)]
        if unsatisfied:
            missing[library] = unsatisfied
    return missing


def is_installed(library: str, directories: Iterable[Path]) -> bool:
    """Whether code that asks for this library by name would find it, in any version."""
    stem = library.partition(".so")[0]
    return any(next(directory.glob(f"{stem}.so*"), None) for directory in directories)


def _files(paths: Iterable[Path], unreadable: list[Path]) -> Iterator[Path]:
    def report(error: OSError) -> None:
        unreadable.append(Path(error.filename))

    seen: set[Path] = set()
    for root in paths:
        if root.is_dir():
            found: Iterator[Path] = (
                Path(d, name)
                for d, _, names in os.walk(root, onerror=report)
                for name in sorted(names)
            )
        else:
            found = iter((root.resolve(),))  # an explicit link means its target
        for path in found:
            if path not in seen and _has_content(path, unreadable):
                seen.add(path)
                yield path


def _has_content(path: Path, unreadable: list[Path]) -> bool:
    """Tell regular files with content from those that could block whoever opens them."""
    try:
        status = path.stat()
    except (FileNotFoundError, NotADirectoryError):  # dangling link, or deleted meanwhile
        return False
    except OSError as error:
        if error.errno != errno.ELOOP:
            unreadable.append(path)
        return False
    # FIFOs and devices block. So do kernel files such as /proc/kmsg, which claim to be empty.
    return stat.S_ISREG(status.st_mode) and status.st_size > 0


def _locate(library: str, directories: Iterable[Path], arch: str) -> Path | None:
    for directory in directories:
        candidate = directory / library
        try:
            elf = read_elf(candidate) if candidate.is_file() else None
        except (ElfError, OSError):
            continue
        if elf is not None and elf.arch == arch:
            return candidate
    return None


def _origin_directories(path: Path, elf: Elf) -> list[Path]:
    origin = str(path.parent)
    return [
        Path(entry.replace("${ORIGIN}", origin).replace("$ORIGIN", origin))
        for entry in elf.search_path
        if "ORIGIN" in entry
    ]


def _absolute_directories(path: Path) -> list[Path]:
    try:
        elf = read_elf(path)
    except (ElfError, OSError):  # changed since the scan
        return []
    return [Path(entry) for entry in elf.search_path if entry.startswith("/")] if elf else []


def _is_libc(library: str) -> bool:
    return _library_libc(library) is not None


def _libc_of(elf: Elf) -> str | None:
    return next((libc for name in elf.needed if (libc := _library_libc(name))), None)


def _library_libc(library: str) -> str | None:
    if library in _GLIBC or library.startswith(("ld-linux", "ld64.so")):
        return "glibc"
    if library == "libc.so" or library.startswith(("libc.musl-", "ld-musl-")):
        return "musl"
    return None


def _matches(text: str, patterns: Sequence[str]) -> bool:
    return any(fnmatchcase(text, pattern) for pattern in patterns)
