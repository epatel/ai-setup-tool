"""The `ast` command line."""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from importlib import metadata
from pathlib import Path

from .catalog import Tool, discover, match, resolve_id
from .config import (
    ORG_FILE,
    ORG_TEMPLATE,
    PROJECT_FILE,
    PROJECT_TEMPLATE,
    OrgConfig,
    ProjectConfig,
    resolve_set,
)
from .engine import LOCK_FILE, Lock, Plan, Source, apply, blocking_copy, build_plan, installed_state, pending
from .errors import AstError
from .fsutil import check_inside
from .gitrepo import Repo, default_name, is_local, normalize_repo
from .prompts import BUILTIN, PROMPT_DIR, expand, fill, title

# ---------------------------------------------------------------- shared helpers


def table(rows: list[list[str]], indent: str = "  ") -> None:
    if not rows:
        return
    widths = [max(len(r[i]) for r in rows) for i in range(len(rows[0]))]
    for row in rows:
        print(indent + "  ".join(c.ljust(w) for c, w in zip(row, widths)).rstrip())


def find_root(args) -> tuple[str, Path]:
    """Walk up from the working directory to the nearest ast.toml or ast-org.toml."""
    org_only = args.org or bool(getattr(args, "set", None))
    start = Path(args.directory or ".").resolve()
    for directory in (start, *start.parents):
        if not org_only and (directory / PROJECT_FILE).exists():
            return "project", directory
        if (directory / ORG_FILE).exists():
            return "org", directory
    if org_only:
        raise AstError(f"no {ORG_FILE} found here or in a parent directory (run `ast init --org`)")
    raise AstError(f"no {PROJECT_FILE} found here or in a parent directory (run `ast init`)")


def load_project(args) -> tuple[ProjectConfig, Lock]:
    mode, root = find_root(args)
    if mode != "project":
        raise AstError(f"this command works in a project, but {root} is an org repo")
    return ProjectConfig.load(root), Lock(root / LOCK_FILE)


def sync(cfg: ProjectConfig, lock: Lock, args, refresh: bool | set[str] = False) -> int:
    """Apply the config to the project's files, then save config and lock.

    `args.named` is the tools a command named (`ast add X`): `--force` reaches only those,
    and what stays blocked for the others is reported as one line.
    """
    plan = build_plan(cfg, lock, refresh=refresh, offline=args.offline)
    before = {name: (s.get("commit"), s.get("label")) for name, s in lock.sources.items()}
    named = getattr(args, "named", None)
    force = getattr(args, "force", False)
    actions, blocked = apply(plan, cfg.root, lock, force=named if force and named is not None else force)
    cfg.save()
    lock.save()
    report_moves(plan, before)
    report_actions(actions, blocked)
    if refresh:
        report_new(plan, before, {*lock.tools, *(tool_id for tool_id, _ in blocked)})
    report_blocked(blocked, named)
    return 1 if blocked else 0


def report_moves(plan: Plan, before: dict) -> None:
    """Print each source that moved to another commit."""
    for src in plan.sources.values():
        old, old_label = before.get(src.name, (None, None))
        if old and old != src.commit:
            was = f"{old_label} ({old[:7]})" if old_label else old[:7]
            print(f"{src.name}: {was} -> {src.label} ({src.commit[:7]})")


def report_new(plan: Plan, before: dict, known: set[str]) -> None:
    """Print what each moved source offers now and did not before, and this project does not
    have. A tool with a prompt of the same name is left out: the prompt installs it."""
    for src in plan.sources.values():
        old, _ = before.get(src.name, (None, None))
        if not old or old == src.commit or not src.repo.has_commit(old):
            continue
        was, now = src.repo.files(old), src.repo.files(src.commit)
        prompts = source_prompt_names(now) - source_prompt_names(was)
        had = {t.id for t in discover(src.name, was)}
        tools = [t for t in discover(src.name, now) if t.id not in had | known and t.name not in prompts]
        if prompts:
            print(f"new in {src.name}, not applied: {', '.join(sorted(prompts))} (`ast prompt <name>`)")
        if tools:
            names = ", ".join(f"{t.kind}/{t.name}" for t in tools)
            print(f"new in {src.name}, not installed: {names} (`ast add <tool>`)")


def report_actions(actions: list, blocked: list) -> None:
    for verb, tool_id in actions:
        note = "  (local changes kept)" if verb == "modified" else ""
        print(f"{verb:<10} {tool_id}{note}")
    if not actions and not blocked:
        print("up to date")


def report_blocked(blocked: list, named: set[str] | None) -> None:
    """On stderr: each blocked tool the command named (all, if it named none), and why;
    the other blocked tools as one line."""
    others = [tool_id for tool_id, _ in blocked if named is not None and tool_id not in named]
    for tool_id, why in blocked:
        if tool_id not in others:
            print(f"blocked    {tool_id}: {why} ({way_out(tool_id, why)})", file=sys.stderr)
    if others:
        tools = "tool is" if len(others) == 1 else "tools are"
        print(f"{len(others)} other {tools} still blocked; `ast status` lists them", file=sys.stderr)


def way_out(tool_id: str, why: str) -> str:
    """How to clear a blocked change. `ast prompt` relies on the `blocked    ` line prefix."""
    name = Tool.from_id(tool_id).name
    if "local changes" in why:
        return f"undo the edit, or use --force to discard it; `ast diff {name}` shows it"
    return f"`ast diff {name}` shows the difference; use --force to overwrite"


def walk_files(root: Path) -> list[str]:
    files = []
    for directory, dirs, names in os.walk(root):
        dirs[:] = [d for d in dirs if d != ".git"]
        files += [(Path(directory) / n).relative_to(root).as_posix() for n in names]
    return files


def org_catalog(org: OrgConfig, offline: bool) -> tuple[dict[str, Tool], list[list[str]]]:
    """Tools offered by an org repo's sources, read from the working tree for source '.'."""
    catalog: dict[str, Tool] = {}
    rows = []
    for name, entry in org.sources.items():
        spec, ref = entry.get("repo", ""), entry.get("ref")
        if spec == ".":
            files, where = walk_files(org.root), "working tree"
        elif is_local(spec):
            raise AstError(f"org source '{name}': only '.' may be used as a local repo path")
        else:
            repo = Repo(normalize_repo(spec, org.root), offline)
            commit, label = repo.resolve(ref)
            files, where = repo.files(commit), f"{label} ({commit[:7]})"
        for tool in discover(name, files):
            catalog[tool.id] = tool
        rows.append([name, spec, where])
    return catalog, rows


def org_set(org: OrgConfig, args) -> tuple[str, dict]:
    name = args.set or "default"
    sets = org.sets
    if name not in sets:
        raise AstError(f"unknown set '{name}'; sets: {', '.join(sorted(sets)) or 'none'}")
    return name, sets[name]


# ---------------------------------------------------------------- commands


def cmd_init(args) -> int:
    root = Path(args.directory or ".").resolve()
    name, template = (ORG_FILE, ORG_TEMPLATE) if args.org else (PROJECT_FILE, PROJECT_TEMPLATE)
    path = root / name
    if path.exists():
        raise AstError(f"{path} already exists")
    path.write_text(template)
    print(f"created {path}")
    if args.org:
        print("next: `ast source add <repo>`, then `ast add <tool> --set default`")
    else:
        print("next: `ast use <org repo>` or `ast source add <repo>`, then `ast list --available`")
    return 0


def cmd_source(args) -> int:
    mode, root = find_root(args)
    cfg = OrgConfig.load(root) if mode == "org" else ProjectConfig.load(root)
    if args.action == "list":
        return source_list(cfg, root, args)
    name = source_add(cfg, args) if args.action == "add" else source_rm(cfg, args)
    if mode == "project":
        return sync(cfg, Lock(root / LOCK_FILE), args)
    catalog, _ = org_catalog(cfg, args.offline)  # proves the source is reachable before saving
    cfg.save()
    if args.action == "add":
        count = sum(1 for t in catalog.values() if t.source == name)
        print(f"added source '{name}' ({count} tools)")
    else:
        print(f"removed source '{name}'")
    return 0


def source_list(cfg: ProjectConfig | OrgConfig, root: Path, args) -> int:
    if isinstance(cfg, OrgConfig):
        table(org_catalog(cfg, args.offline)[1])
        return 0
    plan = build_plan(cfg, Lock(root / LOCK_FILE), offline=args.offline, strict=False)
    table([[s.name, s.spec, f"{s.label} ({s.commit[:7]})", s.origin] for s in plan.sources.values()])
    return 0


def source_add(cfg: ProjectConfig | OrgConfig, args) -> str:
    name = args.name or default_name(args.repo)
    if name in cfg.sources:
        raise AstError(f"source '{name}' already exists (pick another with --name)")
    cfg.add_source(name, args.repo, args.ref)
    return name


def source_rm(cfg: ProjectConfig | OrgConfig, args) -> str:
    """Drop a source that no tool in the config refers to any more."""
    name = args.name
    if name not in cfg.sources:
        raise AstError(f"no source '{name}' in {cfg.path.name}")
    if isinstance(cfg, OrgConfig):
        named = [t for s in cfg.sets.values() for t in s["tools"] + s["exclude"]]
    else:
        named = cfg.added
    users = sorted({t for t in named if t.startswith(name + ":")})
    if users:
        raise AstError(f"source '{name}' is still used by: {', '.join(users)}")
    cfg.remove_source(name)
    return name


def cmd_use(args) -> int:
    cfg, lock = load_project(args)
    if args.remove:
        cfg.clear_org()
        return sync(cfg, lock, args)
    if not args.repo:
        raise AstError("give the org repo: `ast use <repo>` (or `ast use --remove`)")
    previous = (cfg.org or {}).get("set")
    cfg.set_org(args.repo, args.ref)
    sets = build_plan(cfg, lock, offline=args.offline, strict=False).org_config.sets
    chosen = pick_set(args.pick, previous, sets)
    cfg.select_set(chosen)
    code = sync(cfg, lock, args)
    if chosen:
        print(f"using set '{chosen}' from {args.repo}")
    else:
        print(f"using {args.repo}; pick a set with `ast select <set>`:")
        table([[name, s["description"]] for name, s in sets.items()])
    return code


def pick_set(asked: str | None, previous: str | None, sets: dict) -> str | None:
    """The set named with --set; else the one selected before, if the org still has it; else
    the only set; else none, and the user picks."""
    chosen = asked or (previous if previous in sets else None)
    chosen = chosen or (next(iter(sets)) if len(sets) == 1 else None)
    if chosen and chosen not in sets:
        raise AstError(f"unknown set '{chosen}'; sets: {', '.join(sorted(sets)) or 'none'}")
    return chosen


def cmd_select(args) -> int:
    cfg, lock = load_project(args)
    if not cfg.org:
        raise AstError("no org repo in use (run `ast use <org repo>` first)")
    plan = build_plan(cfg, lock, offline=args.offline, strict=False)
    sets = plan.org_config.sets
    if args.name and args.name not in sets:
        raise AstError(f"unknown set '{args.name}'; sets: {', '.join(sorted(sets)) or 'none'}")
    if args.show:
        for name in [args.name] if args.name else sets:
            show_set(sets, name, plan.catalog)
        return 0
    if not args.name:
        list_sets(sets, cfg.org.get("set"))
        return 0
    cfg.select_set(args.name)
    return sync(cfg, lock, args)


def list_sets(sets: dict[str, dict], current: str | None) -> None:
    """The sets with their size and description; the selected one is starred."""
    table([
        ["*" if name == current else " ", name, f"{len(resolve_set(sets, name))} tools", s["description"]]
        for name, s in sets.items()
    ], indent="")  # fmt: skip
    print("`ast select --show <set>` lists a set's tools.")


def cmd_list(args) -> int:
    mode, root = find_root(args)
    if mode == "org":
        return list_org(OrgConfig.load(root), args)
    cfg, lock = ProjectConfig.load(root), Lock(root / LOCK_FILE)
    plan = build_plan(cfg, lock, offline=args.offline, strict=False)
    if args.tree:
        if not plan.org_config:
            raise AstError("no org repo in use, so there are no sets to show (run `ast use <org repo>`)")
        return set_tree(plan.org_config.sets, None, cfg.org.get("set"))
    list_active(root, plan, lock)
    if cfg.disabled:
        print("Disabled:")
        table([[t, plan.origins.get(t, "")] for t in cfg.disabled])
    if args.available:
        list_available([t for t in plan.catalog if t not in plan.origins])
    return 0


def list_active(root: Path, plan: Plan, lock: Lock) -> None:
    """Each wanted tool, where it comes from, and its state: installed, pending or not found."""
    rows = []
    for tool_id, origin in plan.origins.items():
        if tool_id in plan.tools:
            entry = lock.tools.get(tool_id)
            rows.append([tool_id, origin, installed_state(root, entry) if entry else "pending"])
        elif tool_id in plan.missing:
            rows.append([tool_id, origin, "not found in source"])
    if rows:
        print("Active:")
        table(rows)
    else:
        print("No active tools. Add one with `ast add <tool>`.")


def list_available(tool_ids: list[str]) -> None:
    print("Available:" if tool_ids else "Available: nothing more")
    table([[t] for t in tool_ids])


def set_tree(sets: dict[str, dict], only: str | None, selected: str | None = None) -> int:
    """Print sets as an inheritance tree: what each one adds (+) and excludes (-)."""
    if only and only not in sets:
        raise AstError(f"unknown set '{only}'; sets: {', '.join(sorted(sets)) or 'none'}")
    children = {name: [c for c, s in sets.items() if name in s["extends"]] for name in sets}

    def show(name: str, prefix: str, connector: str, inner: str) -> None:
        note = "  <- selected" if name == selected else ""
        description = f"  {sets[name]['description']}" if sets[name]["description"] else ""
        print(f"{prefix}{connector}{name}  ({len(resolve_set(sets, name))} tools){description}{note}")
        gutter = prefix + inner + ("│   " if children[name] else "    ")
        for tool_id in sets[name]["tools"]:
            print(f"{gutter}+ {tool_id}")
        for tool_id in sets[name]["exclude"]:
            print(f"{gutter}- {tool_id}")
        for i, child in enumerate(children[name]):
            last = i == len(children[name]) - 1
            show(child, prefix + inner, "└── " if last else "├── ", "    " if last else "│   ")

    for root in [only] if only else [n for n, s in sets.items() if not s["extends"]]:
        show(root, "", "", "")
    return 0


def list_org(org: OrgConfig, args) -> int:
    sets = org.sets
    if args.tree:
        return set_tree(sets, args.set)
    catalog, _ = org_catalog(org, args.offline)
    used: set[str] = set()
    for name in [args.set] if args.set else sets:
        used.update(show_set(sets, name, catalog))
    if args.available:
        list_available([t for t in catalog if t not in used])
    return 0


def show_set(sets: dict[str, dict], name: str, catalog: dict[str, Tool]) -> dict[str, str]:
    """Print one set's tools (with the set each comes from) and its excludes; return its tools."""
    resolved = resolve_set(sets, name)
    extends = sets[name]["extends"]
    print(f"{name}" + (f" (extends {', '.join(extends)})" if extends else "") + ":")
    table([
        [t, "" if origin == name else f"from {origin}", "" if t in catalog else "not found in source"]
        for t, origin in resolved.items()
    ] or [["(empty)"]])  # fmt: skip
    if sets[name]["exclude"]:
        print("  excluded: " + ", ".join(sets[name]["exclude"]))
    return resolved


@dataclass
class SetEdit:
    """One org set being edited: its name, its own lists, and the tools the org's sources offer."""

    org: OrgConfig
    name: str
    current: dict
    catalog: dict[str, Tool]

    def resolved(self, name: str | None = None) -> dict[str, str]:
        return resolve_set(self.org.sets, name or self.name)


@dataclass
class ProjectEdit:
    """The project's tool lists being edited, with the plan that says where each tool comes from."""

    plan: Plan
    added: list[str]
    disabled: list[str]


def edit_tools(args, org_step, project_step) -> int:
    """Run a step for each tool named on the command line: in an org set, or in the project.

    `org_step(query, edit)` changes `edit.current` and returns the line to print; the set is
    saved at the end. `project_step(query, edit)` changes `edit.added` / `edit.disabled` and returns
    the tool id; the project then syncs, with `--force` for those tools only. A step raises AstError to stop before anything is saved.
    """
    mode, root = find_root(args)
    if mode == "org":
        org = OrgConfig.load(root)
        name, current = org_set(org, args)
        edit = SetEdit(org, name, current, org_catalog(org, args.offline)[0])
        for query in args.tools:
            message = org_step(query, edit)
            org.set_lists(name, current["tools"], current["exclude"])
            print(message)
        org.save()
        return 0
    cfg, lock = ProjectConfig.load(root), Lock(root / LOCK_FILE)
    edit = ProjectEdit(build_plan(cfg, lock, offline=args.offline, strict=False), cfg.added, cfg.disabled)
    args.named = {project_step(query, edit) for query in args.tools}
    cfg.set_tools(edit.added, edit.disabled)
    return sync(cfg, lock, args)


def cmd_add(args) -> int:
    def in_set(query: str, e: SetEdit) -> str:
        tool_id = match(e.catalog, query).id
        if tool_id in e.current["exclude"]:
            e.current["exclude"].remove(tool_id)
        if tool_id not in e.resolved() and tool_id not in e.current["tools"]:
            e.current["tools"].append(tool_id)
        return f"{tool_id} is in set '{e.name}'"

    def in_project(query: str, e: ProjectEdit) -> str:
        tool_id = match(e.plan.catalog, query).id
        if tool_id in e.disabled:
            e.disabled.remove(tool_id)
        if tool_id not in e.plan.set_tools and tool_id not in e.added:
            e.added.append(tool_id)
        return tool_id

    return edit_tools(args, in_set, in_project)


def cmd_rm(args) -> int:
    def in_set(query: str, e: SetEdit) -> str:
        tool_id = resolve_id(query, e.catalog, set(e.resolved()) | set(e.current["tools"]))
        if tool_id not in e.current["tools"]:
            if tool_id in e.resolved():
                raise AstError(
                    f"{tool_id} is inherited by '{e.name}'; exclude it with `ast disable {query} --set {e.name}`"
                )
            raise AstError(f"{tool_id} is not in set '{e.name}'")
        e.current["tools"].remove(tool_id)
        return f"removed {tool_id} from set '{e.name}'"

    def in_project(query: str, e: ProjectEdit) -> str:
        tool_id = resolve_id(query, e.plan.catalog, set(e.plan.origins) | set(e.disabled))
        if tool_id not in e.added:
            if tool_id in e.plan.set_tools:
                raise AstError(
                    f"{tool_id} comes from set '{e.plan.set_tools[tool_id]}'; "
                    f"turn it off for this project with `ast disable {query}`"
                )
            raise AstError(f"{tool_id} was not added to this project")
        e.added.remove(tool_id)
        if tool_id in e.disabled and tool_id not in e.plan.set_tools:
            e.disabled.remove(tool_id)
        return tool_id

    return edit_tools(args, in_set, in_project)


def cmd_toggle(args) -> int:
    """`ast enable` and `ast disable`: per project, or as a set's exclude list in an org repo."""
    enable = args.command == "enable"

    def in_set(query: str, e: SetEdit) -> str:
        inherited = {t: s for parent in e.current["extends"] for t, s in e.resolved(parent).items()}
        tool_id = resolve_id(query, e.catalog, set(inherited) | set(e.current["exclude"]))
        if enable:
            if tool_id not in e.current["exclude"]:
                raise AstError(f"{tool_id} is not excluded from set '{e.name}'")
            e.current["exclude"].remove(tool_id)
        elif tool_id not in inherited:
            raise AstError(f"{tool_id} is not inherited by set '{e.name}' (use `ast rm --set {e.name}`)")
        elif tool_id not in e.current["exclude"]:
            e.current["exclude"].append(tool_id)
        return f"{tool_id} {'included in' if enable else 'excluded from'} set '{e.name}'"

    def in_project(query: str, e: ProjectEdit) -> str:
        tool_id = resolve_id(query, e.plan.catalog, set(e.plan.origins) | set(e.disabled))
        if tool_id not in e.plan.origins:
            raise AstError(f"{tool_id} is not part of this project (add it with `ast add {query}`)")
        if enable and tool_id in e.disabled:
            e.disabled.remove(tool_id)
        elif not enable and tool_id not in e.disabled:
            e.disabled.append(tool_id)
        return tool_id

    return edit_tools(args, in_set, in_project)


def cmd_sync(args) -> int:
    cfg, lock = load_project(args)
    return sync(cfg, lock, args)


def cmd_update(args) -> int:
    cfg, lock = load_project(args)
    if args.sources:
        known = build_plan(cfg, lock, offline=args.offline, strict=False).sources
        unknown = [s for s in args.sources if s not in known]
        if unknown:
            raise AstError(f"unknown source: {', '.join(unknown)}; sources: {', '.join(known) or 'none'}")
    return sync(cfg, lock, args, refresh=set(args.sources) or True)


def cmd_diff(args) -> int:
    """Show how the project's copy of a tool differs from its source (at the locked commit,
    or at --ref). Exit 0 when they are the same, 1 when they differ."""
    cfg, lock = load_project(args)
    plan = build_plan(cfg, lock, offline=args.offline, strict=False)
    tool = match({**{t: Tool.from_id(t) for t in lock.tools}, **plan.catalog}, args.tool)
    entry = lock.tools.get(tool.id)
    src = plan.sources.get(tool.source)
    if src is None:
        raise AstError(f"source '{tool.source}' of {tool.id} is not configured any more")
    path, dest = (entry["path"], entry["dest"]) if entry else (tool.path, tool.dest)
    check_inside(cfg.root, dest, tool.id)
    if not os.path.lexists(cfg.root / dest):
        raise AstError(f"{dest} does not exist (`ast sync` installs it)")
    commit = src.repo.resolve(args.ref)[0] if args.ref else entry["commit"] if entry else src.commit
    label = f"{src.name} {src.repo.release_name(commit, path)}"
    with tempfile.TemporaryDirectory(prefix="ast-") as tmp:
        staged = src.repo.export(commit, path, Path(tmp))
        proc = subprocess.run(
            ["git", "diff", "--no-index", "--no-color", "--", str(staged), dest],
            cwd=cfg.root, capture_output=True, text=True, check=False,
        )  # fmt: skip
    if proc.returncode == 0:
        print(f"{dest} is the same as {label}")
        return 0
    if proc.returncode != 1:
        raise AstError(f"git diff failed: {proc.stderr.strip()}")
    print(f"--- {label}\n+++ {dest} (this project)")
    print(proc.stdout.replace(str(staged).lstrip("/"), label.replace(" ", "@")), end="")
    return 1


def cmd_status(args) -> int:
    """Where the tools come from, their state on disk, pending config changes, and updates.

    Exits 1 when the files on disk differ from the lock or a config change is pending.
    """
    mode, root = find_root(args)
    if mode == "org":
        return status_org(OrgConfig.load(root), args)
    cfg, lock = ProjectConfig.load(root), Lock(root / LOCK_FILE)
    plan = build_plan(cfg, lock, offline=args.offline, strict=False)
    show_origin(plan)
    drift = show_installed(root, lock)
    drift = show_pending(root, plan, lock) or drift
    if not args.offline:
        show_updates(cfg, lock, plan)
    return 1 if drift else 0


def show_origin(plan: Plan) -> None:
    if plan.org:
        chosen = plan.org.get("set") or "none selected (run `ast select`)"
        print(f"org: {plan.org['repo']} @ {plan.org['label']} ({plan.org['commit'][:7]}), set: {chosen}")
    if plan.sources:
        print("sources:")
        table([[s.name, s.spec, f"{s.label} ({s.commit[:7]})"] for s in plan.sources.values()])


def show_installed(root: Path, lock: Lock) -> bool:
    """Print each locked tool's state on disk; True if any is not `ok`."""
    if not lock.tools:
        print("no tools installed")
        return False
    print("tools:")
    rows = [[installed_state(root, entry), tool_id, entry["dest"]] for tool_id, entry in lock.tools.items()]
    table(rows)
    return any(row[0] != "ok" for row in rows)


def show_pending(root: Path, plan: Plan, lock: Lock) -> bool:
    """Print the changes that `ast sync` would make; True if there are any."""
    changes = pending(plan, lock)
    if not changes and not plan.missing:
        return False
    print("pending (run `ast sync`):")
    rows = [[verb, tool_id, pending_note(root, plan, lock, verb, tool_id)] for verb, tool_id in changes]
    table(rows + [["not found", t, ""] for t in plan.missing])
    return True


def pending_note(root: Path, plan: Plan, lock: Lock, verb: str, tool_id: str) -> str:
    """Why `ast sync` would not make this change, and the way out; empty if it would."""
    if verb == "install":
        origin = blocking_copy(plan, root, tool_id)
        if origin is None:
            return ""
        dest, name = plan.tools[tool_id].dest, Tool.from_id(tool_id).name
        return f"blocked: {dest} exists and ast does not manage it; {origin} (`ast diff {name}`, then `ast add {name} --force`)"
    entry = lock.tools.get(tool_id)
    edited = entry is not None and installed_state(root, entry) == "modified"
    return "blocked: local changes (undo the edit, or `ast sync --force`)" if edited else ""


def show_updates(cfg: ProjectConfig, lock: Lock, plan: Plan) -> None:
    try:
        fresh = build_plan(cfg, lock, refresh=True, strict=False)
    except AstError as e:
        print(f"could not check for updates: {e}", file=sys.stderr)
        return
    rows = update_rows(plan, fresh)
    if rows:
        print("updates available (run `ast update`):")
        table(rows)
    else:
        print("no updates available")


def update_rows(plan: Plan, fresh: Plan) -> list[list[str]]:
    """What `ast update` would change: the org, each moved source, then each tool."""
    return moved_origins(plan, fresh) + changed_tools(plan, fresh)


def moved_origins(plan: Plan, fresh: Plan) -> list[list[str]]:
    rows = []
    if plan.org and fresh.org["commit"] != plan.org["commit"]:
        rows.append(["org", f"{plan.org['commit'][:7]} -> {fresh.org['commit'][:7]}"])
    for name, src in fresh.sources.items():
        old = plan.sources.get(name)
        if source_moved(old, src):
            rows.append([name, f"{old.label} ({old.commit[:7]}) -> {src.label} ({src.commit[:7]})"])
    return rows


def source_moved(old: Source | None, new: Source) -> bool:
    """A source of the project moved to another commit (the org's own `.` moves with the org)."""
    return old is not None and old.commit != new.commit and new.spec != "."


def changed_tools(plan: Plan, fresh: Plan) -> list[list[str]]:
    rows = [
        ["install", t] if t not in plan.tools else ["update", t]
        for t in fresh.tools
        if t not in plan.tools or fresh.trees[t] != plan.trees[t]
    ]
    return rows + [["remove", t] for t in plan.tools if t not in fresh.tools]


def status_org(org: OrgConfig, args) -> int:
    catalog, rows = org_catalog(org, args.offline)
    print("sources:")
    table(rows or [["(none)"]])
    problems = 0
    print("sets:")
    for name in org.sets:
        resolved = resolve_set(org.sets, name)
        absent = [t for t in resolved if t not in catalog]
        problems += len(absent)
        print(f"  {name}: {len(resolved)} tools" + ("" if not absent else f", {len(absent)} not found:"))
        table([[t] for t in absent], indent="    ")
    return 1 if problems else 0


def cmd_set(args) -> int:
    args.org = True
    _, root = find_root(args)
    org = OrgConfig.load(root)
    return {"list": set_list, "new": set_new, "rm": set_rm}[args.action](org, args)


def set_list(org: OrgConfig, args) -> int:
    sets = org.sets
    table([
        [name, f"{len(resolve_set(sets, name))} tools", ", ".join(s["extends"]), s["description"]]
        for name, s in sets.items()
    ], indent="")  # fmt: skip
    return 0


def set_new(org: OrgConfig, args) -> int:
    sets = org.sets
    if args.name in sets:
        raise AstError(f"set '{args.name}' already exists")
    extends = [e for e in (args.extends or "").split(",") if e]
    unknown = [e for e in extends if e not in sets]
    if unknown:
        raise AstError(f"cannot extend unknown set: {', '.join(unknown)}")
    org.add_set(args.name, extends, args.description or "")
    org.save()
    print(f"created set '{args.name}'")
    return 0


def set_rm(org: OrgConfig, args) -> int:
    sets = org.sets
    if args.name not in sets:
        raise AstError(f"unknown set '{args.name}'; sets: {', '.join(sorted(sets)) or 'none'}")
    users = [n for n, s in sets.items() if args.name in s["extends"]]
    if users:
        raise AstError(f"set '{args.name}' is extended by: {', '.join(users)}")
    org.remove_set(args.name)
    org.save()
    print(f"removed set '{args.name}'")
    return 0


def source_prompts(args) -> dict:
    """Prompts that the org repo and the sources offer: name -> (origin, function that returns the text)."""
    try:
        mode, root = find_root(args)
    except AstError:
        return {}  # not in a project: only the built-in prompts
    found: dict = {}

    def offer(name: str, origin: str, file: str, read) -> None:
        found.setdefault(name, (origin, lambda: expand(read(file), read, f"{origin}:{file}")))

    if mode == "org":

        def read_local(path: str) -> str | None:
            return (root / path).read_text() if (root / path).is_file() else None

        for path in sorted((root / PROMPT_DIR).glob("*.md")):
            offer(path.stem, "this repo", PROMPT_DIR + path.name, read_local)
        return found
    plan = build_plan(ProjectConfig.load(root), Lock(root / LOCK_FILE), offline=args.offline, strict=False)
    for src in plan.sources.values():
        for file in src.repo.files(src.commit):
            name = prompt_name(file)
            if name:
                offer(name, src.name, file, lambda path, s=src: s.repo.read(s.commit, path))
    return found


def prompt_name(file: str) -> str | None:
    """`prompts/<name>.md` in a source repo is the prompt <name>; anything else is not a prompt."""
    if not (file.startswith(PROMPT_DIR) and file.endswith(".md")):
        return None
    name = file[len(PROMPT_DIR) : -3]
    return name if name and "/" not in name else None


def source_prompt_names(files: list[str]) -> set[str]:
    """The prompts among a source repo's files that `ast prompt <name>` prints as its own."""
    return {name for f in files if (name := prompt_name(f)) and name not in BUILTIN}


def org_steps(name: str, args, offered: dict) -> str | None:
    """The org repo's own steps for `ast prompt setup` or `adopt`: its prompts/<name>.md, if any."""
    if not args.args:  # no repo named: use the org repo this project already uses
        return offered[name][1]() if name in offered else None
    spec = args.args[0]
    try:
        repo = Repo(normalize_repo(spec, Path(args.directory or ".").resolve()), args.offline)
        commit, _ = repo.resolve(None)
        text = repo.read(commit, f"{PROMPT_DIR}{name}.md")
        return expand(text, lambda path: repo.read(commit, path), spec) if text else None
    except AstError as e:
        print(f"ast: could not read {spec} for its own {name} steps: {e}", file=sys.stderr)
        return None


def cmd_prompt(args) -> int:
    offered = source_prompts(args)
    extra = {n: p for n, p in offered.items() if n not in BUILTIN}
    if not args.name:
        print("Prompts for a coding agent. Print one with `ast prompt <name>` and tell the agent to follow it.")
        rows = [[name, "built in", description] for name, (description, _) in BUILTIN.items()]
        rows += [[name, f"from {origin}", title(load(), name)] for name, (origin, load) in extra.items()]
        table(rows)
    elif args.name in BUILTIN:
        steps = org_steps(args.name, args, offered) if args.name in ("setup", "adopt") else None
        print(BUILTIN[args.name][1](args.args, steps), end="")
    elif args.name in extra:
        print(fill(extra[args.name][1](), args.args).rstrip("\n"))
    else:
        raise AstError(f"unknown prompt '{args.name}'; prompts: {', '.join([*BUILTIN, *extra])}")
    return 0


# ---------------------------------------------------------------- parser


def build_parser() -> argparse.ArgumentParser:
    try:
        version = metadata.version("ai-setup-tool")
    except metadata.PackageNotFoundError:
        version = "unknown"
    parser = argparse.ArgumentParser(
        prog="ast",
        description="AI setup tool: manage a project's agentic tools (skills, agents, commands, "
        "scripts) from referenced repos and org-wide sets.",
    )
    parser.add_argument("--version", action="version", version=f"ast {version}")
    parser.add_argument("-C", dest="directory", metavar="DIR", help="run as if started in DIR")
    parser.add_argument("--org", action="store_true", help="act on the org repo (ast-org.toml)")
    parser.add_argument("--offline", action="store_true", help="do not fetch from remotes")
    sub = parser.add_subparsers(dest="command", required=True, metavar="command")

    def command(name: str, func, help: str, *, tools=False, set_=False, force=False, aliases=()):
        p = sub.add_parser(name, help=help, description=help, aliases=list(aliases))
        p.set_defaults(func=func)
        # the global flags are also accepted after the command name
        p.add_argument("--org", action="store_true", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
        p.add_argument("--offline", action="store_true", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
        if tools:
            p.add_argument("tools", nargs="+", metavar="tool", help="name, kind/name or source:kind/name")
        if set_:
            p.add_argument("--set", metavar="SET", help="in an org repo: the set to act on (default: default)")
        if force:
            p.add_argument("--force", action="store_true", help="overwrite local changes to installed tools")
        return p

    command("init", cmd_init, "create ast.toml here (or ast-org.toml with --org)")

    p = command("source", cmd_source, "add, remove or list the repos that tools come from")
    actions = p.add_subparsers(dest="action", required=True, metavar="action")
    a = actions.add_parser("add", help="reference a repo that holds tools")
    a.add_argument("repo", help="git URL, GitHub owner/repo, or a local path starting with ./ ../ / or ~")
    a.add_argument("--name", help="name for the source (default: from the repo)")
    a.add_argument("--ref", help="tag, branch, commit, or 'latest-tag' (default: the default branch)")
    a = actions.add_parser("rm", help="drop a source")
    a.add_argument("name")
    actions.add_parser("list", help="list sources and the commit each is at")

    p = command("use", cmd_use, "import an org repo's sets into this project", force=True)
    p.add_argument("repo", nargs="?", help="org repo: git URL, GitHub owner/repo, or local path")
    p.add_argument("--ref", help="tag, branch, commit, or 'latest-tag'")
    p.add_argument("--set", dest="pick", metavar="SET", help="select this set right away")
    p.add_argument("--remove", action="store_true", help="stop using the org repo")

    p = command("select", cmd_select, "select a set from the org repo (no name: list the sets)", force=True)
    p.add_argument("name", nargs="?")
    p.add_argument("--show", action="store_true", help="list the set's tools (no name: every set's) and select nothing")

    p = command("list", cmd_list, "list active tools", set_=True)
    p.add_argument("-a", "--available", action="store_true", help="also list tools not in use")
    p.add_argument("-t", "--tree", action="store_true", help="show the org's sets as an inheritance tree")

    command("add", cmd_add, "add tools to the project (or to a set in an org repo)", tools=True, set_=True, force=True)
    command("rm", cmd_rm, "remove tools you added (or from a set in an org repo)", tools=True, set_=True, force=True)
    command("enable", cmd_toggle, "turn a disabled tool back on", tools=True, set_=True, force=True)
    command(
        "disable", cmd_toggle, "turn a tool off without removing it from the config", tools=True, set_=True, force=True
    )
    command("status", cmd_status, "show installed tools, local changes and available updates")
    p = command("diff", cmd_diff, "show how a tool's copy in the project differs from its source")
    p.add_argument("tool", help="name, kind/name or source:kind/name")
    p.add_argument("--ref", help="compare with this tag, branch or commit of the source (default: the locked one)")
    command("sync", cmd_sync, "make installed files match ast.toml and ast.lock", force=True)
    p = command("update", cmd_update, "move sources to the newest commit of their ref and reinstall", force=True)
    p.add_argument("sources", nargs="*", metavar="source", help="only these sources (default: all, and the org repo)")

    p = command("set", cmd_set, "manage sets in an org repo")
    actions = p.add_subparsers(dest="action", required=True, metavar="action")
    actions.add_parser("list", help="list sets")
    a = actions.add_parser("new", help="create a set")
    a.add_argument("name")
    a.add_argument("--extends", metavar="SET[,SET]", help="sets this one builds on")
    a.add_argument("--description")
    a = actions.add_parser("rm", help="delete a set")
    a.add_argument("name")

    def cmd_help(args) -> int:
        target = sub.choices.get(args.topic) if args.topic else parser
        if target is None:
            raise AstError(f"unknown command '{args.topic}'; commands: {', '.join(sub.choices)}")
        target.print_help()
        return 0

    p = command(
        "prompt", cmd_prompt, "print a prompt for a coding agent to follow (no name: list them)", aliases=["ai"]
    )
    p.add_argument("name", nargs="?", help="setup, adopt, update, org, or a prompt from the org repo or a source")
    p.add_argument("args", nargs="*", metavar="arg", help="e.g. the org repo for `setup`")

    p = command("help", cmd_help, "show help for ast, or for one command")
    p.add_argument("topic", nargs="?", metavar="command")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.func(args) or 0
    except AstError as e:
        print(f"ast: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
