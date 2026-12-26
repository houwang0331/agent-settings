import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import save_sessions as A  # noqa: E402

SID = "11111111-2222-3333-4444-555555555555"
CSID = "01a1b949-698a-7ae2-b360-898e90cabe63"


def jl(*records):
    return "".join(json.dumps(r) + "\n" for r in records)


def claude_fixture(base: Path) -> Path:
    proj = base / ".claude" / "projects" / "-Users-x-proj"
    proj.mkdir(parents=True)
    usage = {"input_tokens": 3, "output_tokens": 9}
    main = proj / f"{SID}.jsonl"
    main.write_text(jl(
        {"type": "mode", "mode": "normal", "sessionId": SID},
        {"type": "user", "uuid": "u1", "timestamp": "2026-11-07T10:00:00Z", "cwd": "/Users/x/proj",
         # fake key built from parts so GitHub secret scanning doesn't flag the repo
         "message": {"role": "user", "content": "deploy with key " + "sk-" + "ant-api03-" + "x" * 24}},
        {"type": "assistant", "uuid": "a1", "timestamp": "2026-11-07T10:00:01Z", "cwd": "/Users/x/proj",
         "message": {"id": "msg_1", "model": "claude-opus-5-5", "usage": usage,
                     "content": [{"type": "thinking", "thinking": "hmm"}]}},
        {"type": "assistant", "uuid": "a2", "timestamp": "2026-11-07T10:00:02Z", "cwd": "/Users/x/proj",
         "message": {"id": "msg_1", "model": "claude-opus-5-5", "usage": usage,
                     "content": [{"type": "tool_use", "id": "toolu_1", "name": "Bash",
                                  "input": {"command": "export API_KEY=abc123def456ghi"}}]}},
        {"type": "user", "uuid": "u2", "timestamp": "2026-11-07T10:00:03Z",
         "message": {"role": "user", "content": [
             {"type": "tool_result", "tool_use_id": "toolu_1", "content": "boom", "is_error": True}]}},
        {"type": "assistant", "uuid": "a2", "timestamp": "2026-11-07T10:00:02Z",  # duplicate uuid
         "message": {"id": "msg_1", "content": [{"type": "text", "text": "dup"}]}},
        {"type": "brand-new-record", "timestamp": "2026-11-07T10:00:04Z", "x": 1},
    ))
    sub = proj / SID / "subagents"
    sub.mkdir(parents=True)
    (sub / "agent-a.jsonl").write_text(jl(
        {"type": "assistant", "uuid": "s1", "timestamp": "2026-11-07T10:00:02.500Z",
         "message": {"id": "msg_s", "content": [{"type": "text", "text": "subagent reply"}]}},
    ))
    tr = proj / SID / "tool-results"
    tr.mkdir()
    (tr / "big.txt").write_text("token: ghp_" + "a" * 36)
    return main


def codex_fixture(base: Path) -> Path:
    d = base / ".codex" / "sessions" / "2026" / "11" / "07"
    d.mkdir(parents=True)
    f = d / f"rollout-2026-11-07T19-52-38-{CSID}.jsonl"
    exec_js = 'text(await tools.exec_command({cmd:"ls -la \\"my dir\\"",max_output_tokens:2200}));'
    f.write_text(jl(
        {"timestamp": "2026-11-07T19:52:38Z", "type": "session_meta", "payload": {"id": CSID, "cwd": "/w"}},
        {"timestamp": "2026-11-07T19:52:39Z", "type": "event_msg",
         "payload": {"type": "thread_settings_applied", "thread_settings": {"model": "gpt-x"}}},
        {"timestamp": "2026-11-07T19:52:40Z", "type": "response_item",
         "payload": {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "<env/>"}]}},
        {"timestamp": "2026-11-07T19:52:40Z", "type": "event_msg",
         "payload": {"type": "item_completed", "item": {"type": "UserMessage", "content": [{"type": "text", "text": "hi"}]}}},
        {"timestamp": "2026-11-07T19:52:41Z", "type": "response_item",
         "payload": {"type": "reasoning", "summary": [], "encrypted_content": "gAAAA"}},
        {"timestamp": "2026-11-07T19:52:42Z", "type": "response_item",
         "payload": {"type": "custom_tool_call", "call_id": "c1", "name": "exec", "input": exec_js}},
        {"timestamp": "2026-11-07T19:52:43Z", "type": "response_item",
         "payload": {"type": "custom_tool_call_output", "call_id": "c1",
                     "output": [{"type": "input_text", "text": "Script completed"}]}},
        {"timestamp": "2026-11-07T19:52:44Z", "type": "response_item",
         "payload": {"type": "function_call", "call_id": "c2", "name": "shell",
                     "arguments": json.dumps({"command": ["bash", "-lc", "pwd"]})}},
        {"timestamp": "2026-11-07T19:52:45Z", "type": "response_item",
         "payload": {"type": "function_call_output", "call_id": "c2",
                     "output": {"content": "denied", "success": False}}},
        {"timestamp": "2026-11-07T19:52:46Z", "type": "token_usage_record",
         "payload": {"response_id": "r1", "usage": {"input_tokens": 5}}},
        {"timestamp": "2026-11-07T19:52:47Z", "type": "response_item",
         "payload": {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": "done"}]}},
        {"timestamp": "2026-11-07T19:52:48Z", "type": "future_thing", "payload": {}},
    ))
    return f


class SaveSessionsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.root = self.base / "history"

    def tearDown(self):
        self.tmp.cleanup()

    def events(self, res):
        return [json.loads(l) for l in Path(res["normalized"]).read_text().splitlines()]

    def test_last_reply(self):
        log = claude_fixture(self.base)
        n = len(self.events(A.save_session(log, self.root)))
        ev = self.events(A.save_session(log, self.root, "claude", "New answer, password=abc12345678"))
        self.assertEqual((len(ev), ev[-1]["kind"], ev[-1]["output"]), (n + 1, "reply", "New answer, password=[REDACTED]"))
        with open(log, "a") as f:
            f.write(json.dumps({"type": "assistant", "uuid": "last", "timestamp": "2099-01-01T00:00:00Z",
                                "message": {"id": "last", "content": [{"type": "text", "text": "New answer"}]}}) + "\n")
        self.assertEqual(len(self.events(A.save_session(log, self.root, "claude", "New answer"))), n + 1)

    def test_compact_summary_is_not_a_prompt(self):
        log = claude_fixture(self.base)
        for n, content in enumerate(["Summary: use tar", [{"type": "text", "text": "Summary: use tar"}]]):
            with open(log, "a") as f:
                f.write(jl({"type": "user", "uuid": f"c{n}", "timestamp": "2026-11-07T10:00:05Z", "isCompactSummary": True,
                            "message": {"role": "user", "content": content}}))
        ev = self.events(A.save_session(log, self.root))
        self.assertEqual(sum(e["kind"] == "prompt" for e in ev), 1)
        self.assertEqual([e["input"]["summary"] for e in ev if e["name"] == "user:compact-summary"], ["Summary: use tar"] * 2)

    def test_claude(self):
        res = A.save_session(claude_fixture(self.base), self.root)
        self.assertEqual(res["tool"], "claude")
        self.assertIn(f"/raw/claude/", res["raw"])
        self.assertTrue(res["normalized"].endswith(f"/claude-{SID}.jsonl"))
        ev = self.events(res)
        keys = {"v", "tool", "session_id", "ts", "kind", "call_id", "name", "input", "output",
                "is_error", "model", "cwd"}
        self.assertTrue(all(set(e) - {"subagent"} == keys for e in ev))
        self.assertEqual([e["output"] for e in ev if e.get("subagent") and e["kind"] == "reply"], ["subagent reply"])
        kinds = [e["kind"] for e in ev]
        self.assertEqual(kinds.count("tokens"), 1, "usage repeated per block must count once")
        self.assertNotIn("dup", [e["output"] for e in ev])
        call = next(e for e in ev if e["kind"] == "tool_call")
        self.assertEqual(call["input"]["command"], "export API_KEY=[REDACTED]")
        self.assertEqual(call["model"], "claude-opus-5-5")
        self.assertEqual(call["cwd"], "/Users/x/proj")
        result = next(e for e in ev if e["kind"] == "tool_result")
        self.assertEqual((result["call_id"], result["is_error"]), ("toolu_1", True))
        prompt = next(e for e in ev if e["kind"] == "prompt")
        self.assertNotIn("sk-ant", prompt["input"]["text"])
        # subagent reply folded in, ordered by timestamp
        i_sub = next(i for i, e in enumerate(ev) if e["output"] == "subagent reply")
        self.assertLess(kinds.index("tool_call"), i_sub)
        self.assertLess(i_sub, kinds.index("tool_result"))
        unk = [e for e in ev if e["kind"] == "unknown"]
        self.assertEqual(len(unk), 1)
        self.assertEqual(unk[0]["input"]["raw"]["type"], "brand-new-record")
        # raw copy: secrets removed, still valid JSON, sidecar files kept
        raw = Path(res["raw"])
        text = (raw / f"{SID}.jsonl").read_text()
        self.assertNotIn("sk-ant-api03", text)
        [json.loads(l) for l in text.splitlines()]
        self.assertTrue((raw / SID / "subagents" / "agent-a.jsonl").is_file())
        self.assertNotIn("ghp_", (raw / SID / "tool-results" / "big.txt").read_text())

    def test_codex(self):
        res = A.save_session(codex_fixture(self.base), self.root)
        self.assertEqual((res["tool"], res["session_id"]), ("codex", CSID))
        ev = self.events(res)
        kinds = [e["kind"] for e in ev]
        self.assertEqual(kinds.count("prompt"), 1)  # injected role:user context is meta
        self.assertNotIn("thinking", kinds)  # encrypted reasoning skipped
        calls = [e for e in ev if e["kind"] == "tool_call"]
        self.assertEqual(calls[0]["input"]["command"], 'ls -la "my dir"')
        self.assertEqual(calls[1]["input"]["command"], "pwd")
        self.assertTrue(all(e["model"] == "gpt-x" for e in calls))
        results = [e for e in ev if e["kind"] == "tool_result"]
        self.assertEqual([r["is_error"] for r in results], [False, True])
        self.assertEqual(sum(e["kind"] == "unknown" for e in ev), 1)
        self.assertEqual(res["unknown"], 1)

    def test_secret_redaction_keeps_ordinary_text(self):
        s = '{"input_tokens":20339,"max_output_tokens":2200,"text":"the token budget is fine"}'
        self.assertEqual(A.redact(s), s)
        self.assertEqual(A.redact('Authorization: Bearer abcdefghijklmnop1234'),
                         "Authorization: Bearer [REDACTED]")
        self.assertEqual(A.redact('{\\"password\\": \\"hunter22x\\"}'), '{\\"password\\": \\"[REDACTED]\\"}')

    def test_hook_mode_and_sweep(self):
        main = claude_fixture(self.base)
        codex_fixture(self.base)
        sys.stdin = io.StringIO(json.dumps({"transcript_path": str(main), "hook_event_name": "Stop"}))
        try:
            self.assertEqual(A.main(["--root", str(self.root), "hook"]), 0)
        finally:
            sys.stdin = sys.__stdin__
        self.assertTrue(list((self.root / "normalized").rglob(f"claude-{SID}.jsonl")))
        # a bad payload is logged, never raised
        sys.stdin = io.StringIO("not json")
        try:
            self.assertEqual(A.main(["--root", str(self.root), "hook"]), 0)
        finally:
            sys.stdin = sys.__stdin__
        self.assertIn("ERROR", (self.root / "save.log").read_text())
        args = (self.root, self.base / ".claude" / "projects", self.base / ".codex" / "sessions")
        self.assertEqual(len(A.sweep(*args, force=False)), 2)
        self.assertEqual(len(A.sweep(*args, force=False)), 0, "unchanged sessions are skipped")
        self.assertEqual(len(A.sweep(*args, force=True)), 2)


if __name__ == "__main__":
    unittest.main()
