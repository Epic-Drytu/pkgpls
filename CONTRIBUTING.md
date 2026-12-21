# Contributing

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -e . pytest pytest-cov hypothesis ruff mypy shellcheck-py
pytest && ruff check . && ruff format --check . && mypy
```

| Path | Role |
|---|---|
| `src/pkgpls/elf.py` | Reads ELF files |
| `src/pkgpls/scan.py` | Decides which libraries the system must provide |
| `src/pkgpls/survey.py` | Answers for every distro at once (`find` and `where`) |
| `src/pkgpls/distro.py` | Package maps, distro detection, library directories |
| `src/pkgpls/cli.py` | Arguments and output |
| `tools/build_index.py` | Builds the maps from distro indexes |
| `tests/test_faults.py` | Races, permissions, odd encodings, full disks, hostile files |
| `tests/e2e/run.sh` | Runs in clean containers: import fails, install, import works, unit tests |
| `tools/local_ci.py` | Runs all of the above on every supported distro, without Docker or GitHub |
| `tools/triage.py` | Sorts the builds an e2e run could not finish by cause, with TypeSafe's Jev (optional) |

On Linux x86-64 with bubblewrap, this is the whole CI on your machine. It downloads about 1 GB of
official images the first time:

```bash
python tools/local_ci.py                  # everything
python tools/local_ci.py debian:13        # one distro
```

Tests build their own ELF files (`tests/elfbuilder.py`), so no compiler is needed. Write the
failing test first.

## A package name is wrong

1. Add the correct name to `tools/overrides.toml`, with a comment saying what goes wrong.
2. With Python 3.11+, run `python tools/build_index.py debian:13` (the distro you changed).
3. In the pull request, show the output of `dpkg -S`, `dnf provides`, `apk search so:` or
   `pacman -F` that proves it.

A header that leads to the wrong pkg-config module goes in `tools/headers.toml` instead. A module
that a distro packages without declaring it in its index goes in the `fallback` table of that
distro in `tools/overrides.toml`.

## A distro is missing

If it uses one of the known index formats, add it to `tools/distros.toml` and run the builder.
A new family also needs a parser in `tools/build_index.py` and an install command in
`src/pkgpls/distro.py`. Add its image to `tools/local_ci.py` and a recipe to `tests/e2e/run.sh`.

The files in `src/pkgpls/data` and `src/pkgpls/headers.txt.gz` are generated. Do not edit them
by hand.

## Sorting failed builds

The `*-source.sh` scripts in `tests/e2e/` keep the log of every failed round in `$LOGS`. With a
TypeSafe API key (in `TYPESAFE_API_KEY`, or `~/.config/pkgpls-tests/typesafe.env`), run this on
the host after a run, not in the container:

```bash
python tools/triage.py "$LOGS" --results output-of-the-script.txt
```

It sorts each package that did not build into a missing package, a version too old, a bug in the
package or the environment, and for the missing ones shows what pkgpls reads in the log. Only
those are work for pkgpls; one where it reads nothing is an error `survey._ERRORS` does not know.
Answers below 0.5 confidence are marked for a person to read. `--check` measures the model on the
hand-labelled logs in `tests/triage/`; add a log there whenever a label was wrong. Without a key it
does nothing. The logs go to api.typesafe.ai, or with `--url` to another server of the same API.
