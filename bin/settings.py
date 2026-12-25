#!/usr/bin/env python3
"""~/.claude/settings.json: the shared settings plus the values of this machine, in a normal file.

  settings.py changes           show what Claude Code or you changed in the file since it was installed
  settings.py share <name>...   copy these changes into the shared settings, claude/settings.json
  settings.py install           write the file again after an update; changes on this machine stay (install.sh runs this)
  settings.py check             change nothing, and report if `install` is needed

The shared values are in claude/settings.json. Values for one machine are in config.local.toml, in the part
[claude.settings]: a single value replaces the shared one, and a list is added to the shared list.
"""
import argparse
import json
import os
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "lib"))
import tasklib as T  # noqa: E402

SHARED = T.REPO / "claude" / "settings.json"
TARGET = T.HOME / ".claude" / "settings.json"
INSTALLED = T.DATA / "claude-settings.json"  # what the last install wanted; a difference to TARGET is a later change
NONE = type("None_", (), {"__repr__": lambda self: "(none)"})()  # there is no such value; JSON null is a value


def load(path: Path) -> dict:
    try:
        value = json.loads(path.read_text("utf-8"))
    except ValueError as e:
        raise SystemExit(f"{path} is not valid JSON: {e}")
    if not isinstance(value, dict):
        raise SystemExit(f"{path} does not contain settings")
    return value


def save(path: Path, value: dict) -> None:
    """Only the user can read the file, because the values of one machine can be private."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".tmp-")  # mode 600
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(json.dumps(value, indent=2, ensure_ascii=False) + "\n")
    os.replace(tmp, path)


def local() -> dict:
    value = T.config().get("claude", {}).get("settings", {})
    if not isinstance(value, dict):
        raise SystemExit("config.local.toml: write the settings in a part named [claude.settings]")
    return value


def add(shared, own):
    if isinstance(shared, dict) and isinstance(own, dict):
        return {**shared, **{k: add(shared[k], v) if k in shared else v for k, v in own.items()}}
    if isinstance(shared, list) and isinstance(own, list):
        return shared + [x for x in own if x not in shared]
    return own


def combine(old, now, new, name: tuple, both: list):
    """The new settings, with every value that was changed on this machine since `old` kept as it is `now`."""
    if now == old or now == new:
        return new
    if new == old:
        return now
    if any(not isinstance(x, dict) and x is not NONE for x in (old, now, new)) or NONE in (now, new):
        both.append(".".join(name))
        return now
    old = {} if old is NONE else old
    out = {}
    for k in [*new, *(k for k in now if k not in new)]:
        value = combine(old.get(k, NONE), now.get(k, NONE), new.get(k, NONE), (*name, k), both)
        if value is not NONE:
            out[k] = value
    return out


def differences(old, now, name=()):
    """(name, old value, value now) of every changed value"""
    if isinstance(old, dict) and isinstance(now, dict):
        for k in [*old, *(k for k in now if k not in old)]:
            yield from differences(old.get(k, NONE), now.get(k, NONE), (*name, k))
    elif old != now:
        yield name, old, now


def changes() -> list:
    if TARGET.is_symlink() or not TARGET.exists() or not INSTALLED.exists():
        raise SystemExit(f"{TARGET} is not installed yet. Run install.sh first.")
    return list(differences(load(INSTALLED), load(TARGET)))


def short(value) -> str:
    text = str(value) if value is NONE else json.dumps(value, ensure_ascii=False)
    return text if len(text) <= 200 else text[:200] + "..."


def install(check: bool) -> int:
    new = add(load(SHARED), local())
    linked = TARGET.is_symlink() and TARGET.resolve() == SHARED.resolve()  # an earlier version made this link
    known = TARGET.exists() and not TARGET.is_symlink() and INSTALLED.exists()
    both: list[str] = []
    now = load(TARGET) if known else None
    result = combine(load(INSTALLED), now, new, (), both) if known else new
    if known and now == result and load(INSTALLED) == new:
        return 0
    if check:
        print(f"{TARGET} is not up to date")
        return 1
    if (TARGET.exists() or TARGET.is_symlink()) and not known and not linked:
        backup = TARGET.with_name(f"{TARGET.name}.bak-{time.strftime('%Y%m%d-%H%M%S')}")
        lost = list(differences(new, load(TARGET))) if TARGET.exists() else []
        TARGET.rename(backup)
        print(f"backup   {backup}")
        if lost:
            print("         It has other values for: " + ", ".join(".".join(n) for n, _, _ in lost))
            print("         To keep one, add it to [claude.settings] in config.local.toml and run install.sh again.")
    save(TARGET, result)
    save(INSTALLED, new)
    print(f"written  {TARGET}")
    for name in both:
        print(f"         {name}: the shared value also changed. This machine keeps its own value.")
    return 0


def share(names: list[str]) -> None:
    found = {".".join(n): (n, value) for n, _, value in changes()}
    shared, installed, own = load(SHARED), load(INSTALLED), local()
    for name in names:
        if name not in found:
            raise SystemExit(f"'{name}' did not change. Changed: {', '.join(found) or 'nothing'}")
        part = own
        for k in found[name][0]:
            part = part.get(k, NONE) if isinstance(part, dict) else part
        if part is not NONE:
            raise SystemExit(f"'{name}' has a private value in config.local.toml, so it is not copied. "
                             "Change claude/settings.json by hand.")
        path, value = found[name]
        for tree in (shared, installed):
            for k in path[:-1]:
                tree = tree.setdefault(k, {})
            if value is NONE:
                tree.pop(path[-1], None)
            else:
                tree[path[-1]] = value
    T.write_atomic(SHARED, json.dumps(shared, indent=2, ensure_ascii=False) + "\n")
    save(INSTALLED, installed)
    print(f"Added to {SHARED}. It is NOT committed. This file is public.")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("changes", "install", "check"):
        sub.add_parser(name)
    sub.add_parser("share").add_argument("names", nargs="+")
    a = ap.parse_args()
    if a.cmd in ("install", "check"):
        return install(check=a.cmd == "check")
    if a.cmd == "share":
        share(a.names)
        return 0
    found = changes()
    for n, (name, old, now) in enumerate(found, 1):
        print(f"{n}. {'.'.join(name)}: {short(old)} -> {short(now)}")
    print("To put one into the shared settings: settings.py share <name>" if found else "No changes.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
