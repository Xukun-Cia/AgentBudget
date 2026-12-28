#!/usr/bin/env python3
"""Render the README pictures from fictional figures. No account is read.

The desktops behind the cards are drawn here and are not part of the app.
"""

from datetime import datetime, timedelta, timezone
from pathlib import Path
import math
import sys

import cairo

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from agentbudget.card import WIDTH, CardView, Row, _Pen, card_height, paint_card  # noqa: E402
from agentbudget.glass import frost, rounded_rect  # noqa: E402
from agentbudget.icon import paint_app_icon, paint_panel_icon  # noqa: E402
from agentbudget.indicator import panel_label  # noqa: E402

OUT = ROOT / "design"
SCALE = 2
NOW = datetime(2026, 12, 1, 14, 32, tzinfo=timezone(timedelta(hours=8)))

DUSK = ((0.07, 0.09, 0.17), (
    (0.10, 0.15, 0.62, (0.10, 0.55, 0.62)), (0.88, 0.10, 0.60, (0.36, 0.24, 0.72)),
    (0.78, 0.92, 0.66, (0.93, 0.42, 0.28)), (0.18, 0.95, 0.50, (0.16, 0.26, 0.66)),
))
DAWN = ((0.90, 0.92, 0.97), (
    (0.08, 0.12, 0.60, (0.62, 0.84, 0.95)), (0.92, 0.18, 0.60, (0.98, 0.80, 0.70)),
    (0.72, 0.95, 0.62, (0.80, 0.74, 0.97)), (0.15, 0.92, 0.50, (0.74, 0.93, 0.84)),
))


def _after(**span) -> str:
    return (NOW + timedelta(**span)).isoformat()


CURSOR = Row("cursor", "Cursor API", "周期额度", 37.8, _after(days=6, hours=16))
AGY = Row("antigravity", "Antigravity", "每周额度", 84.2, _after(days=2, hours=22), tone="warn")
GPT = Row("gpt", "GPT", "每周额度", 4, _after(days=1, hours=2))


def _canvas(width: int, height: int):
    surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, width * SCALE, height * SCALE)
    cr = cairo.Context(surface)
    cr.scale(SCALE, SCALE)
    rounded_rect(cr, 0, 0, width, height, 20)
    cr.clip()
    return surface, cr


def _desktop(cr, x, y, width, height, scene) -> None:
    base, lights = scene
    cr.save()
    cr.rectangle(x, y, width, height)
    cr.clip()
    cr.set_source_rgb(*base)
    cr.paint()
    for at_x, at_y, reach, color in lights:
        cx, cy, radius = x + width * at_x, y + height * at_y, max(width, height) * reach
        glow = cairo.RadialGradient(cx, cy, 0, cx, cy, radius)
        glow.add_color_stop_rgba(0, *color, 0.95)
        glow.add_color_stop_rgba(0.5, *color, 0.42)
        glow.add_color_stop_rgba(1, *color, 0)
        cr.set_source(glow)
        cr.paint()
    # Crisp shapes make the blur visible.
    for index, (at_x, at_y, size) in enumerate(((0.10, 0.76, 0.17), (0.93, 0.30, 0.13), (0.80, 0.05, 0.09))):
        cr.arc(x + width * at_x, y + height * at_y, height * size, 0, math.tau)
        cr.set_source_rgba(*lights[(index + 2) % 4][3], 0.9)
        cr.fill()
    cr.restore()


def _card(cr, x, y, rows, dark, scene_args, status="更新于 14:32", status_tone="ok") -> None:
    """Place one card, blurring the part of the scene it covers."""
    height = card_height(len(rows))
    behind = cairo.ImageSurface(cairo.FORMAT_ARGB32, WIDTH, height)
    cut = cairo.Context(behind)
    cut.translate(-x, -y)
    _desktop(cut, *scene_args)
    card = cairo.ImageSurface(cairo.FORMAT_ARGB32, WIDTH * SCALE, height * SCALE)
    card_cr = cairo.Context(card)
    card_cr.scale(SCALE, SCALE)
    paint_card(card_cr, CardView(
        rows, dark=dark, status=status, status_tone=status_tone, backdrop=frost(behind, dark), now=NOW,
    ))
    cr.save()
    cr.translate(x, y)
    cr.scale(1 / SCALE, 1 / SCALE)
    cr.set_source_surface(card, 0, 0)
    cr.paint()
    cr.restore()


def hero() -> None:
    rows = [CURSOR, AGY, GPT]
    side, height = 460, card_height(3) + 76
    surface, cr = _canvas(side * 2, height)
    for x, dark, scene in ((0, True, DUSK), (side, False, DAWN)):
        area = (x, 0, side, height, scene)
        _desktop(cr, *area)
        _card(cr, x + (side - WIDTH) // 2, 40, rows, dark, area)
    surface.write_to_png(str(OUT / "hero.png"))


def tracking() -> None:
    """The same card with three, two, and one provider switched on."""
    width, height = 1160, card_height(3) + 60
    surface, cr = _canvas(width, height)
    area = (0, 0, width, height, DUSK)
    _desktop(cr, *area)
    for index, rows in enumerate(([CURSOR, AGY, GPT], [CURSOR, GPT], [CURSOR])):
        _card(cr, 20 + index * 380, 32, rows, True, area)
    surface.write_to_png(str(OUT / "tracking.png"))


def topbar() -> None:
    """Three top bar states: normal, warning with a cached value, critical."""
    states = (
        ("ok", [("C", 38, False), ("A", 52, False), ("G", 4, False)]),
        ("warn", [("C", 38, False), ("A", 84, True), ("G", 4, False)]),
        ("critical", [("C", 97, False), ("G", 4, False)]),
    )
    width, bar, gap = 920, 34, 10
    height = len(states) * bar + (len(states) - 1) * gap
    surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, width * SCALE, height * SCALE)
    cr = cairo.Context(surface)
    cr.scale(SCALE, SCALE)
    pen = _Pen(cr, CardView([]))
    for index, (tone, figures) in enumerate(states):
        y = index * (bar + gap)
        rounded_rect(cr, 0, y, width, bar, 9)
        cr.set_source_rgb(0.10, 0.10, 0.11)
        cr.fill()
        pen.text("12月1日 14:32", width / 2, y + 22, 13, (1, 1, 1, 0.92), 600, "center")
        label = panel_label(figures).strip()
        left = width - 24 - pen.measure(label, 13, 500)
        pen.text(label, left, y + 22, 13, (1, 1, 1, 0.92), 500)
        cr.save()
        cr.translate(left - 26, y + 8)
        paint_panel_icon(cr, 18, tone)
        cr.restore()
    surface.write_to_png(str(OUT / "topbar.png"))


def icon() -> None:
    surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, 256, 256)
    paint_app_icon(cairo.Context(surface), 256.0)
    surface.write_to_png(str(OUT / "icon.png"))


if __name__ == "__main__":
    OUT.mkdir(exist_ok=True)
    for draw in (hero, tracking, topbar, icon):
        draw()
        print(OUT / f"{draw.__name__}.png")
