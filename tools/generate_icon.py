"""Generate clear, simple Home Assistant brand icons for SIGNALduino.

Creates:
- custom_components/signalduino/brand/icon.png (256x256)
- custom_components/signalduino/brand/icon@2x.png (512x512)
"""

from __future__ import annotations

import math
from pathlib import Path
from PIL import Image, ImageDraw


def _draw_thick_arc(
    draw: ImageDraw.ImageDraw,
    cx: float,
    cy: float,
    radius: float,
    start_deg: float,
    end_deg: float,
    width: float,
    fill: tuple[int, int, int, int],
) -> None:
    """Draw a smooth circular arc with rounded endcaps."""
    bbox = [cx - radius, cy - radius, cx + radius, cy + radius]
    draw.arc(bbox, start=start_deg, end=end_deg, fill=fill, width=int(round(width)))
    # Rounded endcaps
    cap_r = width / 2.0
    mid_r = radius - cap_r
    for deg in (start_deg, end_deg):
        rad = math.radians(deg)
        ex = cx + mid_r * math.cos(rad)
        ey = cy + mid_r * math.sin(rad)
        draw.ellipse([ex - cap_r, ey - cap_r, ex + cap_r, ey + cap_r], fill=fill)


def _draw_thick_polyline(
    draw: ImageDraw.ImageDraw,
    points: list[tuple[float, float]],
    width: float,
    fill: tuple[int, int, int, int],
) -> None:
    """Draw a crisp polyline with rounded joins and endcaps."""
    w = int(round(width))
    r = width / 2.0
    for i in range(len(points) - 1):
        draw.line([points[i], points[i + 1]], fill=fill, width=w)
    for x, y in points:
        draw.ellipse([x - r, y - r, x + r, y + r], fill=fill)


def render_icon(size: int = 2048) -> Image.Image:
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))

    # Rounded-square tile with subtle Arduino-teal vertical gradient
    pad = int(size * 0.06)
    corner_r = int(size * 0.22)
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).rounded_rectangle(
        [pad, pad, size - pad, size - pad], radius=corner_r, fill=255
    )

    grad = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    top_col = (0, 168, 174)     # vibrant Arduino teal
    bot_col = (0, 114, 126)     # deeper teal
    px = grad.load()
    span = max(1, (size - 2 * pad))
    for y in range(pad, size - pad):
        t = (y - pad) / span
        r = int(top_col[0] + (bot_col[0] - top_col[0]) * t)
        g = int(top_col[1] + (bot_col[1] - top_col[1]) * t)
        b = int(top_col[2] + (bot_col[2] - top_col[2]) * t)
        for x in range(pad, size - pad):
            px[x, y] = (r, g, b, 255)

    img.paste(grad, (0, 0), mask)
    draw = ImageDraw.Draw(img)

    white = (255, 255, 255, 255)
    soft_white = (255, 255, 255, 225)
    cx = size * 0.5
    cy = size * 0.40  # RF emitter center

    stroke = size * 0.056

    # Concentric symmetric RF wave arcs (left and right)
    for radius_frac, col in ((0.175, white), (0.290, soft_white)):
        r = size * radius_frac
        _draw_thick_arc(draw, cx, cy, r, -44, 44, stroke, col)
        _draw_thick_arc(draw, cx, cy, r, 136, 224, stroke, col)

    # Central RF emitter node
    dot_r = size * 0.068
    draw.ellipse([cx - dot_r, cy - dot_r, cx + dot_r, cy + dot_r], fill=white)

    # Clean square-wave (OOK/ASK digital signal pulse) across the bottom
    base_y = size * 0.74
    amp = size * 0.062
    y_lo = base_y + amp * 0.55
    y_hi = base_y - amp * 0.55

    # Antenna mast cleanly meeting the center baseline
    mast_top = cy + dot_r * 0.6
    _draw_thick_polyline(draw, [(cx, mast_top), (cx, y_lo)], stroke * 0.90, white)
    pulse_pts = [
        (size * 0.21, y_lo),
        (size * 0.30, y_lo),
        (size * 0.30, y_hi),
        (size * 0.40, y_hi),
        (size * 0.40, y_lo),
        (size * 0.60, y_lo),
        (size * 0.60, y_hi),
        (size * 0.70, y_hi),
        (size * 0.70, y_lo),
        (size * 0.79, y_lo),
    ]
    _draw_thick_polyline(draw, pulse_pts, stroke * 0.85, white)

    return img


def main() -> None:
    root = Path(__file__).resolve().parents[1]
    brand_dir = root / "custom_components" / "signalduino" / "brand"
    brand_dir.mkdir(parents=True, exist_ok=True)

    hi = render_icon(2048)
    for filename, dim in (("icon@2x.png", 512), ("icon.png", 256)):
        out = brand_dir / filename
        hi.resize((dim, dim), Image.Resampling.LANCZOS).save(out, format="PNG", optimize=True)
        print(f"Saved {out} ({dim}x{dim})")


if __name__ == "__main__":
    main()
