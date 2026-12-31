"""Hooks of Codex sessions that run in the shared process `codex app-server`, which has the variables of the terminal that started it."""
import base64
import hashlib
import json
import socketserver
import struct
import subprocess
import sys
import tempfile
import threading

from test_sessions import SessionsBase
from test_tasks import REPO, SID, SID2

# The program in a terminal: it listens on the port of the tool server that it gives to its sessions.
TERMINAL = "import socket, time; s = socket.create_server(('127.0.0.1', 0)); print(s.getsockname()[1], flush=True); time.sleep(600)"


class AppServer(socketserver.BaseRequestHandler):
    """The part of the shared process that answers which tool servers a session has"""

    def handle(self):
        f = self.request.makefile("rb")
        key = ""
        while line := f.readline().decode().strip():
            key = line.partition(": ")[2] if line.lower().startswith("sec-websocket-key") else key
        accept = base64.b64encode(hashlib.sha1((key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode()).digest()).decode()
        self.request.sendall(f"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Accept: {accept}\r\n\r\n".encode())
        while head := f.read(2):
            size = head[1] & 127
            size = struct.unpack(">H", f.read(2))[0] if size == 126 else size
            mask = f.read(4)
            m = json.loads(bytes(c ^ mask[i % 4] for i, c in enumerate(f.read(size))))
            if "id" in m:
                port = self.server.ports.get(m["params"].get("threadId"))
                data = [{"name": "codex_tui", "httpUrl": f"http://127.0.0.1:{port}/mcp"}] if port else []
                text = json.dumps({"id": m["id"], "result": {"data": data}}).encode()
                self.request.sendall(b"\x81\x7e" + struct.pack(">H", len(text)) + text)


class TestSharedProcess(SessionsBase):
    def setUp(self):
        super().setUp()
        short = tempfile.TemporaryDirectory(dir="/tmp")  # the address of a socket has at most 104 characters
        self.addCleanup(short.cleanup)
        server = socketserver.ThreadingUnixStreamServer(f"{short.name}/s", AppServer)
        server.daemon_threads, server.ports = True, {}
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(lambda: (server.shutdown(), server.server_close()))
        control = self.home / ".codex/app-server-control"
        control.mkdir(parents=True)
        (control / "app-server-control.sock").symlink_to(f"{short.name}/s")
        self.ports = server.ports
        (self.home / "app-server").write_text('"$@"\nexit $?\n')

    def terminal(self, sid, pane, **env):
        """Show a session in a terminal. A message in its arguments names another terminal."""
        p = subprocess.Popen([sys.executable, "-c", TERMINAL, "Fix HERDR_PANE_ID=w9:p9 AGENTIC_NO_CODE=1 please"], stdout=subprocess.PIPE, text=True,
                             env={**self.env, "HERDR_PANE_ID": pane, **env})
        self.addCleanup(lambda: (p.kill(), p.wait(), p.stdout.close()))
        self.ports[sid] = int(p.stdout.readline())

    def shared(self, script, *args, sid, **payload):
        """Run a hook as a child of `codex app-server`, which the terminal w1:p1 of a session with --no-code started"""
        r = subprocess.run(["bash", "-c", 'exec -a codex bash app-server "$@"', "x", sys.executable, str(REPO / script), *args], cwd=self.home,
                           input=json.dumps({"session_id": sid, "cwd": str(self.task), **payload}), capture_output=True, text=True,
                           env={**self.env, "HERDR_PANE_ID": "w1:p1", "AGENTIC_NO_CODE": "1"})
        self.assertEqual(r.returncode, 0, r.stderr)
        errors = self.home / "data/agentic-code/hook-errors.log"
        self.assertFalse(errors.exists(), errors.exists() and errors.read_text())
        return r.stdout

    def test_terminal(self):
        """Two sessions in the same folder: each one gets its own terminal, with Chat and Terminal in one row, and a wrong entry is corrected."""
        self.agents(("w1:p1", "codex", "idle"), ("w1:p2", "codex", "idle"))
        links = self.home / "data/agentic-code/web/terminals.json"
        links.write_text(json.dumps({"w1:p1": {"codex": [SID, "2026-12-01T10:00:00Z"]}}))
        for sid, pane in ((SID, "w1:p2"), (SID2, "w1:p1")):
            log = self.home / f".codex/sessions/2026/12/01/rollout-2026-12-01T10-00-00-{sid}.jsonl"
            log.parent.mkdir(parents=True, exist_ok=True)
            rows = [("session_meta", {"id": sid, "cwd": str(self.task)}),
                    ("event_msg", {"type": "item_completed", "item": {"type": "UserMessage", "content": [{"type": "text", "text": f"Hello {pane}"}]}})]
            log.write_text("".join(json.dumps({"timestamp": "2026-12-01T10:00:00Z", "type": t, "payload": p}) + "\n" for t, p in rows))
            self.terminal(sid, pane)
            self.shared("session-history/save_sessions.py", "hook", "--tool", "codex", sid=sid, hook_event_name="Stop", transcript_path=str(log))
            self.shared("hooks/page_hook.py", "--tool", "codex", sid=sid, hook_event_name="Stop", last_assistant_message="")
        self.assertEqual({p: r["codex"][0] for p, r in json.loads(links.read_text()).items() if r}, {"w1:p2": SID, "w1:p1": SID2})
        self.assertEqual({k: (s["pane"], s["session"], s["status"]) for k, s in self.sessions().items()},
                         {SID: ("w1:p2", SID, "idle"), SID2: ("w1:p1", SID2, "idle")})
        self.assertEqual(self.watch(chat=SID)["chat"]["messages"][0]["text"], "Hello w1:p2")

    def test_no_code(self):
        """--no-code counts only for the session that was started with it, and not for the others in the shared process."""
        self.terminal(SID, "w1:p1", AGENTIC_NO_CODE="1")
        self.terminal(SID2, "w1:p2")
        edit = {"tool_name": "apply_patch", "tool_input": {"command": f"*** Begin Patch\n*** Update File: {self.home}/wt/app/one/a.txt\n"}}
        self.assertIn("may not change code", self.shared("hooks/guard_hook.py", sid=SID, **edit))
        self.assertEqual(self.shared("hooks/guard_hook.py", sid=SID2, **edit), "")
        for sid in (SID, SID2):
            self.shared("hooks/task_hook.py", "record", "--tool", "codex", sid=sid, hook_event_name="Stop")
        records = json.loads((self.task / "sessions.json").read_text())
        self.assertEqual([records[s].get("no_code") for s in (SID, SID2)], [True, None])
        self.assertIn("--no-daemon", self.run_script("bin/p", "task", "demo", "one", "--codex", "--no-code", "--no-open"))
