"""What a wider run of tests/e2e/pip-source.sh (28 more packages) found, sorted by tools/triage.py.

Fedora 45 and Debian 13: Jev called 6 of the failures a missing package, and pkgpls read the
name in 5 of them and still had no answer.
"""

from __future__ import annotations

import pytest

from pkgpls.distro import find_distro
from pkgpls.survey import names_in, one_of_each, provider


@pytest.mark.parametrize(
    ("release", "package"),
    [
        ("fedora:45", "libmpc-devel"),
        ("debian:13", "libmpc-dev"),
        ("alpine:3.25", "mpc1-dev"),
        ("tumbleweed", "mpc-devel"),
        ("arch", "libmpc"),
    ],
)
def test_mpc_has_no_pkg_config_module_on_most(release: str, package: str) -> None:
    # gmpy2: "src/gmpy2.h:78:10: fatal error: mpc.h: No such file or directory"
    distro = find_distro(release)
    assert provider("mpc.h", distro) == package
    assert provider("-lmpc", distro) == package


def test_lmpc_is_not_the_xfce_plugin() -> None:
    # Fedora's index has a libmpc.so: xfce4-mpc-plugin's, in its panel plugin directory
    assert provider("-lmpc", find_distro("fedora:45")) == "libmpc-devel"


@pytest.mark.parametrize(
    ("release", "package"),
    [
        ("fedora:45", "leveldb-devel"),
        ("debian:13", "libleveldb-dev"),
        ("ubuntu:24.04", "libleveldb-dev"),
        ("alpine:3.25", "leveldb-dev"),
    ],
)
def test_leveldb_headers(release: str, package: str) -> None:
    # plyvel: "fatal error: leveldb/db.h: No such file or directory"
    assert provider("leveldb/db.h", find_distro(release)) == package


@pytest.mark.parametrize(
    ("release", "package"),
    [("fedora:45", "freetds-devel"), ("debian:13", "freetds-dev"), ("alpine:3.25", "freetds-dev")],
)
def test_freetds_db_library(release: str, package: str) -> None:
    # pymssql: "fatal error: sqlfront.h: No such file or directory"
    distro = find_distro(release)
    assert provider("sqlfront.h", distro) == package
    assert provider("sybdb.h", distro) == package


@pytest.mark.parametrize(
    ("release", "package"),
    [("fedora:45", "hdf5-devel"), ("debian:13", "libhdf5-dev"), ("alpine:3.25", "hdf5-dev")],
)
def test_a_bare_so_name_needs_the_development_package(release: str, package: str) -> None:
    # h5py: round 1 installed hdf5, and "libhdf5.so: cannot open shared object file" came again
    text = "error: libhdf5.so: cannot open shared object file: No such file or directory"
    assert names_in(text) == ["-lhdf5"]
    assert provider("-lhdf5", find_distro(release)) == package


def test_a_numbered_so_name_stays_as_it_is() -> None:
    text = "OSError: libportaudio.so.2: cannot open shared object file: No such file or directory"
    assert names_in(text) == ["libportaudio.so.2"]


def test_pyproj_asks_for_the_proj_program() -> None:
    text = "proj executable not found. Please set the PROJ_DIR variable. For more information"
    assert names_in(text) == ["bin:proj"]
    assert provider("bin:proj", find_distro("fedora:45")) == "proj"
    assert provider("bin:proj", find_distro("debian:13")) == "proj-bin"


@pytest.mark.parametrize(
    ("release", "package"),
    [
        ("fedora:45", "redhat-rpm-config"),
        ("rhel:9", "redhat-rpm-config"),
        ("amazonlinux:2023", "amazon-rpm-config"),  # dnf provides, in the image
    ],
)
def test_fedoras_spec_file_comes_from_rpm_config(release: str, package: str) -> None:
    # Epic-Drytu's gem run on Fedora 45 (#19): every gem stopped here, in mkmf.log
    for quoted in ("'{}'", "\u2018{}\u2019"):  # gcc's own quotes in a UTF-8 locale
        spec = quoted.format("/usr/lib/rpm/redhat/redhat-hardened-cc1")
        text = f"gcc: fatal error: cannot read spec file {spec}: No such file or directory"
        assert names_in(text) == ["redhat-hardened-cc1"]
    assert provider("redhat-hardened-cc1", find_distro(release)) == package


def test_extconf_runs_which() -> None:
    # charlock_holmes on Fedora 45 (#19)
    text = "extconf.rb:5:in 'Kernel#`': No such file or directory - which (Errno::ENOENT)"
    assert names_in(text) == ["bin:which"]
    assert provider("bin:which", find_distro("fedora:45")) == "which"


def test_mpi_only_where_its_compilers_are_on_the_path() -> None:
    # mpi4py: "_configtest.c:2:10: fatal error: mpi.h: No such file or directory"
    assert provider("mpi.h", find_distro("debian:13")) == "mpi-default-dev"
    assert provider("mpi.h", find_distro("fedora:45")) is None


def test_dpkg_tools_only_where_dpkg_is_the_package_manager() -> None:
    # pygame: "/bin/sh: line 1: dpkg-architecture: command not found", then it goes on
    names = ["bin:dpkg-architecture", "freetype2.pc"]
    assert one_of_each(names, find_distro("fedora:45")) == ["freetype2.pc"]
    assert one_of_each(names, find_distro("alpine:3.25")) == ["freetype2.pc"]
    assert one_of_each(names, find_distro("debian:13")) == names


def test_a_bare_library_musl_could_not_load_is_the_development_package() -> None:
    # h5py on Alpine: "Error loading shared library libhdf5.so: No such file or directory"
    log = "error: Error loading shared library libhdf5.so: No such file or directory"
    assert names_in(log) == ["-lhdf5"]
    assert provider("-lhdf5", find_distro("alpine:3.25")) == "hdf5-dev"
    numbered = "Error loading shared library libportaudio.so.2: No such file or directory"
    assert names_in(numbered) == ["libportaudio.so.2"]
