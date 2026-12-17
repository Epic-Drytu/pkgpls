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

_MAX_STRING = 4096  # PATH_MAX: the loader could not open anything longer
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
    table, table_size = _string_table(dict(tags), loads)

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

    search = first(_DT_RUNPATH)
    if search is None:
        search = first(_DT_RPATH) or ""
    return Elf(
        arch=arch,
        needed=tuple(text(value) for tag, value in tags if tag == _DT_NEEDED),
        soname=first(_DT_SONAME),
        search_path=tuple(part for part in search.split(":") if part),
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


def _string_table(tags: dict[int, int], loads: list[tuple[int, int, int]]) -> tuple[int, int]:
    """Where the string table is in the file, and its size."""
    address, size = tags.get(_DT_STRTAB), tags.get(_DT_STRSZ)
    if address is None or size is None:
        raise ElfError("dynamic section has no string table")
    for vaddr, offset, length in loads:
        if vaddr <= address < vaddr + length:
            return offset + address - vaddr, size
    raise ElfError("string table is not mapped by any segment")
