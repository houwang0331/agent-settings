"""The environment of a Codex session, for its hooks.

`codex` without `-c` or `--no-daemon` runs its sessions in one process for all terminals, `codex app-server`. The hooks then get the
variables of the terminal that started this process first, and not those of their own terminal. Standard library only.
"""
from __future__ import annotations

import base64
import json
import os
import re
import socket
import struct
import subprocess
import traceback

import tasklib as T

NAMES = ("HERDR_PANE_ID", "AGENTIC_NO_CODE", "CLAUDE_CODE_SESSION_ATTENDED", "CLAUDE_PROJECT_DIR")  # what the hooks read about one session
SHARED = re.compile(r"\S*codex app-server( |$)")
SHELLS = {"sh", "bash", "zsh", "dash"}
SOCKET = T.HOME / ".codex" / "app-server-control" / "app-server-control.sock"
SECONDS = 2


def _ps(pid: int, *options: str) -> str:
    return subprocess.run(["ps", *options, "-p", str(pid)], capture_output=True, text=True, timeout=SECONDS).stdout.strip()


def shared() -> bool:
    """True if the shared process of Codex runs this hook. There can be a shell between the two."""
    pid = os.getppid()
    for _ in range(4):
        parent, _, command = _ps(pid, "-ww", "-o", "ppid=,command=").partition(" ")
        if not command or os.path.basename(command.split()[0]).lstrip("-") not in SHELLS:
            return bool(SHARED.match(command.strip()))
        pid = int(parent)
    return False


def _ask(method: str, params: dict) -> dict:
    """One question to the shared process. It speaks JSON-RPC in a WebSocket."""
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
        s.settimeout(SECONDS)
        s.connect(os.path.realpath(SOCKET))  # the link can be too long for a socket address
        f = s.makefile("rb")

        def send(message: dict) -> None:
            data, mask = json.dumps(message).encode(), os.urandom(4)
            size = bytes([128 | len(data)]) if len(data) < 126 else b"\xfe" + struct.pack(">H", len(data))
            s.sendall(b"\x81" + size + mask + bytes(c ^ mask[i % 4] for i, c in enumerate(data)))

        def answer(number: int) -> dict:
            data = b""
            while True:
                head = f.read(2)
                if len(head) < 2:
                    raise ConnectionError("Codex closed the connection")
                size = head[1] & 127
                if size > 125:
                    size = int.from_bytes(f.read(2 if size == 126 else 8), "big")
                part = f.read(size)
                if head[0] & 15 > 2:  # ping, pong or close
                    continue
                data += part
                if head[0] & 128:
                    message, data = json.loads(data), b""
                    if message.get("id") == number and "method" not in message:
                        return message["result"]

        s.sendall(b"GET / HTTP/1.1\r\nHost: localhost\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Version: 13\r\n"
                  b"Sec-WebSocket-Key: " + base64.b64encode(os.urandom(16)) + b"\r\n\r\n")
        while f.readline().strip():
            pass
        send({"id": 1, "method": "initialize", "params": {"clientInfo": {"name": "agent-settings", "version": "1"}}})
        answer(1)
        send({"method": "initialized"})
        send({"id": 2, "method": method, "params": params})
        return answer(2)


def _terminal(session: str) -> dict[str, str]:
    """NAMES in the environment of the program that shows this session in a terminal, or {} if no terminal shows it.

    That program gives each of its sessions the tool server `codex_tui`. Only the program listens on the port of this server.
    """
    servers = _ask("mcpServerStatus/list", {"threadId": session, "serverName": "codex_tui", "detail": "toolsAndAuthOnly"})["data"]
    port = re.match(r"http://127\.0\.0\.1:(\d+)", (servers[0].get("httpUrl") or "") if servers else "")
    if not port:
        return {}
    pids = subprocess.run(["lsof", "-nP", "-t", f"-iTCP:{port[1]}", "-sTCP:LISTEN"], capture_output=True, text=True, timeout=SECONDS).stdout.split()
    if not pids:
        return {}
    # Without its arguments, because a message to the agent can have the same words.
    text = _ps(pids[0], "eww", "-o", "command=").removeprefix(_ps(pids[0], "-ww", "-o", "command="))
    return {name: value for name, value in re.findall(r"(?:^|\s)(\w+)=(\S+)", text) if name in NAMES}


def own_environment(session: str) -> None:
    """Give this hook the variables of the terminal of its session. Call it first in each hook. It changes nothing for Claude Code.

    Without an answer the variables are removed: no terminal is better than the wrong one.
    """
    try:
        if not SOCKET.exists() or not shared():
            return
        for name in NAMES:
            os.environ.pop(name, None)
        os.environ.update(_terminal(session))
    except Exception:  # a hook must never break the session
        T.DATA.mkdir(parents=True, exist_ok=True)
        with open(T.DATA / "hook-errors.log", "a", encoding="utf-8") as f:
            f.write(f"{T.now()} codex terminal of {session}\n{traceback.format_exc()}\n")
