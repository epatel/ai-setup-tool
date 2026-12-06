"""Cached bare clones of source repos, read with plain git commands."""

from __future__ import annotations

import hashlib
import io
import os
import re
import shutil
import subprocess
import tarfile
from pathlib import Path

from .errors import AstError

LATEST_TAG = "latest-tag"

_fetched: set[str] = set()  # URLs fetched in this process, so each is fetched at most once


def cache_dir() -> Path:
    if os.environ.get("AST_CACHE_DIR"):
        return Path(os.environ["AST_CACHE_DIR"])
    base = os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache"
    return Path(base) / "ast"


def is_local(spec: str) -> bool:
    return spec in (".", "..") or spec.startswith(("./", "../", "/", "~"))


def normalize_repo(spec: str, base: Path) -> str:
    """Turn a repo as written in a config file into something git can clone."""
    if is_local(spec):
        return str((base / Path(spec).expanduser()).resolve())
    if re.fullmatch(r"[\w.-]+/[\w.-]+", spec):
        return f"https://github.com/{spec}.git"
    return spec


def default_name(spec: str) -> str:
    name = spec.rstrip("/").removesuffix(".git").replace(":", "/").split("/")[-1]
    return re.sub(r"[^A-Za-z0-9._-]+", "-", name).strip("-.") or "source"


def version_key(tag: str) -> list:
    """Sort key that orders v2026.11.14 < v2026.11.14.2 < v2026.12.1, like `sort -V`."""
    return [int(p) if p.isdigit() else p for p in re.split(r"(\d+)", tag)]


def _reason(stderr: bytes) -> str:
    """git's own explanation: its last `fatal:` or `error:` line, else its last line."""
    lines = [line.strip() for line in stderr.decode(errors="replace").splitlines() if line.strip()]
    for line in reversed(lines):
        for prefix in ("fatal: ", "error: "):
            if line.startswith(prefix):
                return line[len(prefix) :]
    return lines[-1] if lines else "no message from git"


def _hint(reason: str) -> str:
    if "not found" in reason or "could not read Username" in reason or "Authentication failed" in reason:
        return " (check the URL; for a private repo, check that git can sign in to it)"
    if "Could not resolve host" in reason or "unable to access" in reason:
        return " (check the URL and your network)"
    return ""


def _git(
    *args: str, git_dir: Path | None = None, check: bool = True, what: str | None = None, stdin: bytes | None = None
) -> subprocess.CompletedProcess:
    cmd = ["git"]
    if git_dir is not None:
        cmd += ["--git-dir", str(git_dir)]
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
    try:
        proc = subprocess.run([*cmd, *args], input=stdin, capture_output=True, env=env, check=False)
    except FileNotFoundError:
        raise AstError("git is not installed or not on PATH") from None
    if check and proc.returncode:
        reason = _reason(proc.stderr)
        raise AstError(f"{what or 'git ' + args[0] + ' failed'}: {reason}{_hint(reason)}")
    return proc


class Repo:
    def __init__(self, url: str, offline: bool = False):
        self.url = url
        self.offline = offline
        digest = hashlib.sha256(url.encode()).hexdigest()[:12]
        self.dir = cache_dir() / "repos" / f"{default_name(url)}-{digest}"

    def _ensure(self) -> None:
        if self.dir.exists():
            return
        if self.offline:
            raise AstError(f"{self.url} is not in the cache and --offline was given")
        tmp = self.dir.with_name(self.dir.name + ".tmp")
        shutil.rmtree(tmp, ignore_errors=True)
        tmp.parent.mkdir(parents=True, exist_ok=True)
        _git("clone", "--quiet", "--bare", self.url, str(tmp), what=f"cannot read {self.url}")
        tmp.rename(self.dir)
        _fetched.add(self.url)

    def fetch(self) -> None:
        self._ensure()
        if self.offline or self.url in _fetched:
            return
        # An explicit tag refspec, not --tags: only then does --prune drop tags deleted upstream.
        _git(
            "fetch", "--quiet", "--prune", "--force", "origin",
            "+refs/heads/*:refs/heads/*", "+refs/tags/*:refs/tags/*",
            git_dir=self.dir, what=f"cannot fetch {self.url}",
        )  # fmt: skip
        _fetched.add(self.url)

    def has_commit(self, commit: str) -> bool:
        self._ensure()
        return _git("cat-file", "-e", f"{commit}^{{commit}}", git_dir=self.dir, check=False).returncode == 0

    def resolve(self, ref: str | None) -> tuple[str, str]:
        """Fetch, then return (commit, label) for a tag, branch, commit, `latest-tag`, or HEAD."""
        self.fetch()
        label = ref or "HEAD"
        if ref == LATEST_TAG:
            tags = _git("tag", "--list", git_dir=self.dir).stdout.decode().split()
            if not tags:
                raise AstError(f"{self.url} has no tags, so ref '{LATEST_TAG}' cannot be resolved")
            label = max(tags, key=version_key)
        proc = _git("rev-parse", "--verify", "--quiet", f"{label}^{{commit}}", git_dir=self.dir, check=False)
        if proc.returncode:
            raise AstError(f"ref '{label}' not found in {self.url}")
        return proc.stdout.decode().strip(), label

    def files(self, commit: str) -> list[str]:
        out = _git("ls-tree", "-r", "--name-only", "-z", commit, git_dir=self.dir).stdout.decode()
        return [p for p in out.split("\0") if p]

    def tree_id(self, commit: str, path: str) -> str:
        """Git object id of a file or directory at a commit: changes when its content does."""
        return _git("rev-parse", f"{commit}:{path}", git_dir=self.dir).stdout.decode().strip()

    def versions(self, commit: str, path: str, limit: int = 50) -> list[str]:
        """The commits up to `commit` that changed `path` and still have it, newest first:
        one per version of a tool."""
        out = _git(
            "log", f"--max-count={limit}", "--format=%H", "--diff-filter=ACMRT", commit, "--", path, git_dir=self.dir
        ).stdout.decode()
        return out.split()

    def release_name(self, commit: str, path: str) -> str:
        """The newest tag that has `path` as it is at `commit`, else the short commit."""
        oid = self.tree_id(commit, path)
        tags = _git("tag", "--list", git_dir=self.dir).stdout.decode().split()
        query = "".join(f"{tag}:{path}\n" for tag in tags).encode()
        out = _git("cat-file", "--batch-check=%(objectname)", git_dir=self.dir, stdin=query).stdout.decode()
        same = [tag for tag, line in zip(tags, out.splitlines(), strict=True) if line == oid]
        return max(same, key=version_key) if same else commit[:7]

    def read(self, commit: str, path: str) -> str | None:
        proc = _git("show", f"{commit}:{path}", git_dir=self.dir, check=False)
        return None if proc.returncode else proc.stdout.decode()

    def export(self, commit: str, path: str, target: Path) -> Path:
        """Extract a file or directory at a commit under `target`; return where it landed."""
        data = _git("archive", "--format=tar", commit, "--", path, git_dir=self.dir).stdout
        with tarfile.open(fileobj=io.BytesIO(data)) as tar:
            tar.extractall(target, filter="data")
        return target / path
