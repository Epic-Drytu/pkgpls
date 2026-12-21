"""What adjenk's run of tests/e2e/pip-source.sh on Fedora 45 (#17) found pkgpls answering wrong."""

from __future__ import annotations

import pytest

from pkgpls import hook
from pkgpls.cli import main
from pkgpls.distro import find_distro
from pkgpls.survey import one_of_each, provider


def test_cairo_gobject_is_its_own_package_on_fedora() -> None:
    # PyGObject: round 1 installed cairo-devel, round 2 got cairo-devel again and stopped
    fedora = find_distro("fedora:45")
    assert provider("cairo-gobject.h", fedora) == "cairo-gobject-devel"
    assert provider("-lcairo-gobject", fedora) == "cairo-gobject-devel"
    assert provider("cairo.h", fedora) == "cairo-devel"
    # Debian has both in one package
    assert provider("cairo-gobject.h", find_distro("debian:13")) == "libcairo2-dev"


@pytest.mark.parametrize(
    ("release", "package"),
    [
        ("fedora:45", "libtool-ltdl-devel"),
        ("debian:13", "libltdl-dev"),
        ("ubuntu:26.04", "libltdl-dev"),
        ("alpine:3.25", "libtool"),
        ("arch", "libtool"),
    ],
)
def test_ltdl_has_no_pkg_config_module_and_still_an_answer(release: str, package: str) -> None:
    # xmlsec: "/usr/bin/ld.bfd: cannot find -lltdl"
    assert provider("-lltdl", find_distro(release)) == package


def test_alternatives_give_one_package(capsys: pytest.CaptureFixture[str]) -> None:
    # mysqlclient: three names, three packages, and dnf refused them together
    text = (
        "Command 'pkg-config --exists mysqlclient' returned non-zero exit status 1.\n"
        "Command 'pkg-config --exists mariadb' returned non-zero exit status 1.\n"
        "/bin/sh: 1: mysql_config: not found\n"
    )
    main(["find", text, "--distro", "fedora:45", "--format", "packages"])
    assert capsys.readouterr().out.split() == ["mysql-devel"]
    names = ["mysqlclient.pc", "mariadb.pc", "zlib.h"]
    assert one_of_each(names, find_distro("fedora:45")) == ["mysqlclient.pc", "zlib.h"]


@pytest.mark.parametrize(
    "command",
    [
        "R=/src/project; cd $R; sed -n 70,90p tests/test_survey.py; grep -n mysql src/x.py",
        "gh pr view 17 --json body",
        "S=/tmp/x; V=$S/venv/bin; cd $S && git diff",
    ],
)
def test_reading_code_or_a_pull_request_is_not_a_failure(command: str) -> None:
    assert hook._searches_source(command)


def test_m2crypto_hides_what_gcc_said(capsys: pytest.CaptureFixture[str]) -> None:
    text = "RuntimeError: gcc -E ended with return code 1"
    assert main(["find", text, "--distro", "fedora:45", "--format", "packages"]) == 0
    assert capsys.readouterr().out.split() == ["openssl-devel"]
    # then swig, which the build names itself
    text = "error: command 'swig' failed: No such file or directory"
    assert main(["find", text, "--distro", "fedora:45", "--format", "packages"]) == 0
    assert capsys.readouterr().out.split() == ["swig"]


@pytest.mark.parametrize(
    ("release", "package"),
    [
        ("fedora:45", "gcc-c++"),
        ("opensuse:16.0", "gcc-c++"),
        ("debian:13", "g++"),
        ("alpine:3.25", "libstdc++-dev"),
    ],
)
def test_cgo_wrapping_cpp_links_with_stdcpp(release: str, package: str) -> None:
    # grocksdb on Fedora 45 (#16): "/usr/bin/ld.bfd: cannot find -lstdc++"
    assert provider("-lstdc++", find_distro(release)) == package


@pytest.mark.parametrize(
    ("text", "names"),
    [
        ("Package 'gdk-3.0' not found", ["gdk-3.0.pc"]),
        (
            "npm error Package 'cairo' not found\nPackage 'pango' not found",
            ["cairo.pc", "pango.pc"],
        ),
        ("Package 'libfoo' not found in repository pool", ["package:libfoo"]),  # xbps, unchanged
    ],
)
def test_pkgconfs_short_form(text: str, names: list[str]) -> None:
    # Found by tools/triage.py: Jev called gotk3's log a missing package, and pkgpls read nothing
    from pkgpls.survey import names_in

    assert names_in(text) == names
