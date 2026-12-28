"""One place for the number formats both readouts use."""

from __future__ import annotations

import math
import re
from datetime import datetime
from typing import Optional

DASH = "—"


def fmt_pct(value: Optional[float]) -> str:
    """Headline quota share: whole percent, halves rounded away from zero."""
    if value is None or isinstance(value, bool):
        return DASH
    if not isinstance(value, (int, float)) or not math.isfinite(value):
        return DASH
    whole = math.floor(abs(value) + 0.5)
    return f"{'-' if value < 0 else ''}{whole:.0f}%"


def _parse_instant(value: Optional[str]) -> Optional[datetime]:
    if not value:
        return None
    try:
        raw = str(value).strip()
        if raw.isdigit():
            ms = int(raw)
            if ms > 10_000_000_000:
                ms /= 1000.0
            return datetime.fromtimestamp(ms).astimezone()
        # Python before 3.11 accepts only 3 or 6 fraction digits; Google sends up to 9.
        raw = re.sub(r"\.(\d+)", lambda m: "." + m.group(1)[:6].ljust(6, "0"), raw, count=1)
        return datetime.fromisoformat(raw.replace("Z", "+00:00")).astimezone()
    except (ValueError, TypeError, OSError, OverflowError):
        return None


def fmt_when(value: Optional[str]) -> str:
    """Local date, weekday, and clock time of a reset."""
    dt = _parse_instant(value)
    if dt is None:
        return DASH
    return f"{dt.month}/{dt.day} 周{'一二三四五六日'[dt.weekday()]} {dt.hour:02d}:{dt.minute:02d}"


def fmt_left(value: Optional[str], now: Optional[datetime] = None) -> str:
    """Time until a reset as days and hours, or hours and minutes."""
    dt = _parse_instant(value)
    if dt is None:
        return ""
    if now is None:
        now = datetime.now().astimezone()
    elif now.tzinfo is None:
        now = now.astimezone()
    seconds = int((dt - now).total_seconds())
    if seconds < 0:
        return "已过重置点"
    if seconds < 60:
        return "不到 1 分"
    days, remain = divmod(seconds // 60, 24 * 60)
    hours, mins = divmod(remain, 60)
    if days:
        return f"{days} 天 {hours} 时"
    if hours:
        return f"{hours} 时 {mins} 分"
    return f"{mins} 分"
