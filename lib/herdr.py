"""The only file that knows Herdr: list agent sessions, read a screen, send text, press keys, start a session.

To use another terminal program, such as tmux, write the functions of this file again. Standard library only.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import time
from datetime import datetime, timezone
from functools import lru_cache

TARGET = re.compile(r"w[0-9A-Za-z]+:p[0-9A-Za-z]+\Z")
KEYS = {*"123456789", "up", "down", "left", "right", "enter", "esc", "tab", "shift+tab", "space", "backspace", "ctrl+c"}

START_SECONDS = float(os.environ.get("HERDR_START_SECONDS", "15"))


class Problem(Exception):
    """Herdr refused or failed. The text is for the user; `code` is Herdr's own code."""

    def __init__(self, text: str, code=""):
        super().__init__(text)
        self.code = code


def _run(*args: str) -> str:
    try:
        p = subprocess.run([os.environ.get("HERDR_BIN_PATH") or "herdr", *args], capture_output=True, text=True, timeout=10,
                           stdin=subprocess.DEVNULL)
    except FileNotFoundError:
        raise Problem("Herdr is not installed.") from None
    except subprocess.TimeoutExpired:
        raise Problem("Herdr did not answer in 10 seconds. The input may have arrived, so check the screen.") from None
    if p.returncode:
        text = (p.stdout + p.stderr).strip()
        try:
            error = json.loads(text)["error"]
            raise Problem(error["message"], error["code"])
        except (ValueError, KeyError, TypeError):
            raise Problem(text[-300:] or "Herdr failed.") from None
    return p.stdout


def _agent(target: str) -> str:
    """The target, if it is a terminal with an agent. Then the page can never type into a plain shell."""
    if not TARGET.match(target):
        raise Problem("This is not a session ID.")
    _run("agent", "get", target)
    return target


def sessions() -> list[dict]:
    """status: working, idle, blocked (waits for the user), done or unknown"""
    agents = json.loads(_run("agent", "list"))["result"]["agents"]
    return [{"id": a["pane_id"], "agent": a.get("agent", ""), "status": a.get("agent_status", "unknown"),
             "title": a.get("terminal_title_stripped", ""), "cwd": a.get("foreground_cwd") or a.get("cwd", "")} for a in agents]


def start(folder: str, title: str, group: str, near: str, command: str) -> str:
    """Run a command that starts an agent in a new tab, and return its terminal ID. The user's own view does not change.

    The tab goes to the workspace of the terminal `near`, or to the workspace with the name `group`, which is created if needed.
    """
    names = {w["label"]: w["workspace_id"] for w in json.loads(_run("workspace", "list"))["result"]["workspaces"]}
    workspace = near.partition(":")[0] or names.get(group, "")
    where = ["tab", "create", "--workspace", workspace, "--label", title] if workspace else ["workspace", "create", "--label", group]
    pane = json.loads(_run(*where, "--cwd", folder, "--no-focus"))["result"]["root_pane"]["pane_id"]
    _run("pane", "run", pane, command)
    return _started(pane)


def run(pane: str, command: str) -> bool:
    """Start an agent in an old terminal, where an agent ended and the shell is back. False if the terminal is gone."""
    try:
        _run("pane", "get", pane)
    except Problem as e:
        if "not_found" in e.code:
            return False
        raise
    _run("pane", "run", pane, command)
    return bool(_started(pane))


def _started(pane: str) -> str:
    end = time.time() + START_SECONDS
    while time.time() < end:
        time.sleep(0.3)
        try:
            return _agent(pane)
        except Problem as e:
            if "not_found" not in e.code:
                raise
    text = [line for line in _run("pane", "read", pane, "--source", "visible").splitlines() if line.strip()]
    raise Problem("The agent did not start. The new terminal shows:\n" + "\n".join(text[-8:]))


def focus(target: str) -> None:
    """Move the user's view to this agent."""
    _run("agent", "focus", _agent(target))


def close(pane: str) -> None:
    """Close a terminal without an agent."""
    try:
        _run("agent", "get", pane)
    except Problem as e:
        if "not_found" not in e.code:
            raise
        _run("pane", "close", pane)
        return
    raise Problem("An agent still runs in this terminal.")


def started(pane: str) -> str:
    """When the program in this terminal started, or "" if that is unknown."""
    try:
        return _process_start(json.loads(_run("pane", "process-info", "--pane", pane))["result"]["process_info"]["foreground_process_group_id"])
    except (Problem, ValueError, KeyError, TypeError):
        return ""


@lru_cache(maxsize=200)
def _process_start(pid: int) -> str:
    r = subprocess.run(["ps", "-o", "lstart=", "-p", str(int(pid))], capture_output=True, text=True, env={**os.environ, "LC_ALL": "C"})
    return datetime.strptime(r.stdout.strip(), "%a %b %d %H:%M:%S %Y").astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def screen(target: str, colors=False) -> str:
    """What the terminal shows now. Older lines are not read, because Herdr scrolls the user's terminal to get them."""
    text = _run("agent", "read", _agent(target), "--source", "visible", *(["--format", "ansi"] if colors else []))
    text = "\n".join(line.rstrip() for line in text.splitlines()).strip("\n")
    return re.sub(r"\n{4,}", "\n\n\n", text)  # an agent leaves many empty lines above its input field


def send(target: str, text: str) -> None:
    """Send a message with Enter. Herdr refuses if the agent waits at a question."""
    try:
        _run("agent", "prompt", _agent(target), text)
    except Problem as e:
        if e.code == "agent_blocked":
            raise Problem("Not sent: the agent waits at a question. Answer it with the keys.", e.code) from None
        raise


def type_text(target: str, text: str) -> None:
    """Type one line without Enter, for example in the text field of a question."""
    _run("pane", "send-text", _agent(target), " ".join(text.split()))


def press(target: str, keys: list[str]) -> None:
    if not keys or not set(keys) <= KEYS:
        raise Problem("The page cannot press this key.")
    _run("agent", "send-keys", _agent(target), *keys)
