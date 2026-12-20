"""Read the few ELF fields the dynamic loader uses. Files are parsed, never executed."""

from __future__ import annotations

import os
import struct
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path

_MAGIC = b"\x7fELF"
_PT_LOAD, _PT_DYNAMIC = 1, 2
_DT_NULL, _DT_NEEDED, _DT_STRTAB, _DT_STRSZ = 0, 1, 5, 10
_DT_SONAME, _DT_RPATH, _DT_RUNPATH = 14, 15, 29
_DT_VERNEED, _DT_VERNEEDNUM = 0x6FFFFFFE, 0x6FFFFFFF
_VER_FLG_WEAK = 2

_MAX_STRING = 4096  # PATH_MAX: the loader could not open anything longer
_MAX_STRING_TABLE = 64 << 20  # C++ libraries such as libtorch have tens of MB of symbol names
_MAX_TAGS = 4096  # the largest real libraries have a few hundred

# (e_machine, bits, little endian) -> name printed by `uname -m`
_ARCHES = {
    (62, 64, True): "x86_64",
    (62, 32, True): "x32",
    (3, 32, True): "i686",
    (183, 64, True): "aarch64",
    (40, 32, True): "armv7l",
    (243, 64, True): "riscv64",
    (21, 64, True): "ppc64le",
    (22, 64, False): "s390x",
    (258, 64, True): "loongarch64",
}


class ElfError(ValueError):
    """The file starts like an ELF file but is malformed."""


# read(offset, size) returns fewer bytes than asked past the end of the file.
Read = Callable[[int, int], bytes]


@dataclass(frozen=True)
class Elf:
    arch: str
    needed: tuple[str, ...] = ()
    soname: str | None = None
    search_path: tuple[str, ...] = ()
    versions: frozenset[str] = frozenset()
    """Symbol versions the loader insists on, such as GLIBC_2.38."""
    opens: bool = False
    """It imports dlopen, so it may load libraries that it does not declare."""


def read_elf(path: Path) -> Elf | None:
    """Parse `path`, or return None when it is not an ELF file."""
    # Plain reads, because a mapped file that shrinks would kill the process with SIGBUS.
    descriptor = os.open(path, os.O_RDONLY | os.O_CLOEXEC)
    try:
        if os.pread(descriptor, 4, 0) != _MAGIC:
            return None
        return _checked(lambda offset, size: os.pread(descriptor, size, offset))
    finally:
        os.close(descriptor)


def parse_elf(data: bytes) -> Elf:
    return _checked(lambda offset, size: data[offset : offset + size])


def _checked(read: Read) -> Elf:
    try:
        return _parse(read)
    except (struct.error, IndexError, OverflowError) as error:
        raise ElfError(f"truncated or corrupt ELF file: {error}") from error


def _parse(read: Read) -> Elf:
    header = read(0, 64)
    if header[:4] != _MAGIC or header[4] not in (1, 2) or header[5] not in (1, 2):
        raise ElfError("invalid ELF header")
    is64, little = header[4] == 2, header[5] == 1
    order = "<" if little else ">"
    machine = struct.unpack_from(order + "H", header, 18)[0]
    arch = _ARCHES.get((machine, 64 if is64 else 32, little), f"em{machine}")

    ph_offset = struct.unpack_from(order + ("Q" if is64 else "I"), header, 32 if is64 else 28)[0]
    ph_size, ph_count = struct.unpack_from(order + "HH", header, 54 if is64 else 42)
    segment = order + ("IIQQQQQQ" if is64 else "IIIIIIII")
    if ph_count and ph_size != struct.calcsize(segment):
        raise ElfError("unexpected program header size")
    loads: list[tuple[int, int, int]] = []
    dynamic: tuple[int, int] | None = None
    for fields in _table(read, segment, ph_offset, ph_count):
        if is64:
            kind, _, offset, vaddr, _, size, *_ = fields
        else:
            kind, offset, vaddr, _, size, *_ = fields
        if kind == _PT_LOAD:
            loads.append((vaddr, offset, size))
        elif kind == _PT_DYNAMIC:
            dynamic = (offset, size)
    if dynamic is None:
        return Elf(arch)

    tags = _dynamic_tags(read, dynamic, order + ("qQ" if is64 else "iI"))
    if not any(tag in (_DT_NEEDED, _DT_SONAME, _DT_RPATH, _DT_RUNPATH) for tag, _ in tags):
        return Elf(arch)
    values = dict(tags)
    table, table_size = _file_offset(values.get(_DT_STRTAB), loads), values.get(_DT_STRSZ, 0)

    def text(offset: int) -> str:
        if offset >= table_size:
            raise ElfError("string outside the dynamic string table")
        size = min(table_size - offset, _MAX_STRING + 1)
        raw, end, _ = read(table + offset, size).partition(b"\0")
        if not end:
            raise ElfError("string too long or not terminated")
        # surrogateescape matches how Python represents undecodable file names.
        return raw.decode("utf-8", "surrogateescape")

    def first(wanted: int) -> str | None:
        return next((text(value) for tag, value in tags if tag == wanted), None)

    # The names of imported functions are in the same string table, each between two NULs.
    names = b"\0" + read(table, min(table_size, _MAX_STRING_TABLE))
    opens = any(b"\0" + name + b"\0" in names for name in (b"dlopen", b"dlmopen"))
    search = first(_DT_RUNPATH)
    if search is None:
        search = first(_DT_RPATH) or ""
    return Elf(
        arch=arch,
        needed=tuple(text(value) for tag, value in tags if tag == _DT_NEEDED),
        soname=first(_DT_SONAME),
        opens=opens,
        search_path=tuple(part for part in search.split(":") if part),
        versions=frozenset(
            text(name)
            for name in _version_names(
                read,
                _file_offset(values[_DT_VERNEED], loads),
                min(values.get(_DT_VERNEEDNUM, 0), _MAX_TAGS),
                order,
            )
        )
        if _DT_VERNEED in values
        else frozenset(),
    )


def _table(read: Read, layout: str, offset: int, count: int) -> Iterator[tuple[int, ...]]:
    size = count * struct.calcsize(layout)
    raw = read(offset, size)
    if len(raw) != size:
        raise ElfError("table outside the file")
    return struct.iter_unpack(layout, raw)


def _dynamic_tags(read: Read, segment: tuple[int, int], layout: str) -> list[tuple[int, int]]:
    offset, size = segment
    count = size // struct.calcsize(layout)
    tags: list[tuple[int, int]] = []
    for tag, value in _table(read, layout, offset, min(count, _MAX_TAGS)):
        if tag == _DT_NULL:
            return tags
        tags.append((tag, value))
    if count > _MAX_TAGS:
        raise ElfError("dynamic table too large")
    return tags


def _file_offset(address: int | None, loads: list[tuple[int, int, int]]) -> int:
    if address is None:
        raise ElfError("dynamic section has no string table")
    for vaddr, offset, length in loads:
        if vaddr <= address < vaddr + length:
            return offset + address - vaddr
    raise ElfError("dynamic section points outside the file")


def _version_names(read: Read, at: int, count: int, order: str) -> Iterator[int]:
    """String table offsets of the required symbol versions."""
    budget = _MAX_TAGS  # entries form linked lists, which a crafted file can make endless
    for _ in range(count):
        _, entries, _, first, following = struct.unpack(order + "HHIII", read(at, 16))
        entry = at + first
        for _ in range(entries):
            budget -= 1
            if not budget:
                raise ElfError("too many symbol versions")
            _, flags, _, name, skip = struct.unpack(order + "IHHII", read(entry, 16))
            if not flags & _VER_FLG_WEAK:
                yield name
            entry += skip
        at += following
