"""AgentBudget mark: the quota ring from the card, set in graphite glass."""

from __future__ import annotations

import math

import cairo

from .glass import rounded_rect

_TONES = {
    "ok": (0.20, 0.80, 0.27),
    "warn": (1.0, 0.72, 0.13),
    "critical": (1.0, 0.45, 0.32),
}
_SHARE = 0.72  # how much of the ring is lit


def _ring(cr, center, radius, width, color, track) -> None:
    red, green, blue = color
    start = -math.pi / 2
    end = start + math.tau * _SHARE
    cr.save()
    cr.set_line_width(width)
    cr.arc(center, center, radius, 0, math.tau)
    cr.set_source_rgba(red, green, blue, track)
    cr.stroke()
    cr.set_line_cap(cairo.LINE_CAP_ROUND)
    cr.arc(center, center, radius, start, end)
    light = cairo.LinearGradient(center, center - radius, center, center + radius)
    light.add_color_stop_rgb(0, *(c + (1 - c) * 0.28 for c in color))
    light.add_color_stop_rgb(1, *color)
    cr.set_source(light)
    cr.stroke()
    cr.restore()


def paint_app_icon(cr: cairo.Context, size: float) -> None:
    """Launcher icon: a glass tile with light falling from the top left."""
    inset = size * 0.045
    side = size - 2 * inset
    radius = side * 0.235
    cr.save()
    body = cairo.LinearGradient(0, inset, 0, inset + side)
    body.add_color_stop_rgb(0, 0.33, 0.34, 0.37)
    body.add_color_stop_rgb(0.5, 0.18, 0.185, 0.205)
    body.add_color_stop_rgb(1, 0.10, 0.105, 0.12)
    rounded_rect(cr, inset, inset, side, side, radius)
    cr.set_source(body)
    cr.fill_preserve()
    cr.clip()
    glow = cairo.RadialGradient(size * 0.5, size * 0.56, 0, size * 0.5, size * 0.56, size * 0.46)
    glow.add_color_stop_rgba(0, 0.20, 0.80, 0.27, 0.20)
    glow.add_color_stop_rgba(1, 0.20, 0.80, 0.27, 0)
    cr.set_source(glow)
    cr.paint()
    cr.restore()

    line = max(0.6, size * 0.010)
    rim = cairo.LinearGradient(inset, inset, inset + side * 0.6, inset + side)
    rim.add_color_stop_rgba(0, 1, 1, 1, 0.65)
    rim.add_color_stop_rgba(0.45, 1, 1, 1, 0.14)
    rim.add_color_stop_rgba(1, 1, 1, 1, 0.34)
    rounded_rect(cr, inset + line / 2, inset + line / 2, side - line, side - line, radius - line / 2)
    cr.set_source(rim)
    cr.set_line_width(line)
    cr.stroke()
    _ring(cr, size / 2, size * 0.262, size * 0.108, _TONES["ok"], 0.26)


def paint_panel_icon(cr: cairo.Context, size: float, tone: str = "ok") -> None:
    """Top bar icon: the bare ring, which stays legible at 22 px."""
    width = size * 0.17
    _ring(cr, size / 2, size * 0.43 - width / 2, width, _TONES.get(tone, _TONES["ok"]), 0.36)
