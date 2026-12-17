# sysneeds

**Know which system packages your project needs before production tells you.**

`pip install` succeeds, the image builds, and then:

```text
ImportError: libodbc.so.2: cannot open shared object file: No such file or directory
```

Native modules expect libraries that pip and npm do not install, and every distro gives the
package a different name. `sysneeds` reads your binaries and tells you what to install:

```console
$ sysneeds scan .venv --distro debian:13
Needed on debian:13 (1 native file scanned):

  libgcc-s1   libgcc_s.so.1   .venv/lib/python3.13/site-packages/pyodbc.cpython-313-x86_64-linux-gnu.so
  libodbc2    libodbc.so.2    .venv/lib/python3.13/site-packages/pyodbc.cpython-313-x86_64-linux-gnu.so
  libstdc++6  libstdc++.so.6  .venv/lib/python3.13/site-packages/pyodbc.cpython-313-x86_64-linux-gnu.so

apt-get install -y --no-install-recommends libgcc-s1 libodbc2 libstdc++6
```

Ask for `--distro fedora` or `--distro arch` on the same machine and you get their names. Alpine
uses another C library, so it needs an environment installed for musl. Given a glibc one,
`sysneeds` says that it cannot run there.

- **Any distro from any machine.** Debian, Ubuntu, Fedora, Alpine and Arch, with no container.
- **Never runs your binaries.** Files are parsed, not loaded.
- **Offline.** The maps come from the official distro indexes and ship inside the package.
- **Small.** Pure Python 3.10+, no dependencies, about 1 MB.

## Install

```bash
pipx install sysneeds
```

## Use it

**Fail the image build instead of the deploy.** `check` looks at the current system and exits 1
when a library is missing:

```dockerfile
RUN pip install -r requirements.txt
RUN pip install sysneeds && sysneeds check /usr/local/lib/python3.13/site-packages
```

**Get only the package names**, for scripts:

```bash
apt-get install -y $(sysneeds scan .venv --distro debian:13 --format packages)
```

**In GitHub Actions**, with a report in the job summary:

```yaml
- uses: lucas-gonzales-dev/sysneeds@v0.1.0
  with:
    paths: .venv
    distro: debian:13
```

**Only what your app really loads.** A directory scan includes optional plugins. Point at one
file and `sysneeds` follows just the libraries it loads. For PyQt6, that is 12 packages for
Widgets instead of more than 50 for the whole bundle:

```bash
sysneeds scan .venv/lib/python3.13/site-packages/PyQt6/Qt6/lib/libQt6Widgets.so.6
```

It works on anything made of ELF files: virtualenvs, `node_modules`, unpacked releases, plugins.

| Option | Meaning |
|---|---|
| `--distro NAME[:VERSION]` | Target of `scan`. Without a version, the newest. Default: this system |
| `--arch ARCH` | Target CPU of `scan`, as printed by `uname -m`. Default: this system |
| `--ignore GLOB` | Skip matching libraries or files, for example `--ignore 'libcuda*'`. Repeatable |
| `--format text\|packages\|json` | Output format |

| Exit code | Meaning |
|---|---|
| 0 | Done. For `check`, nothing is missing |
| 1 | `check` found missing libraries or unreadable files, or the files are built for the wrong C library |
| 2 | Wrong arguments |

## How it compares

| | sysneeds | `ldd` + `apt-file` | `auditwheel` |
|---|---|---|---|
| Names the package to install | yes | yes, one library at a time | no |
| Answers for another distro | yes | no | no |
| Reads files without the loader | yes | no, `ldd` invokes it | yes |
| Purpose | what to install | debugging one machine | making wheels portable |

Median of 5 runs on a 2-core machine, against running `ldd` on every native file:

| | Native files | `sysneeds check` | `ldd` |
|---|---|---|---|
| pillow | 26 | 0.20 s | 0.19 s |
| opencv-python | 39 | 0.20 s | 0.44 s |
| PyQt6-Qt6 | 255 | 0.58 s | 3.37 s |
| vtk | 376 | 0.43 s | 4.62 s |
| 11 PyPI packages together | 815 | 0.88 s | 9.81 s |

For a single file `ldd` is faster, because Python takes longer to start (0.16 s against 0.01 s).

Both found the same missing libraries in 10 of those 11 packages. In the other, pygame, `ldd`
reported 25 libraries that are inside the wheel, because it looks at each file alone. pygame
imports fine on that machine.

The Ubuntu 24.04 map was compared with `dpkg -S` for all 954 libraries of a desktop install: 952
name the same package and 2 name an equivalent one (`libjack0` for `libjack-jackd2-0`).

## Limits

- **Libraries opened at run time with `dlopen`** (`ctypes`, `cffi`, many GPU stacks) are not
  recorded in the file, so they cannot be seen. A clean result is not a proof.
- **Optional plugins look required.** A Qt bundle carries database drivers you may never load.
  Scan the file you load instead of the directory, or `--ignore` the plugins.
- **A library found anywhere in the scanned files counts as bundled.** Scan one environment at a
  time.
- **The maps are built from x86-64 indexes.** Package names are nearly always the same on other
  CPUs.
- **Versions are not compared.** `GLIBC_2.38 not found` is another problem, which
  [bincompat](https://github.com/alexander-src/bincompat) covers.

## Contributing

Wrong package name? Missing distro? Both are small changes: see [CONTRIBUTING.md](https://github.com/lucas-gonzales-dev/sysneeds/blob/main/CONTRIBUTING.md).

## License

MIT
