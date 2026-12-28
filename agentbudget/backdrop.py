"""Picture of the desktop underneath our window, for the glass to blur.

On a composited X11 session every window keeps its own pixels, so the wallpaper
and the windows below ours can be stacked without ever photographing ourselves.
Pictures stay in memory. Other sessions return None and get a plain sheet.

Windows are read through Xlib, not GDK: gdk_pixbuf_get_from_window can fail a
cairo assertion, which aborts the whole process and cannot be caught.
"""

from __future__ import annotations

import ctypes
import ctypes.util
import re
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator, List, Optional, Tuple

import cairo
import gi

gi.require_version("Gdk", "3.0")
gi.require_version("GdkPixbuf", "2.0")
from gi.repository import Gdk, GdkPixbuf, Gio  # noqa: E402

try:
    gi.require_version("GdkX11", "3.0")
    from gi.repository import GdkX11
except (ImportError, ValueError):
    GdkX11 = None

_ALL_DESKTOPS = 0xFFFFFFFF
_ALL_PLANES = ctypes.c_ulong(-1).value
_Z_PIXMAP = 2

Area = Tuple[int, int, int, int]  # x, y, width, height in root pixels


def _overlap(a: Area, b: Area) -> Optional[Area]:
    x, y = max(a[0], b[0]), max(a[1], b[1])
    right, bottom = min(a[0] + a[2], b[0] + b[2]), min(a[1] + a[3], b[1] + b[3])
    return (x, y, right - x, bottom - y) if right > x and bottom > y else None


class _XImage(ctypes.Structure):
    _fields_ = [
        ("width", ctypes.c_int), ("height", ctypes.c_int), ("xoffset", ctypes.c_int),
        ("format", ctypes.c_int), ("data", ctypes.c_void_p), ("byte_order", ctypes.c_int),
        ("bitmap_unit", ctypes.c_int), ("bitmap_bit_order", ctypes.c_int),
        ("bitmap_pad", ctypes.c_int), ("depth", ctypes.c_int),
        ("bytes_per_line", ctypes.c_int), ("bits_per_pixel", ctypes.c_int),
    ]  # the remaining fields are not read here


_ErrorHandler = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p)


@_ErrorHandler
def _ignore_error(_display, _event) -> int:
    """A window may close at any moment; the failed call then returns nothing."""
    return 0


class _Desktop:
    """Window stack and window pixels over a private X connection."""

    def __init__(self) -> None:
        x = ctypes.CDLL(ctypes.util.find_library("X11") or "libX11.so.6")
        ptr, xid, num = ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int
        for name, result, arguments in (
            ("XOpenDisplay", ptr, [ctypes.c_char_p]),
            ("XDefaultRootWindow", xid, [ptr]),
            ("XInternAtom", xid, [ptr, ctypes.c_char_p, num]),
            ("XFree", num, [ptr]),
            ("XSync", num, [ptr, num]),
            ("XSetErrorHandler", ptr, [ptr]),
            ("XGetWindowProperty", num, [
                ptr, xid, xid, ctypes.c_long, ctypes.c_long, num, xid, ptr, ptr, ptr, ptr, ptr,
            ]),
            ("XGetGeometry", num, [ptr, xid, ptr, ptr, ptr, ptr, ptr, ptr, ptr]),
            ("XTranslateCoordinates", num, [ptr, xid, xid, num, num, ptr, ptr, ptr]),
            ("XGetImage", ctypes.POINTER(_XImage), [
                ptr, xid, num, num, ctypes.c_uint, ctypes.c_uint, xid, num,
            ]),
            ("XDestroyImage", num, [ctypes.POINTER(_XImage)]),
        ):
            call = getattr(x, name)
            call.restype, call.argtypes = result, arguments
        self._x = x
        self._display = x.XOpenDisplay(None)
        if not self._display:
            raise OSError("no X display")
        self._root = x.XDefaultRootWindow(self._display)

    @contextmanager
    def quiet(self) -> Iterator[None]:
        """Swallow X errors inside the block, then give GDK its handler back."""
        previous = self._x.XSetErrorHandler(ctypes.cast(_ignore_error, ctypes.c_void_p))
        try:
            yield
            self._x.XSync(self._display, 0)
        finally:
            self._x.XSetErrorHandler(previous)

    def _atom(self, name: str) -> int:
        return self._x.XInternAtom(self._display, name.encode(), 0)

    def _property(self, window: int, name: str) -> List[int]:
        """A 32-bit list property, or nothing when it is absent."""
        kind, bits = ctypes.c_ulong(), ctypes.c_int()
        count, after = ctypes.c_ulong(), ctypes.c_ulong()
        data = ctypes.c_void_p()
        self._x.XGetWindowProperty(
            self._display, window, self._atom(name), 0, 4096, 0, 0,
            ctypes.byref(kind), ctypes.byref(bits), ctypes.byref(count),
            ctypes.byref(after), ctypes.byref(data),
        )
        if not data.value:
            return []
        try:
            if bits.value != 32:
                return []
            values = ctypes.cast(data, ctypes.POINTER(ctypes.c_ulong))
            return [values[i] for i in range(count.value)]
        finally:
            self._x.XFree(data)

    def _geometry(self, window: int) -> Optional[Area]:
        root, child = ctypes.c_ulong(), ctypes.c_ulong()
        x, y = ctypes.c_int(), ctypes.c_int()
        width, height, border, depth = (ctypes.c_uint() for _ in range(4))
        ref = ctypes.byref
        if not self._x.XGetGeometry(
            self._display, window, ref(root), ref(x), ref(y),
            ref(width), ref(height), ref(border), ref(depth),
        ) or not self._x.XTranslateCoordinates(
            self._display, window, self._root, 0, 0, ref(x), ref(y), ref(child),
        ):
            return None
        return x.value, y.value, width.value, height.value

    def _pixels(self, window: int, x: int, y: int, width: int, height: int):
        image = self._x.XGetImage(
            self._display, window, x, y, width, height, _ALL_PLANES, _Z_PIXMAP,
        )
        if not image:
            return None
        try:
            info = image.contents
            if info.bits_per_pixel != 32 or info.depth not in (24, 32):
                return None
            data = bytearray(ctypes.string_at(info.data, info.bytes_per_line * height))
            kind = cairo.FORMAT_ARGB32 if info.depth == 32 else cairo.FORMAT_RGB24
            return cairo.ImageSurface.create_for_data(data, kind, width, height, info.bytes_per_line)
        finally:
            self._x.XDestroyImage(image)

    def below(self, own: int, area: Area) -> list:
        """(pixels, x, y) of the windows under ``own`` in ``area``, topmost first."""
        stack = self._property(self._root, "_NET_CLIENT_LIST_STACKING")
        if own in stack:
            stack = stack[:stack.index(own)]
        current = self._property(self._root, "_NET_CURRENT_DESKTOP")[:1]
        hidden = self._atom("_NET_WM_STATE_HIDDEN")
        screen = self._geometry(self._root)
        area = screen and _overlap(area, screen)
        found = []
        for window in reversed(stack if area else []):
            desktop = self._property(window, "_NET_WM_DESKTOP")[:1]
            if current and desktop and desktop != current and desktop != [_ALL_DESKTOPS]:
                continue
            place = self._geometry(window)
            part = place and _overlap(place, area)
            if not part or hidden in self._property(window, "_NET_WM_STATE"):
                continue
            pixels = self._pixels(window, part[0] - place[0], part[1] - place[1], part[2], part[3])
            if pixels is None:
                continue
            found.append((pixels, part[0], part[1]))
            if part == area and pixels.get_format() == cairo.FORMAT_RGB24:
                break  # nothing further down can show through
        return found


class Wallpaper:
    """GNOME background, scaled once per monitor size."""

    def __init__(self) -> None:
        self._settings = None
        self._scheme = None
        source = Gio.SettingsSchemaSource.get_default()
        if source and source.lookup("org.gnome.desktop.background", True):
            self._settings = Gio.Settings.new("org.gnome.desktop.background")
        interface = source and source.lookup("org.gnome.desktop.interface", True)
        if interface and interface.has_key("color-scheme"):
            self._scheme = Gio.Settings.new("org.gnome.desktop.interface")
        self._cache = {}

    def _path(self) -> str:
        if self._settings is None or self._settings.get_string("picture-options") == "none":
            return ""
        uri = ""
        if self._scheme is not None and self._scheme.get_string("color-scheme") == "prefer-dark":
            if "picture-uri-dark" in self._settings.list_keys():
                uri = self._settings.get_string("picture-uri-dark")
        path = Gio.File.new_for_uri(uri or self._settings.get_string("picture-uri")).get_path() or ""
        if path.endswith(".xml"):
            # A slideshow: any of its pictures is close enough once blurred.
            try:
                found = re.search(r"<(?:file|from|size[^>]*)>\s*(/[^<]+?)\s*<", Path(path).read_text("utf-8"))
            except (OSError, UnicodeDecodeError):
                found = None
            path = found.group(1) if found else ""
        return path

    def _picture(self, width: int, height: int):
        path = self._path()
        key = (path, width, height)
        if key not in self._cache:
            picture = None
            if path:
                try:
                    full = GdkPixbuf.Pixbuf.new_from_file(path)
                    ratio = max(width / full.get_width(), height / full.get_height())
                    # Quarter size is plenty under a blur.
                    picture = full.scale_simple(
                        max(1, round(full.get_width() * ratio / 4)),
                        max(1, round(full.get_height() * ratio / 4)),
                        GdkPixbuf.InterpType.BILINEAR,
                    )
                except Exception:  # unreadable or unsupported picture format
                    picture = None
            self._cache = {k: v for k, v in self._cache.items() if k[0] == path}
            self._cache[key] = picture
        return self._cache[key]

    def paint(self, cr: cairo.Context, monitor) -> None:
        """Fill one monitor, in root coordinates, the way "zoom" does."""
        cr.save()
        cr.rectangle(monitor.x, monitor.y, monitor.width, monitor.height)
        cr.clip()
        color = Gdk.RGBA(0, 0, 0, 1)
        if self._settings is not None:
            color.parse(self._settings.get_string("primary-color"))
        cr.set_source_rgb(color.red, color.green, color.blue)
        cr.paint()
        picture = self._picture(monitor.width, monitor.height)
        if picture is not None:
            cr.translate(
                monitor.x + (monitor.width - picture.get_width() * 4) / 2,
                monitor.y + (monitor.height - picture.get_height() * 4) / 2,
            )
            cr.scale(4, 4)
            Gdk.cairo_set_source_pixbuf(cr, picture, 0, 0)
            cr.paint()
        cr.restore()


class Backdrop:
    def __init__(self) -> None:
        self._wallpaper = Wallpaper()
        self._desktop: Optional[_Desktop] = None
        if GdkX11 is not None and isinstance(Gdk.Display.get_default(), GdkX11.X11Display):
            try:
                self._desktop = _Desktop()
            except (OSError, AttributeError):
                pass

    def sample(self, window) -> Optional[cairo.ImageSurface]:
        """What the user would see in ``window``'s rectangle without it."""
        if self._desktop is None or not window.get_screen().is_composited():
            return None
        scale = window.get_scale_factor()
        origin = window.get_origin()
        x, y = origin[-2] * scale, origin[-1] * scale
        width, height = window.get_width() * scale, window.get_height() * scale
        with self._desktop.quiet():
            layers = self._desktop.below(window.get_xid(), (x, y, width, height))

        out = cairo.ImageSurface(cairo.FORMAT_ARGB32, width, height)
        cr = cairo.Context(out)
        cr.translate(-x, -y)
        cr.save()
        cr.scale(scale, scale)
        display = window.get_display()
        for index in range(display.get_n_monitors()):
            self._wallpaper.paint(cr, display.get_monitor(index).get_geometry())
        cr.restore()
        for pixels, left, top in reversed(layers):
            cr.set_source_surface(pixels, left, top)
            cr.paint()
        return out
