#!/usr/bin/env python3
"""Render a deterministic card preview without contacting Cursor or OpenAI."""

from pathlib import Path
import sys

import cairo

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from agentbudget.app import LedgerWindow  # noqa: E402
from agentbudget.fetch import Snapshot  # noqa: E402
from agentbudget.settings import BASE_H, BASE_W, Settings  # noqa: E402

PREVIEW_NAME = "agentbudget-v2.3-preview.png"


class PreviewApp:
    def __init__(self, theme: str) -> None:
        self.settings = Settings(theme=theme)
        self.fetching = False
        self.last_updated = "14:32"
        self.snap = Snapshot(
            ok=True,
            api_percent=37.84,
            cycle_end="2026-11-03T08:00:00+08:00",
            agy_ok=True,
            agy_percent=64.2,
            agy_reset_at="2026-12-08T06:03:44Z",
            gpt_ok=True,
            gpt_percent=4,
            gpt_reset_at="2026-10-10T09:40:38+08:00",
        )

    def tone(self) -> str:
        return "ok"


def render(path: Path, theme: str) -> None:
    window = LedgerWindow.__new__(LedgerWindow)
    window.app = PreviewApp(theme)
    surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, BASE_W, BASE_H)
    cr = cairo.Context(surface)
    window._paint_logical(cr)
    surface.write_to_png(str(path))


if __name__ == "__main__":
    design = ROOT / "design"
    design.mkdir(exist_ok=True)
    out = design / PREVIEW_NAME
    render(out, theme="dark")
    print(out)
