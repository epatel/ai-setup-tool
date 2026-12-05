"""Build a throwaway sandbox to try `ast` by hand: a tool repo, an org repo and a project.

Run it with `make try` (or `make try DIR=path`). It uses this checkout's `ast`, so code
edits show up at once. Everything stays in the sandbox folder; delete it when done.
"""

from __future__ import annotations

import contextlib
import io
import subprocess
import sys
import tempfile
from pathlib import Path

from aisetup.cli import main as ast

CHECKOUT = Path(__file__).resolve().parent.parent
TOOLS = {
    "skills/house-style/SKILL.md": "---\nname: house-style\ndescription: How we write code here.\n---\n\nHouse style v1.\n",
    "skills/review/SKILL.md": "---\nname: review\ndescription: Review a change.\n---\n\nReview v1.\n",
    "agents/reviewer.md": "---\nname: reviewer\ndescription: Reviews pull requests.\n---\n\nReviewer.\n",
    "commands/ship.md": "Ship the current branch.\n",
    "scripts/check.sh": "#!/bin/sh\necho checked\n",
    "cards/defaults.md": "# Defaults\n\nThe defaults every service starts with.\n",
    "prompts/tidy.md": "# Tidy\n\nTidy $ARGUMENTS.\n\n{{include cards/defaults.md}}\n",
}


def git(cwd: Path, *args: str) -> None:
    cmd = ["git", "-c", "user.name=sandbox", "-c", "user.email=sandbox@example.invalid", *args]
    subprocess.run(cmd, cwd=cwd, check=True, capture_output=True)


def commit(repo: Path, files: dict[str, str], tag: str | None = None) -> None:
    for name, text in files.items():
        (repo / name).parent.mkdir(parents=True, exist_ok=True)
        (repo / name).write_text(text)
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", f"sandbox: {tag or 'change'}")
    if tag:
        git(repo, "tag", tag)


def run(cwd: Path, *argv: str) -> None:
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        code = ast(["-C", str(cwd), *argv])
    if code != 0:
        sys.exit(f"{out.getvalue()}sandbox: `ast {' '.join(argv)}` failed in {cwd}")


def build(root: Path) -> None:
    tools, org, project = root / "tools", root / "org", root / "project"
    for repo in (tools, org, project):
        repo.mkdir(parents=True)
        git(repo, "init", "-q", "-b", "main")

    commit(tools, TOOLS, tag="v1.0")

    run(org, "init", "--org")
    commit(org, {"skills/org-only/SKILL.md": "---\nname: org-only\ndescription: Kept in the org repo.\n---\n"})
    run(org, "source", "add", tools.as_uri(), "--name", "tools", "--ref", "latest-tag")
    run(org, "source", "add", ".", "--name", "org")
    run(org, "add", "house-style", "review", "defaults", "org-only")  # set 'default'
    run(org, "set", "new", "backend", "--extends", "default", "--description", "Backend services")
    run(org, "add", "reviewer", "ship", "check.sh", "--set", "backend")
    run(org, "disable", "review", "--set", "backend")
    commit(org, {})

    run(project, "init")


def main() -> None:
    if len(sys.argv) > 1:
        root = Path(sys.argv[1]).resolve()
        if root.exists() and any(root.iterdir()):
            sys.exit(f"sandbox: {root} is not empty; pick a new folder")
    else:
        root = Path(tempfile.mkdtemp(prefix="ast-sandbox-"))
    build(root)
    print(f"""
Sandbox ready in {root}
  tools/    a tool repo, tag v1.0: skills, an agent, a command, a script, a card, a prompt
  org/      an org repo that follows tools' latest tag: set 'default', and 'backend' that extends it
  project/  a project with an empty ast.toml

Try this ast (this checkout's code) in the project:
  export PATH="{CHECKOUT}/.venv/bin:$PATH"
  cd {root}/project
  ast use ../org --set backend           # install a set
  ast status                              # what is installed
  echo edit >> .claude/agents/reviewer.md && ast select default   # a local edit is blocked

Release a new tool version (a new tag), then update:
  (cd ../tools && echo v2 >> skills/house-style/SKILL.md && git commit -qam v2 && git tag v1.1)
  ast update

Delete the sandbox when done: rm -rf {root}""")


if __name__ == "__main__":
    main()
