# Changelog

## Unreleased

A wider run of `tests/e2e/pip-source.sh`: 28 more PyPI packages with native code, on Fedora 45
and Debian 13, the failures sorted by `tools/triage.py` (Jev). On Fedora, pkgpls got 13 of the 19
builds that needed a system package through; with these fixes, 18 (the last is mpi4py, whose MPI
Fedora keeps off the PATH). On Debian it now names the right package for all 22; two still do not
build, for reasons outside pkgpls (pymssql wants a newer FreeTDS than Debian 13 has). On Alpine 3.25,
22 of the 28 build (h5py rerun with the fix below), and pkgpls names the right package for every one that needed a system package
(pysmbc, pycups and pymssql install it in a sandbox but stop on its scripts); Jev put the other
three down to gdal's version, a header Python 3.11 removed (sasl) and no systemd.
`tests/e2e/gem-source.sh` on Fedora 45 went from 0 of 11 gems to 10.

- `mpc.h` and `-lmpc` (gmpy2) are libmpc's development package everywhere. On Fedora and openSUSE
  `-lmpc` named `xfce4-mpc-plugin`, whose panel plugin is also called `libmpc.so`.
- `leveldb/db.h` (plyvel) and FreeTDS's `sqlfront.h` and `sybdb.h` (pymssql), which have no
  pkg-config module on most releases.
- `libhdf5.so: cannot open shared object file` (h5py) names `hdf5-devel`, not `hdf5`: a program
  that opens the bare name needs the file the linker uses, from the development package. Names
  with a number (`libportaudio.so.2`) are unchanged. `-lhdf5` now has an answer too. The same
  for musl's `Error loading shared library libhdf5.so`: on Alpine it had named `hdf5`.
- `proj executable not found` (pyproj) names the `proj` program.
- `mpi.h` (mpi4py) where the MPI compilers land on the PATH: `mpi-default-dev` on Debian and
  Ubuntu, `openmpi-dev` on Alpine, `openmpi` on Arch.
- From Epic-Drytu's gem run on Fedora 45 ([#19](https://github.com/lucas-gonzales-dev/pkgpls/pull/19)),
  which also makes `tests/e2e/gem-source.sh` run on Fedora and Alpine: `cannot read spec file
  '/usr/lib/rpm/redhat/redhat-hardened-cc1'` names `redhat-rpm-config` (`amazon-rpm-config` on
  Amazon Linux), which `--setopt=install_weak_deps=False` leaves out and every C extension then
  needs; and Ruby's `No such file or directory - which (Errno::ENOENT)` names `which`.
- `dpkg-architecture: command not found` is left out outside Debian and Ubuntu. pygame runs it to
  learn where Debian keeps libraries and goes on without it, and on Fedora pkgpls had named `dpkg-dev`.

A wider run of `tests/e2e/npm-source.sh` as well: 17 more npm packages with native code (mdns,
node-hid, pcap, authenticate-pam, sd-notify, gphoto2, krb5, pcsclite, midi, dbus and others) on
Debian 13 and Fedora 45. Jev put 3 of the Debian failures down to a missing package that pkgpls
had no answer for; with these fixes all three get past it: gphoto2 and pcsclite build, and taglib3 gets its
cmake, git, Boost and zlib before it stops on a C++ error of its own. The rest
are the packages' own: libxslt does not build with today's Node, imagemagick-native wants the
ImageMagick 6 that Debian 13 no longer has, and taglib3 is too old for Fedora's CMake 4.

- `winscard.h` without its `PCSC/` directory (pcsclite), as a build that has pcsc-lite's `-I`
  includes it, names pcsc-lite's development package.
- cmake-js's `CMake executable is not found` names `cmake`, and CMake's `could not find git for
  clone of` names `git` (taglib3).
- `ERROR: libgphoto2 seems not to be installed.`, which gphoto2's install script prints after
  asking pkg-config quietly, names libgphoto2's development package.
- In a whole log with no error pkgpls knows, a header that CMake or configure says it found
  (`-- Looking for stdint.h - found`) is no longer taken for a missing one. taglib3, stopping on
  its own C++ error on Debian, had been told to install `libc6-dev`.

And of `tests/e2e/cargo-source.sh`: 19 more `-sys` crates (GStreamer, Cairo, Pango, GPGME,
pcsc, libmagic, systemd, TPM2, FFmpeg, Tesseract, HDF5 and others) on Fedora 45 and Alpine 3.25.
Jev put 3 of the Fedora failures down to a missing package; libheif-sys only wants one of its
features chosen. With these fixes ffmpeg-sys-next (which had given up after five rounds) and
tesseract-sys build; hdf5-sys gets HDF5 and then refuses Fedora's 2.1, which it is too old for.

- `FFmpeg not found` (ffmpeg-sys-next) names all seven FFmpeg development packages at once. The
  crate asks pkg-config for one library at a time, so on Fedora, where each is its own package,
  it took a round per library and ran out of rounds.
- hdf5-sys's `Unable to locate HDF5 root directory and/or headers` names HDF5's development
  package.
- bindgen's `ClangDiagnostic(... fatal error: 'stddef.h' file not found` (tesseract-sys) names
  `clang`: libclang finds the headers it ships through the clang program, so with `clang-libs`
  alone (or `clang23-libclang` on Alpine) they stay missing. The same for `'limits.h'`, which
  glibc's own limits.h goes on to (ffmpeg-sys-next), and which had named glibc's headers.

From Epic-Drytu's R run on Fedora 45 ([#23](https://github.com/lucas-gonzales-dev/pkgpls/pull/23)),
which also makes `tests/e2e/r-packages.sh` run on Fedora and Alpine (24 of its 25 CRAN packages
built on Fedora): `libudunits2.so was not found` (units) names udunits2's development package on
Fedora, RHEL (EPEL), openSUSE and Alpine, where only its runtime library was known.

## 0.5.7 (2026-12-21)

Fewer tool calls for agents. In the Gemini runs of [docs/benchmark.md](docs/benchmark.md), most
of the calls with pkgpls were not answers: reading the tools' schemas, asking `find_package`
again with the distro, one call per library, `scan_files` once per release, then `dpkg -l`.

- `find_package` over MCP answers for this machine's release when no distro is given, as
  `scan_files` did; `"distro": "all"` gives every release.
- `verify_packages` says which packages are installed already (apt for now).
- The tool descriptions and the instructions ask for the whole output in one call, one
  `verify_packages`, and `where_runs` instead of `scan_files` for each release.
- `GEMINI.md` lists each tool's arguments, so Antigravity need not read the schema files first.
- The agent hook can ask a fast classifier (TypeSafe's Jev, or a model served on this machine)
  whether a command hit the error it shows or only read it, and stay quiet on the second
  (`pkgpls.gate`). Off unless `PKGPLS_GATE_URL` is set. On 63 real firings, 24 of them noise, it
  silenced 13 of the noise and none of the 39 that helped, for 0.2 s when the hook would speak.

## 0.5.6 (2026-12-21)

- `-lstdc++` (a cgo package wrapping C++, such as grocksdb) is `gcc-c++` on Fedora, RHEL, Amazon
  Linux and openSUSE: their `libstdc++-devel` has the headers, but `libstdc++.so` comes with
  `gcc-c++`. Found by rerunning Epic-Drytu's Go test on Fedora 45
  ([#16](https://github.com/lucas-gonzales-dev/pkgpls/pull/16)).
- pkgconf's short error, `Package 'gdk-3.0' not found` with nothing else, names the module. gotk3's
  build log on Fedora had only that, and pkgpls read nothing in it.
- `tools/triage.py` sorts the builds an e2e run could not finish by why they failed (a missing
  package, a version too old, a bug in the package, the environment) with TypeSafe's Jev, and shows
  what pkgpls reads in the logs of the missing ones. On 18 hand-labelled logs (`tests/triage/`) it
  agrees on 17, in about 0.2 s each, and the one it missed it gave 0.19 confidence. Optional: it
  needs a TypeSafe key, and does nothing without one. The short pkgconf error above is the first
  rule it found.
- `find --distro` answers from that release's map alone when it has the name. It read all 22
  maps first, which made the first error of a session wait 1.3 to 1.7 s on a cold disk; the
  profile goes from 1.7 s to 0.25 s.
- [docs/benchmark.md](docs/benchmark.md): five models, two families, with and without pkgpls.
- `tests/agents/run-agy.sh` runs the agent battery on Antigravity's CLI, with Gemini models.
- The Gemini extension and the Claude Code plugin start the MCP server the same way: `pkgpls` if
  it is installed, else `uvx`, else `pipx run`. Installed into Antigravity (`agy plugin install`)
  on a machine without uv, the extension's `uvx` started nothing, and nothing said so.
- `tests/e2e/npm-source.sh` runs on Fedora and Alpine, by Epic-Drytu
  ([#18](https://github.com/lucas-gonzales-dev/pkgpls/pull/18)). Testing it on Alpine 3.25
  showed that npm 12 runs no install script unless `package.json` allows it, so the script
  passed without building anything; it now allows the package under test.
- `tests/agents`: the tasks and the grader of the agent battery in the README, to run with any
  agent CLI.

## 0.5.5 (2026-12-21)

Most of this release comes from one pull request: adjenk ran the PyPI build test on Fedora 45
([#17](https://github.com/lucas-gonzales-dev/pkgpls/pull/17)) and wrote down, for each package
that did not build, what pkgpls said and what was right. Each of the four rows is fixed here.

- `cairo-gobject.h` and `-lcairo-gobject` are `cairo-gobject-devel` on Fedora, not `cairo-devel`.
  A header named after a sub-module of its package's module (`cairo-gobject` of `cairo`) now
  takes that module's package where the release has one. PyGObject builds.
- `-lltdl` has an answer: libltdl has no pkg-config module, and the indexes list `libltdl.so.7`,
  not the `libltdl.so` the linker wants. `-lfoo` is also looked up as `libfoo.so` where an index
  has it. xmlsec builds.
- Names a build tries one after another (`mysqlclient`, `mariadb`, `mysql_config`) give one
  package, not one each: on Fedora, `mysql-devel` and `mariadb-connector-c-devel` conflict and
  dnf refused all three together.
- M2Crypto's `RuntimeError: gcc -E ended with return code 1`, which hides gcc's own message, is
  read as missing OpenSSL headers.
- A package name the package manager does not know, as in `E: Unable to locate package
  libasound2`, gets the package with the same files in this release (`libasound2t64`), from
  apt, dnf, yum, zypper, apk, pacman and xbps. When this release only has another version
  (`libtiff5`, `libtiff6`), it says so instead of naming one that a program built for the old one
  would not run with. A name no release has is said to be unknown, without a link to report it.
- The agent hook cries wolf less: a command that starts with `R=/some/dir; cd $R; ...` counts as
  reading code like any other, and so does `gh`, which shows issues and pull requests that quote
  build logs. Its answers no longer show the internal `bin:` and `package:` prefixes.
- `tests/e2e/pip-source.sh` runs on Fedora and Alpine too, by adjenk
  ([#17](https://github.com/lucas-gonzales-dev/pkgpls/pull/17)).

## 0.5.4 (2026-12-21)

- The Claude Code plugin finds pkgpls in `~/.local/bin`, where pipx puts it, also when the PATH
  lacks it. In a desktop app opened before that directory existed, the MCP server failed to start
  and the hook did nothing, without a word.
- Reads a header that was looked for and is not there: `ls: cannot access '/usr/include/gdbm.h'`.
  Agents look before they compile, and in the first test with a real session the hook saw that
  output and said nothing.
- Reads the message that Ubuntu's interactive shell prints for a missing program, in any
  language: `Command 'pipx' not found, but can be installed with:`. A typo (`did you mean`) is
  not taken for one.
- Reads a missing program, compiler or library in the words of 20 more tools, among them make,
  zsh, fish, BusyBox, CMake, Meson, autoconf, node-gyp, npm, rustc, Java, Ruby, Cabal, Zig, mold
  and .NET. Of 62 errors collected from such tools, 17 got the right package before and 52 do now.
- The agent hook cries wolf less: it ignores an error that a command only quotes from source code
  (`grep`, `git diff`), and a program that is installed on this machine.
- The hook also reads the output that Codex, Gemini CLI and Qwen Code hand to a hook. This was
  tested with payloads written from their documentation, not yet inside those programs.
- The MCP server takes the arguments that smaller models tend to send: a list written as text,
  arguments as a JSON string, and a distro called `Ubuntu 24.04 LTS`, `noble` or
  `debian:trixie-slim`.
- `tests/e2e/go-source.sh` runs on Fedora and Alpine too, by Harshil Srivastava
  ([#16](https://github.com/lucas-gonzales-dev/pkgpls/pull/16)).

## 0.5.3 (2026-12-21)

- Faster when a release lacks some of the libraries: each map is opened once, not once per missing
  library, and a library is looked up by its name instead of reading the whole map. `check` on
  PyQt6 (255 native files) went from 2.7 s to 1.0 s, with the same output.
- The README, the package description, the plugin, the extension and the registry entry say what
  pkgpls does today. The speed table was measured again: `find` takes about 0.35 s, not the 0.15 s
  that it said, and the package takes about 8 MB, not 3.
- A test keeps the version that every page names, and some of the README's examples, in step.

## 0.5.2 (2026-12-21)

- The README, and so the page on PyPI, says what is new.

- Tells a library that is missing from one that is there with a version the build does not take.
  pkgconf's `Package 'glib-2.0' has version '2.84.4', required version is '>= 2.990'` got no
  answer, and CMake's `Could NOT find ZLIB: Found unsuitable version` got the package that was
  already installed. `find`, the MCP server and the agent hook now say which version is needed,
  which one is there, and that installing it again changes nothing. Reads pkgconf, pkg-config,
  Meson, CMake and confluent-kafka-go. The hook says it only when the command failed, as an
  optional dependency may be too old without harm.

## 0.5.1 (2026-12-20)

- `_dbm` and `_gdbm` of a Python built from source get their package on every release
  ([#1](https://github.com/lucas-gonzales-dev/pkgpls/issues/1)): `gdbm.h` and `ndbm.h` are in
  the tables, as gdbm has no pkg-config module. On RHEL 9 and 10, `gdbm-devel` is in CRB, and
  the command enables it.
- Rust crates on Fedora 45 and Alpine 3.25 ([#10](https://github.com/lucas-gonzales-dev/pkgpls/issues/10)):
  all 12 of `tests/e2e/cargo-source.sh` build on both, and the script now runs on Debian,
  Fedora and Alpine. On Alpine, `mysqlclient.pc` gives `mariadb-connector-c-dev`, whose
  `mysql_config` mysqlclient-sys and Python's mysqlclient use.
- Go with cgo ([#11](https://github.com/lucas-gonzales-dev/pkgpls/issues/11)). Go's own error for
  a missing program, `exec: "pkg-config": executable file not found in $PATH`, is read: cgo runs
  pkg-config, and without it 9 of 15 packages got no answer. Now 12 of the 15 build in a clean
  Debian 13 (`tests/e2e/go-source.sh`); the other 3 need newer RocksDB or librdkafka than
  Debian has, or fail in their own code.
- `CXXABI` and `GCC` symbol versions are compared too, besides GLIBC and GLIBCXX
  ([#2](https://github.com/lucas-gonzales-dev/pkgpls/issues/2)). A program built with a newer
  GCC can need `CXXABI_1.3.15` from libstdc++ or `GCC_14.0.0` from libgcc_s: `scan`, `check` and
  `where` say which releases lack them, and `find` and the agent hook explain them, as for glibc,
  instead of offering a package. Each release's values were read from its own libstdc++ and
  libgcc_s. Checked against `ldd` on six clean systems: 5280 verdicts out of 5280 the same,
  `tools/loader_agreement.py`.
- Fedora 44 and 45 and openSUSE Leap 15.6 are read with their update repositories. A clean
  openSUSE 15.6 has GCC 15's libstdc++, not the release day's, and pkgpls said a GCC 14 program
  would not run there when it does. Leap 15.6's index is also no longer mixed with other CPUs'
  packages (453 entries such as `ld64.so.1`).
- `scan` follows `dlopen` in native files ([#3](https://github.com/lucas-gonzales-dev/pkgpls/issues/3)).
  A native file that imports `dlopen` is read for the library names written in it, which are
  listed apart, as possibly opened, like those of Python code. A library the wheel already
  bundles, under the name auditwheel gives it, is left out. On five real wheels: pygame 16
  names that SDL loads (X11, Wayland, OpenGL, EGL), OpenCV `libOpenCL.so.1`, and nothing false.
  The search starts with a literal `lib`, so a 343 MB wheel takes 1.2 s, not 10.
- ARM64 ([#4](https://github.com/lucas-gonzales-dev/pkgpls/issues/4)). On an aarch64 machine, and
  with `--arch aarch64` for `scan` and `where`, the answers come from each release's ARM64 index:
  21 releases (Arch Linux has no official port). Only what differs from x86-64 is shipped, 324 KB
  in all: on Debian 13, 244 entries that exist only on ARM64 or differ, such as the ARM64 loader
  and Arm NN, and 1,742 x86-64 ones, such as libquadmath, that are no longer suggested there.
  `tools/build_index.py --arch aarch64` builds them, and openSUSE Leap's RPMs, one repository
  for every CPU, are now read for the CPU asked for.
- A pre-commit hook, `pkgpls-check`, that runs `pkgpls check` on the paths in its `args`
  ([#7](https://github.com/lucas-gonzales-dev/pkgpls/issues/7)).
- When no release packages a library, `find` prints a link to a "wrong or missing package" issue
  with the distro and the library already filled in. Nothing is sent: the link is only printed.
- One-click install in Cursor and VS Code (buttons in the README, running `uvx pkgpls mcp`), and
  a Gemini CLI extension: `gemini extensions install https://github.com/lucas-gonzales-dev/pkgpls`.
- Reads errors in 19 languages. On a machine set to Portuguese, Spanish, German, Russian, Chinese
  or Japanese, bash, the loader, GCC and ld write their errors in that language
  (`comando não encontrado`, `erro fatal`, `Datei oder Verzeichnis nicht gefunden`); the words
  come from their own catalogs at the Translation Project
  ([tools/build_translations.py](tools/build_translations.py)).
- Names the package for a missing program, as a multi-distro command-not-found:
  `bash: protoc: command not found` gives protobuf-compiler on Debian and Fedora, protoc on
  Alpine, protobuf on Arch. Programs come from the same indexes as libraries, for 21 releases
  (Void's index has no file lists), and are read only when a program is missing, so library
  lookups stay as fast ([#9](https://github.com/lucas-gonzales-dev/pkgpls/issues/9)).
- Reads the failures of R packages built from source: a missing library file
  (`Configuration failed because libudunits2.so was not found`), `pkg-config knows about X... no`
  and autoconf's `checking for f in -lX... no`. Measured on 25 CRAN packages in a clean Debian 13:
  all 25 build and load ([tests/e2e/r-packages.sh](tests/e2e/r-packages.sh)).
- Reads the failures of Python packages built from source: Meson's two newer wordings
  (`Dependency "cairo" not found (tried pkg-config)`, `is required but not found`), lxml, Pillow,
  xmlsec, mysqlclient and pycurl. Measured with pip on 15 PyPI packages in a clean Debian 13:
  14 build, up from 5 ([tests/e2e/pip-source.sh](tests/e2e/pip-source.sh)).
- Measured with npm on 12 packages with native code in a clean Debian 13: 10 build; the other two
  need a newer curl and a fix for GCC 14 ([tests/e2e/npm-source.sh](tests/e2e/npm-source.sh)).
  On Debian and Ubuntu, `gssapi/gssapi.h` (the `krb5-gssapi` module) now gives libkrb5-dev, MIT
  Kerberos, not heimdal-dev, which keeps its headers where compilers don't look.
- Reads Ruby gem failures (mkmf): `checking for -lX... no`, `checking for f() in -lX... no`,
  `checking for pkg-config for X... not found`, and rmagick's `Can't find the ImageMagick library`.
  When the output points to an `mkmf.log`, the last check in it, the one that stopped the build,
  is read first: from the command line, the MCP server and the Claude Code hook. Only regular
  files are read, and only their last megabyte. Measured on 11 gems in a clean Debian 13: all 11
  build, up from 6 ([tests/e2e/gem-source.sh](tests/e2e/gem-source.sh)).
- Reads Rust build scripts better. When pkg-config itself is missing, the module it was asked
  for is named too (`pkg-config --libs --cflags alsa` gives pkg-config and libasound2-dev at
  once). mysqlclient-sys's `Did not find a compatible version of libmysqlclient` and clang-sys's
  (and bindgen's) `couldn't find any valid shared libraries matching: ['libclang.so'` are read,
  and on Debian and Ubuntu `libclang.so` gives libclang-dev. Measured with cargo on 12 crates in
  a clean Debian 13: the 7 that need a system library all build after one install
  ([tests/e2e/cargo-source.sh](tests/e2e/cargo-source.sh)).
- A library asked for without a version is the newest one even when its version has dots:
  `libclang.so` gives Fedora's clang-libs (libclang.so.21.1), not the clang17-libs compat package.
- `checking for brew... no` and other package managers a build looks for are not missing
  programs, and `-lgit2...` is not a library name.
- A log that is not UTF-8 (from a Latin-1 machine, or with binary in it) is read, where it
  stopped with a traceback.
- Any missing `*-config` program is read, and 91 of them lead to a package (gsl-config,
  gdal-config, geos-config, krb5-config, sdl2-config, mysql_config...), mapped from Debian's file
  index.
- Maps refreshed on 19 December 2026: 11 of the 22 changed since 0.5.0, mostly new library
  versions (Arch rebuilt its Haskell packages).
- A log that names both `Magick++.h` and the `Magick++` module gives one package, not two that
  conflict.

## 0.5.0

- A Claude Code plugin. After each shell command, its hook reads the output; when the command
  failed for a missing library, header or module, it names the package for this machine's
  release, checks where the package manager would take it from, and gives Claude the install
  command. Nobody has to paste the error. Normal output costs about 0.08 s.
- `pkgpls verify` and the MCP tool `verify_packages` tell, for each package, which repository
  this machine would install it from and whether that repository's signatures are checked:
  official, third-party, unsigned or not found. They read apt, dnf (4 and 5), apk, pacman,
  zypper and xbps, without root and without changing anything.
- The MCP server tells agents to call `find_package` themselves when a command fails, to install
  only official packages and to ask the user before any other.
## 0.4.0

- Renamed from sysneeds to pkgpls: the package, the command, the module and the repository.
  The old command name is gone; `pip install sysneeds` now installs pkgpls.
- Package names are checked each time a map is read, not only when it is built, so a tampered map
  cannot put a shell command into an install line.
- The MCP server refuses requests over 4 MiB of text or 256 paths, and survives messages nested
  too deeply to parse.
- The build backend is pinned and builds are reproducible. Workflow checkouts no longer keep the
  GitHub token. SECURITY.md lists the threats and the defence against each.

## 0.3.0

- `pkgpls mcp` serves `find`, `scan` and `where` to coding agents over the Model Context
  Protocol, in its stateless 2026-07-28 version and the earlier ones. The tools only read.
- `find` reads build errors: missing C headers from GCC and Clang, `-lfoo` from the linker,
  pkg-config modules from pkg-config, Meson and Cargo, and `pg_config` and other `*-config`
  programs. A header leads to the package with its development files on every distro.
- `find` takes a whole build log on stdin and keeps only what its errors name.
- `find` reads CMake (`Could NOT find ZLIB`, missing `Qt6Config.cmake`) and autoconf
  (`checking for zlib.h... no`) errors. 1,078 CMake package names lead to their packages.
- `find` reads Rust's `openssl-sys`, R's configure scripts, cffi's names such as `gobject-2.0-0`,
  and the ways build tools say that `pkg-config` itself is missing.
- CUDA libraries such as `libcudnn.so.9` lead to NVIDIA's wheels on PyPI, one per CUDA release, read
  from the wheels themselves. Libraries of the NVIDIA driver, such as `libcuda.so.1`, are never
  matched to a distro package: pkgpls explains where they come from.
- `find` reads what a Python built from source lacks: pyenv's warnings, CPython's `configure`
  lines and `No module named '_lzma'`. `No module named '_tkinter'` alone gets no answer, because
  the system Python packages tkinter apart.
- In a whole configure log, probes such as `checking for bluetooth.h... no` are used only when
  nothing else names what is missing, since configure scripts probe for many optional headers.
- When a release lacks a library that others ship, such as `libssl.so.1.1` on Ubuntu 24.04,
  `find` and `scan` say which version the release has, that the program was built for an older or
  newer release, and which releases ship it, instead of "not found".
- `scan` and `check` list libraries that Python code opens by name with `ctypes` or `cffi`, apart
  from the others, because they can be optional.
- RHEL family: packages that are only in CRB or EPEL are marked, and the install command enables
  the repository.
- `find --format packages` prints only package names, and `find --format json` adds the install
  command for each distro.
- Answers come about twice as fast: the maps are searched as text instead of being parsed.
- openSUSE: packages cut down for building the distro (`-mini`) and 32-bit packages are no longer
  suggested.

## 0.2.0

- `pkgpls find` names the package behind a library or a pasted error, on every distro.
- `pkgpls where` tells which distros can run a program, and why not.
- `scan` and `check` fail when a file needs a newer GLIBC or GLIBCXX than the system has.
- New distros: RHEL, Rocky, AlmaLinux and CentOS Stream 8 to 10, Amazon Linux 2023, openSUSE Leap
  and Tumbleweed, Void, Wolfi, Debian 11 and Ubuntu 20.04. Derivatives such as Linux Mint are
  recognised by the base they declare.

- Files that change, shrink or vanish during a scan no longer stop it.
- Forbidden paths, system files that are not UTF-8, narrow terminal encodings, closed pipes, full
  disks and Ctrl+C end with a clear result instead of a traceback.
- A crafted file can no longer use more than a few megabytes of memory.
- Kernel files that block their reader, such as `/proc/kmsg`, are skipped.
- The Action no longer imports Python modules from the project it scans.
- Library names can no longer imitate GitHub Actions log commands or break the job summary.
- Install commands for the current machine leave out `-y`.
- `libjack.so.0` maps to the default `libjack-jackd2-0`. `libjack0` would make apt remove it. The
  same goes for `libappindicator3.so.1`, `libc++.so.1` and `libomp.so.5`.
- Maps no longer name a fixed version of the NVIDIA driver.
- Unattended apt commands include `--no-remove`.
- Packages that Ubuntu no longer publishes are left out of the maps.

## 0.1.0

First release: `scan` and `check` for Debian, Ubuntu, Fedora, Alpine and Arch, and a GitHub Action.
