import gzip
import io
import plistlib
import tarfile

import pytest

pytest.importorskip("tomllib", reason="the index builder needs Python 3.11+")

import build_index as bi
from pkgpls.distro import read_table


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
    index = "P:libpq\nV:1\np:so:libpq.so.5=5.19 py3.12:x=1\n\nP:nolibs\nV:1\n\n"
    assert set(bi.parse_apk(tgz({"APKINDEX": index}))) == {("libpq.so.5", "libpq")}


def test_wolfi_counts_only_the_latest_build_of_a_package():
    index = (
        "P:libssl3\nV:3.0-r0\nt:1\np:so:libold.so.1=1\n\n"
        "P:glibc\nV:2.43-r1\nt:5\np:so-ver:libc.so.6=2.43\n\n"
        "P:libssl3\nV:3.5-r0\nt:9\np:so-ver:libssl.so.3=3.5 py3.12:x=1\n\n"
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


def test_pkg_config_modules_come_from_every_kind_of_index(monkeypatch):
    contents = "usr/lib/x86_64-linux-gnu/pkgconfig/cairo.pc  libdevel/libcairo2-dev\n"
    assert set(bi.parse_debian(gz(contents))) == {("pc:cairo", "libcairo2-dev")}
    xml = """<metadata xmlns="http://linux.duke.edu/metadata/common"
      xmlns:rpm="http://linux.duke.edu/metadata/rpm"><package type="rpm"><name>cairo-devel</name>
      <format><rpm:provides><rpm:entry name="pkgconfig(cairo)"/></rpm:provides></format>
      </package></metadata>"""
    assert set(bi.parse_rpm(io.BytesIO(xml.encode()))) == {("pc:cairo", "cairo-devel")}
    index = "P:cairo-dev\nV:1\np:pc:cairo=1.18 py3.12:x=1\n\n"
    assert set(bi.parse_apk(tgz({"APKINDEX": index}))) == {("pc:cairo", "cairo-dev")}
    files = {"c-1-1/desc": "%NAME%\ncairo\n", "c-1-1/files": "usr/lib/pkgconfig/cairo.pc\n"}
    assert set(bi.parse_arch(tgz(files))) == {("pc:cairo", "cairo")}
    plist = {"gtk-devel": {"pkgver": "gtk-devel-1_1", "provides": ["pc:gtk+-3.0-3.24.1_1"]}}
    monkeypatch.setattr(bi, "_unzstd", gzip.decompress)
    data = tgz({"index.plist": plistlib.dumps(plist).decode()})
    assert set(bi.parse_xbps(data)) == {("pc:gtk+-3.0", "gtk-devel")}


def test_fallbacks_only_fill_gaps():
    assert bi.build([("pc:a", "a-devel")], {}, {"pc:a": "x", "pc:b": "b-devel"}) == {
        "pc:a": "a-devel",
        "pc:b": "b-devel",
    }


def test_repositories_to_enable_only_add_what_is_missing(monkeypatch):
    found = {"base": [("a", "a")], "crb": [("a", "a2"), ("b", "b")], "epel": [("b", "b2")]}
    monkeypatch.setattr(bi, "_open_rpm", lambda url: url)
    monkeypatch.setitem(bi.PARSERS, "rpm", lambda url: iter(found[url]))
    distro = {"format": "rpm", "urls": ["base"], "extra": {"CRB": ["crb"], "EPEL": ["epel"]}}
    assert bi.read_pairs(distro) == [("a", "a"), ("b", "b@CRB")]


CONTENTS = """\
usr/include/openssl/ssl.h libdevel/libssl-dev
usr/include/openssl/err.h libdevel/libssl-dev
usr/lib/x86_64-linux-gnu/pkgconfig/openssl.pc libdevel/libssl-dev
usr/lib/x86_64-linux-gnu/pkgconfig/libcrypto.pc libdevel/libssl-dev
usr/lib/x86_64-linux-gnu/libssl.so libdevel/libssl-dev
usr/include/X11/extensions/Xrandr.h libdevel/libxrandr-dev
usr/lib/x86_64-linux-gnu/pkgconfig/xrandr.pc libdevel/libxrandr-dev
usr/include/X11/extensions/XTest.h libdevel/libxtst-dev
usr/lib/x86_64-linux-gnu/pkgconfig/xtst.pc libdevel/libxtst-dev
usr/include/glib-2.0/glib.h libdevel/libglib2.0-dev
usr/include/glib-2.0/config.h libdevel/libglib2.0-dev
usr/lib/x86_64-linux-gnu/pkgconfig/glib-2.0.pc libdevel/libglib2.0-dev
usr/include/x86_64-linux-gnu/sys/socket.h libdevel/libc6-dev
usr/include/taken.h libdevel/nomodule-dev
usr/include/glib-2.0/taken.h libdevel/libglib2.0-dev
usr/lib/x86_64-linux-gnu/cmake/OpenSSL/OpenSSLConfig.cmake libdevel/libssl-dev
usr/share/glib-2.0/cmake/glib-config.cmake libdevel/libglib2.0-dev
usr/bin/gsl-config libdevel/libgsl-dev
usr/lib/x86_64-linux-gnu/pkgconfig/gsl.pc libdevel/libgsl-dev
usr/bin/mysql_config libdevel/libmariadb-dev
usr/lib/x86_64-linux-gnu/pkgconfig/libmariadb.pc libdevel/libmariadb-dev
usr/bin/gsl-histogram math/gsl-bin
"""


def test_headers_lead_to_the_module_of_their_only_owner():
    headers = bi.build_headers(CONTENTS.splitlines(), {"z/": "zlib"})
    assert headers["openssl/"] == "openssl" and "openssl/ssl.h" not in headers
    assert headers["-lssl"] == "openssl"
    assert headers["cmake:openssl"] == "openssl" and headers["cmake:glib"] == "glib-2.0"
    assert headers["X11/extensions/Xrandr.h"] == "xrandr" and "X11/" not in headers
    assert headers["glib.h"] == "glib-2.0"
    assert headers["sys/"] == "libc" and headers["z/"] == "zlib"
    # Names that say nothing about the package, or that belong to another one.
    assert "config.h" not in headers and "taken.h" not in headers


def test_config_programs_lead_to_the_module_of_their_package():
    # Build scripts call gsl-config or mysql_config to find the library
    headers = bi.build_headers(CONTENTS.splitlines(), {})
    assert headers["gsl-config"] == "gsl" and headers["mysql_config"] == "libmariadb"
    assert "gsl-histogram" not in headers


def test_graphics_driver_packages_are_never_suggested():
    # They must match the kernel driver, so naming one version can break the display.
    pairs = [
        ("libcuda.so.1", "libnvidia-compute-390"),
        ("libcuda.so.1", "libnvidia-compute-580-server"),
        ("libnvidia-egl-wayland.so.1", "libnvidia-egl-wayland1"),
    ]
    assert bi.build(pairs, {}) == {"libnvidia-egl-wayland.so.1": "libnvidia-egl-wayland1"}


def test_cut_down_and_32_bit_rpm_packages_are_never_suggested():
    entries = [("postgresql-devel-mini", "libpq"), ("postgresql-devel", "libpq")]
    entries += [("zlib-devel-32bit", "zlib"), ("zlib-devel", "zlib")]
    xml = "".join(
        f"<package><name>{name}</name><format><rpm:provides>"
        f'<rpm:entry name="pkgconfig({module})"/></rpm:provides></format></package>'
        for name, module in entries
    )
    xml = f"""<metadata xmlns="http://linux.duke.edu/metadata/common"
      xmlns:rpm="http://linux.duke.edu/metadata/rpm">{xml}</metadata>"""
    assert set(bi.parse_rpm(io.BytesIO(xml.encode()))) == {
        ("pc:libpq", "postgresql-devel"),
        ("pc:zlib", "zlib-devel"),
    }


def test_private_alpine_names_are_left_out():
    index = "P:dotnet\nV:1\np:so:dotnet9:libx.so=0 so:libdn.so.1=1\n\n"
    assert set(bi.parse_apk(tgz({"APKINDEX": index}))) == {("libdn.so.1", "dotnet")}


@pytest.mark.parametrize("path", sorted(bi.DATA.glob("*.gz")), ids=lambda path: path.name)
def test_shipped_maps_avoid_packages_that_make_apt_remove_others(path):
    index, _ = read_table(path)
    assert not [package for package in index.values() if bi.UNWANTED.fullmatch(package)]
    for module in ("openssl", "zlib", "libpq", "libffi", "cairo", "python3", "libc", "linux"):
        assert f"pc:{module}" in index
    if path.name.startswith(("debian", "ubuntu")):
        assert index["libjack.so.0"] == "libjack-jackd2-0"
        assert index["libc++.so.1"] == "libc++1"
        assert index["libomp.so.5"] == "libomp5"
        # MIT, as projects expect: Heimdal keeps its headers where compilers don't look
        assert index["pc:krb5-gssapi"] == index["pc:kadm-client"] == "libkrb5-dev"
        assert index["libclang.so"] == "libclang-dev"
    if path.name.startswith("ubuntu"):
        assert index["libappindicator3.so.1"] == "libayatana-appindicator3-1"


def test_programs_come_from_every_index_that_lists_them(monkeypatch):
    contents = "usr/bin/protoc  devel/protobuf-compiler\nbin/dot  graphics/graphviz\n"
    assert {p for p in bi.parse_debian(gz(contents)) if p[0].startswith("bin:")} == {
        ("bin:protoc", "protobuf-compiler"),
        ("bin:dot", "graphviz"),
    }
    xml = """<metadata xmlns="http://linux.duke.edu/metadata/common"
      xmlns:rpm="http://linux.duke.edu/metadata/rpm"><package type="rpm">
      <name>protobuf-compiler</name><format><file>/usr/bin/protoc</file>
      <file type="dir">/usr/bin/x</file></format>
      </package></metadata>"""
    assert set(bi.parse_rpm(io.BytesIO(xml.encode()))) == {("bin:protoc", "protobuf-compiler")}
    index = "P:protoc\nV:1\np:cmd:protoc=29 so:libprotoc.so.29=0\n\n"
    assert ("bin:protoc", "protoc") in set(bi.parse_apk(tgz({"APKINDEX": index})))
    files = {"p-1-1/desc": "%NAME%\nprotobuf\n", "p-1-1/files": "usr/bin/protoc\nusr/bin/\n"}
    assert set(bi.parse_arch(tgz(files))) == {("bin:protoc", "protobuf")}


def test_a_program_goes_to_the_package_named_after_it():
    pairs = [("bin:dot", "graphviz-docs-tools"), ("bin:dot", "graphviz")]
    assert bi.build(pairs, {})["bin:dot"] == "graphviz"


def test_a_program_with_so_in_its_name_is_not_a_library():
    pairs = [("bin:dict.sort", "dict-tools"), ("bin:dict.sort", "dict")]
    assert bi.build(pairs, {})["bin:dict.sort"] == "dict"


# ARM64: the same indexes, built for aarch64, stored as what differs from x86-64.


def test_each_index_url_has_an_arm64_twin():
    debian = {
        "id": "ubuntu:24.04",
        "format": "debian",
        "components": ["main"],
        "urls": [
            "https://archive.ubuntu.com/ubuntu/dists/noble/Contents-amd64.gz",
            "https://deb.debian.org/debian/dists/trixie/main/Contents-amd64.gz",
        ],
    }
    arm = bi.for_arch(debian, "aarch64")
    assert arm["urls"] == [
        "https://ports.ubuntu.com/ubuntu-ports/dists/noble/Contents-arm64.gz",
        "https://deb.debian.org/debian/dists/trixie/main/Contents-arm64.gz",
    ]
    rpm = {
        "id": "rhel:9",
        "format": "rpm",
        "urls": [
            "https://dl.rockylinux.org/pub/rocky/9/BaseOS/x86_64/os",
            "https://download.opensuse.org/tumbleweed/repo/oss",
            "https://download.opensuse.org/distribution/leap/16.0/repo/oss",
        ],
        "extra": {"EPEL": ["https://dl.fedoraproject.org/pub/epel/9/Everything/x86_64"]},
    }
    arm = bi.for_arch(rpm, "aarch64")
    assert arm["urls"] == [
        "https://dl.rockylinux.org/pub/rocky/9/BaseOS/aarch64/os",
        "https://download.opensuse.org/ports/aarch64/tumbleweed/repo/oss",
        "https://download.opensuse.org/distribution/leap/16.0/repo/oss",  # one repo, every arch
    ]
    assert arm["extra"] == {"EPEL": ["https://dl.fedoraproject.org/pub/epel/9/Everything/aarch64"]}
    void = {
        "id": "void",
        "format": "xbps",
        "urls": ["https://repo-default.voidlinux.org/current/x86_64-repodata"],
    }
    assert bi.for_arch(void, "aarch64")["urls"] == [
        "https://repo-default.voidlinux.org/current/aarch64/aarch64-repodata"
    ]
    # Arch Linux has no official aarch64 port
    assert bi.for_arch({"id": "arch", "format": "arch", "urls": ["x"]}, "aarch64") is None


def test_arm64_paths_are_read():
    contents = (
        "usr/lib/aarch64-linux-gnu/libz.so.1 libs/zlib1g\n"
        "usr/lib/aarch64-linux-gnu/pkgconfig/zlib.pc libdevel/zlib1g-dev\n"
    )
    pairs = set(bi.parse_debian(io.BytesIO(gzip.compress(contents.encode()))))
    assert ("libz.so.1", "zlib1g") in pairs and ("pc:zlib", "zlib1g-dev") in pairs


def test_a_repository_of_every_arch_gives_only_the_wanted_ones():
    xml = "".join(
        f'<package type="rpm"><name>{name}</name><arch>{arch}</arch><format><rpm:provides>'
        f'<rpm:entry name="libx.so.1()(64bit)"/></rpm:provides></format></package>'
        for name, arch in (("x-amd", "x86_64"), ("x-arm", "aarch64"))
    )
    xml = f"""<metadata xmlns="http://linux.duke.edu/metadata/common"
      xmlns:rpm="http://linux.duke.edu/metadata/rpm">{xml}</metadata>"""
    assert list(bi.parse_rpm(io.BytesIO(xml.encode()))) == [("libx.so.1", "x-amd")]
    assert list(bi.parse_rpm(io.BytesIO(xml.encode()), "aarch64")) == [("libx.so.1", "x-arm")]


def test_the_arm64_map_keeps_only_what_differs():
    x86 = {"libz.so.1": "zlib1g", "libquadmath.so.0": "libquadmath0", "bin:protoc": "pc"}
    arm = {"libz.so.1": "zlib1g", "ld-linux-aarch64.so.1": "libc6", "bin:protoc": "protobuf"}
    assert bi.differences(x86, arm) == {
        "ld-linux-aarch64.so.1": "libc6",
        "bin:protoc": "protobuf",
        "libquadmath.so.0": "-",
    }


@pytest.mark.parametrize(
    "path", sorted((bi.DATA / "aarch64").glob("*.gz")), ids=lambda path: path.name
)
def test_shipped_arm64_ports_are_small_and_sound(path):
    from pkgpls.distro import PACKAGE

    assert (bi.DATA / path.name).is_file()  # the x86-64 map it changes
    assert path.stat().st_size < 64 * 1024
    lines = gzip.decompress(path.read_bytes()).decode().split("\n")[1:-1]
    pairs = dict(line.split("\t") for line in lines)
    assert all(package == "-" or PACKAGE.fullmatch(package) for package in pairs.values())
    assert "ld-linux-x86-64.so.2" not in pairs or pairs["ld-linux-x86-64.so.2"] == "-"
