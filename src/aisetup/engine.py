"""Work out which tools a project should have (the plan) and make its files match."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import stat
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from .cardindex import SOURCE_INDEX_FILES, source_triggers, summary, write_index
from .catalog import Tool, discover
from .config import ORG_FILE, OrgConfig, ProjectConfig, migrate, resolve_set
from .errors import AstError
from .fsutil import check_inside, write_atomic
from .gitrepo import Repo, is_local, normalize_repo

LOCK_FILE = "ast.lock"
LOCK_MIGRATIONS: list = []  # same contract as config.MIGRATIONS, for ast.lock

_IGNORED = {"__pycache__", ".DS_Store"}  # files tools create at run time; never count as changes


class Lock:
    """ast.lock: the exact commits and content the project's installed tools came from."""

    def __init__(self, path: Path):
        self.path = path
        self.org: dict | None = None
        self.sources: dict[str, dict] = {}
        self.tools: dict[str, dict] = {}
        if path.exists():
            try:
                data = json.loads(path.read_text())
            except json.JSONDecodeError as e:
                raise AstError(f"{path}: {e}") from None
            migrate(data, str(path), LOCK_MIGRATIONS)
            self.org = data.get("org")
            self.sources = data.get("sources", {})
            self.tools = data.get("tools", {})

    def save(self) -> None:
        data = {"version": len(LOCK_MIGRATIONS) + 1, "sources": self.sources, "tools": self.tools}
        if self.org:
            data["org"] = self.org
        write_atomic(self.path, json.dumps(data, indent=2, sort_keys=True) + "\n")


@dataclass
class Source:
    name: str
    spec: str  # the repo as written in the config file
    ref: str | None
    commit: str
    label: str  # what the ref resolved to, for display: a tag, a branch, or HEAD
    origin: str  # "org" or "project"
    repo: Repo


@dataclass
class Plan:
    org: dict | None = None
    org_config: OrgConfig | None = None
    sources: dict[str, Source] = field(default_factory=dict)
    catalog: dict[str, Tool] = field(default_factory=dict)  # every tool the sources offer
    set_tools: dict[str, str] = field(default_factory=dict)  # tool id -> contributing set
    origins: dict[str, str] = field(default_factory=dict)  # wanted tool id -> "set:x"/"project"
    tools: dict[str, Tool] = field(default_factory=dict)  # wanted, enabled and found
    trees: dict[str, str] = field(default_factory=dict)  # tool id -> git object id
    missing: list[str] = field(default_factory=list)  # wanted but not offered by any source


def build_plan(
    cfg: ProjectConfig,
    lock: Lock,
    *,
    refresh: bool | set[str] = False,
    offline: bool = False,
    strict: bool = True,
) -> Plan:
    """Resolve org, sources and tools. `refresh` re-resolves refs (all, or the named sources)."""
    plan = Plan()
    pins = _Resolver(cfg, lock, refresh, offline)
    if cfg.org:
        pins.org(plan)
    for name, entry in cfg.sources.items():
        plan.sources[name] = pins.source(name, entry, "project")
    for src in plan.sources.values():
        for tool in discover(src.name, src.repo.files(src.commit)):
            plan.catalog[tool.id] = tool
    _choose_tools(cfg, plan)
    if strict and plan.missing:
        lines = [f"  {t} ({plan.origins[t]})" for t in plan.missing]
        raise AstError(
            "tools not found in their source:\n" + "\n".join(lines)
            + "\nRemove them with `ast rm` / `ast disable`, or fix the source ref."
        )  # fmt: skip
    return plan


class _Resolver:
    """Pins the org repo and each source to a commit, with one cached Repo per URL."""

    def __init__(self, cfg: ProjectConfig, lock: Lock, refresh: bool | set[str], offline: bool):
        self.cfg, self.lock, self.refresh, self.offline = cfg, lock, refresh, offline
        self.repos: dict[str, Repo] = {}

    def org(self, plan: Plan) -> None:
        """Read the org repo's ast-org.toml at its pinned commit, the selected set, and its sources."""
        entry = self.cfg.org
        spec, ref = entry.get("repo"), entry.get("ref")
        if not spec:
            raise AstError("[org] has no repo")
        repo = self._repo(spec)
        commit, label = self._pin(repo, entry, self.lock.org, None)
        text = repo.read(commit, ORG_FILE)
        if text is None:
            raise AstError(f"{spec} has no {ORG_FILE} at {label}; it is not an ast org repo")
        plan.org_config = OrgConfig.loads(text, f"{spec}:{ORG_FILE}")
        plan.org = {"repo": spec, "ref": ref, "commit": commit, "label": label}
        if entry.get("set"):
            plan.org["set"] = entry["set"]
            plan.set_tools = resolve_set(plan.org_config.sets, entry["set"])
        for name, src in plan.org_config.sources.items():
            if src.get("repo") == ".":  # tools kept in the org repo itself
                plan.sources[name] = Source(name, ".", ref, commit, label, "org", repo)
            else:
                plan.sources[name] = self.source(name, src, "org")

    def source(self, name: str, entry: dict, origin: str) -> Source:
        spec, ref = entry.get("repo"), entry.get("ref")
        if not spec:
            raise AstError(f"source '{name}' has no repo")
        if origin == "org" and is_local(spec):
            raise AstError(f"org source '{name}': only '.' may be used as a local repo path")
        repo = self._repo(spec)
        commit, label = self._pin(repo, entry, self.lock.sources.get(name), name)
        return Source(name, spec, ref, commit, label, origin, repo)

    def _repo(self, spec: str) -> Repo:
        url = normalize_repo(spec, self.cfg.root)
        return self.repos.setdefault(url, Repo(url, self.offline))

    def _fresh(self, name: str | None) -> bool:
        """Re-resolve this ref? All refs move on a full refresh; the org (name None) only then."""
        if self.refresh is True:
            return True
        return name is not None and self.refresh is not False and name in self.refresh

    def _pin(self, repo: Repo, entry: dict, locked: dict | None, name: str | None) -> tuple[str, str]:
        """Use the locked commit while repo and ref are unchanged; otherwise resolve the ref."""
        spec, ref = entry.get("repo"), entry.get("ref")
        if not self._fresh(name) and _lock_matches(locked, spec, ref):
            commit = locked["commit"]
            if not repo.has_commit(commit):
                repo.fetch()
            if repo.has_commit(commit):
                return commit, locked.get("label") or ref or "HEAD"
        return repo.resolve(ref)


def _lock_matches(locked: dict | None, spec: str, ref: str | None) -> bool:
    """The lock entry was made for this repo and ref, so its commit still applies."""
    return bool(locked) and locked.get("repo") == spec and locked.get("ref") == ref


def _choose_tools(cfg: ProjectConfig, plan: Plan) -> None:
    """Fill plan.origins (set tools, then added ones), and plan.tools / trees / missing."""
    for tool_id, set_name in plan.set_tools.items():
        plan.origins[tool_id] = f"set:{set_name}"
    for tool_id in cfg.added:
        plan.origins.setdefault(tool_id, "project")
    disabled = set(cfg.disabled)
    dests: dict[str, str] = {}
    for tool_id in plan.origins:
        if tool_id in disabled:
            continue
        tool = plan.catalog.get(tool_id)
        if tool is None:
            plan.missing.append(tool_id)
            continue
        if tool.dest in dests:
            raise AstError(f"{tool_id} and {dests[tool.dest]} would both install to {tool.dest}")
        dests[tool.dest] = tool_id
        src = plan.sources[tool.source]
        plan.tools[tool_id] = tool
        plan.trees[tool_id] = src.repo.tree_id(src.commit, tool.path)


def tree_hash(path: Path) -> str:
    """Content hash of an installed file or directory, to detect local edits."""
    digest = hashlib.sha256()

    def add(p: Path, rel: str) -> None:
        if p.is_symlink():
            digest.update(f"L {rel}\0{os.readlink(p)}\0".encode())
            return
        data = p.read_bytes()
        mode = "x" if p.stat().st_mode & stat.S_IXUSR else "-"
        digest.update(f"F {rel} {mode} {len(data)}\0".encode())
        digest.update(data)

    if path.is_symlink() or path.is_file():
        add(path, "")
    else:
        for p in sorted(path.rglob("*")):
            rel = p.relative_to(path)
            if _skipped(p, rel):
                continue
            add(p, rel.as_posix())
    return "sha256:" + digest.hexdigest()


def _skipped(p: Path, rel: Path) -> bool:
    """Directories count only through their files; run-time litter never counts."""
    return bool(_IGNORED.intersection(rel.parts)) or (p.is_dir() and not p.is_symlink())


def installed_state(root: Path, entry: dict) -> str:
    """ok, modified (edited locally since install) or missing."""
    dest = root / entry["dest"]
    if not os.path.lexists(dest):
        return "missing"
    return "ok" if tree_hash(dest) == entry["hash"] else "modified"


def _remove(root: Path, dest: Path) -> None:
    if dest.is_dir() and not dest.is_symlink():
        shutil.rmtree(dest)
    elif os.path.lexists(dest):
        dest.unlink()
    parent = dest.parent
    while _empty_dir_inside(root, parent):
        parent.rmdir()
        parent = parent.parent


def _empty_dir_inside(root: Path, path: Path) -> bool:
    """An empty directory below the project root (never the root itself)."""
    inside = path != root and root in path.parents
    return inside and path.is_dir() and not any(path.iterdir())


def apply(plan: Plan, root: Path, lock: Lock, force: bool | set[str] = False):
    """Install, update and remove files to match the plan, then update the lock in memory.

    `force` overwrites local changes: for every tool (True) or only for the tool ids given.
    Returns (actions, blocked): what was done as (verb, tool id) pairs, and what was left
    alone as (tool id, reason) pairs because it would overwrite local changes.
    """
    run = _Applier(plan, root, lock, force)
    run.check_paths()
    run.remove_unwanted()
    with tempfile.TemporaryDirectory(prefix="ast-") as tmp:
        for number, tool in enumerate(plan.tools.values()):
            run.install(tool, Path(tmp) / str(number))
    run.actions += run.index_cards()
    lock.org = plan.org
    lock.sources = {
        s.name: {"repo": s.spec, "ref": s.ref, "commit": s.commit, "label": s.label} for s in plan.sources.values()
    }
    lock.tools = run.tools
    return run.actions, run.blocked


class _Applier:
    """One run of `apply`: what it did, what it left alone, and the lock entries it keeps."""

    def __init__(self, plan: Plan, root: Path, lock: Lock, force: bool | set[str]):
        self.plan, self.root, self.lock, self.force = plan, root, lock, force
        self.actions: list[tuple[str, str]] = []
        self.blocked: list[tuple[str, str]] = []
        self.tools: dict[str, dict] = {}

    def forced(self, tool_id: str) -> bool:
        return tool_id in self.force if isinstance(self.force, set) else self.force

    def check_paths(self) -> None:
        """Check every path before touching anything: the plan's come from source repos, the
        lock's from a committed file someone may have edited."""
        for tool_id, entry in self.lock.tools.items():
            check_inside(self.root, entry["dest"], f"{tool_id} in {LOCK_FILE}")
        for tool_id, tool in self.plan.tools.items():
            check_inside(self.root, tool.dest, tool_id)

    def remove_unwanted(self) -> None:
        """Remove each locked tool that the plan no longer has at that path, unless edited."""
        for tool_id, entry in self.lock.tools.items():
            wanted = self.plan.tools.get(tool_id)
            if wanted and wanted.dest == entry["dest"]:
                continue
            if installed_state(self.root, entry) == "modified" and not self.forced(tool_id):
                self.blocked.append((tool_id, f"not removed: {entry['dest']} has local changes"))
                self.tools[tool_id] = entry
                continue
            _remove(self.root, self.root / entry["dest"])
            self.actions.append(("removed", tool_id))

    def install(self, tool: Tool, staging: Path) -> None:
        """Install, update, restore or adopt one tool of the plan, or leave it as it is."""
        entry = self.lock.tools.get(tool.id)
        if entry and entry["dest"] != tool.dest:
            if tool.id in self.tools:  # removal of the old location was blocked
                return
            entry = None
        verb = self._change_for(tool, entry) if entry else "installed"
        if verb:
            self._place(tool, entry, verb, staging)

    def _change_for(self, tool: Tool, entry: dict) -> str | None:
        """For an installed tool: 'updated' or 'restored', or None to keep it (recorded here)."""
        tool_id, tree = tool.id, self.plan.trees[tool.id]
        state = installed_state(self.root, entry)
        if entry["tree"] == tree and state == "ok":
            self.tools[tool_id] = entry
            return None
        if state == "modified" and not self.forced(tool_id):
            if entry["tree"] == tree:
                self.actions.append(("modified", tool_id))
            else:
                self.blocked.append((tool_id, f"not updated: {tool.dest} has local changes"))
            self.tools[tool_id] = entry
            return None
        return "updated" if entry["tree"] != tree else "restored"

    def _place(self, tool: Tool, entry: dict | None, verb: str, staging: Path) -> None:
        """Export the tool from its source and move it into place; adopt an identical copy."""
        tool_id, src, dest = tool.id, self.plan.sources[tool.source], self.root / tool.dest
        staged = src.repo.export(src.commit, tool.path, staging)
        content = tree_hash(staged)
        unmanaged_copy = not entry and os.path.lexists(dest)  # a file ast did not install
        if unmanaged_copy and not self.forced(tool_id):
            if tree_hash(dest) != content:
                origin = copy_origin(src, tool, dest)
                self.blocked.append(
                    (tool_id, f"not installed: {tool.dest} exists and ast does not manage it; {origin}")
                )
                return
            verb = "adopted"  # already there with identical content
        else:
            _remove(self.root, dest)
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(staged, dest)
        self.tools[tool_id] = {
            "path": tool.path, "dest": tool.dest, "commit": src.commit,
            "tree": self.plan.trees[tool_id], "hash": content,
        }  # fmt: skip
        self.actions.append((verb, tool_id))

    def index_cards(self) -> list[tuple[str, str]]:
        """Record each card's index line, then rewrite the ast block in CARDS.md."""
        triggers: dict[str, dict[str, str]] = {}
        cards = [
            self._card_line(tool_id, entry, triggers)
            for tool_id, entry in self.tools.items()
            if Tool.from_id(tool_id).kind == "card" and (self.root / entry["dest"]).exists()
        ]
        return write_index(self.root, cards)

    def _card_line(self, tool_id: str, entry: dict, triggers: dict) -> tuple[str, str, str]:
        """(name, path, trigger). The trigger comes from the source's index, else the card's
        first paragraph. A blocked, older copy keeps the trigger it has."""
        tool = self.plan.tools.get(tool_id)
        if tool and entry["tree"] == self.plan.trees[tool_id]:
            src = self.plan.sources[tool.source]
            if src.name not in triggers:
                texts = [src.repo.read(src.commit, name) for name in SOURCE_INDEX_FILES]
                triggers[src.name] = source_triggers([t for t in texts if t])
            entry["trigger"] = triggers[src.name].get(tool.name) or summary(self.root / entry["dest"])
        return Tool.from_id(tool_id).name, entry["dest"], entry.get("trigger") or summary(self.root / entry["dest"])


def blocking_copy(plan: Plan, root: Path, tool_id: str) -> str | None:
    """If installing this tool would meet a different file that ast did not install, what
    that copy is (`copy_origin`); None if the path is free or holds an identical copy, which
    `apply` adopts."""
    tool = plan.tools[tool_id]
    check_inside(root, tool.dest, tool_id)
    dest = root / tool.dest
    if not os.path.lexists(dest):
        return None
    src = plan.sources[tool.source]
    with tempfile.TemporaryDirectory(prefix="ast-") as tmp:
        same = tree_hash(src.repo.export(src.commit, tool.path, Path(tmp) / "tool")) == tree_hash(dest)
    return None if same else copy_origin(src, tool, dest)


def copy_origin(src: Source, tool: Tool, dest: Path) -> str:
    """Which version of the tool a copy that ast did not install is: an older release that
    nobody edited (safe to replace), or no version at all (edited, or from elsewhere)."""
    want = tree_hash(dest)
    with tempfile.TemporaryDirectory(prefix="ast-") as tmp:
        for number, commit in enumerate(src.repo.versions(src.commit, tool.path)):
            if tree_hash(src.repo.export(commit, tool.path, Path(tmp) / str(number))) == want:
                return f"it is {src.name} {src.repo.release_name(commit, tool.path)}, unedited"
    return f"it matches no version in {src.name}"


def pending(plan: Plan, lock: Lock) -> list[tuple[str, str]]:
    """What applying the plan would change, as (verb, tool id) pairs."""
    changes = []
    for tool_id in plan.tools:
        entry = lock.tools.get(tool_id)
        if entry is None:
            changes.append(("install", tool_id))
        elif entry["tree"] != plan.trees[tool_id]:
            changes.append(("update", tool_id))
    changes += [("remove", t) for t in lock.tools if t not in plan.tools]
    return changes
