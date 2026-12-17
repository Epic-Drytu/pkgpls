# sysneeds

[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](https://github.com/lucas-gonzales-dev/sysneeds/blob/main/LICENSE)

**Find the system packages your project's native binaries need, on any Linux distro.**

```console
$ python -c 'import pyodbc'
ImportError: libodbc.so.2: cannot open shared object file: No such file or directory

$ sysneeds check .venv
Missing on ubuntu:24.04 (1 native file scanned):

  libodbc2  libodbc.so.2  .venv/lib/python3.12/site-packages/pyodbc.cpython-312-x86_64-linux-gnu.so

apt-get install --no-install-recommends libodbc2
```

Deploying somewhere else? Ask about that distro from the machine you are on:

```console
$ sysneeds scan .venv --distro fedora:45
Needed on fedora:45 (1 native file scanned):

  libgcc     libgcc_s.so.1   .venv/lib/python3.12/site-packages/pyodbc.cpython-312-x86_64-linux-gnu.so
  libstdc++  libstdc++.so.6  .venv/lib/python3.12/site-packages/pyodbc.cpython-312-x86_64-linux-gnu.so
  unixODBC   libodbc.so.2    .venv/lib/python3.12/site-packages/pyodbc.cpython-312-x86_64-linux-gnu.so

dnf install -y libgcc libstdc++ unixODBC
```

## The gap it fills

pip, npm and release archives ship compiled code that links to system libraries, but they cannot
install those libraries or tell you about them. The install succeeds and the program fails when it
first loads the module, often in a slim container image that lacks what your laptop has.

The library name in the error is not a package name, and each distro has its own: `libodbc.so.2` is
in `libodbc2` on Debian, `unixODBC` on Fedora and `unixodbc` on Arch. Projects that meet this often
end up maintaining the list by hand. Playwright, for one, keeps
[a table of over a thousand lines](https://github.com/microsoft/playwright/blob/main/packages/playwright-core/src/server/registry/nativeDeps.ts)
for Ubuntu and Debian.

The answer already exists in two places: every binary lists the libraries it needs, and every distro
publishes which package has each library. `sysneeds` joins the two.

- **No container or root needed**, whichever distro you ask about.
- **It changes nothing.** Your binaries are parsed, never run, and the install command is only printed.
- **Works offline.** The package maps ship with the tool.
- **Pure Python 3.10+, no dependencies**, about 1 MB.

## Install

```bash
pipx install git+https://github.com/lucas-gonzales-dev/sysneeds
```

Supported targets: Debian 12 and 13, Ubuntu 22.04, 24.04 and 26.04, Fedora 44 and 45, Alpine 3.24
and 3.25, and Arch.

## Usage

### Stop a broken image at build time

`check` looks at the system it runs on and exits 1 when a library is missing:

```dockerfile
FROM python:3.13-slim
RUN apt-get update && apt-get install -y --no-install-recommends git libodbc2
RUN pip install pyodbc
RUN pip install git+https://github.com/lucas-gonzales-dev/sysneeds \
 && sysneeds check /usr/local/lib/python3.13/site-packages
```

### Feed a script

```bash
apt-get install -y --no-remove $(sysneeds scan .venv --distro debian:13 --format packages)
```

`--format json` adds the library and the files behind each package.

### List only what you load

Scanning a directory includes plugins you may never use. Point at one file, and `sysneeds` follows
only the libraries that file loads. An application that imports `QtWidgets` needs 12 packages on
Debian 13, against 72 for all of PyQt6:

```bash
sysneeds scan .venv/lib/python3.12/site-packages/PyQt6/QtWidgets.abi3.so --distro debian:13
```

### GitHub Actions

The report also goes to the job summary:

```yaml
- uses: lucas-gonzales-dev/sysneeds@main # pin a commit or a release
  with:
    paths: .venv
    distro: debian:13
```

### Reference

Both commands take any mix of files and directories: virtualenvs, `node_modules`, unpacked releases.

| Option | Meaning |
|---|---|
| `--distro NAME[:VERSION]` | Target of `scan`. Without a version, the newest. Default: this system |
| `--arch ARCH` | Target CPU of `scan`, as printed by `uname -m`. Default: this system |
| `--ignore GLOB` | Skip matching libraries or files, for example `--ignore 'libcuda*'`. Repeatable |
| `--format text\|packages\|json` | Output format |

| Exit code | Meaning |
|---|---|
| 0 | Done. For `check`, nothing is missing |
| 1 | `check` found missing libraries or unreadable files, or the files are built for another C library |
| 2 | Wrong arguments, or the report could not be written |

## How it works

1. Find the ELF files and read the libraries each one declares (`DT_NEEDED`).
2. Set aside the libraries that come with your project, and the C library itself.
3. Look up the rest in a map from library to package. `check` first drops those the system has.

The maps are built by [`tools/build_index.py`](https://github.com/lucas-gonzales-dev/sysneeds/blob/main/tools/build_index.py)
from the indexes that the distros publish, and a weekly job proposes an update when they change.

### What it does to your machine

It opens files for reading and prints a report. It writes no files, opens no network connection and
starts no other program. Commands for the machine you are on leave out `-y`, so that the package
manager shows its plan first. Commands for a distro you name with `--distro` include `-y`, as they go in a
Dockerfile, and for apt also `--no-remove`, so that it stops instead of removing a package that
conflicts. Graphics driver libraries such as `libcuda.so.1` are reported but never tied to a package
on Ubuntu, because the version must match your driver.

### Accuracy

- The Ubuntu 24.04 map was compared with `dpkg -S` for the 1864 library files of a desktop install.
  1863 name the same package and 1 names an equivalent one.
- Every package in the 10 maps was looked up in its distro's repositories, and the whole cycle in
  `tests/e2e/run.sh` passed on all 10: import fails, `sysneeds` names the package, import works.
- On 11 PyPI packages with 815 native files, `check` finds the same missing libraries as `ldd` in 10.
  In the other, pygame, `ldd` reports 25 libraries that are inside the wheel, because it looks at
  each file alone. pygame imports fine on that machine.

### Speed

Median of 5 runs on a 2-core machine, against running `ldd` on each native file:

| | Native files | `sysneeds check` | `ldd` |
|---|---|---|---|
| pyodbc | 1 | 0.16 s | 0.01 s |
| pillow | 26 | 0.20 s | 0.19 s |
| opencv-python | 39 | 0.20 s | 0.44 s |
| PyQt6-Qt6 | 255 | 0.58 s | 3.37 s |
| vtk | 376 | 0.43 s | 4.62 s |
| All 11 packages | 815 | 0.88 s | 9.81 s |

## Limits

- **Libraries opened with `dlopen` are invisible**, because the file does not declare them. This
  includes most uses of `ctypes` and `cffi`, and many GPU stacks. A clean result is not a proof.
- **Any library found among the scanned files counts as bundled.** Scan one environment at a time.
- **Alpine needs files built for musl.** Given an environment installed on Debian, `sysneeds` says
  that it cannot run there instead of listing packages.
- **The maps come from x86-64 indexes.** Package names are nearly always the same on other CPUs.
- **Symbol versions are not compared.** For `GLIBC_2.38 not found`, see
  [bincompat](https://github.com/alexander-src/bincompat).

## Related tools

- `ldd` with `apt-file`, `dnf provides` or `pacman -F` answers the same question by hand, one library
  at a time, for the distro you are on.
- [auditwheel](https://github.com/pypa/auditwheel) is for publishing wheels: it bundles libraries so
  that users do not need them.

## Contributing

A wrong package name is a one-line fix, and a new release of a known distro is a few lines. See
[CONTRIBUTING.md](https://github.com/lucas-gonzales-dev/sysneeds/blob/main/CONTRIBUTING.md), or
[open an issue](https://github.com/lucas-gonzales-dev/sysneeds/issues/new/choose) with the output
you got.

## License

[MIT](https://github.com/lucas-gonzales-dev/sysneeds/blob/main/LICENSE)
