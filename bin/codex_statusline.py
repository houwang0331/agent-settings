#!/usr/bin/env python3
"""Add the status line, codex/statusline.py, to ~/.codex/config.toml. install.sh runs this.

  codex_statusline.py install   add it once; never change or remove a value that is already in the file
  codex_statusline.py check     change nothing, and report if `install` is needed
"""
import copy
import json
import os
import re
import shutil
import sys
import tempfile
import tomllib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "lib"))
import tasklib as T  # noqa: E402

TARGET = T.HOME / ".codex" / "config.toml"
NAME = "codex-statusline"
SERVER = {"command": "python3", "args": ["-I", "-u", str(T.REPO / "codex" / "statusline.py")]}
PROVIDER = {"server": NAME, "tool": "statusline"}
SERVER_TEXT = f"[mcp_servers.{NAME}]\n" + "".join(
    f"{k} = {json.dumps(v, ensure_ascii=False)}\n" for k, v in SERVER.items())
PROVIDER_TEXT = f'status_line_provider = {{ server = "{NAME}", tool = "statusline" }}\n'


def add(text: str, old: dict) -> str:
    """The text with the new lines. All other lines stay as they are, with their comments."""
    want = copy.deepcopy(old)
    want.setdefault("mcp_servers", {})[NAME] = SERVER
    new = text if not text or text.endswith("\n") else text + "\n"
    if not {"status_line", "status_line_provider"} & set(old.get("tui", {})):  # else the user chose a status line
        want.setdefault("tui", {})["status_line_provider"] = PROVIDER
        new, found = re.subn(r"(?m)^[ \t]*\[[ \t]*tui[ \t]*\].*\n", lambda m: m[0] + PROVIDER_TEXT, new, count=1)
        if not found:
            new += f"\n[tui]\n{PROVIDER_TEXT}"
    new += f"\n{SERVER_TEXT}"
    if tomllib.loads(new) != want:
        raise ValueError("the new lines would change other values")
    return new


def main() -> int:
    if sys.argv[1:] not in (["install"], ["check"]):
        raise SystemExit(__doc__)
    text = TARGET.read_bytes().decode("utf-8") if TARGET.exists() else ""  # read_text would change line ends
    try:
        old = tomllib.loads(text)
        if NAME in old.get("mcp_servers", {}):
            return 0
        new = add(text, old)
    except (ValueError, TypeError, AttributeError) as e:
        print(f"{TARGET} was not changed: {e}. Add this by hand:\n\n[tui]\n{PROVIDER_TEXT}\n{SERVER_TEXT}")
        return 1
    if sys.argv[1] == "check":
        print(f"{TARGET} does not have the status line")
        return 1
    path = TARGET.resolve()  # the user can have a link to another place
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".tmp-")  # mode 600
    with os.fdopen(fd, "wb") as f:
        f.write(new.encode("utf-8"))
    if path.exists():
        shutil.copymode(path, tmp)
    os.replace(tmp, path)
    print(f"written  {TARGET}: added the status line")
    return 0


if __name__ == "__main__":
    sys.exit(main())
