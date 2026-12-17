import gzip
import io
import json
import plistlib
import tarfile

import pytest

pytest.importorskip("tomllib", reason="the index builder needs Python 3.11+")

import build_index as bi


def gz(text):
    return io.BytesIO(gzip.compress(text.encode()))


def tgz(files):
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w:gz") as tar:
        for name, text in files.items():
            info = tarfile.TarInfo(name)
            info.size = len(text.encode())
            tar.addfile(info, io.BytesIO(text.encode()))
    out.seek(0)
    return out


def test_debian_contents_keeps_only_default_library_directories():
    source = gz(
        "usr/lib/x86_64-linux-gnu/libGL.so.1\t  libs/libgl1\n"
        "lib/x86_64-linux-gnu/libcap.so.2   universe/libs/libcap2\n"
        "usr/lib/x86_64-linux-gnu/samba/libprivate.so.0 libs/samba-libs\n"
        "usr/share/doc/a file/libfake.so.1 doc/fake\n"
    )
    assert set(bi.parse_debian(source)) == {("libGL.so.1", "libgl1"), ("libcap.so.2", "libcap2")}


def test_debian_contents_splits_shared_ownership():
    source = gz("usr/lib/x86_64-linux-gnu/libx.so.1 libs/b,universe/libs/a\n")
    assert set(bi.parse_debian(source)) == {("libx.so.1", "a"), ("libx.so.1", "b")}


def test_debian_ignores_unversioned_links_from_dev_packages():
    source = gz(
        "usr/lib/x86_64-linux-gnu/libGL.so libs/libgl-dev\n"
        "usr/lib/x86_64-linux-gnu/libodd.so libs/libodd\n"
    )
    assert set(bi.parse_debian(source)) == {("libodd.so", "libodd")}


def test_fedora_reads_64bit_unversioned_provides_only():
    xml = """<metadata xmlns="http://linux.duke.edu/metadata/common"
      xmlns:rpm="http://linux.duke.edu/metadata/rpm">
      <package type="rpm"><name>libglvnd-glx</name><arch>x86_64</arch><format><rpm:provides>
        <rpm:entry name="libGL.so.1()(64bit)"/><rpm:entry name="libGL.so.1(V1)(64bit)"/>
      </rpm:provides><rpm:requires><rpm:entry name="libX11.so.6()(64bit)"/></rpm:requires>
      </format></package>
      <package type="rpm"><name>libglvnd-glx</name><arch>i686</arch><format><rpm:provides>
        <rpm:entry name="libOLD.so.1"/></rpm:provides></format></package></metadata>"""
    assert set(bi.parse_rpm(io.BytesIO(xml.encode()))) == {("libGL.so.1", "libglvnd-glx")}


def test_alpine_reads_so_provides():
    index = "P:libpq\nV:1\np:so:libpq.so.5=5.19 cmd:x=1\n\nP:nolibs\nV:1\n\n"
    assert set(bi.parse_apk(tgz({"APKINDEX": index}))) == {("libpq.so.5", "libpq")}


def test_wolfi_counts_only_the_latest_build_of_a_package():
    index = (
        "P:libssl3\nV:3.0-r0\nt:1\np:so:libold.so.1=1\n\n"
        "P:glibc\nV:2.43-r1\nt:5\np:so-ver:libc.so.6=2.43\n\n"
        "P:libssl3\nV:3.5-r0\nt:9\np:so-ver:libssl.so.3=3.5 cmd:x=1\n\n"
    )
    assert set(bi.parse_apk(tgz({"APKINDEX": index}))) == {
        ("libssl.so.3", "libssl3"), ("libc.so.6", "glibc"), ("GLIBC_2.43", "glibc"),
    }  # fmt: skip


def test_void_reads_the_property_list(monkeypatch):
    index = {
        "glibc": {"pkgver": "glibc-2.41_1", "shlib-provides": ["libc.so.6"]},
        "data": {"pkgver": "data-1_1"},
    }
    data = tgz({"index.plist": plistlib.dumps(index).decode()})
    monkeypatch.setattr(bi, "_unzstd", gzip.decompress)
    assert set(bi.parse_xbps(data)) == {("GLIBC_2.41", "glibc"), ("libc.so.6", "glibc")}


def test_symbol_versions_are_kept_apart_from_libraries():
    index = {
        "liba.so.1": "a", "GLIBC_2.9": "glibc", "GLIBC_2.34": "glibc",
        "libstdc++.so.6.0.33": "libstdc++6", "GLIBCXX_3.4.9": "libstdc++",
    }  # fmt: skip
    versions, packages = bi.split_versions(index, {"GLIBC": "2.36"})
    assert versions == {"GLIBC": "2.36", "GLIBCXX": "3.4.33"}
    assert packages == {"liba.so.1": "a", "libstdc++.so.6.0.33": "libstdc++6"}
    assert bi.split_versions(index, {})[0]["GLIBC"] == "2.34"


def test_arch_reads_name_from_desc_whatever_the_member_order():
    files = {
        "libglvnd-1.7.0-1/files": "%FILES%\nusr/lib/\nusr/lib/libGL.so.1\nusr/lib/x/liba.so.1\n",
        "libglvnd-1.7.0-1/desc": "%FILENAME%\nf\n\n%NAME%\nlibglvnd\n",
    }
    assert set(bi.parse_arch(tgz(files))) == {("libGL.so.1", "libglvnd")}


def test_two_part_sonames_survive_next_to_a_shorter_link():
    # The real SONAME here is libbz2.so.1.0, even though libbz2.so.1 exists too.
    pairs = [("libbz2.so.1", "libbz2-1.0"), ("libbz2.so.1.0", "libbz2-1.0")]
    assert bi.build(pairs, {}) == dict(pairs)


@pytest.mark.parametrize(
    ("soname", "packages", "expected"),
    [
        ("libcurl.so.4", ["firebird-utils", "libcurl4t64"], "libcurl4t64"),
        ("libssl.so.3", ["aaa", "openssl-libs"], "openssl-libs"),
        ("libfoo.so.1", ["foo-dev", "zfoo-libs"], "zfoo-libs"),
        ("libq.so.1", ["bbb", "aaa"], "aaa"),
        ("libpq.so.5", ["libpq-16", "libpq-18", "libpq-17"], "libpq-18"),
    ],
)
def test_ambiguous_sonames_prefer_the_library_package(soname, packages, expected):
    assert bi.build([(soname, p) for p in packages], {})[soname] == expected


def test_overrides_win():
    assert bi.build([("libblas.so.3", "x")], {"libblas.so.3": "libblas3"}) == {
        "libblas.so.3": "libblas3"
    }


def test_output_is_reproducible(tmp_path):
    bi.write(tmp_path / "a.gz", {}, {"b": "1", "a": "2"})
    bi.write(tmp_path / "b.gz", {}, {"a": "2", "b": "1"})
    assert (tmp_path / "a.gz").read_bytes() == (tmp_path / "b.gz").read_bytes()


def test_refuses_to_publish_a_suspiciously_small_index():
    with pytest.raises(SystemExit, match="only 1 libraries"):
        bi.ensure_plausible("debian:13", {"libc.so.6": "libc6"})


def test_rejects_package_names_that_could_reach_a_shell():
    with pytest.raises(SystemExit, match="invalid package name"):
        bi.build([("liba.so.1", "x;rm")], {})


def test_debian_packages_that_are_no_longer_published_are_dropped(monkeypatch):
    # Contents files keep listing packages that an update has replaced.
    files = {
        "https://x/noble/Contents-amd64.gz": "usr/lib/liba.so.1 a1\nusr/lib/libb.so.1 b1\n",
        "https://x/noble/main/binary-amd64/Packages.gz": "Package: a1\nDepends: b1\n",
        "https://x/noble/universe/binary-amd64/Packages.gz": "Package: a2\n",
    }
    monkeypatch.setattr(bi, "_download", lambda url: gz(files[url]).read())
    distro = {"format": "debian", "urls": ["https://x/noble/Contents-amd64.gz"]}
    assert len(bi.read_pairs(distro)) == 2
    distro["components"] = ["main", "universe"]
    assert bi.read_pairs(distro) == [("liba.so.1", "a1")]


def test_graphics_driver_packages_are_never_suggested():
    # They must match the kernel driver, so naming one version can break the display.
    pairs = [
        ("libcuda.so.1", "libnvidia-compute-390"),
        ("libcuda.so.1", "libnvidia-compute-580-server"),
        ("libnvidia-egl-wayland.so.1", "libnvidia-egl-wayland1"),
    ]
    assert bi.build(pairs, {}) == {"libnvidia-egl-wayland.so.1": "libnvidia-egl-wayland1"}


@pytest.mark.parametrize("path", sorted(bi.DATA.glob("*.gz")), ids=lambda path: path.name)
def test_shipped_maps_avoid_packages_that_make_apt_remove_others(path):
    index = json.loads(gzip.decompress(path.read_bytes()))["packages"]
    assert not [package for package in index.values() if bi.DRIVER.fullmatch(package)]
    if path.name.startswith(("debian", "ubuntu")):
        assert index["libjack.so.0"] == "libjack-jackd2-0"
        assert index["libc++.so.1"] == "libc++1"
        assert index["libomp.so.5"] == "libomp5"
    if path.name.startswith("ubuntu"):
        assert index["libappindicator3.so.1"] == "libayatana-appindicator3-1"
