"""Build the library -> package maps shipped in src/sysneeds/data from official distro indexes."""

from __future__ import annotations

import argparse
import gzip
import io
import json
import re
import subprocess
import tarfile
import urllib.request
from collections import defaultdict
from collections.abc import Callable, Iterable, Iterator, Mapping
from pathlib import Path
from typing import IO, Any
from xml.etree import ElementTree

import tomllib

TOOLS = Path(__file__).parent
DATA = TOOLS.parent / "src" / "sysneeds" / "data"
MINIMUM_LIBRARIES = 1000

Pairs = Iterator[tuple[str, str]]

_LIBRARY = re.compile(r"[^/\s]+\.so(?:\.[^/\s]+)?")
_DEBIAN_LINE = re.compile(
    r"(?:usr/)?lib(?:64)?/(?:x86_64-linux-gnu/)?(" + _LIBRARY.pattern + r")\s+(\S+)"
)
_ARCH_FILE = re.compile(r"usr/lib/(" + _LIBRARY.pattern + ")")
_FEDORA_PROVIDE = re.compile(r"(" + _LIBRARY.pattern + r")\(\)\(64bit\)")
_PACKAGE = re.compile(r"[A-Za-z0-9][A-Za-z0-9+._-]*")
# Driver libraries must match the kernel driver, so one fixed version can break the display.
DRIVER = re.compile(r"(?:lib)?nvidia-.+-\d{3}(?:-server)?")
_DEV_SUFFIXES = ("-dev", "-devel", "-dbg", "-debug", "-static")


def parse_debian(source: IO[bytes]) -> Pairs:
    with gzip.open(source, "rt", encoding="utf-8") as lines:
        for line in lines:
            match = _DEBIAN_LINE.fullmatch(line.strip())
            if not match:
                continue
            library, owners = match.groups()
            for owner in owners.split(","):
                package = owner.rsplit("/", 1)[-1]
                if not (library.endswith(".so") and package.endswith("-dev")):
                    yield library, package


def parse_fedora(source: IO[bytes]) -> Pairs:
    common = "{http://linux.duke.edu/metadata/common}"
    rpm = "{http://linux.duke.edu/metadata/rpm}"
    # The index comes from Fedora over HTTPS, and expat does not fetch external entities.
    for _, package in ElementTree.iterparse(source):  # noqa: S314
        if package.tag != common + "package":
            continue
        name = package.findtext(common + "name", "")
        for entry in package.iterfind(f"{common}format/{rpm}provides/{rpm}entry"):
            match = _FEDORA_PROVIDE.fullmatch(entry.get("name", ""))
            if match:
                yield match[1], name
        package.clear()


def parse_alpine(source: IO[bytes]) -> Pairs:
    with tarfile.open(fileobj=source, mode="r:gz") as tar:
        index = tar.extractfile("APKINDEX")
        assert index is not None  # noqa: S101
        package = ""
        for raw in index:
            line = raw.decode().rstrip("\n")
            if line.startswith("P:"):
                package = line[2:]
            elif line.startswith("p:"):
                for provide in line[2:].split():
                    if provide.startswith("so:"):
                        yield provide[3:].split("=", 1)[0], package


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
                names[directory] = lines[lines.index("%NAME%") + 1]
            elif kind == "files":
                matches = map(_ARCH_FILE.fullmatch, lines)
                libraries[directory] += [match[1] for match in matches if match]
    for directory, found in libraries.items():
        for library in found:
            yield library, names[directory]


PARSERS: dict[str, Callable[[IO[bytes]], Pairs]] = {
    "debian": parse_debian,
    "fedora": parse_fedora,
    "alpine": parse_alpine,
    "arch": parse_arch,
}


def build(pairs: Iterable[tuple[str, str]], overrides: Mapping[str, str]) -> dict[str, str]:
    owners: dict[str, set[str]] = defaultdict(set)
    for library, package in pairs:
        if not DRIVER.fullmatch(package):
            owners[library].add(package)
    index = {
        library: min(packages, key=lambda package: _rank(library, package))
        for library, packages in owners.items()
    }
    index |= overrides
    for package in index.values():
        # Users paste these names into a root shell.
        if not _PACKAGE.fullmatch(package):
            raise SystemExit(f"invalid package name: {package!r}")
    return index


def _rank(library: str, package: str) -> tuple[bool, bool, bool, int, str]:
    """Order candidate packages, most likely to be the library's own package first."""
    stem, _, version = library.partition(".so")
    expected = re.sub(r"[^a-z0-9]", "", (stem + version.split(".")[1] if version else stem).lower())
    plain = re.sub(r"[^a-z0-9]", "", package.lower())
    return (
        package.endswith(_DEV_SUFFIXES),
        not plain.startswith(expected),
        not package.endswith(("-libs", "-lib")),
        len(package),
        package,
    )


def ensure_plausible(distro: str, index: Mapping[str, str]) -> None:
    if len(index) < MINIMUM_LIBRARIES:
        raise SystemExit(f"{distro}: only {len(index)} libraries found, refusing to write")


def write(path: Path, index: Mapping[str, str]) -> None:
    text = json.dumps(index, sort_keys=True, separators=(",", ":"))
    path.write_bytes(gzip.compress(text.encode(), compresslevel=9, mtime=0))


def _download(url: str) -> bytes:
    if not url.startswith("https://"):
        raise SystemExit(f"refusing insecure index URL: {url}")
    with urllib.request.urlopen(url, timeout=120) as response:  # noqa: S310
        data: bytes = response.read()
    return data


def _open_fedora(base: str) -> IO[bytes]:
    repomd = _download(f"{base}/repodata/repomd.xml").decode()
    match = re.search(r"repodata/[0-9a-f]+-primary\.xml\.(zst|gz)", repomd)
    if not match:
        raise SystemExit(f"no primary index in {base}")
    data = _download(f"{base}/{match[0]}")
    if match[1] == "zst":
        command = ["zstd", "-dc"]
        data = subprocess.run(command, input=data, stdout=subprocess.PIPE, check=True).stdout  # noqa: S603
    else:
        data = gzip.decompress(data)
    return io.BytesIO(data)


def read_pairs(distro: Mapping[str, Any]) -> list[tuple[str, str]]:
    pairs: list[tuple[str, str]] = []
    published: set[str] = set()
    for url in distro["urls"]:
        is_fedora = distro["format"] == "fedora"
        source = _open_fedora(url) if is_fedora else io.BytesIO(_download(url))
        pairs += PARSERS[distro["format"]](source)
        for component in distro.get("components", []):
            packages = f"{url.rpartition('/')[0]}/{component}/binary-amd64/Packages.gz"
            text = gzip.decompress(_download(packages)).decode()
            published |= set(re.findall(r"^Package: (\S+)$", text, re.MULTILINE))
    if published:
        pairs = [(library, package) for library, package in pairs if package in published]
    return pairs


def main() -> None:
    distros = tomllib.loads((TOOLS / "distros.toml").read_text())["distro"]
    overrides = tomllib.loads((TOOLS / "overrides.toml").read_text())
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ids", nargs="*", help="distros to rebuild (default: all)")
    wanted = parser.parse_args().ids
    unknown = set(wanted) - {distro["id"] for distro in distros}
    if unknown:
        parser.error(f"not in distros.toml: {', '.join(sorted(unknown))}")

    DATA.mkdir(exist_ok=True)
    for distro in distros:
        name: str = distro["id"]
        if wanted and name not in wanted:
            continue
        index = build(read_pairs(distro), overrides.get(name.partition(":")[0], {}))
        ensure_plausible(name, index)
        path = DATA / f"{name.replace(':', '-')}.json.gz"
        write(path, index)
        print(f"{name}: {len(index)} libraries, {path.stat().st_size // 1024} KiB")


if __name__ == "__main__":
    main()
