import contextlib
import struct

import pytest
from elfbuilder import AARCH64, I386, S390X, X86_64, make_elf, write_elf
from hypothesis import given, settings
from hypothesis import strategies as st

from pkgpls.elf import ElfError, parse_elf, read_elf


@pytest.mark.parametrize(
    ("machine", "bits", "endian", "arch"),
    [
        (X86_64, 64, "<", "x86_64"),
        (AARCH64, 64, "<", "aarch64"),
        (I386, 32, "<", "i686"),
        (S390X, 64, ">", "s390x"),
    ],
)
def test_reads_every_dynamic_field(machine, bits, endian, arch):
    data = make_elf(
        ["libGL.so.1", "libc.so.6"],
        soname="libfoo.so.2",
        rpath="/opt/a",
        runpath="$ORIGIN/../lib:/opt/b",
        machine=machine,
        bits=bits,
        endian=endian,
    )
    elf = parse_elf(data)
    assert elf.arch == arch
    assert elf.needed == ("libGL.so.1", "libc.so.6")
    assert elf.soname == "libfoo.so.2"
    # The loader ignores DT_RPATH when DT_RUNPATH is present.
    assert elf.search_path == ("$ORIGIN/../lib", "/opt/b")


def test_rpath_is_used_without_runpath():
    assert parse_elf(make_elf(rpath="$ORIGIN")).search_path == ("$ORIGIN",)


def test_x32_abi_is_not_mistaken_for_x86_64():
    assert parse_elf(make_elf(machine=X86_64, bits=32)).arch == "x32"


def test_unknown_machine_is_still_readable():
    assert parse_elf(make_elf(["liba.so.1"], machine=999)).arch == "em999"


def test_static_binary_needs_nothing():
    elf = parse_elf(make_elf(dynamic=False))
    assert elf.needed == () and elf.soname is None


def test_non_elf_returns_none(tmp_path):
    for content in (b"", b"#!/bin/sh\n", b"\x7fEL"):
        path = tmp_path / "file"
        path.write_bytes(content)
        assert read_elf(path) is None


def test_reads_from_disk(tmp_path):
    elf = read_elf(write_elf(tmp_path / "a.so", ["libz.so.1"]))
    assert elf is not None and elf.needed == ("libz.so.1",)


def test_every_truncation_is_an_elf_error_or_a_valid_parse():
    data = make_elf(["libGL.so.1"], soname="x")
    for size in range(4, len(data)):
        with contextlib.suppress(ElfError):
            parse_elf(data[:size])


@settings(max_examples=400, deadline=None)
@given(st.lists(st.tuples(st.integers(4, 260), st.integers(0, 255)), max_size=12))
def test_corrupt_input_never_escapes_as_another_exception(patches):
    data = bytearray(make_elf(["libGL.so.1"], soname="x", runpath="$ORIGIN"))
    for offset, value in patches:
        if offset < len(data):
            data[offset] = value
    with contextlib.suppress(ElfError):
        parse_elf(bytes(data))


def test_absurdly_long_names_are_rejected():
    # Many entries can point at one huge string, so copying it each time would exhaust memory.
    with pytest.raises(ElfError, match="too long"):
        parse_elf(make_elf(["x" * 5000]))


@pytest.mark.parametrize(("bits", "endian"), [(64, "<"), (32, "<"), (64, ">")])
def test_reads_required_symbol_versions_but_not_weak_ones(bits, endian):
    data = make_elf(
        ["libc.so.6"], bits=bits, endian=endian,
        versions=["GLIBC_2.2.5", "GLIBC_2.38"], weak_versions=["GLIBC_2.42"],
    )  # fmt: skip
    assert parse_elf(data).versions == {"GLIBC_2.2.5", "GLIBC_2.38"}


def test_endless_version_lists_are_refused():
    data = bytearray(make_elf(["libc.so.6"], versions=["GLIBC_2.38"]))
    at = data.index(struct.pack("<HHIII", 1, 1, 0, 16, 0))
    struct.pack_into("<HHIII", data, at, 1, 65535, 0, 16, 0)
    struct.pack_into("<I", data, at + 16 + 12, 0)  # the entry links to itself
    with pytest.raises(ElfError, match="too many"):
        parse_elf(bytes(data))


def test_knows_whether_a_file_imports_dlopen():
    assert parse_elf(make_elf(["libc.so.6"], symbols=["dlopen"])).opens
    assert parse_elf(make_elf(["libc.so.6"], symbols=["dlmopen"])).opens
    assert not parse_elf(make_elf(["libc.so.6"], symbols=["dlopen_ex", "my_dlopen"])).opens
    assert not parse_elf(make_elf(["libc.so.6"])).opens
