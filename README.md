<h1>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/lucas-gonzales-dev/sysneeds/main/assets/logo-dark.svg">
    <img alt="sysneeds" src="https://raw.githubusercontent.com/lucas-gonzales-dev/sysneeds/main/assets/logo-light.svg" width="455">
  </picture>
</h1>

**Paste the error, get the package. On 22 Linux releases at once, without a container.**

```console
$ sysneeds find "ImportError: libGL.so.1: cannot open shared object file: No such file or directory"
libGL.so.1

  alpine       3.24 3.25                mesa-gl
  amazonlinux  2023                     libglvnd-glx
  arch                                  libglvnd
  debian       11 12 13                 libgl1
  fedora       44 45                    libglvnd-glx
  opensuse     15.6 16.0 16.1           libglvnd
  rhel         8 9 10                   libglvnd-glx
  tumbleweed                            libglvnd
  ubuntu       20.04 22.04 24.04 26.04  libgl1
  void                                  libglvnd
  wolfi                                 libglvnd

On ubuntu:24.04:

apt-get install --no-install-recommends libgl1
```

Better still, ask before it breaks:

| Question | Command |
|---|---|
| What is this error asking me to install? | `sysneeds find "<error>"` |
| Where will this program run? | `sysneeds where ./app` |
| What goes in my Dockerfile? | `sysneeds scan .venv --distro debian:13` |
| Is this machine or image complete? | `sysneeds check .venv` |

## Install

```bash
pipx install git+https://github.com/lucas-gonzales-dev/sysneeds
```

Python 3.10 or newer, no dependencies, about 2 MB. It works offline, because the package maps ship
with it.

## Why

`pip install` succeeds. The image builds. Then the first import fails in production, because a
compiled file wants a system library that nobody mentioned. pip and npm cannot install those
libraries, and do not tell you about them.

The error names a file, not a package, and every distro names the package differently. So you search
the web, guess, rebuild, and meet the next missing library. Coding agents do the same loop, only
faster.

Nobody needs to guess. Every binary lists what it needs, and every distro publishes which package has
it. `sysneeds` joins the two.

## Use

### `where`: will it run there?

`version 'GLIBC_2.38' not found` cannot be fixed by installing something, so it is better to know
before you ship:

```console
$ sysneeds where /usr/bin/ssh   # from Ubuntu 24.04
no     alpine:3.24       built for glibc
no     alpine:3.25       built for glibc
no     amazonlinux:2023  needs GLIBC_2.38, has 2.35
maybe  arch              not packaged: libselinux.so.1
no     debian:11         needs GLIBC_2.38, has 2.31
no     debian:12         needs GLIBC_2.38, has 2.36
yes    debian:13         libgssapi-krb5-2 libselinux1 libssl3t64 zlib1g
yes    fedora:44         krb5-libs libselinux openssl-libs zlib-ng-compat
yes    fedora:45         krb5-libs libselinux openssl3-libs zlib-ng-compat
yes    opensuse:15.6     krb5 libopenssl3 libselinux1 libz1
yes    opensuse:16.0     krb5 libopenssl3 libselinux1 libz1
yes    opensuse:16.1     krb5 libopenssl3 libselinux1 libz1
no     rhel:8            needs GLIBC_2.38, has 2.28
no     rhel:9            needs GLIBC_2.38, has 2.35
yes    rhel:10           krb5-libs libselinux openssl-libs zlib-ng-compat
yes    tumbleweed        krb5 libopenssl3 libselinux1 libz1
no     ubuntu:20.04      needs GLIBC_2.38, has 2.31
no     ubuntu:22.04      needs GLIBC_2.38, has 2.35
yes    ubuntu:24.04      libgssapi-krb5-2 libselinux1 libssl3t64 zlib1g
yes    ubuntu:26.04      libgssapi-krb5-2 libselinux1 libssl3t64 zlib1g
yes    void              libcrypto3 libselinux mit-krb5-libs zlib
yes    wolfi             krb5-libs libcrypto3 libselinux zlib
```

`yes` comes with the packages to install, `no` with the reason, and `maybe` with the libraries that
the distro does not package.

### `scan`: what does that distro need?

```console
$ sysneeds scan .venv --distro fedora:45
Needed on fedora:45 (1 native file scanned):

  libgcc     libgcc_s.so.1   .venv/lib/python3.12/site-packages/pyodbc.cpython-312-x86_64-linux-gnu.so
  libstdc++  libstdc++.so.6  .venv/lib/python3.12/site-packages/pyodbc.cpython-312-x86_64-linux-gnu.so
  unixODBC   libodbc.so.2    .venv/lib/python3.12/site-packages/pyodbc.cpython-312-x86_64-linux-gnu.so

dnf install -y libgcc libstdc++ unixODBC
```

In a script, take only the names:

```bash
apt-get install -y --no-remove $(sysneeds scan .venv --distro debian:13 --format packages)
```

A directory includes plugins that you may never use. Point at one file to follow only what it loads:
an application that imports `QtWidgets` needs 12 packages on Debian 13, against 72 for all of PyQt6.

### `check`: stop a broken image at build time

It looks at the system it runs on and exits 1 when something is missing:

```dockerfile
FROM python:3.13-slim
RUN apt-get update && apt-get install -y --no-install-recommends git libodbc2
RUN pip install pyodbc
RUN pip install git+https://github.com/lucas-gonzales-dev/sysneeds \
 && sysneeds check /usr/local/lib/python3.13/site-packages
```

### GitHub Actions

The report also goes to the job summary:

```yaml
- uses: lucas-gonzales-dev/sysneeds@main # pin a commit or a release
  with:
    paths: .venv
    distro: debian:13
```

### Coding agents

Agents write package names from memory, and a name that is right for one distro fails on the next. Put
this in your `AGENTS.md` or `CLAUDE.md`:

```markdown
When a shared library or a GLIBC version is missing, do not guess the package. Run
`sysneeds find "<error>"`. Before you write the system packages of a Dockerfile, run
`sysneeds scan <virtualenv or binary> --distro <base image> --format json`.
```

### Reference

Files and directories can be mixed: virtualenvs, `node_modules`, unpacked releases.

| Option | Commands | Meaning |
|---|---|---|
| `--distro NAME[:VERSION]` | `find` `scan` | One target. Without a version, the newest |
| `--arch ARCH` | `where` `scan` | Target CPU, as printed by `uname -m`. Default: this system |
| `--ignore GLOB` | `where` `scan` `check` | Skip matching libraries or files. Repeatable |
| `--format text\|json` | all | `scan` and `check` also have `packages` |

| Exit code | Meaning |
|---|---|
| 0 | The answer is good: found, it can run, nothing is missing |
| 1 | It is not: a name nobody packages, a release too old, something missing or unreadable |
| 2 | Wrong arguments, or the report could not be written |

## Distros

| | Releases |
|---|---|
| Debian | 11, 12, 13 |
| Ubuntu | 20.04, 22.04, 24.04, 26.04 |
| Fedora | 44, 45 |
| RHEL, Rocky, AlmaLinux, CentOS Stream, Oracle | 8, 9, 10 |
| Amazon Linux | 2023 |
| openSUSE | Leap 15.6, 16.0, 16.1 and Tumbleweed |
| Alpine | 3.24, 3.25 |
| Arch, Void (glibc), Wolfi and Chainguard | rolling |

Linux Mint, Pop!\_OS, Manjaro and other derivatives are recognised by the base they declare. The RHEL
maps only use the repositories that are enabled by default, so not CRB or EPEL. The kernel version
does not matter, because these libraries do not depend on it.

Yours is missing? [It is often a few lines](https://github.com/lucas-gonzales-dev/sysneeds/blob/main/CONTRIBUTING.md#a-distro-is-missing).

## Can I trust the answer?

It was compared with the systems themselves:

- **The loader.** For 1116 programs on 8 distros, `sysneeds` and the real dynamic loader gave the same
  verdict on GLIBC and GLIBCXX versions 8928 times out of 8928.
- **The package manager.** On an Ubuntu 24.04 desktop, 1863 of 1864 library files map to the package
  that `dpkg -S` names, and 1 to an equivalent one.
- **The whole cycle.** In clean images of 19 releases: an import fails, `sysneeds` names the package,
  it is installed, the import works. Debian 11, Ubuntu 20.04 and openSUSE 16.1 only have the maps.
- On 11 PyPI packages with 815 native files, `check` finds the same missing libraries as `ldd` in 10.
  In the other, pygame, `ldd` reports 25 libraries that are inside the wheel, because it looks at
  each file alone. pygame imports fine on that machine.

### What it does to your machine

Nothing. It opens files for reading and prints a report. It writes no files, opens no network
connection and never runs your binaries.

The commands it prints are careful too. For the machine you are on they leave out `-y`, so that you
see the plan first. For a distro you name, apt gets `--no-remove`, so that it stops instead of
removing a package that conflicts. This is not theoretical: on Ubuntu, installing the obvious package
for `libappindicator3.so.1` with `-y` removes the desktop. `sysneeds` names the other one. It also
never names a fixed version of the NVIDIA driver.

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
- **The maps come from x86-64 indexes.** Package names are nearly always the same on other CPUs.
- **Only GLIBC and GLIBCXX versions are compared**, not those of other libraries.
- **NixOS and Gentoo are not covered.** They do not map a library to one installable package.

## Contributing

The most useful report is a wrong answer: [tell us what you ran and what you got](https://github.com/lucas-gonzales-dev/sysneeds/issues/new/choose).
A wrong package name is a one-line fix, and [CONTRIBUTING.md](https://github.com/lucas-gonzales-dev/sysneeds/blob/main/CONTRIBUTING.md) shows
how to run the whole test suite on every distro from a laptop, without Docker.

Related: [auditwheel](https://github.com/pypa/auditwheel) bundles libraries into wheels you publish.
`apt-file`, `dnf provides` and `pkgfile` answer for the distro you are on.

[MIT](https://github.com/lucas-gonzales-dev/sysneeds/blob/main/LICENSE)
