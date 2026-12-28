"""Persistent local settings. No account data lives here."""

from __future__ import annotations

import json
import math
import os
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Tuple

CONFIG_DIR = Path.home() / ".config" / "agentbudget"
CONFIG_PATH = CONFIG_DIR / "config.json"
LEGACY_CONFIG_PATH = Path.home() / ".config" / "cursorbudget" / "config.json"


@dataclass(frozen=True)
class Provider:
    key: str  # settings suffix and the name passed to status-json.js
    letter: str  # top bar
    name: str
    kind: str


# Display order for the window, the top bar, and the menus.
PROVIDERS: Tuple[Provider, ...] = (
    Provider("cursor", "C", "Cursor API", "周期额度"),
    Provider("antigravity", "A", "Antigravity", "每周额度"),
    Provider("gpt", "G", "GPT", "每周额度"),
)

DISPLAY_MODES = ("window", "panel")
DISPLAY_MODE_LABELS = {
    "window": "窗口",
    "panel": "顶栏",
}

SIZE_PRESETS = {
    "small": (0.85, "小"),
    "medium": (1.0, "中"),
    "large": (1.25, "大"),
    "xlarge": (1.55, "更大"),
}

THEME_PRESETS = {
    "light": "浅色玻璃",
    "dark": "深色玻璃",
}

DEFAULT_SIZE = "medium"
DEFAULT_SCALE = 1.0
DEFAULT_REFRESH_SEC = 60.0
DEFAULT_THEME = "dark"
DEFAULT_DISPLAY_MODE = "window"
DEFAULT_WARNING = 80.0
DEFAULT_CRITICAL = 95.0

SCALE_MIN, SCALE_MAX = 0.75, 2.0
REFRESH_MIN, REFRESH_MAX = 10.0, 600.0


@dataclass
class Settings:
    size_preset: str = DEFAULT_SIZE
    ui_scale: float = DEFAULT_SCALE
    refresh_sec: float = DEFAULT_REFRESH_SEC
    theme: str = DEFAULT_THEME
    always_on_top: bool = True
    display_mode: str = DEFAULT_DISPLAY_MODE
    cursor_tracked: bool = True
    antigravity_tracked: bool = True
    gpt_tracked: bool = True
    cursor_warning: float = DEFAULT_WARNING
    cursor_critical: float = DEFAULT_CRITICAL
    antigravity_warning: float = DEFAULT_WARNING
    antigravity_critical: float = DEFAULT_CRITICAL
    gpt_warning: float = DEFAULT_WARNING
    gpt_critical: float = DEFAULT_CRITICAL

    def clamp(self) -> "Settings":
        if self.size_preset not in SIZE_PRESETS:
            self.size_preset = DEFAULT_SIZE
        if self.theme not in THEME_PRESETS:
            self.theme = DEFAULT_THEME
        if self.display_mode not in DISPLAY_MODES:
            self.display_mode = DEFAULT_DISPLAY_MODE
        self.ui_scale = max(SCALE_MIN, min(SCALE_MAX, float(self.ui_scale)))
        self.refresh_sec = max(REFRESH_MIN, min(REFRESH_MAX, float(self.refresh_sec)))
        for provider in PROVIDERS:
            warn, crit = self.thresholds(provider.key)
            warn = max(0.0, min(100.0, float(warn)))
            crit = max(warn, min(100.0, float(crit)))
            setattr(self, f"{provider.key}_warning", warn)
            setattr(self, f"{provider.key}_critical", crit)
        return self

    def thresholds(self, key: str) -> Tuple[float, float]:
        return getattr(self, f"{key}_warning"), getattr(self, f"{key}_critical")

    def is_tracked(self, key: str) -> bool:
        return bool(getattr(self, f"{key}_tracked"))

    def set_tracked(self, key: str, tracked: bool) -> None:
        setattr(self, f"{key}_tracked", bool(tracked))

    def tracked(self) -> Tuple[Provider, ...]:
        return tuple(p for p in PROVIDERS if self.is_tracked(p.key))

    @property
    def pixel_scale(self) -> float:
        return SIZE_PRESETS[self.size_preset][0] * self.ui_scale

    @property
    def refresh_ms(self) -> int:
        return max(10_000, int(round(self.refresh_sec * 1000)))


def _migrate_legacy_config() -> None:
    """Carry over settings written under the former CursorBudget name."""
    if CONFIG_PATH.is_file() or not LEGACY_CONFIG_PATH.is_file():
        return
    try:
        CONFIG_DIR.mkdir(parents=True, exist_ok=True, mode=0o700)
        CONFIG_PATH.write_text(
            LEGACY_CONFIG_PATH.read_text(encoding="utf-8"),
            encoding="utf-8",
        )
        CONFIG_PATH.chmod(0o600)
    except OSError:
        pass


def _num(data: dict, key: str, fallback: float) -> float:
    try:
        value = float(data[key]) if key in data else float(fallback)
    except (TypeError, ValueError):
        return float(fallback)
    return value if math.isfinite(value) else float(fallback)


def settings_from_mapping(data: dict) -> Settings:
    """Build settings, copying a shared legacy threshold onto each meter."""
    legacy_warn = _num(data, "warning_threshold", DEFAULT_WARNING)
    legacy_crit = _num(data, "critical_threshold", DEFAULT_CRITICAL)
    return Settings(
        size_preset=str(data.get("size_preset", DEFAULT_SIZE)),
        ui_scale=_num(data, "ui_scale", DEFAULT_SCALE),
        refresh_sec=_num(data, "refresh_sec", DEFAULT_REFRESH_SEC),
        theme=str(data.get("theme", DEFAULT_THEME)),
        always_on_top=bool(data.get("always_on_top", True)),
        display_mode=str(data.get("display_mode", DEFAULT_DISPLAY_MODE)),
        cursor_tracked=bool(data.get("cursor_tracked", True)),
        antigravity_tracked=bool(data.get("antigravity_tracked", True)),
        gpt_tracked=bool(data.get("gpt_tracked", True)),
        cursor_warning=_num(data, "cursor_warning", legacy_warn),
        cursor_critical=_num(data, "cursor_critical", legacy_crit),
        antigravity_warning=_num(data, "antigravity_warning", _num(data, "grok_warning", legacy_warn)),
        antigravity_critical=_num(data, "antigravity_critical", _num(data, "grok_critical", legacy_crit)),
        gpt_warning=_num(data, "gpt_warning", _num(data, "codex_warning", legacy_warn)),
        gpt_critical=_num(data, "gpt_critical", _num(data, "codex_critical", legacy_crit)),
    ).clamp()


def load_settings() -> Settings:
    _migrate_legacy_config()
    if not CONFIG_PATH.is_file():
        return Settings().clamp()
    try:
        CONFIG_DIR.chmod(0o700)
        CONFIG_PATH.chmod(0o600)
    except OSError:
        pass
    try:
        data = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return Settings().clamp()
        return settings_from_mapping(data)
    except (OSError, ValueError, TypeError):
        return Settings().clamp()


def save_settings(settings: Settings) -> None:
    """Replace the file in one step so a crash cannot leave half a config."""
    settings.clamp()
    CONFIG_DIR.mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        CONFIG_DIR.chmod(0o700)
    except OSError:
        pass
    pending = CONFIG_PATH.with_suffix(".json.tmp")
    pending.write_text(
        json.dumps(asdict(settings), indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    try:
        pending.chmod(0o600)
    except OSError:
        pass
    os.replace(pending, CONFIG_PATH)
