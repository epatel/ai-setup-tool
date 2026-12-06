"""Find the tools a source repo offers, and match user input against them."""

from __future__ import annotations

import difflib
from dataclasses import dataclass

from .errors import AstError

# kind -> where a tool of that kind is installed in a project
DESTS = {
    "skill": ".claude/skills/{name}",
    "agent": ".claude/agents/{name}.md",
    "command": ".claude/commands/{name}.md",
    "script": ".claude/scripts/{name}",
    "card": "cards/{name}.md",
}


def _skill(root: str, rest: str) -> tuple[str, str] | None:
    """`<name>/SKILL.md` under the root: the tool is the whole directory."""
    parts = rest.split("/")
    return (parts[0], root + parts[0]) if len(parts) == 2 and parts[1] == "SKILL.md" else None


def _markdown(root: str, rest: str) -> tuple[str, str] | None:
    """`<name>.md` directly under the root."""
    return (rest[:-3], root + rest) if "/" not in rest and rest.endswith(".md") else None


def _any_file(root: str, rest: str) -> tuple[str, str] | None:
    """Any file directly under the root, named with its extension."""
    return (rest, root + rest) if "/" not in rest else None


# Places a source repo may keep tools, in order of precedence when a name appears twice:
# (kind, folder, how a file path under that folder names a tool and its path).
_PLACES = (
    ("skill", "", _skill),
    ("skill", "skills/", _skill),
    ("skill", ".claude/skills/", _skill),
    ("agent", "agents/", _markdown),
    ("agent", ".claude/agents/", _markdown),
    ("command", "commands/", _markdown),
    ("command", ".claude/commands/", _markdown),
    ("script", "scripts/", _any_file),
    ("card", "cards/", _markdown),
)


@dataclass(frozen=True)
class Tool:
    source: str
    kind: str
    name: str
    path: str = ""  # file or directory inside the source repo

    @property
    def id(self) -> str:
        return f"{self.source}:{self.kind}/{self.name}"

    @property
    def dest(self) -> str:
        return DESTS[self.kind].format(name=self.name)

    @classmethod
    def from_id(cls, tool_id: str) -> Tool:
        source, sep, rest = tool_id.partition(":")
        kind, sep2, name = rest.partition("/")
        has_all_parts = bool(sep and sep2 and source and name)
        if not has_all_parts or kind not in DESTS:
            raise AstError(f"'{tool_id}' is not a tool id (expected source:kind/name)")
        return cls(source, kind, name)


def _visible(name: str) -> bool:
    """Empty names and dot-names (`.hidden`, `.md` alone) are not tools."""
    return bool(name) and not name.startswith(".")


def discover(source: str, files: list[str]) -> list[Tool]:
    """List the tools in a repo, given the paths of all its files."""
    found: dict[tuple[str, str], Tool] = {}
    for kind, root, read in _PLACES:
        for f in files:
            hit = read(root, f[len(root) :]) if f.startswith(root) else None
            if hit and _visible(hit[0]):
                found.setdefault((kind, hit[0]), Tool(source, kind, *hit))
    return sorted(found.values(), key=lambda t: t.id)


def match(catalog: dict[str, Tool], query: str) -> Tool:
    """Resolve `name`, `kind/name`, `source:name` or `source:kind/name` to exactly one tool."""
    source, kind, name = _parse_query(query)
    hits = [t for t in catalog.values() if _fits(t, source, kind, name)]
    if len(hits) == 1:
        return hits[0]
    raise _no_match(catalog, query, name, hits)


def _parse_query(query: str) -> tuple[str, str, str]:
    """(source, kind, name); a part the query leaves out is ''."""
    source, sep, rest = query.partition(":")
    if not sep:
        source, rest = "", query
    kind, sep, name = rest.partition("/")
    if not sep:
        kind, name = "", rest
    return source, kind, name


def _no_match(catalog: dict[str, Tool], query: str, name: str, hits: list[Tool]) -> AstError:
    """The error for a query that matches several tools, or none (with close names as a hint)."""
    if hits:
        return AstError(f"'{query}' is ambiguous: {', '.join(sorted(t.id for t in hits))}")
    close = difflib.get_close_matches(name, sorted({t.name for t in catalog.values()}), n=3)
    hint = f" (did you mean {', '.join(close)}?)" if close else " (see `ast list --available`)"
    return AstError(f"no tool matches '{query}'{hint}")


def _fits(tool: Tool, source: str, kind: str, name: str) -> bool:
    """The tool has this name, and this source and kind where the query gives them."""
    if tool.name != name:
        return False
    return (not source or tool.source == source) and (not kind or tool.kind == kind)


def resolve_id(query: str, catalog: dict[str, Tool], known: set[str]) -> str:
    """Like match, but also finds tools named in config that the sources no longer offer."""
    pool = dict(catalog)
    for tool_id in known:
        pool.setdefault(tool_id, Tool.from_id(tool_id))
    return match(pool, query).id
