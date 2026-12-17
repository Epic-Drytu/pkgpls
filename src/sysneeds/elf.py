"""Read the few ELF fields the dynamic loader uses. Files are parsed, never executed."""

from __future__ import annotations

import mmap
import struct
from dataclasses import dataclass
from pathlib import Path

_MAGIC = b"\x7fELF"
_PT_LOAD, _PT_DYNAMIC = 1, 2
_DT_NULL, _DT_NEEDED, _DT_STRTAB, _DT_STRSZ = 0, 1, 5, 10
_DT_SONAME, _DT_RPATH, _DT_RUNPATH = 14, 15, 29

_MAX_STRING = 4096  # PATH_MAX: the loader could not open anything longer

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


@dataclass(frozen=True)
class Elf:
    arch: str
    needed: tuple[str, ...] = ()
    soname: str | None = None
    search_path: tuple[str, ...] = ()


def read_elf(path: Path) -> Elf | None:
    """Parse `path`, or return None when it is not an ELF file."""
    with path.open("rb") as file:
        if file.read(4) != _MAGIC:
            return None
        with mmap.mmap(file.fileno(), 0, access=mmap.ACCESS_READ) as data:
            return parse_elf(data)


def parse_elf(data: bytes | mmap.mmap) -> Elf:
    try:
        return _parse(data)
    except (struct.error, IndexError, OverflowError) as error:
        raise ElfError(f"truncated or corrupt ELF file: {error}") from error


def _parse(data: bytes | mmap.mmap) -> Elf:
    if data[:4] != _MAGIC or data[4] not in (1, 2) or data[5] not in (1, 2):
        raise ElfError("invalid ELF header")
    is64, little = data[4] == 2, data[5] == 1
    order = "<" if little else ">"
    machine = struct.unpack_from(order + "H", data, 18)[0]
    arch = _ARCHES.get((machine, 64 if is64 else 32, little), f"em{machine}")

    ph_offset = struct.unpack_from(order + ("Q" if is64 else "I"), data, 32 if is64 else 28)[0]
    ph_size, ph_count = struct.unpack_from(order + "HH", data, 54 if is64 else 42)
    loads: list[tuple[int, int, int]] = []
    dynamic: tuple[int, int] | None = None
    for index in range(ph_count):
        at = ph_offset + index * ph_size
        if is64:
            kind, _, offset, vaddr, _, size = struct.unpack_from(order + "IIQQQQ", data, at)
        else:
            kind, offset, vaddr, _, size = struct.unpack_from(order + "IIIII", data, at)
        if kind == _PT_LOAD:
            loads.append((vaddr, offset, size))
        elif kind == _PT_DYNAMIC:
            dynamic = (offset, size)
    if dynamic is None:
        return Elf(arch)

    tags = _dynamic_tags(data, dynamic, order + ("qQ" if is64 else "iI"))
    if not any(tag in (_DT_NEEDED, _DT_SONAME, _DT_RPATH, _DT_RUNPATH) for tag, _ in tags):
        return Elf(arch)
    table = _string_table(data, dict(tags), loads)

    def text(offset: int) -> str:
        end = table.find(b"\0", offset)
        if offset >= len(table) or end < 0:
            raise ElfError("string outside the dynamic string table")
        if end - offset > _MAX_STRING:
            raise ElfError("string too long")
        # surrogateescape matches how Python represents undecodable file names.
        return table[offset:end].decode("utf-8", "surrogateescape")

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


def _dynamic_tags(
    data: bytes | mmap.mmap, segment: tuple[int, int], layout: str
) -> list[tuple[int, int]]:
    offset, size = segment
    entry = struct.calcsize(layout)
    tags = []
    for at in range(offset, offset + size - entry + 1, entry):
        tag, value = struct.unpack_from(layout, data, at)
        if tag == _DT_NULL:
            break
        tags.append((tag, value))
    return tags


def _string_table(
    data: bytes | mmap.mmap, tags: dict[int, int], loads: list[tuple[int, int, int]]
) -> bytes:
    address, size = tags.get(_DT_STRTAB), tags.get(_DT_STRSZ)
    if address is None or size is None:
        raise ElfError("dynamic section has no string table")
    for vaddr, offset, length in loads:
        if vaddr <= address < vaddr + length:
            start = offset + address - vaddr
            return data[start : start + size]
    raise ElfError("string table is not mapped by any segment")
