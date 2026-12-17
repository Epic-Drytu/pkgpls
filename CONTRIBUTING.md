# Contributing

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -e . pytest pytest-cov hypothesis ruff mypy shellcheck-py
pytest && ruff check . && ruff format --check . && mypy
```

| Path | Role |
|---|---|
| `src/sysneeds/elf.py` | Reads ELF files |
| `src/sysneeds/scan.py` | Decides which libraries the system must provide |
| `src/sysneeds/survey.py` | Answers for every distro at once (`find` and `where`) |
| `src/sysneeds/distro.py` | Package maps, distro detection, library directories |
| `src/sysneeds/cli.py` | Arguments and output |
| `tools/build_index.py` | Builds the maps from distro indexes |
| `tests/test_faults.py` | Races, permissions, odd encodings, full disks, hostile files |
| `tests/e2e/run.sh` | Runs in clean containers: import fails, install, import works, unit tests |
| `tools/local_ci.py` | Runs all of the above on every supported distro, without Docker or GitHub |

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
`src/sysneeds/distro.py`. Add its image to `tools/local_ci.py` and a recipe to `tests/e2e/run.sh`.

The files in `src/sysneeds/data` and `src/sysneeds/headers.txt.gz` are generated. Do not edit them
by hand.
