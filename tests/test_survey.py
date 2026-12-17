import io
import json

import pytest
from elfbuilder import write_elf

from sysneeds import cli
from sysneeds.distro import Distro
from sysneeds.survey import names_in, provider

OLD = Distro("debian:12", {"libGL.so.1": "libgl1"}, {"GLIBC": "2.36", "GLIBCXX": "3.4.30"})
NEW = Distro("debian:13", {"libGL.so.1": "libgl1"}, {"GLIBC": "2.41", "GLIBCXX": "3.4.33"})
MUSL = Distro("alpine:3.25", {"libGL.so.1": "mesa-gl"})


@pytest.fixture(autouse=True)
def distros(monkeypatch):
    known = {distro.id: distro for distro in (MUSL, OLD, NEW)}
    monkeypatch.setattr(cli, "supported", lambda: list(known))
    monkeypatch.setattr(cli, "find_distro", known.__getitem__)
    monkeypatch.setattr(cli, "host_distro_id", lambda: "debian:13")
    monkeypatch.setattr(cli, "host_arch", lambda: "x86_64")


@pytest.mark.parametrize(
    ("text", "names"),
    [
        ("libGL.so.1", ["libGL.so.1"]),
        (
            "ImportError: libGL.so.1: cannot open shared object file: No such file or directory",
            ["libGL.so.1"],
        ),
        (
            "./app: error while loading shared libraries: libodbc.so.2: cannot open shared",
            ["libodbc.so.2"],
        ),
        (
            "/lib/x86_64-linux-gnu/libc.so.6: version `GLIBC_2.38' not found (required by ./app)",
            ["GLIBC_2.38"],
        ),
        (
            "Error loading shared library libstdc++.so.6: No such file (needed by /app/a.so)",
            ["libstdc++.so.6"],
        ),
        ("\tliba.so.0 => not found\n\tlibb-2.so.1 => not found", ["liba.so.0", "libb-2.so.1"]),
        ("OSError: cannot load library 'libgobject-2.0-0'", []),
        ("nothing here", []),
    ],
)  # fmt: skip
def test_reads_the_names_out_of_real_error_messages(text, names):
    assert names_in(text) == names


def test_provider_of_a_symbol_version_is_a_release_that_is_new_enough():
    assert provider("GLIBC_2.38", OLD) is None
    assert provider("GLIBC_2.38", NEW) == "GLIBC 2.41"
    assert provider("GLIBC_2.38", MUSL) is None


def test_find_groups_the_releases_and_gives_the_command_for_this_machine(capsys):
    assert cli.main(["find", "ImportError: libGL.so.1: cannot open shared object file"]) == 0
    out = capsys.readouterr().out
    assert "debian  12 13  libgl1" in out
    assert "On debian:13:\n\napt-get install --no-install-recommends libgl1" in out


def test_find_explains_what_to_do_about_glibc(capsys):
    assert cli.main(["find", "version `GLIBC_2.38' not found"]) == 0
    out = capsys.readouterr().out
    assert "debian  13  GLIBC 2.41" in out and "build for an older glibc" in out


def test_find_reads_a_log_from_stdin(capsys, monkeypatch):
    monkeypatch.setattr("sys.stdin", io.StringIO("x: libGL.so.1: cannot open\n"))
    assert cli.main(["find", "-", "--format", "json"]) == 0
    assert json.loads(capsys.readouterr().out)["libGL.so.1"]["alpine:3.25"] == "mesa-gl"


def test_find_for_one_distro_is_unattended(capsys):
    cli.main(["find", "libGL.so.1", "--distro", "debian:12"])
    out = capsys.readouterr().out
    assert "apt-get install -y --no-remove" in out and "alpine" not in out


def test_find_says_when_there_is_no_answer(capsys):
    assert cli.main(["find", "libnope.so.1"]) == 1
    assert "Not found" in capsys.readouterr().out
    assert cli.main(["find", "hello"]) == 2


def test_where_tells_the_three_kinds_of_answer(tmp_path, capsys):
    write_elf(tmp_path / "a", ["libc.so.6", "libGL.so.1"], versions=["GLIBC_2.38"])
    assert cli.main(["where", str(tmp_path)]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines == [
        "no     alpine:3.25  built for glibc",
        "no     debian:12    needs GLIBC_2.38, has 2.36",
        "yes    debian:13    libgl1",
    ]
    write_elf(tmp_path / "b", ["libcuda.so.1"])
    cli.main(["where", str(tmp_path), "--format", "json"])
    debian = json.loads(capsys.readouterr().out)[2]
    assert debian["runs"] is False and debian["not_packaged"] == ["libcuda.so.1"]
    cli.main(["where", str(tmp_path)])
    assert "maybe  debian:13    not packaged: libcuda.so.1" in capsys.readouterr().out


def test_where_fails_when_no_distro_can_run_it(tmp_path, capsys):
    write_elf(tmp_path / "a", ["libc.so.6"], versions=["GLIBC_2.99"])
    assert cli.main(["where", str(tmp_path)]) == 1


def test_scan_fails_for_a_distro_that_is_too_old(tmp_path, capsys):
    write_elf(tmp_path / "a", ["libc.so.6", "libGL.so.1"], versions=["GLIBC_2.38"])
    assert cli.main(["scan", str(tmp_path), "--distro", "debian:12"]) == 1
    assert "GLIBC_2.38, has 2.36" in capsys.readouterr().out
    assert cli.main(["scan", str(tmp_path), "--distro", "debian:12", "--format=packages"]) == 1
    captured = capsys.readouterr()
    assert captured.out == "libgl1\n" and "GLIBC_2.38" in captured.err
    cli.main(["scan", str(tmp_path), "--distro", "debian:12", "--format", "json"])
    assert json.loads(capsys.readouterr().out)["too_new"][0]["version"] == "GLIBC_2.38"


def test_check_uses_the_versions_of_this_machine(tmp_path, capsys, monkeypatch):
    write_elf(tmp_path / "a", ["libc.so.6"], versions=["GLIBC_2.41"])
    monkeypatch.setattr(cli, "library_directories", lambda: [])
    monkeypatch.setattr(cli, "host_versions", lambda directories: {"GLIBC": "2.40"})
    assert cli.main(["check", str(tmp_path)]) == 1
    assert "GLIBC_2.41, has 2.40" in capsys.readouterr().out
