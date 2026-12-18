"""Draw assets/demo.gif: a short terminal demo whose output comes from running pkgpls itself.

PYTHONPATH=src python tools/trailer.py      # needs Pillow
"""

from __future__ import annotations

import contextlib
import io
import textwrap
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont  # type: ignore[import-not-found]

from brand import INK, MUTED, ORANGE, PAPER, cells
from pkgpls import cli, hook
from pkgpls.banner import NAME, TAGLINE
from pkgpls.verify import Check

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
        draw.text((160, 480), "Your AI agent stops guessing Linux packages.", fill=PAPER, font=FONT)
        draw.text((160, 520), f"{NAME}: {TAGLINE}.", fill=MUTED, font=FONT)
        self.frames.append(image)
        self.durations.append(ms)


# Verdicts as `pkgpls verify` gave them in clean images of Ubuntu 24.04 and of a Debian 13 whose
# repository had its signature checks turned off (trusted=yes).
OFFICIAL = Check(
    "libfuse2t64",
    "official",
    "2.9.9-8.1build1",
    "http://archive.ubuntu.com/ubuntu noble/universe",
    "Ubuntu archive, signatures checked by apt",
)
UNSIGNED = Check(
    "libfuse2t64",
    "unsigned",
    "2.9.9-9",
    "http://ftp.debian.org/debian trixie/main",
    "apt does not check this repository's signatures",
)
FAILURE = "OSError: libfuse.so.2: cannot open shared object file: No such file or directory"


def told(release: str, check: Check) -> list[str]:
    """What the hook hands the agent after the failure, wrapped for the screen."""
    hook.host_distro_id = lambda: release
    hook.is_root = lambda: False
    hook.verify = lambda packages: [check]
    payload = {"tool_name": "Bash", "hook_event_name": "PostToolUseFailure", "error": FAILURE}
    answer = hook._answer(payload)
    if answer is None:
        raise SystemExit("the hook said nothing")
    text = answer["hookSpecificOutput"]["additionalContext"]
    return [
        wrapped
        for line in text.split("\n")
        for wrapped in textwrap.wrap(line, 84, subsequent_indent="  ") or [""]
    ]


def main() -> None:
    film = Film()
    film.logo(2600)

    caption = "1. Your AI agent runs your app. It fails."
    lines: list[Line] = film.type([], "python3 app.py", caption)
    lines = film.show(lines, [FAILURE], "#E06C5A", caption, 1800)
    caption = "2. pkgpls reads the error itself. Nobody pastes anything."
    lines = film.show(lines, ["", "pkgpls hook -> agent:"], ORANGE, caption, 700)
    film.show(lines, told("ubuntu:24.04", OFFICIAL), MUTED, caption, 6500)

    caption = "3. Official, signed source: the agent installs and runs it again."
    lines = film.type(
        [], "sudo apt-get install -y --no-remove --no-install-recommends libfuse2t64", caption
    )
    lines = film.show(
        lines, ["Setting up libfuse2t64:amd64 (2.9.9-8.1build1) ..."], MUTED, caption, 900
    )
    lines = film.type(lines, "python3 app.py", caption)
    film.show(lines, ["app works"], PAPER, caption, 3200)

    caption = "4. Signatures off or a third-party repo? It asks you first."
    lines = film.show([], ["pkgpls hook -> agent:"], ORANGE, caption, 500)
    film.show(lines, told("debian:13", UNSIGNED), MUTED, caption, 5000)

    caption = "5. Or ask it yourself: every distro at once, offline."
    lines = film.type([], "pkgpls find libGL.so.1", caption)
    film.show(lines, run("find", "libGL.so.1")[:14], PAPER, caption, 4200)

    caption = "github.com/lucas-gonzales-dev/pkgpls"
    lines = film.type([], "pipx install pkgpls", caption)
    lines = film.type(lines, "claude plugin marketplace add lucas-gonzales-dev/pkgpls", caption)
    lines = film.type(lines, "claude plugin install pkgpls@pkgpls", caption)
    film.show(
        lines,
        [
            "",
            "Other agents: pkgpls mcp, in the official MCP Registry.",
            "Try it on your worst error. Tell me what it got wrong.",
        ],
        ORANGE,
        caption,
        4500,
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
