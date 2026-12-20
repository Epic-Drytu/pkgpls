"""Compare what pkgpls says about symbol versions with what the dynamic loader says.

    python tools/loader_agreement.py SOURCE_ROOT TARGET_ROOT... [--extra FILE...]

Each root is an unpacked image, such as `.local-ci/<image>/0.tar` from tools/local_ci.py.
Every ELF program in SOURCE_ROOT/usr/bin, and each --extra file, is checked on every target:
pkgpls reads the GLIBC, GLIBCXX, CXXABI and GCC versions it needs and those the target's
libraries define, and `ldd` inside the target (bwrap, no network) says which it lacks.
"""

from __future__ import annotations

import argparse
import re
import subprocess
from collections import Counter
from pathlib import Path

from pkgpls.distro import host_versions
from pkgpls.scan import find_too_new, scan

FAMILIES = ("GLIBC", "GLIBCXX", "CXXABI", "GCC")
LIBRARY_DIRECTORIES = (
    "usr/lib64",
    "lib64",
    "usr/lib/x86_64-linux-gnu",
    "lib/x86_64-linux-gnu",
    "usr/lib",
)
NOT_FOUND = re.compile(
    r"version `((?:GLIBC|GLIBCXX|CXXABI|GCC)_[\d.]+|GLIBC_ABI_DT_RELR)' not found"
    r" \(required by /p/([^)]+)\)"
)


def order(version: str) -> list[int]:
    return [int(part) for part in version.split(".")]


def loader_says(root: Path, programs: list[Path]) -> dict[str, set[str]]:
    """Program name -> the newest version of each family that the loader reports missing."""
    binds = [arg for p in programs for arg in ("--ro-bind", str(p), f"/p/{p.name}")]
    command = ["bwrap", "--bind", str(root), "/", "--dev", "/dev", "--proc", "/proc"]
    command += ["--tmpfs", "/p", *binds, "--unshare-all", "--die-with-parent", "--clearenv"]
    command += ["--setenv", "PATH", "/usr/bin:/bin", "sh", "-c", 'for f in /p/*; do ldd "$f"; done']
    output = subprocess.run(command, capture_output=True, text=True).stdout  # noqa: S603
    newest: dict[str, dict[str, str]] = {}
    for version, name in NOT_FOUND.findall(output):
        family, _, number = ("GLIBC_2.36" if version == "GLIBC_ABI_DT_RELR" else version).partition(
            "_"
        )
        known = newest.setdefault(name, {})
        if family not in known or order(number) > order(known[family]):
            known[family] = number
    return {name: {f"{f}_{v}" for f, v in found.items()} for name, found in newest.items()}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("source", type=Path)
    parser.add_argument("targets", type=Path, nargs="+")
    parser.add_argument("--extra", type=Path, nargs="*", default=[])
    args = parser.parse_args()
    programs = sorted(
        p
        for p in (args.source / "usr/bin").iterdir()
        if p.is_file() and not p.is_symlink() and p.read_bytes()[:4] == b"\x7fELF"
    )
    programs += args.extra
    needs = {p: scan([p], arch="x86_64", libc="glibc").versions for p in programs}
    agree: Counter[str] = Counter()
    caught: Counter[str] = Counter()
    differ = []
    for target in args.targets:
        root = target.resolve()
        provided = host_versions([root / d for d in LIBRARY_DIRECTORIES])
        loader = loader_says(root, programs)
        for p in programs:
            ours = set(find_too_new(needs[p], provided))
            theirs = loader.get(p.name, set())
            for family in FAMILIES:
                if family not in needs[p]:
                    continue
                a = {v for v in ours if v.partition("_")[0] == family}
                b = {v for v in theirs if v.partition("_")[0] == family}
                if a == b:
                    agree[family] += 1
                    caught[family] += bool(a)
                else:
                    differ.append((target.name, p.name, family, sorted(a), sorted(b)))
        print(target.name, provided, flush=True)
    total = sum(agree.values()) + len(differ)
    print(f"{len(programs)} programs: same verdict {sum(agree.values())} of {total}")
    print("same, by family:", dict(agree), "failures both saw:", dict(caught))
    for row in differ:
        print("differ:", *row)


if __name__ == "__main__":
    main()
