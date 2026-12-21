"""Generate the recon-diff mark, window icon, and platform icon assets.

The vector source of truth is ``assets/logo.svg`` (160 x 160 viewBox). This script
redraws the same geometry with Pillow so the PNG / ICO / ICNS assets can be rebuilt
on any platform without a rasterizer or an SVG toolchain.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]

Painter = Callable[[ImageDraw.ImageDraw, float], None]

BACKGROUND_START = (0x0E, 0x1B, 0x2C)
BACKGROUND_END = (0x0F, 0x6B, 0x66)
BACKGROUND_STROKE = (0x66, 0xBD, 0xB8)
CHECK_START = (0x5E, 0xEA, 0xD4)
CHECK_END = (0x34, 0xD3, 0x99)
CARD_LEFT = (0xF8, 0xFA, 0xFC)
CARD_RIGHT = (0xEA, 0xFB, 0xF9)
INK = (0x0F, 0x17, 0x2A)
AMBER = (0xF5, 0x9E, 0x0B)
DOT = (0xFB, 0xBF, 0x24)
CHECK_STROKE = (0x0B, 0x3B, 0x3A)
CHECK_TICK = (0x05, 0x2E, 0x2B)

# SVG viewBox is 0..160; work at 4x supersampling then downsample for anti-aliasing.
SUPERSAMPLE = 4
VIEWBOX = 160


def _lerp_channel(start: int, end: int, ratio: float) -> int:
    return round(start + (end - start) * ratio)


def _linear_fill(
    size: int,
    start: tuple[float, float],
    end: tuple[float, float],
    color_start: tuple[int, int, int],
    color_end: tuple[int, int, int],
) -> Image.Image:
    """Diagonal linear gradient in viewBox coordinates, sampled on a small grid."""

    grid = 96
    dx = end[0] - start[0]
    dy = end[1] - start[1]
    denominator = dx * dx + dy * dy
    pixels: list[tuple[int, int, int, int]] = []
    for row in range(grid):
        y = (row + 0.5) * VIEWBOX / grid
        for column in range(grid):
            x = (column + 0.5) * VIEWBOX / grid
            ratio = ((x - start[0]) * dx + (y - start[1]) * dy) / denominator
            ratio = min(1.0, max(0.0, ratio))
            pixels.append(
                (
                    _lerp_channel(color_start[0], color_end[0], ratio),
                    _lerp_channel(color_start[1], color_end[1], ratio),
                    _lerp_channel(color_start[2], color_end[2], ratio),
                    255,
                )
            )
    small = Image.new("RGBA", (grid, grid))
    small.putdata(pixels)
    return small.resize((size, size), Image.Resampling.BICUBIC)


def _paint_mask(size: int, painter: Painter) -> Image.Image:
    """Run ``painter(draw, scale)`` on a 4x mask and downsample to ``size``."""

    big = size * SUPERSAMPLE
    scale = big / VIEWBOX
    mask = Image.new("L", (big, big), 0)
    draw = ImageDraw.Draw(mask)
    painter(draw, scale)
    return mask.resize((size, size), Image.Resampling.LANCZOS)


def _box(
    x: float, y: float, width: float, height: float, scale: float
) -> tuple[int, int, int, int]:
    return (
        round(x * scale),
        round(y * scale),
        round((x + width) * scale),
        round((y + height) * scale),
    )


def _painter_rounded(
    rect: tuple[float, float, float, float], radius: float, *, outline: bool
) -> Painter:
    def paint(draw: ImageDraw.ImageDraw, scale: float) -> None:
        draw.rounded_rectangle(
            _box(*rect, scale),
            radius=round(radius * scale),
            fill=None if outline else 255,
            outline=255 if outline else None,
            width=max(1, round(1 * scale)) if outline else 0,
        )

    return paint


def _stroke(
    draw: ImageDraw.ImageDraw, points: list[tuple[float, float]], scale: float, width: float
) -> None:
    scaled = [(round(x * scale), round(y * scale)) for x, y in points]
    line_width = max(1, round(width * scale))
    draw.line(scaled, fill=255, width=line_width, joint="curve")
    radius = line_width / 2
    for x, y in scaled:
        draw.ellipse(
            (round(x - radius), round(y - radius), round(x + radius), round(y + radius)), fill=255
        )


def _painter_lines(lines: list[list[tuple[float, float]]], width: float) -> Painter:
    def paint(draw: ImageDraw.ImageDraw, scale: float) -> None:
        for points in lines:
            _stroke(draw, points, scale, width)

    return paint


def _painter_dots() -> Painter:
    def paint(draw: ImageDraw.ImageDraw, scale: float) -> None:
        for cx, cy in ((77.5, 59.0), (83.0, 59.0)):
            radius = 2.6 * scale
            draw.ellipse(
                (
                    round(cx * scale - radius),
                    round(cy * scale - radius),
                    round(cx * scale + radius),
                    round(cy * scale + radius),
                ),
                fill=255,
            )

    return paint


def _painter_check_circle(*, outline: bool) -> Painter:
    def paint(draw: ImageDraw.ImageDraw, scale: float) -> None:
        cx, cy, radius = 119.0, 113.0, 23.0
        box = (
            round((cx - radius) * scale),
            round((cy - radius) * scale),
            round((cx + radius) * scale),
            round((cy + radius) * scale),
        )
        if outline:
            draw.ellipse(box, outline=255, width=max(1, round(3.5 * scale)))
        else:
            draw.ellipse(box, fill=255)

    return paint


def _painter_check_tick() -> Painter:
    def paint(draw: ImageDraw.ImageDraw, scale: float) -> None:
        _stroke(draw, [(108.5, 113.5), (116.0, 121.0), (130.0, 105.5)], scale, 6)

    return paint


def render_mark(size: int) -> Image.Image:
    """Render the 160-unit mark at ``size`` pixels with a transparent surround."""

    canvas = Image.new("RGBA", (size, size), (0, 0, 0, 0))

    background_mask = _paint_mask(size, _painter_rounded((7, 7, 146, 146), 34, outline=False))
    background = _linear_fill(size, (22, 16), (140, 146), BACKGROUND_START, BACKGROUND_END)
    background.putalpha(background_mask)
    canvas.alpha_composite(background)

    border_mask = _paint_mask(size, _painter_rounded((7, 7, 146, 146), 34, outline=True))
    border = Image.new("RGBA", (size, size), (*BACKGROUND_STROKE, 0))
    border.putalpha(border_mask.point(lambda value: round(value * 0.28)))
    canvas.alpha_composite(border)

    for card, color in (
        ((25, 29, 47, 74), CARD_LEFT),
        ((88, 29, 47, 74), CARD_RIGHT),
    ):
        mask = _paint_mask(size, _painter_rounded(card, 9, outline=False))
        layer = Image.new("RGBA", (size, size), (*color, 0))
        layer.putalpha(mask)
        canvas.alpha_composite(layer)

    dark_lines = [
        [(35, 45), (62, 45)],
        [(35, 73), (62, 73)],
        [(35, 87), (52, 87)],
        [(98, 45), (125, 45)],
        [(98, 73), (115, 73)],
        [(98, 87), (125, 87)],
    ]
    dark_mask = _paint_mask(size, _painter_lines(dark_lines, 5))
    dark = Image.new("RGBA", (size, size), (*INK, 0))
    dark.putalpha(dark_mask.point(lambda value: round(value * 0.52)))
    canvas.alpha_composite(dark)

    amber_mask = _paint_mask(size, _painter_lines([[(35, 59), (55, 59)], [(98, 59), (111, 59)]], 5))
    amber = Image.new("RGBA", (size, size), (*AMBER, 0))
    amber.putalpha(amber_mask)
    canvas.alpha_composite(amber)

    dot_mask = _paint_mask(size, _painter_dots())
    dots = Image.new("RGBA", (size, size), (*DOT, 0))
    dots.putalpha(dot_mask)
    canvas.alpha_composite(dots)

    circle_mask = _paint_mask(size, _painter_check_circle(outline=False))
    circle_fill = _linear_fill(size, (98, 92), (138, 136), CHECK_START, CHECK_END)
    circle_fill.putalpha(circle_mask)
    canvas.alpha_composite(circle_fill)

    circle_border_mask = _paint_mask(size, _painter_check_circle(outline=True))
    circle_border = Image.new("RGBA", (size, size), (*CHECK_STROKE, 0))
    circle_border.putalpha(circle_border_mask)
    canvas.alpha_composite(circle_border)

    tick_mask = _paint_mask(size, _painter_check_tick())
    tick = Image.new("RGBA", (size, size), (*CHECK_TICK, 0))
    tick.putalpha(tick_mask)
    canvas.alpha_composite(tick)
    return canvas


def main() -> None:
    asset_dir = ROOT / "assets"
    package_asset_dir = ROOT / "src" / "recon_diff" / "assets"
    packaging_dir = ROOT / "packaging"
    for directory in (asset_dir, package_asset_dir, packaging_dir):
        directory.mkdir(parents=True, exist_ok=True)

    mark = render_mark(512)
    mark.save(asset_dir / "logo.png", optimize=True)
    mark.resize((256, 256), Image.Resampling.LANCZOS).save(
        package_asset_dir / "icon.png",
        optimize=True,
    )

    icon_sizes = [(size, size) for size in (16, 24, 32, 48, 64, 128, 256)]
    mark.save(package_asset_dir / "icon.ico", format="ICO", sizes=icon_sizes)
    mark.save(packaging_dir / "recon-diff.ico", format="ICO", sizes=icon_sizes)
    mark.save(packaging_dir / "recon-diff.icns", format="ICNS")

    print(f"logo: {asset_dir / 'logo.png'}")
    print(f"icon: {package_asset_dir / 'icon.png'} / icon.ico")
    print(f"packaging: {packaging_dir / 'recon-diff.ico'} / recon-diff.icns")


if __name__ == "__main__":
    main()
