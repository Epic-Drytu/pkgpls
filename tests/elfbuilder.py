"""Build minimal dynamic ELF files, so tests need no compiler and cover every ABI."""

from __future__ import annotations

import struct
from pathlib import Path

X86_64, AARCH64, I386, S390X = 62, 183, 3, 22


def make_elf(
    needed: list[str] | None = None,
    *,
    soname: str | None = None,
    rpath: str | None = None,
    runpath: str | None = None,
    machine: int = X86_64,
    bits: int = 64,
    endian: str = "<",
    dynamic: bool = True,
    vaddr: int = 0x1000,
    versions: list[str] | None = None,
    weak_versions: list[str] | None = None,
    symbols: list[str] | None = None,
    rodata: bytes = b"",
) -> bytes:
    strtab = bytearray(b"\0")

    def add(text: str) -> int:
        offset = len(strtab)
        strtab.extend(text.encode() + b"\0")
        return offset

    tags = [(1, add(name)) for name in needed or []]
    for symbol in symbols or []:  # names of imported functions, such as dlopen
        add(symbol)
    tags += [(t, add(v)) for t, v in ((14, soname), (15, rpath), (29, runpath)) if v is not None]

    ehsize, phsize, word = (64, 56, "Q") if bits == 64 else (52, 32, "I")
    str_off = ehsize + 2 * phsize
    wanted = [(add(v), 0) for v in versions or []] + [(add(v), 2) for v in weak_versions or []]
    ver_off = str_off + len(strtab)
    verneed = struct.pack(endian + "HHIII", 1, len(wanted), 0, 16, 0) if wanted else b""
    for index, (name, flags) in enumerate(wanted):
        verneed += struct.pack(endian + "IHHII", 0, flags, index + 2, name, 16)
    if wanted:
        tags += [(0x6FFFFFFE, vaddr + ver_off), (0x6FFFFFFF, 1)]
    dyn_off = ver_off + len(verneed)
    tags += [(5, vaddr + str_off), (10, len(strtab)), (0, 0)]
    dyn = b"".join(struct.pack(endian + word * 2, *tag) for tag in tags)
    total = dyn_off + len(dyn)

    def phdr(kind: int, off: int, size: int) -> bytes:
        if bits == 64:
            fields = (kind, 4, off, vaddr + off, vaddr + off, size, size, 8)
            return struct.pack(endian + "IIQQQQQQ", *fields)
        fields = (kind, off, vaddr + off, vaddr + off, size, size, 4, 4)
        return struct.pack(endian + "IIIIIIII", *fields)

    ident = bytes([0x7F, 0x45, 0x4C, 0x46, bits // 32, 1 if endian == "<" else 2, 1]) + bytes(9)
    header = ident + struct.pack(
        endian + f"HHI{word * 3}IHHHHHH",
        3, machine, 1, 0, ehsize, 0, 0, ehsize, phsize, 2 if dynamic else 1, 0, 0, 0,
    )  # fmt: skip
    second = phdr(2, dyn_off, len(dyn)) if dynamic else bytes(phsize)
    return header + phdr(1, 0, total) + second + bytes(strtab) + verneed + dyn + rodata


def write_elf(path: Path, needed: list[str] | None = None, **options: object) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(make_elf(needed, **options))  # type: ignore[arg-type]
    return path
