#!/usr/bin/env python3
"""PreToolUse hook: block file edits in a main clone under ~/repos, in every worktree if the agent may not change code, and in
agent-settings and tool-settings if the session belongs to another project.

The edit tools of both agents are checked fully. For shell commands it only sees common forms (`>`, `>>`, `tee`, `sed -i`,
`perl -i`), also after `cd <folder>` and with a path in a variable of the same command. It misses other changes, such as cp or Python.
"""
import json
import os
import re
import shlex
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "lib"))
import codexlib  # noqa: E402
import tasklib as T  # noqa: E402

PATCH_FILE = re.compile(r"^\*\*\* (?:Add File|Update File|Delete File|Move to): (.+)$", re.M)


def main_clone(path: str, cwd: str) -> Path | None:
    """The main clone that contains path. In a worktree .git is a file, so worktrees are not matched."""
    p = (Path(cwd or "/") / Path(path).expanduser()).resolve()  # follows links such as ~/.claude/settings.json
    try:
        parts = p.relative_to(T.REPOS.resolve()).parts
    except ValueError:
        return None
    n = 2 if parts and T.HALF_YEAR.match(parts[0]) else 1
    clone = T.REPOS.resolve().joinpath(*parts[:n]) if len(parts) >= n else None
    return clone if clone and (clone / ".git").is_dir() and ".git" not in parts else None


def no_code(path: str, cwd: str) -> bool:
    """True for a code file, if the session was started with `p task --no-code`"""
    p = (Path(cwd or "/") / Path(path).expanduser()).resolve()
    return bool(os.environ.get("AGENTIC_NO_CODE")) and any(d.resolve() in p.parents for d in (T.REPOS, T.WORKTREES))


def repo_name(path: str, cwd: str) -> str:
    """The repository of a file in a main clone or a worktree, or "" for another file"""
    p = (Path(cwd or "/") / Path(path).expanduser()).resolve()
    root = next((d.resolve() for d in (T.REPOS, T.WORKTREES) if d.resolve() in p.parents), None)
    return p.relative_to(root).parts[0] if root else ""


def deny(reason: str) -> int:
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                             "permissionDecisionReason": reason}}))
    return 0


def shell_targets(command: str) -> list[str]:
    try:
        lex = shlex.shlex(command, posix=True, punctuation_chars="<>|&;()\n")
        lex.whitespace, lex.whitespace_split = " \t\r", True
        words = list(lex)
    except ValueError:
        return []
    out, segment, names, here = [], [], {"HOME": str(T.HOME)}, ""

    def full(word):
        word = re.sub(r"\$(?:\{(\w+)\}|(\w+))", lambda m: names.get(m[1] or m[2], m[0]), word)
        return word if not here or word.startswith(("/", "~", "$")) else f"{here}/{word}"

    def close(seg):
        nonlocal here
        while seg and seg[0] in ("{", "then", "do", "else", "export"):
            seg = seg[1:]
        while seg and (m := re.match(r"(\w+)=(.*)", seg[0], re.S)):
            names[m[1]] = re.sub(r"\$(?:\{(\w+)\}|(\w+))", lambda v: names.get(v[1] or v[2], v[0]), m[2])
            seg = seg[1:]
        if not seg:
            return
        if seg[0] == "cd" and len(seg) > 1:
            here = full(seg[1])
            return
        name, args = Path(seg[0]).name, [w for w in seg[1:] if not w.startswith("-")]
        if name == "tee":
            out.extend(map(full, args))
        elif name in ("sed", "perl") and any(re.match(r"-[a-zA-Z]*i|--in-place", w) for w in seg[1:]):
            out.extend(map(full, args))
    skip = False
    for i, w in enumerate(words):
        if skip:
            skip = False
        elif set(w) <= set("<>&") and ">" in w:
            if i + 1 < len(words) and not words[i + 1].isdigit():
                out.append(full(words[i + 1]))
            skip = True
        elif w and set(w) <= set("|&;()\n"):
            close(segment)
            segment = []
        else:
            segment.append(w)
    close(segment)
    return out


def main() -> int:
    try:
        payload = json.load(sys.stdin)
        codexlib.own_environment(payload.get("session_id", ""))
        tool, inp, cwd = payload.get("tool_name", ""), payload.get("tool_input") or {}, payload.get("cwd", "")
        if tool == "Bash":
            targets = shell_targets(inp.get("command", ""))
        elif tool == "apply_patch":
            targets = [t.strip() for t in PATCH_FILE.findall(inp.get("command", ""))]
        else:
            targets = [inp.get("file_path") or inp.get("notebook_path") or ""]
        for t in filter(None, targets):
            if no_code(t, cwd):
                return deny(f"{t} is code, and this session may not change code, because another agent of the task does. "
                            "Write your result to a file in the task's outputs/ folder. Do not change code in another way.")
            reason = T.wrong_project(repo_name(t, cwd), *T.session_place(payload))
            if reason:
                return deny(f"{t} was not changed. {reason}")
            clone = main_clone(t, cwd)
            if clone:
                return deny(f"{t} is in the main clone {clone}. The user's rule is to change code only "
                            "in a git worktree. Use the worktree skill, then make this change in the worktree. "
                            "Do not make the change in the main clone in another way.")
    except Exception as e:  # a bug here must not stop all work
        print(f"guard_hook: {e}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
