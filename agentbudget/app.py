"""AgentBudget: floating window or GNOME top-bar quota figures."""

from __future__ import annotations

import threading
import zlib
from dataclasses import replace
from datetime import datetime
from typing import Optional

import cairo
import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, GLib, GObject, Gtk  # noqa: E402

from . import __app_name__, __version__
from .backdrop import Backdrop
from .card import WIDTH, CardView, Row, card_height, hit, paint_card
from .fetch import Snapshot, failed_snapshot, fetch_snapshot, preserve_last_good
from .glass import frost
from .indicator import PanelIndicator
from .settings import (
    DISPLAY_MODE_LABELS,
    DISPLAY_MODES,
    PROVIDERS,
    REFRESH_MAX,
    REFRESH_MIN,
    SCALE_MAX,
    SCALE_MIN,
    SIZE_PRESETS,
    THEME_PRESETS,
    Settings,
    load_settings,
    save_settings,
)

_BACKDROP_SEC = 2  # how often the glass looks for changes behind it
_MOVE_MS = 80  # and at most this often while the window is dragged


def _usage_tone(percent: Optional[float], warning: float, critical: float) -> str:
    if percent is None:
        return "ok"
    if percent >= critical:
        return "critical"
    if percent >= warning:
        return "warn"
    return "ok"


def _worse_tone(*tones: str) -> str:
    rank = {"ok": 0, "warn": 1, "critical": 2}
    return max(tones, key=lambda tone: rank.get(tone, 0), default="ok")


def build_rows(settings: Settings, snap: Optional[Snapshot]) -> list:
    """One row per tracked provider, in display order."""
    rows = []
    for provider in settings.tracked():
        reading = snap.get(provider.key) if snap else None
        if reading is None:
            rows.append(Row(provider.key, provider.name, provider.kind, loading=True))
            continue
        percent = reading.percent if reading.ok else None
        rows.append(Row(
            provider.key, provider.name, provider.kind,
            percent=percent,
            reset_at=reading.reset_at,
            error=None if reading.ok else reading.error or "暂时没有数据",
            stale=reading.stale,
            tone=_usage_tone(percent, *settings.thresholds(provider.key)),
        ))
    return rows


class SettingsDialog(Gtk.Dialog):
    def __init__(self, parent: Gtk.Window, settings: Settings) -> None:
        super().__init__(title="设置", transient_for=parent, modal=True, flags=0)
        self.add_buttons(
            "取消", Gtk.ResponseType.CANCEL,
            "确定", Gtk.ResponseType.OK,
        )
        self.set_default_response(Gtk.ResponseType.OK)
        self.set_resizable(False)

        box = self.get_content_area()
        box.set_border_width(14)
        box.set_spacing(10)
        grid = Gtk.Grid(column_spacing=12, row_spacing=10)
        box.add(grid)

        grid.attach(Gtk.Label(label="卡片大小", xalign=0), 0, 0, 1, 1)
        self.size_combo = Gtk.ComboBoxText()
        for key in ("small", "medium", "large", "xlarge"):
            self.size_combo.append(key, SIZE_PRESETS[key][1])
        self.size_combo.set_active_id(settings.size_preset)
        grid.attach(self.size_combo, 1, 0, 1, 1)

        grid.attach(Gtk.Label(label="界面缩放", xalign=0), 0, 1, 1, 1)
        scale_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.scale_adj = Gtk.Adjustment(
            value=settings.ui_scale,
            lower=SCALE_MIN,
            upper=SCALE_MAX,
            step_increment=0.05,
            page_increment=0.25,
        )
        self.scale_spin = Gtk.SpinButton(adjustment=self.scale_adj, digits=2)
        self.scale_spin.set_width_chars(5)
        self.scale_label = Gtk.Label(xalign=0)
        self.scale_adj.connect("value-changed", self._on_scale_changed)
        scale_box.pack_start(self.scale_spin, False, False, 0)
        scale_box.pack_start(self.scale_label, False, False, 0)
        grid.attach(scale_box, 1, 1, 1, 1)
        self._on_scale_changed(self.scale_adj)

        grid.attach(Gtk.Label(label="刷新间隔", xalign=0), 0, 2, 1, 1)
        refresh_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.refresh_adj = Gtk.Adjustment(
            value=settings.refresh_sec,
            lower=REFRESH_MIN,
            upper=REFRESH_MAX,
            step_increment=10,
            page_increment=30,
        )
        self.refresh_spin = Gtk.SpinButton(adjustment=self.refresh_adj, digits=0)
        self.refresh_spin.set_width_chars(5)
        refresh_box.pack_start(self.refresh_spin, False, False, 0)
        refresh_box.pack_start(Gtk.Label(label="秒", xalign=0), False, False, 0)
        grid.attach(refresh_box, 1, 2, 1, 1)

        grid.attach(Gtk.Label(label="外观", xalign=0), 0, 3, 1, 1)
        self.theme_combo = Gtk.ComboBoxText()
        for key in ("light", "dark"):
            self.theme_combo.append(key, THEME_PRESETS[key])
        self.theme_combo.set_active_id(settings.theme)
        grid.attach(self.theme_combo, 1, 3, 1, 1)

        meters = Gtk.Grid(column_spacing=12, row_spacing=8)
        for column, title in enumerate(("跟踪订阅", "警告 %", "严重 %")):
            head = Gtk.Label(label=title, xalign=0)
            head.get_style_context().add_class("dim-label")
            meters.attach(head, column, 0, 1, 1)
        self.meters = {}
        for row, provider in enumerate(PROVIDERS, start=1):
            check = Gtk.CheckButton(label=provider.name)
            check.set_active(settings.is_tracked(provider.key))
            meters.attach(check, 0, row, 1, 1)
            warning, critical = settings.thresholds(provider.key)
            spins = (
                self._percent_spin(meters, 1, row, warning),
                self._percent_spin(meters, 2, row, critical),
            )
            for spin in spins:
                check.bind_property("active", spin, "sensitive", GObject.BindingFlags.SYNC_CREATE)
            self.meters[provider.key] = (check, *spins)
        box.add(Gtk.Separator())
        box.add(meters)

        hint = Gtk.Label(
            label="取消勾选后不再显示，也不会读取它的登录态或发送请求。\n阈值按已用比例判断。",
            xalign=0,
        )
        hint.set_line_wrap(True)
        hint.get_style_context().add_class("dim-label")
        box.add(hint)
        self.show_all()

    def _percent_spin(self, grid: Gtk.Grid, column: int, row: int, value: float) -> Gtk.SpinButton:
        adj = Gtk.Adjustment(
            value=value, lower=0, upper=100, step_increment=1, page_increment=5,
        )
        spin = Gtk.SpinButton(adjustment=adj, digits=0)
        spin.set_width_chars(4)
        grid.attach(spin, column, row, 1, 1)
        return spin

    def _on_scale_changed(self, adj: Gtk.Adjustment) -> None:
        self.scale_label.set_text(f"{adj.get_value() * 100:.0f}%")

    def result_settings(self, base: Settings) -> Settings:
        chosen = replace(
            base,
            size_preset=self.size_combo.get_active_id() or base.size_preset,
            ui_scale=self.scale_spin.get_value(),
            refresh_sec=self.refresh_spin.get_value(),
            theme=self.theme_combo.get_active_id() or base.theme,
        )
        for key, (check, warning, critical) in self.meters.items():
            chosen.set_tracked(key, check.get_active())
            setattr(chosen, f"{key}_warning", warning.get_value())
            setattr(chosen, f"{key}_critical", critical.get_value())
        return chosen.clamp()


def _build_menu(app: "LedgerApp", *, show_always_on_top: bool) -> Gtk.Menu:
    menu = Gtk.Menu()
    group = None
    for mode in DISPLAY_MODES:
        item = Gtk.RadioMenuItem.new_with_label(group, DISPLAY_MODE_LABELS[mode])
        group = item.get_group()
        item.set_active(app.settings.display_mode == mode)
        item.connect("toggled", app._on_mode_item, mode)
        menu.append(item)
        app._mode_items.append((mode, item))

    menu.append(Gtk.SeparatorMenuItem())
    for provider in PROVIDERS:
        item = Gtk.CheckMenuItem(label=f"跟踪 {provider.name}")
        item.set_active(app.settings.is_tracked(provider.key))
        item.connect("toggled", app._on_track_item, provider.key)
        menu.append(item)
        app._track_items.append((provider.key, item))

    if show_always_on_top:
        menu.append(Gtk.SeparatorMenuItem())
        item_top = Gtk.CheckMenuItem(label="始终置顶")
        item_top.set_active(app.settings.always_on_top)
        item_top.connect("toggled", app._on_toggle_top)
        menu.append(item_top)
        app._item_top = item_top

    menu.append(Gtk.SeparatorMenuItem())
    item_refresh = Gtk.MenuItem(label="立即刷新")
    item_refresh.connect("activate", lambda *_: app.refresh_now())
    menu.append(item_refresh)
    item_settings = Gtk.MenuItem(label="设置…")
    item_settings.connect("activate", lambda *_: app.open_settings())
    menu.append(item_settings)

    menu.append(Gtk.SeparatorMenuItem())
    item_about = Gtk.MenuItem(label=f"关于 {__app_name__} {__version__}")
    item_about.connect("activate", lambda *_: app.show_about())
    menu.append(item_about)
    item_quit = Gtk.MenuItem(label="退出")
    item_quit.connect("activate", lambda *_: app.quit())
    menu.append(item_quit)
    menu.show_all()
    return menu


class LedgerWindow(Gtk.Window):
    def __init__(self, app: "LedgerApp") -> None:
        super().__init__(title=__app_name__)
        self.app = app
        self._hover: Optional[str] = None
        self._pressed: Optional[str] = None
        self._drag = None  # pointer and window origin while moving
        self._behind = Backdrop()
        self._glass: Optional[cairo.ImageSurface] = None
        self._glass_key = None
        self._glass_queued = False

        self.set_resizable(False)
        self.set_decorated(False)
        self.set_keep_above(app.settings.always_on_top)
        self.set_skip_taskbar_hint(False)
        self.set_skip_pager_hint(True)
        self.set_type_hint(Gdk.WindowTypeHint.UTILITY)
        self.set_app_paintable(True)
        visual = self.get_screen().get_rgba_visual()
        if visual is not None:
            self.set_visual(visual)

        self.drawing = Gtk.DrawingArea()
        self.drawing.set_app_paintable(True)
        self.drawing.connect("draw", self._on_draw)
        self.drawing.set_can_focus(True)
        self.drawing.connect("key-press-event", self._on_key_press)
        self.add(self.drawing)

        self.add_events(
            Gdk.EventMask.BUTTON_PRESS_MASK
            | Gdk.EventMask.BUTTON_RELEASE_MASK
            | Gdk.EventMask.POINTER_MOTION_MASK
            | Gdk.EventMask.LEAVE_NOTIFY_MASK
        )
        self.connect("button-press-event", self._on_button_press)
        self.connect("button-release-event", self._on_button_release)
        self.connect("motion-notify-event", self._on_motion)
        self.connect("leave-notify-event", self._on_leave)
        self.connect("configure-event", self._on_configure)
        self.connect("map-event", self._on_configure)
        self.connect("delete-event", lambda *_: app.quit() or True)

        self.menu = _build_menu(app, show_always_on_top=True)
        GLib.timeout_add_seconds(_BACKDROP_SEC, self._watch_behind)

    def _pixel_size(self) -> tuple:
        scale = self.app.settings.pixel_scale
        height = card_height(len(self.app.settings.tracked()))
        return round(WIDTH * scale), round(height * scale)

    def apply_geometry(self) -> None:
        """Fit the tracked rows, and stay on the monitor when the card grows."""
        width, height = self._pixel_size()
        self.drawing.set_size_request(width, height)
        self.resize(width, height)
        self.set_keep_above(self.app.settings.always_on_top)
        gdk = self.get_window()
        if gdk is not None and self.get_visible():
            area = self.get_display().get_monitor_at_window(gdk).get_workarea()
            x, y = self.get_position()
            lowest = max(area.y, area.y + area.height - height)
            if y > lowest:
                self.move(x, lowest)
        self.redraw()

    def place_default(self) -> None:
        display = self.get_display()
        monitor = display.get_primary_monitor() or display.get_monitor(0)
        if monitor is None:
            return
        area = monitor.get_workarea()
        width, height = self._pixel_size()
        self.move(area.x + area.width - width - 24, area.y + area.height - height - 24)

    def redraw(self) -> None:
        self.drawing.queue_draw()

    # -- glass

    def _watch_behind(self) -> bool:
        if self.get_visible():
            self.refresh_glass()
        return True

    def _on_configure(self, *_args) -> bool:
        if not self._glass_queued:
            self._glass_queued = True
            GLib.timeout_add(_MOVE_MS, self._moved)
        return False

    def _moved(self) -> bool:
        self._glass_queued = False
        self.refresh_glass()
        return False

    def refresh_glass(self) -> None:
        """Blur again only when the picture behind the window really changed."""
        gdk = self.get_window()
        if gdk is None or not gdk.is_viewable():
            return
        try:
            picture = self._behind.sample(gdk)
        except Exception:  # the glass is decoration; a plain sheet still works
            picture = None
        dark = self.app.settings.theme != "light"
        key = None
        if picture is not None:
            picture.flush()
            key = (dark, picture.get_width(), picture.get_height(), zlib.crc32(picture.get_data()))
        if key == self._glass_key:
            return
        self._glass_key = key
        self._glass = frost(picture, dark) if picture is not None else None
        self.redraw()

    # -- input

    def _logical(self, event) -> tuple:
        alloc = self.drawing.get_allocation()
        rows = len(self.app.settings.tracked())
        return (
            event.x * WIDTH / max(1, alloc.width),
            event.y * card_height(rows) / max(1, alloc.height),
        )

    def _button_at(self, event) -> Optional[str]:
        return hit(len(self.app.settings.tracked()), *self._logical(event))

    def _on_button_press(self, _w, event: Gdk.EventButton) -> bool:
        if event.type != Gdk.EventType.BUTTON_PRESS:
            return False
        if event.button == 3:
            self.menu.popup_at_pointer(event)
            return True
        if event.button != 1:
            return False
        self.drawing.grab_focus()
        self._pressed = self._button_at(event)
        if self._pressed is None:
            self._drag = (event.x_root, event.y_root, *self.get_position())
        return True

    def _on_button_release(self, _w, event: Gdk.EventButton) -> bool:
        if event.button != 1:
            return False
        pressed, self._pressed, self._drag = self._pressed, None, None
        if pressed is None or self._button_at(event) != pressed:
            return False
        {
            "close": self.app.quit,
            "refresh": self.app.refresh_now,
            "settings": self.app.open_settings,
        }[pressed]()
        return True

    def _on_key_press(self, _w, event) -> bool:
        if event.keyval == Gdk.KEY_F5:
            self.app.refresh_now()
            return True
        if event.keyval == Gdk.KEY_Menu:
            self.menu.popup_at_widget(self.drawing, Gdk.Gravity.SOUTH_WEST,
                                      Gdk.Gravity.NORTH_WEST, event)
            return True
        return False

    def _set_hover(self, hover: Optional[str]) -> None:
        if hover == self._hover:
            return
        self._hover = hover
        self.redraw()
        if self.get_window():
            self.get_window().set_cursor(Gdk.Cursor.new_from_name(
                self.get_display(), "pointer" if hover else "default"))

    def _on_leave(self, *_args) -> bool:
        self._set_hover(None)
        return False

    def _on_motion(self, _w, event: Gdk.EventMotion) -> bool:
        if self._drag and event.state & Gdk.ModifierType.BUTTON1_MASK:
            from_x, from_y, x, y = self._drag
            self.move(int(x + event.x_root - from_x), int(y + event.y_root - from_y))
            return True
        self._set_hover(self._button_at(event))
        return False

    # -- painting

    def _on_draw(self, widget, cr: cairo.Context) -> bool:
        alloc = widget.get_allocation()
        rows = build_rows(self.app.settings, self.app.snap)
        height = card_height(len(rows))
        if self._glass is not None:
            self._glass.set_device_scale(
                self._glass.get_width() / WIDTH, self._glass.get_height() / height,
            )
        status, status_tone = self.app.status()
        cr.scale(alloc.width / WIDTH, alloc.height / height)
        paint_card(cr, CardView(
            rows,
            dark=self.app.settings.theme != "light",
            status=status,
            status_tone=status_tone,
            hover=self._hover,
            backdrop=self._glass,
        ))
        return True


class LedgerApp:
    def __init__(self) -> None:
        self.settings = load_settings()
        self.snap: Optional[Snapshot] = None
        self.fetching = False
        self.last_updated: Optional[str] = None
        self._tick_id = 0
        self._settings_open = False
        self._item_top: Optional[Gtk.CheckMenuItem] = None
        self._mode_items: list = []
        self._track_items: list = []
        self._placed_window = False

        self._syncing_menu = True  # building the menu must not fire its handlers
        self.window = LedgerWindow(self)
        self._syncing_menu = False
        self.indicator = PanelIndicator(
            on_mode=self.set_mode,
            on_refresh=self.refresh_now,
            on_settings=self.open_settings,
            on_about=self.show_about,
            on_quit=self.quit,
            get_mode=lambda: self.settings.display_mode,
            on_track=self.set_tracked,
            is_tracked=lambda key: self.settings.is_tracked(key),
        )
        self.indicator.start()
        self.refresh_now()
        self._restart_timer()
        GLib.timeout_add_seconds(15, self._clock_tick)
        self.apply_mode()
        GLib.timeout_add(1800, self._ensure_panel)

    # -- what the readouts say

    def _failed(self) -> list:
        """Tracked providers without a fresh answer from the last round."""
        readings = [self.snap.get(p.key) for p in self.settings.tracked()] if self.snap else []
        return [r for r in readings if r is not None and (not r.ok or r.stale)]

    def tone(self) -> str:
        """Panel color follows the most severe tracked provider."""
        tones = [row.tone for row in build_rows(self.settings, self.snap)]
        if any(not reading.ok for reading in self._failed()):
            tones.append("warn")
        return _worse_tone(*tones)

    def status(self) -> tuple:
        tracked = self.settings.tracked()
        if not tracked:
            return "未在跟踪", "warn"
        if self.fetching:
            return "正在同步", "ok"
        failed = len(self._failed())
        if failed:
            text = "刷新失败" if failed == len(tracked) else "部分刷新失败"
            if self.last_updated:
                text += f" · 上次 {self.last_updated}"
            return text, "warn"
        return (f"更新于 {self.last_updated}" if self.last_updated else "等待同步"), "ok"

    def _push_panel(self) -> None:
        figures = []
        for provider in self.settings.tracked():
            reading = self.snap.get(provider.key) if self.snap else None
            shown = reading is not None and reading.ok
            figures.append((provider.letter, reading.percent if shown else None, shown and reading.stale))
        self.indicator.set_figures(figures, tone=self.tone())

    # -- display mode

    def apply_mode(self) -> None:
        self._sync_menu()
        self._push_panel()
        if self.settings.display_mode == "panel":
            self.window.hide()
            self.indicator.set_visible(True)
            return
        self.indicator.set_visible(False)
        self.window.apply_geometry()
        if not self._placed_window:
            self.window.place_default()
            self._placed_window = True
        self.window.show_all()

    def _ensure_panel(self) -> bool:
        """Without a top bar host the app would be running but invisible."""
        if self.settings.display_mode == "panel" and not self.indicator.available:
            self.settings.display_mode = "window"
            self.apply_mode()
            self._warn_no_panel()
        return False

    def _warn_no_panel(self) -> None:
        dialog = Gtk.MessageDialog(
            transient_for=self.window,
            flags=0,
            message_type=Gtk.MessageType.WARNING,
            buttons=Gtk.ButtonsType.OK,
            text="顶栏不可用",
        )
        dialog.format_secondary_text(
            "GNOME 顶栏没有 StatusNotifier 宿主。\n"
            "Ubuntu 请确认已启用 AppIndicator 扩展，然后重新选择「顶栏」。"
        )
        dialog.run()
        dialog.destroy()

    def set_mode(self, mode: str) -> None:
        if mode not in DISPLAY_MODES or mode == self.settings.display_mode:
            return
        if mode == "panel" and not self.indicator.available:
            self._sync_menu()
            self._warn_no_panel()
            return
        self.settings.display_mode = mode
        save_settings(self.settings)
        self.apply_mode()

    # -- menus

    def _on_mode_item(self, item: Gtk.RadioMenuItem, mode: str) -> None:
        if not self._syncing_menu and item.get_active():
            self.set_mode(mode)

    def _on_track_item(self, item: Gtk.CheckMenuItem, key: str) -> None:
        if not self._syncing_menu:
            self.set_tracked(key, item.get_active())

    def _on_toggle_top(self, item: Gtk.CheckMenuItem) -> None:
        if self._syncing_menu:
            return
        self.settings.always_on_top = item.get_active()
        save_settings(self.settings)
        self.window.set_keep_above(self.settings.always_on_top)

    def _sync_menu(self) -> None:
        self._syncing_menu = True
        try:
            for mode, item in self._mode_items:
                item.set_active(mode == self.settings.display_mode)
            for key, item in self._track_items:
                item.set_active(self.settings.is_tracked(key))
            if self._item_top is not None:
                self._item_top.set_active(self.settings.always_on_top)
        finally:
            self._syncing_menu = False
        self.indicator.sync_menu()

    # -- settings

    def set_tracked(self, key: str, tracked: bool) -> None:
        if self.settings.is_tracked(key) != tracked:
            changed = replace(self.settings)
            changed.set_tracked(key, tracked)
            self.apply_settings(changed)

    def apply_settings(self, settings: Settings) -> None:
        self.settings = settings.clamp()
        save_settings(self.settings)
        self._drop_untracked()
        self._restart_timer()
        self.apply_mode()
        self.window.refresh_glass()
        if self._missing():
            self.refresh_now()

    def _drop_untracked(self) -> None:
        """Forget a provider once it is off, so turning it on reads anew."""
        if self.snap is not None:
            self.snap = Snapshot({
                key: reading for key, reading in self.snap.readings.items()
                if self.settings.is_tracked(key)
            })

    def _missing(self) -> bool:
        return any(self.snap is None or self.snap.get(p.key) is None for p in self.settings.tracked())

    def open_settings(self) -> None:
        if self._settings_open:
            return
        self._settings_open = True
        dialog = SettingsDialog(self.window, self.settings)
        try:
            if dialog.run() == Gtk.ResponseType.OK:
                self.apply_settings(dialog.result_settings(self.settings))
        finally:
            dialog.destroy()
            self._settings_open = False

    def show_about(self) -> None:
        dialog = Gtk.MessageDialog(
            transient_for=self.window,
            flags=0,
            message_type=Gtk.MessageType.INFO,
            buttons=Gtk.ButtonsType.OK,
            text=f"{__app_name__} {__version__}",
        )
        dialog.format_secondary_text(
            "本机额度。登录态与用量只留在这台电脑上，不经过第三方服务器。\n"
            "窗口圆环是剩余比例，顶栏 C、A、G 是已用比例。\n"
            "左键拖动，右键打开菜单并勾选要跟踪的订阅。"
        )
        dialog.run()
        dialog.destroy()

    # -- refresh

    def refresh_now(self) -> None:
        asked = tuple(p.key for p in self.settings.tracked())
        if self.fetching or not asked:
            return
        self.fetching = True
        self.window.redraw()

        def work() -> None:
            try:
                snap = fetch_snapshot(asked)
            except Exception as err:  # never leave the card stuck on "syncing"
                snap = failed_snapshot(asked, f"读取用量失败（{type(err).__name__}）")
            GLib.idle_add(self._on_snapshot, snap)

        threading.Thread(target=work, daemon=True).start()

    def _on_snapshot(self, snap: Snapshot) -> bool:
        self.snap = preserve_last_good(snap, self.snap)
        self._drop_untracked()
        self.fetching = False
        if any(reading.ok and not reading.stale for reading in self.snap.readings.values()):
            self.last_updated = datetime.now().strftime("%H:%M")
        self._push_panel()
        self.window.redraw()
        if self._missing():  # a provider was switched on while this was running
            self.refresh_now()
        return False

    def _restart_timer(self) -> None:
        if self._tick_id:
            GLib.source_remove(self._tick_id)
        self._tick_id = GLib.timeout_add(self.settings.refresh_ms, self._tick)

    def _tick(self) -> bool:
        self.refresh_now()
        return True

    def _clock_tick(self) -> bool:
        if self.settings.display_mode == "window":
            self.window.redraw()
        return True

    def quit(self) -> None:
        self.indicator.stop()
        Gtk.main_quit()


def run() -> None:
    from pathlib import Path

    GLib.set_prgname("agentbudget")
    icon_png = Path(__file__).resolve().parents[1] / "data" / "icons" / "agentbudget.png"
    if icon_png.is_file():
        Gtk.Window.set_default_icon_from_file(str(icon_png))
    else:
        Gtk.Window.set_default_icon_name("agentbudget")
    LedgerApp()
    Gtk.main()
