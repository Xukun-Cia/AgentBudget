"""Glass material: blur, tone mapping, the panel plate, and the inset cards."""

from __future__ import annotations

import math
from typing import Optional

import cairo

_SHRINK = 8
# Half of a normalized 9-tap Gaussian, applied to the reduced image.
_KERNEL = (0.200, 0.177, 0.122, 0.066, 0.035)


def rounded_rect(cr: cairo.Context, x: float, y: float, w: float, h: float, r: float) -> None:
    r = max(0.0, min(r, w / 2, h / 2))
    cr.new_sub_path()
    cr.arc(x + w - r, y + r, r, -math.pi / 2, 0)
    cr.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
    cr.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
    cr.arc(x + r, y + r, r, math.pi, math.pi * 1.5)
    cr.close_path()


def _blur_axis(src: cairo.ImageSurface, dx: int, dy: int) -> cairo.ImageSurface:
    out = cairo.ImageSurface(cairo.FORMAT_ARGB32, src.get_width(), src.get_height())
    cr = cairo.Context(out)
    cr.set_operator(cairo.OPERATOR_ADD)
    for step, weight in enumerate(_KERNEL):
        for sign in ((1, -1) if step else (1,)):
            cr.set_source_surface(src, dx * step * sign, dy * step * sign)
            cr.get_source().set_extend(cairo.EXTEND_PAD)
            cr.paint_with_alpha(weight)
    return out


def _tone_map(surface: cairo.ImageSurface, dark: bool) -> None:
    """Lift saturation slightly and pull extremes in, so text stays readable anywhere.

    Dark glass compresses bright areas; light glass compresses dark ones.
    """
    surface.flush()
    buf = surface.get_data()
    stride = surface.get_stride()
    width = surface.get_width()
    for y in range(surface.get_height()):
        for i in range(y * stride, y * stride + width * 4, 4):
            blue, green, red = buf[i], buf[i + 1], buf[i + 2]
            lum = 0.114 * blue + 0.587 * green + 0.299 * red
            distance = lum if dark else 255 - lum
            keep = 1 / (1 + 1.25 * distance / 255)
            for offset, channel in enumerate((blue, green, red)):
                vivid = max(0.0, min(255.0, lum + (channel - lum) * (1.1 if dark else 1.3)))
                mapped = vivid * keep if dark else 255 - (255 - vivid) * keep
                buf[i + offset] = int(mapped)
            buf[i + 3] = 255
    surface.mark_dirty()


def frost(src: cairo.ImageSurface, dark: bool) -> cairo.ImageSurface:
    """Turn a picture of what lies behind the window into its glass body."""
    width, height = src.get_width(), src.get_height()
    small = cairo.ImageSurface(
        cairo.FORMAT_ARGB32, max(1, width // _SHRINK), max(1, height // _SHRINK),
    )
    cr = cairo.Context(small)
    cr.scale(small.get_width() / width, small.get_height() / height)
    cr.set_source_surface(src, 0, 0)
    cr.get_source().set_filter(cairo.FILTER_GOOD)
    cr.get_source().set_extend(cairo.EXTEND_PAD)
    cr.paint()
    for dx, dy in ((1, 0), (0, 1)) * 3:
        small = _blur_axis(small, dx, dy)
    _tone_map(small, dark)
    # Two smooth steps up hide the grid a single large enlargement would show.
    for w, h in ((max(1, width // 3), max(1, height // 3)), (width, height)):
        larger = cairo.ImageSurface(cairo.FORMAT_ARGB32, w, h)
        cr = cairo.Context(larger)
        cr.scale(w / small.get_width(), h / small.get_height())
        cr.set_source_surface(small, 0, 0)
        cr.get_source().set_filter(cairo.FILTER_BILINEAR)
        cr.get_source().set_extend(cairo.EXTEND_PAD)
        cr.paint()
        small = larger
    return small


def _rim(cr, x, y, w, h, radius, stops) -> None:
    """Hairline that catches light at the top left and again at the bottom right."""
    edge = cairo.LinearGradient(x, y, x + w * 0.55, y + h)
    for offset, alpha in stops:
        edge.add_color_stop_rgba(offset, 1, 1, 1, alpha)
    rounded_rect(cr, x + 0.5, y + 0.5, w - 1, h - 1, radius - 0.5)
    cr.set_source(edge)
    cr.set_line_width(1)
    cr.stroke()


def paint_panel(
    cr: cairo.Context, x: float, y: float, w: float, h: float, radius: float,
    *, dark: bool, backdrop: Optional[cairo.ImageSurface],
) -> None:
    """Soft shadow, frosted body, tint, top light, and rim."""
    cr.save()
    for spread in range(11, 0, -1):
        rounded_rect(cr, x - spread, y - spread + 5, w + 2 * spread, h + 2 * spread, radius + spread)
        cr.set_source_rgba(0, 0, 0, 0.020 if dark else 0.011)
        cr.fill()
    # Keep the shadow out of the translucent body.
    rounded_rect(cr, x, y, w, h, radius)
    cr.set_operator(cairo.OPERATOR_CLEAR)
    cr.fill()
    cr.restore()

    cr.save()
    rounded_rect(cr, x, y, w, h, radius)
    cr.clip()
    if backdrop is not None:
        cr.set_source_surface(backdrop, 0, 0)
        cr.paint()
        cr.set_source_rgba(*((0.13, 0.13, 0.14, 0.52) if dark else (1, 1, 1, 0.40)))
    else:
        # Nothing to blur: a plain translucent sheet, dense enough to read on.
        cr.set_source_rgba(*((0.15, 0.15, 0.16, 0.88) if dark else (0.95, 0.96, 0.98, 0.88)))
    cr.paint()
    light = cairo.LinearGradient(x, y, x, y + h)
    light.add_color_stop_rgba(0, 1, 1, 1, 0.13 if dark else 0.35)
    light.add_color_stop_rgba(0.28, 1, 1, 1, 0.02 if dark else 0.08)
    light.add_color_stop_rgba(1, 1, 1, 1, 0)
    cr.set_source(light)
    cr.paint()
    cr.restore()
    _rim(cr, x, y, w, h, radius,
         ((0, 0.62), (0.35, 0.20), (0.7, 0.14), (1, 0.38)) if dark
         else ((0, 1.0), (0.4, 0.65), (1, 0.9)))
    if not dark:
        rounded_rect(cr, x - 0.5, y - 0.5, w + 1, h + 1, radius + 0.5)
        cr.set_source_rgba(0, 0, 0, 0.10)
        cr.set_line_width(1)
        cr.stroke()


def paint_inset(
    cr: cairo.Context, x: float, y: float, w: float, h: float, radius: float,
    *, dark: bool, lift: float = 1.0,
) -> None:
    """A second, brighter sheet of glass resting on the panel."""
    body = cairo.LinearGradient(x, y, x, y + h)
    body.add_color_stop_rgba(0, 1, 1, 1, (0.115 if dark else 0.50) * lift)
    body.add_color_stop_rgba(1, 1, 1, 1, (0.055 if dark else 0.34) * lift)
    rounded_rect(cr, x, y, w, h, radius)
    cr.set_source(body)
    cr.fill()
    _rim(cr, x, y, w, h, radius,
         ((0, 0.30), (0.4, 0.09), (1, 0.18)) if dark else ((0, 0.95), (0.5, 0.45), (1, 0.75)))
