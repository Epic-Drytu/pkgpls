import os

import pytest
from elfbuilder import AARCH64, write_elf

from pkgpls.scan import find_missing, find_too_new, scan


def test_reports_external_libraries_and_who_needs_them(tmp_path):
    write_elf(tmp_path / "a/x.so", ["libGL.so.1", "libc.so.6"])
    write_elf(tmp_path / "b/y.so", ["libGL.so.1"])
    (tmp_path / "readme.txt").write_text("not an ELF file")
    result = scan([tmp_path], arch="x86_64", libc="glibc")
    assert result.needs == {"libGL.so.1": [tmp_path / "a/x.so", tmp_path / "b/y.so"]}
    assert result.scanned == 2


def test_bundled_libraries_are_not_system_needs(tmp_path):
    write_elf(tmp_path / "pkg/ext.so", ["liba.so.1", "libb.so.2", "libc1.so.3"])
    write_elf(tmp_path / "libs/whatever.so", soname="liba.so.1")
    write_elf(tmp_path / "libs/libb.so.2")
    os.symlink("libb.so.2", tmp_path / "libs/libc1.so.3")
    assert scan([tmp_path], arch="x86_64", libc="glibc").needs == {}


def test_bundled_library_for_another_arch_does_not_count(tmp_path):
    write_elf(tmp_path / "ext.so", ["liba.so.1"])
    write_elf(tmp_path / "arm/liba.so.1", machine=AARCH64)
    result = scan([tmp_path], arch="x86_64", libc="glibc")
    assert list(result.needs) == ["liba.so.1"]
    assert result.skipped_arch == 1


def test_single_file_finds_its_siblings_through_origin(tmp_path):
    ext = write_elf(tmp_path / "pkg/ext.so", ["liba.so.1"], runpath="${ORIGIN}/../pkg.libs")
    write_elf(tmp_path / "pkg.libs/liba.so.1")
    assert scan([ext], arch="x86_64", libc="glibc").needs == {}


def test_absolute_runpath_of_this_machine_says_nothing_about_another_distro(tmp_path):
    write_elf(tmp_path / "opt/liba.so.1")
    write_elf(tmp_path / "app/x", ["liba.so.1"], runpath=str(tmp_path / "opt"))
    assert list(scan([tmp_path / "app"], arch="x86_64", libc="glibc").needs) == ["liba.so.1"]


def test_prebuilt_files_for_the_other_libc_are_skipped(tmp_path):
    write_elf(tmp_path / "musl.node", ["libc.musl-x86_64.so.1", "libstdc++.so.6"])
    write_elf(tmp_path / "glibc.node", ["libc.so.6", "libz.so.1"])
    on_debian = scan([tmp_path], arch="x86_64", libc="glibc")
    on_alpine = scan([tmp_path], arch="x86_64", libc="musl")
    assert (list(on_debian.needs), on_debian.skipped_libc) == (["libz.so.1"], 1)
    assert (list(on_alpine.needs), on_alpine.skipped_libc) == (["libstdc++.so.6"], 1)
    assert not on_debian.wrong_libc and not on_alpine.wrong_libc


def test_only_files_for_the_other_libc_means_it_cannot_run(tmp_path):
    write_elf(tmp_path / "app", ["libc.so.6"])
    assert scan([tmp_path], arch="x86_64", libc="musl").wrong_libc


def test_ignore_matches_library_name_or_file_path(tmp_path):
    write_elf(tmp_path / "shim_qt6.so", ["libQt6Core.so.6"])
    write_elf(tmp_path / "gpu.so", ["libcuda.so.1", "libz.so.1"])
    result = scan([tmp_path], arch="x86_64", libc="glibc", ignore=["libcuda*", "*/shim_qt6.so"])
    assert list(result.needs) == ["libz.so.1"]


def test_corrupt_files_are_reported_not_fatal(tmp_path):
    (tmp_path / "bad.so").write_bytes(b"\x7fELF\x02\x01")
    write_elf(tmp_path / "ok.so", ["libz.so.1"])
    result = scan([tmp_path], arch="x86_64", libc="glibc")
    assert list(result.needs) == ["libz.so.1"]
    assert result.unreadable == [tmp_path / "bad.so"]


def test_special_files_and_dangling_links_are_ignored(tmp_path):
    os.mkfifo(tmp_path / "pipe")  # opening this for reading would hang
    os.symlink("/nonexistent", tmp_path / "broken.so")
    assert scan([tmp_path], arch="x86_64", libc="glibc").scanned == 0


def test_overlapping_paths_are_scanned_once(tmp_path):
    ext = write_elf(tmp_path / "x.so", ["libz.so.1"])
    result = scan([tmp_path, ext], arch="x86_64", libc="glibc")
    assert result.scanned == 1 and result.needs == {"libz.so.1": [ext]}


def test_find_missing_looks_in_system_directories(tmp_path):
    write_elf(tmp_path / "app/x", ["libhere.so.1", "libgone.so.1", "libarm.so.1"])
    write_elf(tmp_path / "sys/libhere.so.1")
    write_elf(tmp_path / "sys/libarm.so.1", machine=AARCH64)
    result = scan([tmp_path / "app"], arch="x86_64", libc="glibc")
    missing = find_missing(result.needs, arch="x86_64", directories=[tmp_path / "sys"])
    assert sorted(missing) == ["libarm.so.1", "libgone.so.1"]


def test_find_missing_honours_each_files_absolute_runpath(tmp_path):
    write_elf(tmp_path / "opt/liba.so.1")
    good = write_elf(tmp_path / "app/good", ["liba.so.1"], runpath=str(tmp_path / "opt"))
    bad = write_elf(tmp_path / "app/bad", ["liba.so.1"])
    result = scan([tmp_path / "app"], arch="x86_64", libc="glibc")
    assert result.needs == {"liba.so.1": [bad, good]}
    assert find_missing(result.needs, arch="x86_64", directories=[]) == {"liba.so.1": [bad]}


def test_a_link_given_explicitly_is_followed(tmp_path):
    real = write_elf(tmp_path / "real", ["libz.so.1"])
    os.symlink(real, tmp_path / "link")
    assert scan([tmp_path / "link"], arch="x86_64", libc="glibc").needs == {"libz.so.1": [real]}


def test_single_file_follows_the_bundled_libraries_it_loads(tmp_path):
    ext = write_elf(tmp_path / "pkg/ext.so", ["libqt.so.5"], runpath="$ORIGIN/../libs")
    write_elf(tmp_path / "libs/libqt.so.5", ["libGL.so.1", "libinner.so.1"])
    # Has no search path of its own: it is found through the file that started the chain.
    write_elf(tmp_path / "libs/libinner.so.1", ["libz.so.1"])
    write_elf(tmp_path / "libs/optional_plugin.so", ["libodbc.so.2"])
    result = scan([ext], arch="x86_64", libc="glibc")
    assert list(result.needs) == ["libGL.so.1", "libz.so.1"]
    assert result.scanned == 3


def test_following_survives_dependency_cycles(tmp_path):
    a = write_elf(tmp_path / "liba.so", ["libb.so"], runpath="$ORIGIN")
    write_elf(tmp_path / "libb.so", ["liba.so"], runpath="$ORIGIN")
    assert scan([a], arch="x86_64", libc="glibc").scanned == 2


def test_unreadable_directories_are_reported(tmp_path):
    secret = tmp_path / "secret"
    secret.mkdir()
    secret.chmod(0)
    try:
        if os.access(secret, os.R_OK):
            pytest.skip("running as root")
        result = scan([tmp_path], arch="x86_64", libc="glibc")
    finally:
        secret.chmod(0o700)
    assert result.unreadable == [secret]


def test_ignored_files_may_be_corrupt(tmp_path):
    (tmp_path / "fixture.so").write_bytes(b"\x7fELF\x02\x01")
    result = scan([tmp_path], arch="x86_64", libc="glibc", ignore=["*/fixture.so"])
    assert result.unreadable == []


def test_keeps_the_newest_symbol_version_of_each_file(tmp_path):
    new = write_elf(tmp_path / "new", ["libc.so.6"], versions=["GLIBC_2.9", "GLIBC_2.38"])
    old = write_elf(tmp_path / "old", ["libc.so.6"], versions=["GLIBC_2.17", "GLIBC_PRIVATE"])
    relr = write_elf(tmp_path / "relr", ["libc.so.6"], versions=["GLIBC_ABI_DT_RELR"])
    versions = scan([tmp_path], arch="x86_64", libc="glibc").versions
    assert versions == {"GLIBC": {new: "2.38", old: "2.17", relr: "2.36"}}
    assert find_too_new(versions, {"GLIBC": "2.36"}) == {"GLIBC_2.38": [new]}
    assert find_too_new(versions, {}) == {}


def test_a_bundled_libstdcxx_brings_its_own_versions(tmp_path):
    write_elf(tmp_path / "app", ["libstdc++.so.6"], versions=["GLIBCXX_3.4.33", "CXXABI_1.3.15"])
    assert "CXXABI" in scan([tmp_path], arch="x86_64", libc="glibc").versions
    write_elf(tmp_path / "libstdc++.so.6")
    assert scan([tmp_path], arch="x86_64", libc="glibc").versions == {}


def test_native_files_that_import_dlopen_report_the_names_they_carry(tmp_path):
    strings = b"\0libcudnn.so.9\0/usr/lib/libasound.so.2\0libz.so.1\0libself.so\0"
    strings += b"xlibnot.so.1\0libtoo..long\0libcudart.so.12.4\0"
    write_elf(
        tmp_path / "gpu.so", ["libz.so.1", "libc.so.6"], soname="libself.so",
        symbols=["dlopen"], rodata=strings,
    )  # fmt: skip
    write_elf(tmp_path / "plain.so", ["libc.so.6"], rodata=b"\0libGL.so.1\0")  # no dlopen
    result = scan([tmp_path], arch="x86_64", libc="glibc")
    assert result.needs == {"libz.so.1": [tmp_path / "gpu.so"]}
    assert result.opened == {
        name: [tmp_path / "gpu.so"]
        for name in ("libasound.so.2", "libcudart.so.12.4", "libcudnn.so.9")
    }


def test_names_in_native_files_are_read_fast_and_without_traps(tmp_path):
    import time

    hostile = b"\0lib" + b"a." * 2_000_000 + b"so" + b"\0lib" * 1_000_000
    write_elf(tmp_path / "x.so", ["libc.so.6"], symbols=["dlopen"], rodata=hostile)
    start = time.perf_counter()
    result = scan([tmp_path], arch="x86_64", libc="glibc")
    assert time.perf_counter() - start < 2 and result.opened == {}


def test_a_library_the_wheel_bundles_under_another_name_is_not_opened_from_the_system(tmp_path):
    # auditwheel renames what it bundles, but the original name stays written in the files
    libs = tmp_path / "pkg.libs"
    write_elf(libs / "libselinux-0922c95c.so.1", ["libc.so.6"], soname="libselinux-0922c95c.so.1")
    write_elf(libs / "libdw-0-780627ce.176.so", ["libc.so.6"], soname="libdw-0-780627ce.176.so")
    strings = b"\0libselinux.so.1\0libdw.so.1\0libSDL2-2.0.so.0\0libasound.so.2\0"
    write_elf(
        libs / "libSDL2-2-1667c208.0.so.0.2800.4", ["libc.so.6"],
        soname="libSDL2-2-1667c208.0.so.0.2800.4", symbols=["dlopen"], rodata=strings,
    )  # fmt: skip
    result = scan([tmp_path], arch="x86_64", libc="glibc")
    assert list(result.opened) == ["libasound.so.2"]


def test_cxxabi_and_gcc_versions_are_compared_too(tmp_path):
    app = write_elf(
        tmp_path / "app", ["libstdc++.so.6", "libgcc_s.so.1"],
        versions=["GLIBCXX_3.4.30", "CXXABI_1.3.15", "GCC_14.0.0", "GCC_3.0"],
    )  # fmt: skip
    versions = scan([tmp_path], arch="x86_64", libc="glibc").versions
    assert versions["CXXABI"] == {app: "1.3.15"} and versions["GCC"] == {app: "14.0.0"}
    # Debian 12: GCC 12's libstdc++ and libgcc_s
    debian12 = {"GLIBCXX": "3.4.30", "CXXABI": "1.3.13", "GCC": "12.0.0"}
    assert find_too_new(versions, debian12) == {"CXXABI_1.3.15": [app], "GCC_14.0.0": [app]}


def test_a_bundled_libgcc_s_brings_its_own_versions(tmp_path):
    write_elf(tmp_path / "app", ["libgcc_s.so.1"], versions=["GCC_14.0.0"])
    write_elf(tmp_path / "libgcc_s.so.1")
    assert scan([tmp_path], arch="x86_64", libc="glibc").versions == {}
