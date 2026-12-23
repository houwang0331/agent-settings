#!/usr/bin/env python3
"""PreToolUse hook: block file edits in a main clone under ~/repos.

The edit tools of both agents are checked fully. For shell commands it only sees common forms with a literal path
(`>`, `>>`, `tee`, `sed -i`, `perl -i`), so it can miss some changes.
"""
import json
import re
import shlex
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "lib"))
import tasklib as T  # noqa: E402

PATCH_FILE = re.compile(r"^\*\*\* (?:Add File|Update File|Delete File|Move to): (.+)$", re.M)


def main_clone(path: str, cwd: str) -> Path | None:
    """The main clone that contains path. In a worktree .git is a file, so worktrees are not matched."""
    p = (Path(cwd or "/") / Path(path).expanduser()).resolve()  # follows links such as ~/.claude/settings.json
    try:
        parts = p.relative_to(T.REPOS.resolve()).parts
    except ValueError:
        return None
    clone = T.REPOS.resolve() / parts[0] if parts else None
    return clone if clone and (clone / ".git").is_dir() and ".git" not in parts else None


def shell_targets(command: str) -> list[str]:
    try:
        lex = shlex.shlex(command, posix=True, punctuation_chars="<>|&;()\n")
        lex.whitespace, lex.whitespace_split = " \t\r", True
        words = list(lex)
    except ValueError:
        return []
    out, segment = [], []

    def close(seg):
        if not seg:
            return
        name, args = Path(seg[0]).name, [w for w in seg[1:] if not w.startswith("-")]
        if name == "tee":
            out.extend(args)
        elif name in ("sed", "perl") and any(re.match(r"-[a-zA-Z]*i|--in-place", w) for w in seg[1:]):
            out.extend(args)
    skip = False
    for i, w in enumerate(words):
        if skip:
            skip = False
        elif set(w) <= set("<>&") and ">" in w:
            if i + 1 < len(words) and not words[i + 1].isdigit():
                out.append(words[i + 1])
            skip = True
        elif w and set(w) <= set("|&;()\n"):
            close(segment)
            segment = []
        else:
            segment.append(w)
    close(segment)
    return [t.replace("$HOME", str(T.HOME)).replace("${HOME}", str(T.HOME)) for t in out]


def main() -> int:
    try:
        payload = json.load(sys.stdin)
        tool, inp, cwd = payload.get("tool_name", ""), payload.get("tool_input") or {}, payload.get("cwd", "")
        if tool == "Bash":
            targets = shell_targets(inp.get("command", ""))
        elif tool == "apply_patch":
            targets = [t.strip() for t in PATCH_FILE.findall(inp.get("command", ""))]
        else:
            targets = [inp.get("file_path") or inp.get("notebook_path") or ""]
        for t in filter(None, targets):
            clone = main_clone(t, cwd)
            if clone:
                print(json.dumps({"hookSpecificOutput": {
                    "hookEventName": "PreToolUse", "permissionDecision": "deny",
                    "permissionDecisionReason": f"{t} is in the main clone {clone}. The user's rule is to change code only "
                    "in a git worktree. Use the worktree skill, then make this change in the worktree. "
                    "Do not make the change in the main clone in another way."}}))
                return 0
    except Exception as e:  # a bug here must not stop all work
        print(f"guard_hook: {e}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
