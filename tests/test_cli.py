import json
import re
import subprocess
import sys

import pytest
from elfbuilder import write_elf
from mapbuilder import write_map

from pkgpls import cli, distro


@pytest.fixture(autouse=True)
def fake_system(tmp_path_factory, monkeypatch):
    data = tmp_path_factory.mktemp("data")
    for name, package in (("debian-13", "libgl1"), ("alpine-3.25", "mesa-gl")):
        index = {"libGL.so.1": package, "libnsl.so.1": "libc6", "libX.so.1": package}
        index |= {"libcairo.so.2": "cairo"}
        write_map(data / f"{name}.txt.gz", index)
    write_map(data / "rhel-9.txt.gz", {"libzmq.so.5": "zeromq@EPEL"})
    monkeypatch.setattr(distro, "DATA", data)
    monkeypatch.setattr(cli, "host_distro_id", lambda: "debian:13")
    monkeypatch.setattr(cli, "library_directories", lambda: [])
    monkeypatch.setattr(cli, "host_arch", lambda: "x86_64")


def run(capsys, *args):
    code = cli.main([str(a) for a in args])
    out, err = capsys.readouterr()
    return code, out, err


def test_scan_prints_the_install_command_and_the_reason(tmp_path, capsys):
    write_elf(tmp_path / "cv2/cv2.abi3.so", ["libGL.so.1", "libc.so.6"])
    code, out, _ = run(capsys, "scan", tmp_path, "--distro", "debian:13")
    assert code == 0
    assert "apt-get install -y --no-remove --no-install-recommends libgl1\n" in out
    assert re.search(r"libgl1\s+libGL\.so\.1\s+\S+/cv2/cv2\.abi3\.so", out)


def test_scan_defaults_to_this_machines_distro(tmp_path, capsys):
    write_elf(tmp_path / "x.so", ["libGL.so.1"])
    assert "libgl1" in run(capsys, "scan", tmp_path)[1]


def test_packages_format_is_ready_for_command_substitution(tmp_path, capsys):
    write_elf(tmp_path / "x.so", ["libGL.so.1", "libX.so.1", "libcuda.so.1"])
    code, out, err = run(capsys, "scan", tmp_path, "--distro=alpine", "--format=packages")
    assert (code, out) == (0, "mesa-gl\n")
    assert "libcuda.so.1" in err


def test_json_format(tmp_path, capsys):
    write_elf(tmp_path / "x.so", ["libGL.so.1", "libcuda.so.1"])
    report = json.loads(run(capsys, "scan", tmp_path, "--format=json")[1])
    assert report == {
        "distro": "debian:13",
        "arch": "x86_64",
        "scanned": 1,
        "packages": ["libgl1"],
        "libraries": [
            {"library": "libGL.so.1", "package": "libgl1", "needed_by": [str(tmp_path / "x.so")]},
            {"library": "libcuda.so.1", "package": None, "needed_by": [str(tmp_path / "x.so")]},
        ],
        "install": "apt-get install --no-install-recommends libgl1",
        "opened_by_name": [],
        "too_new": [],
        "skipped": {"other_arch": 0, "other_libc": 0, "unreadable": 0},
    }


def test_libraries_opened_by_name_are_listed_apart(tmp_path, capsys, monkeypatch):
    write_elf(tmp_path / "x.so", ["libGL.so.1"])
    code = "ctypes.CDLL(find_library('cairo'))\nctypes.CDLL('libnope.so.1')\nCDLL('libc.so.6')\n"
    (tmp_path / "ffi.py").write_text(code)
    _, out, _ = run(capsys, "scan", tmp_path)
    needed, _, opened = out.partition("Opened by name")
    assert "cairo" not in needed and "libcairo.so.2" in opened and "nope" not in out
    assert out.endswith("\napt-get install --no-install-recommends cairo\n")
    assert run(capsys, "scan", tmp_path, "--format=packages")[1] == "libgl1\n"
    report = json.loads(run(capsys, "scan", tmp_path, "--format=json")[1])
    assert report["opened_by_name"] == [
        {"library": "libcairo.so.2", "package": "cairo", "opened_by": [str(tmp_path / "ffi.py")]}
    ]
    assert "opened_by_name" in run(capsys, "scan", tmp_path, "--ignore=*.py", "--format=json")[1]
    assert "Opened" not in run(capsys, "scan", tmp_path, "--ignore=*.py")[1]

    # An optional library must not fail a check, and one that is installed is not worth a line.
    (tmp_path / "x.so").unlink()
    code, out, _ = run(capsys, "check", tmp_path)
    assert code == 0 and "libcairo.so.2" in out
    system = tmp_path / "system"
    write_elf(system / "libcairo.so.9")
    monkeypatch.setattr(cli, "library_directories", lambda: [system])
    assert "Opened" not in run(capsys, "check", tmp_path)[1]


def test_where_points_to_scan_for_libraries_opened_by_name(tmp_path, capsys):
    write_elf(tmp_path / "x.so", ["libGL.so.1"])
    assert "by name" not in run(capsys, "where", tmp_path)[1]
    (tmp_path / "ffi.py").write_text("ctypes.CDLL('libcairo.so.2')")
    assert "by name" in run(capsys, "where", tmp_path)[1]


def test_packages_from_another_repository_say_so(tmp_path, capsys):
    write_elf(tmp_path / "x.so", ["libzmq.so.5"])
    _, out, _ = run(capsys, "scan", tmp_path, "--distro=rhel:9")
    assert "zeromq (EPEL)" in out and "@" not in out and "install -y epel-release &&" in out
    _, out, err = run(capsys, "scan", tmp_path, "--distro=rhel:9", "--format=packages")
    assert out == "zeromq\n" and "EPEL" in err
    _, out, _ = run(capsys, "where", tmp_path)
    assert "yes    rhel:9       zeromq" in out
    report = json.loads(run(capsys, "scan", tmp_path, "--distro=rhel:9", "--format=json")[1])
    assert report["packages"] == [report["libraries"][0]["package"]] == ["zeromq"]


def test_libraries_inside_the_libc_package_are_not_listed(tmp_path, capsys):
    write_elf(tmp_path / "x.so", ["libnsl.so.1"])
    assert "No system packages needed" in run(capsys, "scan", tmp_path)[1]


def test_check_fails_when_a_library_is_missing(tmp_path, capsys):
    write_elf(tmp_path / "x.so", ["libGL.so.1"])
    code, out, _ = run(capsys, "check", tmp_path)
    assert code == 1 and "libgl1" in out


def test_check_passes_when_everything_is_present(tmp_path, capsys, monkeypatch):
    write_elf(tmp_path / "app/x.so", ["libGL.so.1"])
    write_elf(tmp_path / "sys/libGL.so.1")
    monkeypatch.setattr(cli, "library_directories", lambda: [tmp_path / "sys"])
    assert run(capsys, "check", tmp_path / "app")[0] == 0


def test_check_still_works_on_an_unsupported_distro(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(cli, "host_distro_id", lambda: None)
    write_elf(tmp_path / "x.so", ["libGL.so.1"])
    code, out, _ = run(capsys, "check", tmp_path)
    assert code == 1 and "libGL.so.1" in out


def test_scan_needs_a_distro_when_the_host_is_unsupported(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(cli, "host_distro_id", lambda: None)
    code, _, err = run(capsys, "scan", tmp_path)
    assert code == 2 and "--distro" in err


def test_glibc_only_project_fails_on_alpine(tmp_path, capsys):
    write_elf(tmp_path / "x.so", ["libc.so.6"])
    code, _, err = run(capsys, "scan", tmp_path, "--distro", "alpine:3.25")
    assert code == 1 and "glibc" in err and "musl" in err


def test_bad_arguments_exit_2(tmp_path, capsys):
    assert run(capsys, "scan", tmp_path / "nope")[0] == 2
    assert run(capsys, "scan", tmp_path, "--distro", "beos")[0] == 2


def test_names_from_binaries_cannot_inject_terminal_or_ci_commands(tmp_path, capsys):
    write_elf(tmp_path / "x.so", ["lib\n::error::pwned\x1b[2J.so"])
    for fmt in ("text", "packages", "json"):
        _, out, err = run(capsys, "scan", tmp_path, f"--format={fmt}")
        assert "\n::error" not in out + err and "\x1b" not in out + err


def test_module_entry_point():
    result = subprocess.run(
        [sys.executable, "-m", "pkgpls", "--version"], capture_output=True, text=True
    )
    assert result.returncode == 0 and result.stdout.startswith("pkgpls ")


def test_check_does_not_pass_when_something_could_not_be_read(tmp_path, capsys):
    (tmp_path / "bad.so").write_bytes(b"\x7fELF\x02\x01")
    code, out, _ = run(capsys, "check", tmp_path)
    assert code == 1
    assert "bad.so" in out and "Nothing is missing" not in out


def test_scan_explains_gpu_libraries(tmp_path, capsys):
    write_elf(tmp_path / "x.so", ["libGL.so.1", "libcuda.so.1", "libcudnn.so.9", "libnope.so.1"])
    _, out, _ = run(capsys, "scan", tmp_path, "--distro", "debian:13")
    assert "but on PyPI" in out and "nvidia-cudnn-cu12" in out and "torch.version" in out
    assert "From the NVIDIA driver" in out and "--gpus all" in out
    unknown = out.partition("install from the vendor")[2]
    assert "libnope.so.1" in unknown and "libcuda" not in unknown and "libcudnn" not in unknown
    _, out, _ = run(capsys, "where", tmp_path)
    assert "and the NVIDIA driver" in out


@pytest.fixture
def two_openssls():
    write_map(distro.DATA / "debian-11.txt.gz", {"libssl.so.1.1": "libssl1.1"})
    write_map(distro.DATA / "debian-13.txt.gz", {"libssl.so.3": "libssl3"})


@pytest.mark.usefixtures("two_openssls")
def test_find_explains_a_library_from_an_older_release(capsys):
    code, out, _ = run(capsys, "find", "libssl.so.1.1", "--distro", "debian:13")
    assert code == 1
    assert "Not found" not in out
    assert "debian:13, which has libssl.so.3 (libssl3)" in re.sub(r"\s+", " ", out)
    assert "built for an older release" in re.sub(r"\s+", " ", out)
    assert re.search(r"debian\s+11\s+libssl1\.1", out)


@pytest.mark.usefixtures("two_openssls")
def test_find_json_tells_where_else_a_library_is(capsys):
    _, out, _ = run(capsys, "find", "libssl.so.1.1", "--distro", "debian:13", "--format", "json")
    entry = json.loads(out)["libssl.so.1.1"]
    assert entry["elsewhere"] == {"debian:11": "libssl1.1"}
    assert entry["this_release_has"] == {"library": "libssl.so.3", "package": "libssl3"}


@pytest.mark.usefixtures("two_openssls")
def test_packages_format_says_why_on_stderr(capsys):
    code, out, err = run(
        capsys, "find", "libssl.so.1.1", "--distro", "debian:13", "--format", "packages"
    )
    assert (code, out) == (1, "")
    assert "has libssl.so.3 (libssl3)" in err
    assert "debian:11" in err


@pytest.mark.usefixtures("two_openssls")
def test_scan_explains_a_library_from_an_older_release(tmp_path, capsys):
    write_elf(tmp_path / "app", ["libssl.so.1.1", "libc.so.6"])
    _, out, _ = run(capsys, "scan", tmp_path, "--distro", "debian:13")
    text = re.sub(r"\s+", " ", out)
    assert "debian:13, which has libssl.so.3 (libssl3)" in text
    assert "debian:11" in text


REPORT = "https://github.com/lucas-gonzales-dev/pkgpls/issues/new?template=wrong-package.yml"


def test_a_library_no_release_has_gets_a_filled_in_issue_link(capsys):
    _, out, _ = run(capsys, "find", "libnowhere.so.9", "--distro", "debian:13")
    assert f"{REPORT}&distro=debian%3A13&library=libnowhere.so.9" in out
    _, _, err = run(
        capsys, "find", "libnowhere.so.9", "--distro", "debian:13", "--format", "packages"
    )
    assert f"{REPORT}&distro=debian%3A13&library=libnowhere.so.9" in err


def test_no_issue_link_where_the_answer_is_known_or_the_output_is_for_programs(capsys):
    _, out, err = run(capsys, "find", "libcairo.so.2", "--distro", "rhel:9")
    assert "issues/new" not in out + err  # other releases have it
    _, out, err = run(
        capsys, "find", "libnowhere.so.9", "--distro", "debian:13", "--format", "json"
    )
    assert "issues/new" not in out + err
    _, out, _ = run(capsys, "find", "GLIBC_9.99")
    assert "issues/new" not in out


def test_the_issue_link_cannot_carry_a_hostile_name(capsys):
    _, out, _ = run(capsys, "find", "libx.so.1&template=evil\n", "--distro", "debian:13")
    links = [line for line in out.splitlines() if "issues/new" in line]
    assert all("&template=evil" not in link and "\n" not in link for link in links)
