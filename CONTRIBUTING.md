# Contributing

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -e . pytest pytest-cov hypothesis ruff mypy
pytest && ruff check . && ruff format --check . && mypy
```

| Path | Role |
|---|---|
| `src/sysneeds/elf.py` | Reads ELF files |
| `src/sysneeds/scan.py` | Decides which libraries the system must provide |
| `src/sysneeds/distro.py` | Package maps, distro detection, library directories |
| `src/sysneeds/cli.py` | Arguments and output |
| `tools/build_index.py` | Builds the maps from distro indexes |
| `tests/e2e/run.sh` | Runs in clean containers in CI: import fails, install, import works |

Tests build their own ELF files (`tests/elfbuilder.py`), so no compiler is needed. Write the
failing test first.

## A package name is wrong

1. Add the correct name to `tools/overrides.toml`, with a comment saying what goes wrong.
2. With Python 3.11+, run `python tools/build_index.py debian:13` (the distro you changed).
3. In the pull request, show the output of `dpkg -S`, `dnf provides`, `apk search so:` or
   `pacman -F` that proves it.

## A distro is missing

If it uses one of the known index formats, add it to `tools/distros.toml` and run the builder.
A new family also needs a parser in `tools/build_index.py` and an install command in
`src/sysneeds/distro.py`.

The files in `src/sysneeds/data` are generated. Do not edit them by hand.
