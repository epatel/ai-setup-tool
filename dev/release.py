"""Cut a release: `make release V=0.2.0` (add DRY=1 to only show what would happen).

Checks that main is clean and pushed, runs `make check`, sets the version in pyproject.toml
and uv.lock, pins the install lines in the README and the guide (docs/index.html) to the new tag, then commits, tags, pushes and
creates the GitHub release. Its notes list the commits since the last release; edit them
afterwards on GitHub (or `gh release edit`) if they need more words.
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
GUIDE = ROOT / "docs" / "index.html"  # the GitHub Pages guide


def pin_guide(text: str, current: str, new: str) -> str:
    """The guide with its install lines pinned to the new tag and its version labels moved."""
    text = INSTALL.sub(rf"\g<1>@v{new}", text)
    return text.replace(f"AI setup tool · v{current}", f"AI setup tool · v{new}").replace(
        f">ast {current}<", f">ast {new}<"
    )


def sh(*cmd: str, capture: bool = False, undo: str = "") -> str:
    proc = subprocess.run(cmd, cwd=ROOT, text=True, capture_output=capture, check=False)
    if proc.returncode:
        detail = (proc.stderr or proc.stdout or "").strip() if capture else ""
        sys.exit(f"release: `{' '.join(cmd)}` failed{': ' + detail if detail else ''}{undo}")
    return proc.stdout.strip() if capture else ""


def notes(cwd: Path = ROOT) -> str:
    """The release notes: one line per commit since the last release tag, newest first."""

    def git(*args: str) -> str:
        return subprocess.run(["git", *args], cwd=cwd, text=True, capture_output=True, check=True).stdout

    last = git("describe", "--tags", "--abbrev=0", "--match", "v[0-9]*").strip()
    lines = [
        f"- {subject} ({sha})"
        for sha, _, subject in (
            line.partition(" ") for line in git("log", "--no-merges", "--format=%h %s", f"{last}..HEAD").splitlines()
        )
        if not re.fullmatch(r"Release v[0-9.]+", subject)
    ]
    return f"## Changes since {last}\n\n" + "\n".join(lines) + "\n" if lines else ""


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
    text = notes()
    if not text:
        sys.exit("release: no commits since the last release; nothing to release")
    print(
        f"release {current} -> {new}: pyproject.toml, uv.lock, docs/index.html, {len(pins)} README install line(s) -> @{tag}"
    )
    print(f"\nrelease notes:\n\n{text}")
    if dry:
        print(f"dry run: would run `make check`, commit 'Release {tag}', tag {tag}, push, and create the release")
        return

    sh("make", "check")
    pyproject.write_text(VERSION.sub(f'version = "{new}"', pyproject.read_text(), count=1))
    readme.write_text(INSTALL.sub(rf"\g<1>@{tag}", readme_text))
    if GUIDE.is_file():
        GUIDE.write_text(pin_guide(GUIDE.read_text(), current, new))
    sh("uv", "lock", "--quiet")
    sh("git", "commit", "--quiet", "-am", f"Release {tag}")
    sh("git", "tag", "-a", tag, "-m", f"ast {new}")
    undo = f"\nnothing was pushed; to undo locally: git tag -d {tag} && git reset --hard HEAD~1"
    sh("git", "push", "--atomic", "origin", "main", tag, undo=undo)
    retry = f"\n{tag} is pushed; create the release with: gh release create {tag} --generate-notes"
    # --notes comes first; --generate-notes appends GitHub's "Full Changelog" compare link.
    sh(
        "gh",
        "release",
        "create",
        tag,
        "--title",
        f"ast {new}",
        "--notes",
        text,
        "--generate-notes",
        "--verify-tag",
        undo=retry,
    )
    print(f"released {tag}. Also pin the install lines in ../ai-setup/site/setup-ast to @{tag}.")


if __name__ == "__main__":
    main(sys.argv[1:])
