# Project Plan: ast (AI setup tool)

## Goal
A project keeps its agentic setup (skills, agents, commands, scripts) as a committed config
that `ast` can install, check and update from the repos it references. An organisation can
publish named sets of tools from one repo, and projects select a set and adjust it locally.

## Non-goals
- Installing anything outside the project directory (no `~/.claude/`, no system tools).
- Wiring hooks or MCP servers into `settings.json` / `.mcp.json`. `ast` copies files only.
- Claude Code plugin marketplaces. They have their own install mechanism.
- Supporting agents other than Claude Code layouts (`.claude/...`) for now.

## Milestones
- [x] M1 — Project commands: init, source, add, rm, enable, disable, list, status, sync, update.
- [x] M2 — Org repos: `ast use`, `ast select`, sets with extends/exclude, org-mode commands.
- [x] M3 — This repo uses `ast` for its own skills and the ai.memention.net/setup patterns.
- [x] M4 — Publish: MIT license, release v0.1.0 tagged, install from GitHub verified.
  v0.2.0–v0.3.0 released 2026-12-05 and v0.4.0 on 2026-12-06 with `make release`; installs
  pin the release tag. v0.5.0 released 2026-12-26.
- [ ] M5 — Replace the ai.memention.net/setup process with `ast` + `epatel/ast-repo`. An
      agent is still started by a URL; the page tells it to install `ast` and follow
      `ast prompt setup epatel/ast-repo`.
  - [ ] M5.1 — Bootstrap page (ADOPT.md style): check for `ast`, install with consent,
        run the setup prompt. Live as a trial at ai.memention.net/setup-ast (source
        `site/setup-ast` in `../ai-setup`), installing `ast` v0.5.0 (since 2026-12-28) and
        requiring 0.4.0 or newer. Tried end
        to end on `tiiny-models` (adopt path) and `model-modifier` (fresh path).
  - [x] M5.2 — `ast-repo`'s `default` set leaves what /setup leaves: review-agentic-setup,
        the agent-setup card, the agent-docs checker script + command. Pattern cards are in
        no set (their prompts include them); the separate `memention-setup` set is gone.
  - [x] M5.3 — The patterns as org prompts in `ast-repo/prompts/`, one per pattern, each
        including its pattern text from `cards/` with `{{include}}`. The scope table in
        `prompts/setup.md` also has an Agent Skills row, as /setup has. Not yet tried on a
        real project.
  - [x] M5.4 — `ast prompt setup <repo>` appends the repo's `prompts/setup.md`; prompts can
        include files from their repo.
  - [ ] M5.5 — Changelog on update: the update prompt reads the org repo's changelog
        between the old and new org commit.
  - [x] M5.6 — Migration: `ast prompt adopt <org repo>` appends the org repo's
        `prompts/adopt.md`. In `ast-repo` that maps a /setup record onto `ast` (default set,
        applied skills, copied cards), keeps `declined` as a comment line in `ast.toml`, and
        removes `.claude/agent-setup.json`. The setup runs it when it finds the record.
        Released in ast 0.3.0. Rehearsed on a clone of `steely` from before its switch.
  - [ ] M5.7 — Tag `ast-repo`, run the whole flow on real projects, then switch /setup.
        `ast-repo` is tagged v2026.12.05 (projects still follow `main`); its demo set
        `proj-fenix` is gone. Agent runs of `setup-ast` from a fresh session: the adopt
        path on `tiiny-models` (a /setup project) passed on 2026-12-05: older skill
        release replaced, declined patterns kept, record removed, status ok. The fresh
        path on `model-modifier` (local only, no remote) passed the same day: `docs` set,
        scope table with reasons, only confirmed patterns applied (standing-defaults, a
        `tai` guard hook). It showed that a fresh setup never wrote the declined line;
        `ast-repo`'s setup.md now keeps it. `steely` was switched by hand earlier the same
        day. **Paused before the switch (2026-12-05).** Both flows run side by side safely:
        nothing in the `setup-ast` flow sends an agent to /setup (setup.md forbids it; the
        two cards that say "/setup Step 3" are only read through prompts that override
        it). The switch, when resumed: decide what happens to the old page
        (keep at /setup-classic, or delete) and to /setup-ast (pointer, copy, or remove);
        make `site/setup` the bootstrap; fix the "/setup Step 3" lines in the cards at the
        source in `../ai-setup` and drop the note in `ast-repo`'s prompts; add a changelog
        item telling set-up projects to run the setup again (it adopts).
  - [x] M5.8 — The tools that `ast` projects get understand `ast.lock`. The checker (source
        `../ai-setup/site/cards/`, published; copy in `ast-repo/scripts/`) takes `ast.lock`
        as the record: no false warning, and an old `agent-setup.json` next to it points to
        `ast prompt adopt`. `review-agentic-setup` (agent-skills v2026.12.05.2) treats the
        locked tools as upstream-owned and points to `ast prompt update`. This repo's old
        record is gone. Projects pick both up on `ast update`; `steely`, `tiiny-models` and
        `model-modifier` did so on 2026-12-05 (checker: 0 errors, 0 warnings in each).
        All three were updated again on 2026-12-06 (agent-skills v2026.12.06, org
        `cbf6f62`; only `ast.lock` changed).
  - [x] M5.9 — Act on the feedback from moving `presentation-builder` to `ast` with a
        standalone adopt (2026-12-06; `../presentation-builder/ast-feedback.md`, items #1–#10).
    - [x] 1. `ast-repo` prompts (uncommitted): adopt recommends the closest set (#7), tells
          whether a blocked copy is an unedited older release, reading it on GitHub and not in
          the cache (#2), tidies a doubled `## Cards` heading and hand-written lines for
          adopted cards (#3), rewrites prose about the older setup (#4), offers new skills
          and patterns when run on its own (#1), and keeps the record while a block is
          undecided (#10). Every checker command uses the project's Python (#9).
    - [x] 2. For the next release (done, not released): `ast status` marks a pending install
          blocked when a different, unmanaged file is in the way, with `ast add <tool>
          --force` as the way out; an identical copy is not blocked (#5). `add`, `rm`,
          `enable` and `disable` report other tools' blocks as one line (#6), and their
          `--force` reaches only the named tools: before, `ast add X --force`, which the
          adopt prompt uses, also overwrote every other blocked tool. `@CARDS.md` goes
          under an existing `Cards` heading (#3). 45 tests; health 9.55, all files healthy.
    - [x] 3. For the next release (done, not released): a blocked unmanaged copy says what
          it is, in `apply` and in `ast status`: `it is <source> <tag>, unedited` or `it
          matches no version in <source>` (#2; it compares each version of the tool's path,
          up to 50). `ast diff <tool> [--ref R]` shows the copy against the locked release or
          any ref, so no prompt sends an agent into the cache (#2). `ast select --show [set]`
          lists a set's tools from a project (#7; not `ast list --set`, because `--set`
          switches to org mode). The built-in adopt and update prompts and `ast-repo`'s adopt
          step 3 use them. 47 tests; health 9.55. Not done: `ast list --new`; adopt step 9
          computes the same from `ast list --available`. Steps 2 and 3 shipped in v0.4.0
          (2026-12-06).
    - [x] 4. `ai-setup` (site version 2026-12-06, copies in `ast-repo`): the checker's
          `tool_entry_errors` is a table of checks and `main` calls `run_checks` (9.22 →
          9.83; 200,000 entries identical to before), and a non-string tools `form` is an
          ERROR, not a crash (#8). In an `ast` project the checker warns about lines in
          `CLAUDE.md`, `AGENTS.md` or own cards that still name `agent-setup.json`,
          `skills_release` or ai.memention.net/setup; files `ast` installed are skipped
          (#4). The code-health card excludes ast-installed paths from aihealth, with a
          changelog item (#8). `ast-repo`'s agent-setup card says not to list skills in
          `CLAUDE.md`, and names `ast diff`, `ast select --show` and per-tool `--force`
          (#10). `/setup-ast` gets a `text/plain` location in `vps_ai/nginx` (#10); the live
          server needs the manual step `deploy-server.sh` prints.
    - Open, for the user: a structured `declined = [...]` key or `ast decline` instead of the
      comment line (a schema change); projects pinning an `ast-repo` tag instead of `HEAD`.

## Decisions
- 2026-11-22 — Python 3.11+ with uv, not Rust. The work is git, file copies and TOML. Locked.
- 2026-11-22 — Package is `aisetup`, command is `ast` (`ast` is a stdlib module). Locked.
- 2026-11-22 — `ast.toml` (TOML, hand-editable, comments kept) + `ast.lock` (JSON). Locked.
- 2026-11-22 — Installed files are committed with the project; the lock records the commit,
  the git tree id and a content hash per tool. Locked.
- 2026-11-22 — Tools are found by path convention in source repos, with no manifest file.
- 2026-11-22 — Sources move only on `ast update`; local edits are never overwritten without
  `--force`. Locked.
- 2026-11-22 — Org sources must be remote URLs or `.` (the org repo itself), so a set
  resolves the same on every machine.
- 2026-11-22 — MIT license. Public at github.com/epatel/ai-setup-tool; demo org repo at
  github.com/epatel/ast-repo.
- 2026-12-05 — Users install a pinned release tag, not `main`. `make release V=x.y.z`
  (`dev/release.py`) bumps, pins the README, tags, pushes and publishes the GitHub release
  with notes from the commit subjects. After a release, pin `../ai-setup/site/setup-ast` by
  hand and publish it.
- 2026-12-05 — In the ast flow, the chosen set's skills install before the scope step (the
  org's baseline). Extra skills are recommended in the scope step from the agent-skills
  README at the locked tag, and applied with `ast add` / `ast disable`. `ast list
  --available` stays names only: skill descriptions are too long for it.
- 2026-12-05 — `ast-repo`'s `default` set installs only what /setup also leaves (the review
  skill, the agent-setup card, the checker). Pattern cards stay out of every set: the
  prompts include their text, and `ast prompt standing-defaults` adds that card on demand.
  Projects already on the old default lose the dropped cards and skills on `ast update`.
- 2026-12-05 — Declined patterns survive the move to `ast` as one comment line in `ast.toml`
  (`# Declined ai.memention.net patterns: ...`); the setup's scope step reads it, and its
  apply step adds what the user declines now (ids: pattern prompt names, `skill:<name>`). No schema
  change: tomlkit keeps comments. Applied patterns need no record, the files show them.
  Since 2026-12-06 (feedback from `ai-work-display`) a pattern counts as declined only when
  the agent recommended it and the user did not confirm it, or the user turned it down; one
  that was not recommended and not picked stays unrecorded, so a later setup can offer it.
- 2026-12-05 — The user guide is one self-contained page, `docs/index.html`, served by
  GitHub Pages from `main:/docs` at epatel.github.io/ai-setup-tool (also the repo's
  homepage). `make release` pins its install lines and version labels with the README.
- 2026-12-06 — Projects that `ast` manages get two Makefile targets: `tools` (`ast status`)
  and `tools_update` (`ast update`, then `git diff --stat`), each saying where to get `ast`
  when it is missing. The `makefile-actions` skill adds them when it builds or extends a
  Makefile in a project with `ast.toml` (agent-skills v2026.12.06); `ast-repo`'s setup
  offers them once for a Makefile that exists. Updates through an agent stay
  `ast prompt update`, which also reviews the changed instructions.
- 2026-12-06 — Code health is tracked with aihealth (installed on the PATH, not a project
  dependency). Baseline saved as scan #1 in `.aihealth/` (ignored by its own `.gitignore`).
  Three behaviour-preserving refactors, each proven by recording old and new output:
  `cli.edit_tools` shared by add/rm/enable/disable, `ast status` split per section,
  `engine.apply` split into an `_Applier`; then tool discovery as one table,
  `catalog._PLACES` (a new kind is a row per folder). Project 7.32 → 8.37, no file at
  alert. The second round below took on what this one left (`build_plan`, `cmd_source`,
  `cmd_set`, `cmd_list`). Scans #1–#5 (7.32, 8.28, 8.37, 8.79, 9.53) are saved in
  `.aihealth/health.db`; save one after each change to the code's health.
- 2026-12-06 — The README's code-health badge is computed in CI: `.github/workflows/health.yml`
  installs aihealth from `epatel/ai-health` pinned to the v0.8.1 commit (not on PyPI), runs
  `aihealth scan --format badge` on each push to main, and force-pushes the JSON as the only
  file of the `badges` branch when the score changed; shields.io reads it from
  raw.githubusercontent.com. Only that job has `contents: write`. Bump the pinned commit
  by hand when aihealth releases (Dependabot does not see a git URL in a `pip install`).
  Live since 2026-12-06 at 9.53. A new badge URL can show "resource not found" for ~5
  minutes: raw.githubusercontent.com caches a 404 fetched before the branch existed.
- 2026-12-06 — A second health round, planned in three steps, each proven unchanged by an
  old-vs-new comparison and committed per file. 1. `catalog.py`: `match` split into
  `_parse_query` and `_no_match`, `Tool.from_id`'s check named (8.55 → 9.43; 300,000
  queries identical). 2. `engine.py`: `build_plan` through a `_Resolver` (`org`, `source`,
  `_pin`, `_lock_matches`) and `_choose_tools`; `_Applier` takes `tool` without a separate
  id; `_remove` and `tree_hash` conditions named (6.98 → 10.00, 0 findings; `build_plan`
  identical on 4 projects × 4 refresh modes and 4 error cases, `apply` recording identical).
  Project 8.37 → 8.79 (scan #4). 3. `cli.py`: `source` and `set` as one function per
  action (`source_add`, `set_new`, ...), `list` per section (`list_active`,
  `list_available`, `show_set`), `sync`'s output in `report_sync` / `way_out`, `pick_set`
  for `ast use`, and named checks `prompt_name` and `source_moved` (6.38 → 9.13; a
  recording of 47 commands in project and org mode, errors included, was identical).
  Project 8.79 → 9.53 (scan #5): all 19 files healthy. Left on purpose: `build_parser.command`,
  `set_tree`, the two branches of `cmd_rm` and `source_prompts`, and `report_sync` (10).
  Not planned: splitting `cli.py` into modules.
- 2026-12-05 — agent-skills' own `cards/standing-defaults.md` shows up as a tool, a
  duplicate of `org:card/standing-defaults`. A prompt note in `ast-repo` covers it; no
  source-level exclude in `ast` for now.

## Current state / handoff
All commands of M1 and M2 work and are covered by 49 tests (`make check`: ruff lint, format
check, pytest against temporary local git repos; CI on Python 3.11–3.13 and macOS). Latest
release v0.5.0 (2026-12-26): `ast update` announces new prompts and tools of a moved source
that it does not install. Since v0.1.0: lock paths outside the project are refused,
state files are written atomically, tags deleted upstream are pruned from the repo cache,
and messages name the way out (old → new tag on update, how to clear a blocked change,
plain-word TOML and git errors). `make try` builds a throwaway tool repo, org repo and
project to try `ast` by hand. A guide with examples is live at
epatel.github.io/ai-setup-tool (`docs/index.html`). This repo's skills come from `epatel/agent-skills`
(v2026.12.06, including `dx-boost`) and `epatel/project-setup` at `latest-tag`. The DX
audit and its cycles are in `DX-LOG.md`; the backlog is empty. M5 is in progress: steps 2
to 4 are done, step 1 is live as a trial (installs v0.5.0), and `ast-repo`'s setup steps
now cover skills like /setup does. Its `default` set now leaves only what /setup leaves.
`steely` is the first real project on `ast`, switched by hand from a /setup run. Agents following `setup-ast` moved `tiiny-models` (adopt) and set up `model-modifier`
(fresh); both passed. M5.8 is done. Paused there: switch /setup (the last step of M5.7). M5.6 is live: `setup-ast` moves /setup projects to
`ast` with `ast prompt adopt epatel/ast-repo`. M5.9 (feedback from moving
`presentation-builder`) is done: adopt prompt fixes in `ast-repo`; blocked tools,
the cards heading, `ast diff` and `ast select --show` in v0.4.0 (the minimum that
`setup-ast` requires); checker, code-health card and `/setup-ast` as text/plain in `ai-setup` and
on the server. Open for the user: a structured `declined` key, and pinning an `ast-repo`
tag. A third agent run of `setup-ast` (fresh path, `ai-work-display`, a new project with
no commits, ast 0.4.0, set `python-service`) passed on 2026-12-06. Its feedback is fixed
in site version 2026-12-06.2 and `ast-repo`: the code-health card explains how hooks
treat new files, keeps aihealth out of runtime requirements, and says what needs a
second approval; Known Stack writes no cards without Context Cards; Standing Defaults
fixes gaps in code the session wrote; the setup's Makefile and declined steps are
numbered, and "declined" means recommended-and-not-confirmed or turned down. `ast-repo` offers two
new opt-in patterns, API Contracts (2026-12-24) and Project Lifecycle (2026-12-25, revised
2026-12-26). Project Lifecycle has not been tried on a real project yet.

## Open questions
- Publish to PyPI? The name `ai-setup-tool` is unchecked. Today it installs from GitHub.
- M5: where does the bootstrap page live: a file in `ast-repo` (raw GitHub URL), or
  ai.memention.net/setup itself?
- M5: the cards and the checker exist on the site and in `ast-repo`. Which is the source?
- Hooks need `settings.json` entries to do anything. Copy-only is safe; is merge support wanted?
- Should a set be able to pin a different ref of a source than the org default?
