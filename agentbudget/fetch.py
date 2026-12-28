"""Load a sanitized usage snapshot via the shared Node status CLI."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Dict, Iterable, Iterator, Optional

from .settings import PROVIDERS

FETCH_TIMEOUT_SEC = 90


@dataclass(frozen=True)
class Reading:
    """One provider's figure. ``percent`` is the used share."""

    ok: bool = False
    percent: Optional[float] = None
    reset_at: Optional[str] = None
    error: Optional[str] = None
    transient: bool = False
    stale: bool = False
    fetched_at: Optional[str] = None


@dataclass
class Snapshot:
    """Readings for the providers that were asked for, keyed by provider."""

    readings: Dict[str, Reading] = field(default_factory=dict)

    def get(self, key: str) -> Optional[Reading]:
        return self.readings.get(key)


def failed_snapshot(providers: Iterable[str], error: str) -> Snapshot:
    """The reader itself failed, so no provider got an answer this round."""
    return Snapshot({key: Reading(error=error, transient=True) for key in providers})


def lib_dir() -> Path:
    env = os.environ.get("AGENTBUDGET_LIB")
    if env:
        candidate = Path(env)
        if (candidate / "status-json.js").is_file():
            return candidate
    source = Path(__file__).resolve().parents[1] / "lib"
    if (source / "status-json.js").is_file():
        return source
    installed = Path("/usr/lib/agentbudget/lib")
    if (installed / "status-json.js").is_file():
        return installed
    raise RuntimeError("找不到 status-json.js（请从源码运行或用 deb 安装）")


def _iter_node() -> Iterator[str]:
    # Prefer nvm first: Ubuntu's apt nodejs may be too old for desktop launch PATH.
    nvm = Path.home() / ".nvm" / "versions" / "node"
    if nvm.is_dir():
        for version in sorted(nvm.iterdir(), reverse=True):
            candidate = version / "bin" / "node"
            if candidate.is_file():
                yield str(candidate)
    for name in ("node", "nodejs"):
        found = shutil.which(name)
        if found:
            yield found
    for fallback in ("/usr/bin/nodejs", "/usr/bin/node"):
        if Path(fallback).is_file():
            yield fallback


@lru_cache(maxsize=None)
def _node_major(path: str) -> Optional[int]:
    try:
        out = subprocess.check_output(
            [path, "-p", "process.versions.node.split('.')[0]"],
            text=True,
            timeout=5,
        ).strip()
        return int(out)
    except (OSError, subprocess.SubprocessError, ValueError):
        return None


def resolve_node() -> str:
    seen = set()
    candidates = []
    for path in _iter_node():
        if path in seen:
            continue
        seen.add(path)
        candidates.append(path)
        major = _node_major(path)
        if major is not None and major >= 12:
            return path
    if candidates:
        return candidates[0]
    raise RuntimeError("需要 Node.js 才能读取用量（apt 安装 nodejs，或保证 node 在 PATH 中）")


def _num(value) -> Optional[float]:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value != value:
        return None
    return float(value)


def snapshot_from_dict(data: dict, providers: Optional[Iterable[str]] = None) -> Snapshot:
    percent = _num(data.get("apiPercent"))
    readings = {
        "cursor": Reading(
            ok=bool(data.get("ok")) and percent is not None,
            percent=percent,
            reset_at=data.get("cycleEnd") or None,
            error=data.get("error") or None,
            transient=bool(data.get("cursorTransient")),
            fetched_at=data.get("cursorFetchedAt") or None,
        ),
    }
    for key, prefix in (("antigravity", "agy"), ("gpt", "gpt")):
        percent = _num(data.get(f"{prefix}Percent"))
        readings[key] = Reading(
            ok=bool(data.get(f"{prefix}Ok")) and percent is not None,
            percent=percent,
            reset_at=data.get(f"{prefix}ResetAt") or None,
            error=data.get(f"{prefix}Error") or None,
            transient=bool(data.get(f"{prefix}Transient")),
            stale=bool(data.get(f"{prefix}Stale")),
            fetched_at=data.get(f"{prefix}FetchedAt") or None,
        )
    wanted = [p.key for p in PROVIDERS] if providers is None else list(providers)
    return Snapshot({key: readings[key] for key in wanted})


STALE_MAX_SEC = 15 * 60


def _keep_recent(current: Reading, previous: Optional[Reading]) -> Reading:
    """Reuse a recent value only for a transient failed refresh."""
    if current.ok or not current.transient:
        return current
    if previous is None or not previous.ok or not previous.fetched_at:
        return current
    try:
        fetched = datetime.fromisoformat(previous.fetched_at.replace("Z", "+00:00"))
        age = (datetime.now(timezone.utc) - fetched.astimezone(timezone.utc)).total_seconds()
    except (TypeError, ValueError):
        return current
    if age < 0 or age > STALE_MAX_SEC:
        return current
    return replace(previous, stale=True, transient=True, error=current.error)


def preserve_last_good(current: Snapshot, previous: Optional[Snapshot]) -> Snapshot:
    if previous is None:
        return current
    return Snapshot({
        key: _keep_recent(reading, previous.get(key))
        for key, reading in current.readings.items()
    })


def fetch_snapshot(providers: Iterable[str]) -> Snapshot:
    """Read only the given providers. The others are never contacted."""
    wanted = list(providers)
    if not wanted:
        return Snapshot()
    env = os.environ.copy()
    env.pop("AGENTBUDGET_DEBUG", None)
    try:
        proc = subprocess.run(
            [resolve_node(), str(lib_dir() / "status-json.js"), f"--providers={','.join(wanted)}"],
            capture_output=True,
            text=True,
            timeout=FETCH_TIMEOUT_SEC,
            env=env,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return failed_snapshot(wanted, "读取用量超时")
    except (OSError, ValueError, RuntimeError) as err:
        return failed_snapshot(wanted, str(err))

    raw = (proc.stdout or "").strip()
    if not raw:
        return failed_snapshot(wanted, f"用量读取失败（exit {proc.returncode}）")
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        return failed_snapshot(wanted, "用量快照不是合法 JSON")
    if not isinstance(payload, dict):
        return failed_snapshot(wanted, "用量快照格式错误")
    if proc.returncode != 0:
        return failed_snapshot(wanted, str(payload.get("error") or "用量读取失败"))
    return snapshot_from_dict(payload, wanted)
