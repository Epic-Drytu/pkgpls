"""A Claude Code hook: after each shell command, say which package its output says is missing.

Claude Code gives the hook the command's result on stdin (PostToolUse, or PostToolUseFailure
when it exited non-zero). When the output names a library, header or module that a package of
this machine's release provides, the hook checks where the package manager would take it from
and hands the agent the verdict and the install command, as additional context. Otherwise it
prints nothing. It never installs anything, and it never fails the agent's turn.
"""

from __future__ import annotations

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
SHELLS = {"Bash"}
# A command that ran somewhere else: this machine's release says nothing about it.
# Words that every error the reader knows contains (a test holds them to that). Output without
# any of them is answered before the package maps are loaded: most commands are fine.
SIGNS = (
    "cannot open shared object file",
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
    "No such file or directory: ",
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
ELSEWHERE = re.compile(r"\b(docker|podman|nerdctl|kubectl|ssh|vagrant|lxc|distrobox|toolbox)\b")


def is_root() -> bool:
    return os.geteuid() == 0


def might_be_missing(output: str) -> bool:
    from .english import in_english  # small, and only read when the English words are not there

    return bool(_SIGNS.search(output) or _SIGNS.search(in_english(output)))


def host_distro_id() -> str | None:
    from .distro import host_distro_id as host

    return host()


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
    from .survey import errors_in, logged_errors, wrong_versions

    names = logged_errors(output) + errors_in(output, probes=event == "PostToolUseFailure")
    names = list(dict.fromkeys(names))
    # A build that went on did without the library
    wrong = wrong_versions(output) if event == "PostToolUseFailure" else []
    command = str((payload.get("tool_input") or {}).get("command", ""))
    parts = [_context(names, command)] if names else []
    context = _cut("\n".join([*filter(None, parts), *(item.advice for item in wrong)]))
    if not context:
        return None
    return {"hookSpecificOutput": {"hookEventName": event, "additionalContext": context}}


def _output(payload: Mapping[str, Any]) -> str:
    response = payload.get("tool_response")
    if isinstance(response, Mapping):
        parts = [response.get("stdout"), response.get("stderr")]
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
    from .survey import is_symbol_version, pip_packages, provider, version_advice

    distro = find_distro(release)
    versions = [name for name in names if is_symbol_version(name)]
    names = [name for name in names if name not in versions]
    found = {name: package for name in names if (package := provider(name, distro))}
    pip = {name: choices for name in names if name not in found and (choices := pip_packages(name))}
    if not found and not pip and not versions:
        return ""
    lines = [lead]
    lines += [f"{name} is missing on {distro.id}. {version_advice(name)}" for name in versions]
    if found:
        lines.append(
            f"On {distro.id}: " + "; ".join(f"{n} is in {p}" for n, p in found.items()) + "."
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
    return ", ".join(names[:20]) + (f" and {len(names) - 20} more" if len(names) > 20 else "")


def _is(names: Sequence[str]) -> str:
    return "is" if len(names) == 1 else "are"


def _cut(text: str) -> str:
    return text if len(text) <= MAX_CONTEXT else text[: MAX_CONTEXT - 3] + "..."
