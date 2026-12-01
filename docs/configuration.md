# Configuration Reference

elspais uses TOML configuration files to customize behavior per repository.

## Configuration Discovery

elspais looks for configuration in this order:

1. `--config PATH` flag (explicit path)
2. `.elspais.toml` in current directory
3. `.elspais.toml` in any parent directory, up to and including the git root
4. Built-in defaults

A relative path in an `[associates.<name>]` declaration resolves against
the root of the working tree that declares it -- in a git worktree, the
worktree's own root. A worktree at a different depth from its clone needs
a path valid from where it sits; declare that one in `.elspais.local.toml`.
`elspais -v` names the root each path resolved against.

## Complete Configuration Reference

```toml
# .elspais.toml - Full configuration reference (v5)

# Config schema version. A file declaring any other version is refused,
# naming each setting that has to change and what to write instead — an
# out-of-date configuration is never upgraded in place. Omitting the line
# is accepted; the settings themselves are checked either way.
version = 5

# MCP tool usage statistics file path (optional, or set ELSPAIS_STATS env var)
stats = ""

# CLI daemon auto-start TTL (minutes) — the idle timeout for a daemon
# nobody is using.
#   >0: auto-start daemon, exit after N minutes unused (default: 30)
#    0: never auto-launch daemon from CLI (manual start only)
#   <0: auto-start daemon that never times out
#
# The timeout does not end a daemon that still has a recorded client,
# however long that client has been quiet: an agent that applies a change
# and then reasons for an hour sends nothing meanwhile and still has its
# daemon afterwards. When the timeout expires and a client is there, the
# daemon starts another idle period. So a daemon with a live client
# outlives cli_ttl, and client liveness is what bounds it instead.
#
# Client liveness: a daemon auto-started on behalf of a session records
# that session's PID as `client_pid` in .elspais/daemon.json, and every
# later session that reuses the daemon is added to the `clients` list,
# where each entry names the kind of handle it is (`pid`, or `session`
# for a client present only as a stream it holds open). It exits
# shortly after the last of them is gone, even when cli_ttl < 0 — orphaned
# daemons do not accumulate, and a daemon somebody is still using is not
# shut down under them. A client is identified at the moment it is
# recorded (the daemon is detached, so it cannot be recovered afterwards),
# in this order: the ELSPAIS_CLIENT_PID env var, then the nearest ancestor
# process named `claude` when CLAUDECODE is set, then the
# controlling-terminal session leader if it has a tty (an interactive
# shell qualifies; a batch or CI shell does not). The last two steps read
# /proc and a POSIX session id, so where those are unavailable only the
# env var can resolve. When none resolve, no identity is recorded and
# cli_ttl is the only limit. A daemon that has decided to stop says so in
# .elspais/daemon.json and refuses writes until it goes; a command that
# meets one waits for it to go and starts a fresh daemon rather than
# reusing it or running a second one alongside it. If the daemon holds
# unsaved in-memory
# mutations when its last client is gone, it logs the count to
# .elspais/daemon.log, waits a bounded grace period (30 minutes), then
# SAVES them to disk and stops — nothing is discarded. The same holds for
# every other way a daemon stops, including an expired cli_ttl and an
# external stop signal: it saves what it is holding first. The save is
# recorded in .elspais/automatic-save.json and reported to the next client
# in the ordinary workspace/status metadata; a client-requested save
# retires that automatic save record. Explicitly started servers (`elspais daemon
# restart`, `elspais mcp serve`, the viewer) are never client-tied and
# keep TTL-only behavior.
cli_ttl = 30

#──────────────────────────────────────────────────────────────────────────────
# PROJECT
#──────────────────────────────────────────────────────────────────────────────

[project]
# Project namespace (REQUIRED; non-empty; used as the ID prefix,
# e.g. "REQ" -> REQ-p00001). load_config() rejects configs that omit this
# field or leave it blank.
namespace = "REQ"

# Project name (REQUIRED; non-empty; used in reports). load_config() rejects
# configs that omit this field or leave it blank. `elspais init` generates a
# starter config with `name` auto-derived from the invocation directory.
name = "my-project"

#──────────────────────────────────────────────────────────────────────────────
# LEVELS - Requirement Hierarchy
# Defines requirement levels with rank, letter, display name, and implements rules.
# Lower rank = higher in hierarchy (PRD=1 is parent of DEV=3).
# The `implements` list declares which levels this level may implement.
# A requirement that names a parent through `Implements:` or `Refines:` at a
# level its own level may not implement is reported by `spec.hierarchy_levels`,
# at the severity `[rules.severity]` gives that check (info where nothing is
# written). Where either of the two levels is one this configuration does not
# define, no `implements` rule speaks to the relationship, and it is reported
# by `spec.hierarchy_undefined_levels` instead (warning where nothing is
# written), which takes its own `[rules.severity]` key.
#
# A requirement may carry a level this configuration does not define -- an
# associate declaring its own levels, a misspelling, or a level removed while
# its requirements remained. Such a requirement is still counted and still forms
# its own group in reports, ordered after the levels declared here, and the
# `spec.undefined_levels` check names it so the difference is visible.
#
# expects_validation (bool, default false): set true for levels that should have
# a user-journey validating them (a USER_JOURNEY that `Validates:` the requirement).
# When true, a requirement of that level with no UAT coverage is a reported gap
# (health `uat.coverage` + `gaps unvalidated`) and its viewer UAT badge renders red.
# When false (the default), absent UAT is neither flagged nor badged, and does not
# drag the requirement's combined coverage bucket.
#──────────────────────────────────────────────────────────────────────────────

[levels.prd]
rank = 1
letter = "p"
display_name = "Product"
implements = ["prd"]            # PRD can implement other PRD (sub-requirements)
# expects_validation = true     # user-facing PRD reqs should have a validating journey

[levels.ops]
rank = 2
letter = "o"
display_name = "Operations"
implements = ["ops", "prd"]     # OPS can implement OPS or PRD

[levels.dev]
rank = 3
letter = "d"
display_name = "Development"
implements = ["dev", "ops", "prd"]  # DEV can implement DEV, OPS, or PRD
# expects_validation = false    # internal DEV reqs are not expected to have journeys

#──────────────────────────────────────────────────────────────────────────────
# ID PATTERNS - Requirement ID Format
#──────────────────────────────────────────────────────────────────────────────

[id-patterns]
# Canonical ID template using tokens: {namespace}, {level.letter}, {component}
# Examples:
#   "{namespace}-{level.letter}{component}"  -> REQ-p00001
#   "{level.letter}-{component}"             -> p-00001
canonical = "{namespace}-{level.letter}{component}"

# Named alias patterns for short-form parsing
[id-patterns.aliases]
short = "{level.letter}{component}"

# ID number/name format
[id-patterns.component]
# Style: "numeric" | "alphanumeric" | "named"
style = "numeric"

# For numeric: number of digits (0 = variable length)
digits = 5

# For numeric: pad with leading zeros
leading_zeros = true

# For style = "regex": the pattern is required
# pattern = "[A-Z]{2}[0-9]{3}"

# Assertion label configuration
[id-patterns.assertions]
label_style = "uppercase"  # "uppercase" [A-Z], "numeric" [00-99], "alphanumeric" [0-Z], "numeric_1based" [1-99]
max_count = 26             # Maximum assertions per requirement
# zero_pad = false         # Pad numeric labels with zeros
# separator = "-"          # Single character between component and label
# multi_separator = "+"    # Single character joining multi-assertion syntax (A+B+C)

# Both separators are validated when the config loads. Each must be exactly
# one character. `separator` must be a character that can appear in neither a
# component nor an assertion label, and `multi_separator` must be a character
# that cannot appear in a label. A kebab-case component therefore rules out
# separator = "-", and numeric labels rule out a digit as multi_separator.
# Neither may be "," — that character already divides one reference from the
# next in a list, and a list is split before its items are read, so a comma
# inside an identifier never survives to reach the identifier reader.
# Use "/" where the default collides. ":" is refused outright, in every
# setting an identifier could carry one through: it separates the parts of a
# node identifier and "::" joins a declaring requirement to a template's, so
# an identifier able to contain one is ambiguous with the graph's own syntax.
```

These two characters are the only accepted way to cite an assertion, and they
apply identically wherever a reference may appear -- a requirement's metadata
line, a code or test comment, a journey.

`/` is the form authors most often reach for when it is not the configured
separator, so it is detected in every context: with the settings above,
`Implements: REQ-p00001/A` is reported as a malformed reference rather than
quietly read as a whole-requirement reference (which would credit every
assertion of `REQ-p00001`, not just `A`). Configure `separator = "/"` if that
is the form your authors should write. On a requirement's metadata line, any
malformed reference is reported, not just this one.

```toml

#──────────────────────────────────────────────────────────────────────────────
# SCANNING - Unified file scanning configuration
# Each kind (spec, code, test, result, journey, docs) has its own sub-section
# with directories, file_patterns, skip_files, and skip_dirs.
# The global `skip` list applies to all kinds.
#
# Selection means the same thing for every kind, and is decided only here:
#   1. `directories` says where to look.
#   2. The ignore configuration (`[scanning].skip` plus that kind's own
#      `skip_files`/`skip_dirs`) excludes. An excluded file is never read
#      and is never reported on.
#   3. `file_patterns` selects, from what is left, the files to scan. A
#      pattern is matched against the file's name and against its path
#      relative to the scanned directory; it never reaches outside
#      `directories`. Patterns are fnmatch globs: `*` matches across `/`
#      and `**` is not special, so `*.sql` reaches any depth while
#      `database/**/*.sql` does NOT match `database/schema.sql`.
# An empty `file_patterns` means that kind's built-in defaults, not "no
# files". A file that survives step 2, matches nothing in step 3, and carries
# a *Traceability* keyword anyway is reported rather than passed over.
#──────────────────────────────────────────────────────────────────────────────

[scanning]
# Global skip patterns (applied to all scanning kinds). A pattern holding a
# `/` is a path from the repository root, for a file and a directory alike,
# so `**/` means "at any depth". A single name matches a file at any depth
# but a directory only at the root. See `elspais docs ignore`.
skip = [
    "**/node_modules",
    "**/.git",
    "**/build",
    "**/dist",
    "**/__pycache__",
    "**/.venv",
    "**/venv",
    # Test tools write these caches during a test run. The inputs of a test
    # target are every file that this list does not skip. If a file changes
    # during every run, then no run produces fresh results.
    "**/.pytest_cache",
    ".coverage",
    ".coverage.*",
]

# Spec file scanning
[scanning.spec]
directories = ["spec"]
file_patterns = ["*.md"]
skip_files = ["README.md", "requirements-format.md", "INDEX.md"]
skip_dirs = []
index_file = "INDEX.md"

# Code scanning (for REQ references in source code)
[scanning.code]
directories = ["src", "apps", "packages"]
# The defaults are a common subset, not every language the tool can read a
# keyword in: a comment pattern exists for many extensions these patterns do
# not name (`.cs`, `.php`, `.toml`, `.clj`, `.tex`, `.hs` and more), and
# `.css` is scanned though its only comment form is a block, which carries no
# keyword. Name the extensions your project actually uses. Container image
# files are covered (`Dockerfile`, `*.Dockerfile`, `Containerfile`).
# `elspais init` writes the list out in full; an empty list means those same
# defaults. The full set of comment patterns is `elspais docs linking`.
file_patterns = []
source_roots = []          # Optional: root directories for import resolution

# Test file scanning
[scanning.test]
enabled = false            # Enable test mapping and coverage features
directories = ["tests"]
file_patterns = ["test_*.py", "*_test.py"]
skip_dirs = []
reference_keyword = "Verifies"
# External command for test structure discovery (optional).
# Receives test file paths on stdin (one per line, repo-relative) and outputs
# JSON on stdout:
#   [{"file": "path", "function": "name", "class": "Name|null", "line": N,
#     "end_line": M}]
# `line` is the line the test is declared on, counted from one. `end_line`
# is optional. If an attribution record has no `end_line`, then the test
# ends at its last line before the next test that is neither blank nor a
# comment. Consequently, the comments written directly above a test belong
# to that test. An attribution record names one test. Consequently, the name
# may be the test's own and need not be spelled any particular way.
# `file` may be repo-relative (as handed in) or absolute; either is matched
# against the scanned file. Files the command reports on are attributed from
# its attribution records; every other scanned test file keeps built-in
# attribution, so a command may cover one file type and leave the rest alone.
# prescan_command = "dart run tool/list_tests.dart"
# output_root holds one folder per test target, <output_root>/<name>, from the
# repository root. The test targets write into these folders. A target's
# `results` and `coverage` are paths relative to its own folder.
# elspais refuses an absolute path or a path that climbs out with `..`. The
# refusal names that folder. A run of a target first empties its folder. The
# run then records a fingerprint of the target's inputs there.
# `tests.results_stale` reads that fingerprint (see
# `elspais docs test-targets`, Target Folders and Fresh Results).
# Every run that executes targets (`elspais test`, `elspais checks
# --run-tests`) also records the targets it executed in
# <output_root>/.elspais-last-run.json, beside the target folders and never
# inside one: a target's folder is emptied when it runs, and a target name
# cannot start with `.`. The record is a JSON object, {"version": 1,
# "executed": [sorted target names], "finished_at": "<ISO 8601 UTC>"}, and
# each run replaces it. A target refused before it started, or kept from
# starting by --fail-fast, is not listed; a run that executed nothing records
# an empty list. `--targets last-run` reads it (see the groups below).
output_root = ".results"
# concurrency is the most test targets one run executes at the same time, a
# whole number of 1 or more. 1 (the default) runs the targets one at a time, in
# declaration order, with their output passed straight through to elspais's
# stderr, so it never mixes with the report on elspais's stdout. Above 1, a
# waiting target starts in declaration order as soon as a place is free and no
# running target names a shared resource it names; a target held back by a
# resource does not hold back the targets after it. Every line a target writes
# is then shown with `[<target name>] ` in front of it, and no target reads
# stdin. A target's own runner owns the parallelism inside that target.
# Concurrency is off by default because targets that share something no
# `resources` declaration names, such as a database, would corrupt each other's
# runs. A target writing outside its own folder while another runs (a cache, a
# coverage file in the repository root) changes that target's inputs; put such
# paths in the global [scanning] skip list or narrow the target's `inputs`.
# `--concurrency N` on `elspais test` and `elspais checks --run-tests` replaces
# this setting for that run alone, for example on a larger CI machine, or 1 to
# read a run's output one target at a time. A value below 1 is refused, here
# and on the command line.
concurrency = 1

# evidence names the directory of the project's Evidence Snapshot, from the
# repository root. A target that has not run in this tree, and that the run
# does not execute, reads its results from that snapshot, tagged carried. A
# target that ran and left no results is missing them. Empty (the default)
# names no snapshot.
# evidence = "test-evidence"

# source_commit_file names a file, from the repository root, that holds the
# commit the tree was made from. Where the tree holds it, it names the commit
# a run records and the commit a report describes, in place of git's HEAD; a
# result is carried when its run executed at a commit other than the one the
# report describes, or at an unknown one. Declare it where a pipeline gives the
# tree a history of its own making, or extracts it with no history, and writes
# the source commit into this file. The file must hold one full commit name;
# anything else leaves the commit unknown. Empty (the default) declares none,
# and git's HEAD names the commit.
# source_commit_file = ".source-commit"

# baseline says how `elspais baseline fetch` obtains a packed Baseline Run: a
# recorded run of each target, packed by `elspais baseline pack` in a tree
# identical to a commit. fetch_command runs from the repository root and
# leaves exactly one such archive in the empty directory {dest} names; elspais
# substitutes it shell-quoted. The command decides which run to fetch -- a
# pull request's base branch, else the main branch -- and how to reach it.
# A fetch_command that does not name {dest} is refused. Empty (the default)
# configures none. See `elspais docs baseline`.
# [scanning.test.baseline]
# fetch_command = "tools/fetch-baseline.sh {dest}"

# Configured test targets - result ingestion and coverage attribution.
# See `elspais docs test-targets` for full documentation.
#
# Note: per-PR selectivity (running/marking only a subset of these targets
# as fresh, e.g. for a PR that only touched one package) is driven entirely
# by the `--targets NAME ...` CLI flag on `checks`/`summary`/`trace` -- there
# is no config field for it. All targets declared here are eligible; which
# ones are "fresh" for a given invocation is a per-command-line decision, not
# a persistent config setting. See `elspais docs test-targets` (Per-PR
# selectivity section). Which targets' results a run requires is the same
# kind of decision: `elspais checks --expect NAME ...` names them, and a target
# a run neither executes nor expects reads as not run rather than as missing
# results (`elspais docs test-targets`, Expected results). `elspais test
# --targets NAME ...` executes targets and records their results without
# evaluating checks, so parallel jobs can each run part of the suite and one
# `checks --expect` gate judges them all. `--stale-only` on `checks
# --run-tests` and on `test` executes only the selected targets whose results
# are not fresh and carries the results of the rest; a later `summary` or
# `trace --targets last-run` marks fresh what that run executed. `--concurrency
# N` on the same two commands sets how many targets run at once. NAMESPACE:NAME
# names a target or group another federation member declares, resolved by
# that member's own configuration.

# Test groups - which targets a run is about. Declared as a keyword and a
# description; a target then claims the groups it belongs to via `groups`.
# `default` (what a run selects nothing executes), `all` (every target),
# `none` (no target) and `last-run` (the targets the last executing run
# recorded) are reserved. A project cannot declare them.
# `--targets none` renders every result as carried.
# `--targets last-run` on `summary`/`trace` marks fresh what the last run of
# `test` or `checks --run-tests` executed; a record listing no target means
# `none`. It is refused with no readable record, with a record naming a target
# the configuration no longer holds, on a run that executes targets, and on
# `--expect`.
# No target may be named `none` or `last-run`, or claim either.
# The tool refuses a `--targets` selection standing for no target.
# The exception is `none` on `summary`/`trace`.
# `checks --run-tests` and `test` refuse `none` too. They have nothing to run.
# If every target claims another group, then `default` holds no target.
# The tool then refuses a run naming nothing. The run must name what it runs.
# A target claiming no group belongs to
# `default`, so declaring nothing here leaves every run as it was.
# A group is an alias for its targets: name it with `--targets NAME ...`.
# A group may not share a name with a test target.
# No target name or group keyword may contain `:`, which separates a
# federation member's namespace from a name that member declares.
# [scanning.test.groups]
# uat = "End-to-end journeys needing a live stack"

# Shared resources - what targets that must never overlap have in common.
# Declared as a name and a description of what the resource is: a database, a
# network port, a device, a local service stack. A target then names the
# resources it uses via `resources`. Two targets naming a common resource
# never run at the same time; this matters only where concurrency is above 1.
# The description is required. Names are matched without regard to case, so
# two names differing only in case are refused, and a target naming a
# resource not declared here is refused when the configuration is read.
# [scanning.test.resources]
# db = "The local Postgres instance the backend suites share"

[[scanning.test.targets]]
name     = "app"
cwd      = "app"                    # relative to repo root; empty = repo root
# Omit `command` in CI (tests already ran). The command reads its folder
# from ELSPAIS_TARGET_OUTPUT and writes its results there.
command  = "flutter test --file-reporter=json:$ELSPAIS_TARGET_OUTPUT/machine.jsonl --coverage --coverage-path=$ELSPAIS_TARGET_OUTPUT/lcov.info"
reporter = "flutter-machine"
results  = "machine.jsonl"          # glob relative to the target's folder;
                                    # a run refuses a results reporter
                                    # whose target declares none
match    = "source"                 # "source" (default) | "aggregate"
coverage_format = "lcov"  # lcov | coverage-json | coverage-sqlite; a *.info or .coverage name decides it
coverage = "lcov.info"  # optional; relative to the target's
                        # folder .results/app, for every cwd. A relative
                        # source path inside the report is read from the
                        # origin that applies: cwd, unless the target sets
                        # coverage_origin (see below).
# inputs names the files whose change makes this target's results stale.
# The default is every file in the repository. inputs has the same form as a
# scanning kind's file selection. skip_dirs and skip_files win over
# directories and file_patterns.
# inputs = { directories = ["app"], skip_dirs = ["app/build"] }
# environment_probes declares the parts of the environment this target's
# outcomes depend on beyond the files of the repository. Each probe is a
# table with a name and a command; the command runs in cwd, and its exit
# status and standard output identify that part. A change to what a probe
# prints, or to the target's configuration (every setting here except name,
# groups, resources, inputs, credit_coverage and min_coverage_fraction),
# makes the results stale and is named. Two probes of one target cannot share
# a name, regardless of case. A report runs each probe once per process; a
# serving daemon probes again for each request whose answer depends on the
# freshness of results. A probe declaring affects_retention = false still
# makes the results stale, but a stale-only run of a target declaring units
# does not execute a test file for its change alone. affects_retention and
# the units settings dependencies and observes decide what a stale-only run
# retains, so none of them is part of the target's configuration; tests,
# receives and full_selection change what a run executes, so they are.
# Default: none.
# environment_probes = [
#   { name = "flutter", command = "flutter --version" },
#   { name = "dart-format", command = "dart format --version", affects_retention = false },
# ]
# units divides the target into its test files, so a stale-only run executes
# only those whose dependencies changed and retains the earlier results of
# the rest. dependencies names the source of each test file's dependencies:
# "declared" (each test file depends on itself alone), "imports:dart" (the
# files a Dart test file's imports, exports and parts reach; it observes the
# Dart files under lib, hook and integration_test, and the test files, needs
# an environment probe covering the SDK, and needs elspais[dart]), or
# "command" (a program of the project's prints them;
# it needs `command` and `observes`).
# observes selects the files the source sees, read from the repository root;
# a change to any other input executes every test file. tests selects,
# from the repository root, the scanned test files below cwd that the
# command executes; unset, every scanned test file below cwd is a unit,
# so set it where the scan also holds test files another target runs.
# receives is "placeholder" (the command holds {selection}, replaced by
# the selected test files) or "file" (the command reads
# $ELSPAIS_SELECTION).
# full_selection is what {selection} becomes on a run of every test file.
# A test file the source leaves out of its answer executes on every run, and
# the run states the reason the source gave.
# units need a command, a results pattern and at least one scanned test file
# under cwd, and cannot stand with file_results = true.
# See: elspais docs test-targets, "Running part of a target".
# [scanning.test.targets.units]
# dependencies   = { source = "declared" }
# observes       = { file_patterns = ["*_test.dart"] }
# tests          = { directories = ["test"], file_patterns = ["*_test.dart"] }
# receives       = "placeholder"
# full_selection = ""

# Another reporter example (junit XML):
# [[scanning.test.targets]]
# name     = "pytest"
# reporter = "junit"
# results  = "*.xml"  # glob relative to the target's folder
# match    = "source"
# groups   = ["uat"]                # default: the `default` group
# resources = ["db"]                # declared shared resources it uses;
#                                   # default: none
# classname = "source-file"         # how the results name their test:
#                                   # "python-module" (pytest) | "source-file"
#                                   # (a spec basename, e.g. Playwright).
#                                   # Default: whatever the reporter declares.
# environment = "results-path"      # where the environment a result was
#                                   # recorded in is read from:
#                                   # "results-path" (the part of the path the
#                                   # wildcard in the glob above matched) |
#                                   # "suite-hostname" (the <testsuite>
#                                   # hostname attribute).
#                                   # Default: none, so results carry no
#                                   # environment.
# results_origin = "working-directory"  # where a relative source path
#                                   # in the results is read from:
#                                   # "repository-root" | "working-directory"
#                                   # (this target's cwd). Default: whatever
#                                   # the reporter declares -- the repository
#                                   # root for every built-in results reporter.
#                                   # The test names in per-test coverage
#                                   # contexts are read from this origin too.
# coverage_origin = "repository-root"  # the same, for a relative source
#                                   # path in the coverage data. Default:
#                                   # whatever the reporter declares -- the
#                                   # working directory for every built-in
#                                   # coverage reporter.

# A test file that reports only through its command's exit status:
# [[scanning.test.targets]]
# name         = "scripts"
# cwd          = "tests/scripts"
# command      = "python check_layout.py"
# file_results = true   # the exit status is the result of each test file
#                       # under cwd; a citation in such a file that binds
#                       # to no test binds to the file. Needs no reporter.
#                       # `elspais fingerprint finish NAME --exit-status N`
#                       # records the status for a run elspais did not
#                       # execute. Default: false.

# User journey file scanning
[scanning.journey]
directories = ["spec"]
file_patterns = ["*.md"]

# Documentation file scanning
[scanning.docs]
directories = ["docs"]
file_patterns = ["*.md"]

#──────────────────────────────────────────────────────────────────────────────
# TERMS - Defined Terms Feature
# Controls glossary generation, term index, and term-related health checks.
#──────────────────────────────────────────────────────────────────────────────

[terms]
# Where generated glossary/index files go (relative to repo root)
output_dir = "spec/_generated"

# Which markdown emphasis delimiters count as "marked" term references
# Default: ["*", "**"] (italic and bold)
markup_styles = ["*", "**"]

# Glob patterns to skip during term reference scanning
exclude_files = []

# Severity levels for defined-terms health checks
# Each value is "error" | "warning" | "off"
[terms.severity]
duplicate = "error"           # same term defined in two locations
undefined = "warning"         # bold/italic token with no definition
unmarked = "warning"          # known term used without markup
unused = "warning"            # defined term never referenced
bad_definition = "error"      # malformed definition block
collection_empty = "warning"  # collection term with no references
canonical_form = "warning"    # term used in non-canonical form (case/spelling variant)
changed = "warning"           # definition content changed, pending review

#──────────────────────────────────────────────────────────────────────────────
# OUTPUT - Output formats and directory
#──────────────────────────────────────────────────────────────────────────────

[output]
# Output formats to generate (e.g. ["markdown", "html"])
formats = []

# Output directory
dir = ""

#──────────────────────────────────────────────────────────────────────────────
# SCOPES - Named Report Selections
# A report is read by an audience, and an audience is rarely served by every
# requirement the estate holds. A scope declared here can be handed to any
# reporting command with `--scope <name>`, so the selection that produced a
# committed report is versioned beside the requirements it selects over and can
# be re-run by a reader who did not compose it.
#
# The same selection can be stated on the command line instead
# (`--level`, `--not-level`, `--status`, `--not-status`, `--match-status-roles`);
# a name selects exactly what the same scope stated in full selects. Flags given
# alongside `--scope` narrow the named scope rather than replacing it.
#
# Values named for one property are alternatives; different properties are all
# required at once. `not_*` refuses a value outright, so a value both required
# and refused is refused.
#
# match_status_roles reads each status named as every status sharing its role,
# so "everything an active-role status carries" needs no list that goes stale
# the day the project adds a status.
#
# A level or status a member's configuration does not define is still nameable
# where that member's requirements carry it; a name nothing admits selects
# nothing there and is reported rather than passing silently.
#
# One name also carries the values a report states, so an audience is referred
# to once rather than half in the configuration and half in whatever invoked the
# report. The two remain independent: a declaration naming no values constrains
# none, and naming values selects no requirements.
#
# `values` names value KEYS, never the words a project displays a value under
# -- display words are configurable (`[rules.coverage] status_words`), and a
# selection written in them would break the day someone renamed one. A coverage
# dimension's key states its total; a measure behind it is keyed beneath the
# dimension it measures (`implemented.immediate_direct`). A table states a
# figure as one cell and a structured format states it as an object of its
# numbers, nested to mirror the key. The keys are:
#   id, title, level, status, implements, hash, file, journeys
#   implemented, tested, verified, uat_coverage, uat_verified
#     and, for each of those five, `.immediate_direct`, `.immediate_indirect`,
#     `.rolled_direct`, `.rolled_indirect`
#   `.count`, `.total` and `.ratio` beneath any of those figures -- the
#     assertions credited, the assertions the credit was counted over, and
#     their proportion, each as a number rather than a composite cell
#   tested.passed, tested.failed, tested.awaiting  (counts only, no `.ratio`)
#   verified.carried   (whether the Passing verdict was carried from a
#     baseline; offered by `trace`, which reports per requirement, and not by
#     `summary`, which reports per level)
#   code_tested, lcov_tested   (measured in lines, so they carry no measures)
# A name a reader TYPES with --values and this report does not offer is
# refused: honouring the rest would hand back a narrower report than they
# asked for while looking exactly like the one they wanted. A name this
# declaration carries and this report does not offer is different -- it is
# read against every report the audience takes, so a report that does not
# offer it passes that value over and states what it would have anyway,
# rather than refusing the name.
# A values-carrying declaration is refused outright only by a report that
# states no values at all -- `checks` and its narrowings, `changed`. `gaps`
# and its single-dimension listings (`uncovered`, `untested`, `unvalidated`,
# `failing`) DO have values to select among -- which shortfalls appear -- so
# a declared `values` list constrains those the same way it constrains
# `summary` and `trace`; `analysis` ranks requirements rather than stating a
# dimension, so it offers none either.
#──────────────────────────────────────────────────────────────────────────────

[scopes.sponsor]
level = ["prd"]
not_status = ["Deprecated"]
match_status_roles = false
values = ["id", "title", "status", "implemented", "tested", "verified"]

#──────────────────────────────────────────────────────────────────────────────
# ASSOCIATES - Cross-Repository Federation
# Each associate is a named entry with `path` and `namespace`.
# Relative paths resolve from the declaring working tree's root.
#
# Declaring an associate also enables cross-repo template instantiation:
# a downstream `Satisfies: <UPSTREAM>` clones the upstream **Template**
# REQ subtree into this repo with composite IDs (declaring_id::original_id)
# and wires a cross-graph INSTANCE edge to the original. CODE/TEST in the
# upstream repo may target template assertions directly (Implements:,
# Verifies:); that evidence is "cross-cutting" -- it applies to every
# satisfier of the template via the INSTANCE edges, so coverage flows
# automatically without per-instance re-implementation. See
# `elspais docs satisfies` for the full pattern and validation matrix.
#
# Associates also enable top-down `Integrates: <ASSOCIATE-REQ>` references:
# a consumer requirement declares that its implementation is provided by a
# requirement in a linked library. It is external-only (the target must
# resolve to an associate; a same-repo target is a refused relationship), the
# library is never modified, and the consumer inherits the library
# requirement's implemented/verified coverage via an INTEGRATES edge wired
# during federation. See `elspais docs graph-model`.
#──────────────────────────────────────────────────────────────────────────────

# A declaration states the namespace it expects and the path where that
# repository sits. The namespace is required. The path may be left out of
# this file and supplied by `.elspais.local.toml` (run `elspais associate
# <path>`): the committed declaration then records that the repository is
# expected, and a checkout that has not supplied the path is refused
# naming the associate and the file to supply it in. The namespace must match the one the
# repository at that path declares for itself, and no two repositories in
# one federation may declare the same namespace — a namespace is what
# says whose identifiers these are. `elspais associate` checks all three
# when it records a declaration, so a declaration that would not build is
# refused where it is written rather than by a later command.

[associates.callisto]
path = "../callisto"
namespace = "CAL"
# git = "git@github.com:acme/callisto.git"   # Optional: where to obtain the
                                    #   repository when it is not on this
                                    #   machine; never how it is located
# color = "#7c3aed"                  # Optional: badge color for this namespace

[associates.phoenix]
path = "../phoenix"
namespace = "PHX"

# [associates.titan]                 # Expected, with the path left to each
# namespace = "TTN"                  #   machine's .elspais.local.toml

#──────────────────────────────────────────────────────────────────────────────
# FEDERATION - Write / generation surface control
# These flags opt in to writing or indexing associate repos during build.
# Read operations (checks, summary, cross-repo resolution) always federate
# regardless of these flags; they only affect write and generation surfaces.
#
#   write_associates  (default: false) — allow `elspais fix` to modify spec
#                     files inside associate repos, and the INDEX.md each
#                     such repo keeps.
#   index_associates  (default: false) — include associate requirements in
#                     generated artifacts (e.g. traceability matrices, glossary).
#──────────────────────────────────────────────────────────────────────────────

[federation]
write_associates = false
index_associates = false

#──────────────────────────────────────────────────────────────────────────────
# STATUSES - Optional Per-Status Metadata
# Attach metadata to status names referenced by [rules.format.status_roles].
#   color:                  badge color; unspecified statuses fall back to a
#                           deterministic hash-derived color.
#   expects_implementation: whether this status expects code implementation.
#                           Unset = derive from role (active-role -> true, else
#                           false). true  -> absent implementation is a red gap,
#                           counted in the project %-implemented denominator;
#                           false -> neutral grey, excluded from the aggregate.
#──────────────────────────────────────────────────────────────────────────────

[statuses.Active]
color = "#198754"

[statuses.Legacy]
color = "#6c757d"

# expects_implementation is the surgical alternative to reassigning a status
# into the `active` role. The blunt approach also changes color, sort order,
# analysis inclusion, and default visibility:
#
#   [rules.format.status_roles]
#   active = ["Active", "Draft"]        # Draft becomes active for EVERYTHING
#
# The surgical approach keeps Draft in its provisional role and flips only the
# implementation expectation:
#
#   [rules.format.status_roles]
#   active = ["Active"]
#   [statuses.Draft]
#   expects_implementation = true       # only impl-expectation flips

#──────────────────────────────────────────────────────────────────────────────
# VALIDATION RULES
#──────────────────────────────────────────────────────────────────────────────

[validation]
# How requirement content is hashed. "normalized-text" is the only value:
# the hash covers each requirement's Assertions alone. A configuration
# selecting the retired "full-text" mode is refused when it is read.
hash_mode = "normalized-text"

# hash_algorithm = "sha256"         # Hash algorithm
# hash_length = 8                   # Hash truncation length (characters)

#──────────────────────────────────────────────────────────────────────────────
# HIERARCHY RULES
#──────────────────────────────────────────────────────────────────────────────

[rules.hierarchy]
# Forbid circular dependency chains (A -> B -> A)
allow_circular = false

# Allow nodes without a FILE ancestor (structural orphans)
allow_structural_orphans = false

# Allow cross-repository implementations (associated -> core)
cross_repo_implements = true
# allow_orphans = false            # Allow orphaned nodes

#──────────────────────────────────────────────────────────────────────────────
# FORMAT RULES
#──────────────────────────────────────────────────────────────────────────────

[rules.format]
# Require hash footer on all requirements
require_hash = true

# Require Rationale section
require_rationale = false

# Require Status field
require_status = true

# Require ## Assertions section in requirements
require_assertions = true

# Severity for the always-on spec.no_assertions health check
# (flags requirements with zero assertions as not testable)
# Values: "info" | "warning" (default) | "error"
no_assertions_severity = "warning"

# Severity for code/test files with no traceability markers
# (Implements:, Verifies:, Validates:). null = use check default ("warning")
# no_traceability_severity = "warning"

# The set of accepted status values is the union of the status_roles lists
# below; there is no separate allowed_statuses key.

# Status role classification -- determines behavior in metrics and viewer
# Each role controls how requirements with that status are treated:
#   active:       Counted in coverage and analysis, shown in viewer
#   provisional:  Excluded from coverage, included in analysis, shown in viewer
#   aspirational: Excluded from coverage and analysis, shown in viewer
#   retired:      Excluded from everything, hidden by default in viewer
[rules.format.status_roles]
active = ["Active"]
provisional = ["Draft", "Proposed"]
aspirational = ["Roadmap", "Future", "Idea"]
retired = ["Deprecated", "Superseded", "Rejected"]

# Severity of the reference checks. Each value is "off", "info", "warning"
# or "error"; "off" stops reporting the class here (the check shows as
# skipped and lists nothing), and "info" reports the findings without
# failing the run. Each class is how far reading a reference got before it
# failed -- never a later class than the one it reached.
#   retired/provisional/aspirational -- a reference resolves, but to a
#     requirement whose status makes the link stale or premature.
#   malformed -- the text never read as a reference at all.
#   unknown_namespace -- a reference resolves to nothing and names an
#     identifier no configured repository claims. A sibling repository
#     that has not yet authored the requirement is advisory to one project
#     and a build failure to another, so the level is yours to pick; set
#     it to "off" to silence expected cross-repository references entirely.
#   unknown_requirement -- a configured repository's grammar claims the
#     identifier, but it names no requirement that repository holds.
#   unknown_assertion -- the requirement exists, but not that label.
#   forbidden -- the reference reads and resolves, but the relationship it
#     declares is refused: the keyword is not valid for the file kind it
#     was written in (e.g. `Refines:` in a code file), or the list names
#     the same target more than once.
#   keyword_form -- a keyword written in a non-canonical case, spacing, or
#     markdown-emphasis form. Never costs the edge its keyword introduces;
#     a style finding, not an unresolved reference.
#   identifier_form -- a reference spelled in a form the configuration
#     admits that is not the canonical one (case, padding, an alias).
#     Never costs the relationship it names; a style finding, like
#     keyword_form, but about the referent rather than the keyword.
#   undeclared -- a comment opening with an identifier that no keyword
#     introduces: a relationship its author appears to intend and has not
#     spelled. Nothing about it is malformed and it produces no
#     relationship; set it to "info" where prose citations are house style
#     and you still want them listed, or "off" to stop reporting them.
[rules.references]
retired = "warning"
provisional = "info"
aspirational = "info"
malformed = "warning"
unknown_namespace = "info"
unknown_requirement = "error"
unknown_assertion = "error"
forbidden = "error"
keyword_form = "warning"
identifier_form = "warning"
undeclared = "warning"

# Severity for every check that carries no named setting of its own, keyed
# by the name the check reports under. Check names contain a dot, so each
# key must be quoted. Values are the same four words: "off", "info",
# "warning", "error". Empty by default -- each check keeps its own default.
#
# Three things are refused when the configuration is read: a value outside
# the four severities, a key naming no check, and a key naming a check that
# has a named setting of its own (`spec.no_assertions`, `code.no_traceability`,
# the `references.*` and `terms.*` checks, `tests.uncredited_evidence`,
# `tests.external`) -- a check reads one setting, so putting it here would
# be read by nothing.
#
# `elspais docs checks` lists every name this table accepts, with the
# default severity and the route each check takes.
[rules.severity]
# "spec.parseable" = "off"
# "tests.results" = "info"
# "docs.config_drift" = "error"

#──────────────────────────────────────────────────────────────────────────────
# CHANGELOG
#──────────────────────────────────────────────────────────────────────────────

[changelog]
# Check current hashes against recorded changelog entries. While on, a save
# that changes an Active requirement needs a reason, which the save records as
# that requirement's changelog entry (the viewer asks for it).
hash_current = true

# Require changelog section to be present in spec files
present = false

# Author identity source: "gh" (GitHub CLI), "git" (git config)
id_source = "gh"

# Date format: "iso" (YYYY-MM-DD), "us" (MM/DD/YYYY), "eu" (DD/MM/YYYY)
date_format = "iso"

# Author ID format: "email" or "handle"
author_id_format = "email"

# Restrict allowed author IDs: "all" or a list of allowed values
allowed_author_ids = "all"

# Required fields in each changelog entry
[changelog.require]
reason = true
author_name = true
author_id = true
change_order = false

#──────────────────────────────────────────────────────────────────────────────
# KEYWORD SEARCH
#──────────────────────────────────────────────────────────────────────────────

[keywords]
# Minimum keyword length for extraction
min_length = 3
```

## Tool Environment Variables

The environment does not supply configuration. Every setting comes from
`.elspais.toml`, with `.elspais.local.toml` merged over it for values that
differ per machine (associate paths, most often) — and `elspais associate`
registers those without editing either file by hand. Each run reports the
path the configuration holds afterwards, and a registration naming an entry
that is already recorded at another path is refused until `-f` says to
replace it.

A local file is an overlay, not a second kind of configuration: the tool
answers every question about the assembled result, so which of the two files
a value was written in changes nothing about the graph or its relationships.
The one thing that differs is disclosure -- a repository whose configuration
was assembled with a local file is reported as locally overridden, per
repository rather than per value.

Variables the tool reads directly from the environment, none of which is a setting:

`ELSPAIS_VERSION` pins the minimum CLI version.

`ELSPAIS_CLIENT_PID` lets a session or IDE declare itself the client of an
implicitly auto-started daemon, tying the daemon's lifetime to that process —
see the `cli_ttl` comment above. The value must be a process id, not a label
or name: the client-liveness rule needs a handle whose disappearance it can
observe without the client's cooperation, and a process id can be tested by
signalling it while an arbitrary string cannot — a label never disappears, so
it could never end the daemon's watch on that client. A set
`ELSPAIS_CLIENT_PID` is decisive: a value that is not a usable PID (not an
integer, or a PID that is already dead) means "no session identity", not "fall
back to the other checks" — and the daemon reports that once on stderr rather
than silently falling through. The name this override was once written under,
`ELSPAIS_SPAWNER_PID`, is not read; a session that sets only that one is told
so once on stderr and named the variable that is read.

`ELSPAIS_PARSE_CACHE` controls the parse cache, which lets a build reuse a
file's reading from an earlier build in the same process when the text, the
path and every identifier setting the reading depends on are unchanged. Unset
or `1` reuses readings, `0` reuses nothing, and `verify` reads every file
afresh and fails, naming the file, wherever a held reading differs from the
fresh one. Any other value is refused. The cache changes how long a build
takes and nothing a build produces. A command run with `0` or `verify` builds its own
graph rather than asking a running daemon or viewer, whose mode is the one it
started with.

`ELSPAIS_PROXY_SECRET` is the value a viewer server shares with an
authenticating proxy in front of it. A request carrying the same value in
`X-Elspais-Proxy-Secret` is believed about who sent it, and the user named
by `X-Elspais-User-Name` and `X-Elspais-User-Email` becomes the author of
the comments and changelog rows that request produces. `X-Elspais-Git-Token`
is accepted only under the same proof, and authenticates a push, a pull's
fetch and opening a pull request, each for that one operation and never
reaching the workspace's environment or its disk. The
value is read once when the server starts. With none set, nothing in those headers is believed, so a
local viewer names its own user as before. See `elspais docs commands` under
`viewer` for the full rule.

## Minimal Configuration Examples

### Simple Repository

```toml
[project]
name = "my-project"
namespace = "REQ"
```

### Custom Levels

```toml
[project]
name = "my-project"
namespace = "PROJ"

[levels.epic]
rank = 1
letter = "e"
display_name = "Epic"
implements = ["epic"]

[levels.story]
rank = 2
letter = "s"
display_name = "Story"
implements = ["story", "epic"]

[levels.task]
rank = 3
letter = "t"
display_name = "Task"
implements = ["task", "story", "epic"]
```

### With Associates (Federation)

Each associate's own `[associates]` declarations are read as well, depth-first,
so the federation is every repository reachable from this one rather than only
the ones named here. Members are identified by the namespace their declaration
names, so two chains reaching one namespace at one directory converge on a
single member, two directories claiming one namespace are an error naming
both, and a member reached through itself is an error naming the declaration
chain.

```toml
[project]
name = "core-platform"
namespace = "REQ"

[associates.callisto]
path = "../callisto"
namespace = "CAL"

[associates.phoenix]
path = "../phoenix"
namespace = "PHX"
```

**Whose configuration decides what.** In a federation the repository you invoke
from governs how findings are judged, scored and reported — `[rules.coverage]`,
`[rules.references]`, the general `[rules.severity]` table, the
`[rules.format.status_roles]` classification, and the per-status declarations
under `[statuses]` (a status's `expects_implementation` decides whether the
requirements carrying it are counted, which is a rule for scoring). Two things
stay with the member: an identifier is always read under the grammar of the
repository that owns it, and a setting that states a fact about a repository rather than a
rule for judging one — where its spec directories are, its namespace, where its
test results are written — is read from that repository's own config. Where a
member configures a governed setting differently from you, the
`config.governed_rules` check discloses it: the setting, both values, and the
member. It is informational and never fails a run.

### Type-Prefix Style Requirements

```toml
[project]
name = "my-project"
namespace = "REQ"

[id-patterns]
canonical = "{level.letter}-{component}"

[levels.prd]
rank = 1
letter = "PRD"
implements = ["prd"]

[levels.ops]
rank = 2
letter = "OPS"
implements = ["ops", "prd"]

[levels.dev]
rank = 3
letter = "DEV"
implements = ["dev", "ops", "prd"]

[id-patterns.component]
style = "numeric"
digits = 5
```

### Jira-Style Requirements

```toml
[project]
name = "my-project"
namespace = "PROJ"

[id-patterns]
canonical = "{namespace}-{component}"

[levels.req]
rank = 1
letter = ""
implements = ["req"]

[id-patterns.component]
style = "numeric"
digits = 0
leading_zeros = false
```

### User Journey UAT Setup

When journey files share the `spec/` directory with requirement files, the spec
scanner would attempt to parse them as requirements. Prevent this by adding the
journey subdirectory to `[scanning.spec].skip_dirs`:

```toml
[scanning.spec]
directories = ["spec"]
file_patterns = ["*.md"]
skip_files = ["README.md", "INDEX.md"]
skip_dirs = ["user-journeys"]   # keep spec scanner out of the journeys folder

[scanning.journey]
directories = ["spec/user-journeys"]
file_patterns = ["*.md"]
```

To feed Playwright (or any JUnit-emitting) test results into journey/step
UAT coverage, add a `[[scanning.test.targets]]` entry with `reporter = "junit"`:

```toml
[scanning.test]
enabled = true
# ...

# Playwright E2E suite writing JUnit XML output
[[scanning.test.targets]]
name     = "playwright"
reporter = "junit"
results  = "junit.xml"   # glob relative to the target's folder
match    = "aggregate"                 # "aggregate" for a whole-suite pass/fail
```

With this in place, a test file that declares `// Verifies: JNY-OQ-Login-01/2`
links its results to journey step 2, and the journey verdict rolls up into the
`uat_verified` dimension on any requirement the journey `Validates:`.

For **per-spec** binding instead of a whole-suite verdict, use
`match = "source"` -- but the JUnit XML must carry a per-`<testcase>` `file`
attribute naming each test's real source path, and the specs must be scanned as
TEST nodes (natively with `pip install elspais[ast]`, or via
`[scanning.test].prescan_command`). Playwright's reporter omits
`file`, so the runner injects it before elspais ingests the XML. See
`elspais docs test-targets` (the *Playwright / TypeScript* recipe) for the full
setup.

See `elspais docs graph-model` for the full STEP/JOURNEY model and roll-up rules.
See `elspais docs test-targets` for all `[[scanning.test.targets]]` fields.

### Coverage-Only Target with Per-Test Attribution (dogfood pattern)

elspais's own suite (this repo's `.elspais.toml`) demonstrates a
coverage-only target that still gets per-test line attribution
(`code_tested.attributed_lines`) without a machine-readable results file, by pointing
`coverage` directly at coverage.py's native `.coverage` SQLite data file:

```toml
[scanning.test]
# ...

[[scanning.test.targets]]
name     = "elspais-unit"
command  = "COVERAGE_FILE=$ELSPAIS_TARGET_OUTPUT/.coverage pytest tests/ -q --junitxml=$ELSPAIS_TARGET_OUTPUT/junit.xml -o junit_family=xunit1"
reporter = "junit"
results  = "junit.xml"
coverage = ".coverage"
coverage_format = "coverage-sqlite"
```

Reading contexts from `.coverage` requires the `coverage` package (the
`elspais[coverage]` extra) to be importable in elspais's own interpreter --
if it isn't, ingestion degrades gracefully: no line is attributed to a test
and `Code Tested` renders the honest `n/a`, with a single warning naming the
extra to install. No other config is required: `coverage_format =
"coverage-sqlite"` names the format, so no `reporter` field is needed for
coverage alone. A
stale `.coverage` misattributes contexts to old line numbers after source
edits. The target's fingerprint then reports its results stale until the
suite runs again.

The `.githooks/pre-commit` hook runs pytest with `--cov-context=test`
(pytest-cov's per-test dynamic context, keyed by nodeid + `|run`/`|setup`/
`|teardown`), which is what populates those contexts in the `.coverage` file
pytest-cov writes into the target's folder (`COVERAGE_FILE`). The hook runs
the tier through `.githooks/with-fingerprint`. That script brackets the tier
with `elspais fingerprint start` and `finish`. Consequently, the results read
as fresh until an input changes. `Verifies:` wiring comes from source-scanned
`# Verifies:` comments in test files, independent of this target. See `elspais docs test-targets`
(*Python/pytest Recipe*, *Coverage-only target with per-test direct
attribution*) for the full recipe, including the JSON `show_contexts`
alternative for suites too small to worry about the JSON-report size cost.

### Test Result Reporters (`reporter`)

A `[[scanning.test.targets]]` entry names the format its results arrive in
through `reporter`. A results-kind reporter produces pass/fail result records; a
coverage-kind one annotates files with line coverage and is named by the
target's `coverage_format`, so a coverage-only target needs no `reporter`.

<!-- generated: reporters -->
<!-- Rendered from the program's own definitions; edits here are overwritten. Regenerate: python -m elspais.utilities.doc_tables -->

| Reporter | Kind | Path origin | Description |
| --- | --- | --- | --- |
| `coverage-json` | coverage | `working-directory` | Parses the JSON report `coverage json` (coverage.py) writes, in either its aggregate or its per-context form, into per-file line coverage. |
| `coverage-sqlite` | coverage | `working-directory` | Reads coverage.py's own `.coverage` SQLite data file through coverage.py's public API, so per-test contexts are read compactly rather than through a JSON expansion of them. Needs the `coverage` package (`elspais[coverage]`) importable, and degrades to unattributed coverage where it is not. |
| `evidence-snapshot` | results | `repository-root` | Reads the `results.jsonl` of an Evidence Snapshot. A build reads it for each target that has not run in the tree and that the run does not execute, from the directory `[scanning.test] evidence` names, tagging those results carried. Such a target owes no coverage file in that build, because the snapshot holds none. |
| `flutter-machine` | results | `repository-root` | Parses the JSON event file that `flutter test --file-reporter=json:<path>` writes. Carries the file and line where each test is declared, and the file that executed it, so `match = "source"` binds each result to its test, including a test declared in a shared file that a runner file executes. A test run in a browser records no Dart line, so its result binds by the test's full name. Each result also carries its duration and the output its test printed. |
| `junit` | results | `repository-root` | Parses JUnit XML result files matched by the `results` glob. Honours an optional per-`<testcase>` `file` attribute (a real source path) and `line` attribute, so `match = "source"` can bind to a scanned test node. |
| `lcov` | coverage | `working-directory` | Parses an LCOV report -- the `lcov.info` that `flutter test --coverage` and most language toolchains write -- into per-file line coverage. |
| `pytest-json` | results | `repository-root` | Parses the report pytest's `--json-report` writes, matched by the `results` glob. |

These are the reporters the tool is built with. `register_reporter()` admits
further formats at run time, so a project that registers one has a reporter
this table does not name.
<!-- /generated: reporters -->

See `elspais docs test-targets` for every field of a target and the recipes
that use them.

### Check Severity (`[rules.severity]`)

Every check the tool runs carries a severity, and every severity is a project
decision. The vocabulary is four words, and only these four:

| Severity | Meaning |
|----------|---------|
| `off` | The condition is not reported here. The check reports as skipped and produces no findings. |
| `info` | Worth saying; never a failure. |
| `warning` | Needs attention; the run exits non-zero unless `--lenient`. |
| `error` | A defect; the run exits non-zero. |

A value outside those four is **refused when the configuration is read**,
wherever it is written — `[rules.references]`, `[rules.format]`,
`[rules.coverage]`, `[terms.severity]` or `[rules.severity]`. `off` withholds
the findings as well as the verdict; to keep seeing them without failing the
run, use `info`.

A check reads ONE setting and only one. These checks answer to a setting of
their own:

| Setting | Checks it governs |
|---------|-------------------|
| `[rules.references] <class>` | the `references.*` checks, and the `code.*_references` / `tests.*_references` status checks |
| `[rules.format] no_assertions_severity` | `spec.no_assertions` |
| `[rules.format] no_traceability_severity` | `code.no_traceability` |
| `[rules.coverage] uncredited_evidence` | `tests.uncredited_evidence` |
| `[rules.coverage] external_test_failure` | `tests.external` |
| `[terms.severity] <name>` | the `terms.*` checks |

Every other check is configured under the general `[rules.severity]` table,
keyed by the name the check reports under. Check names contain a dot, so the
key must be quoted:

```toml
[rules.severity]
"spec.parseable" = "off"
"tests.results" = "info"
"docs.config_drift" = "error"
```

Two further entries are refused when the configuration is read: a key naming
no check at all, and a key naming a check that has a named setting of its own
— a check reads one setting, so putting it here would be read by nothing.

`elspais docs checks` lists every name this table accepts, with each check's
default severity and the route it takes.

### Coverage Severity & Theme Colors

`[rules.coverage]` maps each coverage dimension's tier to a severity
(`"off"`, `"info"`, `"warning"`, or `"error"` — the same four words every
severity setting takes), which in turn drives both
health-check exit behavior and the viewer's badge/legend colors. Tiers use
the unified state vocabulary -- `full` / `partial` / `failing` / `missing`
(the legacy `full_direct` / `full_indirect` / `none` keys are retired;
`missing` replaces `none`, and the direct-vs-indirect quality is reported as
its own measure rather than as a tier):

```toml
[rules.coverage.implemented]
full    = "off"      # default: 100% of the dimension's denominator
partial = "warning"  # default: 0 < fraction < 1
failing = "error"    # default: a failed result on an in-denominator label
missing = "error"    # default: no coverage

# uat_coverage/uat_verified default missing to "info" (UAT gaps are
# lower-priority than code gaps); verified (Passing) defaults missing to
# "warning".
```

Severity strings are not colors themselves -- the viewer resolves each
severity to a color via a fixed catalog in the packaged `theme.toml`
(`severity.off`, `severity.info`, `severity.warning`, `severity.error`, each
with a `color_key` such as `green`/`yellow-green`/`yellow`/`red` that maps to
themed CSS custom properties, e.g. `--val-green-bg`, with separate light/dark
values). This catalog is internal (not user-configurable in
`.elspais.toml`); the `[rules.coverage]` severity strings above are the only
per-project lever. A `failing` tier (coverage exists but results are
failing) is a separate overlay checked ahead of the severity map -- it does
not reuse the `error` severity color in the viewer toolbar's coverage filter,
which uses its own hardcoded color for that state. See `elspais docs checks`
(*Dimension tiers*) for the tier model and `graph/aggregation.py` for the
single shared aggregation these severities feed.

#### Relative denominators (the coverage chain)

Each downstream dimension is measured against its *own* denominator, not the
whole spec, so an upstream gap is not double-counted downstream:

```text
Implemented   built     / ALL assertions        (absolute)
Tested        tested    / IMPLEMENTED assertions (relative)
Passing       passing   / TESTED assertions      (relative)
```

An **empty denominator** (nothing implemented -> Tested; nothing tested ->
Passing) renders `missing` at neutral severity (grey), never a red gap -- you
cannot test what is not built. A **failing** in-denominator label renders
`failing` (red) regardless of the fraction.

#### The four measures and the total

Coverage is measured four ways, on two independent axes: what a citation named
(**direct**, this assertion by name, versus **indirect**, the requirement as a
whole) and where the evidence sits (**immediate**, attached to this
requirement, versus **rolled**, conducted up a `Refines:` chain from a refining
requirement).

| Measure | Reported as |
|---------|-------------|
| immediate direct | cited by name here |
| immediate indirect | whole-requirement |
| rolled direct | conducted direct |
| rolled indirect | conducted indirect |

The **total** is taken per assertion as the greatest of its four measures, so
an assertion covered three ways is still one covered assertion and the total
can never exceed the assertion count.

Reporting surfaces (`summary`, `trace`, the MCP project summary, the viewer)
headline the total and publish the four measures beside it, so a figure is
never shown without the evidence that produced it. Work-list surfaces (`gaps`,
`untested`, `unvalidated`, the MCP uncovered-assertion and test-coverage tools)
read the immediate direct measure alone, so an assertion nobody cited by name
is reported however much whole-requirement evidence its requirement carries.

There is no setting that selects between them, and no caveat marker: where the
difference between measures matters, the measures themselves are reported.

#### `uncredited_evidence` (evidence that reaches no figure)

```toml
[rules.coverage]
uncredited_evidence = "error"   # default
```

Because the chain measures each dimension over the prior link, evidence can name
an assertion its dimension does not count -- a test on an assertion nothing
implements. The figures are computed without it, so it credits nothing. The
`tests.uncredited_evidence` check reports each such piece of evidence with the
assertion it names, the dimension it fails to reach, and the file and line it was
written on. A verdict the evidence carries is part of that report: a test that
only names the assertion, one that passed against it, and one that failed against
it read as three different findings. It defaults to `error` because the condition has only two
explanations and both are defects: the implementation exists and its
`Implements:` reference was never written, or the test is aimed at an assertion
it does not exercise. Only assertion-targeted evidence names an assertion; a
whole-requirement `Verifies: REQ-xxx` names the requirement, and is reported
against the requirement -- once, not once per assertion -- and only where the
dimension counts no assertion of it at all. Set `"warning"` or `"info"` to
lower it, or `"off"` to stop reporting it.

#### `external_test_failure` (a failure no requirement reaches)

```toml
[rules.coverage]
external_test_failure = "warning"   # default
```

A test that failed and reaches no requirement is reported by
`tests.external`. It is a warning by default rather than an error: a
repository legitimately carries tests for things it has written no
requirement for, so the condition is not always a defect — but a failure
nobody can find through a requirement is one nobody will find at all.

#### `status_words` (per-relationship dimension labels)

The coverage dimension labels shown on badges, buttons, hover, and reports are
defined per relationship, and can be overridden:

```toml
[rules.coverage.status_words]
implements = "Implemented"   # default
verifies   = "Tested"        # default
yields     = "Passing"       # default
validates  = "UAT Covered"   # default
validated  = "UAT Passed"    # default
```

The display vocabulary is exactly **Implemented / Tested / Passing / UAT
Covered / UAT Passed**. "Validated" is deliberately not a test-coverage label
(it collides with the `Validates:` journey keyword).
