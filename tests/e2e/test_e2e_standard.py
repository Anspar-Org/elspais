# Verifies: REQ-p00002, REQ-p00003, REQ-p00004, REQ-p00060
#            REQ-d00074-A+B+C+D, REQ-d00080, REQ-d00085-A,
#            REQ-o00062-I+J+K, REQ-d00131-L
"""Standard workhorse e2e tests — module-scoped fixture with daemon acceleration.

Tests standard 3-tier hierarchy (REQ-p/o/d), uppercase assertions,
terms config with default severities, against a single shared project.

Groups:
  1. Read-only CLI tests (health, summary, trace, analysis, graph, config show, terms)
  2. Read-only MCP tests (search, hierarchy, subtree, coverage)
  3. Incremental CLI mutations (fix, config set, edit, changed)
  4. Incremental MCP mutations (add, rename, save, undo)
"""

from __future__ import annotations

import json
import re
import shutil

import pytest

from .conftest import (
    ensure_fixture_daemon,
    load_fixture,
    run_elspais,
)
from .helpers import resolve_elspais, trace_rows

pytestmark = [
    pytest.mark.e2e,
    pytest.mark.skipif(
        resolve_elspais() is None,
        reason="elspais CLI not found on PATH",
    ),
]


# ---------------------------------------------------------------------------
# Module-scoped fixtures
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def project(tmp_path_factory):
    """Copy e2e-standard fixture to /tmp, init git, start daemon."""
    root = tmp_path_factory.mktemp("e2e_standard")
    load_fixture("e2e-standard", root)
    ensure_fixture_daemon(root)
    return root


@pytest.fixture(scope="module")
def mcp_server(project):
    """Start an MCP server for the project, shared across all MCP tests."""
    pytest.importorskip("mcp")
    from .helpers import start_mcp, stop_mcp

    proc = start_mcp(project)
    yield proc
    stop_mcp(proc)


# ---------------------------------------------------------------------------
# Optimistic-concurrency helpers (REQ-o00062): every mutate_* call needs the
# target's version token from a prior read, and every history-level operation
# (undo/save/forced refresh) needs the mutation-log tip.
# ---------------------------------------------------------------------------


def _version_of(mcp_server, node_id: str) -> str:
    """Current version token for node_id (sub-nodes resolve to their owner)."""
    from .helpers import mcp_call

    versions = mcp_call(mcp_server, "get_versions", {"node_ids": [node_id]})
    assert node_id in versions, f"get_versions omitted {node_id}: {versions}"
    return versions[node_id]


def _log_tip(mcp_server) -> str:
    """The mutation-log tip (id of the newest pending entry), or '' if none."""
    from .helpers import mcp_call

    log = mcp_call(mcp_server, "get_mutation_log", {"limit": 1})
    return log.get("current_tip", "")


def _undo(mcp_server) -> dict:
    """Undo the last mutation, threading the current mutation-log tip."""
    from .helpers import mcp_call

    result = mcp_call(mcp_server, "undo_last_mutation", {"if_mutation_id": _log_tip(mcp_server)})
    assert isinstance(result, dict)
    assert not result.get("code"), f"undo rejected: {result}"
    return result


# ===================================================================
# Group 1: Read-only CLI tests
# ===================================================================


class TestHealthPasses:
    """Health command passes on the standard project."""

    def test_health_lenient(self, project):
        result = run_elspais("checks", "--lenient", cwd=project)
        assert result.returncode == 0, f"health failed: {result.stderr}"

    def test_health_json_structure(self, project):
        result = run_elspais("checks", "--format", "json", "--lenient", cwd=project)
        assert result.returncode == 0
        data = json.loads(result.stdout)
        assert isinstance(data, (dict, list))

    def test_health_text_contains_sections(self, project):
        result = run_elspais("checks", "--lenient", cwd=project)
        assert result.returncode == 0
        assert "CONFIG" in result.stdout or "SPEC" in result.stdout


class TestHealthCheckNames:
    """Health JSON output includes correct check names."""

    def test_new_check_names_present(self, project):
        result = run_elspais("checks", "--format", "json", "--lenient", cwd=project)
        assert result.returncode == 0
        data = json.loads(result.stdout)
        check_names = {c["name"] for c in data.get("checks", [])}
        for name in (
            "spec.structural_orphans",
            "references.unknown_requirement",
            "tests.uncited_file",
            "code.uncited_file",
        ):
            assert name in check_names, f"Expected check '{name}' not found in {check_names}"

    def test_old_check_names_absent(self, project):
        result = run_elspais("checks", "--format", "json", "--lenient", cwd=project)
        assert result.returncode == 0
        data = json.loads(result.stdout)
        check_names = {c["name"] for c in data.get("checks", [])}
        for name in (
            "spec.orphans",
            "tests.references_resolve",
            "code.references_resolve",
            "spec.unresolved_references",
            "spec.unclaimed_references",
        ):
            assert name not in check_names, f"Old check name '{name}' should not be present"


class TestHealthFormats:
    """Health output in various formats."""

    def test_health_sarif(self, project):
        result = run_elspais("checks", "--format", "sarif", "--lenient", cwd=project)
        assert result.returncode == 0
        data = json.loads(result.stdout)
        assert isinstance(data, dict)
        assert "$schema" in data or "runs" in data or "version" in data

    def test_health_junit(self, project):
        result = run_elspais("checks", "--format", "junit", "--lenient", cwd=project)
        assert result.returncode == 0
        assert "<?xml" in result.stdout or "<testsuites" in result.stdout

    def test_health_markdown(self, project):
        result = run_elspais("checks", "--format", "markdown", "--lenient", cwd=project)
        assert result.returncode == 0
        assert len(result.stdout.strip()) > 0


class TestHealthScopeFlags:
    """Health command with --spec, --code-checks, --tests scope flags."""

    def test_health_spec_only(self, project):
        result = run_elspais("checks", "--spec", "--lenient", cwd=project)
        assert result.returncode == 0

    # Verifies: REQ-d00285-G
    def test_health_code_only(self, project):
        """The code-check scope flag is `--code-checks`; `--code` names a code."""
        result = run_elspais("checks", "--code-checks", "--lenient", cwd=project)
        assert result.returncode == 0

    def test_health_tests_only(self, project):
        result = run_elspais("checks", "--tests", "--lenient", cwd=project)
        assert result.returncode == 0

    # Verifies: REQ-d00285-A+B
    def test_verbose_checks_names_the_findings_and_their_remedies(self, project):
        """`-v checks` renders each failing check's findings, not just a count."""
        terse = run_elspais("checks", "--lenient", cwd=project)
        verbose = run_elspais("-v", "checks", "--lenient", cwd=project)

        assert verbose.returncode == 0
        assert len(verbose.stdout) > len(terse.stdout), (
            "the report promises detail under -v; it must render more than the terse one"
        )
        assert "remedy:" in verbose.stdout

    # Verifies: REQ-d00285-G
    def test_a_narrowed_report_says_what_it_withheld(self, project):
        result = run_elspais("checks", "--category", "spec", "--lenient", cwd=project)
        assert result.returncode == 0
        assert "Filtered by --category spec" in result.stdout
        shown, total = re.search(r"showing (\d+) of (\d+) checks", result.stdout).groups()
        assert int(shown) < int(total), "a narrowing that withheld nothing would not be one"
        assert "CODE" not in result.stdout, "only the named category is rendered"

    # Verifies: REQ-d00285-G
    def test_a_category_outside_the_vocabulary_is_refused(self, project):
        result = run_elspais("checks", "--category", "nonsuch", "--lenient", cwd=project)
        assert result.returncode == 2
        assert "--category nonsuch" in result.stderr

    def test_health_terms_only(self, project):
        result = run_elspais("checks", "--terms", "--lenient", "--format", "json", cwd=project)
        assert result.returncode == 0
        data = json.loads(result.stdout)
        categories = {c["category"] for c in data["checks"]}
        assert categories == {"terms"}, (
            f"--terms should produce only terms-category checks, got {categories}"
        )


class TestSummaryCounts:
    """Summary groups requirements by level and accounts for every one.

    The fixture holds 12 requirements on disk. REQ-p99999 sits under the
    skipped ``drafts/`` directory, so the report is over the other 11: 8 carry
    Active, the one status this project gives the active role, and 3 carry
    Draft or Deprecated, whose roles do not expect implementation.
    """

    # Verifies: REQ-d00086-A, REQ-d00281-A, REQ-d00281-B, REQ-d00291-E+F+I
    def test_level_groups_account_for_every_reported_requirement(self, project):
        """Every level the reported requirements carry forms one group, and the
        groups plus the status disclosure account for all 11 of them."""
        result = run_elspais("summary", "--format", "json", cwd=project)
        assert result.returncode == 0, f"summary failed: {result.stderr}"
        data = json.loads(result.stdout)

        # REQ-d00281-A: each of the three levels the requirements carry is a
        # group; REQ-d00086-A: the counts this project's levels produce.
        groups = {lv["level"]: lv["requirements"] for lv in data["levels"]}
        assert groups == {"PRD": 3, "OPS": 2, "DEV": 3}

        # REQ-d00291-E+F+I: Draft and Deprecated carry roles that do not expect
        # implementation, so they are not counted -- and the report names them
        # rather than letting them disappear from the arithmetic.
        assert data["excluded"] == {"Draft": 2, "Deprecated": 1}

        # REQ-d00281-B: exactly one group per reported requirement. The 8
        # counted plus the 3 the coverage gate withheld are the 11 the report
        # is over, so nothing is counted twice and nothing is lost.
        trace = run_elspais("trace", "--format", "json", cwd=project)
        assert trace.returncode == 0
        reported = len(trace_rows(trace.stdout))
        assert reported == 11
        assert sum(groups.values()) + sum(data["excluded"].values()) == reported


class TestSummaryFormats:
    """Summary in text, markdown, csv, json formats."""

    def test_summary_text(self, project):
        result = run_elspais("summary", "--format", "text", cwd=project)
        assert result.returncode == 0
        assert len(result.stdout.strip()) > 0

    def test_summary_csv(self, project):
        result = run_elspais("summary", "--format", "csv", cwd=project)
        assert result.returncode == 0
        lines = result.stdout.strip().split("\n")
        assert len(lines) >= 1

    def test_summary_markdown(self, project):
        result = run_elspais("summary", "--format", "markdown", cwd=project)
        assert result.returncode == 0
        assert len(result.stdout.strip()) > 0


class TestSummaryStatusFilter:
    """Summary --status scopes which requirements the report emits.

    The fixture holds 11 requirements: 8 Active, 2 Draft, 1 Deprecated. Only
    Active expects implementation, so it alone is counted for coverage. That
    fence between emission and measurement is what these two tests separate.
    """

    # Verifies: REQ-p00084-B, REQ-p00084-E
    def test_status_scope_active_narrows_emission_and_still_counts(self, project):
        """An Active scope emits only Active requirements and counts them all."""
        result = run_elspais("summary", "--format", "json", "--status", "Active", cwd=project)
        assert result.returncode == 0
        data = json.loads(result.stdout)

        # REQ-p00084-B/D: the scope is honoured and discloses itself.
        disclosure = " ".join(data["scope"])
        assert "status Active" in disclosure
        assert "8 of 11" in disclosure

        # The Draft and Deprecated requirements were not emitted at all, so
        # they cannot appear as excluded-from-coverage. An unscoped report
        # emits them and does report them there (asserted below).
        assert data["excluded"] == {}

        scoped_totals = {lv["level"]: lv["requirements"] for lv in data["levels"]}
        assert sum(scoped_totals.values()) == 8

        # REQ-p00084-E: the coverage figures for an emitted requirement are
        # what an unscoped report states for it — scoping changes emission,
        # never measurement.
        unscoped = run_elspais("summary", "--format", "json", cwd=project)
        assert unscoped.returncode == 0
        unscoped_data = json.loads(unscoped.stdout)
        assert unscoped_data["scope"] == []
        assert unscoped_data["excluded"] == {"Draft": 2, "Deprecated": 1}
        assert {lv["level"]: lv["requirements"] for lv in unscoped_data["levels"]} == scoped_totals

    # Verifies: REQ-p00084-B, REQ-p00084-E
    def test_status_scope_draft_emits_requirements_that_are_not_counted(self, project):
        """A Draft scope selects requirements whose status keeps them uncounted."""
        result = run_elspais("summary", "--format", "json", "--status", "Draft", cwd=project)
        assert result.returncode == 0
        data = json.loads(result.stdout)

        # REQ-p00084-B/D: the two Draft requirements were selected and emitted.
        disclosure = " ".join(data["scope"])
        assert "status Draft" in disclosure
        assert "2 of 11" in disclosure
        assert data["excluded"] == {"Draft": 2}

        # REQ-p00084-E: Draft carries the provisional role, so those emitted
        # requirements are outside the coverage measurement — exactly as they
        # are in an unscoped report. Emission selected them; measurement did
        # not, and the scope did not move that line.
        assert sum(lv["requirements"] for lv in data["levels"]) == 0


class TestTraceOutput:
    """Trace command output."""

    def test_trace_json(self, project):
        result = run_elspais("trace", "--format", "json", cwd=project)
        assert result.returncode == 0
        data = trace_rows(result.stdout)
        assert len(data) == 11

    def test_trace_csv(self, project):
        result = run_elspais("trace", "--format", "csv", cwd=project)
        assert result.returncode == 0
        lines = result.stdout.strip().split("\n")
        assert len(lines) >= 2  # header + data rows

    def test_trace_text(self, project):
        result = run_elspais("trace", "--format", "text", cwd=project)
        assert result.returncode == 0
        assert "REQ-p00001" in result.stdout

    def test_trace_markdown(self, project):
        result = run_elspais("trace", "--format", "markdown", cwd=project)
        assert result.returncode == 0
        assert "REQ-p00001" in result.stdout


class TestTraceOptions:
    """Trace with various flags."""

    def test_trace_assertions(self, project):
        result = run_elspais("trace", "--format", "json", "--assertions", cwd=project)
        assert result.returncode == 0
        data = trace_rows(result.stdout)
        output_str = json.dumps(data)
        assert "REQ-p00001" in output_str

    # Verifies: REQ-d00084-C
    def test_trace_body(self, project):
        result = run_elspais("trace", "--format", "json", "--body", cwd=project)
        assert result.returncode == 0
        data = trace_rows(result.stdout)
        # Asked for the bodies, so the rows must actually carry one.
        assert data and all("body" in row for row in data)
        assert any(row["body"].strip() for row in data), "every body is empty"
        # The body is the requirement's own text, as written in its spec file.
        auth = next(row for row in data if row["id"] == "REQ-p00001")
        assert "The system SHALL enforce password policies." in auth["body"]

    def test_trace_output_to_file(self, project, tmp_path):
        out = tmp_path / "trace-output.json"
        result = run_elspais(
            "trace",
            "--format",
            "json",
            "--output",
            str(out),
            cwd=project,
        )
        assert result.returncode == 0
        candidates = [out, out.with_suffix(".json")]
        found = [p for p in candidates if p.exists()]
        assert found, f"No output file found: {candidates}"
        # The artifact on disk states the same document the terminal states,
        # so its rows are read the same way.
        data = trace_rows(found[0].read_text())
        assert data, "the report written to the file states no rows"


class TestTracePresets:
    """Trace --preset minimal/standard/full."""

    def test_preset_minimal(self, project):
        result = run_elspais("trace", "--preset", "minimal", cwd=project)
        assert result.returncode == 0

    def test_preset_standard(self, project):
        result = run_elspais("trace", "--preset", "standard", cwd=project)
        assert result.returncode == 0

    def test_preset_full(self, project):
        result = run_elspais("trace", "--preset", "full", cwd=project)
        assert result.returncode == 0


class TestAnalysisCommand:
    """Analysis command with various options."""

    def test_analysis_table(self, project):
        result = run_elspais("analysis", "--format", "table", cwd=project)
        assert result.returncode == 0
        assert len(result.stdout.strip()) > 0

    def test_analysis_json(self, project):
        result = run_elspais("analysis", "--format", "json", cwd=project)
        assert result.returncode == 0
        data = json.loads(result.stdout)
        assert isinstance(data, (list, dict))

    def test_analysis_top_n(self, project):
        result = run_elspais("analysis", "-n", "2", "--format", "json", cwd=project)
        assert result.returncode == 0
        data = json.loads(result.stdout)
        if isinstance(data, list):
            assert len(data) <= 2

    def test_analysis_show_foundations(self, project):
        result = run_elspais(
            "analysis",
            "--show",
            "foundations",
            "--format",
            "json",
            cwd=project,
        )
        assert result.returncode == 0

    def test_analysis_level_filter(self, project):
        result = run_elspais(
            "analysis",
            "--level",
            "dev",
            "--format",
            "json",
            cwd=project,
        )
        assert result.returncode == 0


class TestGraphExport:
    """Graph command exports JSON."""

    def test_graph_json(self, project):
        result = run_elspais("graph", cwd=project)
        assert result.returncode == 0
        data = json.loads(result.stdout)
        assert isinstance(data, (list, dict))


class TestConfigShow:
    """Config show variants."""

    def test_config_show_default(self, project):
        result = run_elspais("config", "show", cwd=project)
        assert result.returncode == 0
        assert "e2e-standard" in result.stdout or "project" in result.stdout.lower()

    def test_config_show_json(self, project):
        result = run_elspais("config", "show", "--format", "json", cwd=project)
        assert result.returncode == 0
        data = json.loads(result.stdout)
        assert isinstance(data, dict)

    def test_config_show_section_project(self, project):
        result = run_elspais("config", "show", "--section", "project", cwd=project)
        assert result.returncode == 0
        assert "e2e-standard" in result.stdout

    def test_config_show_section_rules(self, project):
        result = run_elspais("config", "show", "--section", "rules", cwd=project)
        assert result.returncode == 0

    def test_config_get_project_name(self, project):
        result = run_elspais("config", "get", "project.name", cwd=project)
        assert result.returncode == 0
        assert "e2e-standard" in result.stdout

    def test_config_path(self, project):
        result = run_elspais("config", "path", cwd=project)
        assert result.returncode == 0
        assert ".elspais.toml" in result.stdout


class TestDoctorAndVersion:
    """Doctor and version commands."""

    def test_doctor_passes(self, project):
        result = run_elspais("doctor", cwd=project)
        assert result.returncode == 0

    def test_doctor_json(self, project):
        result = run_elspais("doctor", "--format", "json", cwd=project)
        assert result.returncode == 0
        data = json.loads(result.stdout)
        assert isinstance(data, (dict, list))


class TestIdempotency:
    """Running same command twice produces identical results."""

    def test_health_idempotent(self, project):
        # Use --spec-dir to bypass daemon caching (daemon graph build
        # canonicalizes terms in-memory, causing non-deterministic counts)
        spec_dir = str(project / "spec")
        r1 = run_elspais(
            "checks", "--spec-dir", spec_dir, "--format", "json", "--lenient", cwd=project
        )
        r2 = run_elspais(
            "checks", "--spec-dir", spec_dir, "--format", "json", "--lenient", cwd=project
        )
        assert r1.returncode == r2.returncode
        assert r1.stdout == r2.stdout

    def test_summary_idempotent(self, project):
        r1 = run_elspais("summary", "--format", "json", cwd=project)
        r2 = run_elspais("summary", "--format", "json", cwd=project)
        assert r1.stdout == r2.stdout


class TestCrossCommandConsistency:
    """Health, trace, and summary report consistent requirement counts."""

    def test_counts_consistent(self, project):
        summary = run_elspais("summary", "--format", "json", cwd=project)
        assert summary.returncode == 0
        summary_data = json.loads(summary.stdout)
        summary_total = sum(lv["requirements"] for lv in summary_data["levels"])

        trace = run_elspais("trace", "--format", "json", cwd=project)
        assert trace.returncode == 0
        trace_data = trace_rows(trace.stdout)
        trace_total = len(trace_data)

        # Summary defaults to Active only (8), trace shows all (11)
        # Both should be internally consistent
        assert summary_total == 8, f"Summary expected 8, got {summary_total}"
        assert trace_total == 11, f"Trace expected 11, got {trace_total}"


class TestSkipFiles:
    """Scanning exclusions keep content out of the report."""

    # Verifies: REQ-d00281-B
    def test_skip_files_contribute_no_requirement(self, project):
        """The report's requirement set is exactly what the requirement-bearing
        spec files declare -- the two ``skip_files`` entries add nothing.

        ``skip_files = ["INDEX.md", "NOTES.md"]`` and both files hold only a
        heading, so removing the setting changes no observable output (measured:
        ``checks --format json`` and ``trace --format json`` are identical
        either way). This assertion therefore does not discriminate
        ``skip_files`` itself; it pins the requirement set, which a leak from
        any excluded file or directory would break.
        """
        checks = run_elspais("checks", "--format", "json", "--lenient", cwd=project)
        assert checks.returncode == 0, f"checks failed: {checks.stderr}"

        trace = run_elspais("trace", "--format", "json", cwd=project)
        assert trace.returncode == 0
        assert {r["id"] for r in trace_rows(trace.stdout)} == {
            "REQ-p00001",
            "REQ-p00002",
            "REQ-p00003",
            "REQ-p00004",
            "REQ-p00005",
            "REQ-o00001",
            "REQ-o00002",
            "REQ-d00001",
            "REQ-d00002",
            "REQ-d00003",
            "REQ-d00299",
        }

    # Verifies: REQ-d00212-Q, REQ-d00281-B
    def test_skip_dirs_excludes_the_requirement_beneath_them(self, project):
        """``skip_dirs = ["spec/drafts"]`` keeps spec/drafts/wip-ideas.md unscanned,
        so REQ-p99999 is in no part of the report.

        The counted total cannot show this. REQ-p99999 carries Draft, which the
        coverage gate withholds anyway, so that total is 8 whether or not the
        directory is skipped -- measured by dropping ``skip_dirs``, which moved
        the reported set from 11 to 12 and the Draft disclosure from 2 to 3
        while leaving the total at 8. Those two are the probes.
        """
        trace = run_elspais("trace", "--format", "json", cwd=project)
        assert trace.returncode == 0
        ids = {r["id"] for r in trace_rows(trace.stdout)}
        assert "REQ-p99999" not in ids, "a requirement under drafts/ reached the report"
        assert len(ids) == 11

        summary = run_elspais("summary", "--format", "json", cwd=project)
        assert summary.returncode == 0
        data = json.loads(summary.stdout)
        # A leaked REQ-p99999 would show here as a third Draft.
        assert data["excluded"] == {"Draft": 2, "Deprecated": 1}
        assert sum(lv["requirements"] for lv in data["levels"]) == 8


class TestManyAssertions:
    """Requirement with 26 assertions A-Z."""

    def test_26_assertions_health(self, project):
        """REQ-p00005 has 26 assertions and should pass health."""
        result = run_elspais("checks", "--lenient", cwd=project)
        assert result.returncode == 0


class TestDeepHierarchy:
    """PRD -> OPS -> DEV -> DEV(refines) chain."""

    def test_trace_includes_refines(self, project):
        result = run_elspais("trace", "--format", "json", cwd=project)
        assert result.returncode == 0
        data = trace_rows(result.stdout)
        ids = {r["id"] for r in data}
        assert "REQ-d00003" in ids, "Refining requirement should appear in trace"


class TestRefinesRelationship:
    """Refines: creates a refinement relationship."""

    def test_refines_in_trace(self, project):
        result = run_elspais("trace", "--format", "json", cwd=project)
        assert result.returncode == 0
        assert "REQ-d00001" in result.stdout
        assert "REQ-d00003" in result.stdout


class TestDraftStatus:
    """Draft requirements are present in trace."""

    def test_draft_in_trace(self, project):
        result = run_elspais("trace", "--format", "json", cwd=project)
        assert result.returncode == 0
        data = trace_rows(result.stdout)
        ids = {r["id"] for r in data}
        assert "REQ-p00003" in ids


class TestMultipleSpecFilesPerLevel:
    """Multiple spec files per level are scanned correctly."""

    def test_all_files_counted(self, project):
        result = run_elspais("summary", "--format", "json", cwd=project)
        data = json.loads(result.stdout)
        levels = {lv["level"].lower(): lv["requirements"] for lv in data["levels"]}
        # Active only: 3 PRD (p00003=Draft, p00004=Deprecated excluded)
        assert levels.get("prd", 0) == 3
        assert levels.get("dev", 0) == 3


class TestCodeRefsAndTesting:
    """Code and test file references are detected."""

    def test_health_passes_with_code_refs(self, project):
        result = run_elspais("checks", "--lenient", cwd=project)
        assert result.returncode == 0

    def test_health_json_shows_code_refs(self, project):
        result = run_elspais("checks", "--format", "json", "--lenient", cwd=project)
        assert result.returncode == 0
        assert "REQ-d00001" in result.stdout


class TestMultiAssertionSyntax:
    """Multi-assertion compact syntax (A+B) in code references."""

    def test_multi_assertion_code_reference(self, project):
        """src/auth_multi.py uses REQ-d00001-A+B syntax."""
        result = run_elspais("checks", "--lenient", cwd=project)
        assert result.returncode == 0


class TestHealthOutputToFile:
    """Health --output writes to file."""

    def test_output_to_file(self, project, tmp_path):
        out_file = tmp_path / "health-output.json"
        result = run_elspais(
            "checks",
            "--format",
            "json",
            "--lenient",
            "--output",
            str(out_file),
            cwd=project,
        )
        if result.returncode == 0 and out_file.exists():
            content = out_file.read_text()
            data = json.loads(content)
            assert isinstance(data, (dict, list))


# ===================================================================
# Group 1b: Read-only CLI term tests
# ===================================================================


class TestTermHealthChecks:
    """Term health checks appear in checks output."""

    def test_term_check_names_in_json(self, project):
        result = run_elspais("checks", "--format", "json", "--lenient", cwd=project)
        assert result.returncode == 0
        data = json.loads(result.stdout)
        check_names = {c["name"] for c in data.get("checks", [])}
        for name in (
            "terms.duplicates",
            "terms.undefined",
            "terms.unmarked",
            "terms.unused",
            "terms.bad_definition",
            "terms.collection_empty",
        ):
            assert name in check_names, f"Expected check '{name}' not found in {check_names}"


class TestGlossaryCommand:
    """elspais glossary generates output."""

    def test_glossary_markdown(self, project):
        result = run_elspais("glossary", cwd=project)
        assert result.returncode == 0
        assert "Authentication" in result.stdout

    def test_glossary_json(self, project):
        result = run_elspais("glossary", "--format", "json", cwd=project)
        assert result.returncode == 0
        data = json.loads(result.stdout)
        assert isinstance(data, (dict, list))


class TestTermIndexCommand:
    """elspais term-index generates output."""

    def test_term_index_markdown(self, project):
        result = run_elspais("term-index", cwd=project)
        assert result.returncode == 0

    def test_term_index_json(self, project):
        result = run_elspais("term-index", "--format", "json", cwd=project)
        assert result.returncode == 0
        data = json.loads(result.stdout)
        assert isinstance(data, (dict, list))


class TestHealthSARIF:
    """Health SARIF output format."""

    def test_health_sarif(self, project):
        result = run_elspais("checks", "--format", "sarif", "--lenient", cwd=project)
        assert result.returncode == 0
        data = json.loads(result.stdout)
        assert isinstance(data, dict)
        assert "$schema" in data or "runs" in data or "version" in data


class TestHealthJUnit:
    """Health JUnit output format."""

    def test_health_junit(self, project):
        result = run_elspais("checks", "--format", "junit", "--lenient", cwd=project)
        assert result.returncode == 0
        assert "<?xml" in result.stdout or "<testsuites" in result.stdout


class TestHealthMarkdown:
    """Health markdown output format."""

    def test_health_markdown(self, project):
        result = run_elspais("checks", "--format", "markdown", "--lenient", cwd=project)
        assert result.returncode == 0
        assert len(result.stdout.strip()) > 0


# ===================================================================
# Group 2: MCP query tests (read-only, use shared mcp_server)
# ===================================================================


class TestMCPSearchAndNavigation:
    """MCP search, get_requirement, get_hierarchy."""

    def test_search_finds_requirements(self, project, mcp_server):
        from .helpers import mcp_call_all

        results = mcp_call_all(mcp_server, "search", {"query": "Auth"})
        assert len(results) >= 1
        assert any("Auth" in str(r) for r in results)

    def test_search_empty_returns_nothing(self, project, mcp_server):
        from .helpers import mcp_call_all

        results = mcp_call_all(mcp_server, "search", {"query": "zzz_nonexistent_xyz"})
        assert len(results) == 0

    def test_get_requirement_returns_details(self, project, mcp_server):
        from .helpers import mcp_call

        result = mcp_call(mcp_server, "get_requirement", {"req_id": "REQ-p00001"})
        assert result["id"] == "REQ-p00001"
        assert "User Authentication" in result.get("title", "")
        assert len(result.get("assertions", [])) >= 3

    def test_get_requirement_not_found(self, project, mcp_server):
        from .helpers import mcp_call

        result = mcp_call(mcp_server, "get_requirement", {"req_id": "REQ-zzz99"})
        assert result is None or result.get("error") or result.get("_error")

    def test_get_hierarchy(self, project, mcp_server):
        from .helpers import mcp_call

        result = mcp_call(mcp_server, "get_hierarchy", {"req_id": "REQ-d00001"})
        assert "ancestors" in result
        assert "children" in result
        ancestor_ids = [a.get("id", "") for a in result["ancestors"]]
        assert any("o00001" in aid for aid in ancestor_ids) or len(result["ancestors"]) > 0


class TestMCPProjectInfo:
    """MCP project summary, workspace info, graph status."""

    def test_project_summary(self, project, mcp_server):
        from .helpers import mcp_call

        result = mcp_call(mcp_server, "get_project_summary", {})
        assert isinstance(result, dict)
        assert "levels" in result or "total" in result or len(result) > 0

    def test_workspace_info(self, project, mcp_server):
        from .helpers import mcp_call

        result = mcp_call(mcp_server, "get_workspace_info", {"detail": "default"})
        assert isinstance(result, dict)

    def test_workspace_info_testing(self, project, mcp_server):
        from .helpers import mcp_call

        result = mcp_call(mcp_server, "get_workspace_info", {"detail": "testing"})
        assert isinstance(result, dict)

    def test_workspace_info_coverage(self, project, mcp_server):
        from .helpers import mcp_call

        result = mcp_call(mcp_server, "get_workspace_info", {"detail": "coverage"})
        assert isinstance(result, dict)

    def test_workspace_info_all(self, project, mcp_server):
        from .helpers import mcp_call

        result = mcp_call(mcp_server, "get_workspace_info", {"detail": "all"})
        assert isinstance(result, dict)

    def test_graph_status(self, project, mcp_server):
        from .helpers import mcp_call

        result = mcp_call(mcp_server, "get_graph_status", {})
        assert isinstance(result, dict)


class TestMCPSubtree:
    """MCP get_subtree in various formats."""

    def test_subtree_markdown(self, project, mcp_server):
        from .helpers import mcp_call

        result = mcp_call(
            mcp_server,
            "get_subtree",
            {"root_id": "REQ-p00001", "format": "markdown"},
        )
        result_str = str(result)
        assert "REQ-p00001" in result_str or "User Authentication" in result_str

    def test_subtree_flat(self, project, mcp_server):
        from .helpers import mcp_call

        result = mcp_call(
            mcp_server,
            "get_subtree",
            {"root_id": "REQ-p00001", "format": "flat"},
        )
        assert isinstance(result, dict)
        assert "nodes" in result or "edges" in result

    def test_subtree_nested(self, project, mcp_server):
        from .helpers import mcp_call

        result = mcp_call(
            mcp_server,
            "get_subtree",
            {"root_id": "REQ-p00001", "format": "nested"},
        )
        assert isinstance(result, dict)

    def test_subtree_depth_limited(self, project, mcp_server):
        from .helpers import mcp_call

        result = mcp_call(
            mcp_server,
            "get_subtree",
            {"root_id": "REQ-p00001", "depth": 1, "format": "flat"},
        )
        assert isinstance(result, dict)


class TestMCPCursors:
    """MCP cursor protocol for incremental iteration."""

    def test_cursor_search(self, project, mcp_server):
        from .helpers import mcp_call

        result = mcp_call(
            mcp_server,
            "open_cursor",
            {"query": "search", "params": {"query": "REQ"}, "batch_size": 1},
        )
        assert "total" in result
        assert result["total"] >= 3

        next_result = mcp_call(mcp_server, "cursor_next", {"count": 1})
        assert isinstance(next_result, dict)

        info = mcp_call(mcp_server, "cursor_info", {})
        assert "position" in info
        assert "remaining" in info

    def test_cursor_subtree(self, project, mcp_server):
        from .helpers import mcp_call

        result = mcp_call(
            mcp_server,
            "open_cursor",
            {"query": "subtree", "params": {"root_id": "REQ-p00001"}, "batch_size": 0},
        )
        assert "total" in result
        assert result["total"] >= 1


class TestMCPTestCoverage:
    """MCP test coverage tools."""

    def test_get_test_coverage(self, project, mcp_server):
        from .helpers import mcp_call

        result = mcp_call(mcp_server, "get_test_coverage", {"req_id": "REQ-d00001"})
        assert isinstance(result, dict)

    def test_uncovered_assertions(self, project, mcp_server):
        from .helpers import mcp_call

        result = mcp_call(mcp_server, "get_uncovered_assertions", {})
        assert isinstance(result, (list, dict))


class TestMCPScopedSearch:
    """MCP scoped_search and discover_requirements."""

    def test_scoped_search(self, project, mcp_server):
        from .helpers import mcp_call_all

        result = mcp_call_all(
            mcp_server,
            "scoped_search",
            {"query": "module", "scope_id": "REQ-p00001", "direction": "descendants"},
        )
        assert isinstance(result, list)

    def test_discover_requirements(self, project, mcp_server):
        from .helpers import mcp_call

        result = mcp_call(
            mcp_server,
            "discover_requirements",
            {"query": "auth", "scope_id": "REQ-p00001"},
        )
        assert isinstance(result, dict)


class TestMCPKeywordSearch:
    """MCP find_by_keywords and get_all_keywords."""

    def test_get_all_keywords(self, project, mcp_server):
        from .helpers import mcp_call

        result = mcp_call(mcp_server, "get_all_keywords", {})
        assert isinstance(result, (list, dict))

    def test_find_by_keywords(self, project, mcp_server):
        from .helpers import mcp_call_all

        result = mcp_call_all(
            mcp_server,
            "find_by_keywords",
            {"keywords": ["auth", "user"], "match_all": False},
        )
        assert isinstance(result, list)

    def test_find_assertions_by_keywords(self, project, mcp_server):
        from .helpers import mcp_call_all

        result = mcp_call_all(
            mcp_server,
            "find_assertions_by_keywords",
            {"keywords": ["email"], "match_all": True},
        )
        assert isinstance(result, list)


class TestMCPQueryNodes:
    """MCP query_nodes with various filters."""

    def test_query_by_kind(self, project, mcp_server):
        from .helpers import mcp_call

        result = mcp_call(mcp_server, "query_nodes", {"kind": "requirement"})
        assert result["count"] >= 10

    def test_query_by_level(self, project, mcp_server):
        from .helpers import mcp_call

        result = mcp_call(mcp_server, "query_nodes", {"level": "prd"})
        assert result["count"] >= 5

    def test_query_by_status(self, project, mcp_server):
        from .helpers import mcp_call

        result = mcp_call(mcp_server, "query_nodes", {"status": "Active"})
        assert result["count"] >= 1


class TestMCPGraphHealth:
    """MCP get_orphaned_nodes and get_unresolved_references."""

    def test_orphaned_nodes(self, project, mcp_server):
        from .helpers import mcp_call

        result = mcp_call(mcp_server, "get_orphaned_nodes", {})
        assert isinstance(result, (list, dict))

    def test_unresolved_references(self, project, mcp_server):
        from .helpers import mcp_call

        result = mcp_call(mcp_server, "get_unresolved_references", {})
        assert isinstance(result, (list, dict))


class TestMCPAgentInstructions:
    """MCP agent_instructions tool."""

    def test_agent_instructions(self, project, mcp_server):
        from .helpers import mcp_call

        result = mcp_call(mcp_server, "agent_instructions", {})
        assert isinstance(result, (dict, str))


class TestMCPRefreshGraph:
    """MCP refresh_graph rebuilds from files."""

    def test_refresh_stable(self, project, mcp_server):
        from .helpers import mcp_call

        result = mcp_call(mcp_server, "refresh_graph", {})
        assert isinstance(result, dict)
        assert not result.get("_error")

        summary = mcp_call(mcp_server, "get_project_summary", {})
        assert isinstance(summary, dict)


class TestMCPSuggestLinks:
    """MCP suggest_links for unlinked nodes."""

    def test_suggest_links(self, project, mcp_server):
        from .helpers import mcp_call

        result = mcp_call(mcp_server, "suggest_links", {})
        assert isinstance(result, (list, dict))


class TestMCPChangedRequirements:
    """MCP get_changed_requirements."""

    def test_no_changes(self, project, mcp_server):
        from .helpers import mcp_call

        result = mcp_call(mcp_server, "get_changed_requirements", {})
        assert isinstance(result, (list, dict))


# ===================================================================
# Group 3: CLI mutation tests (incremental, run on project directly)
# ===================================================================


@pytest.mark.incremental
class TestStandardCLIMutations:
    """Incremental CLI mutation tests — each builds on the prior state."""

    # Verifies: REQ-d00250-E
    def test_00_section_depth_dry_run_lists_violation(self, project):
        """fix --dry-run reports REQ-d00299 as needing section-depth canonicalization."""
        spec = project / "spec" / "prd-deprecated.md"
        content = spec.read_text()
        # Pre-fix: REQ-d00299 is at H2 with H2 Assertions (too shallow)
        assert "## REQ-d00299:" in content, "fixture missing REQ-d00299 H2 header"
        # The file should have two "## Assertions" lines: one for the H1 req (correct)
        # and one for the H2 req (too shallow)
        assert content.count("\n## Assertions") == 2, (
            "expected two ## Assertions headings in prd-deprecated.md "
            "(one correct, one too shallow)"
        )

        result = run_elspais("fix", "--dry-run", cwd=project)
        assert result.returncode == 0, f"fix --dry-run failed: {result.stderr}"
        assert "REQ-d00299" in result.stdout, (
            f"Expected REQ-d00299 in dry-run output.\nstdout: {result.stdout}"
        )
        assert "canonicalize section header depth" in result.stdout, (
            f"Expected 'canonicalize section header depth' in dry-run output.\n"
            f"stdout: {result.stdout}"
        )
        # Dry-run must not modify the file
        assert spec.read_text() == content, "Dry-run unexpectedly modified prd-deprecated.md"

    # Verifies: REQ-d00250-E
    def test_01_fix_corrects_wrong_hash(self, project):
        """Fix wrong hashes AND too-shallow section depth in prd-deprecated.md."""
        spec = project / "spec" / "prd-deprecated.md"
        content = spec.read_text()
        assert "XXXXXXXX" in content, "Pre-fix: expected XXXXXXXX placeholder hash"
        assert "## REQ-d00299:" in content, "Pre-fix: expected REQ-d00299 H2 header"
        assert content.count("\n## Assertions") == 2, (
            "Pre-fix: expected two ## Assertions (one correct at H1 req, one too-shallow at H2 req)"
        )

        result = run_elspais("fix", cwd=project)
        assert result.returncode == 0, f"fix failed: {result.stderr}"

        content = spec.read_text()
        assert "XXXXXXXX" not in content, "Hash was not corrected by fix"
        match = re.search(r"\*\*Hash\*\*:\s*([0-9a-f]{8})", content)
        assert match, "No valid hash found after fix"
        # Section depth canonicalized: REQ-d00299's ## Assertions -> ### Assertions
        # (canonical depth = H2 req.heading_level + 1 = 3)
        assert "### Assertions" in content, (
            "Expected '### Assertions' after fix (section depth canonicalization for REQ-d00299).\n"
            f"Content:\n{content}"
        )

    def test_02_fix_idempotent(self, project):
        """Running fix again should not change anything."""
        import os
        import subprocess

        env = {
            **os.environ,
            "GIT_AUTHOR_NAME": "test",
            "GIT_AUTHOR_EMAIL": "t@t",
            "GIT_COMMITTER_NAME": "test",
            "GIT_COMMITTER_EMAIL": "t@t",
        }
        subprocess.run(["git", "add", "."], cwd=project, capture_output=True, env=env)
        subprocess.run(
            ["git", "commit", "-m", "after-fix"], cwd=project, capture_output=True, env=env
        )

        spec = project / "spec" / "prd-core.md"
        content1 = spec.read_text()

        run_elspais("fix", cwd=project)
        content2 = spec.read_text()

        assert content1 == content2, "Second fix changed the file"

    def test_03_fix_specific_id(self, project):
        """Fix command targeting a specific requirement ID (already fixed, should be no-op)."""
        result = run_elspais("fix", "REQ-p00004", cwd=project)
        assert result.returncode == 0

        content = (project / "spec" / "prd-deprecated.md").read_text()
        hashes = re.findall(r"\*\*Hash\*\*:\s*(\S+)", content)
        assert len(hashes) >= 1
        assert hashes[0] != "XXXXXXXX"

    def test_04_fix_dry_run_does_not_modify(self, project):
        """Dry run should not change files."""
        spec = project / "spec" / "prd-core.md"
        content_before = spec.read_text()

        result = run_elspais("fix", "--dry-run", cwd=project)
        assert result.returncode == 0

        content_after = spec.read_text()
        assert content_before == content_after, "Dry run modified the file"

    def test_05_config_set_then_get(self, project):
        """Config set/get round-trip."""
        set_result = run_elspais("config", "set", "project.name", "updated-name", cwd=project)
        assert set_result.returncode == 0

        get_result = run_elspais("config", "get", "project.name", cwd=project)
        assert get_result.returncode == 0
        assert "updated-name" in get_result.stdout

    def test_06_config_add_to_array(self, project):
        """Config add appends to array."""
        result = run_elspais(
            "config",
            "add",
            "rules.protected_branches",
            "staging",
            cwd=project,
        )
        assert result.returncode == 0

        show = run_elspais("config", "show", "--format", "json", cwd=project)
        data = json.loads(show.stdout)
        branches = data.get("rules", {}).get("protected_branches", [])
        assert "staging" in branches

    def test_07_config_remove_from_array(self, project):
        """Config remove deletes from array."""
        result = run_elspais(
            "config",
            "remove",
            "rules.protected_branches",
            "staging",
            cwd=project,
        )
        assert result.returncode == 0

        show = run_elspais("config", "show", "--format", "json", cwd=project)
        data = json.loads(show.stdout)
        branches = data.get("rules", {}).get("protected_branches", [])
        assert "staging" not in branches

    def test_08_config_unset_key(self, project):
        """Config unset removes a key."""
        import tomlkit

        # ``project`` is module-scoped — subsequent tests in the module
        # invoke the elspais CLI against it, and ``load_config()`` requires
        # non-empty ``[project].namespace``. Restore the value after the
        # assertion so the shared fixture stays loadable.
        result = run_elspais("config", "unset", "project.namespace", cwd=project)
        assert result.returncode == 0

        content = (project / ".elspais.toml").read_text()
        data = tomlkit.loads(content)
        assert "namespace" not in data.get("project", {})

        restore = run_elspais("config", "set", "project.namespace", "REQ", cwd=project)
        assert restore.returncode == 0

    def test_09_edit_status(self, project):
        """Edit command modifies requirement status in-place."""
        result = run_elspais("edit", "REQ-p00001", "--status", "Draft", cwd=project)
        if result.returncode == 0:
            content = (project / "spec" / "prd-core.md").read_text()
            assert "Draft" in content

    def test_10_changed_detects_uncommitted_edit(self, project):
        """Changed command detects uncommitted spec file edits."""
        spec = project / "spec" / "prd-core.md"
        content = spec.read_text()
        spec.write_text(content.replace("User Authentication", "Modified Authentication"))

        result = run_elspais("changed", "--format", "json", cwd=project)
        assert result.returncode == 0
        output = result.stdout.strip()
        if output:
            data = json.loads(output)
            assert isinstance(data, (list, dict))

    def test_11_changed_no_changes_after_commit(self, project):
        """Changed shows nothing after committing."""
        import os
        import subprocess

        env = {
            **os.environ,
            "GIT_AUTHOR_NAME": "test",
            "GIT_AUTHOR_EMAIL": "t@t",
            "GIT_COMMITTER_NAME": "test",
            "GIT_COMMITTER_EMAIL": "t@t",
        }
        subprocess.run(["git", "add", "."], cwd=project, capture_output=True, env=env)
        subprocess.run(
            ["git", "commit", "-m", "mutations"], cwd=project, capture_output=True, env=env
        )

        result = run_elspais("changed", "--format", "json", cwd=project)
        assert result.returncode == 0

    def test_12_changed_base_branch(self, project):
        """Changed with --base-branch flag."""
        import subprocess

        # Get current branch name
        branch = subprocess.run(
            ["git", "rev-parse", "--abbrev-ref", "HEAD"],
            cwd=project,
            capture_output=True,
            text=True,
        ).stdout.strip()

        result = run_elspais(
            "changed",
            "--base-branch",
            branch,
            "--format",
            "json",
            cwd=project,
        )
        assert result.returncode == 0


# ===================================================================
# Group 4: MCP mutation tests (incremental, shared server)
# ===================================================================


@pytest.mark.incremental
class TestStandardMCPMutations:
    """Incremental MCP mutation tests — each builds on the prior state."""

    def test_01_add_requirement_and_undo(self, project, mcp_server):
        from .helpers import mcp_call

        result = mcp_call(
            mcp_server,
            "mutate_add_requirement",
            {"req_id": "REQ-p00099", "title": "New Feature", "level": "prd", "status": "Draft"},
        )
        assert isinstance(result, dict)
        assert not result.get("_error"), f"Add failed: {result}"

        get_result = mcp_call(mcp_server, "get_requirement", {"req_id": "REQ-p00099"})
        assert get_result and get_result.get("id") == "REQ-p00099"

        undo = _undo(mcp_server)
        assert isinstance(undo, dict)

        after_undo = mcp_call(mcp_server, "get_requirement", {"req_id": "REQ-p00099"})
        assert after_undo is None or after_undo.get("error") or after_undo.get("_error")

    def test_02_update_title_and_undo(self, project, mcp_server):
        from .helpers import mcp_call

        original = mcp_call(mcp_server, "get_requirement", {"req_id": "REQ-p00001"})
        orig_title = original["title"]

        result = mcp_call(
            mcp_server,
            "mutate_update_title",
            {
                "node_id": "REQ-p00001",
                "new_title": "Updated Title",
                "if_version": original["version"],
            },
        )
        assert result.get("success"), f"update_title failed: {result}"

        updated = mcp_call(mcp_server, "get_requirement", {"req_id": "REQ-p00001"})
        assert updated["title"] == "Updated Title"

        _undo(mcp_server)
        reverted = mcp_call(mcp_server, "get_requirement", {"req_id": "REQ-p00001"})
        assert reverted["title"] == orig_title

    def test_03_mutation_log(self, project, mcp_server):
        from .helpers import mcp_call

        first = mcp_call(
            mcp_server,
            "mutate_update_title",
            {
                "node_id": "REQ-p00001",
                "new_title": "Title V1",
                "if_version": _version_of(mcp_server, "REQ-p00001"),
            },
        )
        assert first.get("success"), f"first update failed: {first}"
        # Thread the returned token into the next write of the same node.
        second = mcp_call(
            mcp_server,
            "mutate_update_title",
            {
                "node_id": "REQ-p00001",
                "new_title": "Title V2",
                "if_version": first["version"],
            },
        )
        assert second.get("success"), f"second update failed: {second}"

        log = mcp_call(mcp_server, "get_mutation_log", {"limit": 10})
        assert isinstance(log, (list, dict))

        # Undo both to restore original state
        _undo(mcp_server)
        _undo(mcp_server)

    def test_04_add_assertion(self, project, mcp_server):
        from .helpers import mcp_call

        result = mcp_call(
            mcp_server,
            "mutate_add_assertion",
            {
                "req_id": "REQ-p00001",
                "text": "The system SHALL support SSO.",
                "if_version": _version_of(mcp_server, "REQ-p00001"),
            },
        )
        assert isinstance(result, dict)
        assert not result.get("_error")
        assert result.get("success"), f"add_assertion failed: {result}"

        req = mcp_call(mcp_server, "get_requirement", {"req_id": "REQ-p00001"})
        labels = [a.get("label", "") for a in req.get("assertions", [])]
        assert "D" in labels

        # Undo to restore original state
        _undo(mcp_server)

    def test_05_update_assertion(self, project, mcp_server):
        from .helpers import mcp_call

        result = mcp_call(
            mcp_server,
            "mutate_update_assertion",
            {
                "assertion_id": "REQ-p00001-A",
                "new_text": "The system SHALL create and manage user accounts.",
                # Assertion mutations are guarded by the owning requirement;
                # get_versions resolves the sub-node to that owner.
                "if_version": _version_of(mcp_server, "REQ-p00001-A"),
            },
        )
        assert isinstance(result, dict)
        assert result.get("success"), f"update_assertion failed: {result}"

        # Undo to restore original state
        _undo(mcp_server)

    def test_06_delete_assertion_and_undo(self, project, mcp_server):
        from .helpers import mcp_call

        def texts_by_label():
            req = mcp_call(mcp_server, "get_requirement", {"req_id": "REQ-p00001"})
            return {a.get("label", ""): a.get("text", "") for a in req.get("assertions", [])}

        before = texts_by_label()
        result = mcp_call(
            mcp_server,
            "mutate_delete_assertion",
            {
                "assertion_id": "REQ-p00001-C",
                "confirm": True,
                "if_version": _version_of(mcp_server, "REQ-p00001-C"),
            },
        )
        assert isinstance(result, dict)
        assert result.get("success"), f"delete_assertion failed: {result}"

        # The deleted assertion is retired under its label; no label moves.
        after = texts_by_label()
        assert after["C"] == "<RETIRED>"
        assert {k: v for k, v in after.items() if k != "C"} == {
            k: v for k, v in before.items() if k != "C"
        }

        _undo(mcp_server)
        assert texts_by_label() == before

    def test_07_rename_assertion(self, project, mcp_server):
        from .helpers import mcp_call

        result = mcp_call(
            mcp_server,
            "mutate_rename_assertion",
            {
                "old_id": "REQ-p00001-A",
                "new_label": "X",
                "if_version": _version_of(mcp_server, "REQ-p00001-A"),
            },
        )
        assert isinstance(result, dict)
        assert result.get("success"), f"rename_assertion failed: {result}"

        req = mcp_call(mcp_server, "get_requirement", {"req_id": "REQ-p00001"})
        labels = [a.get("label", "") for a in req.get("assertions", [])]
        assert "X" in labels
        assert "A" not in labels

        # Undo to restore original state
        _undo(mcp_server)

    def test_08_add_edge(self, project, mcp_server):
        from .helpers import mcp_call

        result = mcp_call(
            mcp_server,
            "mutate_add_edge",
            {
                "source_id": "REQ-d00002",
                "target_id": "REQ-o00001",
                "edge_kind": "implements",
                # Edge mutations guard the SOURCE node only.
                "if_version": _version_of(mcp_server, "REQ-d00002"),
            },
        )
        assert isinstance(result, dict)
        assert not result.get("_error"), f"Edge add failed: {result}"
        assert result.get("success"), f"Edge add rejected: {result}"

        # Undo to restore original state
        _undo(mcp_server)

    def test_09_delete_edge_and_undo(self, project, mcp_server):
        from .helpers import mcp_call

        result = mcp_call(
            mcp_server,
            "mutate_delete_edge",
            {
                "source_id": "REQ-d00001",
                "target_id": "REQ-o00001",
                "confirm": True,
                "if_version": _version_of(mcp_server, "REQ-d00001"),
            },
        )
        assert isinstance(result, dict)
        assert result.get("success"), f"delete_edge failed: {result}"

        _undo(mcp_server)

        hier = mcp_call(mcp_server, "get_hierarchy", {"req_id": "REQ-d00001"})
        ancestors = hier.get("ancestors", [])
        assert len(ancestors) > 0

    def test_10_change_edge_kind(self, project, mcp_server):
        from .helpers import mcp_call

        result = mcp_call(
            mcp_server,
            "mutate_change_edge_kind",
            {
                "source_id": "REQ-d00003",
                "target_id": "REQ-d00001",
                "new_kind": "implements",
                "if_version": _version_of(mcp_server, "REQ-d00003"),
            },
        )
        assert isinstance(result, dict)
        assert result.get("success"), f"change_edge_kind failed: {result}"

        # Undo to restore original state
        _undo(mcp_server)

    def test_11_rename_node_and_undo(self, project, mcp_server):
        from .helpers import mcp_call

        result = mcp_call(
            mcp_server,
            "mutate_rename_node",
            {
                "old_id": "REQ-p00003",
                "new_id": "REQ-p00099",
                "if_version": _version_of(mcp_server, "REQ-p00003"),
            },
        )
        assert isinstance(result, dict)
        assert not result.get("_error"), f"Rename failed: {result}"
        assert result.get("success"), f"Rename rejected: {result}"

        req = mcp_call(mcp_server, "get_requirement", {"req_id": "REQ-p00099"})
        assert req and req.get("id") == "REQ-p00099"

        old = mcp_call(mcp_server, "get_requirement", {"req_id": "REQ-p00003"})
        assert old is None or old.get("_error") or old.get("error")

        _undo(mcp_server)

        restored = mcp_call(mcp_server, "get_requirement", {"req_id": "REQ-p00003"})
        assert restored and restored.get("id") == "REQ-p00003"

    def test_12_change_status(self, project, mcp_server):
        from .helpers import mcp_call

        result = mcp_call(
            mcp_server,
            "mutate_change_status",
            {
                "node_id": "REQ-p00001",
                "new_status": "Draft",
                "if_version": _version_of(mcp_server, "REQ-p00001"),
            },
        )
        assert isinstance(result, dict)
        assert result.get("success"), f"change_status failed: {result}"

        req = mcp_call(mcp_server, "get_requirement", {"req_id": "REQ-p00001"})
        req_str = json.dumps(req)
        assert "Draft" in req_str

        # Undo to restore original state
        _undo(mcp_server)

    def test_13_delete_requirement_and_undo(self, project, mcp_server):
        from .helpers import mcp_call

        result = mcp_call(
            mcp_server,
            "mutate_delete_requirement",
            {
                "node_id": "REQ-p00003",
                "confirm": True,
                "if_version": _version_of(mcp_server, "REQ-p00003"),
            },
        )
        assert isinstance(result, dict)
        assert result.get("success"), f"delete_requirement failed: {result}"

        req = mcp_call(mcp_server, "get_requirement", {"req_id": "REQ-p00003"})
        assert req is None or req.get("_error") or req.get("error")

        req1 = mcp_call(mcp_server, "get_requirement", {"req_id": "REQ-p00001"})
        assert req1 and req1.get("id") == "REQ-p00001"

        _undo(mcp_server)

        restored = mcp_call(mcp_server, "get_requirement", {"req_id": "REQ-p00003"})
        assert restored and restored.get("id") == "REQ-p00003"

    def test_14_undo_multiple(self, project, mcp_server):
        from .helpers import mcp_call

        token = _version_of(mcp_server, "REQ-p00001")
        for title in ("Title V1", "Title V2", "Title V3"):
            result = mcp_call(
                mcp_server,
                "mutate_update_title",
                {"node_id": "REQ-p00001", "new_title": title, "if_version": token},
            )
            assert result.get("success"), f"update to {title!r} failed: {result}"
            # Thread the returned token forward between successive writes.
            token = result["version"]

        log = mcp_call(mcp_server, "get_mutation_log", {"limit": 10})
        assert isinstance(log, (list, dict))

        _undo(mcp_server)
        _undo(mcp_server)
        _undo(mcp_server)

        req = mcp_call(mcp_server, "get_requirement", {"req_id": "REQ-p00001"})
        # Title should be back to whatever it was before these three mutations
        assert req["title"] != "Title V3"

    def test_15_comprehensive_workflow(self, project, mcp_server):
        """Exercise many MCP tools in a single test."""
        from .helpers import mcp_call, mcp_call_all

        # 1. Status
        status = mcp_call(mcp_server, "get_graph_status", {})
        assert isinstance(status, dict)

        # 2. Summary
        summary = mcp_call(mcp_server, "get_project_summary", {})
        assert isinstance(summary, dict)

        # 3. Search
        results = mcp_call_all(mcp_server, "search", {"query": "notification"})
        assert len(results) >= 1

        # 4. Get requirement
        req = mcp_call(mcp_server, "get_requirement", {"req_id": "REQ-d00002"})
        assert req["id"] == "REQ-d00002"

        # 5. Hierarchy
        hier = mcp_call(mcp_server, "get_hierarchy", {"req_id": "REQ-d00002"})
        assert "ancestors" in hier

        # 6. Subtree
        subtree = mcp_call(
            mcp_server,
            "get_subtree",
            {"root_id": "REQ-p00002", "format": "flat"},
        )
        assert isinstance(subtree, dict)

        # 7. Add assertion (guarded by the parent requirement's token)
        add_result = mcp_call(
            mcp_server,
            "mutate_add_assertion",
            {
                "req_id": "REQ-d00002",
                "text": "The module SHALL log delivery status.",
                "if_version": req["version"],
            },
        )
        assert add_result.get("success"), f"add_assertion failed: {add_result}"

        # 8. Verify
        req2 = mcp_call(mcp_server, "get_requirement", {"req_id": "REQ-d00002"})
        labels = [a.get("label", "") for a in req2.get("assertions", [])]
        assert "B" in labels

        # 9. Log
        log = mcp_call(mcp_server, "get_mutation_log", {"limit": 5})
        assert isinstance(log, (list, dict))

        # 10. Undo
        _undo(mcp_server)

        # 11. Verify undone
        req3 = mcp_call(mcp_server, "get_requirement", {"req_id": "REQ-d00002"})
        labels3 = [a.get("label", "") for a in req3.get("assertions", [])]
        assert "B" not in labels3

        # 12. Workspace info
        ws = mcp_call(mcp_server, "get_workspace_info", {"detail": "testing"})
        assert isinstance(ws, dict)

    def test_16_build_requirement_from_scratch(self, project, mcp_server):
        """Complex mutation workflow: add req, assertions, edges, save."""
        from .helpers import mcp_call

        # 1. Add new OPS requirement (parentless creation is unguarded)
        added = mcp_call(
            mcp_server,
            "mutate_add_requirement",
            {
                "req_id": "REQ-o00099",
                "title": "New Operations Req",
                "level": "ops",
                "status": "Draft",
            },
        )
        assert added.get("success"), f"add_requirement failed: {added}"

        # 2. Add edge (guarded by the source's token)
        edge = mcp_call(
            mcp_server,
            "mutate_add_edge",
            {
                "source_id": "REQ-o00099",
                "target_id": "REQ-p00001",
                "edge_kind": "implements",
                "if_version": _version_of(mcp_server, "REQ-o00099"),
            },
        )
        assert edge.get("success"), f"add_edge failed: {edge}"

        # 3. Add assertions, threading the returned token between writes
        first = mcp_call(
            mcp_server,
            "mutate_add_assertion",
            {
                "req_id": "REQ-o00099",
                "text": "Operations SHALL deploy new service.",
                "if_version": edge["version"],
            },
        )
        assert first.get("success"), f"first add_assertion failed: {first}"
        second = mcp_call(
            mcp_server,
            "mutate_add_assertion",
            {
                "req_id": "REQ-o00099",
                "text": "Operations SHALL monitor new service.",
                "if_version": first["version"],
            },
        )
        assert second.get("success"), f"second add_assertion failed: {second}"

        # 4. Verify
        req = mcp_call(mcp_server, "get_requirement", {"req_id": "REQ-o00099"})
        assert req["id"] == "REQ-o00099"
        assert req["title"] == "New Operations Req"
        assert len(req.get("assertions", [])) == 2

        # 5. Hierarchy
        hier = mcp_call(mcp_server, "get_hierarchy", {"req_id": "REQ-o00099"})
        ancestor_ids = [a.get("id", "") for a in hier.get("ancestors", [])]
        assert "REQ-p00001" in ancestor_ids

        # 6. Save (requires the mutation-log tip)
        save = mcp_call(
            mcp_server,
            "save_mutations",
            {"save_branch": False, "if_tip_mutation_id": _log_tip(mcp_server)},
        )
        assert not save.get("_error"), f"Save failed: {save}"
        assert not save.get("code"), f"Save rejected: {save}"

    def test_17_save_refresh_roundtrip(self, project, mcp_server):
        """Mutate -> save -> refresh -> verify persisted."""
        from .helpers import mcp_call

        result = mcp_call(
            mcp_server,
            "mutate_update_title",
            {
                "node_id": "REQ-p00001",
                "new_title": "Updated Via MCP",
                "if_version": _version_of(mcp_server, "REQ-p00001"),
            },
        )
        assert result.get("success"), f"update_title failed: {result}"

        save = mcp_call(
            mcp_server,
            "save_mutations",
            {"save_branch": False, "if_tip_mutation_id": _log_tip(mcp_server)},
        )
        assert not save.get("_error"), f"Save failed: {save}"
        assert not save.get("code"), f"Save rejected: {save}"

        refresh = mcp_call(mcp_server, "refresh_graph", {})
        assert not refresh.get("_error"), f"Refresh failed: {refresh}"

        req = mcp_call(mcp_server, "get_requirement", {"req_id": "REQ-p00001"})
        assert req["title"] == "Updated Via MCP"

    def test_18_save_persists_to_file(self, project, mcp_server):
        """Save mutations persists changes to disk."""
        from .helpers import mcp_call

        update = mcp_call(
            mcp_server,
            "mutate_update_title",
            {
                "node_id": "REQ-p00001",
                "new_title": "Persisted Title Change",
                "if_version": _version_of(mcp_server, "REQ-p00001"),
            },
        )
        assert update.get("success"), f"update_title failed: {update}"

        result = mcp_call(
            mcp_server,
            "save_mutations",
            {"save_branch": False, "if_tip_mutation_id": _log_tip(mcp_server)},
        )
        assert isinstance(result, dict)
        assert not result.get("_error"), f"Save failed: {result}"
        assert not result.get("code"), f"Save rejected: {result}"

        spec = project / "spec" / "prd-core.md"
        content = spec.read_text()
        assert "Persisted Title Change" in content

    def test_19_fix_broken_reference(self, project, mcp_server):
        """MCP mutate_fix_broken_reference using a separate project."""
        import tempfile
        from pathlib import Path

        from .helpers import Requirement as Req
        from .helpers import base_config as bc
        from .helpers import build_project as bp
        from .helpers import mcp_call, start_mcp, stop_mcp

        cfg = bc(name="broken-ref-std", allow_structural_orphans=True)
        prd = Req(
            "REQ-p00001",
            "Target",
            "PRD",
            assertions=[("A", "The system SHALL be the target.")],
        )
        dev = Req(
            "REQ-d00001",
            "With Bad Ref",
            "DEV",
            implements="REQ-p99999",
            assertions=[("A", "The module SHALL reference wrong thing.")],
        )

        with tempfile.TemporaryDirectory() as tmp:
            dst = Path(tmp) / "broken_ref"
            dst.mkdir()
            bp(dst, cfg, spec_files={"spec/prd.md": [prd], "spec/dev.md": [dev]})

            proc = start_mcp(dst)
            try:
                broken = mcp_call(proc, "get_unresolved_references", {})
                assert isinstance(broken, (list, dict))

                versions = mcp_call(proc, "get_versions", {"node_ids": ["REQ-d00001"]})
                result = mcp_call(
                    proc,
                    "mutate_fix_broken_reference",
                    {
                        "source_id": "REQ-d00001",
                        "old_target_id": "REQ-p99999",
                        "new_target_id": "REQ-p00001",
                        "if_version": versions["REQ-d00001"],
                    },
                )
                assert isinstance(result, dict)
                assert result.get("success"), f"fix_broken_reference failed: {result}"
            finally:
                stop_mcp(proc)


# ===================================================================
# Group 4b: MCP optimistic-concurrency acceptance tests
# (REQ-o00062-I/J/K, REQ-d00131-L)
# ===================================================================


@pytest.mark.incremental
class TestMCPOptimisticConcurrency:
    """Two writers, one server: stale tokens are refused with reconcilable payloads.

    Client A and client B are two independent writer sessions against the
    same MCP server process (and therefore the same in-memory graph — the
    situation the version guard exists for). Each session holds only the
    version tokens from its own reads; nothing else distinguishes writers
    on the wire, so the sessions are exercised as separate token-holding
    flows over the shared server.

    All mutations are undone at the end, so later tests see the original
    fixture state and nothing touches disk.
    """

    NODE = "REQ-p00002"
    state: dict = {}

    # Verifies: REQ-o00062-K
    def test_01_REQ_o00062_K_success_returns_new_version(self, project, mcp_server):
        """Validates REQ-o00062-K: a successful mutation returns the node's new token."""
        from .helpers import mcp_call

        read_a = mcp_call(mcp_server, "get_requirement", {"req_id": self.NODE})
        read_b = mcp_call(mcp_server, "get_requirement", {"req_id": self.NODE})
        assert read_a.get("version"), f"read surface must report a version: {read_a}"
        # Same content, same token: the version is content-derived, so two
        # clients reading the same state hold the same token.
        assert read_a["version"] == read_b["version"]
        self.state["token_b"] = read_b["version"]
        self.state["title_before"] = read_a["title"]

        result = mcp_call(
            mcp_server,
            "mutate_update_title",
            {
                "node_id": self.NODE,
                "new_title": "Title From Client A",
                "if_version": read_a["version"],
            },
        )
        assert result.get("success"), f"client A mutation failed: {result}"
        assert result.get("version"), f"success payload must carry the new token: {result}"
        assert result["version"] != read_a["version"], (
            "the returned token must reflect the changed content, "
            "not echo the token the caller sent"
        )
        self.state["version_after_a"] = result["version"]

    # Verifies: REQ-o00062-I
    def test_02_REQ_o00062_I_stale_token_is_refused(self, project, mcp_server):
        """Validates REQ-o00062-I: a mutation with a stale token is rejected, not applied."""
        from .helpers import mcp_call

        conflict = mcp_call(
            mcp_server,
            "mutate_update_title",
            {
                "node_id": self.NODE,
                "new_title": "Title From Client B",
                "if_version": self.state["token_b"],
            },
        )
        assert conflict.get("success") is False, f"stale write must be refused: {conflict}"
        assert conflict.get("code") == "version_conflict", f"wrong rejection code: {conflict}"

        # The refused write must not have landed: A's title is intact.
        req = mcp_call(mcp_server, "get_requirement", {"req_id": self.NODE})
        assert req["title"] == "Title From Client A", (
            f"stale write leaked through the guard: title is {req['title']!r}"
        )
        self.state["conflict"] = conflict

    # Verifies: REQ-o00062-J
    def test_03_REQ_o00062_J_conflict_carries_current_version_and_state(self, project, mcp_server):
        """Validates REQ-o00062-J: the rejection carries current_version and current_state."""
        conflict = self.state["conflict"]
        assert conflict["provided_version"] == self.state["token_b"]
        assert conflict["current_version"] == self.state["version_after_a"], (
            "current_version in the conflict must equal the token client A "
            f"was handed on success: {conflict}"
        )
        current_state = conflict.get("current_state")
        assert isinstance(current_state, dict), f"missing current_state: {conflict}"
        assert current_state.get("id") == self.NODE
        # current_state reflects A's write — enough for B to reconcile
        # without a second read.
        assert current_state.get("title") == "Title From Client A"
        assert current_state.get("version") == conflict["current_version"]

    # Verifies: REQ-o00062-K
    def test_04_REQ_o00062_K_retry_with_current_version_succeeds(self, project, mcp_server):
        """Validates REQ-o00062-K: after reconciling, retrying with current_version succeeds."""
        from .helpers import mcp_call

        retry = mcp_call(
            mcp_server,
            "mutate_update_title",
            {
                "node_id": self.NODE,
                "new_title": "Title From Client B",
                "if_version": self.state["conflict"]["current_version"],
            },
        )
        assert retry.get("success"), f"retry with current_version failed: {retry}"
        req = mcp_call(mcp_server, "get_requirement", {"req_id": self.NODE})
        assert req["title"] == "Title From Client B"

        # Restore the fixture state for later tests (nothing was saved).
        _undo(mcp_server)
        _undo(mcp_server)
        restored = mcp_call(mcp_server, "get_requirement", {"req_id": self.NODE})
        assert restored["title"] == self.state["title_before"]


@pytest.mark.incremental
class TestVersionTokensSurviveRefresh:
    """Tokens are content-derived, not build-instance-derived (REQ-d00131-L)."""

    NODE = "REQ-o00002"

    # Verifies: REQ-d00131-L
    def test_01_REQ_d00131_L_refresh_on_unchanged_content_keeps_tokens_valid(
        self, project, mcp_server
    ):
        """Validates REQ-d00131-L: refresh_graph over unchanged files leaves held tokens usable."""
        from .helpers import mcp_call

        before = mcp_call(mcp_server, "get_requirement", {"req_id": self.NODE})
        token = before["version"]
        assert token

        # Earlier tests either undid or saved their mutations, so a plain
        # (non-force) refresh must be accepted here.
        refresh = mcp_call(mcp_server, "refresh_graph", {})
        assert not refresh.get("_error"), f"refresh failed: {refresh}"
        assert refresh.get("success") is not False, f"refresh refused: {refresh}"

        # The rebuilt graph reports the same content-derived token...
        assert _version_of(mcp_server, self.NODE) == token, (
            "rebuilding from unchanged files must not change version tokens"
        )

        # ...and, decisively, a mutation guarded by the PRE-refresh token
        # succeeds against the rebuilt graph.
        result = mcp_call(
            mcp_server,
            "mutate_update_title",
            {
                "node_id": self.NODE,
                "new_title": "Token Survived The Refresh",
                "if_version": token,
            },
        )
        assert result.get("success"), (
            f"pre-refresh token was invalidated by a no-op rebuild: {result}"
        )

        _undo(mcp_server)
        restored = mcp_call(mcp_server, "get_requirement", {"req_id": self.NODE})
        assert restored["title"] == before["title"]


# ===================================================================
# Group 5: --run-tests / --fail-fast / stale-results e2e tests
# ===================================================================


class TestRunTestsFlag:
    """Tests for `elspais checks --run-tests` and the no-targets error.

    Uses isolated scratch copies of the shared project to avoid interference
    from earlier mutation tests that may leave spec files in an unhealthy state.
    """

    # Verifies: REQ-d00249-G
    def test_run_tests_happy_path(self, tmp_path, project):

        scratch = tmp_path / "happy"
        shutil.copytree(project, scratch)
        result_path = scratch / ".results" / "stub" / "test-results.json"
        if result_path.exists():
            result_path.unlink()
        # Use --tests scope to avoid spec-level errors from the shared (mutated) project.
        out = run_elspais("checks", "--run-tests", "--tests", "--lenient", cwd=scratch)
        assert out.returncode == 0, (
            f"checks --run-tests failed: stdout={out.stdout!r} stderr={out.stderr!r}"
        )
        assert result_path.exists(), "stub runner did not write expected result file"

    # Verifies: REQ-d00249-B
    def test_run_tests_banner_in_output(self, tmp_path, project):

        scratch = tmp_path / "banner"
        shutil.copytree(project, scratch)
        # Use --tests scope to avoid spec-level errors from the shared (mutated) project.
        out = run_elspais("checks", "--run-tests", "--tests", "--lenient", cwd=scratch)
        combined = (out.stdout or "") + (out.stderr or "")
        assert "Running 'stub' target" in combined

    # Verifies: REQ-d00249-F
    def test_run_tests_no_targets_configured_exits_2(self, tmp_path, project):

        scratch = tmp_path / "no_targets"
        shutil.copytree(project, scratch)
        toml = (scratch / ".elspais.toml").read_text()
        # Remove the targets block (it is the last [scanning.*] section in the
        # fixture). Use string-split (not regex) to avoid issues with complex
        # command strings.
        toml = toml.split("\n[[scanning.test.targets]]")[0]
        (scratch / ".elspais.toml").write_text(toml)
        out = run_elspais("checks", "--run-tests", cwd=scratch)
        assert out.returncode == 2
        assert "targets" in (out.stderr or "").lower()

    # Verifies: REQ-d00254-H
    def test_targets_flag_runs_only_named_target(self, tmp_path, project):

        scratch = tmp_path / "targets_subset"
        shutil.copytree(project, scratch)
        marker_a = scratch / "a.txt"
        marker_b = scratch / "b.txt"
        # Each target touches its marker and leaves real results, so a target
        # the run executes is judged by what it left rather than faulted for
        # leaving nothing (REQ-d00283-Q+R).
        emitter = scratch / "emit_junit.py"
        emitter.write_text(
            "import os, pathlib, sys\n"
            "pathlib.Path(sys.argv[1]).touch()\n"
            "out = pathlib.Path(os.environ['ELSPAIS_TARGET_OUTPUT'])\n"
            "(out / 'junit.xml').write_text(\n"
            '    \'<?xml version="1.0" encoding="utf-8"?>\'\n'
            '    \'<testsuites><testsuite name="t" tests="1">\'\n'
            '    \'<testcase classname="tests.test_t" name="test_ok" time="0.01"/>\'\n'
            "    '</testsuite></testsuites>'\n"
            ")\n"
        )
        raw = (scratch / ".elspais.toml").read_text()
        before_targets = raw.split("\n[[scanning.test.targets]]")[0]
        targets_toml = "".join(
            "\n[[scanning.test.targets]]\n"
            f'name = "{name}"\n'
            f"command = 'python {emitter} {marker}'\n"
            'reporter = "junit"\n'
            'results = "*.xml"\n'
            for name, marker in (("a", marker_a), ("b", marker_b))
        )
        (scratch / ".elspais.toml").write_text(before_targets + targets_toml)
        out = run_elspais(
            "checks", "--run-tests", "--targets", "a", "--tests", "--lenient", cwd=scratch
        )
        assert out.returncode == 0, (
            f"checks --run-tests --targets a failed: stdout={out.stdout!r} stderr={out.stderr!r}"
        )
        assert marker_a.exists(), "selected target 'a' did not run"
        assert not marker_b.exists(), "unselected target 'b' ran despite --targets a"

    # Verifies: REQ-d00254-H
    def test_targets_flag_unknown_name_exits_2(self, tmp_path, project):

        scratch = tmp_path / "targets_unknown"
        shutil.copytree(project, scratch)
        out = run_elspais("checks", "--run-tests", "--targets", "nope", cwd=scratch)
        assert out.returncode == 2
        assert "unknown --targets: nope" in (out.stderr or "")

    # Verifies: REQ-d00283-J, REQ-d00254-I
    def test_summary_naming_none_reports_every_result_as_carried(self, tmp_path, project):
        scratch = tmp_path / "targets_none"
        shutil.copytree(project, scratch)
        result_dir = scratch / ".results" / "stub"
        result_dir.mkdir(parents=True, exist_ok=True)
        (result_dir / "test-results.json").write_text(
            json.dumps(
                {
                    "created_at": "fixture",
                    "summary": {"passed": 1, "failed": 0, "total": 1},
                    "tests": [
                        {"nodeid": "test_stub::test_ok", "outcome": "passed", "duration": 0.001}
                    ],
                }
            )
        )
        out = run_elspais("summary", "--targets", "none", cwd=scratch)
        assert out.returncode == 0, (
            f"summary --targets none failed: stdout={out.stdout!r} stderr={out.stderr!r}"
        )
        assert "* 1/1 test results from previous runs" in out.stdout

    @staticmethod
    def _grouped_scratch(tmp_path, project, name, stub_claims=None):
        """Copy the project to a scratch directory and declare two groups.
        No target claims `device`. The `stub` target claims *stub_claims*."""
        scratch = tmp_path / name
        shutil.copytree(project, scratch)
        before, _, targets = (
            (scratch / ".elspais.toml").read_text().partition("\n[[scanning.test.targets]]")
        )
        groups_toml = (
            "\n[scanning.test.groups]\n"
            'device = "needs the device farm"\n'
            'slow = "runs for over a minute"\n'
        )
        if stub_claims:
            targets = targets.replace(
                'name = "stub"\n', f'name = "stub"\ngroups = ["{stub_claims}"]\n', 1
            )
        (scratch / ".elspais.toml").write_text(
            before + groups_toml + "\n[[scanning.test.targets]]" + targets
        )
        return scratch

    # Verifies: REQ-d00283-K+L+M+N
    @pytest.mark.parametrize(
        "command,expected",
        [
            (("summary",), "--targets none"),
            (("checks", "--run-tests"), "names no test target to run"),
        ],
    )
    def test_targets_standing_for_no_target_exits_2(self, tmp_path, project, command, expected):
        scratch = self._grouped_scratch(tmp_path, project, "targets_empty")
        out = run_elspais(*command, "--targets", "device", cwd=scratch)
        assert out.returncode == 2, f"stdout={out.stdout!r} stderr={out.stderr!r}"
        assert expected in (out.stderr or "")

    # Verifies: REQ-d00283-D+K+M+O
    @pytest.mark.parametrize("command", [("summary",), ("checks", "--run-tests")])
    def test_bare_run_with_an_empty_default_group_exits_2(self, tmp_path, project, command):
        scratch = self._grouped_scratch(tmp_path, project, "default_empty", stub_claims="slow")
        out = run_elspais(*command, cwd=scratch)
        assert out.returncode == 2, f"stdout={out.stdout!r} stderr={out.stderr!r}"
        assert "`default` group holds no test target" in (out.stderr or "")


class TestRunTestsFailFast:
    """Verifies: REQ-d00249-C, REQ-d00249-G"""

    def test_fail_fast_skips_remaining_and_checks(self, tmp_path, project):

        scratch = tmp_path / "fail_fast"
        shutil.copytree(project, scratch)
        marker = scratch / "after.txt"
        # Build a new TOML by stripping any existing runners block and appending
        # two runners: a failing one and a sentinel that should NOT run.
        # Use string-split (not regex) to avoid issues with complex command strings
        # that contain bracket characters.
        raw = (scratch / ".elspais.toml").read_text()
        sentinel_cmd = f"touch {marker}"
        runners_toml = (
            "\n[[scanning.test.targets]]\n"
            'name = "bad"\n'
            'command = "false"\n'
            'reporter = "junit"\n'
            'results = "junit.xml"\n'
            "\n[[scanning.test.targets]]\n"
            'name = "after"\n'
            f'command = "{sentinel_cmd}"\n'
            'reporter = "junit"\n'
            'results = "junit.xml"\n'
        )
        # Split on the targets block start - the fixture's targets block is the
        # last [scanning.*] section, so everything before it is what we keep.
        before_runners = raw.split("\n[[scanning.test.targets]]")[0]
        new_toml = before_runners + runners_toml
        (scratch / ".elspais.toml").write_text(new_toml)
        out = run_elspais("checks", "--run-tests", "--fail-fast", cwd=scratch)
        assert out.returncode == 1
        assert not marker.exists(), "fail-fast did not stop after first failure"


class TestStaleResultsWarning:
    """The fingerprint of a run determines the freshness of the results that the run wrote.

    Verifies: REQ-d00311-C, REQ-d00311-D, REQ-d00311-E, REQ-d00311-F, REQ-d00311-G
    """

    @staticmethod
    def _results_without_a_run(scratch, project):
        """Copy the project. Add results for the stub target without a fingerprint."""
        shutil.copytree(project, scratch)
        # The fixture's daemon.json points at the parent project's daemon,
        # which has cached its own graph and won't see the result file we're
        # about to create in scratch. Strip it so elspais falls back to a
        # fresh local build.
        for daemon_file in ("daemon.json", "daemon.log"):
            p = scratch / ".elspais" / daemon_file
            if p.exists():
                p.unlink()
        result_dir = scratch / ".results" / "stub"
        result_dir.mkdir(parents=True, exist_ok=True)
        (result_dir / "test-results.json").write_text(
            json.dumps(
                {
                    "created_at": "fixture",
                    "summary": {"passed": 1, "failed": 0, "total": 1},
                    "tests": [
                        {"nodeid": "test_stub::test_ok", "outcome": "passed", "duration": 0.001}
                    ],
                }
            )
        )

    @staticmethod
    def _stale_check(out):
        data = json.loads(out.stdout)
        return data, next(
            (c for c in data.get("checks", []) if c.get("name") == "tests.results_stale"),
            None,
        )

    def test_results_with_no_recorded_run_are_stale_with_lenient(self, tmp_path, project):
        scratch = tmp_path / "stale_lenient"
        self._results_without_a_run(scratch, project)
        out = run_elspais("checks", "--tests", "--format", "json", "--lenient", cwd=scratch)
        # --lenient mutes exit code; the check is still in the report.
        assert out.returncode == 0, (
            f"checks --tests --lenient failed: stdout={out.stdout!r} stderr={out.stderr!r}"
        )
        _, stale_chk = self._stale_check(out)
        assert stale_chk is not None, "expected tests.results_stale in checks"
        assert stale_chk.get("passed") is False
        assert stale_chk.get("severity") == "warning"
        (finding,) = stale_chk.get("findings")
        assert "no fingerprint was recorded" in finding["message"]

    def test_stale_results_non_lenient_flips_exit_code(self, tmp_path, project):
        scratch = tmp_path / "stale_strict"
        self._results_without_a_run(scratch, project)
        out = run_elspais("checks", "--tests", "--format", "json", cwd=scratch)
        # Without --lenient, the warning flips exit code.
        assert out.returncode != 0, (
            f"expected non-zero exit without --lenient when results are stale; "
            f"got {out.returncode}, stdout={out.stdout!r}"
        )
        data, stale_chk = self._stale_check(out)
        assert stale_chk is not None
        assert stale_chk.get("passed") is False
        assert data.get("healthy") is False

    # Verifies: REQ-d00311-H
    def test_recorded_results_are_fresh_until_an_input_changes(self, tmp_path, project):
        scratch = tmp_path / "recorded"
        self._results_without_a_run(scratch, project)
        refused = run_elspais("fingerprint", "finish", "stub", cwd=scratch)
        assert refused.returncode == 1, "a finish no start began must be refused"
        started = run_elspais("fingerprint", "start", "stub", cwd=scratch)
        assert started.returncode == 0, started.stderr
        folder = scratch / ".results" / "stub"
        assert [p.name for p in folder.iterdir()] == [".elspais-run.json"]
        (folder / "test-results.json").write_text(
            json.dumps(
                {
                    "created_at": "fixture",
                    "summary": {"passed": 1, "failed": 0, "total": 1},
                    "tests": [
                        {"nodeid": "test_stub::test_ok", "outcome": "passed", "duration": 0.001}
                    ],
                }
            )
        )
        recorded = run_elspais("fingerprint", "finish", "stub", cwd=scratch)
        assert recorded.returncode == 0, recorded.stderr

        out = run_elspais("checks", "--tests", "--format", "json", "--lenient", cwd=scratch)
        _, stale_chk = self._stale_check(out)
        assert stale_chk.get("passed") is True, stale_chk
        assert stale_chk.get("findings") == []

        (scratch / "src" / "added.py").write_text("ADDED = True\n")
        out = run_elspais("checks", "--tests", "--format", "json", "--lenient", cwd=scratch)
        _, stale_chk = self._stale_check(out)
        assert stale_chk.get("passed") is False
        (finding,) = stale_chk.get("findings")
        assert "src/added.py" in finding["message"]


# ===================================================================
# Group 6: the daemon serving this project watches its test results
# ===================================================================


class TestEnvironmentAndBaselineRuns:
    """The environment of a target is an input, and a packed run is adopted by another tree.

    Verifies: REQ-d00311-R, REQ-d00311-H, REQ-d00311-I, REQ-d00333-F
    """

    _PROBE = 'environment_probes = [{ name = "tool", command = "cat ../tool-version.txt" }]\n'

    @classmethod
    def _copy_with_probe(cls, scratch, project):
        TestStaleResultsWarning._results_without_a_run(scratch, project)
        toml = scratch / ".elspais.toml"
        text = toml.read_text(encoding="utf-8")
        marker = 'name = "stub"\n'
        assert text.count(marker) == 1 and text.count("cli_ttl = 2\n") == 1
        # These tests judge each invocation in a process of its own; a
        # daemon's answer to a changed environment is tested below.
        text = text.replace("cli_ttl = 2\n", "cli_ttl = 0\n")
        toml.write_text(text.replace(marker, marker + cls._PROBE), encoding="utf-8")
        (scratch.parent / "tool-version.txt").write_text("1.0\n", encoding="utf-8")

    @staticmethod
    def _record(scratch):
        assert run_elspais("fingerprint", "start", "stub", cwd=scratch).returncode == 0
        (scratch / ".results" / "stub" / "test-results.json").write_text(
            json.dumps(
                {
                    "created_at": "fixture",
                    "summary": {"passed": 1, "failed": 0, "total": 1},
                    "tests": [
                        {"nodeid": "test_stub::test_ok", "outcome": "passed", "duration": 0.001}
                    ],
                }
            )
        )
        finished = run_elspais("fingerprint", "finish", "stub", cwd=scratch)
        assert finished.returncode == 0, finished.stderr

    @staticmethod
    def _stale(scratch):
        out = run_elspais("checks", "--tests", "--format", "json", "--lenient", cwd=scratch)
        return TestStaleResultsWarning._stale_check(out)[1]

    # Verifies: REQ-d00311-R, REQ-d00311-F
    def test_a_changed_environment_makes_results_stale_naming_the_probe(self, tmp_path, project):
        scratch = tmp_path / "probe" / "repo"
        scratch.parent.mkdir()
        self._copy_with_probe(scratch, project)
        self._record(scratch)
        assert self._stale(scratch).get("passed") is True

        (scratch.parent / "tool-version.txt").write_text("2.0\n", encoding="utf-8")

        stale = self._stale(scratch)
        assert stale.get("passed") is False
        (finding,) = stale.get("findings")
        assert "environment probe 'tool'" in finding["message"]

    # Verifies: REQ-d00333-F, REQ-d00311-H, REQ-d00311-I
    def test_a_packed_run_is_adopted_by_a_clone_and_judged_fresh(self, tmp_path, project):
        import os
        import subprocess

        scratch = tmp_path / "base" / "repo"
        scratch.parent.mkdir()
        self._copy_with_probe(scratch, project)
        toml = scratch / ".elspais.toml"
        toml.write_text(
            toml.read_text(encoding="utf-8")
            + '\n[scanning.test.baseline]\nfetch_command = "cp ../baseline.tar.gz {dest}"\n',
            encoding="utf-8",
        )
        (scratch / ".gitignore").write_text(".results/\n.elspais/\n", encoding="utf-8")
        env = {
            **{k: v for k, v in os.environ.items() if not k.startswith("GIT_")},
            "GIT_AUTHOR_NAME": "t",
            "GIT_AUTHOR_EMAIL": "t@example.com",
            "GIT_COMMITTER_NAME": "t",
            "GIT_COMMITTER_EMAIL": "t@example.com",
        }

        def git(cwd, *args):
            subprocess.run(["git", *args], cwd=cwd, env=env, check=True, capture_output=True)

        git(scratch, "init", "-q", "-b", "main")
        git(scratch, "add", "-A")
        git(scratch, "commit", "-q", "-m", "fixture")
        archive = tmp_path / "base" / "baseline.tar.gz"
        pack = ("baseline", "pack", "--out", str(archive), "--targets", "stub")

        refused = run_elspais(*pack, cwd=scratch)
        assert refused.returncode == 1
        assert "target stub: no Result Fingerprint records a run of it" in refused.stderr

        self._record(scratch)
        packed = run_elspais(*pack, cwd=scratch)
        assert packed.returncode == 0, packed.stderr

        clone = tmp_path / "base" / "clone"
        git(tmp_path, "clone", "-q", str(scratch), str(clone))
        fetched = run_elspais("baseline", "fetch", cwd=clone)
        assert fetched.returncode == 0, fetched.stderr
        assert "stub: adopted" in fetched.stdout
        assert self._stale(clone).get("passed") is True

        again = run_elspais("baseline", "fetch", cwd=clone)
        assert again.returncode == 0
        assert "stub: skipped" in again.stdout


class TestUnitsRetainResults:
    """A target declaring units executes only the test files whose evidence changed.

    Each test runs against a fresh copy of the fixture whose added target runs
    a stand-in runner over the test files it is handed, writing one result
    line per test.

    Verifies: REQ-d00333-A+B+I, REQ-d00323-M+O+P, REQ-d00249-O
    """

    _RUNNER = (
        "import json, os, pathlib, re, sys\n"
        "out = pathlib.Path(os.environ['ELSPAIS_TARGET_OUTPUT'])\n"
        "paths = []\n"
        "for arg in sys.argv[1:]:\n"
        "    p = pathlib.Path(arg)\n"
        "    paths += sorted(p.rglob('test_*.py')) if p.is_dir() else [p]\n"
        "lines = []\n"
        "for p in paths:\n"
        "    for n, text in enumerate(p.read_text().splitlines(), 1):\n"
        "        m = re.match(r'def (test_\\w+)', text)\n"
        "        if m:\n"
        "            lines.append(json.dumps({'target': 'units', 'file': p.as_posix(),\n"
        "                'line': n, 'name': m.group(1), 'outcome': 'passed'}))\n"
        "(out / 'results.jsonl').write_text(''.join(l + '\\n' for l in lines))\n"
        "print('ran', *[p.as_posix() for p in paths])\n"
    )

    @classmethod
    def _copy(cls, tmp_path, *, cli_ttl: int = 0):
        scratch = tmp_path / "repo"
        scratch.mkdir()
        load_fixture("e2e-standard", scratch)
        runner = tmp_path / "runner.py"
        runner.write_text(cls._RUNNER, encoding="utf-8")
        toml = scratch / ".elspais.toml"
        text = toml.read_text(encoding="utf-8").replace("cli_ttl = 2\n", f"cli_ttl = {cli_ttl}\n")
        text += (
            "\n[[scanning.test.targets]]\n"
            'name = "units"\n'
            'reporter = "evidence-snapshot"\n'
            'results = "results.jsonl"\n'
            f"command = 'python {runner} {{selection}}'\n"
            "\n[scanning.test.targets.units]\n"
            'dependencies = { source = "declared" }\n'
            'full_selection = "tests"\n'
        )
        toml.write_text(text, encoding="utf-8")
        return scratch

    @staticmethod
    def _test(scratch, *args):
        return run_elspais(
            "test", "--targets", "units", *args, cwd=scratch, env={"PYTHONDONTWRITEBYTECODE": "1"}
        )

    # Verifies: REQ-d00333-A+B, REQ-d00249-O, REQ-d00323-M+O+P
    def test_a_changed_test_file_executes_alone_and_the_rest_are_retained(self, tmp_path):
        scratch = self._copy(tmp_path)
        first = self._test(scratch, "--stale-only")
        assert first.returncode == 0, first.stderr
        assert "ran tests/test_auth.py tests/test_notifications.py" in first.stderr + first.stdout

        auth = scratch / "tests" / "test_auth.py"
        auth.write_text(auth.read_text(encoding="utf-8") + "\n", encoding="utf-8")
        second = self._test(scratch, "--stale-only")

        assert second.returncode == 0, second.stderr
        assert "units: units: 1 of 2 test files; 1 retained" in second.stderr
        assert "ran tests/test_auth.py\n" in second.stderr + second.stdout

        out = run_elspais("checks", "--tests", "--format", "json", "--lenient", cwd=scratch)
        checks = {c["name"]: c for c in json.loads(out.stdout)["checks"]}
        (finding,) = checks["tests.retained_results"]["findings"]
        assert "target units: 1 result(s) retained" in finding["message"]
        assert "tests/test_notifications.py" in finding["related"][0]
        assert "retained from the run of" in finding["related"][0]

        summary = run_elspais("summary", cwd=scratch)
        assert "units (REQ): 1 result(s) executed, 1 retained" in summary.stdout

    # Verifies: REQ-d00333-I
    def test_a_full_stale_only_run_executes_every_test_and_full_alone_is_refused(self, tmp_path):
        scratch = self._copy(tmp_path)
        assert self._test(scratch, "--stale-only").returncode == 0
        auth = scratch / "tests" / "test_auth.py"
        auth.write_text(auth.read_text(encoding="utf-8") + "\n", encoding="utf-8")

        refused = self._test(scratch, "--full")
        assert refused.returncode == 2
        assert "Add --stale-only, or drop --full" in refused.stderr

        full = self._test(scratch, "--stale-only", "--full")
        assert full.returncode == 0, full.stderr
        assert "every test file: the run asks to execute every test (--full)" in full.stderr
        assert "ran tests/test_auth.py tests/test_notifications.py" in full.stderr + full.stdout

    # Verifies: REQ-d00311-R
    def test_a_daemon_answers_a_changed_environment_without_a_file_changing(self, tmp_path):
        scratch = self._copy(tmp_path, cli_ttl=2)
        version = tmp_path / "tool-version.txt"
        version.write_text("1.0\n", encoding="utf-8")
        toml = scratch / ".elspais.toml"
        toml.write_text(
            toml.read_text(encoding="utf-8").replace(
                'name = "units"\n',
                'name = "units"\n'
                f'environment_probes = [{{ name = "tool", command = "cat {version}" }}]\n',
            ),
            encoding="utf-8",
        )
        assert self._test(scratch).returncode == 0

        def stale():
            out = run_elspais("checks", "--tests", "--format", "json", "--lenient", cwd=scratch)
            data = json.loads(out.stdout)
            return next(c for c in data["checks"] if c["name"] == "tests.results_stale")

        assert stale()["passed"] is True
        version.write_text("2.0\n", encoding="utf-8")

        check = stale()
        assert check["passed"] is False
        assert any("environment probe 'tool'" in f["message"] for f in check["findings"])
        served = run_elspais("checks", "--tests", "--lenient", cwd=scratch)
        assert "via daemon" in served.stdout, "the answers did not come from a daemon"

    _DART_RUNNER = (
        "import json, os, pathlib, re, sys\n"
        "out = pathlib.Path(os.environ['ELSPAIS_TARGET_OUTPUT'])\n"
        "paths = []\n"
        "for arg in sys.argv[1:]:\n"
        "    p = pathlib.Path(arg)\n"
        "    paths += sorted(p.rglob('*_test.dart')) if p.is_dir() else [p]\n"
        "lines = []\n"
        "for p in paths:\n"
        "    for n, text in enumerate(p.read_text().splitlines(), 1):\n"
        "        m = re.match(r\"\\s*test\\('(\\w+)'\", text)\n"
        "        if m:\n"
        "            lines.append(json.dumps({'target': 'units', 'file': p.as_posix(),\n"
        "                'line': n, 'name': m.group(1), 'outcome': 'passed'}))\n"
        "(out / 'results.jsonl').write_text(''.join(l + '\\n' for l in lines))\n"
        "print('ran', *[p.as_posix() for p in paths])\n"
    )

    # Verifies: REQ-d00333-B+C
    def test_a_dart_library_edit_executes_only_the_test_files_importing_it(self, tmp_path):
        scratch = self._copy(tmp_path)
        (tmp_path / "runner.py").write_text(self._DART_RUNNER, encoding="utf-8")
        toml = scratch / ".elspais.toml"
        text = toml.read_text(encoding="utf-8")
        text = text.replace(
            'directories = ["tests"]\nfile_patterns = ["test_*.py", "*_test.py"]\n',
            'directories = ["dart/test"]\nfile_patterns = ["*_test.dart"]\n',
        )
        text = text.replace('source = "declared"', 'source = "imports:dart"')
        text = text.replace('full_selection = "tests"', 'full_selection = "dart/test"')
        # The SDK the tests load is environment, which a probe covers.
        text = text.replace(
            'name = "units"\n',
            'name = "units"\nenvironment_probes = [{ name = "sdk", command = "echo 3" }]\n',
        )
        toml.write_text(text, encoding="utf-8")
        # The package: two test files, each importing its own library file,
        # and a package configuration agreeing with its pubspec.
        files = {
            "pubspec.yaml": "name: app\n",
            "pubspec.lock": "packages: {}\n",
            "lib/a.dart": "int a = 1;\n",
            "lib/b.dart": "int b = 1;\n",
            ".dart_tool/package_config.json": json.dumps(
                {
                    "configVersion": 2,
                    "packages": [{"name": "app", "rootUri": "../", "packageUri": "lib/"}],
                }
            ),
        }
        for name in ("a", "b"):
            files[f"test/{name}_test.dart"] = (
                f"import 'package:app/{name}.dart';\n\n"
                "void main() {\n"
                "  // Verifies: REQ-d00001-A\n"
                f"  test('{name}', () {{}});\n"
                "}\n"
            )
        for rel, body in files.items():
            path = scratch / "dart" / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(body, encoding="utf-8")

        first = self._test(scratch, "--stale-only")
        assert first.returncode == 0, first.stderr
        assert "ran dart/test/a_test.dart dart/test/b_test.dart" in first.stderr + first.stdout
        assert "no dependency evidence" not in first.stderr

        (scratch / "dart" / "lib" / "a.dart").write_text("int a = 2;\n", encoding="utf-8")
        second = self._test(scratch, "--stale-only")

        assert second.returncode == 0, second.stderr
        assert "units: units: 1 of 2 test files; 1 retained" in second.stderr
        assert "ran dart/test/a_test.dart\n" in second.stderr + second.stdout


class TestServedGraphReadsResultsWrittenWhileServing:
    """Results a run writes while the daemon serves the project reach the
    daemon's answers, without restarting it. Runs against the shared project
    so the daemon that answers is the one that was already serving.

    Verifies: REQ-d00313-A, REQ-d00313-B, REQ-d00313-D, REQ-d00311-N, REQ-d00283-S
    """

    _SOURCE = re.compile(r"via daemon \(port (\d+)(?:, started ([^,)]+))?")

    @classmethod
    def _served_by(cls, project) -> tuple[str, str | None]:
        """The port and start time of the daemon that answered."""
        out = run_elspais("checks", "--tests", "--lenient", cwd=project)
        found = cls._SOURCE.search(out.stdout or "")
        assert found, f"answer did not come from a daemon: {out.stdout!r} {out.stderr!r}"
        return found.group(1), found.group(2)

    @staticmethod
    def _checks(project) -> dict:
        out = run_elspais("checks", "--tests", "--format", "json", "--lenient", cwd=project)
        assert out.returncode == 0, f"stdout={out.stdout!r} stderr={out.stderr!r}"
        data = json.loads(out.stdout)
        return {c["name"]: c for c in data.get("checks", [])}

    @staticmethod
    def _names_stub(check: dict) -> bool:
        return any("stub" in f.get("message", "") for f in check.get("findings") or [])

    @classmethod
    def _await(cls, project, condition, what: str) -> dict:
        """Ask until *condition* holds; the daemon checks the disk at most once a second."""
        import time

        deadline = time.monotonic() + 15
        checks = cls._checks(project)
        while not condition(checks) and time.monotonic() < deadline:
            time.sleep(0.5)
            checks = cls._checks(project)
        assert condition(checks), f"{what}: {json.dumps(checks, indent=1)}"
        return checks

    # Verifies: REQ-d00313-A+B+D, REQ-d00311-N, REQ-d00283-S
    def test_results_written_while_serving_are_read_by_the_same_daemon(self, project):
        serving = self._served_by(project)
        before = self._checks(project)
        assert self._names_stub(before["tests.not_run"]), before["tests.not_run"]

        started = run_elspais("fingerprint", "start", "stub", cwd=project)
        assert started.returncode == 0, started.stderr
        (project / ".results" / "stub" / "test-results.json").write_text(
            json.dumps(
                {
                    "created_at": "fixture",
                    "summary": {"passed": 1, "failed": 0, "total": 1},
                    "tests": [
                        {"nodeid": "test_stub::test_ok", "outcome": "passed", "duration": 0.001}
                    ],
                }
            )
        )
        running = self._await(
            project,
            lambda c: self._names_stub(c.get("tests.run_in_progress", {})),
            "a started run was not reported as in progress",
        )
        assert running["tests.results"]["message"].startswith("No results ingested")

        finished = run_elspais("fingerprint", "finish", "stub", cwd=project)
        assert finished.returncode == 0, finished.stderr
        after = self._await(
            project,
            lambda c: not c["tests.results"]["message"].startswith("No results ingested"),
            "results written while the daemon served were never read",
        )

        assert not self._names_stub(after["tests.ingestion_fault"])
        assert not self._names_stub(after["tests.not_run"])
        assert not self._names_stub(after["tests.run_in_progress"])
        assert self._served_by(project) == serving, "the daemon was replaced, not refreshed"

    @classmethod
    def _record_stub_run(cls, project) -> None:
        """Record a run of the stub target at the commit the project is at now."""
        started = run_elspais("fingerprint", "start", "stub", cwd=project)
        assert started.returncode == 0, started.stderr
        (project / ".results" / "stub" / "test-results.json").write_text(
            json.dumps(
                {
                    "created_at": "fixture",
                    "summary": {"passed": 1, "failed": 0, "total": 1},
                    "tests": [
                        {"nodeid": "test_stub::test_ok", "outcome": "passed", "duration": 0.001}
                    ],
                }
            )
        )
        finished = run_elspais("fingerprint", "finish", "stub", cwd=project)
        assert finished.returncode == 0, finished.stderr

    @staticmethod
    def _summary(project) -> dict:
        out = run_elspais("summary", "--format", "json", cwd=project)
        assert out.returncode == 0, f"stdout={out.stdout!r} stderr={out.stderr!r}"
        return json.loads(out.stdout)

    @classmethod
    def _await_summary(cls, project, condition, what: str) -> dict:
        """Ask until *condition* holds of a summary the daemon answered."""
        import time

        deadline = time.monotonic() + 15
        data = cls._summary(project)
        while not condition(data) and time.monotonic() < deadline:
            time.sleep(0.5)
            data = cls._summary(project)
        assert condition(data), f"{what}: {json.dumps(data, indent=1)}"
        assert data["graph_source"]["type"] != "local", "the summary was not served by a daemon"
        return data

    # Verifies: REQ-d00313-E
    def test_a_commit_made_while_serving_carries_the_results_the_same_daemon_read(self, project):
        from tests.core.graph_test_helpers import advance_commit

        self._record_stub_run(project)
        serving = self._served_by(project)
        self._await(
            project,
            lambda c: not c["tests.results"]["message"].startswith("No results ingested"),
            "the recorded run was never read",
        )
        fresh = self._await_summary(
            project,
            lambda d: not d.get("carried_result_targets"),
            "a result produced at the served commit was reported as carried",
        )
        port = fresh["graph_source"]["port"]

        advance_commit(project)
        carried = self._await_summary(
            project,
            lambda d: d.get("carried_result_targets") == 1,
            "a commit made while serving left the results reported as fresh",
        )
        assert carried["total_result_targets"] == 1
        assert carried["graph_source"]["port"] == port

        # A run at the new commit makes the results fresh again, for later tests.
        self._record_stub_run(project)
        self._await_summary(
            project,
            lambda d: not d.get("carried_result_targets"),
            "a run recorded at the new commit was reported as carried",
        )
        assert self._served_by(project) == serving, "the daemon was replaced, not refreshed"


# ===================================================================
# Group 7: the line coverage reports a finished run leaves
# ===================================================================


class TestLineCoverageReports:
    """A finished run records its target's line coverage and reports it.

    Verifies: REQ-d00334-A+B
    """

    @staticmethod
    def _copy_with_coverage(scratch, project):
        TestStaleResultsWarning._results_without_a_run(scratch, project)
        toml = scratch / ".elspais.toml"
        text = toml.read_text(encoding="utf-8")
        marker = 'name = "stub"\n'
        assert text.count(marker) == 1 and text.count("cli_ttl = 2\n") == 1
        text = text.replace("cli_ttl = 2\n", "cli_ttl = 0\n")
        coverage = 'coverage = "lcov.info"\ncoverage_format = "lcov"\n'
        toml.write_text(text.replace(marker, marker + coverage), encoding="utf-8")

    # Verifies: REQ-d00334-A+B
    def test_a_recorded_run_leaves_its_record_and_both_reports(self, tmp_path, project):
        from pathlib import Path

        scratch = tmp_path / "coverage"
        self._copy_with_coverage(scratch, project)
        started = run_elspais("fingerprint", "start", "stub", cwd=scratch)
        assert started.returncode == 0, started.stderr
        folder = Path(started.stdout.strip())
        assert folder == (scratch / ".results" / "stub").resolve()
        (folder / "lcov.info").write_text(
            "SF:src/auth.py\nDA:1,1\nDA:2,0\nLF:2\nLH:1\nend_of_record\n", encoding="utf-8"
        )

        finished = run_elspais("fingerprint", "finish", "stub", cwd=scratch)
        assert finished.returncode == 0, finished.stderr

        assert (folder / ".elspais-coverage.json").is_file()
        area_report = folder / ".elspais-coverage.info"
        assert area_report.is_file()
        assert "SF:src/auth.py\nDA:1,1\nDA:2,0\n" in area_report.read_text(encoding="utf-8")
        combined = scratch / ".results" / ".elspais-coverage.info"
        assert combined.is_file()
        assert "SF:src/auth.py\n" in combined.read_text(encoding="utf-8")

    # Verifies: REQ-d00334-A+B
    def test_a_stale_only_run_leaves_the_combined_report_each_time(self, tmp_path, project):
        scratch = tmp_path / "coverage-run"
        self._copy_with_coverage(scratch, project)
        toml = scratch / ".elspais.toml"
        text = toml.read_text(encoding="utf-8")
        # The stub's command also writes an LCOV file for src/auth.py.
        ending = ')\\""\n'
        assert text.count(ending) == 1
        lcov = "; (p/'lcov.info').write_text('SF:src/auth.py\\\\nDA:1,1\\\\nend_of_record\\\\n')"
        toml.write_text(text.replace(ending, ")" + lcov + ending[1:]), encoding="utf-8")
        combined = scratch / ".results" / ".elspais-coverage.info"

        first = run_elspais("test", "--stale-only", "--targets", "stub", cwd=scratch)
        assert first.returncode == 0, first.stderr
        assert combined.is_file()
        assert "SF:src/auth.py\n" in combined.read_text(encoding="utf-8")

        source = scratch / "src" / "auth.py"
        source.write_text(source.read_text(encoding="utf-8") + "\n# edited\n", encoding="utf-8")

        second = run_elspais("test", "--stale-only", "--targets", "stub", cwd=scratch)
        assert second.returncode == 0, second.stderr
        assert combined.is_file()
        assert "SF:src/auth.py\n" in combined.read_text(encoding="utf-8")
