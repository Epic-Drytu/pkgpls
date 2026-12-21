"""A package manager that does not know a package name: which package has the same files here."""

from __future__ import annotations

import json

import pytest

from pkgpls.cli import main
from pkgpls.distro import find_distro
from pkgpls.survey import errors_in, instead, names_in, provider


@pytest.mark.parametrize(
    "text",
    [
        "E: Unable to locate package libasound2",
        "E: Package 'libasound2' has no installation candidate",
        "Package libasound2 is not available, but is referred to by another package.",
        "No match for argument: libasound2",
        "Error: Unable to find a match: libasound2",
        "No package libasound2 available.",
        "No provider of 'libasound2' found.",
        "ERROR: unable to select packages:\n  libasound2 (no such package):\n    required by:",
        "error: target not found: libasound2",
        "Package 'libasound2' not found in repository pool.",
    ],
)
def test_reads_what_each_package_manager_says(text: str) -> None:
    assert errors_in(text, probes=False) == ["package:libasound2"]


def test_reads_every_name_of_one_line() -> None:
    text = "Error: Unable to find a match: libssl-dev zlib1g-dev"
    assert errors_in(text, probes=False) == ["package:libssl-dev", "package:zlib1g-dev"]


@pytest.mark.parametrize(
    ("package", "release", "now"),
    [
        ("libasound2", "ubuntu:26.04", "libasound2t64"),  # renamed for 64-bit time
        ("libgeos-c1v5", "ubuntu:26.04", "libgeos-c1t64"),
        ("libcurl4", "ubuntu:26.04", "libcurl4t64"),
        ("libgl1-mesa-glx", "ubuntu:26.04", "libgl1"),  # moved to another package
        ("libssl-dev", "fedora:45", "openssl-devel"),  # another distro's name
        ("libX11-devel", "debian:13", "libx11-dev"),
        ("openssl-devel", "alpine:3.25", "openssl-dev"),
        ("libasound2t64", "ubuntu:26.04", "libasound2t64"),  # it is there: the lists are old
    ],
)
def test_names_the_package_with_the_same_files(package: str, release: str, now: str) -> None:
    assert provider(f"package:{package}", find_distro(release)) == now


@pytest.mark.parametrize(
    ("package", "now"),
    [("libtiff5", "libtiff6"), ("libssl1.1", "libssl3t64"), ("libaio1", "libaio1t64")],
)
def test_another_version_is_not_the_same_package(package: str, now: str) -> None:
    ubuntu = find_distro("ubuntu:26.04")
    assert provider(f"package:{package}", ubuntu) is None
    other = instead(f"package:{package}", ubuntu)
    assert other and other.package == now


def test_a_name_no_release_has_gets_no_package(capsys: pytest.CaptureFixture[str]) -> None:
    ubuntu = find_distro("ubuntu:26.04")
    assert provider("package:libdoesnotexist9", ubuntu) is None
    assert instead("package:libdoesnotexist9", ubuntu) is None
    assert main(["find", "E: Unable to locate package libdoesnotexist9"]) == 1
    said = capsys.readouterr().out
    assert "no release pkgpls knows" in " ".join(said.split())
    assert "issues/new" not in said


def test_the_json_answer_has_the_install_command(capsys: pytest.CaptureFixture[str]) -> None:
    text = "E: Unable to locate package libasound2\nE: Unable to locate package libtiff5"
    assert main(["find", text, "--distro", "ubuntu:26.04", "--format", "json"]) == 1
    report = json.loads(capsys.readouterr().out)
    assert report["package:libasound2"]["ubuntu:26.04"]["package"] == "libasound2t64"
    assert report["package:libtiff5"]["this_release_has"]["package"] == "libtiff6"


def test_plain_package_names_are_an_answerable_question() -> None:
    assert names_in("libasound2 libtiff5") == ["package:libasound2", "package:libtiff5"]
    assert names_in("package:libasound2") == ["package:libasound2"]
    assert names_in("libasound2 is a word in a sentence") == []
