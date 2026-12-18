"""Draw the logo, the icon and the social card from the letters in src/pkgpls/banner.py.

python tools/brand.py            # SVG files in assets/
python tools/brand.py --png      # and assets/social.png, which needs Pillow
"""

from __future__ import annotations

import argparse
from pathlib import Path

from pkgpls.banner import NAME, TAGLINE, blocks

INK, PAPER, ORANGE, MUTED, RULE = "#16181D", "#F4F1EA", "#FF5B1F", "#8F8B80", "#33363D"
ASSETS = Path(__file__).parent.parent / "assets"
GAP = 0.12  # space between blocks, as a share of a block
MONO = "DejaVu Sans Mono"


def cells(word: str, x: float, y: float, unit: float) -> list[tuple[float, float, float, bool]]:
    """Squares as (x, y, size, orange). The orange one sits half a block out, snapping in."""
    size = unit * (1 - GAP)
    squares = []
    for row, line in enumerate(blocks(word)):
        for column, cell in enumerate(line):
            if cell != " ":
                shift = unit / 2 if cell == "*" else 0
                squares.append((x + column * unit + shift, y + row * unit, size, cell == "*"))
    return squares


def width(word: str, unit: float) -> float:
    return len(blocks(word)[0]) * unit - unit * GAP


def svg(
    size: tuple[float, float],
    squares: list[tuple[float, float, float, bool]],
    color: str,
    background: str | None = None,
    extra: str = "",
) -> str:
    w, h = (round(value) for value in size)
    body = f'<rect width="{w}" height="{h}" fill="{background}"/>' if background else ""
    body += "".join(
        f'<rect x="{x:.1f}" y="{y:.1f}" width="{s:.1f}" height="{s:.1f}" '
        f'fill="{ORANGE if orange else color}"/>'
        for x, y, s, orange in squares
    )
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}" '
        f'role="img" aria-label="{NAME}"><title>{NAME}</title>{body}{extra}</svg>\n'
    )


# The social card: (x, y, font size, color, text)
CARD_TEXT = [
    (80, 300, 34, PAPER, "Package, please."),
    (80, 346, 34, MUTED, f"{NAME}: {TAGLINE}."),
    (80, 474, 24, ORANGE, "$"),
    (108, 474, 24, PAPER, f"{NAME} find libGL.so.1"),
    (108, 516, 24, MUTED, "debian"),
    (268, 516, 24, PAPER, "libgl1"),
    (108, 550, 24, MUTED, "fedora"),
    (268, 550, 24, PAPER, "libglvnd-glx"),
    (108, 584, 24, MUTED, "alpine"),
    (268, 584, 24, PAPER, "mesa-gl"),
]
CARD_LOGO = (80, 92, 25)


def card_svg() -> str:
    text = "".join(
        f'<text x="{x}" y="{y}" font-size="{s}" fill="{c}" font-family="ui-monospace,'
        f'{MONO},monospace" xml:space="preserve">{t}</text>'
        for x, y, s, c, t in CARD_TEXT
    )
    text += f'<rect x="80" y="418" width="1120" height="2" fill="{RULE}"/>'
    return svg((1280, 640), cells(NAME, *CARD_LOGO), PAPER, INK, text)


def card_png(path: Path) -> None:
    from PIL import Image, ImageDraw, ImageFont  # type: ignore[import-not-found]  # only here

    image = Image.new("RGB", (1280, 640), INK)
    draw = ImageDraw.Draw(image)
    for x, y, s, orange in cells(NAME, *CARD_LOGO):
        draw.rectangle((x, y, x + s, y + s), fill=ORANGE if orange else PAPER)
    for x, y, s, c, t in CARD_TEXT:
        font = ImageFont.truetype("DejaVuSansMono.ttf", s)
        draw.text((x, y), t, fill=c, font=font, anchor="ls")
    draw.rectangle((80, 418, 1200, 419), fill=RULE)
    image.save(path, optimize=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--png", action="store_true", help="also draw assets/social.png")
    png = parser.parse_args().png
    unit = 14
    for name, color in (("light", INK), ("dark", PAPER)):
        logo = svg((width(NAME, unit) + unit, 5 * unit), cells(NAME, 0, 0, unit), color)
        (ASSETS / f"logo-{name}.svg").write_text(logo)
    big = 76
    letter = cells(NAME[0], 0, 0, big)
    left = (512 - width(NAME[0], big) - big / 2) / 2
    top = (512 - 5 * big) / 2
    icon = [(x + left, y + top, s, orange) for x, y, s, orange in letter]
    (ASSETS / "icon.svg").write_text(svg((512, 512), icon, PAPER, INK))
    (ASSETS / "social.svg").write_text(card_svg())
    if png:
        card_png(ASSETS / "social.png")


if __name__ == "__main__":
    main()
