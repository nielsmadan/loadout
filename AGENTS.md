# AGENTS.md

`loadout` renders one source of truth into config for eight AI coding harnesses: Antigravity, Claude Code,
Codex, Cursor CLI, Devin CLI, Factory Droid, OpenCode and Pi.

## Commands

    just setup        # install dependencies and the lefthook git hooks, then run doctor
    just doctor       # verify the one required tool, uv
    just install      # install or replace the current-source snapshot on PATH
    just install-editable  # link the installed command to this checkout
    just uninstall    # remove the installed CLI, preserving configuration
    just check        # lint + format check + mypy --strict + unit tests — run before every commit
    just test         # unit tests only
    just test-unit    # unit tests explicitly
    just test-integration  # CLI, subprocess, packaging and transactional integration tests
    just test-migration  # Git-backed migration integration tests
    just test-all     # every pytest test
    just coverage     # every pytest test, with a branch coverage report
    just lint         # ruff check
    just format       # ruff format, rewriting files
    just typecheck    # mypy
    just serve-docs   # serve the docs/user site locally
    just build-docs   # build the site, failing on warnings
    just build        # build the package
    just check-dist   # build, then exercise the installed wheel in a throwaway tool directory
    just render-formula [tag]  # render dist/formula/loadout.rb from HEAD or a tag; check-formula is CI only
    just release ...  # cut a release; see docs/releasing.md

The pre-push hook runs `just check`, `just test-integration`, `just test-migration` and
`just build-docs` through `curtains run`, so pushing needs `curtains` on `PATH`, and `just release`
skips the checks the push already passed.

## Constraints that silently corrupt output if violated

These are not style preferences. Each one has already caused, or nearly caused, a real defect.

- **Byte-identical output is the acceptance criterion.** Generated files must match their
  fixtures in `tests/fixtures/expected/` exactly — key order, whitespace, trailing newline. A
  "semantically equivalent" output is a failure. Content is a pure function of the source:
  never stamp a profile, commit, hash or timestamp into a generated file — see
  [0008](docs/decisions/0008-generated-files-carry-no-machine-state.md).
- **`tests/fixtures/expected/` is regenerated, never hand-edited.** Change a renderer, run
  `tests/regenerate_expected.py`, and read the diff — the diff is most of the review, but not
  all of it for a renderer change: whether a file can still be read back into rules is invisible
  in expected output, and is pinned by `tests/test_extract_*.py` instead — see
  [0013](docs/decisions/0013-a-renderer-change-is-checked-against-extraction.md). The script
  refuses to run over unstaged changes there, so a regeneration is always its own commit. Never
  edit an expected file directly to make a test pass. The expected tree is **text-only**, so a
  fixture skill's supporting files must decode as UTF-8; the script refuses by name rather than
  raising a decoder error. See
  [0009](docs/decisions/0009-expected-output-is-reviewed-not-frozen.md).
  **A new artifact type therefore produces one red commit, by construction.** When a change adds
  expected files rather than rewriting them, the feature commit fails the whole-document
  comparison on its own and the regeneration that follows makes it pass — a regeneration cannot
  precede the code it renders from. `5d35f6d` + `1a6d38e` (project-scope instructions) are the
  worked example. A bisect landing on the first of such a pair is looking at this, not at a
  broken feature; the pair is always adjacent. Narrowing 0009 to "its own commit *when it
  rewrites existing output*" was considered and rejected — the case arises about once a
  milestone, and a conditional that fires that rarely is one people misremember.
- **The fixture's reach is load-bearing.** `tests/fixtures/permissions.toml` exists to provoke
  shapes, not to be realistic; `tests/test_fixture_shapes.py` fails if one is dropped. When a
  test fails after a fixture change, ask whether the fixture stopped provoking the behaviour
  before you touch the assertion.
- **Key insertion order is load-bearing.** Python dicts preserve it and the output depends on
  it. Assigning into an existing dict appends; building a new one controls position. See
  `src/loadout/permissions/renderers.py:render_claude` for the case that forced this.
- **`dedupe()` must stay order-preserving and must never become `set()`.** OpenCode and Pi
  resolve last-match-wins, so emission order decides which rule applies.
- **Renderers never read files.** A renderer takes `(rules, base)` and returns a document.
  The base is a parameter, never a read of the renderer's own prior output — see
  [0001](docs/decisions/0001-render-never-reads-its-own-output.md).

## Fidelity over consistency

The renderers are ports. Where two harnesses look almost identical but behave differently,
that difference is deliberate and must be preserved. The known trap: `render_pi` deletes a key
before reassigning it so the key **moves** to the end of the map; `render_opencode` assigns in
place so the key **stays put**. Harmonising them looks like a tidy-up and silently breaks
output. See [0006](docs/decisions/0006-faithful-ports-reproduce-upstream-quirks.md).

**A precedence test must prove the loser was there and lost.** Three have been found that did
not: two ordering tests, and one named `test_a_project_deny_beats_a_kit_allow` that passed
before kit merging existed at all — an unmerged allow and an absent allow look identical to
an assertion about the winner.

So the check is not "would this fail if the ordering broke" — the third case survives that, since
nothing broke, the input never arrived. The check is: **assert something of the loser's that
survives.** A second rule that must still be present, a count, a position. If the only assertion
is about the winner, the test passes against a codebase where the loser is never constructed.

## This machine is not the world

**The filesystem proves presence, never absence.** A file existing here shows the harness reads
it; a file missing here shows only that this machine never made one. Same for content:
`~/.claude/settings.json` lists the hook events *you configured*, never the ones Claude
*supports*.

So a claim that something does not exist needs a source that **enumerates capability**, in this
order — **shipped docs** (Pi ships 2,336 lines in `docs/extensions.md`; it beat every grep),
**the installed binary**, upstream docs, then this machine, which is confirmatory only. The
cheapest check is the one that can only mislead, so reaching for it first is the trigger to
notice in yourself.

**A search seeded with the answer cannot enumerate.** `grep -E 'Foo|Bar|Baz'` returns your input
filtered. Match the *shape* and let the data supply the names. Test: **if you can predict the
result's maximum size before running the query, you are confirming, not enumerating.** When the
shape is unknown, use one known member to *locate* the container, then read the container openly
— seeding to locate is fine, seeding to enumerate is the error.

**A bound is a seed too.** `[^"]{0,60}` returned 30 of 31 hook events because one description ran
64 characters. The query named nothing and was still shaped by a number the data never agreed to.
Prefer `*`; when a bound is unavoidable, **rerun at two bounds and check the count is stable.**

**Seeded queries do prove presence** — that Codex's binary contains `hookSpecificOutput` is
established fine by grepping it. Only **completeness** is beyond them. Keep that distinction or
the rule overcorrects into discarding good evidence.

**One person's config is not demand.** `~/ac` has one cross-harness skill in forty-eight; that
measures the cost of a missing mechanism, not the absence of need.

**Claude is the most misleading default** — best documented, easiest to inspect, and the lens
everything else gets read through.

**A key whose name matches a slice is not that slice's mechanism.** Twice in one day, both from
reading `docs/reference/config.md` beside `GLOBAL_PRESET` as though one word meant the same thing
in each. `mcp` in the reference means *server definitions*; the `mcp` slice renders *tool
approval policy* — so two destinations were reported missing that were already written. OpenCode's
`instructions` key means *include files someone else wrote*; its global rules document is
`~/.config/opencode/AGENTS.md` — so a one-line preset entry was recorded as needing machinery
loadout did not have.

Neither document was wrong alone, which is what made it invisible: this is not inferring absence
from this machine, and none of the rules above would have caught it. **Before pairing a capability
document with the code's vocabulary, confirm the shared word denotes the same thing in both** —
and prefer the upstream page's own headings, which kept OpenCode's two mechanisms apart all along.

The second one cost more than effort. OpenCode v1's documented fallback is `~/.claude/CLAUDE.md`,
which loadout also writes, so a missing slice presented as a harness silently reading a valid
instruction document meant for a different harness. Nothing errored and nothing looked empty.

### What has actually caught these

Six wrong conclusions so far: Pi and Antigravity "have no skills" (none *installed*); OpenCode
and Pi "have no hooks" (no hooks *file* — both have documented event APIs, Pi's larger than
Claude's); "four of five harnesses have no personal-instructions tier" (grepped Claude's
`*.local.md` naming); Claude "has 16 hook events" then "31, not 30" (a seeded alternation, then a
bound); "OpenCode and Pi have no mcp destination" (they render policy inside the permissions
document); "OpenCode instructions need a two-output shape" (one preset entry, and the harness had
been reading Claude's document meanwhile).

The last two are not the same failure as the first four. Those inferred absence from this
machine; these read one word in two vocabularies. A rule aimed only at the filesystem would not
have caught them.

**Every one was caught by a second party rerunning the query — never by the author's own review.**
The rules above were written after each failure, by whoever failed. They explain the errors; they
did not catch them.

Alone, the substitute is a check that does not depend on your judgement: **run the query two ways
that should agree.** The bound sweep is the worked example — two runs, and the disagreement is
the finding.

**That rule assumes the second run happened**, and it can collapse into the first without saying
so — then the two agree because only one of them ran. A mutation whose edit never applied, a test
that **skips** rather than fails (`test_adapters_execute.py` skips without node, so a green suite
where those three skipped reads like one where they passed), a grep that matches nothing, a
`NO_RELEVANT_CONTENT` from a page that never loaded: none is distinguishable from success.

So: **a failure is self-proving** — it cannot happen unless the check ran — while a pass, a skip
and an empty match prove nothing until you confirm the check fired. "It still passed, so the test
is vacuous" is never safe; "it failed, so the test is live" always is. Grep for your own mutation
marker, read the skip count and not just the pass count, and check a pattern matches something you
know is there before trusting that it matches nothing. Neither party had this rule; the reviewing
session hit it re-running the author's mutation claim, and caught it by grepping for the marker
rather than trusting the pass.

**In `docs/reference/`, and wherever `docs/tech/` states a harness fact, a negative claim carries
its source inline** ("verified negative: no `~/.agents/` in the 1.1.11 binary"). A bare "none" is
not reviewable, and this rule fails silently when left to memory.

## Architecture

The implementation path, renderer ownership boundaries, extraction flow, and source-resolution cache are documented in [docs/tech/architecture.md](docs/tech/architecture.md).

## Docs

- `README.md` — pitch, install, quick start, command list, exit codes; links into the site
- `docs/user/` — the published site (loadoutai.dev). Merging publishes nothing; a successful release
  publishes its tag, and corrections go out with a patch release (see `docs/publishing.md`).
  `reference/cli.md` is canonical for commands, flags, init behaviour, `--json` statuses, drift
  kinds and exit codes;
  `reference/configuration.md` is canonical for the schema at both scopes
- `src/loadout/_skills/loadout/` — the bundled skill; agents follow it literally, so it is
  behaviour-sensitive and changes with the behaviour it describes
- `docs/overview.md` — index of the whole docs tree
- `docs/scopes.md` — what loadout is for, the scope model, committed vs personal
- `docs/tech/` — how loadout is built (architecture, sync guard, extraction, kits, renderers);
  `overview.md` indexes it
- `docs/reference/` — external harnesses only: per-harness matcher semantics, pattern shapes,
  verified quirks; `overview.md` holds the cross-harness tables
- `docs/decisions/` — ADRs; append-only, superseded rather than edited
- `docs/releasing.md` — versioned packages and Homebrew distribution
- `docs/publishing.md` — previewing, building and publishing the site

When behaviour changes, update the doc that covers it in the same commit.
