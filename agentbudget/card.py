"""Layout and painting of the quota window. Knows nothing about GTK widgets."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import datetime
from typing import Dict, List, Optional, Tuple

import cairo
import gi

gi.require_version("Pango", "1.0")
gi.require_version("PangoCairo", "1.0")
from gi.repository import Pango, PangoCairo  # noqa: E402

from .fmt import DASH, fmt_left, fmt_pct, fmt_when
from .glass import paint_inset, paint_panel, rounded_rect

WIDTH = 360
_MARGIN_X, _MARGIN_TOP, _MARGIN_BOTTOM = 16, 12, 22
_PANEL_W = WIDTH - 2 * _MARGIN_X
_PAD = 10
_HEADER = 46
_ROW_H, _ROW_GAP = 88, 0
_FOOTER = 40
_PANEL_R, _ROW_R = 26, 18
_RING_R, _RING_W = 28, 6.5
_FONT = "Inter, Noto Sans CJK SC, Noto Sans, sans-serif"

Rect = Tuple[float, float, float, float]
Color = Tuple[float, ...]


@dataclass(frozen=True)
class Palette:
    ink: Color
    soft: Color
    faint: Color
    line: Color
    ok: Color
    warn: Color
    critical: Color

    def tone(self, tone: str) -> Color:
        return {"warn": self.warn, "critical": self.critical}.get(tone, self.ok)


DARK = Palette(
    ink=(1, 1, 1, 0.97), soft=(1, 1, 1, 0.70), faint=(1, 1, 1, 0.55), line=(1, 1, 1, 0.09),
    ok=(0.20, 0.80, 0.27, 1), warn=(1.0, 0.72, 0.13, 1), critical=(1.0, 0.45, 0.32, 1),
)
LIGHT = Palette(
    ink=(0.08, 0.09, 0.12, 0.96), soft=(0.08, 0.09, 0.12, 0.70), faint=(0.08, 0.09, 0.12, 0.58),
    line=(0.08, 0.09, 0.12, 0.10),
    ok=(0.08, 0.60, 0.20, 1), warn=(0.85, 0.50, 0.0, 1), critical=(0.85, 0.24, 0.14, 1),
)


@dataclass(frozen=True)
class Row:
    key: str
    name: str
    kind: str
    percent: Optional[float] = None  # used share
    reset_at: Optional[str] = None
    error: Optional[str] = None
    stale: bool = False
    loading: bool = False
    tone: str = "ok"


@dataclass
class CardView:
    rows: List[Row]
    dark: bool = True
    status: str = ""
    status_tone: str = "ok"
    hover: Optional[str] = None
    backdrop: Optional[cairo.ImageSurface] = None
    now: Optional[datetime] = None  # fixed clock for previews and tests
    texts: List[str] = field(default_factory=list)  # everything written, in order


def card_height(rows: int) -> int:
    rows = max(1, rows)  # the empty note takes one row
    body = rows * _ROW_H + (rows - 1) * _ROW_GAP
    return _MARGIN_TOP + _HEADER + body + _PAD + _FOOTER + _PAD + _MARGIN_BOTTOM


def buttons(rows: int) -> Dict[str, Rect]:
    """Clickable areas in logical units."""
    right = _MARGIN_X + _PANEL_W - _PAD
    footer = card_height(rows) - _MARGIN_BOTTOM - _PAD - _FOOTER
    return {
        "close": (right - 30, _MARGIN_TOP + 9, 28, 28),
        "refresh": (right - 68, footer + 5, 30, 30),
        "settings": (right - 36, footer + 5, 30, 30),
    }


def hit(rows: int, x: float, y: float) -> Optional[str]:
    for name, (bx, by, bw, bh) in buttons(rows).items():
        if bx <= x <= bx + bw and by <= y <= by + bh:
            return name
    return None


class _Pen:
    def __init__(self, cr: cairo.Context, view: CardView) -> None:
        self.cr = cr
        self.view = view

    def _layout(self, value, size, weight):
        layout = PangoCairo.create_layout(self.cr)
        font = Pango.FontDescription()
        font.set_family(_FONT)
        font.set_weight(weight)
        font.set_absolute_size(size * Pango.SCALE)
        layout.set_font_description(font)
        layout.set_text(str(value), -1)
        return layout

    def measure(self, value, size, weight=400) -> float:
        return self._layout(value, size, weight).get_size()[0] / Pango.SCALE

    def text(self, value, x, baseline, size, color, weight=400, align="left", width=None) -> float:
        """Draw one line on ``baseline`` and return its width."""
        layout = self._layout(value, size, weight)
        used = layout.get_size()[0] / Pango.SCALE
        if width is not None and used > width:
            layout.set_width(int(width * Pango.SCALE))
            layout.set_ellipsize(Pango.EllipsizeMode.END)
            used = width
        if align == "right":
            x -= used
        elif align == "center":
            x -= used / 2
        self.cr.set_source_rgba(*color)
        self.cr.move_to(x, baseline - layout.get_baseline() / Pango.SCALE)
        PangoCairo.show_layout(self.cr, layout)
        self.cr.new_path()  # move_to would otherwise join the next shape
        self.view.texts.append(str(value))
        return used


def _stroke(cr, color, width) -> None:
    cr.set_source_rgba(*color)
    cr.set_line_width(width)
    cr.set_line_cap(cairo.LINE_CAP_ROUND)
    cr.set_line_join(cairo.LINE_JOIN_ROUND)
    cr.stroke()


def _glyph(cr, key, cx, cy, r, color) -> None:
    """Small provider marks, drawn here so nothing is downloaded."""
    cr.save()
    cr.translate(cx, cy)
    cr.scale(r, r)
    cr.set_source_rgba(*color)
    if key == "cursor":
        side = math.sqrt(3) / 2
        for x, y in ((0, -1), (side, -0.5), (side, 0.5), (0, 1), (-side, 0.5), (-side, -0.5)):
            cr.line_to(x, y)
        cr.close_path()
        for x, y in ((-side * 0.86, -0.43), (0, 0.02), (0, 0.90), (side * 0.86, -0.43)):
            cr.line_to(x, y)
        cr.close_path()
        cr.set_fill_rule(cairo.FILL_RULE_EVEN_ODD)
        cr.fill()
    elif key == "antigravity":
        cr.move_to(-0.98, 0.82)
        cr.curve_to(-0.42, 0.62, -0.52, -0.92, 0, -0.92)
        cr.curve_to(0.52, -0.92, 0.42, 0.62, 0.98, 0.82)
        cr.curve_to(0.52, 0.98, 0.46, 0.18, 0, 0.18)
        cr.curve_to(-0.46, 0.18, -0.52, 0.98, -0.98, 0.82)
        cr.fill()
    else:
        for turn in range(3):
            cr.save()
            cr.rotate(turn * math.pi / 3)
            rounded_rect(cr, -0.92, -0.46, 1.84, 0.92, 0.46)
            cr.restore()
            _stroke(cr, color, 0.17)
    cr.restore()


def _icon(cr, name, cx, cy, color) -> None:
    cr.save()
    cr.translate(cx, cy)
    if name == "close":
        for sign in (1, -1):
            cr.move_to(-4, -4 * sign)
            cr.line_to(4, 4 * sign)
        _stroke(cr, color, 1.6)
    elif name == "refresh":
        cr.arc(0, 0, 5.4, math.radians(0), math.radians(305))
        _stroke(cr, color, 1.6)
        cr.move_to(3.5, -7.6)
        cr.line_to(3.5, -4.0)
        cr.line_to(-0.1, -4.0)
        _stroke(cr, color, 1.6)
    else:  # settings: two sliders
        for y, knob in ((-3.2, 2.4), (3.2, -2.4)):
            cr.move_to(-6, y)
            cr.line_to(knob - 2.3, y)
            cr.move_to(knob + 2.3, y)
            cr.line_to(6, y)
            _stroke(cr, color, 1.6)
            cr.arc(knob, y, 2.0, 0, math.tau)
            _stroke(cr, color, 1.5)
    cr.restore()


def _button(cr, view, colors, name, rect) -> None:
    x, y, w, h = rect
    hovered = view.hover == name
    if hovered:
        paint_inset(cr, x, y, w, h, h / 2, dark=view.dark, lift=1.6)
    _icon(cr, name, x + w / 2, y + h / 2, colors.ink if hovered else colors.soft)


def _ring(cr, cx, cy, share, color) -> None:
    """Remaining share, clockwise from the top, over a dim track of the same hue."""
    cr.save()
    cr.set_line_width(_RING_W)
    cr.arc(cx, cy, _RING_R, 0, math.tau)
    cr.set_source_rgba(color[0], color[1], color[2], 0.26)
    cr.stroke()
    if share:
        start = -math.pi / 2
        cr.set_line_cap(cairo.LINE_CAP_BUTT if share >= 100 else cairo.LINE_CAP_ROUND)
        cr.arc(cx, cy, _RING_R, start, start + math.tau * share / 100)
        cr.set_source_rgba(*color)
        cr.stroke()
    cr.restore()


def whole_remaining(percent: Optional[float]) -> Optional[int]:
    """Remaining share that always adds up with the used figure shown."""
    text = fmt_pct(percent)
    if text == DASH:
        return None
    return max(0, min(100, 100 - int(text[:-1])))


def _row(pen: _Pen, colors: Palette, row: Row, x, y, w) -> None:
    cr = pen.cr
    middle = y + _ROW_H / 2
    ring_x = x + 14 + _RING_R + _RING_W / 2
    left, right = ring_x + _RING_R + 20, x + w - 14
    remaining = whole_remaining(row.percent)
    known = remaining is not None
    _ring(cr, ring_x, middle, remaining, colors.tone(row.tone) if known else colors.faint)
    if known:
        # Center the digits and the smaller percent sign as one figure.
        digits = pen.measure(remaining, 18, 700)
        start = ring_x - (digits + 1 + pen.measure("%", 10, 500)) / 2
        pen.text(remaining, start, middle + 6.3, 18, colors.ink, 700)
        pen.text("%", start + digits + 1, middle + 6.3, 10, colors.soft, 500)
    else:
        pen.text(DASH, ring_x, middle + 6, 16, colors.faint, 600, "center")

    _glyph(cr, row.key, left + 7, middle - 24, 7, colors.ink)
    name_w = pen.text(row.name, left + 21, middle - 19, 13.5, colors.ink, 600)
    pen.text(row.kind, left + 21 + name_w + 7, middle - 19, 11.5, colors.faint)
    if known:
        used = "已用 " + fmt_pct(row.percent)
        pen.text(used, right, middle + 29, 11.5, colors.faint, 400, "right")
        if row.stale:
            pen.text("缓存", right, middle + 7, 11.5, colors.warn, 500, "right")
    elif row.error:
        pen.text("读取失败", left, middle + 7, 19, colors.ink, 600)
        pen.text(row.error, left, middle + 29, 11.5, colors.critical, 500, width=right - left)
        return
    elif row.loading:
        pen.text("正在读取", left, middle + 7, 19, colors.soft, 600)
        return
    countdown = fmt_left(row.reset_at, pen.view.now)
    pen.text(countdown or DASH, left, middle + 7, 19, colors.ink, 600)
    note = f"{fmt_when(row.reset_at)} 重置" if countdown else "重置时间暂不可用"
    pen.text(note, left, middle + 29, 11.5, colors.faint)


def paint_card(cr: cairo.Context, view: CardView) -> None:
    """Paint the whole window in logical units. Pixels outside the panel stay clear."""
    colors = DARK if view.dark else LIGHT
    height = card_height(len(view.rows))
    pen = _Pen(cr, view)
    cr.set_operator(cairo.OPERATOR_CLEAR)
    cr.paint()
    cr.set_operator(cairo.OPERATOR_OVER)

    x, y = _MARGIN_X, _MARGIN_TOP
    paint_panel(
        cr, x, y, _PANEL_W, height - _MARGIN_TOP - _MARGIN_BOTTOM, _PANEL_R,
        dark=view.dark, backdrop=view.backdrop,
    )
    pen.text("剩余额度", x + 24, y + 29, 15, colors.ink, 600)

    inner_x, inner_w = x + _PAD, _PANEL_W - 2 * _PAD
    top = y + _HEADER
    for index, row in enumerate(view.rows):
        if index:
            cr.rectangle(inner_x + 14, top, inner_w - 28, 1)
            cr.set_source_rgba(*colors.line)
            cr.fill()
        _row(pen, colors, row, inner_x, top, inner_w)
        top += _ROW_H + _ROW_GAP
    if not view.rows:
        paint_inset(cr, inner_x, top, inner_w, _ROW_H, _ROW_R, dark=view.dark)
        middle = inner_x + inner_w / 2
        pen.text("没有跟踪任何订阅", middle, top + 43, 14, colors.ink, 600, "center")
        pen.text("右键菜单里可以勾选", middle, top + 65, 12, colors.soft, 400, "center")

    footer = height - _MARGIN_BOTTOM - _PAD - _FOOTER
    paint_inset(cr, inner_x, footer, inner_w, _FOOTER, _FOOTER / 2, dark=view.dark)
    cr.arc(inner_x + 18, footer + _FOOTER / 2, 3, 0, math.tau)
    cr.set_source_rgba(*colors.tone(view.status_tone))
    cr.fill()
    pen.text(view.status, inner_x + 29, footer + 24.5, 12, colors.soft, width=inner_w - 110)
    for name, rect in buttons(len(view.rows)).items():
        _button(cr, view, colors, name, rect)
