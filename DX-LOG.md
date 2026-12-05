# DX Log

## Scores

Scores are 1–10, with the same bands as ai-health: **Healthy** ≥ 9, **Warning** 4 to < 9, **Alert** < 4. Each score is the average of Clarity, Effort, Speed, and Trust. **I** = inspected, **T** = tried. Add one column for each cycle.

Code health (ai-health): 6.96 (warning) on 2026-12-05. Lowest: `cli.py` 3.61, `engine.py` 5.70, `catalog.py` 6.15.

| Journey | C1 2026-12-05 | C2 2026-12-05 | Notes (evidence, in a few words) |
|---|---|---|---|
| Get started | 8.8 T | | Fresh clone, `env -i`, only git+uv+make: `make setup` + `make check` + `make link` = 3 commands, ~16 s, uv downloaded Python itself. uv chose 3.14, which CI does not test (3.11–3.13). |
| Understand the code | 8.0 I | | CLAUDE.md, cards index, architecture card, project plan. `cli.py` is 596 LoC (ai-health 3.61). |
| Make a change | 6.5 T | 8.5 T | C1: to try a flow by hand you had to build throwaway git repos yourself. C2: `make try` builds tool repo + org repo + project in 0.4 s and prints the steps; all steps tried. |
| Check it | 8.5 T | | `make check` 13 s, 30 tests; one test with `make test T=…`. CI 4 jobs, ~25 s. |
| Debug it | 7.0 T | 8.3 T | C1: errors are one line and mostly say what to do. A broken `ast.toml` (`version = [`) says "Unexpected character: '\x00' at line 1 col 0"; a bad repo shows the raw git command with its cache path. C2: `update` shows old → new tag; blocked lines and `status` name the way out. Broken TOML names the line and shows it; git failures say what to check, without internals. |
| Ship it | 5.0 I | 8.3 T | C1: no release steps or changelog; version only in `pyproject.toml`. README install takes `main`, so users get unreleased code, not v0.1.0. C2: `make release V=x.y.z` does it all and pins the README; rehearsed against a local origin. |
| Keep it healthy | 6.5 T | 7.5 T | C1: `ruff format` not enforced: 6 files differ, and `make format` rewrites the ast-managed `cards/standing-defaults.md`, which `ast status` then reports as modified. Dependabot covers Actions only. C2: installed copies excluded from ruff, format checked in `make lint` and CI. |
| Work together | n/a | n/a | One developer. CI runs on pull requests. |

Agents: every journey is agent-doable from CLAUDE.md and `setup-todo-list.md`. Since C2 an agent can also try flows by hand with `make try`.

## Backlog

Priority = Frequency × Pain × Reach ÷ Cost. Each value is 1–3. **Cost** includes all new things that developers must learn or do after the fix. A fix that adds work after the change gets Cost 3.

| ID | Pain point (as the developer says it) | Journey | Source | Freq | Pain | Reach | Cost | Priority | Status |
|---|---|---|---|---|---|---|---|---|---|
| DX-1 | To try a change by hand (sync, org sets, blocked files) I must first build throwaway git repos myself, so I test too little | Make a change | asked, tried | 3 | 2 | 2 | 1 | 12 | done |
| DX-2 | `make format` reformats 6 unrelated files, including an ast-managed card that `ast status` then calls modified; lint does not catch format drift | Keep it healthy | tried | 2 | 2 | 2 | 1 | 8 | done |
| DX-3 | There are no release steps, and the README install takes `main`, so users get unreleased code | Ship it | inspected | 1 | 3 | 3 | 2 | 4.5 | done |
| DX-4 | Some errors show internals, not what to fix: a broken `ast.toml` reports '\x00' at line 1, and git failures print the raw command and cache path | Debug it | tried | 1 | 1 | 2 | 1 | 2 | done |
| DX-5 | A release retracted upstream (tag deleted) still wins `latest-tag`, because the repo cache never prunes tags | Ship it | tried | 1 | 3 | 3 | 1 | 9 | done |
| DX-6 | `ast update` prints the old version as a bare hash (`097ac9b -> v1.1`) though `status` just called it `v1.0` | Debug it | tried | 2 | 1 | 3 | 1 | 6 | done |
| DX-7 | After a blocked removal, `status` says "run `ast sync`", but that only blocks again; the way out (undo the edit, or `--force`) is not named | Debug it | tried | 2 | 2 | 3 | 1 | 12 | done |

Source: `asked`, `tried`, or `inspected`. Status: `open`, `picked`, `done`, or `dropped` (with the reason in History).

## History

Newest entry first. Write a few lines for each entry.

### 2026-12-05: plain-word config and git errors (DX-4)
- Problem → change: a broken `ast.toml` said "Unexpected character: '\x00' at line 1 col 0"; git failures printed the internal clone command with its cache path and git's raw output. Config errors now say "TOML syntax error on line 2: unexpected end of line" and show that line. Git errors are one line: "cannot read <url>: <git's reason>", with a hint for a wrong URL or private repo, or for a network problem.
- Before → after: 4 TOML and 3 git failure cases tried before and after (T). Debug it 7.5 → 8.3.
- New for developers to know or do: nothing.

### 2026-12-05: clearer update and blocked messages (DX-6, DX-7)
- Found by running the `make try` steps. `ast update` printed the old version as a bare hash; it now prints `tools: v1.0 (12c87fd) -> v1.1 (4a0dc79)`. After a blocked removal, `status` said "run `ast sync`", which only blocked again; blocked lines now say "undo the edit, or use --force to discard it", and the pending row in `status` says "blocked: local changes (undo the edit, or `ast sync --force`)".
- Before → after: a dead-end hint → following it clears the block (T, in a fresh sandbox). Debug it 7.0 → 7.5.
- New for developers to know or do: nothing. The `blocked    <tool>: <why>` prefix that `ast prompt` relies on is unchanged.

### 2026-12-05: one-command release (DX-3)
- Problem → change: releasing was undocumented and the README installed `main`. `make release V=x.y.z` (`dev/release.py`) checks main is clean and pushed, runs `make check`, bumps `pyproject.toml` and `uv.lock`, pins the README install lines to the tag, then commits, tags, pushes and creates the GitHub release with generated notes. `DRY=1` only shows the plan. The developer chose pinned installs.
- Before → after: ~7 manual steps from memory → 1 command, 15 s (T, rehearsed in a clone with a local origin and a fake `gh`; it also refused once when lint failed). The README stays on `main` until the first `make release`, so it never points at a tag that does not exist.
- New for developers to know or do: `make release` (a menu entry), and after each release, pin `../ai-setup/site/setup-ast` by hand (the script reminds).
- Follow-up after cutting v0.2.0: GitHub's generated notes list pull requests, and work lands on `main` directly, so the notes were only a compare link. `make release` now writes the notes from the commit subjects since the last tag (and shows them in `DRY=1`); edit them on GitHub when they need more words.

### 2026-12-05: no more format drift (DX-2)
- Problem → change: `make format` reformatted 6 unrelated files, including the ast-managed `cards/standing-defaults.md`, and lint did not catch drift. `.claude/` and `cards/` are now excluded from ruff, the code was formatted once, and `ruff format --check` runs in `make lint` and CI.
- Before → after: `make format` changed 6 files, 1 of them an installed copy → 0 files; unformatted code now fails `make lint` (T). Keep it healthy 6.5 → 7.5.
- New for developers to know or do: nothing; `make check` already runs lint.

### 2026-12-05: retracted tags are pruned (DX-5)
- Problem → change: the repo cache kept tags deleted upstream, so `latest-tag` could keep picking a retracted release. `gitrepo.fetch` now uses an explicit `+refs/tags/*:refs/tags/*` refspec, which `--prune` honours.
- Before → after: deleted tag still installed → next `ast update` moves to the newest remaining tag (T, new test also covers a moved tag).
- New for developers to know or do: nothing.

### 2026-12-05: `make try` sandbox (DX-1)
- Problem → change: trying a flow by hand meant building a tool repo, an org repo and a project by hand. `make try` (`dev/sandbox.py`) builds all three with this checkout's `ast` and prints what to try; a smoke test keeps the printed steps working.
- Before → after: ~16 manual steps and knowing the tool layout, ~10 min → 1 command, 0.4 s (T). Make a change 6.5 → 8.5.
- New for developers to know or do: one menu entry, `make try`.
- Found while trying it: the repo cache keeps tags deleted upstream (`git fetch --prune --tags` does not prune tags; an explicit `+refs/tags/*:refs/tags/*` refspec does, confirmed with a repro). Recorded as DX-5.

### 2026-12-05: First audit (C1)
- Developer: "Not sure, tested it too little this far", which became DX-1.
- Fresh clone in an empty environment passed: 3 commands, ~16 s. No journey is in Alert.
- Recommended next: DX-1.
