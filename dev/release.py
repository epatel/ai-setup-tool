"""Cut a release: `make release V=0.2.0` (add DRY=1 to only show what would happen).

Checks that main is clean and pushed, runs `make check`, sets the version in pyproject.toml
and uv.lock, pins the README install lines to the new tag, then commits, tags, pushes and
creates the GitHub release with generated notes.
"""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
INSTALL = re.compile(r"(git\+https://github\.com/epatel/ai-setup-tool)(@v[0-9][0-9.]*)?(?![\w@.-])")
VERSION = re.compile(r'^version = "([^"]+)"', re.MULTILINE)


def sh(*cmd: str, capture: bool = False, undo: str = "") -> str:
    proc = subprocess.run(cmd, cwd=ROOT, text=True, capture_output=capture, check=False)
    if proc.returncode:
        detail = (proc.stderr or proc.stdout or "").strip() if capture else ""
        sys.exit(f"release: `{' '.join(cmd)}` failed{': ' + detail if detail else ''}{undo}")
    return proc.stdout.strip() if capture else ""


def parse(version: str) -> tuple[int, ...]:
    if not re.fullmatch(r"\d+\.\d+\.\d+", version):
        sys.exit(f"release: '{version}' is not a version like 0.2.0 (usage: make release V=0.2.0)")
    return tuple(int(n) for n in version.split("."))


def main(argv: list[str]) -> None:
    dry = "--dry-run" in argv
    args = [a for a in argv if a != "--dry-run"]
    if len(args) != 1:
        sys.exit("usage: make release V=0.2.0 [DRY=1]")
    new, tag = args[0], f"v{args[0]}"
    pyproject, readme = ROOT / "pyproject.toml", ROOT / "README.md"
    current = VERSION.search(pyproject.read_text()).group(1)
    if parse(new) <= parse(current):
        sys.exit(f"release: {new} is not newer than the current version {current}")

    # The release must be exactly what is on GitHub's main, plus the version commit.
    if sh("git", "branch", "--show-current", capture=True) != "main":
        sys.exit("release: switch to main first")
    if sh("git", "status", "--porcelain", capture=True):
        sys.exit("release: the working tree has changes; commit or stash them first")
    sh("git", "fetch", "--quiet", "--tags", "origin")
    if sh("git", "rev-parse", "HEAD", capture=True) != sh("git", "rev-parse", "origin/main", capture=True):
        sys.exit("release: main differs from origin/main; pull or push first")
    if sh("git", "tag", "--list", tag, capture=True):
        sys.exit(f"release: tag {tag} already exists")
    if not dry and not shutil.which("gh"):
        sys.exit("release: the GitHub CLI `gh` is needed to create the release (brew install gh)")

    readme_text = readme.read_text()
    pins = INSTALL.findall(readme_text)
    if not pins:
        sys.exit("release: no install line found in README.md to pin")
    print(f"release {current} -> {new}: pyproject.toml, uv.lock, {len(pins)} README install line(s) -> @{tag}")
    if dry:
        print(f"dry run: would run `make check`, commit 'Release {tag}', tag {tag}, push, and create the release")
        return

    sh("make", "check")
    pyproject.write_text(VERSION.sub(f'version = "{new}"', pyproject.read_text(), count=1))
    readme.write_text(INSTALL.sub(rf"\g<1>@{tag}", readme_text))
    sh("uv", "lock", "--quiet")
    sh("git", "commit", "--quiet", "-am", f"Release {tag}")
    sh("git", "tag", "-a", tag, "-m", f"ast {new}")
    undo = f"\nnothing was pushed; to undo locally: git tag -d {tag} && git reset --hard HEAD~1"
    sh("git", "push", "--atomic", "origin", "main", tag, undo=undo)
    retry = f"\n{tag} is pushed; create the release with: gh release create {tag} --generate-notes"
    sh("gh", "release", "create", tag, "--title", f"ast {new}", "--generate-notes", "--verify-tag", undo=retry)
    print(f"released {tag}. Also pin the install lines in ../ai-setup/site/setup-ast to @{tag}.")


if __name__ == "__main__":
    main(sys.argv[1:])
