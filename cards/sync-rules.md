# sync-rules

What `engine.apply` may and may not do to files in a project, and what the lock records.

## The lock entry

`ast.lock` holds, per installed tool: `path` (in the source repo), `dest` (in the project),
`commit`, `tree` and `hash`. The last two answer different questions:

- `tree` is the git object id of the tool's path at the source commit. It changes when the
  **upstream** content changes. Comparing it needs no file export.
- `hash` is `engine.tree_hash` of the installed files. It changes when someone edits the
  **local** copy. It ignores `__pycache__` and `.DS_Store`, which tools create when they run.

Per source the lock holds `repo` and `ref` as written in the config, plus `commit` and
`label`. A locked commit is reused only while `repo` and `ref` still match the config, so
editing a ref by hand takes effect on the next sync.

## Decision table for one wanted tool

| Lock entry | Upstream (`tree`) | Local files | Result |
| --- | --- | --- | --- |
| none | — | dest absent | install |
| none | — | dest present, same content | adopt (lock it, copy nothing) |
| none | — | dest present, different | **blocked** unless `--force` |
| yes | same | ok | nothing |
| yes | same | modified | keep the edit, report `modified` (not an error) |
| yes | same | missing | restore |
| yes | changed | ok or missing | update |
| yes | changed | modified | **blocked** unless `--force` |

A locked tool that is no longer wanted is removed, unless its files are modified: then the
removal is **blocked** and the lock entry stays.

## The card index

After files are in place, `apply` rewrites the block between the `ast:cards` markers in
`CARDS.md` from the locked cards, every run. Only that block is `ast`'s; the rest of the
file is kept. When there are cards and neither `CLAUDE.md` nor `AGENTS.md` contains
`@CARDS.md`, one import line is added (once): under the first `Cards` heading (any level)
if the file has one, so a project's hand-written cards section holds it, otherwise as a new
`## Cards` section at the end. With no cards left the block is emptied;
the file and the import stay, so the import never dangles.

A card's `trigger` is refreshed from the source whenever the installed copy matches the
planned content, so a source can improve its index line without changing the card.

## Invariants

- Nothing with local edits, and nothing `ast` did not install, is overwritten or deleted
  without `--force`.
- A blocked tool keeps its old lock entry, so the next run sees the same situation. The
  command still applies everything else and exits 1.
- `--force` on `add`, `rm`, `enable` or `disable` reaches only the tools named on the
  command line (`args.named`, set by `cli.edit_tools`): `ast add X --force` never overwrites another edited
  or unmanaged tool. Those commands also report blocks of other tools as one line
  (`N other tools are still blocked`). `sync`, `update`, `use` and `select` force everything.
- `ast status` marks a pending install as blocked when its destination holds a different
  file that `ast` did not install (`engine.unmanaged_conflict` exports the tool to compare);
  an identical copy is not blocked, because `apply` adopts it.
- A blocked unmanaged copy is described by `engine.copy_origin`: it exports each version of
  the tool (`Repo.versions`: the commits up to the locked one that changed its path, at most
  50) and compares content hashes. A match is named by `Repo.release_name`, the newest tag
  with the same object id at that path: `it is <source> <tag>, unedited`, safe to replace.
  No match: `it matches no version in <source>`. Both `apply` and `ast status` say it, and
  `ast diff <tool> [--ref R]` shows the difference without sending anyone into the cache.
- Removing a tool also removes parent directories it leaves empty, up to the project root.
- Every destination, in the plan and in the lock, must be inside the project root. All of
  them are checked before anything is removed or written (`fsutil.check_inside`): the
  lock is a committed file, so a hand-edited `dest` must not reach outside the project.
- `ast.toml`, `ast-org.toml`, `ast.lock` and the card index are written atomically
  (temporary file + rename), so a crash never leaves half a file.
- Two wanted tools that map to the same destination are an error before anything is written.
- Files are exported with `git archive` and extracted with tarfile's `data` filter, into a
  temporary directory, then moved into place.

## Exit codes

0 done or clean. 1 something was blocked (`sync`-type commands) or local files differ from
the lock (`status`). 2 an `AstError`: nothing was written.
