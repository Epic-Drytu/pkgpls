"""A hook for coding agents: after each shell command, say which package its output lacks.

The agent gives the hook the command's result on stdin. Claude Code, Codex and Qwen Code call
the event PostToolUse, or PostToolUseFailure when it exited non-zero, and Gemini CLI AfterTool.
When the output names a library, header or module that a package of this machine's release
provides, the hook checks where the package manager would take it from and hands the agent the
verdict and the install command, as additional context. Otherwise it prints nothing. It never
installs anything, and it never fails the agent's turn.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import sys
from collections.abc import Mapping, Sequence
from typing import IO, TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .verify import Check

MAX_INPUT = 8 * 1024 * 1024
MAX_OUTPUT_READ = 1024 * 1024  # the end of a long log is where the error is
MAX_CONTEXT = 9000  # Claude Code moves anything over 10,000 characters to a file
SHELLS = {"Bash", "run_shell_command"}  # the second in Gemini CLI and Qwen Code
# Words that every error the reader knows contains (a test holds them to that). Output without
# any of them is answered before the package maps are loaded: most commands are fine.
SIGNS = (
    "locate package",
    "-E ended with return code",
    "no installation candidate",
    "is not available, but",
    "No match for argument",
    "Unable to find a match",
    "No provider of ",
    "no such package",
    "target not found",
    "in repository pool",
    "cannot open shared object file",
    "cannot read spec file",
    "seems not to be installed",
    "for clone of",
    "root directory and/or headers",
    "ClangDiagnostic",
    "Error loading shared library",
    "not found",
    "fatal error: ",
    "cannot find -l",
    "unable to find library -l",
    "No package ",
    "required by crate",
    "Could NOT find",
    "package configuration file provided by",
    "Could not find",
    "pkg-config",
    "extension was not compiled",
    "checking for",
    "No module named",
    "cannot load library",
    "no library called",
    "development package",
    "RequiredDependencyException",
    "is not installed",
    "Could not run ",
    "Failed to run ",
    "No such file or directory",
    "no acceptable ",
    "could be found",
    "build program corresponding to",
    "Unknown compiler(s)",
    "Unknown command",
    "ENOENT",
    "failed to find tool",
    "not installed?",
    "Cannot run program",
    "Missing (or bad)",
    "No file ",
    "dynamic system library",
    "Unable to load shared library",
    "valid ICU ",
    "to load the Qt xcb",
    "Can't find the ",
    "Did not find a compatible version",
    "valid shared libraries matching",
    "mkmf.log",
    "required version is",
    "but version of ",
    "Invalid version, need",
    "that is compatible",
    " or later",
    "sudo ",
    "/usr/include/",
)
_SIGNS = re.compile("|".join(re.escape(sign) for sign in SIGNS))
# A command that ran somewhere else: this machine's release says nothing about it.
ELSEWHERE = re.compile(r"\b(docker|podman|nerdctl|kubectl|ssh|vagrant|lxc|distrobox|toolbox)\b")
# Source code and documentation quote errors. Logs and .txt files, which hold real ones, are out.
SOURCE = re.compile(
    r"[\w./~+-]{1,300}\.(?:py|pyi|js|jsx|ts|tsx|mjs|c|cc|cpp|cxx|h|hpp|rs|go|rb|java|kt|cs|php|pl"
    r"|lua|zig|swift|sh|bash|md|rst|html|json|jsonl|toml|ya?ml|patch|diff)\b"
)
MAX_SOURCES, MAX_SOURCE_READ = 20, 1024 * 1024
_QUOTED = re.compile(r"'[^']*'|\"[^\"]*\"")
# gh shows issues and pull requests, which quote errors from logs that are not this machine's
_SEARCHES = {"grep", "rg", "git", "gh"}
_READERS = _SEARCHES | {
    *("cd", "cat", "zcat", "head", "tail", "sed", "awk", "cut", "sort", "uniq", "wc", "ls"),
    *("echo", "printf", "for", "do", "done", "diff", "find", "tr"),
}
_ASSIGNMENT = re.compile(r"^\w+=\S*$")
_LOG = re.compile(r"\.(?:log|txt|out|err)\b")


def is_root() -> bool:
    return os.geteuid() == 0


def might_be_missing(output: str) -> bool:
    from .english import in_english  # small, and only read when the English words are not there

    return bool(_SIGNS.search(output) or _SIGNS.search(in_english(output)))


def is_installed(program: str) -> bool:
    from shutil import which

    return which(program) is not None


def host_distro_id() -> str | None:
    from .distro import host_distro_id as host

    return host()


def only_read(command: str, output: str, failed: bool) -> bool:
    """The optional model's word that the errors were read, not hit (pkgpls.gate); off unset."""
    from .gate import only_read as gate

    return gate(command, output, failed)


def verify(packages: Sequence[str]) -> list[Check]:
    from .verify import verify as check

    return check(packages)


def main(stdin: IO[str] | None = None) -> int:
    try:
        payload = json.loads((stdin or sys.stdin).read(MAX_INPUT) or "null")
        answer = _answer(payload) if isinstance(payload, dict) else None
    except Exception:  # a hook that breaks would show up on every command
        answer = None
    if answer:
        print(json.dumps(answer))
    return 0


def _answer(payload: Mapping[str, Any]) -> dict[str, Any] | None:
    if payload.get("tool_name") not in SHELLS or payload.get("is_interrupt"):
        return None
    event = str(payload.get("hook_event_name") or "PostToolUse")
    output = _output(payload)[-MAX_OUTPUT_READ:]
    if not might_be_missing(output):
        return None
    from .survey import wrong_versions

    names = names_missing(payload)
    # A build that went on did without the library
    wrong = wrong_versions(output) if _failed(payload, output) else []
    command = _command(payload)
    if (names or wrong) and only_read(command, output, _failed(payload, output)):
        return None
    parts = [_context(names, command)] if names else []
    context = _cut("\n".join([*filter(None, parts), *(item.advice for item in wrong)]))
    if not context:
        return None
    return {"hookSpecificOutput": {"hookEventName": event, "additionalContext": context}}


def names_missing(payload: Mapping[str, Any]) -> list[str]:
    from .survey import errors_in, logged_errors

    output, command = _output(payload)[-MAX_OUTPUT_READ:], _command(payload)
    failed = _failed(payload, output)
    if not failed and _searches_source(command):
        return []
    names = list(dict.fromkeys(logged_errors(output) + errors_in(output, probes=failed)))
    if names:
        quoted = _quoted_in_sources(command, str(payload.get("cwd") or "."))
        names = [name for name in names if name not in quoted]
    if not ELSEWHERE.search(command):  # what is here was missing in a sandbox or another PATH
        names = [n for n in names if not (n.startswith("bin:") and is_installed(n[4:]))]
    return names


def _command(payload: Mapping[str, Any]) -> str:
    return str((payload.get("tool_input") or {}).get("command", ""))


def _failed(payload: Mapping[str, Any], output: str) -> bool:
    if payload.get("hook_event_name") == "PostToolUseFailure":
        return True
    # Gemini CLI and Qwen Code tell it in the text
    response = payload.get("tool_response")
    in_text = isinstance(response, Mapping) and "llmContent" in response
    return in_text and bool(re.search(r"^Exit Code: [1-9]", output, re.MULTILINE))


def _searches_source(command: str) -> bool:
    """grep, rg and git show lines of files; a log is the one file whose errors are real."""
    parts = re.split(r"[;|&\n]+", _QUOTED.sub("_", command))
    # R=/some/dir; cd $R; grep ...: the assignments run nothing
    words = [[w for w in part.split() if not _ASSIGNMENT.match(w)] for part in parts]
    programs = {w[0].rpartition("/")[2] for w in words if w}
    return bool(programs & _SEARCHES) and programs <= _READERS and not _LOG.search(command)


def _quoted_in_sources(command: str, cwd: str) -> set[str]:
    """What the source files the command names say is missing: it was read there, not hit."""
    from pathlib import Path

    from .survey import errors_in

    folders = [Path(cwd)]
    folders += [folders[0] / folder for folder in re.findall(r"\bcd ([^\s;|&\"']+)", command)]
    quoted: set[str] = set()
    for name in list(dict.fromkeys(SOURCE.findall(command)))[:MAX_SOURCES]:
        for path in {folder / name for folder in folders}:
            with contextlib.suppress(OSError, ValueError):
                if path.is_file():  # not a FIFO, which would block
                    with path.open(encoding="utf-8", errors="replace") as source:
                        quoted.update(errors_in(source.read(MAX_SOURCE_READ), probes=True))
    return quoted


def _output(payload: Mapping[str, Any]) -> str:
    response = payload.get("tool_response")
    if isinstance(response, Mapping):
        said = response.get("llmContent")  # Gemini CLI and Qwen Code: text, or parts with text
        parts = said if isinstance(said, list) else [said]
        parts = [part.get("text") if isinstance(part, Mapping) else part for part in parts]
        parts += [response.get("stdout"), response.get("stderr")]
        return "\n".join(part for part in parts if isinstance(part, str))
    error = payload.get("error")
    for value in (response, error):
        if isinstance(value, str):
            return value
    return ""


def _context(names: Sequence[str], command: str) -> str:
    lead = f"pkgpls read this command's output: {_list(names)} {_is(names)} missing."
    release = host_distro_id()
    if ELSEWHERE.search(command) or not release:
        where = (
            "This ran in a container or on another machine"
            if release
            else ("pkgpls does not know this machine's release")
        )
        return _cut(
            f"{lead} {where}: call the pkgpls find_package tool (or `pkgpls find`) with the"
            " error and the distro of the system it ran on, such as debian:13, to get the"
            " package and its install command for that system."
        )
    from .distro import find_distro
    from .survey import (
        instead,
        is_symbol_version,
        one_of_each,
        pip_packages,
        provider,
        version_advice,
    )

    distro = find_distro(release)
    names = one_of_each(names, distro)
    versions = [name for name in names if is_symbol_version(name)]
    names = [name for name in names if name not in versions]
    found = {name: package for name in names if (package := provider(name, distro))}
    pip = {name: choices for name in names if name not in found and (choices := pip_packages(name))}
    renamed = [name for name in names if name.startswith("package:") and name not in found]
    others = {name: other for name in renamed if (other := instead(name, distro))}
    if not found and not pip and not versions and not others:
        return ""
    lines = [lead]
    lines += [f"{name} is missing on {distro.id}. {version_advice(name)}" for name in versions]
    lines += [
        f"No package of {distro.id} has what {_plain(name)} has. {distro.id} has {other.library}"
        f" ({other.package}) instead: a program built for the old one does not run with it, and"
        " a build from source may."
        for name, other in others.items()
    ]
    if found:
        lines.append(
            f"On {distro.id}: "
            + "; ".join(f"{_plain(n)} is in {p}" for n, p in found.items())
            + "."
        )
        lines += _verdict(distro.install_command(found.values(), unattended=True), found.values())
    for name, choices in pip.items():
        lines.append(f"{name} comes from pip: {' or '.join(choices)}.")
    return _cut("\n".join(lines))


def _verdict(command: str, packages: Any) -> list[str]:
    from .verify import OFFICIAL

    names = sorted({package.partition("@")[0] for package in packages})
    checks = verify(names)
    lines = ["Where the package manager would take them from:"]
    lines += [f"- {_describe(check)}" for check in checks]
    if all(check.verdict == OFFICIAL for check in checks):
        lines += [
            "They come from the distribution's own signed repositories. Install them with:",
            _as_root(command),
            "and then run the command that failed again.",
        ]
        if not is_root():
            lines.append(
                "If sudo asks for a password, which you cannot type, show the user this install"
                " line, ask them to run it in a terminal, and run the failing command again once"
                " they have."
            )
    else:
        lines.append(
            "Do not install these without asking the user: show them where each package"
            " would come from, and ask the user whether to install it."
        )
    return lines


def _describe(check: Check) -> str:
    parts = [check.package, check.verdict]
    if check.version:
        parts.append(check.version)
    if check.source:
        parts.append(f"from {check.source}")
    text = " ".join(parts)
    return f"{text} ({check.detail})" if check.detail else text


def _as_root(command: str) -> str:
    if is_root():
        return command
    return " && ".join(f"sudo {step}" for step in command.split(" && "))


def _list(names: Sequence[str]) -> str:
    return ", ".join(map(_plain, names[:20])) + (
        f" and {len(names) - 20} more" if len(names) > 20 else ""
    )


def _plain(name: str) -> str:
    return name.removeprefix("package:").removeprefix("bin:")


def _is(names: Sequence[str]) -> str:
    return "is" if len(names) == 1 else "are"


def _cut(text: str) -> str:
    return text if len(text) <= MAX_CONTEXT else text[: MAX_CONTEXT - 3] + "..."
