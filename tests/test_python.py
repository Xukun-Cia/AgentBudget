#!/usr/bin/env python3
"""Checks for the desktop side: formats, settings, readings, and painting."""

from datetime import datetime, timedelta, timezone
from pathlib import Path
import json
import os
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import cairo  # noqa: E402

from agentbudget import app as app_module, fetch, settings as settings_module  # noqa: E402
from agentbudget.app import LedgerApp, _usage_tone, _worse_tone, build_rows  # noqa: E402
from agentbudget.card import WIDTH, CardView, buttons, card_height, hit, paint_card, whole_remaining  # noqa: E402
from agentbudget.fetch import Reading, Snapshot, preserve_last_good, snapshot_from_dict  # noqa: E402
from agentbudget.fmt import fmt_left, fmt_pct, fmt_when  # noqa: E402
from agentbudget.glass import frost  # noqa: E402
from agentbudget.indicator import PanelIndicator, _icon_pixmap, label_guide, panel_label  # noqa: E402
from agentbudget.settings import Settings, settings_from_mapping  # noqa: E402

# -- formats: no decimals, halves round up
assert fmt_pct(34.22) == "34%"
assert fmt_pct(13.5) == "14%"
assert fmt_pct(0) == "0%"
assert fmt_pct(None) == "—"

clock = datetime(2026, 12, 5, 8, 0, tzinfo=timezone(timedelta(hours=8)))
assert fmt_left("2026-12-11T07:00:00+08:00", clock) == "5 天 23 时"
assert fmt_left("2026-12-05T10:30:00+08:00", clock) == "2 时 30 分"
assert fmt_left("2026-12-05T08:20:00+08:00", clock) == "20 分"
assert fmt_left("2026-12-05T08:00:30+08:00", clock) == "不到 1 分"
assert fmt_left("2026-12-05T07:00:00+08:00", clock) == "已过重置点"
assert fmt_left(None, clock) == ""
# Google sends any number of fraction digits; older Pythons reject most of them.
assert fmt_left("2026-12-05T00:20:00.123456789Z", clock) == "20 分"
assert fmt_left("2026-12-05T00:20:00.5Z", clock) == "20 分"
when = datetime(2026, 12, 11, 7, 5).astimezone()
assert fmt_when(when.isoformat()) == "12/11 周五 07:05"

assert whole_remaining(37.5) == 62, "must add up with the 38% shown as used"
assert whole_remaining(140) == 0 and whole_remaining(None) is None

# -- top bar
assert panel_label([("C", 34.22, False), ("A", 12.4, False), ("G", 4, False)]) == " C 34%  ·  A 12%  ·  G 4%"
assert panel_label([("C", None, False), ("G", 8, True)]) == " C —  ·  G ~8%"
assert panel_label([]) == " 未跟踪"
assert label_guide([("C", 3, False), ("G", 8, False)]) == " C ~100%  ·  G ~100%"

# The shell must get the drawn ring, and its color must follow the tone.
bar = PanelIndicator(**dict.fromkeys(
    ("on_mode", "on_refresh", "on_settings", "on_about", "on_quit", "get_mode", "on_track", "is_tracked")))
assert bar._sni_get(None, None, None, None, "IconName").unpack() == ""


def lit_pixel(tone):
    size, _height, data = _icon_pixmap(tone)
    at = (size // 2 * size + size - 6) * 4  # right side of the ring
    return tuple(data[at:at + 4])


assert lit_pixel("ok")[0] == 255 and lit_pixel("ok")[2] > lit_pixel("ok")[1]
assert lit_pixel("critical")[1] > lit_pixel("critical")[2]
bar.set_figures([("C", 99, False)], tone="critical")
assert bar._sni_get(None, None, None, None, "IconPixmap").unpack()[0][2] == list(_icon_pixmap("critical")[2])

assert _usage_tone(79, 80, 95) == "ok"
assert _usage_tone(80, 80, 95) == "warn"
assert _usage_tone(95, 80, 95) == "critical"
assert _usage_tone(None, 80, 95) == "ok"
assert _worse_tone("critical", "warn") == "critical" and _worse_tone() == "ok"

# -- settings
assert [p.key for p in settings_from_mapping({}).tracked()] == ["cursor", "antigravity", "gpt"]
picked = settings_from_mapping({"antigravity_tracked": False})
assert [p.key for p in picked.tracked()] == ["cursor", "gpt"]
legacy = settings_from_mapping({"warning_threshold": 70, "critical_threshold": 90})
assert legacy.thresholds("cursor") == legacy.thresholds("gpt") == (70, 90)
mixed = settings_from_mapping({
    "warning_threshold": 70, "critical_threshold": 90,
    "codex_warning": 40, "codex_critical": 60, "grok_warning": 15, "grok_critical": 25,
})
assert mixed.thresholds("gpt") == (40, 60) and mixed.thresholds("antigravity") == (15, 25)
assert Settings(cursor_warning=90, cursor_critical=10).clamp().cursor_critical == 90
assert settings_from_mapping({"refresh_sec": float("nan")}).refresh_sec == 60

scratch = Path(tempfile.mkdtemp())
settings_module.CONFIG_DIR = scratch
settings_module.CONFIG_PATH = scratch / "config.json"
settings_module.LEGACY_CONFIG_PATH = scratch / "none.json"
settings_module.save_settings(picked)
assert settings_module.load_settings() == picked
assert [p.name for p in scratch.iterdir()] == ["config.json"]
assert (scratch / "config.json").stat().st_mode & 0o777 == 0o600

# -- readings
now = datetime.now(timezone.utc)
good = snapshot_from_dict({
    "ok": True, "apiPercent": 34.22, "cycleEnd": "2026-10-04T14:06:00+08:00",
    "cursorFetchedAt": now.isoformat(),
    "agyOk": True, "agyPercent": 12, "agyFetchedAt": now.isoformat(),
    "gptOk": True, "gptPercent": 39, "gptFetchedAt": (now - timedelta(hours=1)).isoformat(),
})
assert [good.get(k).percent for k in ("cursor", "antigravity", "gpt")] == [34.22, 12, 39]
assert snapshot_from_dict({"ok": True, "apiPercent": 1}, ["cursor"]).get("gpt") is None
down = fetch.failed_snapshot(["cursor", "antigravity", "gpt"], "timeout")
kept = preserve_last_good(down, good)
for key in ("cursor", "antigravity"):
    reading = kept.get(key)
    assert reading.ok and reading.stale and reading.error == "timeout"
    assert reading.percent == good.get(key).percent
assert not kept.get("gpt").ok, "an hour-old value is too old to show"
signed_out = Snapshot({"cursor": Reading(error="登录已过期")})
assert not preserve_last_good(signed_out, good).get("cursor").ok, "a sign-out must stay visible"

# The provider list reaches the reader, and a crash of the reader is a failure.
stub = scratch / "lib"
stub.mkdir()
(stub / "status-json.js").write_text(
    "console.log(JSON.stringify({ok: true, apiPercent: process.argv[2].length, agyError: process.argv[2]}));"
)
os.environ["AGENTBUDGET_LIB"] = str(stub)
seen = fetch.fetch_snapshot(["cursor", "antigravity"])
assert seen.get("antigravity").error == "--providers=cursor,antigravity"
assert fetch.fetch_snapshot([]).readings == {}
(stub / "status-json.js").write_text("process.exit(3)")
broken = fetch.fetch_snapshot(["gpt"]).get("gpt")
assert not broken.ok and broken.transient and "3" in broken.error
os.environ.pop("AGENTBUDGET_LIB")

# With nothing asked for, the real reader must finish without touching any login.
output = subprocess.run(
    [fetch.resolve_node(), str(ROOT / "lib" / "status-json.js"), "--providers="],
    env={**os.environ, "HOME": str(scratch)}, capture_output=True, text=True, timeout=20, check=True,
).stdout
assert json.loads(output)["providers"] == []
print("Data checks passed.")


# -- application logic without a display
class FakeWindow:
    def redraw(self): pass
    def refresh_glass(self): pass


class FakeIndicator:
    figures = ()
    def set_figures(self, figures, tone="ok"):
        self.figures, self.tone = tuple(figures), tone


class InlineThread:
    def __init__(self, target, daemon): self.target = target
    def start(self): self.target()


app = LedgerApp.__new__(LedgerApp)
app.settings, app.snap = Settings(cursor_warning=40, antigravity_warning=10, antigravity_critical=20), None
app.fetching, app.last_updated = False, None
app.window, app.indicator = FakeWindow(), FakeIndicator()
app.apply_mode = app._push_panel
app._restart_timer = lambda: None
app_module.save_settings = lambda settings: None
app_module.threading.Thread = InlineThread
app_module.GLib.idle_add = lambda call, *args: call(*args)
requests = []


def fake_fetch(asked):
    requests.append(asked)
    percents = {"cursor": 45, "antigravity": 30, "gpt": 4}
    return Snapshot({
        key: Reading(ok=True, percent=percents[key], fetched_at=now.isoformat()) for key in asked
    })


app_module.fetch_snapshot = fake_fetch
app.refresh_now()
assert requests == [("cursor", "antigravity", "gpt")]
assert app.tone() == "critical" and app.status()[0].startswith("更新于")
app.set_tracked("antigravity", False)
assert len(requests) == 1, "switching one off needs no request"
assert app.tone() == "warn", "an untracked provider must not color the top bar"
assert [figure[0] for figure in app.indicator.figures] == ["C", "G"]
app.refresh_now()
assert requests[-1] == ("cursor", "gpt")
app.set_tracked("antigravity", True)
assert requests[-1] == ("cursor", "antigravity", "gpt"), "switching one on reads it at once"

# Switched on while a fetch is running: the answer triggers another round.
app.set_tracked("gpt", False)
app.fetching = True
app.set_tracked("gpt", True)
count = len(requests)
app._on_snapshot(fake_fetch(("cursor", "antigravity")))
assert requests[-1] == ("cursor", "antigravity", "gpt") and len(requests) == count + 2
assert not app.fetching


def explode(asked):
    raise RuntimeError("boom")


app_module.fetch_snapshot = explode
app.last_updated = "09:00"
app.refresh_now()
assert not app.fetching, "a failing reader must not leave the card syncing forever"
assert app.status() == ("刷新失败 · 上次 09:00", "warn")
for provider in ("cursor", "antigravity", "gpt"):
    app.set_tracked(provider, False)
assert app.status()[0] == "未在跟踪" and app.indicator.figures == ()
print("Application checks passed.")


# -- painting
def draw(rows, dark=True, backdrop=None):
    surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, WIDTH, card_height(len(rows)))
    view = CardView(rows, dark=dark, status="更新于 12:00", backdrop=backdrop, now=clock)
    paint_card(cairo.Context(surface), view)
    surface.flush()
    return surface, view.texts


snap = Snapshot({
    "cursor": Reading(ok=True, percent=45, reset_at="2026-12-11T07:00:00+08:00"),
    "antigravity": Reading(ok=True, percent=12, reset_at="2026-12-06T08:00:00+08:00", stale=True),
    "gpt": Reading(error="GPT 登录已过期"),
})
for dark in (True, False):
    _surface, texts = draw(build_rows(Settings(), snap), dark)
    names = [text for text in texts if text in ("Cursor API", "Antigravity", "GPT")]
    assert names == ["Cursor API", "Antigravity", "GPT"]
    for expected in ("55", "已用 45%", "5 天 23 时", "缓存", "GPT 登录已过期"):
        assert expected in texts, expected
    assert not any("$" in text for text in texts)
_surface, texts = draw(build_rows(settings_from_mapping({"antigravity_tracked": False}), snap))
assert "Antigravity" not in texts and "Cursor API" in texts
assert "没有跟踪任何订阅" in draw([])[1]
assert "正在读取" in draw(build_rows(Settings(), None))[1]
assert card_height(2) < card_height(3)
for count in range(4):
    for name, (x, y, w, h) in buttons(count).items():
        assert hit(count, x + w / 2, y + h / 2) == name
        assert y + h < card_height(count)
    assert hit(count, 40, 80) is None

# Corners stay clear, and dark glass stays dark even over a white desktop.
white = cairo.ImageSurface(cairo.FORMAT_ARGB32, WIDTH, card_height(1))
paint = cairo.Context(white)
paint.set_source_rgb(1, 1, 1)
paint.paint()
surface, _texts = draw(build_rows(settings_from_mapping({"antigravity_tracked": False, "gpt_tracked": False}), snap),
                       backdrop=frost(white, True))
pixels, stride = surface.get_data(), surface.get_stride()
assert pixels[3] == 0
middle = (card_height(1) // 2 + 34) * stride + (WIDTH - 40) * 4
assert max(pixels[middle:middle + 3]) < 110 and pixels[middle + 3] == 255, list(pixels[middle:middle + 4])
print("UI checks passed.")
