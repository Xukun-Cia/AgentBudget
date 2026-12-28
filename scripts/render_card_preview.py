#!/usr/bin/env python3
"""Render a deterministic card preview without contacting any provider.

Both themes sit on a sample desktop so the glass is visible. That desktop is
not drawn by the app, and every figure is fictional.
"""

from datetime import datetime, timedelta, timezone
from pathlib import Path
import math
import sys

import cairo

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from agentbudget.card import WIDTH, CardView, Row, card_height, paint_card  # noqa: E402
from agentbudget.glass import frost, rounded_rect  # noqa: E402

PREVIEW_NAME = "agentbudget-v2.5-preview.png"
SCALE = 2
NOW = datetime(2026, 12, 1, 14, 32, tzinfo=timezone(timedelta(hours=8)))


def _ribbons(cr: cairo.Context, width: float, height: float, bright: bool) -> None:
    base = cairo.LinearGradient(0, 0, width, height)
    if bright:
        base.add_color_stop_rgb(0, 0.86, 0.91, 0.98)
        base.add_color_stop_rgb(1, 0.98, 0.90, 0.86)
    else:
        base.add_color_stop_rgb(0, 0.03, 0.07, 0.15)
        base.add_color_stop_rgb(1, 0.05, 0.10, 0.12)
    cr.set_source(base)
    cr.paint()
    for y, reach, color in (
        (0.20, 0.80, (0.06, 0.66, 0.58)), (0.45, 0.62, (0.20, 0.42, 0.95)),
        (0.70, 0.90, (0.98, 0.52, 0.24)), (0.92, 0.55, (0.72, 0.30, 0.82)),
    ):
        cr.save()
        cr.translate(-40, height * y)
        cr.rotate(math.radians(-8))
        rounded_rect(cr, 0, -34, width * reach + 40, 68, 34)
        cr.set_source_rgb(*color)
        cr.fill()
        cr.restore()


def _rows() -> list:
    def after(**span) -> str:
        return (NOW + timedelta(**span)).isoformat()

    return [
        Row("cursor", "Cursor API", "周期额度", 37.8, after(days=6, hours=16)),
        Row("antigravity", "Antigravity", "每周额度", 84.2, after(days=2, hours=22), tone="warn"),
        Row("gpt", "GPT", "每周额度", 4, after(days=1, hours=2)),
    ]


def render(path: Path) -> None:
    rows = _rows()
    side, height = WIDTH + 60, card_height(len(rows)) + 50
    out = cairo.ImageSurface(cairo.FORMAT_ARGB32, side * 2 * SCALE, height * SCALE)
    for index, dark in enumerate((True, False)):
        wall = cairo.ImageSurface(cairo.FORMAT_ARGB32, side, height)
        _ribbons(cairo.Context(wall), side, height, bright=not dark)
        behind = cairo.ImageSurface(cairo.FORMAT_ARGB32, WIDTH, card_height(len(rows)))
        cut = cairo.Context(behind)
        cut.set_source_surface(wall, -30, -25)
        cut.paint()
        card = cairo.ImageSurface(
            cairo.FORMAT_ARGB32, WIDTH * SCALE, card_height(len(rows)) * SCALE,
        )
        card_cr = cairo.Context(card)
        card_cr.scale(SCALE, SCALE)
        paint_card(card_cr, CardView(
            rows, dark=dark, status="更新于 14:32", backdrop=frost(behind, dark), now=NOW,
        ))
        cr = cairo.Context(out)
        cr.scale(SCALE, SCALE)
        cr.rectangle(index * side, 0, side, height)
        cr.clip()
        cr.translate(index * side, 0)
        _ribbons(cr, side, height, bright=not dark)
        cr.translate(30, 25)
        cr.scale(1 / SCALE, 1 / SCALE)
        cr.set_source_surface(card, 0, 0)
        cr.paint()
    out.write_to_png(str(path))


if __name__ == "__main__":
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "design" / PREVIEW_NAME
    render(target)
    print(target)
