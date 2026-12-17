import gzip
import json

import pytest
from elfbuilder import I386, write_elf

from sysneeds import distro
from sysneeds.distro import UnknownDistro, find_distro, host_distro_id, library_directories


@pytest.fixture(autouse=True)
def indexes(tmp_path, monkeypatch):
    for name in ("debian-12", "debian-13", "alpine-3.9", "alpine-3.25", "arch", "ubuntu-24.04"):
        body = json.dumps({"libGL.so.1": f"gl-{name}", "libnsl.so.1": "libc6"}).encode()
        (tmp_path / f"{name}.json.gz").write_bytes(gzip.compress(body))
    monkeypatch.setattr(distro, "DATA", tmp_path)


def test_exact_release():
    found = find_distro("debian:12")
    assert (found.id, found.libc, found.packages["libGL.so.1"]) == (
        "debian:12", "glibc", "gl-debian-12",
    )  # fmt: skip


def test_no_version_means_newest_release_compared_numerically():
    assert find_distro("alpine").id == "alpine:3.25"
    assert find_distro("arch").id == "arch"


def test_point_release_matches_its_series():
    assert find_distro("alpine:3.25.1").id == "alpine:3.25"
    assert find_distro("debian:13.8").id == "debian:13"


@pytest.mark.parametrize("name", ["debian:1", "gentoo", "", "../debian:13", "debian:130"])
def test_unknown_distro_lists_the_alternatives(name):
    with pytest.raises(UnknownDistro, match="debian:13"):
        find_distro(name)


@pytest.mark.parametrize(
    ("os_release", "expected"),
    [
        ('ID=debian\nVERSION_ID="13"\n', "debian:13"),
        ("ID=alpine\nVERSION_ID=3.25.1\n", "alpine:3.25.1"),
        ("ID=arch\n", "arch"),
        ("ID=manjaro\nID_LIKE=arch\nVERSION_ID=26\n", "arch"),
        ('ID=pop\nID_LIKE="ubuntu debian"\nVERSION_ID="24.04"\n', "ubuntu:24.04"),
        ('ID=linuxmint\nID_LIKE="ubuntu debian"\nVERSION_ID="22"\n', None),
        ("ID=gentoo\n", None),
        ("", None),
    ],
)
def test_host_detection(tmp_path, os_release, expected):
    path = tmp_path / "os-release"
    path.write_text(os_release)
    assert host_distro_id(path) == expected


def test_host_detection_without_os_release(tmp_path):
    assert host_distro_id(tmp_path / "missing") is None


def test_install_command():
    assert find_distro("debian:13").install_command(["b", "a"], unattended=True) == (
        "apt-get install -y --no-remove --no-install-recommends a b"
    )
    assert find_distro("debian:13").install_command(["a"], unattended=False) == (
        "apt-get install --no-install-recommends a"
    )
    assert (
        find_distro("alpine:3.25").install_command(["a"], unattended=True) == "apk add --no-cache a"
    )


def test_library_directories_follow_ld_so_conf_includes(tmp_path):
    conf = tmp_path / "etc/ld.so.conf.d"
    conf.mkdir(parents=True)
    (tmp_path / "etc/ld.so.conf").write_text(f"include {conf}/*.conf\n")
    (conf / "a.conf").write_text("# comment\n/opt/vendor/lib\n")
    found = [str(d) for d in library_directories(tmp_path / "etc", {"LD_LIBRARY_PATH": "/x:/y"})]
    assert found[:3] == ["/x", "/y", "/opt/vendor/lib"]
    assert "/usr/lib" in found


def test_library_directories_survive_an_include_loop(tmp_path):
    (tmp_path / "ld.so.conf").write_text(f"include {tmp_path}/ld.so.conf\n")
    assert library_directories(tmp_path, {})


def test_host_arch_is_the_userland_not_the_kernel(tmp_path, monkeypatch):
    # A 32-bit container on a 64-bit kernel: uname reports the kernel.
    monkeypatch.setattr(distro.platform, "machine", lambda: "x86_64")
    python = write_elf(tmp_path / "python3", machine=I386, bits=32)
    monkeypatch.setattr(distro.sys, "executable", str(python))
    assert distro.host_arch() == "i686"


@pytest.mark.parametrize("executable", ["", "/nonexistent/python3"])
def test_host_arch_falls_back_to_the_kernel(monkeypatch, executable):
    monkeypatch.setattr(distro.platform, "machine", lambda: "aarch64")
    monkeypatch.setattr(distro.sys, "executable", executable)
    assert distro.host_arch() == "aarch64"
