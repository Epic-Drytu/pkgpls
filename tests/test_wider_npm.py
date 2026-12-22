"""What a wider run of tests/e2e/npm-source.sh, sorted by tools/triage.py, found missing."""

from __future__ import annotations

import pytest

from pkgpls.distro import find_distro
from pkgpls.survey import names_in, provider


@pytest.mark.parametrize(
    ("release", "package"),
    [
        ("debian:13", "libpcsclite-dev"),
        ("fedora:45", "pcsc-lite-devel"),
        ("alpine:3.25", "pcsc-lite-dev"),
        ("arch", "pcsclite"),
    ],
)
def test_winscard_without_its_directory_is_pcsc_lite(release: str, package: str) -> None:
    # pcsclite: "../src/pcsclite.h:9:10: fatal error: winscard.h: No such file or directory"
    log = "../src/pcsclite.h:9:10: fatal error: winscard.h: No such file or directory"
    assert names_in(log) == ["winscard.h"]
    assert provider("winscard.h", find_distro(release)) == package


def test_cmake_js_without_cmake() -> None:
    # taglib3, built with cmake-js
    log = "ERR! OMG CMake executable is not found. Please use your system's package manager"
    assert names_in(log) == ["bin:cmake"]
    assert provider("bin:cmake", find_distro("debian:13")) == "cmake"
    # then CMake's ExternalProject clones taglib
    log = "CMake Error at shared_internal_commands.cmake:943 (message):\n"
    assert names_in(log + "  error: could not find git for clone of taglib") == ["bin:git"]
    assert provider("bin:git", find_distro("debian:13")) == "git"


def test_a_library_a_script_says_is_not_installed() -> None:
    # gphoto2: its install script asks pkg-config quietly, then says this
    log = "npm ERR! ERROR: libgphoto2 seems not to be installed."
    assert names_in(log) == ["libgphoto2.pc"]
    assert provider("libgphoto2.pc", find_distro("fedora:45")) == "libgphoto2-devel"


def test_headers_a_check_found_are_not_missing() -> None:
    # taglib3 on Debian: a C++ error pkgpls does not know, after CMake's checks of the C library
    log = (
        "-- Looking for sys/types.h\n-- Looking for sys/types.h - found\n"
        "-- Looking for stdint.h\n-- Looking for stdint.h - found\n"
        "checking for zlib.h... yes\n"
        "v8-internal.h:893:38: error: 'remove_cv_t' is not a member of 'std'\n"
    )
    assert not {"sys/types.h", "stdint.h", "zlib.h"} & set(names_in(log))
