# Implements: REQ-d00052-G
"""
elspais.commands.init - Initialize configuration command.

Creates .elspais.toml configuration file.
"""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any

import tomlkit

# Example requirement template for --template flag
EXAMPLE_REQUIREMENT = """# REQ-d00001: Example Requirement Title

**Level**: Dev | **Status**: Draft | **Implements**: -

## Assertions

A. The system SHALL demonstrate the assertion format.
B. The system SHALL show proper use of SHALL language.

## Rationale

This is an example requirement demonstrating the proper format.
Delete this file after reviewing the structure.

---

**Format Notes** (delete this section):

- **Title line**: `# REQ-{type}{id}: Title` where type is p/o/d for PRD/OPS/DEV
- **Metadata line**: Level, Status, and Implements (use `-` for top-level reqs)
- **Assertions**: Labeled A-Z, each using SHALL for required behavior
- **Rationale**: Optional explanation section (non-normative)
- **Footer**: `*End* *Title* | **Hash**: XXXXXXXX` - hash computed by `elspais fix`

Run `elspais example` for more templates and `elspais checks` to check this file.

*End* *Example Requirement Title* | **Hash**: 00000000
"""


def run(args: argparse.Namespace) -> int:
    """
    Run the init command.

    Args:
        args: Parsed command line arguments

    Returns:
        Exit code (0 for success)
    """
    template = getattr(args, "template", False)
    config_path = Path.cwd() / ".elspais.toml"

    if config_path.exists() and not args.force:
        if not template:
            print(f"Configuration file already exists: {config_path}")
            print("Use --force to overwrite.")
            return 1
        # --template on an already-configured project: the user wants the
        # example added, not the config touched. --force would still be
        # required to overwrite the config itself; skip straight to the
        # example below rather than refusing the whole command.
    else:
        # Determine project type
        project_type = args.type or "core"
        associated_prefix = args.associated_prefix

        if project_type == "associated" and not associated_prefix:
            print("Error: --associated-prefix required for associated repositories")
            return 1

        # Derive project name from the user's original invocation directory.
        # cli.py chdir's to the git root before dispatching, so Path.cwd() here
        # points at the git root, not where the user typed `elspais init`.
        # For a nested-init scenario (`cd ~/repos/myrepo/sub/dir && elspais init`)
        # the user almost certainly wants "dir" as the project name, not the git
        # root's basename. `args.original_cwd` is stashed by cli.py; tests that
        # bypass cli.py (calling init.run directly) will not set it, in which
        # case generate_config falls back to Path.cwd().name.
        original_cwd = getattr(args, "original_cwd", None)
        project_name = original_cwd.name if original_cwd else None

        # Generate configuration
        config_content = generate_config(project_type, associated_prefix, project_name=project_name)

        # Write file
        config_path.write_text(config_content, encoding="utf-8")
        print(f"Created configuration: {config_path}")

    if template:
        return create_template_requirement(args)

    return 0


def create_template_requirement(args: argparse.Namespace) -> int:
    """Create an example requirement file in the spec directory."""
    from elspais.config import load_config

    # Try to load config to find spec directory
    try:
        config = load_config(args.config if hasattr(args, "config") else None)
        scanning = config.get("scanning", {})
        spec_config = scanning.get("spec", {})
        spec_dirs = spec_config.get("directories", ["spec"])
        spec_dir_name = spec_dirs[0] if spec_dirs else "spec"
    except Exception:
        spec_dir_name = "spec"

    spec_dir = Path.cwd() / spec_dir_name

    # Create spec directory if it doesn't exist
    if not spec_dir.exists():
        spec_dir.mkdir(parents=True)
        print(f"Created directory: {spec_dir}")

    # Create example file
    example_path = spec_dir / "EXAMPLE-requirement.md"

    if example_path.exists() and not getattr(args, "force", False):
        print(f"Example file already exists: {example_path}")
        print("Use --force to overwrite.")
        return 1

    example_path.write_text(EXAMPLE_REQUIREMENT, encoding="utf-8")
    print(f"Created example requirement: {example_path}")
    print()
    print("Next steps:")
    print("  1. Review the example to understand the format")
    print("  2. Delete or rename it when creating real requirements")
    print("  3. Run `elspais checks` to check format compliance")
    print("  4. Run `elspais fix` to compute content hashes")

    return 0


# Implements: REQ-d00209-C+D
# Per-field comments for generated TOML.  Keyed by dotted TOML path.
# Section-level comments use the bare section name (e.g. "project").
# Field-level comments use the full path (e.g. "project.namespace").
# 1 line max.  For enums, list valid values.  Refer to docs for detail.
_FIELD_COMMENTS: dict[str, str] = {
    # --- top-level scalars ---
    "version": "Config schema version; any other version is refused, naming what to change",
    "cli_ttl": "Idle timeout in minutes for a daemon nobody is using "
    "(>0 = auto-start, 0 = disabled, <0 = no idle timeout); a held session "
    "connection, or a live client's pending changes, keeps a daemon past it",
    "stats": "File path for MCP tool-usage statistics (optional)",
    # --- [project] ---
    "project": "Project identity",
    "project.namespace": (
        "The namespace this repository's identifiers carry, and its alone: no two "
        "repositories in one federation may declare the same one (e.g. REQ -> REQ-p00001)"
    ),
    "project.name": "Project display name",
    "project.color": (
        'Optional badge color for this project\'s namespace (hex "#RRGGBB"); '
        "omit for a deterministic hash-derived color"
    ),
    # --- [id-patterns] ---
    "id-patterns": "Requirement ID format and type definitions",
    "id-patterns.canonical": "ID template; vars: {namespace}, {level.letter}, {component}",
    "id-patterns.aliases": "Named shorthand patterns for ID matching",
    "id-patterns.component": "Component (numeric part) of the ID",
    "id-patterns.component.style": (
        '"numeric" | "camelCase" | "PascalCase" | "snake_case" | "kebab-case" | "regex"'
    ),
    "id-patterns.component.digits": "Number of digits in numeric components",
    "id-patterns.component.leading_zeros": "Pad numeric components with leading zeros",
    "id-patterns.component.pattern": (
        'Custom regex (required for `style = "regex"`; ignored otherwise)'
    ),
    "id-patterns.assertions": "Assertion label format",
    "id-patterns.assertions.label_style": (
        '"uppercase" (A,B,C) | "numeric" (0,1,2) | "numeric_1based" | "alphanumeric"'
    ),
    "id-patterns.assertions.max_count": "Maximum number of assertions per requirement",
    "id-patterns.assertions.zero_pad": "Pad numeric assertion labels with leading zero",
    "id-patterns.assertions.separator": (
        'Single character between component and label, default "-". '
        'Must appear in neither a component nor a label; use "/" for snake/kebab. '
        'Never "," -- that already divides one reference from the next.'
    ),
    "id-patterns.assertions.multi_separator": (
        'Single character joining multi-assertion refs (e.g. "+" -> A+B+C). '
        'Must not be a character a label can contain, nor "," -- that '
        "already divides one reference from the next."
    ),
    "id-patterns.associated": "Associated (cross-repo) prefix formatting",
    "id-patterns.associated.enabled": "Enable associated prefix in IDs",
    "id-patterns.associated.position": '"after_prefix" | "before_prefix"',
    "id-patterns.associated.format": '"uppercase" | "lowercase"',
    "id-patterns.associated.length": "Length of associated prefix code",
    "id-patterns.associated.separator": "Separator between associated prefix and rest of ID",
    # --- [levels] ---
    "levels": "Requirement hierarchy levels (name -> config)",
    "levels.*.rank": "Numeric rank (1 = highest, e.g. PRD)",
    "levels.*.letter": "Single letter used in IDs (e.g. p -> REQ-p00001)",
    "levels.*.display_name": "Human-readable name for reports",
    "levels.*.implements": "Which levels this level can implement (list of level names)",
    "levels.*.color": (
        'Optional badge color (hex "#RRGGBB"); omit for a deterministic hash-derived color'
    ),
    "levels.*.expects_validation": (
        "Set true for levels that should have a user-journey validating them; "
        "absent UAT is then a reported gap (health uat.coverage + gaps) and red in the viewer"
    ),
    # --- [scanning] ---
    "scanning": "File scanning configuration",
    "scanning.skip": (
        "Global skip patterns (applied to all scan kinds). A pattern holding a /"
        " is a path from the repository root for a file and a directory alike;"
        " **/ means at any depth"
    ),
    "scanning.spec": "Spec file scanning",
    "scanning.spec.directories": "Directories to scan for spec files",
    "scanning.spec.file_patterns": (
        "Glob patterns selecting among the files in the directories above "
        "(empty = this kind's defaults)"
    ),
    "scanning.spec.skip_files": "Filenames to skip in spec directories",
    "scanning.spec.skip_dirs": "Subdirectories to skip in spec directories",
    "scanning.spec.index_file": "Index file for ordering (e.g. INDEX.md)",
    "scanning.code": "Code file scanning",
    "scanning.code.directories": "Directories to scan for code files",
    "scanning.code.file_patterns": (
        "Glob patterns selecting among the files in the directories above "
        "(empty = this kind's defaults)"
    ),
    "scanning.code.skip_files": "Filenames to skip in code directories",
    "scanning.code.skip_dirs": "Subdirectories to skip in code directories",
    "scanning.code.source_roots": "Import resolution roots",
    "scanning.test": "Test file scanning and reference detection",
    "scanning.test.enabled": "Enable test file scanning",
    "scanning.test.directories": "Directories to scan for test files",
    "scanning.test.file_patterns": (
        "Glob patterns selecting among the files in the directories above "
        "(empty = this kind's defaults)"
    ),
    "scanning.test.skip_files": "Filenames to skip in test directories",
    "scanning.test.skip_dirs": "Subdirectories to skip in test directories",
    "scanning.test.prescan_command": (
        "External command for function detection (stdin: paths, stdout: JSON)"
    ),
    "scanning.test.reference_keyword": 'Keyword for test->requirement refs (e.g. "Verifies")',
    "scanning.test.reference_patterns": "Additional regex patterns for reference detection",
    "scanning.test.groups": (
        "Declared test groups: keyword = description."
        " `all`, `default`, `none` and `last-run` are reserved"
    ),
    "scanning.test.resources": (
        "Declared shared resources: name = description. Two targets naming a"
        " common resource never run at the same time"
    ),
    "scanning.test.concurrency": (
        "Most test targets one run executes at the same time (default 1)"
    ),
    "scanning.test.output_root": (
        "Directory holding one folder per test target; a target writes its results"
        " and coverage into its own folder (default .results)"
    ),
    "scanning.test.evidence": (
        "Directory of the Evidence Snapshot that evidence write fills and builds read"
        " when a target has no results"
    ),
    "scanning.test.source_commit_file": (
        "File holding the commit the tree was made from, read in place of git's HEAD"
        " where the tree holds it (default: none)"
    ),
    "scanning.test.baseline": ("Where `elspais baseline fetch` obtains a packed Baseline Run"),
    "scanning.test.baseline.fetch_command": (
        "Shell command that fills the empty directory {dest} with one archive"
        " `elspais baseline pack` wrote (default: none)"
    ),
    "scanning.test.targets": ("Per-package/suite test-ingestion targets (array of tables)"),
    "scanning.test.targets.name": "Unique label for this target (required)",
    "scanning.test.targets.cwd": (
        'Directory relative to repo root where the command runs (default "."); '
        'a relative source path is read from it where the origin is "working-directory"'
    ),
    "scanning.test.targets.command": (
        "Shell command executed by `checks --run-tests` and `test`;"
        " omit in CI (ingest pre-produced files)"
    ),
    "scanning.test.targets.reporter": (
        'Parser format: "flutter-machine" | "junit" | "pytest-json";'
        " optional for a command when file_results is true"
    ),
    "scanning.test.targets.results": (
        "Glob for result files, relative to the target's folder"
        " <output_root>/<name>; required for a results reporter with a command"
    ),
    "scanning.test.targets.coverage": (
        "Path to lcov/coverage-json file, relative to the target's folder"
    ),
    "scanning.test.targets.inputs": (
        "Files whose change makes this target's results stale: directories,"
        " file_patterns, skip_dirs, skip_files (default: every file)"
    ),
    "scanning.test.targets.match": (
        '"source" (per-file, default) | "aggregate" (green/red per target cwd)'
    ),
    "scanning.test.targets.groups": (
        "Groups this target belongs to (default: the `default` group)"
    ),
    "scanning.test.targets.resources": (
        "Declared shared resources this target uses (default: none)"
    ),
    "scanning.test.targets.classname": (
        '"python-module" | "source-file" -- how results name their test'
        " (default: the reporter's own)"
    ),
    "scanning.test.targets.environment": (
        '"results-path" | "suite-hostname" -- where the environment a result'
        " was recorded in is read from (default: none)"
    ),
    "scanning.test.targets.line_base": (
        "0 | 1 -- the number this target's producer counts source lines from"
        " (default: the reporter's own)"
    ),
    "scanning.test.targets.results_origin": (
        '"repository-root" | "working-directory" -- where a relative source path'
        " in the results is read from (default: the reporter's own, the repository root)"
    ),
    "scanning.test.targets.coverage_origin": (
        '"repository-root" | "working-directory" -- where a relative source path'
        " in the coverage data is read from (default: the reporter's own, the"
        " working directory)"
    ),
    "scanning.test.targets.credit_coverage": (
        '"off" | "tested" | "verified" -- lcov_tested dimension credit (default off)'
    ),
    "scanning.test.targets.min_coverage_fraction": (
        "Minimum fraction of impl lines that must be covered (0.0 to 1.0)"
    ),
    "scanning.test.targets.file_results": (
        "true: the command's exit status is the result of each test file the"
        " target scans (default false)"
    ),
    "scanning.test.targets.environment_probes": (
        "Tables of name, command and affects_retention; each command's output"
        " identifies a part of the environment, and a change makes the results"
        " stale (default: none)"
    ),
    "scanning.test.targets.units": (
        "The target's test files as units a stale-only run executes in part:"
        " dependencies, observes, tests, receives, full_selection (default: unset)"
    ),
    "scanning.test.targets.units.dependencies": (
        '{ source = "declared" } | { source = "imports:dart" } |'
        ' { source = "command", command = "..." } --'
        " where each test file's dependencies come from"
    ),
    "scanning.test.targets.units.observes": (
        "The files the dependency source sees: directories, file_patterns,"
        " skip_dirs, skip_files (default: the source's own)"
    ),
    "scanning.test.targets.units.tests": (
        "The scanned test files below cwd that the command executes:"
        " directories, file_patterns, skip_dirs, skip_files (default: all of them)"
    ),
    "scanning.test.targets.units.receives": (
        '"placeholder" (the command holds {selection}) | "file" (the command'
        " reads $ELSPAIS_SELECTION) (default placeholder)"
    ),
    "scanning.test.targets.units.full_selection": (
        "What {selection} becomes on a run of every test file (default empty)"
    ),
    "scanning.journey": "User journey file scanning",
    "scanning.journey.directories": "Directories to scan for journey files",
    "scanning.journey.file_patterns": (
        "Glob patterns selecting among the files in the directories above "
        "(empty = this kind's defaults)"
    ),
    "scanning.journey.skip_files": "Filenames to skip in journey directories",
    "scanning.journey.skip_dirs": "Subdirectories to skip in journey directories",
    "scanning.docs": "Documentation file scanning",
    "scanning.docs.directories": "Directories to scan for documentation",
    "scanning.docs.file_patterns": (
        "Glob patterns selecting among the files in the directories above "
        "(empty = this kind's defaults)"
    ),
    "scanning.docs.skip_files": "Filenames to skip in docs directories",
    "scanning.docs.skip_dirs": "Subdirectories to skip in docs directories",
    # --- [rules] ---
    "rules": "Validation rules",
    "rules.protected_branches": "Branches where edit mode is disabled (names or globs)",
    "rules.content_rules": "Content validation rules (list of rule module paths)",
    "rules.hierarchy": "Hierarchy validation settings",
    "rules.hierarchy.allow_circular": "Allow circular requirement references",
    "rules.hierarchy.allow_structural_orphans": "Allow nodes without a FILE ancestor",
    "rules.hierarchy.cross_repo_implements": "Allow implements edges across repos",
    "rules.hierarchy.allow_orphans": "Allow orphaned nodes in the graph",
    "rules.format": "Format enforcement rules",
    "rules.format.require_hash": "Require content hash in requirement footer",
    "rules.format.require_assertions": "Require at least one assertion per requirement",
    "rules.format.require_status": "Require Status field in requirement metadata",
    "rules.format.require_rationale": "Require Rationale section in requirements",
    "rules.format.no_assertions_severity": (
        '"off" | "info" | "warning" | "error" — severity for REQs with no assertions'
    ),
    "rules.format.no_traceability_severity": (
        '"off" | "info" | "warning" | "error" — severity for code/test files with no REQ markers'
    ),
    "rules.format.status_roles": "Status role classification (metrics/viewer behavior)",
    "rules.format.status_roles.active": "Committed, normative — counted in all metrics",
    "rules.format.status_roles.provisional": "In-progress toward active — excluded from coverage",
    "rules.format.status_roles.aspirational": "Future/planning — excluded from coverage+analysis",
    "rules.format.status_roles.retired": "Concluded — excluded from everything, hidden by default",
    "rules.coverage": "Coverage severity tiers per dimension (off | info | warning | error)",
    "rules.coverage.implemented": "Code implements assertions",
    "rules.coverage.tested": "Tests reference assertions",
    "rules.coverage.verified": "Test results exist for assertions",
    "rules.coverage.uat_coverage": "User journeys validate assertions",
    "rules.coverage.uat_verified": "User journey results exist",
    "rules.coverage.*.full": "All assertions covered",
    "rules.coverage.*.partial": "Some assertions covered, some not",
    "rules.coverage.*.failing": "Has coverage but test results show failures",
    "rules.coverage.*.missing": "No coverage at all",
    "rules.coverage.uncredited_evidence": (
        'error (default): severity for the "tests.uncredited_evidence" check -- '
        "evidence naming an assertion its dimension does not count (a test on an "
        "assertion nothing implements), which reaches no coverage figure"
    ),
    "rules.coverage.external_test_failure": (
        'warning (default): severity for the "tests.external" check -- a test that '
        "failed and reaches no requirement, so nobody will find the failure through "
        "the spec"
    ),
    "rules.coverage.status_words": (
        "Per-relationship coverage labels. Keys: implements|verifies|yields|"
        'validates|validated. Defaults: Implemented / Tested / Passing / "UAT '
        'Covered" / "UAT Passed"'
    ),
    "rules.coverage.status_words.implements": "Label for implemented dimension",
    "rules.coverage.status_words.verifies": "Label for tested dimension",
    "rules.coverage.status_words.yields": "Label for passing dimension",
    "rules.coverage.status_words.validates": "Label for UAT-covered dimension",
    "rules.coverage.status_words.validated": "Label for UAT-passed dimension",
    "rules.severity": (
        "Severity for every check with no named setting of its own, keyed by the name "
        'the check reports under -- quote the key, it contains a dot: "spec.parseable" = '
        '"off". Values: "off" | "info" | "warning" | "error" ("off" reports the check as '
        'skipped with no findings; "info" lists the findings without failing the run). '
        "A name no check reports under, or one that has a named setting of its own, is "
        "refused when the config is read. `elspais docs checks` lists the names"
    ),
    "rules.references": "Severity for the reference checks",
    "rules.references.retired": ('"off" | "info" | "warning" | "error" — refs to retired REQs'),
    "rules.references.provisional": (
        '"off" | "info" | "warning" | "error" — refs to provisional REQs'
    ),
    "rules.references.aspirational": (
        '"off" | "info" | "warning" | "error" — refs to aspirational REQs'
    ),
    "rules.references.malformed": (
        '"off" | "info" | "warning" | "error" — refs that do not read as a reference'
    ),
    "rules.references.unknown_namespace": (
        '"off" | "info" | "warning" | "error" — refs to targets no repo claims'
    ),
    "rules.references.unknown_requirement": (
        '"off" | "info" | "warning" | "error" — claimed refs to a requirement that does not exist'
    ),
    "rules.references.unknown_assertion": (
        '"off" | "info" | "warning" | "error" — refs naming a label the requirement lacks'
    ),
    "rules.references.forbidden": (
        '"off" | "info" | "warning" | "error" — refs using a keyword the file kind refuses'
    ),
    "rules.references.keyword_form": (
        '"off" | "info" | "warning" | "error" — a keyword written in a non-canonical form'
    ),
    "rules.references.identifier_form": (
        '"off" | "info" | "warning" | "error" — a reference spelled non-canonically'
    ),
    "rules.references.undeclared": (
        '"off" | "info" | "warning" | "error" — a comment citing a requirement without a keyword'
    ),
    # --- [changelog] ---
    "changelog": "Changelog enforcement for requirement changes",
    "changelog.hash_current": "Track current content hash in changelog entries",
    "changelog.present": "Require changelog section in requirements",
    "changelog.id_source": '"gh" (GitHub) | "env" | "manual" — source for author IDs',
    "changelog.date_format": '"iso" (YYYY-MM-DD) | "us" (MM/DD/YYYY) | "eu" (DD/MM/YYYY)',
    "changelog.author_id_format": '"email" | "username" | "full_name"',
    "changelog.allowed_author_ids": '"all" or list of allowed author identifiers',
    "changelog.require": "Which changelog fields are mandatory",
    "changelog.require.reason": "Require a reason for each change",
    "changelog.require.author_name": "Require author name in changelog entries",
    "changelog.require.author_id": "Require author ID in changelog entries",
    "changelog.require.change_order": "Require changes in chronological order",
    # --- [keywords] ---
    "keywords": "Keyword extraction settings",
    "keywords.min_length": "Minimum word length for keyword extraction",
    # --- [validation] ---
    "validation": "Hash and validation settings",
    "validation.hash_mode": '"normalized-text" (the only value) — the hash covers Assertions alone',
    "validation.hash_algorithm": '"sha256" (default) — hash algorithm',
    "validation.hash_length": "Hash truncation length in chars (default: 8)",
    # --- [terms] ---
    "terms": "Defined terms: glossary, index, and health checks",
    "terms.output_dir": "Directory for generated glossary and index files",
    "terms.markup_styles": "Markup styles recognized as term references",
    "terms.exclude_files": "Files excluded from term scanning",
    "terms.severity": "Severity levels for defined-terms health checks",
    "terms.severity.duplicate": "Duplicate term definitions",
    "terms.severity.undefined": "References to undefined terms",
    "terms.severity.unmarked": "Unmarked usages of defined terms",
    "terms.severity.unused": "Defined terms with no references",
    "terms.severity.bad_definition": "Malformed term definitions",
    "terms.severity.collection_empty": "Empty collection terms",
    "terms.severity.canonical_form": "Non-canonical form usage",
    # --- [output] ---
    "output": "Output settings",
    "output.formats": 'Output format list (e.g. ["json", "csv"])',
    "output.dir": "Directory for generated output files",
    # --- [associates] ---
    "associates": "Associated repository definitions for cross-repo federation",
    "associates.*.path": (
        "Path to the associated repository (absolute or relative to repo root); "
        "leave it out of .elspais.toml to have each machine supply it in "
        ".elspais.local.toml"
    ),
    "associates.*.namespace": (
        "Namespace the associated repo declares for itself; unique across the federation"
    ),
    "associates.*.git": (
        "Optional remote where the associated repository can be obtained "
        "when it is absent from this machine; never how it is located"
    ),
    "associates.*.color": (
        'Optional badge color for this namespace (hex "#RRGGBB"); omit for a '
        "deterministic hash-derived color"
    ),
    # --- [federation] ---
    "federation": "Federation write/generation scope flags (write_associates, index_associates)",
    "statuses": (
        "Optional per-status metadata. Keys match status names from "
        '[rules.format.status_roles]; each entry may set `color = "#RRGGBB"`.'
    ),
    "statuses.*.color": (
        'Optional badge color for this status (hex "#RRGGBB"); omit for a '
        "deterministic hash-derived color"
    ),
    "statuses.*.expects_implementation": (
        "Whether this status expects code implementation. Unset = derive from "
        "role (active-role -> true, else false). true: absent implementation is "
        "a red gap counted in %-implemented; false: neutral grey, excluded from "
        "the aggregate"
    ),
}


# Fields whose setting needs more than a one-line comment. Each line is a
# standalone comment written above the field.
_FIELD_NOTES: dict[str, tuple[str, ...]] = {
    "scanning.test.concurrency": (
        "The most test targets one run of `elspais test` or",
        "`elspais checks --run-tests` executes at the same time.",
        "At 1 the targets run one at a time, in declaration order, and their",
        "output passes through unchanged. Above 1, each output line is prefixed",
        "with the name of the target that wrote it.",
        "The default is 1 because targets that share something no declaration",
        "names would corrupt each other's runs. Before raising it, declare each",
        "resource that targets share -- a database, a network port, a device or",
        "emulator, a local service stack -- in [scanning.test.resources], and",
        "list it in the `resources` of every target that uses it.",
        "`--concurrency N` replaces this setting for one run.",
    ),
}

# Tables written empty whose purpose an example makes plain. Each line is a
# comment inside the table, so the example is shown and not set.
_TABLE_EXAMPLES: dict[str, tuple[str, ...]] = {
    "scanning.test.resources": (
        "Name each resource that targets share outside elspais, and list the",
        "name in the `resources` of each target that uses it. Two targets that",
        "name a common resource never run at the same time. For example:",
        'db = "The local Postgres instance the backend suites share"',
    ),
}

# Per-project-type overrides applied on top of schema defaults.
_CORE_OVERRIDES: dict[str, Any] = {
    "project": {"name": "my-project"},
    "levels": {
        "prd": {
            "rank": 1,
            "letter": "p",
            "display_name": "Product",
            "implements": ["prd"],
        },
        "ops": {
            "rank": 2,
            "letter": "o",
            "display_name": "Operations",
            "implements": ["ops", "prd"],
        },
        "dev": {
            "rank": 3,
            "letter": "d",
            "display_name": "Development",
            "implements": ["dev", "ops", "prd"],
        },
    },
    "scanning": {
        # A pattern holding a "/" is a path from the repository root, for a
        # file and a directory alike, so "**/" is what says "at any depth". A
        # single name matches a file at any depth and a directory only at the
        # root. See `elspais docs ignore`.
        #
        # The entries after ".env" name caches. Test and build tools write these
        # caches during a test run. By default, every file in the repository is
        # an input of a test target. If a file changes during every run, then
        # every run is stale. See `elspais docs test-targets`.
        "skip": [
            "**/node_modules",
            "**/.git",
            ".elspais",
            "**/__pycache__",
            "*.pyc",
            "**/.venv",
            ".env",
            "**/.pytest_cache",
            "**/.mypy_cache",
            "**/.ruff_cache",
            "**/.tox",
            "**/.nox",
            "**/htmlcov",
            ".coverage",
            ".coverage.*",
            "**/.dart_tool",
            "**/.gradle",
            "**/.next",
            "**/.turbo",
        ],
        "spec": {
            "directories": ["spec"],
            "file_patterns": ["*.md"],
            "skip_files": ["README.md", "requirements-format.md", "INDEX.md"],
        },
        "code": {
            "directories": ["src", "apps", "packages"],
        },
        "test": {
            "enabled": False,
            "directories": ["tests"],
            "file_patterns": ["test_*.py", "*_test.py"],
            "reference_keyword": "Verifies",
        },
        "journey": {
            "directories": ["spec"],
            "file_patterns": ["*.md"],
        },
        "docs": {
            "directories": ["docs"],
            "file_patterns": ["*.md"],
        },
    },
    "rules": {
        "hierarchy": {
            "allow_circular": False,
            "allow_structural_orphans": False,
        },
        "format": {
            "require_hash": True,
            "require_rationale": False,
            "require_assertions": True,
            "require_status": True,
            "status_roles": {
                "active": ["Active"],
                "provisional": ["Draft", "Proposed"],
                "aspirational": ["Roadmap", "Future"],
                "retired": ["Deprecated", "Superseded"],
            },
        },
        "protected_branches": ["main", "master"],
    },
    "changelog": {
        "hash_current": True,
        "present": False,
        "id_source": "gh",
        "date_format": "iso",
        "author_id_format": "email",
        "require": {
            "reason": True,
            "author_name": True,
            "author_id": True,
            "change_order": False,
        },
    },
}

# Sections to include in core template (order determines output order).
# Top-level scalars (version, cli_ttl, stats) are handled separately.
_CORE_SECTIONS = [
    "project",
    "id-patterns",
    "levels",
    "scanning",
    "rules",
    "changelog",
    "keywords",
    "validation",
    "terms",
    "output",
]

# Sections to include in associated template.
_ASSOCIATED_SECTIONS = [
    "project",
    "id-patterns",
    "levels",
    "scanning",
    "rules",
    "keywords",
    "validation",
    "terms",
    "output",
    "associates",
]


def _deep_merge(base: dict, override: dict) -> dict:
    """Deep-merge *override* into a copy of *base*."""
    result = dict(base)
    for key, val in override.items():
        if key in result and isinstance(result[key], dict) and isinstance(val, dict):
            result[key] = _deep_merge(result[key], val)
        else:
            result[key] = val
    return result


def _resolve_field_comment(field_path: str) -> str | None:
    """Resolve a field's comment string, honoring `parent.*.field` wildcards."""
    comment = _FIELD_COMMENTS.get(field_path)
    if not comment:
        # Try wildcard match for dict-of-model fields like levels.*, coverage.*
        parts = field_path.rsplit(".", 1)
        if len(parts) == 2:
            parent, field = parts
            parent_parts = parent.rsplit(".", 1)
            if len(parent_parts) == 2:
                comment = _FIELD_COMMENTS.get(f"{parent_parts[0]}.*.{field}")
            if not comment:
                comment = _FIELD_COMMENTS.get(f"{parent}.*.{field}")
    return comment


def _add_field_comment(container: Any, field_path: str) -> None:
    """Add a TOML comment line above a field if one exists in _FIELD_COMMENTS."""
    comment = _resolve_field_comment(field_path)
    if comment:
        container.add(tomlkit.comment(comment))


def _add_table(
    doc: tomlkit.TOMLDocument,
    key: str,
    value: Any,
    comment: str | None = None,
) -> None:
    """Add a key/value pair to *doc*, inserting field-level comments."""
    if comment:
        for line in comment.split("\n"):
            doc.add(tomlkit.comment(line))

    if not isinstance(value, dict):
        _add_field_comment(doc, key)
        doc.add(key, value)
        return

    tbl = tomlkit.table()
    for k, v in value.items():
        if v is None:
            continue
        field_path = f"{key}.{k}"
        if isinstance(v, dict):
            sub = tomlkit.table()
            # Scalars first: tomlkit hoists a scalar above the sub-tables added
            # before it, and a note written above that scalar would not follow.
            ordered = sorted(v.items(), key=lambda kv: isinstance(kv[1], dict))
            for sk, sv in ordered:
                if sv is None:
                    continue
                sub_field_path = f"{field_path}.{sk}"
                for note in _FIELD_NOTES.get(sub_field_path, ()):
                    sub.add(tomlkit.comment(note))
                if isinstance(sv, dict):
                    inner = tomlkit.table()
                    for ik, iv in sv.items():
                        if iv is None:
                            continue
                        _add_field_comment(inner, f"{sub_field_path}.{ik}")
                        inner.add(ik, iv)
                    for example in _TABLE_EXAMPLES.get(sub_field_path, ()):
                        inner.add(tomlkit.comment(example))
                    inner_comment = _FIELD_COMMENTS.get(sub_field_path)
                    if inner_comment:
                        inner.comment(inner_comment)
                    sub.add(sk, inner)
                else:
                    # A bare scalar sharing a table with sub-tables (e.g.
                    # rules.coverage.uncredited_evidence alongside the
                    # per-dimension tables) gets hoisted above them by tomlkit,
                    # orphaning a standalone comment. Attach it inline so it
                    # stays with the value.
                    parent_has_tables = any(isinstance(x, dict) for x in v.values())
                    field_comment = _resolve_field_comment(sub_field_path)
                    if parent_has_tables and field_comment:
                        it = tomlkit.item(sv)
                        it.comment(field_comment)
                        sub.add(sk, it)
                    else:
                        _add_field_comment(sub, sub_field_path)
                        sub.add(sk, sv)
            sub_comment = _FIELD_COMMENTS.get(field_path)
            if sub_comment:
                sub.comment(sub_comment)
            tbl.add(k, sub)
        else:
            _add_field_comment(tbl, field_path)
            tbl.add(k, v)
    doc.add(key, tbl)


# Implements: REQ-d00209-A, REQ-d00209-B
def generate_config(
    project_type: str,
    associated_prefix: str | None = None,
    project_name: str | None = None,
) -> str:
    """Generate configuration file content from the ElspaisConfig schema.

    Walks the Pydantic model defaults and applies project-type-specific
    overrides to produce valid, schema-compliant TOML.

    Args:
        project_type: "core" or "associated"
        associated_prefix: Namespace prefix (required for associated projects)
        project_name: Project name override (defaults to cwd basename). The
            generated config always emits a non-empty [project].name so the
            load_config() boundary check accepts it.
    """
    from elspais import __version__
    from elspais.config import config_defaults

    defaults = config_defaults()

    # Derive a real project name (never empty -- load_config() rejects empty names).
    # NOTE: when called via the CLI, project_name is already set from
    # args.original_cwd (the user's invocation directory, not the git root
    # that cli.py chdir's to). This Path.cwd() fallback only fires for
    # direct callers (e.g. tests calling generate_config()/run() with no
    # original_cwd on args).
    if project_name is None or not project_name.strip():
        project_name = Path.cwd().name or "my-project"

    if project_type == "associated":
        if associated_prefix is None:
            associated_prefix = "XXX"
        overrides: dict[str, Any] = {
            "project": {
                "name": project_name,
                "namespace": associated_prefix,
            },
            "levels": {
                "prd": {
                    "rank": 1,
                    "letter": "p",
                    "display_name": "Product",
                    "implements": ["prd"],
                },
                "ops": {
                    "rank": 2,
                    "letter": "o",
                    "display_name": "Operations",
                    "implements": ["ops", "prd"],
                },
                "dev": {
                    "rank": 3,
                    "letter": "d",
                    "display_name": "Development",
                    "implements": ["dev", "ops", "prd"],
                },
            },
            "scanning": {
                "spec": {"directories": ["spec"]},
                "code": {"directories": ["src", "lib"]},
            },
            "rules": {
                "hierarchy": {
                    "cross_repo_implements": True,
                    "allow_structural_orphans": True,
                },
                "format": {
                    "require_hash": True,
                    "require_assertions": True,
                },
            },
        }
        sections = _ASSOCIATED_SECTIONS
        label = "Associated Repository"
        gen_by = f"elspais init --type associated (v{__version__})"
    else:
        # Start from _CORE_OVERRIDES but inject the derived project name so a
        # fresh `elspais init` produces a config that passes the load_config()
        # boundary check (which requires a non-empty [project].name).
        overrides = _deep_merge(_CORE_OVERRIDES, {"project": {"name": project_name}})
        sections = _CORE_SECTIONS
        label = "Main Repository"
        gen_by = f"elspais init (v{__version__})"

    data = _deep_merge(defaults, overrides)

    doc = tomlkit.document()
    doc.add(tomlkit.comment(f"elspais configuration - {label}"))
    doc.add(tomlkit.comment(f"Generated by: {gen_by}"))
    doc.add(tomlkit.comment(""))
    doc.add(
        tomlkit.comment("Tip: Create .elspais.local.toml alongside this file for developer-local")
    )
    doc.add(tomlkit.comment("overrides (e.g. associate paths). It is deep-merged and gitignored."))
    doc.add(tomlkit.nl())

    # Top-level scalars (field comments are looked up by _add_field_comment)
    _add_table(doc, "version", data["version"])
    _add_table(doc, "cli_ttl", data.get("cli_ttl", 30))
    _add_table(doc, "stats", data.get("stats", ""))
    doc.add(tomlkit.nl())

    for section in sections:
        if section not in data:
            continue
        comment = _FIELD_COMMENTS.get(section)
        _add_table(doc, section, data[section], comment)
        doc.add(tomlkit.nl())

    # Append a commented-out [[scanning.test.targets]] example block so users
    # see how to configure test-ingestion targets without activating them.
    # tomlkit.comment(text) prepends "# " automatically, so text must NOT
    # include a leading "#".
    _targets_example_lines = [
        "[[scanning.test.targets]] -- per-package test ingestion (opt-in)",
        "Uncomment and repeat for each package/suite.",
        "See: elspais docs test-targets",
        "",
        "A target writes into its own folder, <output_root>/<name>, read from",
        "ELSPAIS_TARGET_OUTPUT; `results` and `coverage` are relative to it.",
        "",
        "-- Flutter/Dart package example --",
        "[[scanning.test.targets]]",
        'name    = "app"',
        'cwd     = "app"',
        (
            'command = "flutter test'
            " --file-reporter=json:$ELSPAIS_TARGET_OUTPUT/machine.jsonl"
            ' --coverage --coverage-path=$ELSPAIS_TARGET_OUTPUT/lcov.info"'
        ),
        'reporter = "flutter-machine"',
        'results = "machine.jsonl"',
        'coverage = "lcov.info"',
        'coverage_format = "lcov"',
        'match   = "source"',
        'credit_coverage = "verified"',
        "# Tip: put {selection} where the test files go, skip **/.dart_tool",
        "#   in `inputs`, declare an environment probe such as",
        '#   { name = "flutter", command =',
        '#   "flutter --version --machine" }, and declare units, so a',
        "#   stale-only run executes only the test files whose imports",
        "#   changed: [scanning.test.targets.units]",
        '#   dependencies = { source = "imports:dart" }',
        "#   See: elspais docs test-targets (The imports:dart source)",
        "",
        "-- Package with a shared DB --",
        "--concurrency=1 serialises the test files inside this package.",
        "`resources` keeps every other target naming `db` from running beside it",
        "when [scanning.test] concurrency is above 1. Declare the resource in the",
        "[scanning.test.resources] table above first:",
        '  db = "The local Postgres instance the backend suites share"',
        "[[scanning.test.targets]]",
        'name    = "backend"',
        'cwd     = "backend"',
        (
            'command = "flutter test'
            " --file-reporter=json:$ELSPAIS_TARGET_OUTPUT/machine.jsonl"
            ' --coverage --concurrency=1 --coverage-path=$ELSPAIS_TARGET_OUTPUT/lcov.info"'
        ),
        'reporter = "flutter-machine"',
        'results = "machine.jsonl"',
        'coverage = "lcov.info"',
        'coverage_format = "lcov"',
        'match   = "source"',
        'credit_coverage = "verified"',
        'resources = ["db"]',
        "",
        "-- Python/pytest example --",
        "[[scanning.test.targets]]",
        'name    = "unit"',
        (
            'command = "pytest tests/ --json-report'
            ' --json-report-file=$ELSPAIS_TARGET_OUTPUT/pytest.json"'
        ),
        'reporter = "pytest-json"',
        'results = "pytest.json"',
        "# The toolchain and packages are inputs too: a change to what a probe",
        "#   prints makes the results stale. Each probe runs in cwd.",
        "environment_probes = [",
        '  { name = "python", command = "python --version" },',
        '  { name = "packages", command = "python -m pip freeze" },',
        "]",
        "# Tip: declare units, and put {selection} where the test files go, so",
        "#   a stale-only run executes only the test files whose dependencies",
        "#   changed: [scanning.test.targets.units]",
        '#   dependencies = { source = "declared" }',
        "#   See: elspais docs test-targets (Running part of a target)",
        "# Tip: a relative path in results is read from the repository root, and",
        "#   one in coverage from cwd. A target whose runner writes otherwise says",
        '#   so: results_origin = "working-directory" | coverage_origin =',
        '#   "repository-root". See: elspais docs test-targets (Path Origins)',
        "",
        "-- Test files that report only through the command's exit status --",
        "The exit status is the result of each test file under cwd; a citation",
        "in such a file that binds to no test binds to the file.",
        "[[scanning.test.targets]]",
        'name         = "scripts"',
        'cwd          = "tests/scripts"',
        'command      = "python check_layout.py"',
        "file_results = true",
        "",
        "-- Playwright/JUnit example (feeds journey + step UAT coverage) --",
        "[[scanning.test.targets]]",
        'name     = "e2e"',
        'reporter = "junit"',
        'results  = "test-results/junit.xml"',
        'match    = "aggregate"',
        '# Tip: for per-spec (not whole-suite) binding use match = "source";',
        "#   requires a per-<testcase> file= attribute in the JUnit XML and the",
        "#   specs scanned as TEST nodes. See: elspais docs test-targets",
        "# Tip: add skip_dirs to [scanning.spec] if journeys share the spec/ dir:",
        "#   [scanning.spec]",
        '#   skip_dirs = ["**/user-journeys"]  # or "spec/user-journeys" for that one',
    ]
    for line in _targets_example_lines:
        doc.add(tomlkit.comment(line))

    # Append a commented-out [statuses.<Name>] example so users see how to set
    # per-status metadata (color, expects_implementation) without activating it.
    _statuses_example_lines = [
        "",
        "[statuses.<Name>] -- optional per-status metadata (opt-in)",
        "expects_implementation gates the Implemented badge/rollup for reqs with",
        "this status. Unset = derive from role (active-role -> true, else false).",
        "  true  -> absent implementation is a red gap, counted in %-implemented",
        "  false -> absent implementation is neutral grey, excluded from the aggregate",
        "A surgical alternative to reassigning a status into the `active` role",
        "(which also changes color, sort order, analysis inclusion, and visibility).",
        "",
        "[statuses.Draft]",
        "expects_implementation = true   # Draft reqs are expected to be built",
    ]
    for line in _statuses_example_lines:
        doc.add(tomlkit.comment(line))

    return tomlkit.dumps(doc)
