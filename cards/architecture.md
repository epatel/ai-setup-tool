# architecture

How the `aisetup` package turns config files into installed tools.

```mermaid
flowchart LR
    cli[cli.py<br>argparse, one function per command] --> config[config.py<br>ast.toml / ast-org.toml, resolve_set]
    cli --> engine[engine.py<br>Lock, build_plan, apply, pending]
    cli --> catalog[catalog.py<br>discover, match]
    engine --> config
    engine --> catalog
    engine --> gitrepo[gitrepo.py<br>cached bare clones]
    cli --> gitrepo
    engine --> cardindex[cardindex.py<br>CARDS.md block, CLAUDE.md import]
    cli --> prompts[prompts.py<br>built-in agent prompts]
```

Dependencies point one way: `cli` → `engine` → `config` / `catalog` / `gitrepo`. The leaf
modules (`config`, `catalog`, `gitrepo`, `cardindex`) do not import each other. `errors.AstError` is the only exception the CLI
catches; raise it for anything the user can act on, and `main` prints it and exits 2.

## The two modes

`cli.find_root` walks up from the working directory. A directory with `ast.toml` is a
**project**; one with only `ast-org.toml` is an **org repo**. `--org` or `--set` forces org
mode when both files exist. `list` and `status` start with a check that hands org mode to
`list_org` / `status_org`. `source` and `set` pick one function per action (`source_add`,
`set_new`, ...); the `source_*` ones serve both modes. `add`, `rm`, `enable` and `disable`
share `cli.edit_tools`: it loads the set or the project, runs the command's step for each
named tool, and saves only when every step passed. Each command gives two small steps, one
per mode.

## Project flow

Every project command that changes something follows the same shape:

1. Load `ProjectConfig` and `Lock`.
2. `build_plan(strict=False)` to get the catalog, then edit the config **in memory**.
3. `cli.sync`: `build_plan` again (strict), `apply`, then save config and lock;
   `report_moves`, `report_actions` and `report_blocked` print the result. Blocked lines go
   to stderr as `blocked    <tool>: <why> (<way out>)`; `ast prompt` texts rely on that
   prefix. `edit_tools` stores the named tools in `args.named`: `--force` reaches only them,
   and blocks of other tools become one summary line that does not start with `blocked`.

Because saving is last, a command that fails leaves both files untouched.

`build_plan` produces a `Plan`: the org commit and its parsed `ast-org.toml`, each `Source`
pinned to a commit, the catalog of every tool those sources offer, and the wanted tools
(set tools + `tools.add` − `tools.disable`) with their git tree ids. It reuses locked
commits unless `refresh` says otherwise, so only `ast update` moves a source. A `_Resolver`
does the pinning (`org`, `source`, `_pin`; a locked commit applies while `_lock_matches`),
with one cached `Repo` per URL; `_choose_tools` then fills origins, tools and missing.

`apply` compares the plan with the lock and the files on disk, copies or removes files, and
rewrites the lock in memory. One run is an `_Applier`, in this order: `check_paths` (every
path, before any write), `remove_unwanted`, `install` for each tool (which decides between
keep, update, restore, adopt and blocked), then `index_cards`.

Read-only project commands: `ast status` (`show_*` per section), `ast list`, `ast select
--show` (a set's tools through `show_set`, as in an org repo) and `ast diff`, which exports
the tool at the locked commit (or `--ref`) into a temporary directory and runs `git diff
--no-index` against the project's copy.

## Org flow

Org-mode commands edit `ast-org.toml` directly through `OrgConfig`. There is no lock and
nothing is installed. `cli.org_catalog` lists the tools of the org's sources; for the source
`.` it walks the working tree, so a new skill can be added to a set before it is committed.

## Prompts

`ast prompt <name>` prints text for a coding agent. `prompts.py` holds the built-in ones
(`setup`, `adopt`, `update`, `org`) as templates with no logic beyond inserting their arguments. Any source,
including the org repo, can offer more as `prompts/<name>.md`; `cli.source_prompts` reads
them from the locked commit (or from the working tree in an org repo). They are never
installed. A `{{include path}}` line is replaced by that file from the same repo
(`prompts.expand`, one level). A built-in name wins over a source prompt of the same name,
with one exception in spirit: `ast prompt setup` and `ast prompt adopt` append the org
repo's `prompts/setup.md` or `prompts/adopt.md` as extra steps (`cli.org_steps`). With a repo argument it reads that repo's default branch directly, so it
works before the project uses the org repo; with none it uses the org repo in use. The command works
outside a project, where only the built-ins exist.

## Git access

`gitrepo.Repo` keeps one bare clone per URL under `~/.cache/ast/repos/` and reads it with
`ls-tree`, `rev-parse`, `show` and `archive`. Nothing is ever checked out. A URL is fetched
at most once per process (`_fetched`); tests clear that set between CLI calls. A fetch mirrors
branches and tags with explicit refspecs, so tags deleted upstream are pruned (`--tags` alone
never prunes them, and `latest-tag` would keep picking a retracted release).
