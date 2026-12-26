"""Short agents without a terminal: they save the state of a session and answer `p ask`. Standard library only.

They run in an empty folder and without the hooks of this repository, so they never become a session of a task.
"""
from __future__ import annotations

import os
import shlex
import subprocess
import tempfile
from pathlib import Path

import tasklib as T

# Without these, the hooks of the agent would connect it to the terminal or the session that started it.
DROP = ("HERDR_", "CLAUDE", "CODEX_THREAD", "AGENTIC_NO_CODE")
READ_ONLY = ["Read", *(f"Bash({c}:*)" for c in ("grep", "rg", "jq", "ls", "head", "tail", "cat", "wc"))]


class Failed(Exception):
    pass


def command(name: str, model: dict, out: Path, read: bool) -> list[str]:
    cmd = shlex.split(T.agents().get(name, {}).get("command", name))
    if name == "claude":
        cmd += ["-p", "--no-session-persistence", "--setting-sources="]
        cmd += ["--tools", "Bash,Read", "--allowedTools", *READ_ONLY, "--add-dir", str(T.PROJECTS), str(T.DATA)] if read else ["--tools="]
        return cmd + ["--model", model["model"], "--effort", model["effort"]]
    return cmd + ["exec", "--ephemeral", "--skip-git-repo-check", "-s", "read-only", "-m", model["model"],
                  "-c", f'model_reasoning_effort="{model["effort"]}"', "-o", str(out), "-"]


def run(prompt: str, read=False, check=lambda text: text):
    """The checked answer of the first agent in [background] that works. `read` lets it read files."""
    c = T.config().get("background", {})
    env = {k: v for k, v in os.environ.items() if k == "CLAUDE_CONFIG_DIR" or not k.startswith(DROP)}
    problems = []
    for name in c.get("agents", ["claude", "codex"]):
        with tempfile.TemporaryDirectory(prefix="agentic-") as folder:
            out = Path(folder) / "answer"
            (Path(folder) / "empty").mkdir()
            try:
                r = subprocess.run(command(name, c[name], out, read), input=prompt, capture_output=True, text=True, env=env,
                                   cwd=Path(folder) / "empty", timeout=c.get("seconds", 180))
                text = (T.read(out) or r.stdout).strip()
                if r.returncode or not text:
                    raise Failed((r.stderr or r.stdout).strip()[-300:] or "no answer")
                return check(text)
            except (Failed, OSError, KeyError, ValueError, subprocess.TimeoutExpired) as e:
                problems.append(f"{name}: {type(e).__name__} {e}"[:400])
    raise Failed("; ".join(problems) or "no agent in [background]")
