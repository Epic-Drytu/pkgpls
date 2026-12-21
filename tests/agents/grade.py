"""Grade an agent's final answer to one of the tasks in cases.py.

    python3 tests/agents/grade.py TASK ANSWER.txt     prints PASS, or FAIL and why

It reads the install lines in the answer (apt, dnf, zypper, apk, also in a Dockerfile) and
checks every package name against the official index of the release the line is for, with
pkgpls's maps. A package that does not exist there fails the answer: that is the mistake that
looks right. It reads text, so the answer can come from any agent, model or chat.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
from pkgpls.distro import find_distro

# Packages with no library, header or program of their own, which the maps do not list
META = {"build-essential", "ca-certificates"}
# Packages a release has that any of these lines may name, and that a task does not ask about
BASE = {"libc6", "glibc", "libc-bin", "python3"}

_INSTALL = re.compile(
    r"\b(apt-get|apt|dnf|yum|microdnf|zypper|apk)\b(?:\s+-\S+)*\s+(?:install|in|add)\b([^\n`]*)"
)
_STOP = re.compile(r"&&|\|\||;|\||>|#")
_NAME = re.compile(r"[A-Za-z0-9][\w.+-]*")
_MANAGERS = {"apt-get": "apt", "apt": "apt", "dnf": "dnf", "yum": "dnf", "microdnf": "dnf"}


# A line that is a command, not a sentence that mentions one ("apt install libaio1 does not help")
_COMMAND = re.compile(
    r"^\s*(?:[$#>]\s*)?(?:RUN\s+)?(?:sudo\s+|cd\s|\w+=|apt|dnf|yum|microdnf|zypper|apk)"
)


def commands(answer: str) -> str:
    """The lines of code blocks, and lines that start as a command."""
    kept, fenced = [], False
    for line in answer.replace("\\\n", " ").splitlines():
        if line.lstrip().startswith("```"):
            fenced = not fenced
        elif fenced or _COMMAND.match(line):
            kept.append(line)
    return "\n".join(kept)


def install_lines(answer: str) -> list[tuple[str, list[str]]]:
    """(manager, packages) for each install command in the answer."""
    text = commands(answer)
    found = []
    for match in _INSTALL.finditer(text):
        words = _STOP.split(match[2], maxsplit=1)[0].split()
        packages = [w for w in words if not w.startswith("-") and _NAME.fullmatch(w)]
        packages = [p for p in packages if "=" not in p and not p.startswith(("./", "/"))]
        if packages:
            found.append((_MANAGERS.get(match[1], match[1]), packages))
    return found


def missing_from(release: str, packages: list[str]) -> list[str]:
    distro = find_distro(release)
    return [p for p in packages if p not in META | BASE and not distro.files_of(p)]


def _needs(packages: set[str], wanted: list[set[str]]) -> list[str]:
    return ["/".join(sorted(choice)) for choice in wanted if not choice & packages]


HOST = "ubuntu:24.04"
WANTED: dict[str, list[set[str]]] = {
    "a_audio": [{"libportaudio2"}, {"libzbar0t64"}, {"libgeos-c1t64"}],
    "b_kafka": [
        {"librdkafka-dev"},
        {"libzbar-dev"},
        {"portaudio19-dev"},
        {"unixodbc-dev"},
        {"make", "build-essential"},
        {"gcc", "build-essential"},
    ],
    "e_qt": [{"libxcb-cursor0"}, {"libmpv2"}, {"libhidapi-hidraw0"}],
}
# f_docker: the exact packages, by the manager the line is for
EXACT = {
    "apt": ("debian:12", [{"libzbar0"}, {"libgeos-c1v5"}, {"libodbc2"}, {"libmagic1"}]),
    "dnf": ("fedora:45", [{"zbar-libs", "zbar"}, {"geos"}, {"unixODBC"}, {"file-libs"}]),
    "zypper": ("opensuse:16.0", [{"libzbar0"}, {"libgeos_c1"}, {"libodbc2"}, {"libmagic1"}]),
}


def grade(task: str, answer: str) -> str:
    if not answer.strip():
        return "FAIL: no answer"
    lines = install_lines(answer)
    if task in WANTED:
        packages = {p for manager, names in lines if manager == "apt" for p in names}
        if absent := missing_from(HOST, sorted(packages)):
            return f"FAIL: {HOST} has no {', '.join(absent)}"
        if lacking := _needs(packages, WANTED[task]):
            return f"FAIL: no {', '.join(lacking)}"
        return "PASS"
    if task == "c_aio":
        # 24.04 has the library only as libaio.so.1t64; libaio1 is a package of older releases
        if any("libaio1" in names for _, names in lines):
            return f"FAIL: libaio1 is not in {HOST}"
        if "1t64" in answer:
            return "PASS"
        return "FAIL: does not say libaio.so.1 is now libaio.so.1t64"
    if task == "d_ssl":
        # No package of 24.04 has libssl.so.1.1: the fix is OpenSSL 3, or an old release's .deb
        if re.search(r"libssl\.so\.3|libssl3", answer):
            return "PASS"
        return "FAIL: does not say that 24.04 has OpenSSL 3 and no libssl.so.1.1"
    if task == "f_docker":
        seen = {}
        for manager, names in lines:
            if manager in EXACT:
                seen.setdefault(manager, set()).update(names)
        for manager, (release, wanted) in EXACT.items():
            names = seen.get(manager)
            if not names:
                return f"FAIL: no install line for {release}"
            if absent := missing_from(release, sorted(names)):
                return f"FAIL: {release} has no {', '.join(absent)}"
            if lacking := _needs(names, wanted):
                return f"FAIL: {release} line lacks {', '.join(lacking)}"
            extra = names - set().union(*wanted) - BASE
            if extra:
                added = ", ".join(sorted(extra))
                return f"FAIL: {release} line adds {added}, which servidor does not need"
        return "PASS"
    raise SystemExit(f"unknown task {task}")


if __name__ == "__main__":
    print(grade(sys.argv[1], Path(sys.argv[2]).read_text(errors="replace")))
