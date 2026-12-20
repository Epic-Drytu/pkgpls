"""Build the library -> package maps shipped in src/pkgpls/data from official distro indexes."""

from __future__ import annotations

import argparse
import functools
import gzip
import io
import json
import lzma
import plistlib
import re
import struct
import subprocess
import tarfile
import urllib.error
import urllib.request
from collections import defaultdict
from collections.abc import Callable, Iterable, Iterator, Mapping
from pathlib import Path
from types import MappingProxyType
from typing import IO, Any
from xml.etree import ElementTree

import tomllib

from pkgpls.distro import PACKAGE, read_table
from pkgpls.survey import DRIVER_LIBRARY

TOOLS = Path(__file__).parent
DATA = TOOLS.parent / "src" / "pkgpls" / "data"
MINIMUM_LIBRARIES = 1000
# NVIDIA publishes the CUDA libraries on PyPI. CUDA 13 dropped the suffix from the names.
PYPI = "https://pypi.org/pypi/{}/json"
PYPI_MAP = DATA.parent / "pypi.txt.gz"
NVIDIA_WHEELS = [
    f"nvidia-{name}{suffix}"
    for suffix in ("-cu11", "-cu12", "-cu13", "")
    for name in (
        "cuda-runtime",
        "cublas",
        "cudnn",
        "cufft",
        "curand",
        "cusolver",
        "cusparse",
        "cusparselt",
        "nccl",
        "cuda-nvrtc",
        "nvjitlink",
        "cuda-cupti",
        "nvtx",
        "cufile",
        "npp",
        "nvjpeg",
        "cuda-nvcc",
    )
]
# Debian has the most packages with headers, and their pkg-config modules exist elsewhere too.
HEADERS_INDEX = "https://deb.debian.org/debian/dists/trixie/main/Contents-{}.gz"

# (library, package). Other things a package can provide have a prefix: GLIBC_2.41 is a symbol
# version and pc:cairo is a pkg-config module. The package may name its repository: libzmq@EPEL.
Pairs = Iterator[tuple[str, str]]

_LIBRARY = re.compile(r"[^/\s]+\.so(?:\.[^/\s]+)?")
# Debian and Ubuntu keep libraries in a directory named for the CPU
_MULTIARCH = r"(?:(?:x86_64|aarch64)-linux-gnu/)?"
_DEBIAN_LINE = re.compile(
    r"(?:usr/)?lib(?:64)?/" + _MULTIARCH + "(" + _LIBRARY.pattern + r")\s+(\S+)"
)
_ARCH_FILE = re.compile(r"usr/lib/(" + _LIBRARY.pattern + ")")
_RPM_PROVIDE = re.compile(r"(" + _LIBRARY.pattern + r")\(\)\(64bit\)")
_RPM_VERSION = re.compile(r"lib(?:c|stdc\+\+)\.so\.6\((GLIBC(?:XX)?_[\d.]+)\)\(64bit\)")
_RELEASE = re.compile(r"\d+\.\d+")
_PC_NAME = r"[\w.+-]+"
_PC_FILE = re.compile(
    r"usr/(?:lib|lib64|share)/" + _MULTIARCH + "pkgconfig/(" + _PC_NAME + r")\.pc"
)
_RPM_PC = re.compile(r"pkgconfig\((" + _PC_NAME + r")\)")
# Driver libraries must match the kernel driver, so one fixed version can break the display.
UNWANTED = re.compile(r"(?:lib)?nvidia-.+-\d{3}(?:-server)?")
# openSUSE's 32-bit packages claim the same pkg-config modules as the normal ones, and its -mini
# packages are cut down to build the distro itself: systemd-mini conflicts with systemd.
_RPM_UNWANTED = re.compile(r".+-(?:32bit|mini)")
_HEADER = re.compile(r"usr/include/" + _MULTIARCH + r"(\S+\.(?:h|hh|hpp|hxx))")
# CMake's find_package(Name) looks for NameConfig.cmake or name-config.cmake.
_CMAKE = re.compile(
    r"usr/(?:lib/" + _MULTIARCH + "|share/(?:[^/]+/)?)cmake/(?:[^/]+/)*"
    r"([^/]+?)(?:-config|Config)\.cmake"
)
_LINK = re.compile(r"usr/lib/" + _MULTIARCH + r"lib([^/\s]+)\.so")
# Programs that build scripts call to find a library: gsl-config, mysql_config
_CONFIG = re.compile(r"usr/bin/([\w.+-]+[-_]config)")
# Programs, as bin:protoc. Debian still lists some under /bin.
_PROGRAM = re.compile(r"(?:usr/)?s?bin/([^/\s]+)")
# Header packages that every distro has, but that come without a pkg-config module.
PSEUDO_MODULES = {"libc6-dev": "libc", "linux-libc-dev": "linux"}
_WHEEL_LIBRARY = re.compile(r"\.so(?:\.\d+)*$")
_DEV_SUFFIXES = ("-dev", "-devel", "-dbg", "-debug", "-static")


def parse_debian(source: IO[bytes]) -> Pairs:
    with gzip.open(source, "rt", encoding="utf-8") as lines:
        for line in lines:
            match = _DEBIAN_LINE.fullmatch(line.strip())
            if match:
                library, owners = match.groups()
            else:
                path, _, owners = line.strip().rpartition(" ")
                if module := _PC_FILE.fullmatch(path.strip()):
                    library = f"pc:{module[1]}"
                elif program := _PROGRAM.fullmatch(path.strip()):
                    library = f"bin:{program[1]}"
                else:
                    continue
            for owner in owners.split(","):
                package = owner.rsplit("/", 1)[-1]
                if not (library.endswith(".so") and package.endswith("-dev")):
                    yield library, package


def parse_rpm(source: IO[bytes], arch: str = "x86_64") -> Pairs:
    common = "{http://linux.duke.edu/metadata/common}"
    rpm = "{http://linux.duke.edu/metadata/rpm}"
    # The index comes from the distro over HTTPS, and expat does not fetch external entities.
    for _, package in ElementTree.iterparse(source):  # noqa: S314
        if package.tag != common + "package":
            continue
        name = package.findtext(common + "name", "")
        # openSUSE Leap has one repository for every CPU
        if _RPM_UNWANTED.fullmatch(name) or package.findtext(common + "arch") not in (
            None,
            arch,
            "noarch",
        ):
            package.clear()
            continue
        for entry in package.iterfind(f"{common}format/{rpm}provides/{rpm}entry"):
            provide = entry.get("name", "")
            match = _RPM_PROVIDE.fullmatch(provide) or _RPM_VERSION.fullmatch(provide)
            module = _RPM_PC.fullmatch(provide)
            if match:
                yield match[1], name
            elif module:
                yield f"pc:{module[1]}", name
        for file in package.iterfind(f"{common}format/{common}file"):
            program = None if file.get("type") else _PROGRAM.fullmatch((file.text or "")[1:])
            if program:
                yield f"bin:{program[1]}", name
        package.clear()


def parse_apk(source: IO[bytes]) -> Pairs:
    with tarfile.open(fileobj=source, mode="r:gz") as tar:
        index = tar.extractfile("APKINDEX")
        assert index is not None  # noqa: S101
        # Wolfi keeps every old build in its index, so only the latest of each package counts.
        latest: dict[str, dict[str, str]] = {}
        for block in index.read().decode().split("\n\n"):
            fields = dict(line.split(":", 1) for line in block.splitlines() if ":" in line)
            name = fields.get("P")
            if name and int(fields.get("t", 0)) >= int(latest.get(name, {}).get("t", 0)):
                latest[name] = fields
    for package, fields in latest.items():
        if package == "glibc":
            yield _glibc(fields["V"]), package
        for provide in fields.get("p", "").split():
            kind, _, library = provide.partition(":")
            name = library.split("=", 1)[0]
            # Names such as dotnet10:libclrjit.so are private to a package.
            if kind in ("so", "so-ver") and ":" not in name:
                yield name, package
            elif kind == "pc":
                yield provide.split("=", 1)[0], package
            elif kind == "cmd":
                yield f"bin:{name}", package


def parse_xbps(source: IO[bytes]) -> Pairs:
    with tarfile.open(fileobj=io.BytesIO(_unzstd(source.read()))) as tar:
        index = tar.extractfile("index.plist")
        assert index is not None  # noqa: S101
        for package, fields in plistlib.load(index).items():
            if package == "glibc":
                yield _glibc(fields["pkgver"].removeprefix("glibc-")), package
            for library in fields.get("shlib-provides", []):
                yield library, package
            for provide in fields.get("provides", []):
                if provide.startswith("pc:"):
                    yield provide.rpartition("-")[0], package


def parse_arch(source: IO[bytes]) -> Pairs:
    names: dict[str, str] = {}
    libraries: dict[str, list[str]] = defaultdict(list)
    with tarfile.open(fileobj=source, mode="r:gz") as tar:
        for member in tar:
            directory, _, kind = member.name.rpartition("/")
            file = tar.extractfile(member) if member.isfile() else None
            if file is None:
                continue
            lines = file.read().decode().splitlines()
            if kind == "desc":
                name = names[directory] = lines[lines.index("%NAME%") + 1]
                if name == "glibc":
                    yield _glibc(lines[lines.index("%VERSION%") + 1]), name
            elif kind == "files":
                matches = map(_ARCH_FILE.fullmatch, lines)
                libraries[directory] += [match[1] for match in matches if match]
                modules = map(_PC_FILE.fullmatch, lines)
                libraries[directory] += [f"pc:{match[1]}" for match in modules if match]
                programs = map(_PROGRAM.fullmatch, lines)
                libraries[directory] += [f"bin:{match[1]}" for match in programs if match]
    for directory, found in libraries.items():
        for library in found:
            yield library, names[directory]


PARSERS: dict[str, Callable[[IO[bytes]], Pairs]] = {
    "debian": parse_debian,
    "rpm": parse_rpm,
    "apk": parse_apk,
    "xbps": parse_xbps,
    "arch": parse_arch,
}


def build(
    pairs: Iterable[tuple[str, str]],
    overrides: Mapping[str, str],
    fallbacks: Mapping[str, str] = MappingProxyType({}),
) -> dict[str, str]:
    """Overrides replace what the index says. Fallbacks only fill what it does not."""
    owners: dict[str, set[str]] = defaultdict(set)
    for library, package in pairs:
        if not UNWANTED.fullmatch(package) and not DRIVER_LIBRARY.fullmatch(library):
            owners[library].add(package)
    index = {
        library: min(packages, key=lambda package: _rank(library, package))
        for library, packages in owners.items()
    }
    index = {**fallbacks, **index, **overrides}
    for package in index.values():
        # Users paste these names into a root shell.
        if not PACKAGE.fullmatch(package):
            raise SystemExit(f"invalid package name: {package!r}")
    return index


def build_headers(contents: Iterable[str], overrides: Mapping[str, str]) -> dict[str, str]:
    """Map what a compiler asks for to pkg-config modules, as those have the same name everywhere.

    The keys are headers (zlib.h), directories with one owner (openssl/), libraries (-lz) and
    CMake packages (cmake:zlib).
    """
    headers: dict[str, set[str]] = defaultdict(set)
    modules: dict[str, list[str]] = defaultdict(list)
    for line in contents:
        path, _, owners = line.strip().rpartition(" ")
        package = owners.partition(",")[0].rpartition("/")[2]
        path = path.strip()
        if module := _PC_FILE.fullmatch(path):
            modules[package].append(module[1])
        elif match := _HEADER.fullmatch(path) or _LINK.fullmatch(path):
            headers[package].add(f"-l{match[1]}" if match.re is _LINK else match[1])
        elif match := _CMAKE.fullmatch(path):
            headers[package].add(f"cmake:{match[1].lower()}")
        elif match := _CONFIG.fullmatch(path):
            headers[package].add(match[1])

    # Headers are often included relative to a directory below /usr/include, as with
    # <glib.h> from glib-2.0/glib.h. Those names only count when nothing has them directly.
    direct: dict[str, set[str]] = defaultdict(set)
    below: dict[str, set[str]] = defaultdict(set)
    for package, names in headers.items():
        # Without a module, a package only keeps others from claiming the name.
        owner = PSEUDO_MODULES.get(package, "")
        if package in modules:
            owner = _main_module(package, modules[package])
        for name in names:
            for prefix in _prefixes(name):
                direct[prefix].add(owner)
            inner = name.partition("/")[2]
            for prefix in _prefixes(inner) if inner else ():
                if _related(prefix.partition("/")[0].partition(".")[0], owner):
                    below[prefix].add(owner)
    index = dict(overrides)
    for name in sorted(direct.keys() | below.keys(), key=lambda name: len(_prefixes(name))):
        # A wrong answer costs more than none, so names that several packages use are left out.
        candidates = direct.get(name) or below[name]
        known = any(prefix in index for prefix in _prefixes(name))
        if len(candidates) == 1 and "" not in candidates and not known:
            index[name] = next(iter(candidates))
    return index


def _prefixes(name: str) -> list[str]:
    """a/b/c.h -> a/, a/b/, a/b/c.h"""
    parts = re.findall(r"[^/]+/?", name)
    return ["".join(parts[: end + 1]) for end in range(len(parts))]


def _plain(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower().removeprefix("lib"))


def _related(one: str, other: str) -> bool:
    a, b = _plain(one), _plain(other)
    return bool(a and b) and (a.startswith(b) or b.startswith(a))


def _main_module(package: str, modules: Iterable[str]) -> str:
    own = package.removesuffix("-dev")
    return min(modules, key=lambda module: (not _related(own, module), len(module), module))


def _rank(library: str, package: str) -> tuple[bool, bool, bool, int, str, list[int]]:
    """Order candidate packages, most likely to be the library's own package first."""
    package = package.partition("@")[0]
    if library.startswith("bin:"):
        stem, version = library[4:], ""
    else:
        stem, _, version = library.removeprefix("pc:").partition(".so")
    expected = re.sub(r"[^a-z0-9]", "", (stem + version.split(".")[1] if version else stem).lower())
    plain = re.sub(r"[^a-z0-9]", "", package.lower())
    return (
        package.endswith(_DEV_SUFFIXES),
        not plain.startswith((expected, f"lib{expected}") if library[:3] == "pc:" else expected),
        not package.endswith(("-libs", "-lib")),
        len(package),
        # Of packages that differ only in a number, such as libpq-16 and libpq-17, the newest.
        re.sub(r"\d+", "0", package),
        [-int(number) for number in re.findall(r"\d+", package)],
    )


def ensure_plausible(distro: str, index: Mapping[str, str]) -> None:
    if len(index) < MINIMUM_LIBRARIES:
        raise SystemExit(f"{distro}: only {len(index)} libraries found, refusing to write")


def split_versions(
    index: Mapping[str, str], known: Mapping[str, str]
) -> tuple[dict[str, str], dict[str, str]]:
    """Separate the newest GLIBC and GLIBCXX symbol versions from the libraries."""
    packages = {}
    found: dict[str, list[str]] = {"GLIBC": [], "GLIBCXX": []}
    for name, package in index.items():
        family, _, version = name.partition("_")
        if family in found:
            found[family].append(version)
        else:
            packages[name] = package
        # libstdc++.so.6.0.33 is the release that brought GLIBCXX_3.4.33.
        if name.startswith("libstdc++.so.6.0."):
            found["GLIBCXX"].append("3.4." + name.rpartition(".")[2])

    def order(version: str) -> list[int]:
        return [int(part) for part in version.split(".")]

    versions = {family: max(values, key=order) for family, values in found.items() if values}
    return versions | dict(known), packages


def _glibc(version: str) -> str:
    match = _RELEASE.match(version)
    if not match:
        raise SystemExit(f"unexpected glibc version: {version}")
    return f"GLIBC_{match[0]}"


def write(path: Path, versions: Mapping[str, str], names: Mapping[str, str]) -> None:
    """Sorted lines that can be searched without parsing the file, see distro.Table."""
    header = " ".join(f"{family}={version}" for family, version in sorted(versions.items()))
    lines = [f"{name}\t{package}" for name, package in sorted(names.items())]
    text = "\n".join([header, *lines, ""])
    path.write_bytes(gzip.compress(text.encode(), compresslevel=9, mtime=0))


def _download(url: str, byte_range: str | None = None) -> bytes:
    if not url.startswith("https://"):
        raise SystemExit(f"refusing insecure index URL: {url}")
    headers = {"Range": f"bytes={byte_range}"} if byte_range else {}
    request = urllib.request.Request(url, headers=headers)  # noqa: S310
    with urllib.request.urlopen(request, timeout=120) as response:  # noqa: S310
        data: bytes = response.read()
    return data


def _open_rpm(base: str) -> IO[bytes]:
    if base.endswith("mirror.list"):
        base = _download(base).decode().split()[0].rstrip("/")
    repomd = _download(f"{base}/repodata/repomd.xml").decode()
    match = re.search(r"repodata/(?:[0-9a-f]+-)?primary\.xml\.(zst|gz|xz)", repomd)
    if not match:
        raise SystemExit(f"no primary index in {base}")
    data = _download(f"{base}/{match[0]}")
    unpack = {"zst": _unzstd, "gz": gzip.decompress, "xz": lzma.decompress}[match[1]]
    return io.BytesIO(unpack(data))


def _unzstd(data: bytes) -> bytes:
    command = ["zstd", "-dc"]
    return subprocess.run(command, input=data, stdout=subprocess.PIPE, check=True).stdout  # noqa: S603


def read_pairs(distro: Mapping[str, Any], arch: str = "x86_64") -> list[tuple[str, str]]:
    pairs: list[tuple[str, str]] = []
    published: set[str] = set()
    parse = PARSERS[distro["format"]]
    if distro["format"] == "rpm" and arch != "x86_64":
        parse = functools.partial(parse_rpm, arch=arch)
    for url in distro["urls"]:
        is_rpm = distro["format"] == "rpm"
        source = _open_rpm(url) if is_rpm else io.BytesIO(_download(url))
        pairs += parse(source)
        for component in distro.get("components", []):
            packages = (
                f"{url.rpartition('/')[0]}/{component}/binary-{_DEBIAN_ARCH[arch]}/Packages.gz"
            )
            text = gzip.decompress(_download(packages)).decode()
            published |= set(re.findall(r"^Package: (\S+)$", text, re.MULTILINE))
    for repository, urls in distro.get("extra", {}).items():
        have = {library for library, _ in pairs}
        for url in urls:
            extra = parse(_open_rpm(url))
            pairs += [(lib, f"{pkg}@{repository}") for lib, pkg in extra if lib not in have]
    if published:
        pairs = [(library, package) for library, package in pairs if package in published]
    return pairs


_DEBIAN_ARCH = {"x86_64": "amd64", "aarch64": "arm64"}
# The same index for another CPU: (old, new) replacements in its URLs. Arch Linux has no aarch64.
_ARCH_URLS = {
    "aarch64": [
        ("://archive.ubuntu.com/ubuntu/", "://ports.ubuntu.com/ubuntu-ports/"),
        ("/Contents-amd64.gz", "/Contents-arm64.gz"),
        ("/x86_64-repodata", "/aarch64/aarch64-repodata"),
        ("/x86_64/", "/aarch64/"),
        ("/x86_64", "/aarch64"),
        (
            "://download.opensuse.org/tumbleweed/",
            "://download.opensuse.org/ports/aarch64/tumbleweed/",
        ),
    ]
}
_NO_PORT = {"aarch64": {"arch"}}


def for_arch(distro: Mapping[str, Any], arch: str) -> dict[str, Any] | None:
    """The distro entry with the index URLs of another CPU, or None if it has no port."""
    if distro["id"].partition(":")[0] in _NO_PORT.get(arch, set()):
        return None

    def move(url: str) -> str:
        for old, new in _ARCH_URLS[arch]:
            if old in url:
                url = url.replace(old, new, 1)
                if old.startswith("/x86_64"):
                    break
        return url

    extra = {name: [move(url) for url in urls] for name, urls in distro.get("extra", {}).items()}
    return {**distro, "urls": [move(url) for url in distro["urls"]], "extra": extra}


def differences(base: Mapping[str, str], other: Mapping[str, str]) -> dict[str, str]:
    """What another CPU's map changes: new or different entries, and "-" for those it lacks."""
    changed = {name: package for name, package in other.items() if base.get(name) != package}
    return changed | {name: "-" for name in base if name not in other}


def main() -> None:
    distros = tomllib.loads((TOOLS / "distros.toml").read_text())["distro"]
    overrides = tomllib.loads((TOOLS / "overrides.toml").read_text())
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ids", nargs="*", help="distros to rebuild (default: all)")
    parser.add_argument(
        "--arch", default="x86_64", choices=["x86_64", *_ARCH_URLS], help="CPU of the indexes"
    )
    arguments = parser.parse_args()
    wanted, arch = arguments.ids, arguments.arch
    unknown = set(wanted) - {distro["id"] for distro in distros}
    if unknown:
        parser.error(f"not in distros.toml: {', '.join(sorted(unknown))}")

    DATA.mkdir(exist_ok=True)
    if not wanted and arch == "x86_64":
        write_headers()
        write_pypi()
    for distro in distros:
        name: str = distro["id"]
        if wanted and name not in wanted:
            continue
        own: dict[str, Any] = {"fallback": {}}
        for key in (name.partition(":")[0], name):
            entries = overrides.get(key, {})
            own = own | entries | {"fallback": own["fallback"] | entries.get("fallback", {})}
        path = DATA / f"{name.replace(':', '-')}.txt.gz"
        if arch != "x86_64":
            if moved := for_arch(distro, arch):
                write_port(moved, arch, own, path)
            continue
        index = build(read_pairs(distro), fallbacks=own.pop("fallback"), overrides=own)
        versions, packages = split_versions(index, distro.get("versions", {}))
        programs = {key: package for key, package in packages.items() if key.startswith("bin:")}
        packages = {key: package for key, package in packages.items() if key not in programs}
        ensure_plausible(name, packages)
        write(path, versions, packages)
        (DATA / "programs").mkdir(exist_ok=True)
        write(DATA / "programs" / path.name, {}, programs)
        size = path.stat().st_size // 1024
        print(
            f"{name}: {len(packages)} libraries, {len(programs)} programs, {versions}, {size} KiB"
        )


def write_port(distro: Mapping[str, Any], arch: str, own: dict[str, Any], base: Path) -> None:
    """DATA/<arch>/<distro>: what the x86-64 map at `base` gets wrong on this CPU."""
    index = build(read_pairs(distro, arch), fallbacks=own.pop("fallback"), overrides=own)
    versions, packages = split_versions(index, distro.get("versions", {}))
    ensure_plausible(f"{distro['id']} {arch}", packages)
    libraries, _ = read_table(base)
    programs, _ = read_table(DATA / "programs" / base.name)
    changes = differences({**libraries, **programs}, packages)
    (DATA / arch).mkdir(exist_ok=True)
    write(DATA / arch / base.name, versions, changes)
    print(f"{distro['id']} {arch}: {len(changes)} of {len(packages)} differ")


def wheel_libraries(name: str) -> list[str]:
    """Shared libraries in the newest x86-64 Linux wheel of a project, read from the zip index
    alone: these wheels weigh up to gigabytes."""
    try:
        release = json.loads(_download(PYPI.format(name)))
    except urllib.error.HTTPError as error:
        if error.code == 404:
            return []
        raise
    wheels = [
        file
        for file in release["urls"]
        if file["filename"].endswith("x86_64.whl") and "linux" in file["filename"]
    ]
    if not wheels:  # a placeholder that points to the new name
        return []
    url, size = wheels[0]["url"], wheels[0]["size"]
    tail = _download(url, f"{max(size - 65536, 0)}-{size - 1}")
    end = tail.rfind(b"PK\x05\x06")
    length, offset = struct.unpack("<II", tail[end + 12 : end + 20])
    directory = _download(url, f"{offset}-{offset + length - 1}")
    names, position = [], 0
    while directory[position : position + 4] == b"PK\x01\x02":
        sizes = struct.unpack("<HHH", directory[position + 28 : position + 34])
        names.append(directory[position + 46 : position + 46 + sizes[0]].decode())
        position += 46 + sum(sizes)
    return sorted({n.rpartition("/")[2] for n in names if _WHEEL_LIBRARY.search(n)})


def write_pypi() -> None:
    owners: dict[str, list[str]] = defaultdict(list)
    for name in NVIDIA_WHEELS:
        for library in wheel_libraries(name):
            owners[library].append(name)
    if len(owners) < 20:
        raise SystemExit(f"pypi: only {len(owners)} libraries found, refusing to write")
    write(PYPI_MAP, {}, {lib: " ".join(o) for lib, o in owners.items()})
    print(f"pypi: {len(owners)} libraries")


def write_headers() -> None:
    files = [gzip.decompress(_download(HEADERS_INDEX.format(arch))) for arch in ("amd64", "all")]
    contents = b"".join(files).decode().splitlines()
    headers = build_headers(contents, tomllib.loads((TOOLS / "headers.toml").read_text()))
    write(DATA.parent / "headers.txt.gz", {}, headers)
    print(f"headers: {len(headers)} names")


if __name__ == "__main__":
    main()
