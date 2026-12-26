#!/usr/bin/env python3
"""Claude Code status line: model, effort, context window, plan usage.

Claude Code sends session JSON on stdin and shows what this prints.
Missing fields are skipped (rate_limits appears only on Pro/Max plans,
after the first reply of a session).
"""
import json
import os
import sys
import time
from pathlib import Path

DATA = Path(os.environ.get("AGENTIC_DATA", Path.home() / "data" / "agentic-code")) / "context"


def color(pct):
    code = 31 if pct >= 80 else 33 if pct >= 50 else 32
    return f"\033[{code}m{pct:.0f}%\033[0m"


def tokens(n):
    return f"{n / 1e6:g}M" if n >= 1e6 else f"{n / 1e3:.0f}k"


def time_left(resets_at, now):
    minutes = max(0, int(resets_at - now) // 60)
    days, hours = minutes // 1440, minutes % 1440 // 60
    if days:
        return f"{days}d{hours}h"
    return f"{hours}h{minutes % 60:02d}m"


def render(data, now):
    parts = []
    model = (data.get("model") or {}).get("display_name")
    effort = (data.get("effort") or {}).get("level")
    if model:
        parts.append(f"{model} ({effort})" if effort else model)

    ctx = data.get("context_window") or {}
    size = ctx.get("context_window_size")
    if size:
        # used_percentage is relative to the auto-compact window, not the full size.
        pct = (ctx.get("total_input_tokens") or 0) * 100 / size
        text = f"ctx {color(pct)} of {tokens(size)}"
    else:
        text = f"ctx {color(ctx.get('used_percentage') or 0)}"
    parts.append(text)

    limits = data.get("rate_limits") or {}
    for key, label in (("five_hour", "5h"), ("seven_day", "7d")):
        limit = limits.get(key) or {}
        if limit.get("used_percentage") is None:
            continue
        text = f"{label} {color(limit['used_percentage'])}"
        if limit.get("resets_at"):
            text += f" (resets in {time_left(limit['resets_at'], now)})"
        parts.append(text)
    return " | ".join(parts)


def remember(data):
    """Save the size of the context and the usage limits for `p status` and the script that watches the agents. Only the status line gets it from Claude Code."""
    ctx, sid = data.get("context_window") or {}, data.get("session_id") or ""
    if not ctx.get("context_window_size") or not sid.replace("-", "").isalnum():
        return
    limits = [[x.get("used_percentage") or 0, x.get("resets_at") or 0] for x in (data.get("rate_limits") or {}).values() if isinstance(x, dict)]
    text = json.dumps({"used": ctx.get("total_input_tokens") or 0, "size": ctx["context_window_size"], "limits": limits})
    f = DATA / f"{sid}.json"
    if not f.exists() or f.read_text() != text:
        DATA.mkdir(parents=True, exist_ok=True)
        f.write_text(text)


if __name__ == "__main__":
    payload = json.load(sys.stdin)
    print(render(payload, time.time()))
    try:
        remember(payload)
    except OSError:
        pass
