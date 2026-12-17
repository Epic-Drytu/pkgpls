"""Answer a question for every distro at once."""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path

from .distro import Distro
from .scan import ScanResult, find_too_new, parse_version, scan

# A name after a slash is the file that failed to load, not the library it lacks.
_LIBRARY = re.compile(r"(?<![\w./+-])[\w+-][\w.+-]*\.so(?:\.\w+)*")
_VERSION = re.compile(r"(?<!\w)(GLIBC|GLIBCXX)_(\d+(?:\.\d+)+)")


@dataclass(frozen=True)
class Verdict:
    distro: Distro
    packages: list[str]
    unpackaged: list[str]
    obstacle: str | None = None
    """Why the files cannot run there, whatever is installed."""


def names_in(text: str) -> list[str]:
    """Libraries and symbol versions mentioned in an error message."""
    found = [match[0] for match in (*_LIBRARY.finditer(text), *_VERSION.finditer(text))]
    return list(dict.fromkeys(found))


def provider(name: str, distro: Distro) -> str | None:
    """The package with this library. For GLIBC_2.38, the version the distro has if enough."""
    family, _, version = name.partition("_")
    if family in ("GLIBC", "GLIBCXX") and _VERSION.fullmatch(name):
        offered = distro.versions.get(family)
        enough = offered and parse_version(offered) >= parse_version(version)
        return f"{family} {offered}" if enough else None
    return distro.packages.get(name)


def survey(
    paths: Sequence[Path], distros: Iterable[Distro], *, arch: str, ignore: Sequence[str]
) -> tuple[dict[str, ScanResult], list[Verdict]]:
    results = {libc: scan(paths, arch=arch, libc=libc, ignore=ignore) for libc in ("glibc", "musl")}
    return results, [_judge(results[distro.libc], distro) for distro in distros]


def _judge(result: ScanResult, distro: Distro) -> Verdict:
    if result.wrong_libc:
        other = "musl" if distro.libc == "glibc" else "glibc"
        return Verdict(distro, [], [], f"built for {other}")
    needs = [library for library in result.needs if not distro.is_libc_package(library)]
    too_new = find_too_new(result.versions, distro.versions)
    obstacle = None
    if too_new:
        newest = max(too_new, key=lambda name: parse_version(name.partition("_")[2]))
        family = newest.partition("_")[0]
        obstacle = f"needs {newest}, has {distro.versions[family]}"
    return Verdict(
        distro,
        packages=sorted({distro.packages[lib] for lib in needs if lib in distro.packages}),
        unpackaged=[library for library in needs if library not in distro.packages],
        obstacle=obstacle,
    )
