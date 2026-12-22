"""What a wider run of tests/e2e/cargo-source.sh, sorted by tools/triage.py, found missing."""

from __future__ import annotations

from pkgpls.distro import find_distro
from pkgpls.survey import names_in, one_of_each, provider


def test_ffmpeg_bindings_get_every_library_at_once() -> None:
    # ffmpeg-sys-next asks pkg-config for libavutil, then libavformat... one round each
    log = "  error: FFmpeg not found.\n    3. pkg-config (libavutil not found: "
    names = names_in(log)
    assert {"libavutil.pc", "libavformat.pc", "libavdevice.pc", "libswscale.pc"} <= set(names)
    fedora = find_distro("fedora:45")
    packages = {provider(name, fedora) for name in one_of_each(names, fedora)}
    assert {"libavutil-free-devel", "libavdevice-free-devel"} <= packages
    alpine = find_distro("alpine:3.25")
    assert {provider(name, alpine) for name in names} == {"ffmpeg-dev"}


def test_hdf5_sys_without_hdf5() -> None:
    log = "panicked at build.rs:548:13:\n  Unable to locate HDF5 root directory and/or headers."
    assert names_in(log) == ["hdf5.h"]
    assert provider("hdf5.h", find_distro("fedora:45")) == "hdf5-devel"


def test_bindgen_without_clangs_own_headers_is_clang() -> None:
    # tesseract-sys on Fedora, with clang-libs installed: libclang finds its resource directory
    # through the clang program, so stddef.h is missing until clang is there
    log = (
        'Unable to generate bindings: ClangDiagnostic("/usr/include/stdio.h:38:10: fatal error:'
        " 'stddef.h' file not found\\n\")"
    )
    assert names_in(log) == ["bin:clang"]
    assert provider("bin:clang", find_distro("fedora:45")) == "clang"
    # A C compiler's own message stays what it was
    assert names_in("x.c:1:10: fatal error: stddef.h: No such file or directory") != ["bin:clang"]


def test_bindgen_without_clangs_limits_h_is_clang_not_glibc() -> None:
    # ffmpeg-sys-next on Fedora: glibc's limits.h goes on to the compiler's own
    log = (
        'Unable to generate bindings: ClangDiagnostic("/usr/include/limits.h:124:16: fatal error:'
        " 'limits.h' file not found\\n\")"
    )
    assert names_in(log) == ["bin:clang"]
