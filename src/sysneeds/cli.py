"""Command line interface."""

from __future__ import annotations

import argparse
import io
import json
import os
import sys
from collections.abc import Mapping, Sequence
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

from .distro import (
    Distro,
    UnknownDistro,
    find_distro,
    host_arch,
    host_distro_id,
    library_directories,
    supported,
)
from .scan import ScanResult, find_missing, scan

Needs = Mapping[str, list[Path]]


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper):  # not every locale can show every path
            stream.reconfigure(errors="backslashreplace")
    try:
        code = _run(args)
        sys.stdout.flush()
        return code
    except KeyboardInterrupt:
        return 130  # what shells report for SIGINT
    except BrokenPipeError:
        _discard_output()
        return 141  # and for SIGPIPE, as in `sysneeds ... | head`
    except (UnknownDistro, OSError) as error:
        print(f"sysneeds: {error}", file=sys.stderr)
        _discard_output()
        return 2


def _discard_output() -> None:
    """Keep Python from failing again when it flushes what could not be written."""
    real = sys.__stdout__
    if real is not None and sys.stdout is real:
        os.dup2(os.open(os.devnull, os.O_WRONLY), real.fileno())


def _run(args: argparse.Namespace) -> int:
    for path in args.paths:
        if not path.exists():
            raise FileNotFoundError(f"no such file or directory: {path}")

    checking = args.command == "check"
    wanted = host_distro_id() if checking else args.distro or host_distro_id()
    if wanted:
        distro = find_distro(wanted)
    elif checking:
        # Missing libraries can still be found, only the package names are unknown.
        musl = any(Path("/lib").glob("ld-musl-*"))
        distro = Distro("alpine" if musl else "this system", {})
    else:
        raise UnknownDistro(
            f"this system is not supported, pass --distro ({', '.join(supported())})"
        )

    arch = host_arch() if checking else args.arch or host_arch()
    result = scan(args.paths, arch=arch, libc=distro.libc, ignore=args.ignore)
    if result.wrong_libc:
        other = "musl" if distro.libc == "glibc" else "glibc"
        print(
            f"sysneeds: these files are built for {other}, but {distro.id} uses {distro.libc}",
            file=sys.stderr,
        )
        return 1

    needs: Needs = {k: v for k, v in result.needs.items() if not distro.is_libc_package(k)}
    if checking:
        needs = find_missing(needs, arch=arch, directories=library_directories())
    packages = sorted({distro.packages[lib] for lib in needs if lib in distro.packages})

    if args.format == "json":
        _print_json(distro, arch, result, needs, packages)
    elif args.format == "packages":
        for package in packages:
            print(package)
        unknown = [_safe(library) for library in needs if library not in distro.packages]
        if unknown:
            print(f"sysneeds: not packaged by {distro.id}: {' '.join(unknown)}", file=sys.stderr)
    else:
        # A named distro is for a Dockerfile or script, otherwise the command is for this machine.
        unattended = not checking and args.distro is not None
        command = distro.install_command(packages, unattended=unattended) if packages else ""
        _print_text(distro, result, needs, command, checking)
    # A gate must not pass on files it could not look at.
    return 1 if checking and (needs or result.unreadable) else 0


def _print_json(
    distro: Distro, arch: str, result: ScanResult, needs: Needs, packages: list[str]
) -> None:
    report = {
        "distro": distro.id,
        "arch": arch,
        "scanned": result.scanned,
        "packages": packages,
        "libraries": [
            {
                "library": library,
                "package": distro.packages.get(library),
                "needed_by": [str(file) for file in files],
            }
            for library, files in needs.items()
        ],
        "skipped": {
            "other_arch": result.skipped_arch,
            "other_libc": result.skipped_libc,
            "unreadable": len(result.unreadable),
        },
    }
    print(json.dumps(report, indent=2))


def _print_text(
    distro: Distro, result: ScanResult, needs: Needs, command: str, checking: bool
) -> None:
    files = f"{result.scanned} native file{'s' * (result.scanned != 1)} scanned"
    known = [(distro.packages[lib], lib, needs[lib]) for lib in needs if lib in distro.packages]
    unknown = [("", lib, needs[lib]) for lib in needs if lib not in distro.packages]
    if not needs and not result.unreadable:
        answer = "Nothing is missing" if checking else "No system packages needed"
        print(f"{answer} on {distro.id} ({files}).")
    if known:
        verb = "Missing" if checking else "Needed"
        print(f"{verb} on {distro.id} ({files}):\n")
        _print_table(sorted(known))
        print(f"\n{command}")
    if unknown:
        blank = "\n" if known else ""
        print(f"{blank}Not packaged by {distro.id}, install from the vendor or --ignore:\n")
        _print_table(unknown)

    skipped = [
        (result.skipped_arch, "for another CPU"),
        (result.skipped_libc, "for another C library"),
    ]
    notes = [f"{count} {reason}" for count, reason in skipped if count]
    if notes:
        print(f"\nSkipped files: {', '.join(notes)}.")
    if result.unreadable:
        print("\nCould not read:\n")
        for path in result.unreadable:
            print(f"  {_safe(str(path))}")


def _print_table(rows: Sequence[tuple[str, str, list[Path]]]) -> None:
    cells = []
    for package, library, files in rows:
        more = f" (+{len(files) - 1} more)" if len(files) > 1 else ""
        cells.append((package, _safe(library), _safe(str(files[0])) + more))
    widths = [max(len(row[column]) for row in cells) for column in (0, 1)]
    for package, library, user in cells:
        print("  " + f"{package:<{widths[0]}}  {library:<{widths[1]}}  {user}".lstrip())


def _safe(text: str) -> str:
    """Names come from untrusted files: neutralise terminal escapes and CI log commands."""
    bad = "\N{REPLACEMENT CHARACTER}"
    text = "".join(char if char.isprintable() else bad for char in text)
    return text.replace("::", f"{bad}:").replace("##[", f"{bad}#[")  # GitHub Actions commands


def _version() -> str:
    try:
        return version("sysneeds")
    except PackageNotFoundError:
        return "(not installed)"


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="sysneeds",
        description="Find the system packages your project's native binaries need.",
    )
    parser.add_argument("--version", action="version", version=f"sysneeds {_version()}")
    commands = parser.add_subparsers(dest="command", required=True)

    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("paths", nargs="+", type=Path, help="files or directories to read")
    common.add_argument(
        "--ignore",
        action="append",
        default=[],
        metavar="GLOB",
        help="skip libraries or files that match (repeatable)",
    )
    common.add_argument("--format", choices=("text", "packages", "json"), default="text")

    scanner = commands.add_parser(
        "scan", parents=[common], help="list the packages a distro must have installed"
    )
    scanner.add_argument(
        "--distro", help="for example debian:13, or alpine for the newest (default: this system)"
    )
    scanner.add_argument("--arch", help="CPU to look at, as in `uname -m` (default: this system)")
    commands.add_parser(
        "check", parents=[common], help="exit 1 if this system lacks a needed library"
    )
    return parser
