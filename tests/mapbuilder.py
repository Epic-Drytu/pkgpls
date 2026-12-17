"""Write package maps in the format of src/sysneeds/data."""

import gzip
from pathlib import Path


def write_map(path: Path, names: dict[str, str], header: str = "") -> Path:
    lines = [f"{name}\t{package}\n" for name, package in names.items()]
    path.write_bytes(gzip.compress(f"{header}\n{''.join(lines)}".encode()))
    return path
