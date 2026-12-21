"""Distro releases, their library -> package maps, and facts about this machine."""

from __future__ import annotations

import functools
import glob
import gzip
import os
import platform
import re
import sys
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass, field
from functools import cached_property
from pathlib import Path

from .elf import ElfError, read_elf
from .scan import parse_version

DATA = Path(__file__).parent / "data"
HEADERS = Path(__file__).parent / "headers.txt.gz"
_NUMBERED = re.compile(r"\d{1,9}(?:\.\d{1,9}){0,5}")  # the version after .so. in libclang.so.21.1

# Words in braces are for unattended use. With -y alone, apt removes conflicting packages.
_INSTALL = {
    "debian": "apt-get install {-y} {--no-remove} --no-install-recommends",
    "ubuntu": "apt-get install {-y} {--no-remove} --no-install-recommends",
    "fedora": "dnf install {-y}",
    "alpine": "apk add --no-cache",
    "arch": "pacman -S {--noconfirm}",
    "rhel": "dnf install {-y}",
    "amazonlinux": "dnf install {-y}",
    "opensuse": "zypper install {-y} --no-recommends",
    "tumbleweed": "zypper install {-y} --no-recommends",
    "wolfi": "apk add --no-cache",
    "void": "xbps-install -S {-y}",
}
# Other names for the same packages: IDs from os-release, and names of container images.
_ALIASES = {
    "rocky": "rhel",
    "rockylinux": "rhel",
    "almalinux": "rhel",
    "centos": "rhel",
    "ol": "rhel",
    "amzn": "amazonlinux",
    "amazon": "amazonlinux",
    "archlinux": "arch",
    "opensuse-leap": "opensuse",
    "opensuse-tumbleweed": "tumbleweed",
    "chainguard": "wolfi",
}
# Derivatives such as Linux Mint have their own version numbers, but name the base they use.
_CODENAMES = {
    "bullseye": "debian:11",
    "bookworm": "debian:12",
    "trixie": "debian:13",
    "focal": "ubuntu:20.04",
    "jammy": "ubuntu:22.04",
    "noble": "ubuntu:24.04",
    "resolute": "ubuntu:26.04",
}
_LIBC_PACKAGES = frozenset({"libc6", "glibc", "musl"})
# What a package name can be, here and in tools/build_index.py. People paste these into root
# shells, so a map that was tampered with must not get anything else through.
PACKAGE = re.compile(r"[A-Za-z0-9][A-Za-z0-9+._-]*(?:@[A-Za-z]+)?")
PACKAGES = re.compile(rf"{PACKAGE.pattern}(?: {PACKAGE.pattern})*")
"""Several, as PyPI has one wheel per CUDA release."""


# The newest CXXABI of libstdc++ and GCC of libgcc_s that come with each GLIBCXX, read from
# libstdc++.so.6 and libgcc_s.so.1 of the release that has it: RHEL 8 (3.4.25), Debian 11 (.28),
# RHEL 9 (.29), Debian 12 (.30), openSUSE 15.6 (.32), Debian 13 (.33), openSUSE 15.6 updates
# (.34), Ubuntu 26.04 (.35), Fedora 44 and Arch (.36). Both come from the same GCC.
SAME_GCC = {
    "3.4.25": ("1.3.11", "7.0.0"),
    "3.4.28": ("1.3.12", "7.0.0"),
    "3.4.29": ("1.3.13", "7.0.0"),
    "3.4.30": ("1.3.13", "12.0.0"),
    "3.4.32": ("1.3.14", "13.0.0"),
    "3.4.33": ("1.3.15", "14.0.0"),
    "3.4.34": ("1.3.15", "14.0.0"),
    "3.4.35": ("1.3.17", "14.0.0"),
    "3.4.36": ("1.3.17", "14.0.0"),
}


def _with_gcc(versions: dict[str, str]) -> dict[str, str]:
    """With the CXXABI and GCC versions of the release's GLIBCXX, when it is one we have read."""
    if same := SAME_GCC.get(versions.get("GLIBCXX", "")):
        return {"CXXABI": same[0], "GCC": same[1]} | versions
    return versions


class UnknownDistro(ValueError):
    pass


class Table(Mapping[str, str]):
    """A map that is searched as text, because parsing it would take far longer."""

    def __init__(
        self, lines: bytes, valid: re.Pattern[str] = PACKAGE, programs: Path | None = None
    ) -> None:
        self._lines = lines
        self._valid = valid
        self._programs_path = programs

    def __getitem__(self, name: str) -> str:
        if name.startswith("bin:") and self._programs_path:
            return self._programs[name]
        key = f"\n{name}\t".encode("utf-8", "surrogateescape")
        start = self._lines.find(key)
        if start < 0 or "\n" in name or "\t" in name:
            raise KeyError(name)
        start += len(key)
        package = self._lines[start : self._lines.index(b"\n", start)].decode(errors="replace")
        if not self._valid.fullmatch(package):
            raise KeyError(name)
        return package

    def starting_with(self, prefix: str) -> list[str]:
        """The names that begin like this, without parsing the others."""
        start = self._lines.find(f"\n{prefix}".encode("utf-8", "surrogateescape"))
        names = []
        while start >= 0 and self._lines.startswith(prefix.encode(), start + 1):
            end = self._lines.index(b"\n", start + 1)
            names.append(self._lines[start + 1 : end].decode(errors="replace").partition("\t")[0])
            start = end
        return [name for name in names if name in self]

    def names_of(self, package: str) -> list[str]:
        """What the package has, without parsing the rest: libraries, or programs if it has none."""
        names = []
        for ending in ("\n", "@"):  # name, or name@repository
            value = f"\t{package}{ending}".encode()
            end = self._lines.find(value)
            while end >= 0:
                start = self._lines.rfind(b"\n", 0, end) + 1
                names.append(self._lines[start:end].decode(errors="replace"))
                end = self._lines.find(value, end + 1)
        return names or (self._programs.names_of(package) if self._programs_path else [])

    @cached_property
    def _programs(self) -> Table:
        """Three times the size of the rest, so read only when a program is missing."""
        assert self._programs_path  # noqa: S101
        if not self._programs_path.exists():
            return Table(b"\n")
        return read_table(self._programs_path, self._valid)[0]

    @cached_property
    def _all(self) -> dict[str, str]:
        pairs = (line.split("\t", 1) for line in self._lines.decode(errors="replace").split("\n"))
        return {
            pair[0]: pair[1] for pair in pairs if len(pair) == 2 and self._valid.fullmatch(pair[1])
        }

    def __iter__(self) -> Iterator[str]:
        return iter(self._all)

    def __len__(self) -> int:
        return len(self._all)


class Port(Mapping[str, str]):
    """A map for another CPU: the few entries that differ from x86-64 first, then the map.

    An entry of "-" is a name this CPU's release does not have.
    """

    def __init__(self, changes: bytes, base: Mapping[str, str]) -> None:
        pairs = (line.split("\t", 1) for line in changes.decode(errors="replace").split("\n"))
        self._changes = {
            pair[0]: pair[1]
            for pair in pairs
            if len(pair) == 2 and (pair[1] == "-" or PACKAGE.fullmatch(pair[1]))
        }
        self._base = base

    def starting_with(self, prefix: str) -> list[str]:
        names = {*names_starting_with(self._base, prefix), *self._changes}
        return [name for name in names if name.startswith(prefix) and name in self]

    def names_of(self, package: str) -> list[str]:
        names = {*names_of(self._base, package), *self._changes}
        return [name for name in names if self.get(name, "").partition("@")[0] == package]

    def __getitem__(self, name: str) -> str:
        package = self._changes.get(name)
        if package == "-":
            raise KeyError(name)
        return package or self._base[name]

    def __iter__(self) -> Iterator[str]:
        yield from (name for name in self._base if name not in self._changes)
        yield from (name for name, package in self._changes.items() if package != "-")

    def __len__(self) -> int:
        return sum(1 for _ in self)


def names_starting_with(packages: Mapping[str, str], prefix: str) -> list[str]:
    if isinstance(packages, Table | Port):
        return packages.starting_with(prefix)
    return [name for name in packages if name.startswith(prefix)]


def names_of(packages: Mapping[str, str], package: str) -> list[str]:
    if isinstance(packages, Table | Port):
        return packages.names_of(package)
    return [name for name, found in packages.items() if found.partition("@")[0] == package]


@dataclass(frozen=True)
class Distro:
    id: str
    packages: Mapping[str, str]
    versions: Mapping[str, str] = field(default_factory=dict)
    """Newest GLIBC, GLIBCXX, CXXABI and GCC symbol versions, as {"GLIBC": "2.36"}."""

    @property
    def name(self) -> str:
        return self.id.partition(":")[0]

    @property
    def libc(self) -> str:
        return "musl" if self.name == "alpine" else "glibc"

    def is_libc_package(self, library: str) -> bool:
        return self.packages.get(library) in _LIBC_PACKAGES

    def package(self, library: str) -> str | None:
        """The package to install, without the repository it comes from."""
        package = self.packages.get(library)
        return package.partition("@")[0] if package else None

    def files_of(self, package: str) -> tuple[str, ...]:
        """The libraries, headers and modules of a package, or its programs if it has none."""
        return tuple(names_of(self.packages, package))

    def library_named(self, name: str) -> str | None:
        """libcairo.so.2 if that is packaged. For cairo, the newest libcairo.so.N."""
        if ".so." in name:
            return name if name in self.packages else None
        prefix = f"lib{name}.so."
        versions = [
            library.removeprefix(prefix) for library in names_starting_with(self.packages, prefix)
        ]
        numbered = [version for version in versions if _NUMBERED.fullmatch(version)]
        newest = max(numbered, key=lambda v: [int(part) for part in v.split(".")], default=None)
        return f"{prefix}{newest}" if newest else None

    def install_command(self, packages: Iterable[str], *, unattended: bool) -> str:
        """Without `unattended` the package manager asks first. Packages can be name@repository."""
        words = _INSTALL[self.name].split()
        if not unattended:
            words = [word for word in words if not word.startswith("{")]
        command = [word.strip("{}") for word in words]
        names = sorted({package.partition("@")[0] for package in packages})
        repositories = {package.partition("@")[2] for package in packages} - {""}
        if not repositories:
            return " ".join([*command, *names])
        # EPEL packages expect this one to be enabled too. It was renamed after RHEL 8.
        builder = "powertools" if self.id == "rhel:8" else "crb"
        steps = [[*command, f"--enablerepo={builder}", *names]]
        if "EPEL" in repositories:
            steps.insert(0, [*command, "epel-release"])
        return " && ".join(" ".join(step) for step in steps)


def supported() -> list[str]:
    names = (path.name.removesuffix(".txt.gz") for path in DATA.glob("*.txt.gz"))
    return sorted((name.replace("-", ":", 1) for name in names), key=_sort_key)


@functools.lru_cache(maxsize=1)
def machine_arch() -> str:
    return host_arch()


def _name_and_version(wanted: str) -> tuple[str, str]:
    """("ubuntu", "24.04") for "Ubuntu 24.04 LTS", ubuntu-24.04, noble or ubuntu:noble."""
    text = wanted[:80].lower().replace("gnu/linux", "").replace(" linux", "").strip()
    name, colon, version = text.partition(":")
    if not colon and (parts := re.fullmatch(r"([a-z][a-z /-]*?)[ _-]*v?(\d[\d.]*)(?: lts)?", text)):
        name, version = parts.groups()
    name = re.sub(r"[ /]+", "-", name)
    name = _ALIASES.get(name, name)
    version = version.partition("-")[0]  # an image tag, trixie-slim
    release = _CODENAMES.get(version or name, "")
    if release and (not version or release.startswith(f"{name}:")):
        name, _, version = release.partition(":")
    return name, "" if version == "latest" else version


def find_distro(wanted: str, arch: str | None = None) -> Distro:
    """Accept "debian:13", a point release such as "debian:13.2", or "debian" for the newest.

    The map is for `arch`, this machine's CPU by default, where the release has a port for it.
    """
    name, version = _name_and_version(wanted)
    for candidate in reversed(supported()):
        candidate_name, _, release = candidate.partition(":")
        if name == candidate_name and (
            not version or version == release or version.startswith(release + ".")
        ):
            file = f"{candidate.replace(':', '-')}.txt.gz"
            programs = DATA / "programs" / file
            changed = (DATA / file).stat().st_mtime_ns
            table, versions = _read_map(DATA / file, programs, changed)
            cpu = arch or machine_arch()
            port = DATA / cpu / file
            if re.fullmatch(r"\w+", cpu) and port.is_file():
                changes = gzip.decompress(port.read_bytes()).partition(b"\n")[2]
                return Distro(candidate, Port(changes, table), versions)
            return Distro(candidate, table, versions)
    raise UnknownDistro(f"unknown distro {wanted!r}, choose from: {', '.join(supported())}")


def read_table(
    path: Path, valid: re.Pattern[str] = PACKAGE, *, programs: Path | None = None
) -> tuple[Table, dict[str, str]]:
    """With `programs`, the file of bin: names, read the first time one is looked up."""
    header, _, lines = gzip.decompress(path.read_bytes()).partition(b"\n")
    table = Table(b"\n" + lines, valid, programs)
    return table, dict(item.split("=") for item in header.decode().split())


@functools.cache
def _read_map(path: Path, programs: Path, changed: int) -> tuple[Table, dict[str, str]]:
    """Once per process, as one missing library is looked up in every release."""
    table, versions = read_table(path, programs=programs)
    return table, _with_gcc(versions)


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
        name = _ALIASES.get(name, name)
        if name in releases:  # rolling release
            return name
        if any(version == r or version.startswith(r + ".") for r in _versions(name, releases)):
            return f"{name}:{version}"
    codenames = (fields.get(f"{base}_CODENAME", "") for base in ("UBUNTU", "DEBIAN"))
    return next((_CODENAMES[code] for code in codenames if code in _CODENAMES), None)


def host_versions(directories: Iterable[Path]) -> dict[str, str]:
    """The newest GLIBC, GLIBCXX, CXXABI and GCC symbol versions this machine's libraries define.

    Read from the files, because RHEL 9 calls itself glibc 2.34 and also has GLIBC_2.35.
    """
    versions: dict[str, str] = {}
    for directory in directories:
        for family, library in (
            ("GLIBC", "libc.so.6"),
            ("GLIBCXX", "libstdc++.so.6"),
            ("CXXABI", "libstdc++.so.6"),
            ("GCC", "libgcc_s.so.1"),
        ):
            if family not in versions:
                names = rf"\0{family}_(\d+(?:\.\d+)+)(?=\0)".encode()
                try:
                    found = re.findall(names, (directory / library).read_bytes())
                except OSError:
                    continue
                if found:
                    versions[family] = max((v.decode() for v in found), key=parse_version)
    return versions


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
