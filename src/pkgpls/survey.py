"""Answer a question for every distro at once."""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from . import distro as distro_module
from .distro import HEADERS, PACKAGES, Distro, Table, find_distro, read_table, supported
from .english import in_english
from .scan import ScanResult, find_too_new, parse_version, scan

# Any dotted name. Whether it is a library is decided by _is_library, because a pattern that
# also required the ".so" would take cubic time on names such as lib.so.so.so.
_DOTTED = r"[\w+-]+(?:\.[\w+-]+)*"
_LIBRARY = rf"(?<![\w.+-]){_DOTTED}"
_HEADER = r"[\w./+-]+\.(?:h|hh|hpp|hxx)"
_MODULE = r"[\w.+-]+"
_CONFIG = r"[\w.+-]+?[-_]config"  # gsl-config, mysql_config
_PROGRAM = r"[\w+-]+"
_PACKAGE = r"[A-Za-z0-9][\w.+-]*(?<![.])"
_LOOKS_PACKAGED = re.compile(r"^lib|[-\d]")  # libasound2, zlib1g-dev, openssl-devel
_QUOTE = "[\"'`\N{LEFT SINGLE QUOTATION MARK}\N{RIGHT SINGLE QUOTATION MARK}]"
_VERSION = re.compile(r"(?<!\w)(GLIBC|GLIBCXX|CXXABI|GCC)_(\d+(?:\.\d+)+)")


def _opened(name: str) -> str:
    """-lhdf5 for libhdf5.so: a program that opens the bare name needs the file the linker uses,
    which comes with the development package (h5py's build). libhdf5.so.310 stays as it is."""
    return f"-l{name[3:-3]}" if name.startswith("lib") and name.endswith(".so") else name


def _library_file(name: str) -> str:
    """libgobject-2.0.so.0 for gobject-2.0-0, libcairo.so.2 for cairo-2, libGL.so for GL."""
    if _is_library(name):
        return name
    name = name.removeprefix("lib")
    numbered = re.fullmatch(r"(.+?)-(\d+)", name)
    return f"lib{numbered[1]}.so.{numbered[2]}" if numbered else f"lib{name}.so"


# A header of what each module of a Python built from source (pyenv, asdf) is built with.
_PYTHON_MODULES = {
    "bz2": "bzlib.h",
    "ctypes": "ffi.h",
    "curses": "ncurses.h",
    "curses_panel": "ncurses.h",
    "dbm": "ndbm.h",
    "gdbm": "gdbm.h",
    "lzma": "lzma.h",
    "readline": "readline/readline.h",
    "sqlite3": "sqlite3.h",
    "ssl": "openssl/ssl.h",
    "hashlib": "openssl/ssl.h",
    "tkinter": "tk.h",
    "uuid": "uuid/uuid.h",
    "zlib": "zlib.h",
    "zstd": "zstd.h",
}
_PYTHON_MODULE = "|".join(_PYTHON_MODULES)
# The system Python packages tkinter apart, so a missing _tkinter can mean either package.
_IMPORTED = "|".join(name for name in _PYTHON_MODULES if name != "tkinter")


def _python_module(name: str) -> str:
    return _PYTHON_MODULES[name.removeprefix("_")]


def _pillow_dependency(name: str) -> str:
    """Pillow names what it lacks by a short name: jpeg, zlib, freetype..."""
    return {"jpeg": "jpeglib.h", "zlib": "zlib.h"}.get(name, f"-l{name}")


def _r_missing(name: str) -> str:
    """R packages name a pkg-config module (libxml-2.0) or the library file (libudunits2.so)."""
    if _is_library(name):
        return f"-l{name.removeprefix('lib').partition('.so')[0]}"
    return f"{name}.pc"


def _cmake_tool(name: str) -> str:
    """CMake names a compiler by its language, C or CXX, and make or Ninja by its generator."""
    tools = {"C": "cc", "CXX": "c++", "Ninja": "ninja", "Unix Makefiles": "make"}
    return f"bin:{tools[name]}"


def _linked(names: str) -> str:
    return " ".join(f"-l{name}" for name in names.split(", "))


def _package_names(names: str) -> str:
    return " ".join(f"package:{name}" for name in names.split())


# How loaders, compilers, linkers and pkg-config say that something is missing.
# Headers that come with the compiler, not with the C library
# (glibc's limits.h includes the compiler's with #include_next)
_CLANG_OWN = ("stddef", "stdarg", "stdbool", "stdatomic", "stdalign", "float", "limits", "iso646")

# The libraries FFmpeg's bindings link by default
_FFMPEG = (
    "libavutil",
    "libavcodec",
    "libavformat",
    "libavfilter",
    "libavdevice",
    "libswscale",
    "libswresample",
)

_ERRORS: list[tuple[re.Pattern[str], str | Callable[[str], str]]] = [
    (re.compile(pattern), kind)
    for pattern, kind in (
        (r"version [`']((?:GLIBC|GLIBCXX|CXXABI|GCC)_\d{1,4}(?:\.\d{1,4}){1,3})' not found", "{}"),
        (rf"({_LIBRARY}): cannot open shared object file", _opened),
        (rf"Error loading shared library ({_DOTTED})", _opened),  # musl
        (rf"({_LIBRARY}) => not found", "{}"),  # ldd
        (rf"fatal error: ({_HEADER}): No such file", "{}"),  # GCC
        (rf"error: {_QUOTE}({_HEADER}){_QUOTE} file not found", "{}"),  # Clang, Swift, Zig
        (rf"Missing \(or bad\) header file: ({_HEADER})", "{}"),  # Cabal
        (rf"No file ({_HEADER}) in /", "{}"),  # LuaRocks
        (  # ls or cat, as an agent looks for a header before it compiles
            rf"/usr/include/(?:[\w]+-linux-[\w]+/)?({_HEADER}){_QUOTE}?: No such file or directory",
            "{}",
        ),
        (rf"cannot find -l({_MODULE})", "-l{}"),  # ld
        (rf"unable to find library -l({_MODULE})", "-l{}"),  # lld
        (rf"mold: (?:fatal|error): library not found: ({_MODULE})", "-l{}"),
        (rf"unable to find dynamic system library '({_MODULE})'", "-l{}"),  # Zig
        (rf"(?:shared|static) library '({_MODULE})' not found", "-l{}"),  # Meson
        (  # Cabal
            rf"Missing \(or bad\) C librar(?:y|ies): ({_MODULE}(?:, {_MODULE}){{0,30}})",
            _linked,
        ),
        (rf"Unable to load shared library '({_DOTTED})' or one of", _library_file),  # .NET
        (r"Couldn't find a valid ICU (package)", "libicuuc.so"),  # .NET
        (r"(cursor0) is needed to load the Qt xcb platform", "libxcb-cursor.so.0"),
        (rf"Dependency {_QUOTE}({_MODULE}){_QUOTE} not found(?:, | \()tried pkg", "{}.pc"),  # Meson
        (rf"Dependency {_QUOTE}({_MODULE}){_QUOTE} is required but not found", "{}.pc"),
        (rf"No package {_QUOTE}({_MODULE}){_QUOTE} found", "{}.pc"),
        (rf"Package {_QUOTE}?({_MODULE}){_QUOTE}? was not found in the pkg-config", "{}.pc"),
        (rf"Package {_QUOTE}({_MODULE}){_QUOTE}, required by [^\n]{{0,200}}?, not found", "{}.pc"),
        # pkgconf's short form, alone in cgo and node-gyp output; not xbps' "in repository pool"
        (rf"Package '({_MODULE})' not found(?! in)", "{}.pc"),
        (rf"The system library {_QUOTE}({_MODULE}){_QUOTE} required by crate", "{}.pc"),  # Cargo
        (
            r"\b(pg_config|curl-config|xml2-config|xslt-config)\b.{0,20}(?:not found|\.\.\. no)",
            "{}",
        ),
        (rf"(?<![\w.+-])({_CONFIG}):? not found", "{}"),
        (rf"(?:Could not run |No such file or directory: {_QUOTE})({_CONFIG})\b", "{}"),
        (
            rf"Could NOT find ({_MODULE})(?![\w.+-]|: Found unsuitable)",
            "cmake:{}",
        ),  # CMake find modules
        (rf"package configuration file provided by {_QUOTE}?\"?({_MODULE})", "cmake:{}"),
        (rf"Configuration failed because ({_MODULE}) was not found", _r_missing),  # R packages
        (rf"pkg-config knows about ({_MODULE})\.\.\. no", "{}.pc"),  # R and autoconf scripts
        # A program, not a library: protoc, h5cc, dot
        (rf"\b(?:ba|da|z)?sh: (?:\w+ )?(?:\d+: )?({_PROGRAM}): (?:command )?not found", "bin:{}"),
        (rf"Failed to run ({_PROGRAM})\b", "bin:{}"),
        (rf"\bzsh: command not found: ({_PROGRAM})(?![\w./+-])", "bin:{}"),
        (rf"\bfish: Unknown command: ({_PROGRAM})(?![\w./+-])", "bin:{}"),
        (
            rf"\benv: (?:can't execute )?{_QUOTE}({_PROGRAM}){_QUOTE}: No such file or directory",
            "bin:{}",
        ),
        (
            rf"\bmake(?:\[\d+\])?: (?!GNUmakefile|[Mm]akefile)({_PROGRAM}):"
            r" (?:No such file or directory|Command not found)",
            "bin:{}",
        ),
        (r"no acceptable (C) compiler found", _cmake_tool),  # autoconf
        (r"No CMAKE_(C|CXX)_COMPILER could be found", _cmake_tool),
        (r"build program corresponding to \"(Ninja|Unix Makefiles)\"", _cmake_tool),
        (rf"Program '({_PROGRAM})' not found or not executable", "bin:{}"),  # Meson
        (rf"Unknown compiler\(s\): \[\['({_PROGRAM})'", "bin:{}"),
        (rf"Can't exec \"({_PROGRAM})\": No such file or directory", "bin:{}"),  # autoreconf
        (rf"command '({_PROGRAM})' failed: No such file or directory", "bin:{}"),  # setuptools
        (rf"Error: not found: ({_PROGRAM})(?![\w./+-])", "bin:{}"),  # node-gyp
        (rf"(?<![\w+-])({_PROGRAM}) executable not found\. Please set", "bin:{}"),  # pyproj
        (r"(CMake) executable is not found\. Please use", "bin:cmake"),  # cmake-js (taglib3)
        # ffmpeg-sys-next asks pkg-config for one library at a time and needs them all
        (r"error: (FFmpeg) not found\.", " ".join(f"{lib}.pc" for lib in _FFMPEG)),
        (r"(Unable) to locate HDF5 root directory and/or headers", "hdf5.h"),  # hdf5-sys
        # bindgen's libclang finds its own stddef.h only where the clang program is (tesseract-sys)
        (
            r"ClangDiagnostic\(\"[^\"]{0,300}?fatal error: "
            rf"'((?:{'|'.join(_CLANG_OWN)})\.h)' file not found",
            "bin:clang",
        ),
        # CMake's ExternalProject, which clones what it builds (taglib3)
        (r"error: could not find (git) for clone of", "bin:git"),
        # node-gphoto2: "ERROR: libgphoto2 seems not to be installed." after pkg-config said no
        (r"ERROR: (lib[\w+-]{1,40}) seems not to be installed", "{}.pc"),
        (rf"Error: spawn ({_PROGRAM}) ENOENT", "bin:{}"),  # Node.js
        (rf"code ENOENT\n[^\n]{{0,20}}syscall spawn ({_PROGRAM})(?![\w./+-])", "bin:{}"),  # npm
        (rf"linker `({_PROGRAM})` not found", "bin:{}"),  # rustc
        (rf"failed to find tool \"({_PROGRAM})\"", "bin:{}"),  # Rust's cc crate
        (rf"is `({_PROGRAM})` not installed\?", "bin:{}"),  # Rust's cmake crate
        (rf"Could not find `({_PROGRAM})`\. If", "bin:{}"),  # prost
        (rf"Cannot run program \"({_PROGRAM})\"[^\n]{{0,200}}?error[=:] ?2\b", "bin:{}"),  # Java
        (rf"Errno::ENOENT: No such file or directory - ({_PROGRAM})(?![\w./+-])", "bin:{}"),
        (rf"No such file or directory - ({_PROGRAM}) \(Errno::ENOENT\)", "bin:{}"),  # extconf.rb
        # Fedora's compiler flags name a spec file from redhat-rpm-config, a weak dependency of
        # ruby-devel and python3-devel that --setopt=install_weak_deps=False leaves out (#19)
        (
            rf"cannot read spec file {_QUOTE}/usr/lib/rpm/redhat/(redhat-[\w-]{{1,40}}){_QUOTE}",
            "{}",
        ),
        # Ubuntu's command-not-found, in any language: the program, then how to install it
        (rf"'({_PROGRAM})'[^\n]{{1,120}}:\n{{1,2}}sudo (?:apt|snap) {{1,2}}install ", "bin:{}"),
        (rf'exec: "({_PROGRAM})": executable file not found in \$PATH', "bin:{}"),  # Go
        (rf"Could not find `?({_PROGRAM})`? executable", "bin:{}"),
        (
            rf"FileNotFoundError: \[Errno 2\] No such file or directory: "
            rf"{_QUOTE}({_PROGRAM}){_QUOTE}",
            "bin:{}",
        ),
        # setup.py scripts: lxml, Pillow, xmlsec, mysqlclient
        (
            r"lib([\w+-]+)(?= (?:and lib[\w+-]+ )?development packages? (?:is|are) installed)",
            "-l{}",
        ),
        (r"RequiredDependencyException: (\w+)", _pillow_dependency),
        # M2Crypto runs gcc -E on OpenSSL's headers and keeps gcc's own message to itself
        (r"RuntimeError: (gcc) -E ended with return code [1-9]", "openssl/ssl.h"),
        # Ruby gems: rmagick
        (r"Can't find the (ImageMagick) library", "MagickCore.pc"),
        (rf"error: ({_MODULE}) is not installed or not in path", "{}.pc"),
        (rf"pkg-config --exists ({_MODULE}){_QUOTE}? returned non-zero", "{}.pc"),
        (
            r"Could not find (?:directory of )?(OpenSSL) (?:installation|via pkg-config)",
            "openssl.pc",
        ),
        # Rust's pkg-config crate, when pkg-config itself is missing, and mysqlclient-sys
        (rf"Could not run `[^`\n]{{0,120}}?pkg-config (?:--[\w-]+ )+({_MODULE})", "{}.pc"),
        (r"Did not find a compatible version of lib(mysqlclient)\b", "{}.pc"),
        # clang-sys, and bindgen through it, looking for libclang
        (r"valid shared libraries matching: \[(?:'|\\?\")(lib[\w+-]+\.so)\b", "{}"),
        # pkg-config itself, as Rust's build scripts, Meson and configure scripts miss it
        (
            r"(pkg-config)(?:`?\s{1,20}(?:command\s{1,20})?could\s{1,20}not\s{1,20}be\s{1,20}found"
            r"|: (?:command )?not found)|Did not find (pkg-config) by name",
            "pkg-config",
        ),
        # Python built from source, as pyenv, CPython's configure and the import say it
        (rf"The Python ({_PYTHON_MODULE}) extension was not compiled", _python_module),
        (
            rf"checking for stdlib extension module (_?(?:{_PYTHON_MODULE}))"
            r"\.\.\. (?:missing|disabled)",
            _python_module,
        ),
        (rf"No module named {_QUOTE}(_(?:{_IMPORTED})|readline|zlib){_QUOTE}", _python_module),
        # ctypes and cffi, which take Windows-style names such as gobject-2.0-0 too
        # Package managers, given a name that another release or distro uses
        (rf"Unable to locate package ({_PACKAGE})", "package:{}"),  # apt
        (
            rf"Package '?({_PACKAGE})'? (?:has no installation candidate|is not available, but)",
            "package:{}",
        ),
        (rf"No match for argument: ({_PACKAGE})", "package:{}"),  # dnf
        (rf"Unable to find a match: ({_PACKAGE}(?: {_PACKAGE}){{0,50}})", _package_names),
        (rf"No package ({_PACKAGE}) available", "package:{}"),  # yum
        (rf"No provider of '({_PACKAGE})' found", "package:{}"),  # zypper
        (rf"(?<![\w.+-])({_PACKAGE}) \(no such package\):", "package:{}"),  # apk
        (rf"target not found: ({_PACKAGE})", "package:{}"),  # pacman
        (rf"Package '({_PACKAGE})' not found in repository pool", "package:{}"),  # xbps
        (rf"cannot load library {_QUOTE}({_DOTTED}){_QUOTE}", _library_file),
        (rf"no library called {_QUOTE}({_DOTTED}){_QUOTE} was found", _library_file),
    )
]
# The library is there, with a version that the build does not take. Groups: name, needs, found.
_NUMBER = r"[\w.+~:-]{1,60}"
_NEEDS = rf"[<>=!]{{1,2}} ?{_NUMBER}"
_WRONG_VERSIONS = [
    (re.compile(pattern), needs)
    for pattern, needs in (
        (  # pkgconf
            rf"Package '(?P<name>{_MODULE})' has version '(?P<found>{_NUMBER})',"
            rf" required version is '(?P<needs>{_NEEDS})'",
            "{}",
        ),
        (  # pkg-config
            rf"(?:Requested|requires) '(?P<name>{_MODULE}) (?P<needs>{_NEEDS})'"
            rf" but version of [^\n]{{1,80}}? is (?P<found>{_NUMBER})",
            "{}",
        ),
        (  # Meson
            rf"Invalid version, need '(?P<name>{_MODULE})'"
            rf" \[(?P<needs>'{_NEEDS}'(?:, '{_NEEDS}'){{0,5}})\] found '(?P<found>{_NUMBER})'",
            "{}",
        ),
        (  # CMake's find modules, which wrap the line anywhere
            rf"Could NOT find (?P<name>{_MODULE}): Found\s+unsuitable\s+version"
            rf"\s+\"(?P<found>{_NUMBER})\",\s+but\s+required\s+is\s+at\s+least"
            rf"\s+\"(?P<needs>{_NUMBER})\"",
            ">= {}",
        ),
        (
            rf"Could NOT find (?P<name>{_MODULE}): Found\s+unsuitable\s+version"
            rf"\s+\"(?P<found>{_NUMBER})\",\s+but\s+required\s+is\s+exact\s+version"
            rf"\s+\"(?P<needs>{_NUMBER})\"",
            "= {}",
        ),
        (  # CMake packages
            rf"for\s+package\s+\"(?P<name>{_MODULE})\"\s+that\s+is\s+compatible\s+with\s+requested"
            rf"\s+version\s+\"(?P<needs>{_NUMBER})\"\.\s+The\s+following\s+configuration\s+files"
            rf"\s+were\s+considered\s+but\s+not\s+accepted:\s+[^\s,]{{1,500}},"
            rf"\s+version:\s+(?P<found>{_NUMBER})",
            "{}",
        ),
        # An #error of the source: confluent-kafka-go
        (r"requires (?P<name>lib[\w+-]+) v?(?P<needs>\d[\d.]{0,30}) or later", ">= {}"),
    )
]
# A configure script probes for many headers that it can do without, so a whole log names them
# only when it names nothing else. Ruby's mkmf writes the same.
_PROBE = re.compile(rf"checking for ({_HEADER})\.\.\. no")
# What CMake's and autoconf's checks found, which a whole log names next to what is missing
_FOUND_PROBE = re.compile(rf"(?:Looking for|checking for) ({_HEADER})(?: - found|\.\.\. yes)")
# AC_CHECK_LIB: checking for ut_read_xml in -ludunits2... no
# Function checks look the same, but function names have underscores: pthread_create
# Builds look for a package manager to learn where they run, and do without it
_PACKAGE_MANAGERS = "brew|port|pacman|apt|apt-get|yum|dnf|zypper|apk|emerge|pkg|nix|xbps-install"
_PROGRAM_PROBE = re.compile(
    rf"checking for (?!(?:{_PACKAGE_MANAGERS})\.)([a-zA-Z][a-zA-Z0-9+-]*)\.\.\. no"
)
_CONFIG_PROBE = re.compile(rf"checking for ({_CONFIG})\.\.\. no")
# Ruby's mkmf writes the function with brackets, or no function: checking for -lmysqlclient... no
_LIBRARY_PROBE = re.compile(
    r"checking for (?:\w+(?:\(\))? in )?-l([\w+-]+(?:\.[\w+-]+)*?)\.\.\. no"
)
_PKG_CONFIG_PROBE = re.compile(rf"checking for pkg-config for ({_MODULE})\.\.\. not found")
# Anything else that looks like a name. After a slash it is the file that failed to load, not
# the library it lacks.
_NAMES = re.compile(
    rf"(?<![^\s\"'`<]){_HEADER}(?![^\s\"'`>:,])|(?<!\S){_MODULE}\.pc(?!\S)|(?<!\S)-l{_MODULE}(?<!\.)(?!\S)"
    rf"|(?<!\S)\w+-?_?config(?!\S)|(?<!\S)cmake:{_MODULE}(?!\S)|(?<![\w./+-])(?P<library>{_DOTTED})"
)


# Libraries of the NVIDIA driver. They must match the kernel module, so no package can be named.
DRIVER_LIBRARY = re.compile(
    r"lib(?:cuda|nvcuvid|nvoptix|nvidia-(?!egl-)[\w.-]+|(?:GLX|EGL|GLESv2|GLESv1_CM|vdpau)_nvidia)"
    r"\.so(?:\.[\d.]+)?"
)
DRIVER_ADVICE = (
    "Comes with the NVIDIA driver, which must match the kernel's. On a machine, install the driver"
    " for the GPU. In a container, run it with --gpus all and the NVIDIA Container Toolkit, which"
    " brings the host's."
)
PYPI = Path(__file__).parent / "pypi.txt.gz"

_LIBRARY_ERRORS = (f"({_LIBRARY})", f"Error loading shared library ({_DOTTED})")


@dataclass(frozen=True)
class Verdict:
    distro: Distro
    packages: list[str]
    unpackaged: list[str]
    obstacle: str | None = None
    """Why the files cannot run there, whatever is installed."""
    driver: bool = False
    """Some libraries come with the NVIDIA driver."""


def names_in(text: str) -> list[str]:
    """Libraries, symbol versions, headers and pkg-config modules that an error message lacks.

    A header is written openssl/ssl.h, a module cairo.pc, a library to link with -lz and a
    CMake package cmake:ZLIB.
    """
    # A build that points to its log failed, and the end of the log says why
    found = logged_errors(text) + errors_in(text, probes=True)
    found += [match[0] for match in _VERSION.finditer(text)]
    if not found and not wrong_versions(text):
        # A whole build log also names many files that are fine, so plain names are the last resort.
        matches = _NAMES.finditer(text)
        found = [m[0] for m in matches if not m["library"] or _is_library(m["library"])]
        # ... but not those the build says it has: "-- Looking for stdint.h - found"
        present = {m[1] for m in _FOUND_PROBE.finditer(text)}
        found = [name for name in found if name not in present]
    if not found and re.fullmatch(
        rf"\s*(?:package:)?{_PACKAGE}(?:\s+(?:package:)?{_PACKAGE}){{0,50}}\s*", text
    ):
        # Only names, as an agent lists the packages it wants: each has to be a package somewhere
        # A lone ordinary word ("hello") is a question about nothing, not a package to rename
        words = [word.removeprefix("package:") for word in text.split()]
        named = "package:" in text or all(_LOOKS_PACKAGED.search(word) for word in words)
        found = [f"package:{word}" for word in words if named and _files_of(word, "")]
        found = found if len(found) == len(words) else []
    return list(dict.fromkeys(found))


def errors_in(text: str, *, probes: bool) -> list[str]:
    """What error messages in the text say is missing, without the plain names of names_in.

    With `probes`, the headers a configure script looked for and did not find count when
    nothing else does: right for a configure that failed, wrong for one that went on.
    """
    text = in_english(text)
    found = [
        missing
        for error, kind in _ERRORS
        for match in error.finditer(text)
        if (name := next(group for group in match.groups() if group))
        and (not error.pattern.startswith(_LIBRARY_ERRORS) or _is_library(name))
        for missing in (kind(name) if callable(kind) else kind.format(name)).split()
    ]
    if not found and probes:
        found = [match[1] for match in _PROBE.finditer(text)]
        found += [f"{match[1]}.pc" for match in _PKG_CONFIG_PROBE.finditer(text)]
        found += [f"-l{match[1]}" for match in _LIBRARY_PROBE.finditer(text)]
        found += [match[1] for match in _CONFIG_PROBE.finditer(text)]
        found += [f"bin:{match[1]}" for match in _PROGRAM_PROBE.finditer(text)]
    if "bin:clang" in found:  # libclang's own headers, which come with clang
        found = [name for name in found if name.removesuffix(".h") not in _CLANG_OWN]
    # gsl-config is read as a config program already
    return list(dict.fromkeys(n for n in found if not n.startswith("bin:") or n[4:] not in found))


# Ruby's mkmf prints that a check failed and where its log is; what is missing is in the log
_MKMF_LOG = re.compile(r"(?<!\S)/\S*/mkmf\.log(?!\S)")
_MKMF_CHECK_END = re.compile(r"^-{20}$", re.MULTILINE)
MKMF_LOG_READ = 1 << 20


def logged_errors(text: str) -> list[str]:
    """What the mkmf.log files the text points to say is missing.

    A log tells every check, and checks fail that do not matter: only the last one stopped the
    build. Only regular files are read, and only their end.
    """
    found: list[str] = []
    for name in dict.fromkeys(_MKMF_LOG.findall(text)):
        path = Path(name)
        try:
            if not path.is_file():
                continue
            with path.open("rb") as log:
                log.seek(max(0, path.stat().st_size - MKMF_LOG_READ))
                tail = log.read().decode(errors="replace")
        except OSError:
            continue
        checks = [check for check in _MKMF_CHECK_END.split(tail) if check.strip()]
        if checks:
            found += errors_in(checks[-1], probes=True)
    return list(dict.fromkeys(found))


def _is_library(name: str) -> bool:
    """libz.so.1, libz.so or ld-linux-x86-64.so.2, but not lib.so or libz.sox"""
    return "so" in name.split(".")[1:]


_COMES_WITH = {"GLIBC": "glibc", "GLIBCXX": "libstdc++", "CXXABI": "libstdc++", "GCC": "libgcc_s"}


def is_symbol_version(name: str) -> bool:
    """GLIBC_2.38, GLIBCXX_3.4.33, CXXABI_1.3.15 or GCC_14.0.0: the release has it or not."""
    return bool(_VERSION.fullmatch(name))


def version_advice(name: str) -> str:
    """Why no package installs a symbol version, and what to do instead."""
    family = name.partition("_")[0]
    older = "glibc" if family == "GLIBC" else "GCC"
    return (
        f"{_COMES_WITH[family]} comes with the release, and no package installs a newer one:"
        f" use a release that has {name}, or a build made with an older {older}."
    )


# Libraries with no pkg-config module, whose development files the indexes leave out (they list
# libltdl.so.7, not libltdl.so): the package with them, by distro. xmlsec links with -lltdl, and
# cgo packages that wrap C++ (grocksdb) with -lstdc++. Debian's is versioned, so g++ brings it.
_REDHAT_RPM_CONFIG = {
    "fedora": "redhat-rpm-config",
    "rhel": "redhat-rpm-config",
    "amazonlinux": "amazon-rpm-config",
}
_FREETDS = {
    "debian": "freetds-dev",
    "ubuntu": "freetds-dev",
    "fedora": "freetds-devel",
    "rhel": "freetds-devel@EPEL",
    "opensuse": "freetds-devel",
    "tumbleweed": "freetds-devel",
    "alpine": "freetds-dev",
    "arch": "freetds",
    "void": "freetds-devel",
}
_DEVELOPMENT = {
    "stdc++": {
        "debian": "g++",
        "ubuntu": "g++",
        # libstdc++-devel has the headers; libstdc++.so is in gcc-c++ (Fedora 45, #16)
        "fedora": "gcc-c++",
        "rhel": "gcc-c++",
        "amazonlinux": "gcc-c++",
        "opensuse": "gcc-c++",
        "tumbleweed": "gcc-c++",
        "alpine": "libstdc++-dev",
        "void": "libstdc++-devel",
        "wolfi": "libstdc++-dev",
    },
    # gmpy2 includes mpc.h. Fedora's index also has a libmpc.so: an XFCE panel plugin.
    "mpc": {
        "debian": "libmpc-dev",
        "ubuntu": "libmpc-dev",
        "fedora": "libmpc-devel",
        "rhel": "libmpc-devel",
        "amazonlinux": "libmpc-devel",
        "opensuse": "mpc-devel",
        "tumbleweed": "mpc-devel",
        "alpine": "mpc1-dev",
        "arch": "libmpc",
        "void": "libmpc-devel",
        "wolfi": "mpc-dev",
    },
    # plyvel includes leveldb/db.h. Only Fedora's and RHEL's leveldb have a pkg-config module.
    "leveldb/": {
        "debian": "libleveldb-dev",
        "ubuntu": "libleveldb-dev",
        "fedora": "leveldb-devel",
        "rhel": "leveldb-devel@EPEL",
        "opensuse": "leveldb-devel",
        "tumbleweed": "leveldb-devel",
        "alpine": "leveldb-dev",
        "arch": "leveldb",
        "void": "leveldb-devel",
    },
    # R's units: "libudunits2.so was not found"; elsewhere only the runtime library is indexed
    "udunits2": {
        "fedora": "udunits2-devel",
        "rhel": "udunits2-devel@EPEL",
        "opensuse": "udunits2-devel",
        "tumbleweed": "udunits2-devel",
        "alpine": "udunits-dev",
    },
    # Spec files that Fedora's gcc flags name (-specs=/usr/lib/rpm/redhat/redhat-hardened-cc1)
    "redhat-hardened-cc1": _REDHAT_RPM_CONFIG,
    "redhat-hardened-ld": _REDHAT_RPM_CONFIG,
    "redhat-annobin-cc1": _REDHAT_RPM_CONFIG,
    "redhat-hardened-ld-errors": _REDHAT_RPM_CONFIG,
    # mpi4py. Only where the MPI compilers land on the PATH: Fedora and openSUSE keep them in
    # their own directories, for environment modules, and the build would still fail.
    "mpi": {
        "debian": "mpi-default-dev",
        "ubuntu": "mpi-default-dev",
        "alpine": "openmpi-dev",
        "arch": "openmpi",
    },
    # FreeTDS's DB-Library, for pymssql
    "sqlfront": _FREETDS,
    "sybdb": _FREETDS,
    "ltdl": {
        "debian": "libltdl-dev",
        "ubuntu": "libltdl-dev",
        "fedora": "libtool-ltdl-devel",
        "rhel": "libtool-ltdl-devel",
        "amazonlinux": "libtool-ltdl-devel",
        "opensuse": "libtool",
        "tumbleweed": "libtool",
        "alpine": "libtool",
        "void": "libltdl-devel",
    },
}

# Names a build tries one after another: any one of them will do, and their packages can
# conflict (mysql-devel and mariadb-connector-c-devel on Fedora).
_EITHER = (
    frozenset({"mysqlclient.pc", "mariadb.pc", "libmariadb.pc", "mysql_config", "mariadb_config"}),
)


# Where dpkg is the package manager, so a build that runs its tools needs them
_DPKG_FAMILIES = frozenset({"debian", "ubuntu"})


def needed_on(name: str, distro: Distro) -> bool:
    """False for a Debian tool that a build elsewhere only tried: pygame runs dpkg-architecture
    to learn where Debian keeps libraries, and on Fedora goes on without it."""
    return not name.startswith("bin:dpkg-") or distro.name in _DPKG_FAMILIES


def one_of_each(names: Sequence[str], distro: Distro) -> list[str]:
    """The names this release needs, keeping only the first of a set of alternatives it has."""
    kept: list[str] = []
    for name in filter(lambda name: needed_on(name, distro), names):
        group = next((group for group in _EITHER if name in group), None)
        taken = group and any(other in group and provider(other, distro) for other in kept)
        if not taken:
            kept.append(name)
    return kept


def _stem(name: str) -> str:
    """ltdl for -lltdl, ltdl.h and libltdl.so; cairo-gobject for cairo/cairo-gobject.h."""
    if name.startswith("-l"):
        return name[2:]
    base = name.rpartition("/")[2]
    if base.startswith("lib") and base.endswith(".so"):
        return base[3:-3]
    return base.rpartition(".")[0] if base.endswith((".h", ".hpp")) else ""


# Headers that a build finds through its pkg-config -I, written without their directory
_IN_SUBDIRECTORY = {
    name: f"PCSC/{name}" for name in ("winscard.h", "wintypes.h", "pcsclite.h", "reader.h")
}


def provider(name: str, distro: Distro) -> str | None:
    """The package with this library. For GLIBC_2.38, the version the distro has if enough."""
    if version := _VERSION.fullmatch(name):
        family, wanted = version.groups()
        offered = distro.versions.get(family)
        enough = offered and parse_version(offered) >= parse_version(wanted)
        return f"{family} {offered}" if enough else None
    if name.startswith("package:"):
        return _same_files(name.removeprefix("package:"), distro)
    if name in distro.packages:
        return distro.packages[name]
    if name in _IN_SUBDIRECTORY:  # winscard.h for pcsclite, in /usr/include/PCSC
        return provider(_IN_SUBDIRECTORY[name], distro)
    by_distro = (
        _DEVELOPMENT.get(name)
        or _DEVELOPMENT.get(_stem(name))
        or _DEVELOPMENT.get(name.partition("/")[0] + "/", {})
    )
    if development := by_distro.get(distro.name):
        return development
    if name.startswith("-l") and (linked := f"lib{name[2:]}.so") in distro.packages:
        return distro.packages[linked]  # the file the linker looks for, where the index has it
    if name.endswith(".so") and (library := distro.library_named(name[3:-3])):
        return distro.packages[library]
    if name.startswith("cmake:"):
        module = _headers().get(name.lower())
    else:
        module = name.removesuffix(".pc") if name.endswith(".pc") else _module_of(name)
        # cairo-gobject.h is cairo's on Debian, and cairo-gobject's own package on Fedora
        own = _stem(name)
        if module and own.startswith(f"{module}-") and f"pc:{own}" in distro.packages:
            module = own
    package = distro.packages.get(f"pc:{module}")
    if not package and name.startswith("-l"):  # -lhdf5, whose module is hdf5; -lpcre, libpcre
        own = name[2:]
        package = distro.packages.get(f"pc:{own}") or distro.packages.get(f"pc:lib{own}")
    return package if package or _is_library(name) else distro.packages.get(f"bin:{name}")


@dataclass(frozen=True)
class WrongVersion:
    """A library that is installed, with a version that the build does not take."""

    name: str
    needs: str
    found: str
    """Empty when the message does not tell it."""

    @property
    def advice(self) -> str:
        has = f"{self.found} is installed" if self.found else "another version is installed"
        accepts = self.found or "the installed one"
        return (
            f"This build needs {self.name} {self.needs}, and {has}. Installing its package again"
            " changes nothing unless the release has an update. Otherwise build a version of the"
            f" project that accepts {accepts}, use a release with a {self.name} that fits, or"
            f" build {self.name} from source."
        )


def wrong_versions(text: str) -> list[WrongVersion]:
    """The libraries that error messages say are there with the wrong version."""
    found = [
        WrongVersion(
            match["name"],
            needs.format(match["needs"].replace("'", "")),
            match.groupdict().get("found") or "",
        )
        for error, needs in _WRONG_VERSIONS
        for match in error.finditer(text)
    ]
    return list({wrong.name: wrong for wrong in reversed(found)}.values())[::-1]


@dataclass(frozen=True)
class Instead:
    """The version of a library that a release ships, such as libssl.so.3 for libssl.so.1.1."""

    library: str
    package: str
    built_for: str
    """"an older" or "a newer" release than this one."""


# Releases that took their package names from one another
_KIN = ({"debian", "ubuntu"}, {"fedora", "rhel", "amazonlinux"}, {"opensuse", "tumbleweed"})


# Packages that were empty in every release we map: they only pulled in the ones with the files
_EMPTY = {"libgl1-mesa-glx": ("libGL.so.1",), "libegl1-mesa": ("libEGL.so.1",)}


@lru_cache(maxsize=64)
def _files_by_release(package: str, _data: Path) -> dict[str, tuple[str, ...]]:
    releases = (find_distro(release) for release in supported())
    return {distro.name: files for distro in releases if (files := distro.files_of(package))}


def _files_of(package: str, name: str) -> tuple[str, ...]:
    """What a package has in another release, one of the same kin as `name` if any."""
    if package in _EMPTY:
        return _EMPTY[package]
    found = _files_by_release(package, distro_module.DATA)
    kin = next((family for family in _KIN if name in family), {name})
    return next((files for own, files in found.items() if own in kin), None) or next(
        iter(found.values()), ()
    )


def _same_files(package: str, distro: Distro) -> str | None:
    """The package here with what `package` has in another release, or itself if it is here."""
    if distro.files_of(package):
        return package
    files = _files_of(package, distro.name)
    # Most of a package says more than a file that moved elsewhere
    found = Counter(there for file in files if (there := distro.packages.get(file)))
    return found.most_common(1)[0][0] if found else None


def instead(library: str, distro: Distro) -> Instead | None:
    if library.startswith("package:"):
        files = _files_of(library.removeprefix("package:"), distro.name)
        others = (instead(file, distro) for file in files if ".so." in file)
        return next((other for other in others if other), None)
    if package := distro.packages.get(f"{library}t64"):  # Debian's change to 64-bit time
        return Instead(f"{library}t64", package, "an older")
    stem, dot, wanted = library.partition(".so.")
    found = distro.library_named(stem[3:]) if dot and stem.startswith("lib") else None
    if not found or found == library:
        return None
    try:
        older = parse_version(wanted) < parse_version(found.partition(".so.")[2])
    except ValueError:
        return None
    return Instead(found, distro.packages[found], "an older" if older else "a newer")


def pip_packages(library: str) -> list[str]:
    """PyPI projects that ship this library, such as nvidia-cudnn-cu12, one per CUDA release."""
    packages = _pypi().get(library)
    return packages.split() if packages else []


def from_driver(library: str) -> bool:
    return DRIVER_LIBRARY.fullmatch(library) is not None


def _module_of(name: str) -> str | None:
    """The pkg-config module with this header, from the entry for it or for its directory."""
    table = _headers()
    parts = name.split("/")
    entries = [name, *("/".join(parts[:end]) + "/" for end in range(len(parts) - 1, 0, -1))]
    return next((table[entry] for entry in entries if entry in table), None)


@lru_cache(maxsize=1)
def _pypi() -> Table:
    return read_table(PYPI, PACKAGES)[0]


@lru_cache(maxsize=1)
def _headers() -> Table:
    return read_table(HEADERS)[0]


def survey(
    paths: Sequence[Path], distros: Iterable[Distro], *, arch: str, ignore: Sequence[str]
) -> tuple[dict[str, ScanResult], list[Verdict]]:
    results = {libc: scan(paths, arch=arch, libc=libc, ignore=ignore) for libc in ("glibc", "musl")}
    return results, [_judge(results[distro.libc], distro) for distro in distros]


def _judge(result: ScanResult, distro: Distro) -> Verdict:
    if result.wrong_libc:
        other = "musl" if distro.libc == "glibc" else "glibc"
        return Verdict(distro, [], [], f"built for {other}")
    needs = [library for library in result.needs if not distro.is_libc_package(library)]
    driver = any(from_driver(library) for library in needs)
    needs = [library for library in needs if not from_driver(library)]
    too_new = find_too_new(result.versions, distro.versions)
    obstacle = None
    if too_new:
        newest = max(too_new, key=lambda name: parse_version(name.partition("_")[2]))
        family = newest.partition("_")[0]
        obstacle = f"needs {newest}, has {distro.versions[family]}"
    return Verdict(
        distro,
        packages=sorted({package for lib in needs if (package := distro.package(lib))}),
        unpackaged=[library for library in needs if library not in distro.packages],
        obstacle=obstacle,
        driver=driver,
    )
