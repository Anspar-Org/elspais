# Validates REQ-d00086-A, REQ-d00086-B, REQ-d00086-C, REQ-d00086-D
"""Tests for elspais summary command.

Validates that the summary command produces correct level groupings
and supports all four output formats (text, markdown, json, csv).
Summary is level-aggregated only; per-requirement detail is in the trace command.
"""

from __future__ import annotations

import csv
import io
import json
import shutil
from pathlib import Path

import pytest

from elspais.commands.summary import DEFAULT_VALUES, _pct, render_summary
from elspais.graph.aggregation import collect_coverage
from elspais.graph.builder import TraceGraph
from elspais.graph.GraphNode import GraphNode, NodeKind
from elspais.graph.metrics import RollupMetrics
from elspais.graph.values import header_for as _header
from tests.core.graph_test_helpers import commit_tree, record_run

_INTEGRATES_FIX = Path(__file__).parents[1] / "fixtures" / "e2e-integrates"


def _federate_integrates(tmp_path):
    """Federate the e2e-integrates fixture with a verified library REQ.

    Mirrors the proven recipe in tests/unit/graph/test_integrates_by_associate.py:
    APP-d00001 integrates LIB-d00007; we give the library REQ a passing test so
    its verified dimension is non-zero, then recompute the library's own metrics.
    """
    from elspais.config import get_config
    from elspais.graph.annotators import annotate_coverage
    from elspais.graph.factory import build_graph
    from elspais.graph.relations import EdgeKind

    dest = tmp_path / "proj"
    shutil.copytree(_INTEGRATES_FIX, dest)
    fed = build_graph(
        config=get_config(None, dest / "app"),
        repo_root=dest / "app",
        scan_code=False,
        scan_tests=False,
    )
    # A member is reached by the namespace it owns, not by its display label.
    lib_graph = fed.repo_for("LIB-d00007").graph
    lib_req = lib_graph._index["LIB-d00007"]
    test = GraphNode(id="LIB-test-1", kind=NodeKind.TEST, label="test_append_only")
    result = GraphNode(id="LIB-test-1::result", kind=NodeKind.RESULT, label="result")
    result.set_field("status", "passed")
    test.link(result, EdgeKind.YIELDS)
    lib_req.link(test, EdgeKind.VERIFIES, ["A"])
    lib_graph._index[test.id] = test
    annotate_coverage(lib_graph)
    return fed


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_graph() -> TraceGraph:
    """Create a minimal empty TraceGraph."""
    return TraceGraph()


def _add_requirement(
    graph: TraceGraph,
    req_id: str,
    title: str = "Requirement Title",
    level: str = "prd",
    status: str = "Active",
    *,
    as_root: bool = True,
) -> GraphNode:
    """Add a REQUIREMENT node with level and status set."""
    node = GraphNode(req_id, NodeKind.REQUIREMENT, label=title)
    node.set_field("level", level)
    node.set_field("status", status)
    graph._index[req_id] = node
    if as_root:
        graph._roots.append(node)
    return node


def _synthetic_immediate_direct(total: int, covered: float) -> dict[str, float]:
    """Synthetic per-label immediate-direct credit summing to ``covered``.

    ``_set_rollup`` only knows an assertion COUNT, not real per-assertion
    labels, so this fabricates labels A, B, C... and credits the first
    ``covered`` of them at full value (REQ-d00069-M) -- enough for
    ``CoverageDimension.covered`` (the REQ-d00069-N total the CLI now
    headlines) to equal the legacy ``direct``/``indirect`` figure these
    fixtures set, since none of them model conducted or blanket evidence.
    """
    labels = [chr(65 + i) for i in range(total)]
    out: dict[str, float] = {}
    whole = int(covered)
    for lbl in labels[:whole]:
        out[lbl] = 1.0
    frac = covered - whole
    if frac > 1e-9 and whole < len(labels):
        out[labels[whole]] = frac
    return out


def _set_rollup(
    node: GraphNode,
    total: int = 0,
    covered: int = 0,
    tested: int = 0,
    validated: int = 0,
    has_failures: bool = False,
) -> None:
    """Attach a RollupMetrics to a node."""
    from elspais.graph.metrics import CoverageDimension

    rm = RollupMetrics(
        total_assertions=total,
        implemented=CoverageDimension(
            total=total,
            immediate_direct_by_label=_synthetic_immediate_direct(total, covered),
        ),
        tested=CoverageDimension(
            total=total,
            immediate_direct_by_label=_synthetic_immediate_direct(total, tested),
        ),
        verified=CoverageDimension(
            total=total,
            has_failures=has_failures,
            immediate_direct_by_label=_synthetic_immediate_direct(total, validated),
        ),
    )
    node.set_metric("rollup_metrics", rm)


def _build_mixed_graph() -> TraceGraph:
    """Build a graph with PRD, OPS, DEV requirements for multi-level tests.

    Layout:
      PRD: REQ-p00001 (3 assertions, 2 implemented, 1 tested, 1 passing)
           REQ-p00002 (2 assertions, 2 implemented, 2 tested, 0 passing)
      OPS: REQ-o00001 (4 assertions, 3 implemented, 2 tested, 2 passing)
      DEV: REQ-d00001 (1 assertion, 1 implemented, 1 tested, 1 passing)
           REQ-d00002 (Draft - should be excluded)
           REQ-d00003 (Deprecated - should be excluded)
    """
    graph = _make_graph()

    # PRD
    p1 = _add_requirement(graph, "REQ-p00001", "PRD Req One", level="prd")
    _set_rollup(p1, total=3, covered=2, tested=1, validated=1)

    p2 = _add_requirement(graph, "REQ-p00002", "PRD Req Two", level="prd")
    _set_rollup(p2, total=2, covered=2, tested=2, validated=0)

    # OPS
    o1 = _add_requirement(graph, "REQ-o00001", "OPS Req One", level="ops")
    _set_rollup(o1, total=4, covered=3, tested=2, validated=2)

    # DEV
    d1 = _add_requirement(graph, "REQ-d00001", "DEV Req One", level="dev")
    _set_rollup(d1, total=1, covered=1, tested=1, validated=1)

    d2 = _add_requirement(graph, "REQ-d00002", "DEV Draft", level="dev", status="Draft")
    _set_rollup(d2, total=2, covered=2, tested=2, validated=2)

    d3 = _add_requirement(graph, "REQ-d00003", "DEV Deprecated", level="dev", status="Deprecated")
    _set_rollup(d3, total=1, covered=1, tested=1, validated=1)

    return graph


# ===========================================================================
# Section: collect_coverage data structure
# ===========================================================================


class TestCollectCoverage:
    """The shared coverage payload: its shape, and the level groups it forms."""

    # Verifies: REQ-d00086-D
    def test_collect_coverage_returns_level_rows_and_exclusion_tally(self):
        """The report reads its figures from the shared aggregate rather than
        computing its own: ``collect_coverage`` is that function, and it
        answers with the level rows and the withheld-status tally.

        An empty graph still yields the configured level rows at zero and an
        empty exclusion tally, so a caller gets the same payload shape whether
        or not there is anything to report.
        """
        graph = _make_graph()
        data = collect_coverage(graph)

        assert "levels" in data
        assert "excluded" in data
        assert isinstance(data["levels"], list)
        assert isinstance(data["excluded"], dict)
        assert len(data["levels"]) == 3
        # Internal payload field: `total` here, published as `requirements`.
        assert all(lv["total"] == 0 for lv in data["levels"])
        assert data["excluded"] == {}

    # Verifies: REQ-d00281-A, REQ-d00281-E
    def test_configured_levels_form_groups_in_rank_order_when_unused(self):
        """The configured ``[levels]`` keys each form a group, in rank order,
        even where no requirement carries them.

        REQ-d00281-A is a floor — every level a reported requirement carries
        SHALL form a group — and ``level_group_keys()`` satisfies it with a
        union of the configured keys and the carried ones, so the configured
        three survive an empty graph. The order is REQ-d00281-E's: configured
        keys in the rank order the config gave them. This is NOT a claim that a
        report has exactly three groups; a requirement carrying an undefined
        level adds a fourth, ordered after these.
        """
        graph = _make_graph()
        data = collect_coverage(graph)

        assert [lv["level"] for lv in data["levels"]] == ["PRD", "OPS", "DEV"]

    # Verifies: REQ-d00086-A
    def test_collect_coverage_carries_no_per_requirement_rows(self):
        """Coverage data no longer includes per-requirement rows."""
        graph = _make_graph()
        _add_requirement(graph, "REQ-p00001", "Test", level="prd")
        data = collect_coverage(graph)
        assert "requirements" not in data


# ===========================================================================
# Section: Level grouping
# ===========================================================================


class TestLevelGrouping:
    """Validates REQ-d00086-A: Group by level (PRD, OPS, DEV) with counts and percentages."""

    # Verifies: REQ-d00086-A
    def test_REQ_d00086_A_groups_by_level(self):
        """Requirements are grouped into correct level buckets."""
        graph = _build_mixed_graph()
        data = collect_coverage(graph)

        prd, ops, dev = data["levels"]

        assert prd["level"] == "PRD"
        assert prd["total"] == 2

        assert ops["level"] == "OPS"
        assert ops["total"] == 1

        # DEV: 1 active req (d00002=Draft, d00003=Deprecated excluded)
        assert dev["level"] == "DEV"
        assert dev["total"] == 1

    # Verifies: REQ-d00086-A
    def test_REQ_d00086_A_level_assertion_counts(self):
        """Level summaries aggregate assertion counts from child requirements."""
        graph = _build_mixed_graph()
        data = collect_coverage(graph)

        prd, ops, dev = data["levels"]

        # PRD: p00001(3) + p00002(2) = 5 total assertions
        assert prd["total_assertions"] == 5
        assert prd["implemented_total_covered"] == 4  # 2 + 2
        assert prd["tested_total_covered"] == 3  # 1 + 2
        assert prd["passing_total_covered"] == 1  # 1 + 0

        # OPS: o00001 only
        assert ops["total_assertions"] == 4
        assert ops["implemented_total_covered"] == 3
        assert ops["tested_total_covered"] == 2
        assert ops["passing_total_covered"] == 2

        # DEV: d00001 only (d00002 Draft excluded, d00003 Deprecated excluded)
        assert dev["total_assertions"] == 1
        assert dev["implemented_total_covered"] == 1
        assert dev["tested_total_covered"] == 1
        assert dev["passing_total_covered"] == 1

    # Verifies: REQ-d00086-A
    def test_REQ_d00086_A_with_code_refs_count(self):
        """with_code_refs counts reqs that have at least one implemented assertion."""
        graph = _build_mixed_graph()
        data = collect_coverage(graph)

        prd, ops, dev = data["levels"]

        assert prd["with_code_refs"] == 2
        assert ops["with_code_refs"] == 1
        assert dev["with_code_refs"] == 1

    # Verifies: REQ-d00086-A
    def test_REQ_d00086_A_with_test_refs_count(self):
        """with_test_refs counts reqs that have at least one validated assertion."""
        graph = _build_mixed_graph()
        data = collect_coverage(graph)

        prd, ops, dev = data["levels"]

        assert prd["with_test_refs"] == 2
        assert ops["with_test_refs"] == 1
        assert dev["with_test_refs"] == 1

    # Verifies: REQ-d00086-A
    def test_REQ_d00086_A_with_passing_count(self):
        """with_passing counts reqs that have at least one passing assertion."""
        graph = _build_mixed_graph()
        data = collect_coverage(graph)

        prd, ops, dev = data["levels"]

        assert prd["with_passing"] == 1  # only p00001 has passing > 0
        assert ops["with_passing"] == 1
        assert dev["with_passing"] == 1

    # Verifies: REQ-d00086-A
    def test_REQ_d00086_A_empty_level(self):
        """Levels with no requirements have zero counts."""
        graph = _make_graph()
        _add_requirement(graph, "REQ-p00001", "Solo", level="prd")

        data = collect_coverage(graph)
        prd, ops, dev = data["levels"]

        assert prd["total"] == 1
        assert ops["total"] == 0
        assert dev["total"] == 0
        assert ops["total_assertions"] == 0


# ===========================================================================
# Section: Draft/Deprecated exclusion
# ===========================================================================


class TestStatusExclusion:
    """Validates REQ-d00086-A: Draft and Deprecated requirements are excluded."""

    # Verifies: REQ-d00086-A
    def test_REQ_d00086_A_excludes_draft_from_counts(self):
        """Draft requirements are excluded from level counts."""
        graph = _make_graph()
        _add_requirement(graph, "REQ-d00001", "Active", level="dev", status="Active")
        draft = _add_requirement(graph, "REQ-d00002", "Draft", level="dev", status="Draft")
        _set_rollup(draft, total=5, covered=5, tested=5, validated=5)

        data = collect_coverage(graph)
        dev = data["levels"][2]

        assert dev["total"] == 1
        assert dev["total_assertions"] == 0

    # Verifies: REQ-d00086-A
    def test_REQ_d00086_A_excludes_deprecated_from_counts(self):
        """Deprecated requirements are excluded from level counts."""
        graph = _make_graph()
        _add_requirement(graph, "REQ-d00001", "Active", level="dev", status="Active")
        dep = _add_requirement(graph, "REQ-d00003", "Deprecated", level="dev", status="Deprecated")
        _set_rollup(dep, total=3, covered=3, tested=3, validated=3)

        data = collect_coverage(graph)
        dev = data["levels"][2]

        assert dev["total"] == 1
        assert dev["total_assertions"] == 0


# ===========================================================================
# Section: Output format - Text
# ===========================================================================


class TestTextFormat:
    """Validates REQ-d00086-C: Text format output."""

    # Verifies: REQ-d00086-C
    def test_REQ_d00086_C_text_has_header(self):
        """Text output starts with 'Coverage Summary' header."""
        graph = _make_graph()
        data = collect_coverage(graph)
        output = render_summary(data, "text")

        assert output.startswith("Coverage Summary\n")

    # Verifies: REQ-d00086-C
    def test_REQ_d00086_C_text_level_summary(self):
        """Text output contains level summary section."""
        graph = _make_graph()
        node = _add_requirement(graph, "REQ-p00001", "Test", level="prd")
        _set_rollup(node, total=2, covered=1, tested=1, validated=1)

        data = collect_coverage(graph)
        output = render_summary(data, "text")

        assert "Summary by Level" in output
        assert "PRD:" in output
        assert "Implemented:" in output
        assert "Tested:" in output
        assert "Passing:" in output

    # Verifies: REQ-d00086-C
    def test_REQ_d00086_C_text_no_per_requirement_section(self):
        """Text output does not contain per-requirement section."""
        graph = _make_graph()
        node = _add_requirement(graph, "REQ-p00001", "My Requirement", level="prd")
        _set_rollup(node, total=2, covered=1, tested=1, validated=0)

        data = collect_coverage(graph)
        output = render_summary(data, "text")

        assert "Per-Requirement Coverage" not in output

    # Verifies: REQ-d00086-C
    def test_REQ_d00086_C_text_skips_empty_levels(self):
        """Text output skips levels with zero requirements."""
        graph = _make_graph()
        _add_requirement(graph, "REQ-p00001", "Only PRD", level="prd")

        data = collect_coverage(graph)
        output = render_summary(data, "text")

        assert "PRD:" in output
        assert "OPS:" not in output
        assert "DEV:" not in output


# ===========================================================================
# Section: Output format - Markdown
# ===========================================================================


class TestMarkdownFormat:
    """Validates REQ-d00086-C: Markdown format output."""

    # Verifies: REQ-d00086-C
    def test_REQ_d00086_C_markdown_has_heading(self):
        """Markdown output starts with '# Coverage Summary'."""
        graph = _make_graph()
        data = collect_coverage(graph)
        output = render_summary(data, "markdown")

        assert "# Coverage Summary" in output

    # Verifies: REQ-d00086-C, REQ-d00282-E+K
    def test_REQ_d00086_C_markdown_level_summary_table(self):
        """Markdown states one header per column of the default set, in order.

        The default set is everything this report offers: what a row is about,
        the two counts describing the group, then each dimension's total with
        the four measures behind it (REQ-d00258-A)."""
        graph = _make_graph()
        node = _add_requirement(graph, "REQ-p00001", "Test", level="prd")
        _set_rollup(node, total=2, covered=1, tested=1, validated=1)

        data = collect_coverage(graph)
        output = render_summary(data, "markdown")

        assert "## Summary by Level" in output
        header = next(ln for ln in output.splitlines() if ln.startswith("| Level"))
        cells = [c.strip() for c in header.strip("|").split("|")]
        assert cells[:6] == [
            "Level",
            "Active Requirements",
            "Assertions",
            "Implemented",
            "Implemented (cited by name here)",
            "Implemented (whole-requirement)",
        ], cells
        assert cells == [_header(k) for k in DEFAULT_VALUES]
        # Nothing rides beside a column: a figure states its own denominator
        # and its own proportion inside its own cell (REQ-d00282-E).
        assert "Implemented %" not in cells

    # Verifies: REQ-d00086-C
    def test_REQ_d00086_C_markdown_no_per_requirement_table(self):
        """Markdown output does not contain per-requirement table."""
        graph = _make_graph()
        node = _add_requirement(graph, "REQ-p00001", "Test", level="prd")
        _set_rollup(node, total=2, covered=1, tested=1, validated=1)

        data = collect_coverage(graph)
        output = render_summary(data, "markdown")

        assert "## Per-Requirement Coverage" not in output

    # Verifies: REQ-d00086-C
    def test_REQ_d00086_C_markdown_level_rows_pipe_delimited(self):
        """Markdown level rows use pipe delimiters."""
        graph = _make_graph()
        node = _add_requirement(graph, "REQ-p00001", "Test", level="prd")
        _set_rollup(node, total=2, covered=2, tested=1, validated=1)

        data = collect_coverage(graph)
        output = render_summary(data, "markdown")

        lines = output.split("\n")
        data_lines = [ln for ln in lines if "| PRD |" in ln]
        assert len(data_lines) >= 1
        assert data_lines[0].startswith("| ")
        assert data_lines[0].endswith(" |")


# ===========================================================================
# Section: Output format - JSON
# ===========================================================================


class TestJsonFormat:
    """Validates REQ-d00086-C: JSON format output."""

    # Verifies: REQ-d00086-C
    def test_REQ_d00086_C_json_has_levels_and_excluded(self):
        """JSON output contains 'levels' and 'excluded' keys."""
        graph = _build_mixed_graph()
        data = collect_coverage(graph)
        output = render_summary(data, "json")

        parsed = json.loads(output)
        assert "levels" in parsed
        assert "excluded" in parsed

    # Verifies: REQ-d00086-C
    def test_REQ_d00086_C_json_level_structure(self):
        """JSON level entries have expected fields."""
        graph = _make_graph()
        node = _add_requirement(graph, "REQ-p00001", "Test", level="prd")
        _set_rollup(node, total=3, covered=2, tested=1, validated=1)

        data = collect_coverage(graph)
        output = render_summary(data, "json")
        parsed = json.loads(output)

        prd = parsed["levels"][0]
        # Keyed by the value each figure is selected under, and a figure is the
        # object of its numbers -- the format decides the spelling, never which
        # values are stated (REQ-d00282-E).
        assert prd["level"] == "PRD"
        assert prd["requirements"] == 1
        assert prd["assertions"] == 3
        assert prd["implemented"]["count"] == 2
        assert prd["tested"]["count"] == 1
        assert prd["verified"]["count"] == 1

    # Verifies: REQ-d00086-C
    def test_REQ_d00086_C_json_excluded_counts(self):
        """JSON output includes excluded status counts."""
        graph = _build_mixed_graph()
        data = collect_coverage(graph)
        output = render_summary(data, "json")
        parsed = json.loads(output)

        assert parsed["excluded"]["Draft"] == 1
        assert parsed["excluded"]["Deprecated"] == 1


# ===========================================================================
# Section: Output format - CSV
# ===========================================================================


class TestCsvFormat:
    """Validates REQ-d00086-C: CSV format output."""

    # Verifies: REQ-d00258-V, REQ-d00069-L, REQ-d00258-A
    # Verifies: REQ-d00086-C
    def test_REQ_d00086_C_csv_has_correct_headers(self):
        """CSV output has the expected column headers."""
        graph = _make_graph()
        data = collect_coverage(graph)
        output = render_summary(data, "csv")

        reader = csv.reader(io.StringIO(output))
        headers = next(reader)

        # One header per stated column and nothing beside it: the same set,
        # in the same order, that markdown and JSON state (REQ-d00282-E).
        measure_headers = [
            "cited by name here",
            "whole-requirement",
            "conducted direct",
            "conducted indirect",
        ]
        expected_headers = ["Level", "Active Requirements", "Assertions"]
        for dimension in ("Implemented", "Tested", "Passing", "UAT Covered", "UAT Passed"):
            expected_headers.append(dimension)
            expected_headers.extend(f"{dimension} ({m})" for m in measure_headers)
        assert headers == expected_headers

    # Verifies: REQ-d00086-C
    def test_REQ_d00086_C_csv_row_count(self):
        """CSV has one header row plus one row per level."""
        graph = _build_mixed_graph()
        data = collect_coverage(graph)
        output = render_summary(data, "csv")

        reader = csv.reader(io.StringIO(output))
        rows = list(reader)

        # 1 header + 3 levels (PRD, OPS, DEV)
        assert len(rows) == 4

    # Verifies: REQ-d00258-U+V, REQ-d00069-N, REQ-d00258-A
    # Verifies: REQ-d00086-C
    def test_REQ_d00086_C_csv_row_values(self):
        """CSV data rows contain correct level summary values.

        Looked up by header name rather than position: REQ-d00069-L added
        measure columns between the dimension totals, so a positional index
        would silently start reading the wrong cell.
        """
        graph = _make_graph()
        node = _add_requirement(graph, "REQ-p00001", "CSV Req", level="prd")
        _set_rollup(node, total=4, covered=3, tested=2, validated=1)

        data = collect_coverage(graph)
        output = render_summary(data, "csv")

        reader = csv.DictReader(io.StringIO(output))
        row = next(reader)  # PRD row

        # Coverage counts are sums of per-assertion fractions (REQ-d00069-J)
        # sourced from DimensionSums (a float accumulator), so whole-number
        # counts render with a trailing ".0" in the raw machine formats
        # (CSV/JSON); only the text renderer uses fmt_assertion_count() to
        # strip it for human display. The headline is now the per-*Assertion*
        # TOTAL (REQ-d00069-N); this fixture credits everything as immediate
        # direct evidence, so it equals the legacy figure (REQ-d00258-A).
        assert row["Level"] == "PRD"
        assert row["Active Requirements"] == "1"
        assert row["Assertions"] == "4"
        # A figure, the assertions it was taken over and its proportion are one
        # fact and so one cell (REQ-d00282-E).
        assert row["Implemented"] == "3/4 (75.0%)"
        assert row["Implemented (cited by name here)"] == "3/4 (75.0%)"
        # The breakdown qualifies the Tested figure, so it rides inside the
        # Tested cell (REQ-d00258-V). Two assertions are tested; one of them
        # also has a passing result, the other is still awaiting one.
        assert row["Tested"] == "2/4 (50.0%) [1 passed, 0 failed, 1 awaiting a result]"
        assert row["Tested (cited by name here)"] == "2/4 (50.0%)"
        assert row["Passing"] == "1/4 (25.0%)"
        assert row["Passing (cited by name here)"] == "1/4 (25.0%)"

    # Verifies: REQ-d00086-C
    def test_REQ_d00086_C_csv_parseable(self):
        """CSV output is parseable by Python csv module without errors."""
        graph = _build_mixed_graph()
        data = collect_coverage(graph)
        output = render_summary(data, "csv")

        reader = csv.DictReader(io.StringIO(output))
        rows = list(reader)

        assert len(rows) == 3  # 3 levels
        for row in rows:
            int(row["Active Requirements"])
            total = int(row["Assertions"])
            # Coverage counts are fractional sums (REQ-d00069-J), stated over
            # the assertions of the group they were summed across
            # (REQ-d00258-P), with the proportion beside them.
            for dimension in ("Implemented", "Tested", "Passing"):
                cell = row[dimension].split(" [")[0]
                covered, _, rest = cell.partition("/")
                denominator, _, percent = rest.partition(" ")
                float(covered)
                assert int(denominator) == total
                assert percent.startswith("(") and percent.endswith("%)")


# ===========================================================================
# Section: _render format dispatch
# ===========================================================================


class TestRenderDispatch:
    """Validates REQ-d00086-C: Support text, markdown, json, csv formats."""

    # Verifies: REQ-d00086-C
    def test_REQ_d00086_C_render_text_default(self):
        """Unknown format falls back to text."""
        graph = _make_graph()
        data = collect_coverage(graph)
        output = render_summary(data, "unknown")

        assert "Coverage Summary" in output
        assert output == render_summary(data, "text")


# ===========================================================================
# Section: _pct helper
# ===========================================================================


class TestPctHelper:
    """Validates REQ-d00086-B: Percentage calculation helper."""

    # Verifies: REQ-d00086-B
    def test_REQ_d00086_B_pct_normal(self):
        """_pct computes correct percentage."""
        assert _pct(3, 10) == 30.0
        assert _pct(1, 3) == 33.3
        assert _pct(10, 10) == 100.0

    # Verifies: REQ-d00086-B
    def test_REQ_d00086_B_pct_zero_denom(self):
        """_pct returns 0.0 when denominator is zero."""
        assert _pct(0, 0) == 0.0
        assert _pct(5, 0) == 0.0

    # Verifies: REQ-d00086-B
    def test_REQ_d00086_B_pct_zero_num(self):
        """_pct returns 0.0 when numerator is zero."""
        assert _pct(0, 10) == 0.0


# ===========================================================================
# REQ-d00252-F: External integrations section + implemented crediting
# ===========================================================================


class TestSummaryIntegrations:
    """Validates REQ-d00252-F: summary surfaces per-associate Integrates rollup.

    Inherited coverage counts toward implemented status, and the report
    summarizes integrated requirements grouped by owning associate with a
    federation total.
    """

    # Verifies: REQ-d00252-F
    def test_REQ_d00252_F_external_integrations_section(self, tmp_path):
        """Text summary contains an External integrations section with a
        per-associate 'library' row and a 'total' row."""
        fed = _federate_integrates(tmp_path)
        data = collect_coverage(fed, config=None)
        text = render_summary(data, "text")

        assert "External integrations" in text
        names = [row["associate"] for row in data["integrations"]]
        assert "library" in names
        assert data["integration_total"] is not None
        assert data["integration_total"]["associate"] == "total"
        # Rendered rows present in text output.
        assert "library" in text
        assert "total" in text

    # Verifies: REQ-d00252-D
    def test_REQ_d00252_D_integrating_req_credited_implemented(self, tmp_path):
        """The integrating consumer requirement (APP-d00001) is credited as
        implemented in the main coverage classification, not a phantom gap."""
        fed = _federate_integrates(tmp_path)
        data = collect_coverage(fed, config=None)
        dev_levels = [lv for lv in data["levels"] if lv["level"] == "DEV"]
        assert dev_levels, "expected a DEV level row"
        # APP-d00001 has no local code refs but integrates a library REQ, so it
        # must count toward with_code_refs (implemented requirements).
        assert dev_levels[0]["with_code_refs"] >= 1

    # Verifies: REQ-d00252-F, REQ-d00258-K
    def test_REQ_d00258_K_integrations_header_is_passing(self, tmp_path):
        """The External integrations column header reads 'Passing', not the
        old 'verified (no lcov)' -- the figures come from tested_and_passing()
        and the permitted display terms (REQ-d00258-K) name that dimension
        'Passing', so the vocabulary matches the rest of the report."""
        fed = _federate_integrates(tmp_path)
        data = collect_coverage(fed, config=None)
        text = render_summary(data, "text")
        md = render_summary(data, "markdown")

        assert "no lcov" not in text
        assert "no lcov" not in md
        assert "passing" in text.lower()
        assert "Passing" in md

    # Verifies: REQ-d00252-D, REQ-d00252-F, REQ-d00277-C
    def test_REQ_d00252_F_lcov_only_library_is_not_passing_in_summary(self, tmp_path):
        """A library requirement whose only evidence is lcov_tested credit (no
        Verifies:-based result) contributes nothing to the passing column of
        the summary's per-associate integrations table. What propagates
        through federation is what the library's declared tests returned, and
        no test returned anything here -- so the row reads 0 of 1."""
        from elspais.graph.metrics import CoverageDimension

        dest = tmp_path / "proj"
        shutil.copytree(_INTEGRATES_FIX, dest)
        from elspais.config import get_config
        from elspais.graph.factory import build_graph

        fed = build_graph(
            config=get_config(None, dest / "app"),
            repo_root=dest / "app",
            scan_code=False,
            scan_tests=False,
        )
        lib_req = fed.repo_for("LIB-d00007").graph._index["LIB-d00007"]
        lib_req.set_metric(
            "rollup_metrics",
            RollupMetrics(
                total_assertions=1,
                verified=CoverageDimension(total=1),
                lcov_tested=CoverageDimension(
                    total=1,
                    immediate_direct_by_label={"A": 1.0},
                ),
            ),
        )

        data = collect_coverage(fed, config=None)
        by_name = {row["associate"]: row for row in data["integrations"]}
        assert by_name["library"]["verified_covered"] == 0
        assert by_name["library"]["verified_total"] == 1
        assert by_name["library"]["has_failures"] is False

    # Verifies: REQ-d00252-F, REQ-d00277-C
    def test_REQ_d00277_C_library_failures_flagged_in_summary(self, tmp_path):
        """A library with one passing and one failing declared test reads as
        covered on the covered/total figures alone. The summary must carry
        has_failures through to the integrations row/total and mark the
        rendered table so a partly-red library suite is never displayed as
        clean."""
        from elspais.graph.metrics import CoverageDimension

        dest = tmp_path / "proj"
        shutil.copytree(_INTEGRATES_FIX, dest)
        from elspais.config import get_config
        from elspais.graph.factory import build_graph

        fed = build_graph(
            config=get_config(None, dest / "app"),
            repo_root=dest / "app",
            scan_code=False,
            scan_tests=False,
        )
        lib_req = fed.repo_for("LIB-d00007").graph._index["LIB-d00007"]
        lib_req.set_metric(
            "rollup_metrics",
            RollupMetrics(
                total_assertions=2,
                verified=CoverageDimension(
                    total=2,
                    has_failures=True,
                    failing_labels={"A"},
                    immediate_direct_by_label={"B": 1.0},
                ),
            ),
        )

        data = collect_coverage(fed, config=None)
        by_name = {row["associate"]: row for row in data["integrations"]}
        assert by_name["library"]["verified_covered"] >= 1  # B's pass reads covered
        assert by_name["library"]["has_failures"] is True
        assert data["integration_total"]["has_failures"] is True

        # Rendered surfaces mark the failing row (text `!` marker + footnote,
        # markdown `!` marker + footnote).
        text = render_summary(dict(data), "text")
        assert "!" in text
        assert "failing test result" in text
        md = render_summary(dict(data), "markdown")
        assert "!" in md
        assert "failing test result" in md


# Verifies: REQ-d00277-C
class TestLineCoverageDoesNotCreditPassing:
    """The headline passing score counts what the declared tests returned;
    line-coverage credit reaches it from nowhere (REQ-d00254-B)."""

    def test_lcov_only_req_does_not_contribute_to_passing(self):
        """A requirement with only lcov_tested credit (no verified) adds
        nothing to passing_assertions and is not counted among the
        requirements with passing coverage."""
        from elspais.graph.metrics import CoverageDimension

        graph = _make_graph()
        req = _add_requirement(graph, "REQ-d00099", "LCOV Only", level="dev")
        # Set rollup with lcov_tested but NO verified credit
        rm = RollupMetrics(
            total_assertions=1,
            verified=CoverageDimension(total=1),
            lcov_tested=CoverageDimension(
                total=1,
                immediate_direct_by_label={"A": 1.0},
            ),
        )
        req.set_metric("rollup_metrics", rm)
        # The guard only guards if the lcov credit is REAL: an empty
        # lcov_tested would pass whether or not the code folded line coverage
        # into Passing.
        assert rm.lcov_tested.covered == 1.0
        assert rm.verified.covered == 0.0

        data = collect_coverage(graph)
        dev = next(lv for lv in data["levels"] if lv["level"] == "DEV")
        assert dev["passing_total_covered"] == 0, (
            "lcov_tested credit must not count toward headline passing"
        )
        assert dev["with_passing"] == 0


class TestFreshTargetsWiring:
    """Verifies REQ-d00254-I: --targets threads a fresh set into build_graph()."""

    @staticmethod
    def _make_project(tmp_path):
        spec_dir = tmp_path / "spec"
        spec_dir.mkdir()
        (spec_dir / "reqs.md").write_text(
            """\
### REQ-p00001: Test Req

**Level**: PRD | **Status**: Active

The system SHALL do something testable.

*End* *Test Req* | **Hash**: ________
""",
            encoding="utf-8",
        )
        config_path = tmp_path / ".elspais.toml"
        config_path.write_text(
            """\
version = 5

[project]
name = "fresh-targets"
namespace = "REQ"

[scanning.spec]
directories = ["spec"]

[[scanning.test.targets]]
name = "a"

[[scanning.test.targets]]
name = "b"
""",
            encoding="utf-8",
        )
        return config_path

    # Verifies: REQ-d00254-I
    def test_summary_targets_marks_fresh_set(self, tmp_path, monkeypatch, capsys):
        """--targets forces a local build and threads a fresh set into build_graph()."""
        import argparse

        import elspais.graph.factory as factory_mod
        from elspais.commands import summary

        config_path = self._make_project(tmp_path)

        captured: dict = {}
        original_build_graph = factory_mod.build_graph

        def spy(*a, **k):
            captured["fresh_targets"] = k.get("fresh_targets")
            return original_build_graph(*a, **k)

        monkeypatch.setattr(factory_mod, "build_graph", spy)

        args = argparse.Namespace(
            targets=["a"],
            format="json",
            config=config_path,
            spec_dir=None,
        )
        result = summary.run(args)

        assert result == 0
        assert captured["fresh_targets"] == {"a"}

    # Verifies: REQ-d00254-I
    def test_summary_no_targets_does_not_force_local_build(self, tmp_path, monkeypatch):
        """Absent --targets leaves the daemon-vs-local decision to _engine.call()."""
        import argparse

        from elspais.commands import summary

        captured: dict = {}

        def fake_engine_call(
            endpoint, params, compute_fn, skip_daemon=False, config_path=None, **kwargs
        ):
            captured["skip_daemon"] = skip_daemon
            return {"levels": [], "graph_source": {"type": "local"}}

        monkeypatch.setattr("elspais.commands._engine.call", fake_engine_call)

        args = argparse.Namespace(
            targets=None,
            format="json",
            config=None,
            spec_dir=None,
        )
        summary.run(args)

        assert captured["skip_daemon"] is False

    @staticmethod
    def _make_grouped_project(tmp_path):
        """Write a project that declares three groups. One target claims
        `uat`, and one target claims `slow`. No target claims `device`."""
        spec_dir = tmp_path / "spec"
        spec_dir.mkdir()
        (spec_dir / "reqs.md").write_text(
            """\
### REQ-p00001: Test Req

**Level**: PRD | **Status**: Active

The system SHALL do something testable.

*End* *Test Req* | **Hash**: ________
""",
            encoding="utf-8",
        )
        config_path = tmp_path / ".elspais.toml"
        config_path.write_text(
            """\
version = 5

[project]
name = "grouped-targets"
namespace = "REQ"

[scanning.spec]
directories = ["spec"]

[scanning.test.groups]
uat = "needs a live backend"
slow = "runs for over a minute"
device = "needs the device farm"

[[scanning.test.targets]]
name = "a"

[[scanning.test.targets]]
name = "b"
groups = ["uat"]

[[scanning.test.targets]]
name = "c"
groups = ["slow"]
""",
            encoding="utf-8",
        )
        return config_path

    @staticmethod
    def _spy_build_graph(monkeypatch) -> dict:
        import elspais.graph.factory as factory_mod

        captured: dict = {}
        original_build_graph = factory_mod.build_graph

        def spy(*a, **k):
            captured["fresh_targets"] = k.get("fresh_targets")
            return original_build_graph(*a, **k)

        monkeypatch.setattr(factory_mod, "build_graph", spy)
        return captured

    # Verifies: REQ-d00283-E+I
    @pytest.mark.parametrize(
        "targets,expected",
        [
            # A group name resolves to the targets claiming it.
            (["uat"], {"b"}),
            # A bare target name still names one target.
            (["a"], {"a"}),
            # One vocabulary, unioned: a target name beside a group name marks
            # both, rather than narrowing the group to that target.
            (["a", "uat"], {"a", "b"}),
            (["uat", "slow"], {"b", "c"}),
            # Repeated flags accumulate into the one list the selection reads.
            ([["a"], ["uat"]], {"a", "b"}),
        ],
    )
    def test_summary_targets_thread_the_resolved_set_into_build_graph(
        self, tmp_path, monkeypatch, targets, expected
    ):
        """--targets resolves through the group model before reaching the graph."""
        import argparse

        from elspais.commands import summary

        config_path = self._make_grouped_project(tmp_path)
        captured = self._spy_build_graph(monkeypatch)

        args = argparse.Namespace(
            targets=targets,
            format="json",
            config=config_path,
            spec_dir=None,
        )
        result = summary.run(args)

        assert result == 0
        assert captured["fresh_targets"] == expected

    # Verifies: REQ-d00254-I
    def test_summary_with_no_selection_marks_nothing_fresh(self, tmp_path, monkeypatch):
        """Naming neither selector marks nothing -- even with groups declared.

        `summary` executes no target; it reads whatever results are already on
        disk. The `default` group of REQ-d00283-D belongs to a run that
        *executes* targets, so resolving one here would have the tool state
        which targets were freshly run on the strength of a flag the caller
        never passed. Do not "fix" this back to the default set.
        """
        import argparse

        from elspais.commands import summary

        config_path = self._make_grouped_project(tmp_path)
        built = self._spy_build_graph(monkeypatch)

        called: dict = {}

        def fake_engine_call(
            endpoint, params, compute_fn, skip_daemon=False, config_path=None, **kwargs
        ):
            called["skip_daemon"] = skip_daemon
            return {"levels": [], "graph_source": {"type": "local"}}

        monkeypatch.setattr("elspais.commands._engine.call", fake_engine_call)

        args = argparse.Namespace(
            targets=None,
            format="json",
            config=config_path,
            spec_dir=None,
        )

        assert summary.run(args) == 0
        assert called["skip_daemon"] is False, "marking nothing must not force a local build"
        assert "fresh_targets" not in built, "an absent selector marks no fresh subset"

    # Verifies: REQ-d00283-E, REQ-d00254-J
    def test_summary_selecting_all_is_a_full_run(self, tmp_path, monkeypatch):
        """`all` covers every configured target, so nothing is marked carried
        and the daemon-vs-local decision is left to the engine."""
        import argparse

        from elspais.commands import summary

        config_path = self._make_grouped_project(tmp_path)
        built = self._spy_build_graph(monkeypatch)

        called: dict = {}

        def fake_engine_call(
            endpoint, params, compute_fn, skip_daemon=False, config_path=None, **kwargs
        ):
            called["skip_daemon"] = skip_daemon
            return {"levels": [], "graph_source": {"type": "local"}}

        monkeypatch.setattr("elspais.commands._engine.call", fake_engine_call)

        args = argparse.Namespace(
            targets=["all"],
            format="json",
            config=config_path,
            spec_dir=None,
        )

        assert summary.run(args) == 0
        assert called["skip_daemon"] is False, "a full run must not force a local build"
        assert "fresh_targets" not in built, "a full run marks no fresh subset"

    # Verifies: REQ-d00283-H
    def test_summary_unknown_name_is_refused(self, tmp_path, monkeypatch, capsys):
        """A selection naming neither a configured target nor a group the
        project admits produces no report at all -- refused rather than
        resolved to nothing, because a report marking a target that does not
        exist as freshly-run cannot be told from one that is honest."""
        import argparse

        from elspais.commands import summary

        config_path = self._make_grouped_project(tmp_path)
        captured = self._spy_build_graph(monkeypatch)

        args = argparse.Namespace(
            targets=["uta"],
            format="json",
            config=config_path,
            spec_dir=None,
        )
        result = summary.run(args)

        assert result == 2
        assert "uta" in capsys.readouterr().err
        assert "fresh_targets" not in captured, "nothing may be rendered under a refused selection"

    # Verifies: REQ-d00283-J, REQ-d00254-I
    @pytest.mark.parametrize("targets", [["none"], ["NONE"], [["none"]]])
    def test_summary_naming_none_marks_no_target_fresh(self, tmp_path, monkeypatch, targets):
        """`none` stands for no target. The report is selective over an empty
        fresh set. Consequently, the report marks every result as carried."""
        import argparse

        from elspais.commands import summary

        config_path = self._make_grouped_project(tmp_path)
        captured = self._spy_build_graph(monkeypatch)

        args = argparse.Namespace(
            targets=targets,
            format="json",
            config=config_path,
            spec_dir=None,
        )

        assert summary.run(args) == 0
        assert captured["fresh_targets"] == set(), "no target is fresh, and the run is selective"

    # Verifies: REQ-d00283-K+L
    @pytest.mark.parametrize("targets", [["device"], ["DEVICE"]])
    def test_summary_selection_standing_for_no_target_is_refused(
        self, tmp_path, monkeypatch, capsys, targets
    ):
        """A group that no target claims is a known name for no target. The
        command refuses the report. The refusal tells the reader how to
        select no target on purpose."""
        import argparse

        from elspais.commands import summary

        config_path = self._make_grouped_project(tmp_path)
        captured = self._spy_build_graph(monkeypatch)

        args = argparse.Namespace(
            targets=targets,
            format="json",
            config=config_path,
            spec_dir=None,
        )
        result = summary.run(args)

        assert result == 2
        assert "--targets none" in capsys.readouterr().err
        assert "fresh_targets" not in captured, "nothing may be rendered under a refused selection"

    # Verifies: REQ-d00283-D+K+L+O
    def test_bare_summary_with_an_empty_default_group_is_refused(
        self, tmp_path, monkeypatch, capsys
    ):
        """A run that names nothing selects `default`. Every target claims
        another group. Consequently, the selection reaches no target. The
        command refuses the report before it builds a graph or calls a
        serving process."""
        import argparse

        from elspais.commands import summary

        config_path = self._make_grouped_project(tmp_path)
        text = config_path.read_text(encoding="utf-8")
        claimed = text.replace('name = "a"\n', 'name = "a"\ngroups = ["slow"]\n', 1)
        assert claimed != text
        config_path.write_text(claimed, encoding="utf-8")
        built = self._spy_build_graph(monkeypatch)

        called: dict = {}

        def fake_engine_call(*a, **k):
            called["engine"] = True
            return {"levels": [], "graph_source": {"type": "local"}}

        monkeypatch.setattr("elspais.commands._engine.call", fake_engine_call)

        args = argparse.Namespace(
            targets=None,
            format="json",
            config=config_path,
            spec_dir=None,
        )
        result = summary.run(args)

        err = capsys.readouterr().err
        assert result == 2
        assert "`default` group holds no test target" in err
        assert "--targets none" in err
        assert "fresh_targets" not in built and "engine" not in called, (
            "nothing may be rendered under a refused selection"
        )


_TWO_TARGET_CONFIG_SUMMARY = """\
version = 5

[project]
name = "two-target-summary"
namespace = "REQ"

[levels.dev]
rank = 1
letter = "d"
implements = ["dev"]

[id-patterns]
canonical = "{namespace}-{level.letter}{component}"

[id-patterns.component]
style = "numeric"
digits = 5
leading_zeros = true

[scanning.spec]
directories = ["spec"]

[scanning.test]
enabled = true
directories = ["tests"]
file_patterns = ["test_*.py"]

[[scanning.test.targets]]
name = "a"
reporter = "junit"
results = "results.xml"
match = "source"

[[scanning.test.targets]]
name = "b"
reporter = "junit"
results = "results.xml"
match = "source"

[rules.hierarchy]
allow_circular = false
allow_structural_orphans = true

[rules.format]
require_hash = false
require_assertions = false
require_status = false
"""

_TWO_TARGET_SPEC_SUMMARY = """\
# Requirements

---

### REQ-d00001: Req A

**Level**: DEV | **Status**: Active

The system SHALL do A.

## Assertions

A. The system SHALL do A.

*End* *Req A*
---

### REQ-d00002: Req B

**Level**: DEV | **Status**: Active

The system SHALL do B.

## Assertions

A. The system SHALL do B.

*End* *Req B*
---
"""

_JUNIT_ONE_PASSING_SUMMARY = """\
<?xml version="1.0" encoding="UTF-8"?>
<testsuite name="{suite}" tests="1">
  <testcase name="{name}" classname="tests.{name}" time="0.01"/>
</testsuite>
"""


class TestSummaryCarriedFootnote:
    """Verifies REQ-d00254-I: `summary --targets` surfaces carry-forward via
    an asterisk on the verified figure plus a footnote, instead of being a
    silent no-op on rendered output."""

    @staticmethod
    def _make_two_target_project(tmp_path, unrecorded=frozenset()):
        """Two targets, each with one passing result.

        The tree is committed. A target named in *unrecorded* has its results
        written with no Result Fingerprint, so no commit is known for them and
        they are carried; the others are recorded runs at the tree's commit.
        """
        project = tmp_path / "project"
        (project / "spec").mkdir(parents=True)
        (project / "spec" / "reqs.md").write_text(_TWO_TARGET_SPEC_SUMMARY, encoding="utf-8")

        (project / "tests").mkdir(parents=True)
        (project / "tests" / "test_a.py").write_text(
            "# Verifies: REQ-d00001-A\ndef test_a():\n    pass\n", encoding="utf-8"
        )
        (project / "tests" / "test_b.py").write_text(
            "# Verifies: REQ-d00002-A\ndef test_b():\n    pass\n", encoding="utf-8"
        )

        (project / ".elspais.toml").write_text(_TWO_TARGET_CONFIG_SUMMARY, encoding="utf-8")
        commit_tree(project)
        # Both targets' results come from a run at the commit of this tree, so
        # they are fresh and only the fresh-target selection carries any of them.
        for target, name in (("a", "test_a"), ("b", "test_b")):
            text = _JUNIT_ONE_PASSING_SUMMARY.format(suite=f"suite-{target}", name=name)
            if target in unrecorded:
                (project / ".results" / target).mkdir(parents=True)
                (project / ".results" / target / "results.xml").write_text(text, encoding="utf-8")
            else:
                record_run(project, target, {"results.xml": text})
        return project

    @staticmethod
    def _build(project, targets=None):
        from elspais.config import get_config
        from elspais.graph.factory import build_graph

        fresh_targets = set(targets) if targets is not None else None
        graph = build_graph(
            config_path=project / ".elspais.toml",
            repo_root=project,
            fresh_targets=fresh_targets,
        )
        config = get_config(project / ".elspais.toml")
        return graph, config

    # Verifies: REQ-d00254-I
    def test_collect_coverage_counts_carried_result_targets(self, tmp_path):
        project = self._make_two_target_project(tmp_path)
        graph, config = self._build(project, targets=["a"])

        data = collect_coverage(graph, config=config)

        assert data["total_result_targets"] == 2
        assert data["carried_result_targets"] == 1

    # Verifies: REQ-d00254-I
    def test_collect_coverage_full_run_omits_carried_counts(self, tmp_path):
        # A full run (no --targets) whose every result is fresh carries
        # nothing, so it states no carry-forward counts at all.
        project = self._make_two_target_project(tmp_path)
        graph, config = self._build(project, targets=None)

        data = collect_coverage(graph, config=config)

        assert "total_result_targets" not in data
        assert "carried_result_targets" not in data

    # Verifies: REQ-d00323-H+S
    def test_collect_coverage_counts_carried_targets_on_a_run_that_selected_nothing(self, tmp_path):
        project = self._make_two_target_project(tmp_path, unrecorded={"b"})
        graph, config = self._build(project, targets=None)

        data = collect_coverage(graph, config=config)

        assert data["total_result_targets"] == 2
        assert data["carried_result_targets"] == 1

    # Verifies: REQ-d00323-H+S
    @pytest.mark.parametrize("fmt", ["text", "markdown"])
    def test_render_marks_carried_results_on_a_run_that_selected_nothing(self, tmp_path, fmt):
        project = self._make_two_target_project(tmp_path, unrecorded={"b"})
        graph, config = self._build(project, targets=None)
        data = collect_coverage(graph, config=config)

        out = render_summary(data, fmt)

        assert "* 1/2 test results from previous runs" in out
        if fmt == "text":
            passing_line = next(
                line for line in out.splitlines() if line.strip().startswith("Passing:")
            )
            assert "*" in passing_line

    # Verifies: REQ-d00254-I
    def test_render_text_selective_run_has_asterisk_and_footnote(self, tmp_path):
        project = self._make_two_target_project(tmp_path)
        graph, config = self._build(project, targets=["a"])
        data = collect_coverage(graph, config=config)

        text = render_summary(data, "text")

        # "Passing" is the verified (test-execution-derived) coverage figure.
        passing_line = next(
            line for line in text.splitlines() if line.strip().startswith("Passing:")
        )
        assert "*" in passing_line
        assert "* 1/2 test results from previous runs" in text

    # Verifies: REQ-d00254-I
    def test_render_text_full_run_has_no_asterisk_or_footnote(self, tmp_path):
        project = self._make_two_target_project(tmp_path)
        graph, config = self._build(project, targets=None)
        data = collect_coverage(graph, config=config)

        text = render_summary(data, "text")

        assert "*" not in text
        assert "test results from previous runs" not in text

    # Verifies: REQ-d00254-I
    def test_render_markdown_selective_run_has_asterisk_and_footnote(self, tmp_path):
        project = self._make_two_target_project(tmp_path)
        graph, config = self._build(project, targets=["a"])
        data = collect_coverage(graph, config=config)

        md = render_summary(data, "markdown")

        assert "* 1/2 test results from previous runs" in md

    # Verifies: REQ-d00254-I
    def test_render_markdown_full_run_has_no_footnote(self, tmp_path):
        project = self._make_two_target_project(tmp_path)
        graph, config = self._build(project, targets=None)
        data = collect_coverage(graph, config=config)

        md = render_summary(data, "markdown")

        assert "test results from previous runs" not in md

    # Verifies: REQ-d00254-I
    @pytest.mark.parametrize("fmt", ["text", "markdown"])
    def test_render_every_result_carried_when_no_target_is_fresh(self, tmp_path, fmt):
        """`--targets none` resolves to an empty fresh set. The summary marks
        every result as carried."""
        project = self._make_two_target_project(tmp_path)
        graph, config = self._build(project, targets=[])
        data = collect_coverage(graph, config=config)

        assert data["carried_result_targets"] == data["total_result_targets"] == 2

        rendered = render_summary(data, fmt)

        assert "* 2/2 test results from previous runs" in rendered

    # Verifies: REQ-d00254-I
    def test_render_json_exposes_structured_counts_no_asterisk(self, tmp_path):
        project = self._make_two_target_project(tmp_path)
        graph, config = self._build(project, targets=["a"])
        data = collect_coverage(graph, config=config)

        rendered = render_summary(data, "json")
        parsed = json.loads(rendered)

        assert parsed["carried_result_targets"] == 1
        assert parsed["total_result_targets"] == 2
        assert "*" not in rendered.split('"meta"')[0]

    # Verifies: REQ-d00254-I
    def test_render_csv_selective_run_has_carried_row(self, tmp_path):
        project = self._make_two_target_project(tmp_path)
        graph, config = self._build(project, targets=["a"])
        data = collect_coverage(graph, config=config)

        rendered = render_summary(data, "csv")

        # The structured carried-results row renders correctly (1 carried of 2).
        rows = list(csv.reader(io.StringIO(rendered)))
        carried_row = next(r for r in rows if r and r[0] == "Carried Result Targets")
        assert carried_row == ["Carried Result Targets", "1", "Total Result Targets", "2"]

        # Machine format: no asterisk anywhere in the rendered CSV.
        assert "*" not in rendered

    # Verifies: REQ-d00254-I
    def test_render_csv_full_run_has_no_carried_row(self, tmp_path):
        # Full run: no carried-results row, no asterisk -- byte-identical to the
        # pre-selectivity CSV.
        project = self._make_two_target_project(tmp_path)
        graph, config = self._build(project, targets=None)
        data = collect_coverage(graph, config=config)

        rendered = render_summary(data, "csv")

        assert "Carried Result Targets" not in rendered
        assert "*" not in rendered


# ===========================================================================
# Verifies: REQ-d00258-A, REQ-d00258-K, REQ-d00258-C
# ===========================================================================


class TestSummaryFooting:
    """Verifies REQ-d00258-A/K/C: shared aggregation, the per-*Assertion*
    total as headline, and the Implemented/Tested/Passing vocabulary (no
    "Validated")."""

    def test_tested_and_passing_headline_the_total(self, canonical_graph, canonical_config):
        from elspais.graph.aggregation import collect_coverage

        data = collect_coverage(canonical_graph, canonical_config)
        from elspais.graph.aggregation import aggregate_by_level

        agg = {lv.level: lv for lv in aggregate_by_level(canonical_graph, canonical_config)}
        for lv in data["levels"]:
            assert lv["tested_total_covered"] == pytest.approx(
                round(agg[lv["level"]].tested.total_covered, 3)
            )
            assert lv["passing_total_covered"] == pytest.approx(
                round(agg[lv["level"]].passing.total_covered, 3)
            )
            assert "validated_assertions" not in lv

    def test_text_render_uses_tested_label(self, canonical_graph, canonical_config):
        from elspais.commands.summary import _render_text
        from elspais.graph.aggregation import collect_coverage

        text = _render_text(collect_coverage(canonical_graph, canonical_config))
        assert "Validated" not in text
        assert "Tested:" in text


# Verifies: REQ-d00258-A, REQ-d00258-J
class TestMeasuresArePublished:
    """REQ-d00258-J retires the `~` caveat marker: a surface names the
    measures behind its headline instead of flagging that one is partly
    another."""

    def test_no_caveat_marker_anywhere_in_the_output(self, canonical_graph, canonical_config):
        out = render_summary(collect_coverage(canonical_graph, canonical_config), "text")
        assert "~" not in out

    def test_each_dimension_shows_the_measures_behind_its_total(
        self, canonical_graph, canonical_config
    ):
        out = render_summary(collect_coverage(canonical_graph, canonical_config), "text")
        # One line per dimension carries the total, then the four measures.
        assert "Implemented:" in out
        for word in ("direct", "indirect", "conducted"):
            assert word in out

    # Verifies: REQ-d00069-N, REQ-d00258-A, REQ-d00258-J
    def test_headline_reads_the_total_not_the_legacy_blended_footing(self):
        """A discriminating fixture where the legacy blended footings and the
        REQ-d00069-N total genuinely disagree: *Assertion* A carries partial
        LOCAL evidence (0.6, e.g. a partially-verified journey attached here)
        AND a fully-finished conducted refinement (1.0). The legacy footings
        AVERAGE the two into 0.8 (`direct_pct_by_label`/`indirect_pct_by_label`,
        as the real annotator's per-assertion mean would); the total takes
        the GREATEST of the four measures (1.0) -- a finished refinement is
        not capped by averaging it against a weaker local citation.
        `_set_rollup`-based fixtures elsewhere in this file cannot produce
        this shape: they are direct-only, so total trivially equals the
        legacy figure and a reverted headline would pass unnoticed."""
        from elspais.graph.metrics import CoverageDimension

        graph = _make_graph()
        node = _add_requirement(graph, "REQ-p00001", "Partial+Refined", level="prd")
        node.set_metric(
            "rollup_metrics",
            RollupMetrics(
                total_assertions=1,
                implemented=CoverageDimension(
                    total=1,
                    immediate_direct_by_label={"A": 0.6},
                    rolled_direct_by_label={"A": 1.0},
                ),
            ),
        )

        dim = node.get_metric("rollup_metrics").implemented
        # Confirm the fixture actually produces the discriminating shape
        # before trusting an assertion built on it.
        assert dim.immediate_direct == pytest.approx(0.6)
        assert dim.rolled_direct == pytest.approx(1.0)
        assert dim.covered == pytest.approx(1.0)  # REQ-d00069-N total

        data = collect_coverage(graph)
        lv = next(lv for lv in data["levels"] if lv["level"] == "PRD")
        assert lv["implemented_total_covered"] == pytest.approx(1.0)

        out = render_summary(data, "text")
        implemented_line = next(ln for ln in out.splitlines() if "Implemented:" in ln)
        assert "1/1 (100" in implemented_line
        assert "0.8/1" not in implemented_line
        assert "80.0%" not in implemented_line


class TestTestedBreakdown:
    """REQ-d00258-U: the summary reports Tested with its three-way breakdown."""

    def _graph_with_breakdown(self) -> TraceGraph:
        """One PRD requirement: A passed, B failed, C awaiting a result."""
        from elspais.graph.metrics import CoverageDimension

        graph = _make_graph()
        node = _add_requirement(graph, "REQ-p00001", "Breakdown Req", level="prd")

        def dim(fractions, **kwargs):
            return CoverageDimension(
                total=3,
                # REQ-d00069-M: this fixture models only direct, immediate
                # evidence (a citation named the *Assertion* directly), so the
                # REQ-d00069-N total (what the CLI now headlines) equals the
                # legacy direct/indirect figures set above.
                immediate_direct_by_label=dict(fractions),
                **kwargs,
            )

        node.set_metric(
            "rollup_metrics",
            RollupMetrics(
                total_assertions=3,
                implemented=dim({"A": 1.0, "B": 1.0, "C": 1.0}),
                tested=dim({"A": 1.0, "B": 1.0, "C": 1.0}),
                verified=dim(
                    {"A": 1.0, "B": 0.0, "C": 0.0},
                    has_failures=True,
                    failing_labels={"B"},
                ),
            ),
        )
        return graph

    # Verifies: REQ-d00258-U+V
    def test_text_tested_line_carries_the_breakdown(self):
        """The breakdown qualifies Tested, so it rides on the Tested line and
        introduces no coverage term of its own."""
        data = collect_coverage(self._graph_with_breakdown())
        output = render_summary(data, "text")

        tested_line = next(ln for ln in output.splitlines() if "Tested:" in ln)
        assert "[1 passed, 1 failed, 1 awaiting a result]" in tested_line
        # REQ-d00258-K: no new coverage display term appears alongside it.
        assert "Awaiting:" not in output
        assert "Failed:" not in output

    # Verifies: REQ-d00258-U
    def test_text_breakdown_silent_when_nothing_is_tested(self):
        """There is no breakdown of an empty set: a level with no tested
        assertion says nothing rather than reporting three zeros."""
        graph = _make_graph()
        node = _add_requirement(graph, "REQ-p00001", "Untested", level="prd")
        _set_rollup(node, total=2, covered=2, tested=0, validated=0)

        output = render_summary(collect_coverage(graph), "text")

        tested_line = next(ln for ln in output.splitlines() if "Tested:" in ln)
        assert "awaiting" not in tested_line

    # Verifies: REQ-d00258-U
    def test_markdown_tested_cell_carries_the_breakdown(self):
        data = collect_coverage(self._graph_with_breakdown())
        output = render_summary(data, "markdown")

        assert "[1 passed, 1 failed, 1 awaiting a result]" in output

    # Verifies: REQ-d00258-U+V, REQ-d00282-E
    def test_csv_states_the_breakdown_inside_the_tested_cell(self):
        """The breakdown qualifies the Tested figure and so rides in its cell
        here exactly as it does in markdown and in text.

        Cells of its own would be three further columns -- a coverage dimension of
        its own, which REQ-d00258-V forbids -- and would make selecting
        `tested` state four columns in CSV and one in markdown."""
        data = collect_coverage(self._graph_with_breakdown())
        output = render_summary(data, "csv")

        headers = next(csv.reader(io.StringIO(output)))
        assert not [h for h in headers if h.startswith("Tested Passed")], headers
        row = next(csv.DictReader(io.StringIO(output)))
        # The three account for every tested assertion the Tested column counts.
        assert row["Tested"] == "3/3 (100.0%) [1 passed, 1 failed, 1 awaiting a result]"
