#!/usr/bin/env python3
"""Save the history of Claude Code and Codex sessions: a redacted raw copy plus one normalized format.

Layout (see DESIGN.md):
  <root>/raw/<tool>/<date>/<session-id>/                exact copy, with secrets removed
  <root>/normalized/<date>/<tool>-<session-id>.jsonl    one format for both tools

Usage:
  save_sessions.py hook            # read a hook payload on stdin, save its transcript_path
  save_sessions.py file PATH...    # save specific native log files
  save_sessions.py all [--force]   # sweep ~/.claude/projects and ~/.codex/sessions
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import sys
import tempfile
import traceback
from datetime import datetime, timezone
from pathlib import Path

FORMAT_VERSION = 4  # 2: "subagent" on events of a subagent, and the title of a session in "input". 3: a compact summary is "meta".
# 4: a message that the user sends while Claude Code works is a "prompt"
HOME = Path.home()
DEFAULT_ROOT = Path(os.environ.get("SESSION_HISTORY_ROOT", HOME / "data" / "agentic-code" / "session-history"))
CLAUDE_DIR = HOME / ".claude" / "projects"
CODEX_DIR = HOME / ".codex" / "sessions"

# --------------------------------------------------------------------------- redaction

# Replacements never contain quotes or backslashes, so redacted JSONL stays valid JSON.
REDACTED = "[REDACTED]"
_SECRET_PATTERNS = [
    re.compile(r"-----BEGIN[A-Z ]*PRIVATE KEY-----.*?-----END[A-Z ]*PRIVATE KEY-----", re.S),
    re.compile(r"\bsk-(?:ant-|proj-)?[A-Za-z0-9_-]{20,}"),
    re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{30,}"),
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{40,}"),
    re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"),
    re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}"),
    re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b"),
    re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}"),  # JWT
]
_BEARER = re.compile(r"(?i)(\bbearer\s+)[A-Za-z0-9._~+/-]{16,}=*")
# key = value / "key": "value" (also JSON-escaped \"key\": \"value\"); value must contain a digit.
_KEYVAL = re.compile(
    r"(?i)(\b(?:api[_-]?key|secret(?:[_-]?key)?|access[_-]?token|auth[_-]?token|token|password|passwd|"
    r"client[_-]?secret|access[_-]?key)\\?[\"']?\s*[:=]\s*\\?[\"']?)"
    r"(?=[^\s\"'\\,;&]*\d)[^\s\"'\\,;&]{8,}"
)


def redact(text: str) -> str:
    for pat in _SECRET_PATTERNS:
        text = pat.sub(REDACTED, text)
    text = _BEARER.sub(lambda m: m.group(1) + REDACTED, text)
    return _KEYVAL.sub(lambda m: m.group(1) + REDACTED, text)


def copy_redacted(src: Path, dst: Path) -> str | None:
    """Copy src to dst with secrets removed. Returns the redacted text (None for binary files)."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    data = src.read_bytes()
    try:
        text = redact(data.decode("utf-8"))
    except UnicodeDecodeError:
        _atomic_write_bytes(dst, data)  # binary: copied as-is
        return None
    _atomic_write_bytes(dst, text.encode("utf-8"))
    return text


def _atomic_write_bytes(dst: Path, data: bytes) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=dst.parent, prefix=".tmp-")
    with os.fdopen(fd, "wb") as f:
        f.write(data)
    os.replace(tmp, dst)


# --------------------------------------------------------------------------- normalized events


class Emitter:
    """Collects normalized events for one session, carrying ts/model/cwd forward."""

    def __init__(self, tool: str, session_id: str):
        self.tool, self.session_id = tool, session_id
        self.ts = self.model = self.cwd = ""
        self.subagent = False
        self.events: list[dict] = []

    def emit(self, kind, *, call_id="", name="", input=None, output="", is_error=False, model=None):
        self.events.append({
            "v": FORMAT_VERSION, "tool": self.tool, "session_id": self.session_id, "ts": self.ts,
            "kind": kind, "call_id": call_id or "", "name": name or "", "input": input or {},
            "output": output if isinstance(output, str) else json.dumps(output, ensure_ascii=False),
            "is_error": bool(is_error), "model": model or self.model, "cwd": self.cwd,
            **({"subagent": True} if self.subagent else {}),
        })

    def unknown(self, record, name=""):
        self.emit("unknown", name=name, input={"raw": record})


def _iter_jsonl(text: str):
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            yield json.loads(line)
        except json.JSONDecodeError:
            yield {"__unparseable__": line}


def _text_of(content) -> str:
    """Flatten a string or a list of content blocks into text."""
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for b in content:
            if isinstance(b, str):
                parts.append(b)
            elif isinstance(b, dict):
                if "text" in b:
                    parts.append(str(b["text"]))
                elif b.get("type") in ("image", "input_image"):
                    parts.append("[image]")
                else:
                    parts.append(json.dumps(b, ensure_ascii=False))
        return "\n".join(parts)
    return json.dumps(content, ensure_ascii=False)


# --------------------------------------------------------------------------- Claude Code

CLAUDE_META_TYPES = {
    "system", "attachment", "mode", "permission-mode", "session-owner", "atis-latch", "ai-title",
    "last-prompt", "file-history-snapshot", "file-history-delta", "tools-used", "agent-name",
    "api-request", "api-request-blob", "api-request-shape", "summary", "custom-title",
    "queue-operation", "tag", "pr-link", "data-flow-records", "call-started", "api-request-route",
    "cost-state", "artifact-autoreact-ledger", "artifact-comment-monitor",
}


def _sent_during_turn(a) -> bool:
    """A message that the user sent while the agent worked. Claude Code logs it when the agent reads it, and not as a "user" record."""
    return isinstance(a, dict) and a.get("type") == "queued_command" and a.get("commandMode") == "prompt" and (a.get("origin") or {}).get("kind") == "human"


def normalize_claude(em: Emitter, text: str, seen: set) -> None:
    for r in _iter_jsonl(text):
        if "__unparseable__" in r:
            em.unknown(r, "unparseable")
            continue
        uid = r.get("uuid")
        if uid:
            if uid in seen:
                continue
            seen.add(uid)
        em.ts = r.get("timestamp") or em.ts
        em.cwd = r.get("cwd") or em.cwd
        t = r.get("type")
        msg = r.get("message") if isinstance(r.get("message"), dict) else {}

        if t == "user":
            content = msg.get("content")
            if r.get("isMeta"):
                em.emit("meta", name="user:meta")
            elif r.get("isCompactSummary"):  # the agent wrote it, but the log has it as a message of the user
                em.emit("meta", name="user:compact-summary", input={"summary": _text_of(content)})
            elif isinstance(content, str):
                em.emit("prompt", input={"text": content})
            elif isinstance(content, list):
                texts, images = [], 0
                for b in content:
                    bt = b.get("type") if isinstance(b, dict) else None
                    if bt == "tool_result":
                        em.emit("tool_result", call_id=b.get("tool_use_id"),
                                output=_text_of(b.get("content")), is_error=b.get("is_error", False))
                    elif bt == "text":
                        texts.append(b.get("text", ""))
                    elif bt == "image":
                        images += 1
                    else:
                        em.unknown(b, "user:" + str(bt))
                if texts or images:
                    inp = {"text": "\n".join(texts)}
                    if images:
                        inp["images"] = images
                    em.emit("prompt", input=inp)
            else:
                em.unknown(r, "user")

        elif t == "assistant":
            em.model = msg.get("model") or em.model
            for b in msg.get("content") or []:
                bt = b.get("type") if isinstance(b, dict) else None
                if bt == "text":
                    em.emit("reply", output=b.get("text", ""))
                elif bt == "thinking":
                    em.emit("thinking", output=b.get("thinking", ""))
                elif bt == "redacted_thinking":
                    pass  # no readable content
                elif bt in ("tool_use", "server_tool_use"):
                    em.emit("tool_call", call_id=b.get("id"), name=b.get("name"), input=b.get("input") or {})
                elif bt and bt.endswith("_tool_result"):
                    em.emit("tool_result", call_id=b.get("tool_use_id"), name=bt,
                            output=_text_of(b.get("content")))
                else:
                    em.unknown(b, "assistant:" + str(bt))
            # Claude repeats usage on every content-block record of one message: count it once.
            usage, mid = msg.get("usage"), msg.get("id") or r.get("requestId")
            if usage and (mid, "usage") not in seen:
                seen.add((mid, "usage"))
                em.emit("tokens", call_id=mid or "", input=usage)

        elif t == "attachment" and _sent_during_turn(r.get("attachment")):
            em.emit("prompt", input={"text": _text_of(r["attachment"].get("prompt"))})

        elif t in CLAUDE_META_TYPES:
            title = r.get("customTitle") or r.get("aiTitle")
            em.emit("meta", name=t + (":" + r["subtype"] if r.get("subtype") else ""), input={"title": title} if title else None)
        else:
            em.unknown(r, str(t))


# --------------------------------------------------------------------------- Codex

_JS_STR = r"(\"(?:[^\"\\]|\\.)*\"|'(?:[^'\\]|\\.)*'|`(?:[^`\\]|\\.)*`)"
_EXEC_CMD = re.compile(r"exec_command\s*\(\s*\{[^{}]*?\b(?:cmd|command)\s*:\s*" + _JS_STR, re.S)


def _js_string(lit: str) -> str:
    body = lit[1:-1]
    if lit[0] == '"':
        try:
            return json.loads(lit)
        except json.JSONDecodeError:
            return body
    return re.sub(r"\\(.)", lambda m: {"n": "\n", "t": "\t"}.get(m.group(1), m.group(1)), body)


def codex_exec_commands(js: str) -> list[str]:
    """Shell commands inside the JS input of `exec`, in tools.exec_command({cmd: ...})."""
    return [_js_string(m.group(1)) for m in _EXEC_CMD.finditer(js or "")]


def _command_str(cmd) -> str:
    if isinstance(cmd, list):
        if len(cmd) >= 3 and cmd[1] in ("-lc", "-c"):
            return str(cmd[2])
        return shlex.join(str(c) for c in cmd)
    return str(cmd)


CODEX_TOP_META = {"session_meta", "turn_context", "world_state"}
CODEX_ITEM_META = {"configuration_update", "additional_tools"}


def normalize_codex(em: Emitter, text: str, seen: set) -> None:
    for r in _iter_jsonl(text):
        if "__unparseable__" in r:
            em.unknown(r, "unparseable")
            continue
        em.ts = r.get("timestamp") or em.ts
        t, p = r.get("type"), r.get("payload") if isinstance(r.get("payload"), dict) else {}
        pt = p.get("type")

        if t in CODEX_TOP_META:
            em.cwd = p.get("cwd") or em.cwd
            em.model = p.get("model") or em.model
            em.emit("meta", name=t)

        elif t == "token_usage_record":
            em.emit("tokens", call_id=p.get("response_id", ""), input=p.get("usage") or {},
                    model=p.get("model"))

        elif t == "event_msg":
            item = p.get("item") if isinstance(p.get("item"), dict) else {}
            if pt == "thread_settings_applied":
                em.model = (p.get("thread_settings") or {}).get("model") or em.model
            if pt == "item_completed" and item.get("type") == "UserMessage":
                em.emit("prompt", input={"text": _text_of(item.get("content"))})
            else:  # other events duplicate response_items (AgentMessage, token_count, ...)
                em.emit("meta", name="event_msg:" + str(item.get("type") or pt))

        elif t == "response_item":
            if pt == "message":
                if p.get("role") == "assistant":
                    em.emit("reply", output=_text_of(p.get("content")))
                else:  # developer/system/user context injected by the harness
                    em.emit("meta", name="message:" + str(p.get("role")))
            elif pt == "custom_tool_call":
                inp = {"code": p.get("input", "")}
                if p.get("name") == "exec":
                    cmds = codex_exec_commands(p.get("input", ""))
                    if cmds:
                        inp["command"] = "\n".join(cmds)
                em.emit("tool_call", call_id=p.get("call_id"), name=p.get("name"), input=inp)
            elif pt == "function_call":
                raw = p.get("arguments")
                try:
                    inp = json.loads(raw) if isinstance(raw, str) else (raw or {})
                except json.JSONDecodeError:
                    inp = {"arguments": raw}
                if not isinstance(inp, dict):
                    inp = {"arguments": inp}
                for key in ("cmd", "command"):
                    if key in inp:
                        inp["command"] = _command_str(inp[key])
                        break
                em.emit("tool_call", call_id=p.get("call_id"), name=p.get("name"), input=inp)
            elif pt == "local_shell_call":
                action = p.get("action") or {}
                em.emit("tool_call", call_id=p.get("call_id") or p.get("id"), name="local_shell",
                        input={**action, "command": _command_str(action.get("command", ""))})
            elif pt == "web_search_call":
                em.emit("tool_call", call_id=p.get("id"), name="web_search", input=p.get("action") or {})
            elif isinstance(pt, str) and pt.endswith("_output"):
                out = p.get("output")
                is_err = False
                if isinstance(out, dict):  # {"content": ..., "success": bool}
                    is_err = out.get("success") is False
                    out = out.get("content", out)
                em.emit("tool_result", call_id=p.get("call_id"), output=_text_of(out), is_error=is_err)
            elif pt == "reasoning":
                summary = _text_of(p.get("summary"))
                if summary:  # the full reasoning is encrypted, so only a summary is kept
                    em.emit("thinking", output=summary)
            elif pt in CODEX_ITEM_META:
                em.emit("meta", name=pt)
            else:
                em.unknown(r, "response_item:" + str(pt))
        else:
            em.unknown(r, str(t))


# --------------------------------------------------------------------------- saving

_UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")


def _local_date(iso_ts: str, fallback: Path) -> str:
    try:
        return datetime.fromisoformat(iso_ts.replace("Z", "+00:00")).astimezone().strftime("%Y-%m-%d")
    except (ValueError, AttributeError):
        return datetime.fromtimestamp(fallback.stat().st_mtime).strftime("%Y-%m-%d")


def _ts_key(iso_ts: str) -> float:
    # String order is wrong for mixed precision ("...02.5Z" < "...02Z"), so compare real times.
    try:
        return datetime.fromisoformat(iso_ts.replace("Z", "+00:00")).timestamp()
    except (ValueError, AttributeError):
        return 0.0


def _first_ts(text: str) -> str:
    for r in _iter_jsonl(text):
        ts = r.get("timestamp")
        if ts:
            return ts
    return ""


def detect_tool(path: Path) -> str:
    s = str(path)
    if "/.codex/" in s or path.name.startswith("rollout-"):
        return "codex"
    return "claude"


def add_last_reply(em: Emitter, reply: str) -> None:
    """Add the response that the hook received, if the log does not have it yet. The next save has it from the log."""
    reply = redact(reply)
    for e in reversed(em.events):
        if e["kind"] == "prompt" and not e.get("subagent"):
            break
        if e["kind"] == "reply" and reply.strip() in e["output"]:
            return
    em.subagent = False
    em.ts = datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
    em.emit("reply", output=reply)


def save_session(path: Path, root: Path, tool: str | None = None, last_reply: str = "") -> dict:
    path = Path(path).expanduser()
    tool = tool or detect_tool(path)
    text = path.read_text("utf-8", errors="replace")
    first_ts = _first_ts(text)
    date = _local_date(first_ts, path)

    if tool == "claude":
        sid = path.stem
        sidecar = path.with_suffix("")  # <id>/subagents/, <id>/tool-results/
    else:
        sid = None
        for r in _iter_jsonl(text):
            if r.get("type") == "session_meta":
                sid = (r.get("payload") or {}).get("id")
                break
        if not sid:
            m = _UUID.findall(path.name)
            sid = m[-1] if m else path.stem
        sidecar = None

    raw_dir = root / "raw" / tool / date / sid
    main_text = copy_redacted(path, raw_dir / path.name) or ""
    extra_texts = []
    if sidecar and sidecar.is_dir():
        for f in sorted(sidecar.rglob("*")):
            if f.is_file():
                t = copy_redacted(f, raw_dir / f.relative_to(sidecar.parent))
                if t is not None and f.suffix == ".jsonl" and "subagents" in f.parts:
                    extra_texts.append(t)

    em = Emitter(tool, sid)
    seen: set = set()
    if tool == "claude":
        normalize_claude(em, main_text, seen)
        em.subagent = True
        for t in extra_texts:  # subagent sessions, folded into the parent session
            em.ts = ""
            normalize_claude(em, t, seen)
        em.events.sort(key=lambda e: _ts_key(e["ts"]))  # stable: keeps file order within a timestamp
    else:
        normalize_codex(em, main_text, seen)

    if last_reply.strip():
        add_last_reply(em, last_reply)
    out = root / "normalized" / date / f"{tool}-{sid}.jsonl"
    body = "".join(json.dumps(e, ensure_ascii=False) + "\n" for e in em.events)
    _atomic_write_bytes(out, body.encode("utf-8"))
    unknown = sum(1 for e in em.events if e["kind"] == "unknown")
    return {"tool": tool, "session_id": sid, "events": len(em.events), "unknown": unknown,
            "raw": str(raw_dir), "normalized": str(out)}


def _log(root: Path, line: str) -> None:
    root.mkdir(parents=True, exist_ok=True)
    with open(root / "save.log", "a", encoding="utf-8") as f:
        f.write(f"{datetime.now().isoformat(timespec='seconds')} {line}\n")


def _summary(res: dict) -> str:
    return f"{res['tool']} {res['session_id']}: {res['events']} events, {res['unknown']} unknown"


def _source_mtime(path: Path, tool: str) -> float:
    m = path.stat().st_mtime
    side = path.with_suffix("")
    if tool == "claude" and side.is_dir():
        m = max([m] + [f.stat().st_mtime for f in side.rglob("*") if f.is_file()])
    return m


def sweep(root: Path, claude_dir: Path, codex_dir: Path, force: bool) -> list[dict]:
    targets = [(p, "claude") for p in sorted(claude_dir.glob("*/*.jsonl"))]
    targets += [(p, "codex") for p in sorted(codex_dir.rglob("rollout-*.jsonl"))]
    stamp = root / ".sweep-state.json"
    try:
        state = json.loads(stamp.read_text())
    except (OSError, ValueError):
        state = {}
    results = []
    for p, tool in targets:
        mtime = _source_mtime(p, tool)
        if not force and state.get(str(p)) == mtime:
            continue
        res = save_session(p, root, tool)
        state[str(p)] = mtime
        results.append(res)
    _atomic_write_bytes(stamp, json.dumps(state, indent=0).encode())
    return results


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--root", type=Path, default=DEFAULT_ROOT, help="history root (default %(default)s)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    h = sub.add_parser("hook", help="save the transcript_path from a hook payload on stdin")
    h.add_argument("--tool", choices=["claude", "codex"])
    f = sub.add_parser("file", help="save specific native log files")
    f.add_argument("paths", nargs="+", type=Path)
    f.add_argument("--tool", choices=["claude", "codex"])
    a = sub.add_parser("all", help="save every session under the native log directories")
    a.add_argument("--force", action="store_true", help="save unchanged sessions too")
    a.add_argument("--claude-dir", type=Path, default=CLAUDE_DIR)
    a.add_argument("--codex-dir", type=Path, default=CODEX_DIR)
    args = ap.parse_args(argv)
    root = args.root.expanduser()

    if args.cmd == "hook":
        # A hook must never break the agent session: log failures and exit 0.
        try:
            payload = json.load(sys.stdin)
            tp = payload.get("transcript_path")
            if tp and Path(tp).expanduser().is_file():
                _log(root, _summary(save_session(Path(tp), root, args.tool, payload.get("last_assistant_message") or "")))
        except Exception:
            _log(root, "ERROR " + traceback.format_exc().replace("\n", " | "))
        return 0

    results = ([save_session(p, root, args.tool) for p in args.paths] if args.cmd == "file"
               else sweep(root, args.claude_dir.expanduser(), args.codex_dir.expanduser(), args.force))
    for res in results:
        line = _summary(res)
        print(line)
        _log(root, line)
    total_unknown = sum(r["unknown"] for r in results)
    print(f"{len(results)} session(s) saved to {root}; {total_unknown} unknown event(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
