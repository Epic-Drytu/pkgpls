"""The block letters of the logo, for the terminal and for tools/brand.py."""

from __future__ import annotations

import os
from typing import IO

NAME = "pkgpls"
TAGLINE = "therapy for your shared trauma"
# Five rows per letter. The orange block is the missing piece snapping into place.
GLYPHS = {
    "p": ("111", "101", "111", "100", "100"),
    "k": ("101", "101", "110", "101", "101"),
    "g": ("111", "100", "101", "101", "111"),
    "l": ("100", "100", "100", "100", "111"),
    "s": ("111", "100", "111", "001", "111"),
}
KEY = (0, 1, 2)
"""Letter, row and column of the orange block."""

_ORANGE, _RESET = "\033[38;2;255;91;31m", "\033[0m"


def blocks(word: str = NAME) -> list[list[str]]:
    """Rows of cells: "#" for a block, "*" for the orange one, " " for none."""
    rows: list[list[str]] = [[] for _ in range(5)]
    for position, letter in enumerate(word):
        for number, row in enumerate(GLYPHS[letter]):
            if position:
                rows[number].append(" ")
            for column, cell in enumerate(row):
                key = (position, number, column) == KEY
                rows[number].append("*" if key else "#" if cell == "1" else " ")
    return rows


def render(color: bool) -> str:
    """Two characters per block, so that blocks look square in a terminal."""
    lines = []
    for row in blocks():
        line = ""
        for cell in row:
            if cell == "*":
                line += f"{_ORANGE}██{_RESET}" if color else "▓▓"
            else:
                line += "██" if cell == "#" else "  "
        lines.append(line.rstrip())
    return "\n".join(lines)


def show(stream: IO[str]) -> None:
    """Only for people: the logo is left out when the output goes to a pipe or a file."""
    if stream.isatty():
        color = "NO_COLOR" not in os.environ and os.environ.get("TERM") != "dumb"
        print(f"\n{render(color)}\n\n{NAME}: {TAGLINE}.\n", file=stream)
