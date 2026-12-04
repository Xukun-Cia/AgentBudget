#!/usr/bin/env python3
"""Small compatibility checks for the GTK-facing data boundary."""

from pathlib import Path
from datetime import datetime, timezone
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from agentbudget.app import _usage_tone, _worse_tone  # noqa: E402
from agentbudget.fetch import preserve_last_good_agy, preserve_last_good_gpt, snapshot_from_dict  # noqa: E402
from agentbudget.fmt import fmt_pct  # noqa: E402
from agentbudget.indicator import LABEL_GUIDE, panel_label  # noqa: E402
from agentbudget.settings import BASE_H, BASE_W, Settings, settings_from_mapping  # noqa: E402


# Headline figures carry no decimals; halves round up.
assert fmt_pct(34.22) == "34%"
assert fmt_pct(13.5) == "14%"
assert fmt_pct(0) == "0%"
assert fmt_pct(None) == "—"

assert panel_label(12.4, 34.22, 4) == " A 12%  ·  C 34%  ·  G 4%"
assert panel_label(None, None, None) == " A —  ·  C —  ·  G —"
assert panel_label(9.46, 3, 8, True, True) == " A ~9%  ·  C 3%  ·  G ~8%"
assert LABEL_GUIDE == " A ~100%  ·  C 100%  ·  G ~100%"

assert _usage_tone(79, 80, 95) == "ok"
assert _usage_tone(80, 80, 95) == "warn"
assert _usage_tone(95, 80, 95) == "critical"
assert _usage_tone(None, 80, 95) == "ok"
assert _worse_tone("ok", "warn") == "warn"
assert _worse_tone("critical", "warn") == "critical"

settings = Settings()
assert settings.window_size() == (BASE_W, BASE_H)
assert settings.window_size(BASE_H)[0] / BASE_W == settings.window_size(BASE_H)[1] / BASE_H

legacy = settings_from_mapping({"warning_threshold": 70, "critical_threshold": 90})
assert legacy.cursor_warning == 70 and legacy.cursor_critical == 90
assert legacy.gpt_warning == 70 and legacy.antigravity_critical == 90
mixed = settings_from_mapping({
    "warning_threshold": 70,
    "critical_threshold": 90,
    "codex_warning": 40,
    "codex_critical": 60,
    "grok_warning": 15,
    "grok_critical": 25,
})
assert mixed.cursor_warning == 70
assert mixed.gpt_warning == 40 and mixed.gpt_critical == 60
assert mixed.antigravity_warning == 15 and mixed.antigravity_critical == 25
assert Settings(cursor_warning=90, cursor_critical=10).clamp().cursor_critical == 90

snap = snapshot_from_dict({
    "ok": True,
    "apiPercent": 34.22,
    "autoPercent": 12,
    "cycleEnd": "2026-10-04T14:06:00+08:00",
    "agyOk": True,
    "agyPercent": 12,
    "agyResetAt": "2026-12-08T06:03:44Z",
    "gptOk": True,
    "gptPercent": 39,
    "gptResetAt": "2026-10-09T00:00:00Z",
    "todayApiCents": 177,
    "gptCycleEstimated": True,
    "gptTodayPercent": 2,
})
assert snap.api_percent == 34.22
assert snap.agy_percent == 12
assert snap.gpt_percent == 39
assert not hasattr(snap, "auto_percent")
assert not hasattr(snap, "today_api_cents")
assert not hasattr(snap, "gpt_cycle_estimated")
assert not hasattr(snap, "gpt_today_percent")

previous = snapshot_from_dict({
    "ok": True,
    "gptOk": True,
    "gptPercent": 3,
    "gptFetchedAt": datetime.now(timezone.utc).isoformat(),
    "gptResetAt": "2026-10-09T00:00:00Z",
})
failed = snapshot_from_dict({
    "ok": True,
    "gptOk": False,
    "gptTransient": True,
    "gptError": "timeout",
})
stale = preserve_last_good_gpt(failed, previous)
assert stale.gpt_ok is True
assert stale.gpt_percent == 3.0
assert stale.gpt_stale is True
assert stale.gpt_error == "timeout"
assert stale.gpt_reset_at == "2026-10-09T00:00:00Z"

agy_previous = snapshot_from_dict({
    "ok": True,
    "agyOk": True,
    "agyPercent": 22,
    "agyFetchedAt": datetime.now(timezone.utc).isoformat(),
    "agyResetAt": "2026-12-08T06:03:44Z",
})
agy_failed = snapshot_from_dict({
    "ok": True,
    "agyOk": False,
    "agyTransient": True,
    "agyError": "timeout",
})
agy_stale = preserve_last_good_agy(agy_failed, agy_previous)
assert agy_stale.agy_ok is True
assert agy_stale.agy_percent == 22.0
assert agy_stale.agy_stale is True
assert agy_stale.agy_error == "timeout"

print("Python checks passed.")

# Render through the actual painter and inspect text.
import cairo
from agentbudget.app import LedgerApp, LedgerWindow
from agentbudget.fetch import Snapshot

class PaintApp:
    settings = Settings(theme="dark", cursor_warning=40, cursor_critical=90,
                        antigravity_warning=10, antigravity_critical=20,
                        gpt_warning=80, gpt_critical=95)
    fetching = False
    last_updated = "12:00"
    snap = Snapshot(ok=True, api_percent=45, agy_ok=True, agy_percent=12,
                    agy_reset_at="2026-12-08T06:03:44Z",
                    gpt_ok=True, gpt_percent=67, cycle_end="2026-11-01T00:00:00Z",
                    gpt_reset_at="2026-10-09T00:00:00Z")

class TextRecorder:
    def __init__(self, context):
        self.context = context
        self.text = []
    def __getattr__(self, key):
        return getattr(self.context, key)
    def show_text(self, text):
        self.text.append(text)
        self.context.show_text(text)

window = LedgerWindow.__new__(LedgerWindow)
window.app = PaintApp()
context = TextRecorder(cairo.Context(cairo.ImageSurface(cairo.FORMAT_ARGB32, BASE_W, BASE_H)))
window._paint_logical(context)
shown = "\n".join(context.text)
assert "今日" not in shown
assert "订阅" not in shown
assert "展开" not in shown
assert "$" not in shown
assert "Cursor Models" not in shown
assert "Grok" not in shown
assert "Codex" not in shown
for label in ("A", "Antigravity", "C", "Cursor API", "G", "GPT"):
    assert label in context.text, label
assert sum(text.startswith("重置 ") for text in context.text) == 3
assert LedgerApp.tone(PaintApp()) == "warn"
critical = PaintApp()
critical.snap = Snapshot(ok=True, api_percent=10, agy_ok=True, agy_percent=12,
                         gpt_ok=True, gpt_percent=99)
assert LedgerApp.tone(critical) == "critical"
print("UI content checks passed.")
