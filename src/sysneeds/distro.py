"""Distro releases, their library -> package maps, and facts about this machine."""

from __future__ import annotations

import glob
import gzip
import json
import os
import platform
import sys
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path

from .elf import ElfError, read_elf

DATA = Path(__file__).parent / "data"

# Words in braces are for unattended use. With -y alone, apt removes conflicting packages.
_INSTALL = {
    "debian": "apt-get install {-y} {--no-remove} --no-install-recommends",
    "ubuntu": "apt-get install {-y} {--no-remove} --no-install-recommends",
    "fedora": "dnf install {-y}",
    "alpine": "apk add --no-cache",
    "arch": "pacman -S {--noconfirm}",
}
_LIBC_PACKAGES = frozenset({"libc6", "glibc", "musl"})


class UnknownDistro(ValueError):
    pass


@dataclass(frozen=True)
class Distro:
    id: str
    packages: Mapping[str, str]

    @property
    def name(self) -> str:
        return self.id.partition(":")[0]

    @property
    def libc(self) -> str:
        return "musl" if self.name == "alpine" else "glibc"

    def is_libc_package(self, library: str) -> bool:
        return self.packages.get(library) in _LIBC_PACKAGES

    def install_command(self, packages: Iterable[str], *, unattended: bool) -> str:
        """Without `unattended` the package manager asks first."""
        words = _INSTALL[self.name].split()
        if not unattended:
            words = [word for word in words if not word.startswith("{")]
        return " ".join([*(word.strip("{}") for word in words), *sorted(packages)])


def supported() -> list[str]:
    names = (path.name.removesuffix(".json.gz") for path in DATA.glob("*.json.gz"))
    return sorted((name.replace("-", ":", 1) for name in names), key=_sort_key)


def find_distro(wanted: str) -> Distro:
    """Accept "debian:13", a point release such as "debian:13.2", or "debian" for the newest."""
    name, _, version = wanted.partition(":")
    for candidate in reversed(supported()):
        candidate_name, _, release = candidate.partition(":")
        if name == candidate_name and (
            not version or version == release or version.startswith(release + ".")
        ):
            path = DATA / f"{candidate.replace(':', '-')}.json.gz"
            return Distro(candidate, json.loads(gzip.decompress(path.read_bytes())))
    raise UnknownDistro(f"unknown distro {wanted!r}, choose from: {', '.join(supported())}")


def _sort_key(distro: str) -> tuple[str, list[int]]:
    name, _, version = distro.partition(":")
    return name, [int(part) for part in version.split(".") if part]


def host_arch() -> str:
    """The CPU programs here are built for, which in a 32-bit container is not the kernel's."""
    try:
        elf = read_elf(Path(sys.executable))
    except (ElfError, OSError):
        elf = None
    return elf.arch if elf else platform.machine()


def host_distro_id(path: Path = Path("/etc/os-release")) -> str | None:
    pairs = (line.partition("=") for line in _read_lines(path))
    fields = {key: value.strip("\"'") for key, _, value in pairs}
    version = fields.get("VERSION_ID", "")
    releases = supported()
    for name in [fields.get("ID", ""), *fields.get("ID_LIKE", "").split()]:
        if name in releases:  # rolling release
            return name
        if any(version == r or version.startswith(r + ".") for r in _versions(name, releases)):
            return f"{name}:{version}"
    return None


def _versions(name: str, releases: list[str]) -> list[str]:
    return [r.partition(":")[2] for r in releases if r.startswith(name + ":")]


def library_directories(
    etc: Path = Path("/etc"), environ: Mapping[str, str] = os.environ
) -> list[Path]:
    """Directories the dynamic loader searches, in order, for both glibc and musl."""
    directories = [d for d in environ.get("LD_LIBRARY_PATH", "").split(":") if d]
    for musl_path in sorted(etc.glob("ld-musl-*.path")):
        directories += [d for line in _read_lines(musl_path) for d in line.split(":") if d]
    directories += _ld_so_conf(etc / "ld.so.conf", set())
    directories += ["/lib64", "/usr/lib64", "/lib", "/usr/lib", "/usr/local/lib"]
    multiarch = f"{platform.machine()}-linux-gnu"
    directories += [f"/lib/{multiarch}", f"/usr/lib/{multiarch}"]
    return [Path(d) for d in dict.fromkeys(directories)]


def _read_lines(path: Path) -> list[str]:
    """A missing, forbidden or badly encoded system file must not stop the scan."""
    try:
        return path.read_text(encoding="utf-8", errors="surrogateescape").splitlines()
    except OSError:
        return []


def _ld_so_conf(path: Path, seen: set[Path]) -> list[str]:
    if path in seen:
        return []
    seen.add(path)
    directories = []
    for raw in _read_lines(path):
        line = raw.partition("#")[0].strip()
        if line.startswith("include"):
            for pattern in line.split()[1:]:
                for included in sorted(glob.glob(str(path.parent / pattern))):
                    directories += _ld_so_conf(Path(included), seen)
        elif line:
            directories.append(line)
    return directories
