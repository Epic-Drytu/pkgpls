"""An optional second look before the hook speaks: did the command hit the error, or only read it?

The hook reads errors in a command's output. Some outputs only show errors that are not this
machine's: an agent reading old logs, test data, transcripts or results. A fast classifier (a
"System 1" model, such as TypeSafe's Jev) tells the two apart in about 0.2 s.

Off unless configured, because it sends the command and the end of its output to the model's
server. Set PKGPLS_GATE_URL to a /v1/systemone endpoint: TypeSafe's, or a model served on this
machine (vLLM serves that API). PKGPLS_GATE_KEY (or TYPESAFE_API_KEY) is its key, if it needs one;
PKGPLS_GATE_MODEL the model. The same names in ~/.config/pkgpls/gate.env work too, one NAME=value
per line, for agents that do not pass the shell's environment to their hooks.

It only ever silences the hook, only when the model is sure, and any failure (no answer in
TIMEOUT, an error, a reply it cannot read) leaves the hook as it was.
"""

from __future__ import annotations

import json
import os
import re
import urllib.request
from collections.abc import Mapping
from pathlib import Path

TYPESAFE = "https://api.typesafe.ai/v1/systemone"
MODEL = "jev-1.14.0"
CONFIG = Path.home() / ".config" / "pkgpls" / "gate.env"
# Measured on 81 real firings of the hook, labelled by hand: at 0.7 the gate silenced 25 of the
# 36 that were noise and none of the 45 that helped; at 0.6, 29 and none.
SURE = 0.7
TIMEOUT = 3.0
COMMAND_CHARS, TAIL_LINES, LINE_CHARS = 800, 60, 300

HIT, READ = "failed_here", "reading_records"
QUESTION = (
    "A coding agent ran this shell command; below are the command and the end of its output. "
    "Is the agent facing a missing dependency on this machine right now?"
)
CRITERIA = {
    HIT: (
        "The command itself just ran a program, build or install on this machine and it failed"
        " or warned because a library, header, module or program is not installed here. Telling"
        " the agent which package to install helps it now."
    ),
    READ: (
        "The command only reads or analyses recorded text: logs of earlier runs, test data,"
        " transcripts, JSON results, benchmarks, diffs or source files that quote errors. Nothing"
        " is missing on this machine; a package suggestion would be noise."
    ),
}
_HOME = re.compile(r"/home/[^/\s]+|/Users/[^/\s]+")


def settings(environ: Mapping[str, str] | None = None, path: Path = CONFIG) -> dict[str, str]:
    environ = os.environ if environ is None else environ
    found: dict[str, str] = {}
    try:
        for line in path.read_text(encoding="utf-8").splitlines():
            name, sign, value = line.strip().partition("=")
            if sign and name.startswith(("PKGPLS_GATE_", "TYPESAFE_API_KEY")):
                found[name] = value.strip().strip("'\"")
    except OSError:
        pass
    for name, value in environ.items():
        if name.startswith(("PKGPLS_GATE_", "TYPESAFE_API_KEY")) and value.strip():
            found[name] = value.strip()
    return found


def state(command: str, output: str, failed: bool) -> str:
    """What the model reads: the command, how it ended, the end of its output; no home folder."""
    lines = output.splitlines()[-TAIL_LINES:]
    tail = "\n".join(line[:LINE_CHARS] for line in lines)
    ended = "failed" if failed else "ok, or not told"
    return _HOME.sub("~", f"$ {command[:COMMAND_CHARS]}\n(exit: {ended})\n{tail}")


def only_read(
    command: str,
    output: str,
    failed: bool,
    environ: Mapping[str, str] | None = None,
    path: Path = CONFIG,
) -> bool:
    """True when the model is sure the output was read, not hit. False when unsure, off or down."""
    config = settings(environ, path)
    url = config.get("PKGPLS_GATE_URL", "")
    if not url.startswith(("https://", "http://")):
        return False
    key = config.get("PKGPLS_GATE_KEY") or config.get("TYPESAFE_API_KEY", "")
    body = {
        "model": config.get("PKGPLS_GATE_MODEL") or MODEL,
        "state": state(command, output, failed),
        "questions": {"q": {"type": "choice", "instructions": QUESTION, "criteria": CRITERIA}},
    }
    headers = {"Content-Type": "application/json"}
    if key:
        headers["Authorization"] = f"Bearer {key}"
    request = urllib.request.Request(  # noqa: S310 http(s) only, checked above
        url, data=json.dumps(body).encode(), headers=headers
    )
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT) as response:  # noqa: S310
            answer = json.load(response)["answers"]["q"]
        return bool(answer["choice"] == READ and float(answer["confidence"]) >= SURE)
    except Exception:  # the hook goes on as if there were no gate
        return False
