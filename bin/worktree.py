#!/usr/bin/env python3
"""Create a git worktree for a code change.

  worktree.py <repo> [--slug <name>]

<repo> is a folder name in ~/repos or in one of its half-year folders, such as ~/repos/2026H2. In a task folder the worktree is ~/wt/<repo>/<project>-<task> and its path is
saved in worktrees.txt. Elsewhere --slug is required and the worktree is ~/wt/<repo>/<slug>.
For agent-settings and tool-settings, the task must be in the project with the same name.
"""
import argparse
import os
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "lib"))
import tasklib as T  # noqa: E402


def base_of(repo: Path) -> str:
    """The commit to start from: the fetched origin/main or origin/master, or the local branch without an origin."""
    if "origin" in T.git(repo, "remote").split():
        T.git(repo, "fetch", "-q", "origin")
        names = ["origin/main", "origin/master"]
    else:
        names = ["main", "master"]
    for n in names:
        if T.git(repo, "rev-parse", "-q", "--verify", n + "^{commit}", check=False):
            return n
    raise SystemExit(f"{repo} has no commit on {' or '.join(names)}, so a worktree cannot start from it")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("repo")
    ap.add_argument("--slug", help="short name for the branch (default: the task name)")
    ap.add_argument("--task", help="task folder (default: the current folder)")
    a = ap.parse_args()
    repo = next((r for r in T.children(T.REPOS) if r.name == a.repo), T.REPOS / a.repo)
    if not (repo / ".git").is_dir():
        raise SystemExit(f"{repo} is not a main clone")
    project, task = T.locate(a.task or os.getcwd())
    reason = T.wrong_project(a.repo, project, task)
    if reason:
        raise SystemExit(f"No worktree was created. {reason}")
    if not task and not a.slug:
        raise SystemExit("Not in a task folder, so --slug is required")
    slug = T.check_name("branch", a.slug or task.name)
    path = T.WORKTREES / a.repo / (f"{project.name}-{task.name}" if task else slug)
    if path.exists():
        print(f"The worktree already exists: {path} (branch {T.git(path, 'branch', '--show-current')})")
    else:
        branch = f"zw{date.today():%m%d%y}-{slug}"
        try:
            base = base_of(repo)
            T.git(repo, "worktree", "add", "--no-track", "-b", branch, str(path), base)
        except RuntimeError as e:
            raise SystemExit(str(e))
        print(f"Created {path}\nBranch {branch}, started from {base}")
    if task:
        f = task / "worktrees.txt"
        with T.lock(task):
            lines = T.read(f).splitlines()
            if str(path) not in lines:
                T.write_atomic(f, "\n".join([*lines, str(path)]) + "\n")
        print("Path saved in worktrees.txt; " + T.commit(project, [f], f"Add worktree to task {task.name}"))


if __name__ == "__main__":
    main()
