"""Sort the builds an e2e run could not finish by why they failed, with TypeSafe's Jev.

    python tools/triage.py LOGDIR [--results FILE]
    python tools/triage.py --check

The e2e scripts (tests/e2e/*-source.sh) keep the log of each failed round in $LOGS. For each
package, the log of its last round is sent to Jev, which answers one of four causes:

    missing_package     a package would provide what is missing: did pkgpls name it?
    version_too_old     the release has it, too old for the code
    bug_in_the_package  the package's own code or build scripts fail, nothing is missing
    environment         a flag, variable, policy or sandbox limit, nothing is missing

Only missing_package is work for pkgpls; the rest are known not to be. An answer with less
than REVIEW confidence is marked for a person to read. --results takes the script's own
output and leaves out the packages that built. --check measures Jev on the hand-labelled
logs in tests/triage/.

For each missing_package it also shows what pkgpls reads in the log. When it reads nothing,
the error is one survey._ERRORS does not know: that is the fix, with the log as its test.

Optional: without a key (TYPESAFE_API_KEY, or the file KEY_FILE) it says so and stops. The
key stays on this machine, out of the containers. Each log goes to api.typesafe.ai: only run
it on logs of public packages. --url (or TRIAGE_URL) sends them instead to another server of
the same /v1/systemone API, such as a model on this machine, which may need no key.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from pkgpls.survey import names_in

URL = "https://api.typesafe.ai/v1/systemone"
MODEL = "jev-1.14.0"  # pinned: jev-latest moves, and --check numbers are for one model
KEY_FILE = Path.home() / ".config" / "pkgpls-tests" / "typesafe.env"
CASES = Path(__file__).resolve().parents[1] / "tests" / "triage"
REVIEW = 0.5
TAIL_LINES, TAIL_WIDTH = 80, 400

CRITERIA = {
    "missing_package": (
        "The build stops because a library, header, pkg-config module, linker library (-lfoo)"
        " or program is not installed, and installing a distribution package would provide it."
    ),
    "version_too_old": (
        "The needed library is installed, but its version is older than the one the code"
        " requires, so installing the distribution's package does not help."
    ),
    "bug_in_the_package": (
        "Nothing is missing: the package's own source code or its bundled build scripts fail"
        " with this compiler, language version or runtime (a compile error in its code, an"
        " undefined identifier, an API removed from a newer runtime, a broken build script)."
    ),
    "environment": (
        "The tool or the environment is set up wrong: an unknown command-line flag or config,"
        " a missing environment variable, a policy of the package manager, permissions,"
        " network or sandbox limits. No package is missing and the code is not at fault."
    ),
}
QUESTION = (
    "This is the end of the log of a failed build of an open-source package, on a Linux"
    " distribution, by its package manager (npm, go, pip, cargo, gem). Why did the build fail?"
)
_ROUND = re.compile(r"^(?P<package>.+?)(?:\.(?P<round>\d+))?\.log$")


def api_key() -> str | None:
    if key := os.environ.get("TYPESAFE_API_KEY", "").strip():
        return key
    if KEY_FILE.is_file():
        for line in KEY_FILE.read_text().splitlines():
            if line.startswith("TYPESAFE_API_KEY="):
                return line.partition("=")[2].strip() or None
    return None


def last_logs(folder: Path) -> dict[str, Path]:
    """package -> the log of its last round (pip keeps only one, package.log)."""
    found: dict[str, tuple[int, Path]] = {}
    for path in folder.glob("*.log"):
        if match := _ROUND.match(path.name):
            number = int(match["round"] or 0)
            package = match["package"]
            if package not in found or number > found[package][0]:
                found[package] = (number, path)
    return {package: path for package, (_, path) in sorted(found.items())}


def built(results: str) -> set[str]:
    """The packages a script's output says built: "<package> OK rounds=2 | ..."."""
    return {
        line.split()[0].replace("/", "_")  # go-source.sh names its logs path with / as _
        for line in results.splitlines()
        if len(line.split()) > 1 and line.split()[1] == "OK"
    }


def tail(path: Path) -> str:
    lines = path.read_text(errors="replace").splitlines()[-TAIL_LINES:]
    return "\n".join(line[:TAIL_WIDTH] for line in lines)


def request_body(log: str, model: str = MODEL) -> dict[str, Any]:
    question = {"type": "choice", "instructions": QUESTION, "criteria": CRITERIA}
    return {"model": model, "state": log, "questions": {"cause": question}}


def ask(log: str, key: str, model: str = MODEL, url: str = URL) -> dict[str, Any]:
    """Jev's answer: choice, confidence, probabilities; plus the model and the seconds."""
    if not url.startswith(("https://", "http://")):
        raise SystemExit(f"triage: not an http(s) URL: {url}")
    headers = {"Content-Type": "application/json"}
    if key:
        headers["Authorization"] = f"Bearer {key}"
    request = urllib.request.Request(  # noqa: S310 http(s) only, checked above
        url, data=json.dumps(request_body(log, model)).encode(), headers=headers
    )
    start = time.monotonic()
    for attempt in range(3):
        try:
            with urllib.request.urlopen(request, timeout=60) as response:  # noqa: S310 http(s) only
                reply: dict[str, Any] = json.load(response)
            break
        except urllib.error.HTTPError as error:
            if error.code != 429 or attempt == 2:
                raise SystemExit(f"triage: {url} answered {error.code}") from None
            time.sleep(float(error.headers.get("retry-after") or 2))
    answer: dict[str, Any] = reply["answers"]["cause"]
    answer["model"] = reply.get("model", model)
    answer["seconds"] = time.monotonic() - start
    return answer


def _row(answer: dict[str, Any], name: str) -> str:
    mark = "review" if answer["confidence"] < REVIEW else ""
    return f"  {answer['choice']:19} {answer['confidence']:4.2f} {mark:6}  {name}"


def triage(folder: Path, results: str, key: str, model: str = MODEL, url: str = URL) -> int:
    logs = last_logs(folder)
    skip = built(results)
    todo = {package: path for package, path in logs.items() if package not in skip}
    if not todo:
        print(f"triage: no log of a package that did not build in {folder}")
        return 0
    answers = {package: ask(tail(path), key, model, url) for package, path in todo.items()}
    print(f"Why {len(todo)} builds failed, by {next(iter(answers.values()))['model']}:\n")
    for cause in CRITERIA:
        for package, answer in answers.items():
            if answer["choice"] == cause:
                print(_row(answer, package))
    missing = [
        package for package, answer in answers.items() if answer["choice"] == "missing_package"
    ]
    if missing:
        print(f"\n{len(missing)} for pkgpls, and what it reads in their logs:\n")
    for package in missing:
        read = names_in(tail(todo[package]))
        said = " ".join(read) if read else "nothing: an error survey._ERRORS does not know"
        print(f"  {package}: {said}")
    return 0


def check(key: str, model: str = MODEL, url: str = URL) -> int:
    """Agreement with the hand labels in tests/triage/, and how fast."""
    labels: dict[str, str] = json.loads((CASES / "labels.json").read_text())
    agree, seconds, rows = 0, [], []
    for name, label in labels.items():
        answer = ask(tail(CASES / "cases" / name), key, model, url)
        seconds.append(answer["seconds"])
        agree += answer["choice"] == label
        mark = "  " if answer["choice"] == label else "XX"
        rows.append(f"{mark} {label:19} {_row(answer, name).strip()}")
    print("\n".join(rows))
    seconds.sort()
    confident = [row for row in rows if "review" not in row]
    print(
        f"\n{model}: {agree}/{len(labels)} agree with the hand labels"
        f" ({sum(not row.startswith('XX') for row in confident)}/{len(confident)} of those"
        f" above {REVIEW} confidence); median {seconds[len(seconds) // 2] * 1000:.0f} ms"
    )
    return 0 if agree == len(labels) else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("logs", nargs="?", type=Path, help="the $LOGS folder of an e2e run")
    parser.add_argument("--results", type=Path, help="the e2e script's output")
    parser.add_argument("--check", action="store_true", help="measure Jev on tests/triage/")
    parser.add_argument("--model", default=MODEL)
    parser.add_argument("--url", default=os.environ.get("TRIAGE_URL", URL))
    args = parser.parse_args(argv)
    if not args.check and not args.logs:
        parser.error("give the folder of logs, or --check")
    key = api_key()
    if key is None and args.url == URL:
        print(f"triage: skipped, no TYPESAFE_API_KEY (nor {KEY_FILE})", file=sys.stderr)
        return 0
    if args.check:
        return check(key or "", args.model, args.url)
    results = args.results.read_text() if args.results else ""
    return triage(args.logs, results, key or "", args.model, args.url)


if __name__ == "__main__":
    sys.exit(main())
