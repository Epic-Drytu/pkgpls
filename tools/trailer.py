"""Draw assets/demo.gif: a short terminal demo whose output comes from running pkgpls itself.

PYTHONPATH=src python tools/trailer.py      # needs Pillow
"""

from __future__ import annotations

import contextlib
import io
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont  # type: ignore[import-not-found]

from brand import INK, MUTED, ORANGE, PAPER, cells
from pkgpls import cli
from pkgpls.banner import NAME, TAGLINE
from pkgpls.mcp import TOOLS

W, H, SIZE, LEADING, LEFT, TOP = 1200, 675, 22, 31, 48, 56
FONT = ImageFont.truetype("DejaVuSansMono.ttf", SIZE)
BOLD = ImageFont.truetype("DejaVuSansMono-Bold.ttf", SIZE)
OUT = Path(__file__).parent.parent / "assets" / "demo.gif"


def run(*argv: str) -> list[str]:
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        cli.main(list(argv))
    return out.getvalue().rstrip("\n").split("\n")


Line = tuple[str, str]  # (color, text)


class Film:
    def __init__(self) -> None:
        self.frames: list[Image.Image] = []
        self.durations: list[int] = []

    def frame(self, lines: list[Line], caption: str = "", ms: int = 60) -> None:
        image = Image.new("RGB", (W, H), INK)
        draw = ImageDraw.Draw(image)
        for number, (color, text) in enumerate(lines[-17:]):
            y = TOP + number * LEADING
            if text.startswith("$ "):
                draw.text((LEFT, y), "$", fill=ORANGE, font=BOLD)
                draw.text((LEFT + 2 * FONT.getlength(" "), y), text[2:], fill=PAPER, font=BOLD)
            else:
                draw.text((LEFT, y), text, fill=color, font=FONT)
        if caption:
            draw.rectangle((0, H - 74, W, H), fill="#22252C")
            draw.text((LEFT, H - 52), caption, fill=ORANGE, font=BOLD)
        self.frames.append(image)
        self.durations.append(ms)

    def type(self, lines: list[Line], command: str, caption: str = "") -> list[Line]:
        for end in range(0, len(command) + 1, 2):
            self.frame([*lines, (PAPER, "$ " + command[:end])], caption, 45)
        lines = [*lines, (PAPER, "$ " + command)]
        self.frame(lines, caption, 400)
        return lines

    def show(
        self, lines: list[Line], output: list[str], color: str, caption: str, ms: int
    ) -> list[Line]:
        lines = [*lines, *((color, text) for text in output)]
        self.frame(lines, caption, ms)
        return lines

    def logo(self, ms: int) -> None:
        image = Image.new("RGB", (W, H), INK)
        draw = ImageDraw.Draw(image)
        for x, y, s, orange in cells(NAME, 160, 190, 38):
            draw.rectangle((x, y, x + s, y + s), fill=ORANGE if orange else PAPER)
        draw.text(
            (160, 430),
            "Package, please.",
            fill=PAPER,
            font=ImageFont.truetype("DejaVuSansMono.ttf", 34),
        )
        draw.text((160, 480), f"{NAME}: {TAGLINE}.", fill=MUTED, font=FONT)
        self.frames.append(image)
        self.durations.append(ms)


def main() -> None:
    film = Film()
    film.logo(2200)

    error = "error while loading shared libraries: libfuse.so.2: cannot open shared object file"
    lines: list[Line] = film.type([], "./MyApp.AppImage", "1. Your app does not start.")
    lines = film.show(
        lines,
        [
            "./MyApp.AppImage: error while loading shared libraries:",
            "  libfuse.so.2: cannot open shared object file",
        ],
        "#E06C5A",
        "1. Your app does not start.",
        1800,
    )
    lines = film.type(
        lines, f'pkgpls find "{error[:40]}..." --distro ubuntu:24.04', "2. Paste the error."
    )
    answer = run("find", error, "--distro", "ubuntu:24.04")
    lines = film.show(
        lines, answer, PAPER, "Not libfuse2: on Ubuntu 24.04 it is libfuse2t64.", 4200
    )

    lines = film.type([], "pkgpls find libGL.so.1", "3. Every distro at once, offline.")
    film.show(
        lines, run("find", "libGL.so.1")[:14], PAPER, "3. Every distro at once, offline.", 4200
    )

    lines = film.type(
        [], "claude mcp add pkgpls -- pkgpls mcp", "4. Your AI agent asks instead of guessing."
    )
    offered = [f"  {tool['name']:<14}{tool['description'][:62]}..." for tool in TOOLS]
    film.show(
        lines,
        ["", "Your agent now has these read-only tools:", *offered],
        MUTED,
        "4. Your AI agent asks instead of guessing.",
        4200,
    )

    lines = film.type([], "pipx install pkgpls", "github.com/lucas-gonzales-dev/pkgpls")
    film.show(
        lines,
        ["", "Try it on your worst error. Tell me what it got wrong."],
        ORANGE,
        "github.com/lucas-gonzales-dev/pkgpls",
        4000,
    )

    sample = Image.new("RGB", (W, H * 3))
    for row, index in enumerate((0, 20, -1)):
        sample.paste(film.frames[index], (0, H * row))
    palette = sample.quantize(colors=48)
    frames = [frame.quantize(palette=palette, dither=Image.Dither.NONE) for frame in film.frames]
    frames[0].save(
        OUT, save_all=True, append_images=frames[1:], duration=film.durations, loop=0, optimize=True
    )


if __name__ == "__main__":
    main()
