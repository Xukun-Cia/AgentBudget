"""Load a sanitized usage snapshot via the shared Node status CLI."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator, Optional

FETCH_TIMEOUT_SEC = 90


@dataclass
class Snapshot:
    ok: bool
    error: Optional[str] = None
    fetch_error: Optional[str] = None
    api_percent: Optional[float] = None
    cycle_end: Optional[str] = None
    agy_ok: bool = False
    agy_error: Optional[str] = None
    agy_transient: bool = False
    agy_stale: bool = False
    agy_fetched_at: Optional[str] = None
    agy_percent: Optional[float] = None
    agy_reset_at: Optional[str] = None
    gpt_ok: bool = False
    gpt_error: Optional[str] = None
    gpt_transient: bool = False
    gpt_stale: bool = False
    gpt_fetched_at: Optional[str] = None
    gpt_percent: Optional[float] = None
    gpt_reset_at: Optional[str] = None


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
    if isinstance(value, (int, float)) and value == value:
        return float(value)
    return None


def snapshot_from_dict(data: dict) -> Snapshot:
    return Snapshot(
        ok=bool(data.get("ok")),
        error=data.get("error") or None,
        fetch_error=data.get("fetchError") or None,
        api_percent=_num(data.get("apiPercent")),
        cycle_end=data.get("cycleEnd") or None,
        agy_ok=bool(data.get("agyOk")),
        agy_error=data.get("agyError") or None,
        agy_transient=bool(data.get("agyTransient")),
        agy_stale=bool(data.get("agyStale")),
        agy_fetched_at=data.get("agyFetchedAt") or None,
        agy_percent=_num(data.get("agyPercent")),
        agy_reset_at=data.get("agyResetAt") or None,
        gpt_ok=bool(data.get("gptOk")),
        gpt_error=data.get("gptError") or None,
        gpt_transient=bool(data.get("gptTransient")),
        gpt_stale=bool(data.get("gptStale")),
        gpt_fetched_at=data.get("gptFetchedAt") or None,
        gpt_percent=_num(data.get("gptPercent")),
        gpt_reset_at=data.get("gptResetAt") or None,
    )


STALE_MAX_SEC = 15 * 60


def _preserve_last_good(
    current: Snapshot,
    previous: Optional[Snapshot],
    prefix: str,
    fallback_error: str,
) -> Snapshot:
    """Reuse a recent value only for a transient failed refresh."""
    ok_key = f"{prefix}_ok"
    percent_key = f"{prefix}_percent"
    fetched_key = f"{prefix}_fetched_at"
    transient_key = f"{prefix}_transient"
    error_key = f"{prefix}_error"
    stale_key = f"{prefix}_stale"
    if getattr(current, ok_key) and getattr(current, percent_key) is not None:
        return replace(current, **{stale_key: False})
    if not getattr(current, transient_key) or previous is None:
        return current
    if not getattr(previous, ok_key) or getattr(previous, percent_key) is None or not getattr(previous, fetched_key):
        return current
    try:
        fetched = datetime.fromisoformat(str(getattr(previous, fetched_key)).replace("Z", "+00:00"))
        age = (datetime.now(timezone.utc) - fetched.astimezone(timezone.utc)).total_seconds()
    except (TypeError, ValueError):
        return current
    if age < 0 or age > STALE_MAX_SEC:
        return current

    values = {
        field: getattr(previous, field)
        for field in Snapshot.__dataclass_fields__
        if field.startswith(f"{prefix}_")
    }
    values.update({
        ok_key: True,
        error_key: getattr(current, error_key) or fallback_error,
        transient_key: True,
        stale_key: True,
    })
    return replace(current, **values)


def preserve_last_good_gpt(current: Snapshot, previous: Optional[Snapshot]) -> Snapshot:
    """Reuse a recent GPT value only for a transient failed refresh."""
    return _preserve_last_good(current, previous, "gpt", "GPT 用量暂时刷新失败")


def preserve_last_good_agy(current: Snapshot, previous: Optional[Snapshot]) -> Snapshot:
    """Reuse a recent Antigravity value only for a transient failed refresh."""
    return _preserve_last_good(current, previous, "agy", "Antigravity 用量暂时刷新失败")


def fetch_snapshot() -> Snapshot:
    script = lib_dir() / "status-json.js"
    env = os.environ.copy()
    env.pop("AGENTBUDGET_DEBUG", None)
    try:
        proc = subprocess.run(
            [resolve_node(), str(script)],
            capture_output=True,
            text=True,
            timeout=FETCH_TIMEOUT_SEC,
            env=env,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return Snapshot(ok=False, error="读取用量超时")
    except RuntimeError as err:
        return Snapshot(ok=False, error=str(err))

    raw = (proc.stdout or "").strip()
    if not raw:
        return Snapshot(ok=False, error=f"用量读取失败（exit {proc.returncode}）")
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        return Snapshot(ok=False, error="用量快照不是合法 JSON")
    if not isinstance(payload, dict):
        return Snapshot(ok=False, error="用量快照格式错误")
    return snapshot_from_dict(payload)
