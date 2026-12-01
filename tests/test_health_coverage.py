"""Tests for health check coverage and UAT features."""

from __future__ import annotations

from pathlib import Path

import pytest

from elspais.commands.health import (
    _excluded_note,
    check_code_coverage,
    check_dimension_coverage,
    check_external_tests,
    check_test_coverage,
    check_uat_coverage,
    check_uat_results,
    check_uncredited_evidence,
    check_unvalidated_requirements,
    run_code_checks,
    run_uat_checks,
)
from elspais.config import config_with_active_overlay
from elspais.graph.builder import TraceGraph
from elspais.graph.federated import FederatedGraph
from elspais.graph.GraphNode import GraphNode, NodeKind  # noqa: N817
from elspais.graph.metrics import CoverageDimension, RollupMetrics

# =============================================================================
# Helpers
# =============================================================================


def _make_req(req_id: str, level: str = "dev", status: str = "Active") -> GraphNode:
    """Create a REQUIREMENT node with level and status set."""
    node = GraphNode(id=req_id, kind=NodeKind.REQUIREMENT, label=req_id)
    node.set_field("level", level)
    node.set_field("status", status)
    return node


def _make_graph(*nodes: GraphNode, repo_root: Path | None = None) -> FederatedGraph:
    """Wrap requirement nodes in a FederatedGraph for testing.

    `repo_root` is the directory a relative configured path resolves against;
    checks read it from the graph they are given.
    """
    tg = TraceGraph()
    for node in nodes:
        tg._index[node.id] = node
        if node.kind == NodeKind.REQUIREMENT:
            tg._roots.append(node)
    return FederatedGraph.from_single(
        tg,
        config={"project": {"name": "test", "namespace": "REQ"}},
        repo_root=repo_root or Path("."),
    )


# A config whose `dev` level expects UAT validation, so the (dev-level) test
# requirements exercise the expects_validation gap path (REQ-d00291-A+B).
_DEV_EXPECTS_CONFIG: dict = {"levels": {"dev": {"rank": 3, "expects_validation": True}}}


# =============================================================================
# REQ-d00218: check_test_coverage
# =============================================================================


class TestCheckTestCoverage:
    """Tests for check_test_coverage health check."""

    # Verifies: REQ-d00218-A
    def test_returns_info_severity(self):
        """check_test_coverage always returns severity=info (informational)."""
        graph = _make_graph()
        result = check_test_coverage(graph, exclude_status=set())
        assert result.severity == "info"
        assert result.passed is True

    # Verifies: REQ-d00218-A
    def test_no_requirements_zero_coverage(self):
        """Empty graph reports 0/0 test coverage."""
        graph = _make_graph()
        result = check_test_coverage(graph, exclude_status=set())
        assert result.name == "tests.tested"
        assert result.category == "tests"
        assert result.details["total_requirements"] == 0
        assert result.details["reqs_with_any_coverage"] == 0

    # Verifies: REQ-d00218-A
    def test_req_with_direct_tested_counted(self):
        """Requirement with direct_tested > 0 is counted as test-covered."""
        req = _make_req("REQ-d00001")
        metrics = RollupMetrics(
            total_assertions=2,
            tested=CoverageDimension(total=2, immediate_direct_by_label={"A": 1.0}),
        )
        req.set_metric("rollup_metrics", metrics)

        graph = _make_graph(req)
        result = check_test_coverage(graph, exclude_status=set())

        assert result.details["reqs_with_any_coverage"] == 1
        assert result.details["total_requirements"] == 1
        assert result.details["req_coverage_percent"] == 100.0

    # Verifies: REQ-d00218-A
    def test_req_without_direct_tested_not_counted(self):
        """Requirement with tested.immediate_direct == 0 is not test-covered."""
        req = _make_req("REQ-d00001")
        metrics = RollupMetrics(
            total_assertions=2,
            tested=CoverageDimension(total=2),
        )
        req.set_metric("rollup_metrics", metrics)

        graph = _make_graph(req)
        result = check_test_coverage(graph, exclude_status=set())

        assert result.details["reqs_with_any_coverage"] == 0

    # Verifies: REQ-d00218-B
    def test_test_coverage_separate_from_code_coverage(self):
        """Test coverage reads tested's immediate direct measure, not
        implemented's (which includes CODE)."""
        req = _make_req("REQ-d00001")
        # implemented.immediate_direct includes CODE refs; tested.immediate_direct is TEST-only
        metrics = RollupMetrics(
            total_assertions=3,
            implemented=CoverageDimension(total=3, immediate_direct_by_label={"A": 1.0, "B": 1.0}),
            tested=CoverageDimension(total=3),
        )
        req.set_metric("rollup_metrics", metrics)

        graph = _make_graph(req)
        result = check_test_coverage(graph, exclude_status=set())

        # Test coverage should be 0 even though implemented.immediate_direct is 2
        assert result.details["reqs_with_any_coverage"] == 0

    # Verifies: REQ-d00218-C
    def test_excluded_statuses_filter_requirements(self):
        """Requirements with excluded status are not counted."""
        active_req = _make_req("REQ-d00001", status="Active")
        active_metrics = RollupMetrics(
            total_assertions=1,
            tested=CoverageDimension(total=1, immediate_direct_by_label={"A": 1.0}),
        )
        active_req.set_metric("rollup_metrics", active_metrics)

        deprecated_req = _make_req("REQ-d00002", status="Deprecated")
        dep_metrics = RollupMetrics(
            total_assertions=1,
            tested=CoverageDimension(total=1),
        )
        deprecated_req.set_metric("rollup_metrics", dep_metrics)

        graph = _make_graph(active_req, deprecated_req)
        result = check_test_coverage(graph, exclude_status={"Deprecated"})

        assert result.details["total_requirements"] == 1
        assert result.details["reqs_with_any_coverage"] == 1

    # Verifies: REQ-d00218-C
    def test_parent_credit_from_child_test_coverage(self):
        """Parent REQ with rolled-up direct_tested > 0 counts as test-covered.

        RollupMetrics.direct_tested is already rolled up by the annotation
        pipeline, so a parent whose children have tests will have
        direct_tested > 0 in its metrics.
        """
        parent = _make_req("REQ-p00001", level="prd")
        # Simulate rollup: parent gets credit from child's test coverage
        parent_metrics = RollupMetrics(
            total_assertions=1,
            tested=CoverageDimension(total=1, immediate_direct_by_label={"A": 1.0}),
        )
        parent.set_metric("rollup_metrics", parent_metrics)

        child = _make_req("REQ-d00001", level="dev")
        child_metrics = RollupMetrics(
            total_assertions=1,
            tested=CoverageDimension(total=1, immediate_direct_by_label={"A": 1.0}),
        )
        child.set_metric("rollup_metrics", child_metrics)

        graph = _make_graph(parent, child)
        result = check_test_coverage(graph, exclude_status=set())

        assert result.details["reqs_with_any_coverage"] == 2
        assert result.details["total_requirements"] == 2

    # Verifies: REQ-d00218-A
    def test_no_rollup_metrics_not_counted(self):
        """Requirement with no rollup_metrics at all is not test-covered."""
        req = _make_req("REQ-d00001")
        # No metrics set

        graph = _make_graph(req)
        result = check_test_coverage(graph, exclude_status=set())

        assert result.details["reqs_with_any_coverage"] == 0
        assert result.details["total_requirements"] == 1

    # Verifies: REQ-d00218-A
    def test_multiple_reqs_mixed_coverage(self):
        """Mix of covered and uncovered requirements reports correctly."""
        req1 = _make_req("REQ-d00001")
        req1.set_metric(
            "rollup_metrics",
            RollupMetrics(
                total_assertions=2,
                tested=CoverageDimension(total=2, immediate_direct_by_label={"A": 1.0, "B": 1.0}),
            ),
        )

        req2 = _make_req("REQ-d00002")
        req2.set_metric(
            "rollup_metrics",
            RollupMetrics(
                total_assertions=1,
                tested=CoverageDimension(total=1),
            ),
        )

        req3 = _make_req("REQ-d00003")
        req3.set_metric(
            "rollup_metrics",
            RollupMetrics(
                total_assertions=3,
                tested=CoverageDimension(total=3, immediate_direct_by_label={"A": 1.0}),
            ),
        )

        graph = _make_graph(req1, req2, req3)
        result = check_test_coverage(graph, exclude_status=set())

        assert result.details["total_requirements"] == 3
        assert result.details["reqs_with_any_coverage"] == 2
        assert result.details["req_coverage_percent"] == round(2 / 3 * 100, 1)

    # Verifies: REQ-d00258
    def test_counts_only_expects_implementation_statuses(self):
        """(d) The tests.tested COUNT denominator includes only requirements
        whose status expects implementation (preserved from Task 3.3). An
        unknown status defaults to expects_implementation=True and is counted;
        marking it ``expects_implementation=False`` in config drops it."""
        covered = _make_req("REQ-d00001", status="Active")
        covered.set_metric(
            "rollup_metrics",
            RollupMetrics(
                total_assertions=1,
                tested=CoverageDimension(total=1, immediate_direct_by_label={"A": 1.0}),
            ),
        )
        other = _make_req("REQ-d00002", status="Wibble")
        other.set_metric(
            "rollup_metrics",
            RollupMetrics(
                total_assertions=1,
                tested=CoverageDimension(total=1),
            ),
        )
        graph = _make_graph(covered, other)

        # Unknown status defaults to expects_implementation=True -> counted.
        baseline = check_test_coverage(graph, config={})
        assert baseline.details["total_requirements"] == 2

        # Config marking it False drops it from the count denominator.
        cfg = {"statuses": {"Wibble": {"expects_implementation": False}}}
        result = check_test_coverage(graph, config=cfg)
        assert result.details["total_requirements"] == 1
        assert result.details["reqs_with_any_coverage"] == 1


# =============================================================================
# REQ-d00219: check_uat_coverage
# =============================================================================


# Verifies: REQ-d00258-A
class TestCoverageCheckShowsTheMeasuresBehindItsFigures:
    """A coverage check reports figures on more than one measure, and says
    which measure each is on.

    A requirement whose UAT coverage is entirely conducted from a refinement
    is genuinely covered on the conducted figure AND genuinely holds an
    *Assertion* no journey names, which is work (REQ-d00258-M). Reported as
    two bare numbers that is a reader's contradiction; reported as two named
    measures it is the model. REQ-d00258-A is what requires the naming: a
    reader is never shown a figure without being able to see what evidence
    produced it.
    """

    @staticmethod
    def _conducted_only_graph():
        from elspais.graph.annotators import annotate_coverage
        from tests.core.graph_test_helpers import build_graph, make_journey, make_requirement

        graph = build_graph(
            make_requirement(
                "REQ-900", level="PRD", assertions=[{"label": "A", "text": "Assertion A"}]
            ),
            make_requirement(
                "REQ-901",
                level="DEV",
                refines=["REQ-900-A"],
                assertions=[{"label": "A", "text": "Refining assertion"}],
            ),
            make_journey("JNY-001", validates=["REQ-901-A"]),
        )
        annotate_coverage(graph)
        config = {"levels": {"prd": {"rank": 1, "expects_validation": True}, "dev": {"rank": 3}}}
        return graph, config

    @classmethod
    def _conducted_only_uat_check(cls):
        graph, config = cls._conducted_only_graph()
        from elspais.commands.health import check_uat_coverage

        return check_uat_coverage(graph, exclude_status=set(), config=config)

    @classmethod
    def _conducted_only_unvalidated_check(cls):
        graph, config = cls._conducted_only_graph()
        from elspais.commands.health import check_unvalidated_requirements

        return check_unvalidated_requirements(graph, config=config)

    def test_message_carries_the_total_and_the_measures_behind_it(self):
        """Nothing cites REQ-900-A, and conduction covers it. Both numbers are
        shown, each naming the measure it is on, in the ONE shared vocabulary
        (REQ-d00258-A). The zero on the measure the gap surfaces answer on
        (REQ-d00258-M) is shown even though it is zero -- it is the fact that
        explains why `gaps` lists work this check counts as covered."""
        check = self._conducted_only_uat_check()
        assert "1/1 REQs covered on any measure" in check.message
        assert "1/1 assertions covered in total" in check.message
        assert "0/1 cited by name here" in check.message
        assert "1/1 conducted direct" in check.message
        assert check.details["cited_assertions"] == 0.0
        assert check.details["total_covered"] == 1.0
        assert check.details["rolled_direct"] == 1.0

    # Verifies: REQ-d00285-F
    def test_finding_says_why_the_requirement_is_listed(self):
        """The finding explains itself against the figure the dimension check
        reports, rather than reading as its contradiction. It is reported
        under its own name -- one name, one condition (REQ-d00285-F)."""
        check = self._conducted_only_unvalidated_check()
        assert check.name == "uat.unvalidated"
        assert check.passed is False
        (finding,) = check.findings
        assert "no journey names this requirement" in finding.message
        assert "conducted from a refining requirement is not validation" in finding.message


class TestCheckUatCoverage:
    """Tests for check_uat_coverage health check."""

    # Verifies: REQ-d00219-A, REQ-d00291-C
    def test_returns_info_severity(self):
        """Empty graph (no uncovered reqs) returns severity=info, passed."""
        graph = _make_graph()
        result = check_uat_coverage(graph, exclude_status=set(), config=_DEV_EXPECTS_CONFIG)
        assert result.severity == "info"
        assert result.passed is True
        assert result.category == "uat"

    # Verifies: REQ-d00219-A, REQ-d00291-C
    def test_no_requirements_zero_uat(self):
        """Empty graph reports 0/0 UAT coverage."""
        graph = _make_graph()
        result = check_uat_coverage(graph, exclude_status=set(), config=_DEV_EXPECTS_CONFIG)
        assert result.name == "uat.uat_coverage"
        assert result.details["total_requirements"] == 0
        assert result.details["reqs_with_any_coverage"] == 0

    # Verifies: REQ-d00219-A, REQ-d00291-C
    def test_req_with_uat_covered_counted(self):
        """Requirement with uat_covered > 0 is counted and check passes."""
        req = _make_req("REQ-d00001")
        metrics = RollupMetrics(
            total_assertions=2,
            uat_coverage=CoverageDimension(
                total=2,
                # A journey names A: evidence attached to this requirement, so
                # it is recorded in the immediate direct measure (REQ-d00069-L)
                # -- which is what the gap walk reads (REQ-d00258-M).
                immediate_direct_by_label={"A": 1.0},
            ),
        )
        req.set_metric("rollup_metrics", metrics)

        graph = _make_graph(req)
        result = check_uat_coverage(graph, exclude_status=set(), config=_DEV_EXPECTS_CONFIG)

        assert result.details["reqs_with_any_coverage"] == 1
        assert result.details["req_coverage_percent"] == 100.0
        assert result.passed is True

    # Verifies: REQ-d00291-B+C, REQ-d00285-F
    def test_expects_validation_req_without_uat_is_gap(self):
        """An expects_validation req with no UAT coverage is named by
        `uat.unvalidated`, and the dimension check reports the figure it
        produces (REQ-d00291-B+C). Two conditions, two names (REQ-d00285-F).
        """
        req = _make_req("REQ-d00001")
        metrics = RollupMetrics(
            total_assertions=2,
            uat_coverage=CoverageDimension(total=2),
        )
        req.set_metric("rollup_metrics", metrics)

        graph = _make_graph(req)
        dimension = check_uat_coverage(graph, exclude_status=set(), config=_DEV_EXPECTS_CONFIG)
        assert dimension.details["reqs_with_any_coverage"] == 0

        gaps = check_unvalidated_requirements(graph, config=_DEV_EXPECTS_CONFIG)
        assert gaps.passed is False
        assert any(f.node_id == "REQ-d00001" for f in gaps.findings)
        assert gaps.details["uncovered_expects_validation"] == ["REQ-d00001"]

    # Verifies: REQ-d00291-C
    def test_non_expecting_level_req_not_a_gap(self):
        """A req at a level that does NOT expect_validation is neither counted
        nor flagged, even with zero UAT coverage (REQ-d00291-C)."""
        # Config: prd expects validation, dev does not. Requirement is dev-level.
        config = {
            "levels": {
                "prd": {"rank": 1, "expects_validation": True},
                "dev": {"rank": 3, "expects_validation": False},
            }
        }
        req = _make_req("REQ-d00001", level="dev")
        req.set_metric(
            "rollup_metrics",
            RollupMetrics(
                total_assertions=2,
                uat_coverage=CoverageDimension(total=2),
            ),
        )
        graph = _make_graph(req)
        result = check_uat_coverage(graph, exclude_status=set(), config=config)

        # dev req excluded from the count entirely; nothing to validate -> passes.
        assert result.details["total_requirements"] == 0
        assert result.passed is True

    # Verifies: REQ-d00291-C
    def test_no_level_expects_trivial_pass(self):
        """When no level expects validation, the check passes trivially."""
        req = _make_req("REQ-d00001")
        req.set_metric(
            "rollup_metrics",
            RollupMetrics(
                total_assertions=2,
                uat_coverage=CoverageDimension(total=2),
            ),
        )
        graph = _make_graph(req)
        result = check_uat_coverage(graph, exclude_status=set(), config={})

        assert result.passed is True
        assert result.severity == "info"
        assert "expects_validation" in result.message

    # Verifies: REQ-d00219-A, REQ-d00291-F
    def test_excluded_statuses_filter(self):
        """UAT coverage excludes requirements with excluded status."""
        active = _make_req("REQ-d00001", status="Active")
        active.set_metric(
            "rollup_metrics",
            RollupMetrics(
                uat_coverage=CoverageDimension(total=1, immediate_direct_by_label={"A": 1.0}),
            ),
        )

        rejected = _make_req("REQ-d00002", status="Rejected")
        rejected.set_metric(
            "rollup_metrics",
            RollupMetrics(
                uat_coverage=CoverageDimension(total=1, immediate_direct_by_label={"A": 1.0}),
            ),
        )

        graph = _make_graph(active, rejected)
        result = check_uat_coverage(graph, exclude_status={"Rejected"}, config=_DEV_EXPECTS_CONFIG)

        assert result.details["total_requirements"] == 1
        assert result.details["reqs_with_any_coverage"] == 1

    # Verifies: REQ-d00219-A, REQ-d00291-B+C, REQ-d00285-F
    def test_no_rollup_metrics_not_counted(self):
        """Requirement with no metrics is not UAT-covered, and the gap is
        named by the check whose condition it is."""
        req = _make_req("REQ-d00001")
        graph = _make_graph(req)
        result = check_uat_coverage(graph, exclude_status=set(), config=_DEV_EXPECTS_CONFIG)

        assert result.details["reqs_with_any_coverage"] == 0
        assert result.details["total_requirements"] == 1

        gaps = check_unvalidated_requirements(graph, config=_DEV_EXPECTS_CONFIG)
        assert gaps.passed is False
        assert [f.node_id for f in gaps.findings] == ["REQ-d00001"]


# =============================================================================
# REQ-d00219: check_uat_results
# =============================================================================


class TestCheckUatResults:
    """Tests for check_uat_results parsing UAT CSV files."""

    # Verifies: REQ-d00219-B
    def test_missing_csv_reports_skipped(self, tmp_path):
        """Missing CSV file produces info-severity passed check."""
        config = {
            "scanning": {"journey": {"results_file": "nonexistent.csv"}},
        }
        graph = _make_graph(repo_root=tmp_path)
        result = check_uat_results(graph, config=config)

        assert result.passed is True
        assert result.severity == "info"
        assert result.name == "uat.results"
        assert "nonexistent.csv" in result.message

    # Verifies: REQ-d00219-C
    def test_all_passing_csv(self, tmp_path):
        """CSV with all pass results produces passing check."""
        csv_file = tmp_path / "uat-results.csv"
        csv_file.write_text("journey_id,status\nJNY-001,pass\nJNY-002,passed\n")

        config = {
            "scanning": {"journey": {"results_file": str(csv_file)}},
        }
        graph = _make_graph()
        result = check_uat_results(graph, config=config)

        assert result.passed is True
        assert result.name == "uat.results"
        assert result.details["passed"] == 2
        assert result.details["failed"] == 0
        assert result.details["skipped"] == 0

    # Verifies: REQ-d00219-D
    def test_failures_flagged(self, tmp_path):
        """CSV with failures produces failing check with findings."""
        csv_file = tmp_path / "uat-results.csv"
        csv_file.write_text("journey_id,status\nJNY-001,pass\nJNY-002,fail\nJNY-003,failed\n")

        config = {
            "scanning": {"journey": {"results_file": str(csv_file)}},
        }
        graph = _make_graph()
        result = check_uat_results(graph, config=config)

        assert result.passed is False
        assert result.severity == "warning"
        assert result.details["passed"] == 1
        assert result.details["failed"] == 2
        assert len(result.findings) == 2
        finding_ids = [f.node_id for f in result.findings]
        assert "JNY-002" in finding_ids
        assert "JNY-003" in finding_ids

    # Verifies: REQ-d00219-C
    def test_pass_fail_skip_counts(self, tmp_path):
        """CSV with all status types reports correct counts."""
        csv_file = tmp_path / "uat-results.csv"
        csv_file.write_text(
            "journey_id,status\n"
            "JNY-001,pass\n"
            "JNY-002,passed\n"
            "JNY-003,fail\n"
            "JNY-004,skip\n"
            "JNY-005,skipped\n"
        )

        config = {
            "scanning": {"journey": {"results_file": str(csv_file)}},
        }
        graph = _make_graph()
        result = check_uat_results(graph, config=config)

        assert result.details["passed"] == 2
        assert result.details["failed"] == 1
        assert result.details["skipped"] == 2
        assert result.details["pass_rate"] == round(2 / 5 * 100, 1)

    # Verifies: REQ-d00219-B
    def test_default_results_file(self, tmp_path):
        """Defaults to uat-results.csv when no config provided."""
        # No config at all — should try uat-results.csv in cwd
        graph = _make_graph()
        result = check_uat_results(graph, config=None)

        # With no file present, should be info/skipped
        assert result.passed is True
        assert result.severity == "info"

    # Verifies: REQ-d00219-B
    def test_empty_csv_reports_info(self, tmp_path):
        """Empty CSV file (headers only) is reported as info."""
        csv_file = tmp_path / "uat-results.csv"
        csv_file.write_text("journey_id,status\n")

        config = {
            "scanning": {"journey": {"results_file": str(csv_file)}},
        }
        graph = _make_graph()
        result = check_uat_results(graph, config=config)

        assert result.passed is True
        assert result.severity == "info"

    # Verifies: REQ-d00219-C
    def test_uat_results_category_is_uat(self, tmp_path):
        """check_uat_results returns category='uat'."""
        csv_file = tmp_path / "uat-results.csv"
        csv_file.write_text("journey_id,status\nJNY-001,pass\n")

        config = {
            "scanning": {"journey": {"results_file": str(csv_file)}},
        }
        graph = _make_graph()
        result = check_uat_results(graph, config=config)

        assert result.category == "uat"

    # Verifies: REQ-d00219-C
    def test_pass_rate_calculation(self, tmp_path):
        """Pass rate is correctly calculated."""
        csv_file = tmp_path / "uat-results.csv"
        csv_file.write_text(
            "journey_id,status\nJNY-001,pass\nJNY-002,pass\nJNY-003,fail\nJNY-004,pass\n"
        )

        config = {
            "scanning": {"journey": {"results_file": str(csv_file)}},
        }
        graph = _make_graph()
        result = check_uat_results(graph, config=config)

        assert result.details["pass_rate"] == 75.0

    # Verifies: REQ-d00219-B
    def test_git_root_path_resolution(self, tmp_path):
        """Relative results_file path resolves against the graph's repo root."""
        subdir = tmp_path / "subdir"
        subdir.mkdir()
        csv_file = tmp_path / "my-results.csv"
        csv_file.write_text("journey_id,status\nJNY-001,pass\n")

        config = {
            "scanning": {"journey": {"results_file": "my-results.csv"}},
        }
        graph = _make_graph(repo_root=tmp_path)
        result = check_uat_results(graph, config=config)

        assert result.passed is True
        assert result.details["passed"] == 1


# =============================================================================
# REQ-d00219: run_uat_checks
# =============================================================================


class TestRunUatChecks:
    """Tests for the run_uat_checks aggregation function."""

    # Verifies: REQ-d00219-A, REQ-d00285-F, REQ-d00288-A
    def test_returns_one_check_per_uat_condition(self):
        """run_uat_checks reports each UAT condition under its own name.

        Named rather than counted: one name identifies one condition
        (REQ-d00285-F), so what matters is that every condition is present
        and none shares a name with another. A count says neither, and goes
        stale the moment a condition is added.
        """
        graph = _make_graph()
        checks = run_uat_checks(graph, exclude_status=set(), config={})

        names = [c.name for c in checks]
        assert set(names) == {
            "uat.uat_coverage",
            "uat.unvalidated",
            "uat.uat_verified",
            "uat.results",
            "uat.inert_journey",
            "uat.journey_scope",
        }
        assert len(names) == len(set(names))

    # Verifies: REQ-d00219-A
    def test_passes_exclude_status_to_coverage(self):
        """run_uat_checks forwards exclude_status to check_uat_coverage."""
        req_active = _make_req("REQ-d00001", status="Active")
        req_active.set_metric(
            "rollup_metrics",
            RollupMetrics(
                uat_coverage=CoverageDimension(total=1, immediate_direct_by_label={"A": 1.0}),
            ),
        )

        req_deprecated = _make_req("REQ-d00002", status="Deprecated")
        req_deprecated.set_metric(
            "rollup_metrics",
            RollupMetrics(
                uat_coverage=CoverageDimension(total=1, immediate_direct_by_label={"A": 1.0}),
            ),
        )

        graph = _make_graph(req_active, req_deprecated)
        checks = run_uat_checks(graph, exclude_status={"Deprecated"}, config=_DEV_EXPECTS_CONFIG)

        coverage_check = next(c for c in checks if c.name == "uat.uat_coverage")
        assert coverage_check.details["total_requirements"] == 1
        assert coverage_check.details["reqs_with_any_coverage"] == 1


# =============================================================================
# REQ-d00252-D/F: Integrates crediting in coverage health
# =============================================================================

_INTEGRATES_FIX = Path(__file__).parent / "fixtures" / "e2e-integrates"


def _federate_integrates(tmp_path):
    """Federate the e2e-integrates fixture (APP-d00001 integrates LIB-d00007)."""
    import shutil

    from elspais.config import get_config
    from elspais.graph.factory import build_graph

    dest = tmp_path / "proj"
    shutil.copytree(_INTEGRATES_FIX, dest)
    return build_graph(
        config=get_config(None, dest / "app"),
        repo_root=dest / "app",
        scan_code=False,
        scan_tests=False,
    )


class TestStatusOverlayCoverageConsistency:
    """REQ-d00258-C: ``--status <S>`` is a per-call config overlay forcing
    ``expects_implementation=True`` for S, so the dimension-coverage COUNTS and
    the trailing ``[... excluded]`` NOTE always read the SAME source and can no
    longer contradict each other.

    Regression guard for the finding where ``--status Draft`` moved the note
    (Draft dropped from 'excluded') but NOT the counts (Draft still uncounted),
    so the message implied Draft was included while the numbers excluded it.
    """

    @staticmethod
    def _active_plus_draft() -> FederatedGraph:
        active = _make_req("REQ-d00001", status="Active")
        active.set_metric(
            "rollup_metrics",
            RollupMetrics(
                total_assertions=1,
                implemented=CoverageDimension(total=1, immediate_direct_by_label={"A": 1.0}),
            ),
        )
        draft = _make_req("REQ-d00002", status="Draft")
        draft.set_metric(
            "rollup_metrics",
            RollupMetrics(
                total_assertions=1,
                implemented=CoverageDimension(total=1),
            ),
        )
        return _make_graph(active, draft)

    # Verifies: REQ-d00258-C
    def test_overlay_is_noop_when_no_flags(self):
        """Empty flag set returns the input config object unchanged (default is
        byte-identical)."""
        cfg = {"statuses": {"Draft": {"color": "#abc"}}}
        assert config_with_active_overlay(cfg, ()) is cfg

    # Verifies: REQ-d00258-C
    def test_overlay_forces_expects_implementation_preserving_fields(self):
        """The overlay only forces ``expects_implementation=True``; other
        per-status fields survive and the input config is not mutated."""
        cfg = {"statuses": {"Draft": {"color": "#abc"}}}
        overlay = config_with_active_overlay(cfg, ("Draft",))
        assert overlay["statuses"]["Draft"]["expects_implementation"] is True
        assert overlay["statuses"]["Draft"]["color"] == "#abc"
        # input untouched
        assert "expects_implementation" not in cfg["statuses"]["Draft"]

    # Verifies: REQ-d00258-C
    def test_default_excludes_draft_and_notes_it(self):
        """Baseline (no --status): Draft is NOT counted and the note lists it as
        excluded -- proving the flag has real work to do."""
        graph = self._active_plus_draft()
        check = check_dimension_coverage(graph, "implemented", config={})
        assert check.details["total_requirements"] == 1  # Active only
        assert "draft" in check.message.lower()
        assert "excluded" in check.message.lower()

    # Verifies: REQ-d00258-C
    def test_status_overlay_counts_draft_and_note_omits_it(self):
        """--status Draft (as an overlay) counts Draft in numerator+denominator
        AND drops Draft from the excluded-note -- counts and note AGREE."""
        graph = self._active_plus_draft()
        overlay = config_with_active_overlay({}, ("Draft",))
        check = check_dimension_coverage(graph, "implemented", config=overlay)
        # Draft now counted (denominator = both reqs).
        assert check.details["total_requirements"] == 2
        # ... and NOT listed as excluded (note agrees with the counts).
        assert "draft" not in check.message.lower()

    # Verifies: REQ-d00258-C
    def test_run_code_checks_status_overlay_consistent(self):
        """End-to-end at the run_code_checks seam: with the overlay config the
        code.implemented check counts Draft and omits it from the note. Guards
        the caller that previously dropped ``config`` (counts excluded Draft
        while the note implied inclusion)."""
        graph = self._active_plus_draft()
        overlay = config_with_active_overlay({}, ("Draft",))
        checks = run_code_checks(graph, exclude_status=set(), config=overlay)
        implemented = next(c for c in checks if c.name == "code.implemented")
        assert implemented.details["total_requirements"] == 2
        assert "draft" not in implemented.message.lower()

    # Verifies: REQ-d00258-C
    def test_config_expects_implementation_composes_with_overlay(self):
        """Task 3.3's config mechanism (no flag) still works: a status marked
        ``expects_implementation=true`` in config is counted and not noted, and
        the overlay composes on top rather than clobbering it."""
        graph = self._active_plus_draft()
        cfg = {"statuses": {"Draft": {"expects_implementation": True}}}
        check = check_code_coverage(graph, config=cfg)
        assert check.details["total_requirements"] == 2
        assert "draft" not in check.message.lower()

    # Verifies: REQ-d00258-C
    def test_excluded_note_reads_overlay_resolver(self):
        """``_excluded_note`` derives 'excluded' from the same resolver the
        counts use, so a promoted status is absent from the note."""
        graph = self._active_plus_draft()
        assert "draft" in _excluded_note(graph, config={}).lower()
        overlay = config_with_active_overlay({}, ("Draft",))
        assert _excluded_note(graph, config=overlay) == ""


class TestCheckCoverageIntegrates:
    """Validates REQ-d00252-D, REQ-d00252-F: a requirement that delegates
    implementation via INTEGRATES counts as implemented in the coverage health
    check, so it is not a phantom coverage gap."""

    # Verifies: REQ-d00252-D
    def test_REQ_d00252_D_integrating_req_counts_implemented(self, tmp_path):
        """The 'code.implemented' coverage check credits APP-d00001 (which has
        no local code refs but integrates a library REQ) as covered."""
        from elspais.commands.health import check_code_coverage

        fed = _federate_integrates(tmp_path)
        check = check_code_coverage(fed, exclude_status=set())
        # The federation's only consumer REQ (APP-d00001) integrates a library
        # REQ; it must be counted among requirements with coverage.
        assert check.details["reqs_with_any_coverage"] >= 1
        assert check.details["reqs_with_direct_coverage"] >= 1


class TestWholeReqOnlyCoverageCheck:
    """Info-level check quantifying reliance on whole-requirement evidence.

    Validates REQ-d00258: over-crediting on the generous footing must be
    visible, not silent. INFO severity -> never fails the build.
    """

    def test_reports_blanket_only_assertions_info(self):
        from elspais.commands.health import check_whole_req_only_coverage
        from elspais.graph.annotators import annotate_coverage
        from tests.core.graph_test_helpers import (
            build_graph,
            make_code_ref,
            make_requirement,
        )

        graph = build_graph(
            make_requirement(
                "REQ-100",
                level="PRD",
                assertions=[{"label": "A", "text": "a"}, {"label": "B", "text": "b"}],
            ),
            make_code_ref(implements=["REQ-100"], source_path="src/impl.py"),  # blanket
        )
        annotate_coverage(graph)
        check = check_whole_req_only_coverage(graph)
        assert check.severity == "info"
        assert check.passed is True
        assert len(check.findings) == 1
        assert "REQ-100" in check.findings[0].message
        assert "2" in check.findings[0].message  # both A,B whole-req-only

    def test_no_findings_when_all_direct(self):
        from elspais.commands.health import check_whole_req_only_coverage
        from elspais.graph.annotators import annotate_coverage
        from tests.core.graph_test_helpers import (
            build_graph,
            make_code_ref,
            make_requirement,
        )

        graph = build_graph(
            make_requirement(
                "REQ-100",
                level="PRD",
                assertions=[{"label": "A", "text": "a"}],
            ),
            make_code_ref(implements=["REQ-100-A"], source_path="src/impl.py"),  # targeted
        )
        annotate_coverage(graph)
        check = check_whole_req_only_coverage(graph)
        assert check.findings == []


class TestCheckUncreditedEvidence:
    """REQ-d00274: evidence naming an assertion its chained dimension does not
    count is a health finding, error by default, naming the file and line the
    evidence was written on and distinguishing a passing test from a bare
    reference."""

    @staticmethod
    def _built_graph(*, with_result: bool = False, result_status: str = "passed"):
        from tests.core.graph_test_helpers import (
            build_graph,
            make_code_ref,
            make_requirement,
            make_test_ref,
        )

        contents = [
            make_requirement(
                "REQ-100",
                level="PRD",
                assertions=[{"label": "A", "text": "a"}, {"label": "B", "text": "b"}],
            ),
            make_code_ref(implements=["REQ-100-A"], source_path="src/impl.py"),
            make_test_ref(
                verifies=["REQ-100-B"],
                source_path="tests/test_b.py",
                start_line=5,
                end_line=6,
            ),
        ]
        if with_result:
            from tests.core.graph_test_helpers import make_test_result

            contents.append(
                make_test_result(
                    "result-b",
                    status=result_status,
                    test_id="test:tests/test_b.py:5",
                    match="source",
                )
            )
        return build_graph(*contents)

    # Verifies: REQ-d00274-A, REQ-d00274-C
    def test_error_by_default(self):
        """A/C: unimplemented-but-tested B is reported, error severity when
        the project configures nothing."""
        from elspais.graph.annotators import annotate_coverage

        graph = self._built_graph()
        annotate_coverage(graph)
        check = check_uncredited_evidence(graph)

        assert check.name == "tests.uncredited_evidence"
        assert check.category == "tests"
        assert check.severity == "error"
        assert check.passed is False
        assert len(check.findings) == 1
        finding = check.findings[0]
        assert finding.node_id == "REQ-100"
        assert "REQ-100-B" in finding.message

    # Verifies: REQ-d00274-D
    def test_finding_names_file_and_line_of_the_evidence(self):
        """D: the finding resolves to the TEST node's own file and line, not
        the requirement's spec location."""
        from elspais.graph.annotators import annotate_coverage

        graph = self._built_graph()
        annotate_coverage(graph)
        check = check_uncredited_evidence(graph)

        finding = check.findings[0]
        assert finding.file_path == "tests/test_b.py"
        assert finding.line == 5

    # Verifies: REQ-d00274-D
    def test_bare_reference_vs_passing_test_are_distinguished(self):
        """D: a test that only names the assertion reads differently from one
        that also carries a passing result."""
        from elspais.graph.annotators import annotate_coverage

        bare_graph = self._built_graph(with_result=False)
        annotate_coverage(bare_graph)
        bare_message = check_uncredited_evidence(bare_graph).findings[0].message
        assert "A test names" in bare_message
        assert "A passing test names" not in bare_message

        passing_graph = self._built_graph(with_result=True)
        annotate_coverage(passing_graph)
        passing_message = check_uncredited_evidence(passing_graph).findings[0].message
        assert "A passing test names" in passing_message

    # Verifies: REQ-d00274-D
    def test_failing_test_is_worded_as_failing(self):
        """D: a test that RAN and failed against an assertion nothing
        implements is the sharpest form of the defect, and must not read like
        a test that merely named it or one that passed."""
        from elspais.graph.annotators import annotate_coverage

        graph = self._built_graph(with_result=True, result_status="failed")
        annotate_coverage(graph)
        message = check_uncredited_evidence(graph).findings[0].message

        assert message.startswith("A failing test names")
        assert "REQ-100-B" in message

    # Verifies: REQ-d00274-D
    @pytest.mark.parametrize("status", ["skipped", ""])
    def test_test_without_a_verdict_is_not_worded_as_failing(self, status):
        """D: a status carrying neither verdict is reported as a bare
        reference. A skipped test did not fail, and the wording must not say
        it did."""
        from elspais.graph.annotators import annotate_coverage

        graph = self._built_graph(with_result=True, result_status=status)
        annotate_coverage(graph)
        message = check_uncredited_evidence(graph).findings[0].message

        assert message.startswith("A test names")
        assert "failing" not in message

    @staticmethod
    def _mixed_result_graph(first_status: str | None, second_status: str | None):
        """Two tests naming the same uncredited assertion B, with differing
        results: ``tests/test_b.py:5`` (resolved first) and
        ``tests/test_c.py:9``.

        A status of None means that test produced no RESULT node at all.
        """
        from tests.core.graph_test_helpers import (
            build_graph,
            make_code_ref,
            make_requirement,
            make_test_ref,
            make_test_result,
        )

        contents = [
            make_requirement(
                "REQ-100",
                level="PRD",
                assertions=[{"label": "A", "text": "a"}, {"label": "B", "text": "b"}],
            ),
            make_code_ref(implements=["REQ-100-A"], source_path="src/impl.py"),
        ]
        for index, (path, line, status) in enumerate(
            [("tests/test_b.py", 5, first_status), ("tests/test_c.py", 9, second_status)]
        ):
            contents.append(
                make_test_ref(
                    verifies=["REQ-100-B"], source_path=path, start_line=line, end_line=line + 1
                )
            )
            if status is not None:
                contents.append(
                    make_test_result(
                        f"result-{index}",
                        status=status,
                        test_id=f"test:{path}:{line}",
                        match="source",
                    )
                )
        return build_graph(*contents)

    # Verifies: REQ-d00274-D, REQ-p00019-J
    @pytest.mark.parametrize(
        "first_status,second_status,expected_file,expected_line",
        [
            ("passed", "failed", "tests/test_c.py", 9),
            ("failed", "passed", "tests/test_b.py", 5),
        ],
        ids=["passing-first", "failing-first"],
    )
    def test_failing_finding_locates_at_the_failing_test(
        self, first_status, second_status, expected_file, expected_line
    ):
        """J: the test the wording describes and the test the reader is sent
        to are the same one. Two tests name B, one passing and one failing;
        the message says "A failing test", so the location must be the FAILING
        test whichever of the two the sources happened to list first.

        Regression guard: reporting at the first source instead makes the
        passing-first case point at ``tests/test_b.py:5`` -- a true sentence
        over a false location.
        """
        from elspais.graph.annotators import annotate_coverage

        graph = self._mixed_result_graph(first_status, second_status)
        annotate_coverage(graph)
        finding = check_uncredited_evidence(graph).findings[0]

        assert finding.message.startswith("A failing test names")
        assert (finding.file_path, finding.line) == (expected_file, expected_line)

    # Verifies: REQ-d00274-D, REQ-p00019-J
    def test_passing_finding_locates_at_the_passing_test(self):
        """J, the other verdict: the first test names B and returned no result
        at all while the second passed. The message says "A passing test", so
        the reader is sent to the test that passed -- not to the resultless
        one that merely happens to be listed first."""
        from elspais.graph.annotators import annotate_coverage

        graph = self._mixed_result_graph(None, "passed")
        annotate_coverage(graph)
        finding = check_uncredited_evidence(graph).findings[0]

        assert finding.message.startswith("A passing test names")
        assert (finding.file_path, finding.line) == ("tests/test_c.py", 9)

    # Verifies: REQ-p00019-J
    def test_verdictless_finding_still_locates_at_its_evidence(self):
        """Two tests name B and neither returned a verdict, so no source can be
        pointed at as the one that did. The finding still names evidence it is
        about rather than losing its location -- the wording claims nothing
        about which of the two, so either is honest and the first stands."""
        from elspais.graph.annotators import annotate_coverage

        graph = self._mixed_result_graph(None, "skipped")
        annotate_coverage(graph)
        finding = check_uncredited_evidence(graph).findings[0]

        assert finding.message.startswith("A test names")
        assert (finding.file_path, finding.line) == ("tests/test_b.py", 5)

    # Verifies: REQ-d00274-C
    def test_configured_severity_is_honored(self):
        from elspais.graph.annotators import annotate_coverage

        graph = self._built_graph()
        annotate_coverage(graph)
        cfg = {"rules": {"coverage": {"uncredited_evidence": "warning"}}}
        check = check_uncredited_evidence(graph, config=cfg)

        assert check.severity == "warning"
        # "warning" still leaves the finding unresolved -- only "off", which
        # withholds the condition entirely, passes.
        assert check.passed is False

    # Verifies: REQ-d00274-C
    def test_off_severity_withholds_the_condition(self):
        """A project that sets the check "off" is not told about the condition
        at all: the check reports as skipped and carries no findings, where the
        same graph under the default severity produces one."""
        from elspais.graph.annotators import annotate_coverage

        graph = self._built_graph()
        annotate_coverage(graph)
        assert check_uncredited_evidence(graph).findings, "graph no longer exercises the check"

        cfg = {"rules": {"coverage": {"uncredited_evidence": "off"}}}
        check = check_uncredited_evidence(graph, config=cfg)

        assert check.passed is True
        assert check.severity == "info"
        assert check.findings == []
        assert check.details["skipped"] is True

    # Verifies: REQ-d00274
    def test_healthy_shape_produces_no_finding(self):
        """No evidence outside a chained dimension's denominator -> check
        passes with no findings."""
        from elspais.graph.annotators import annotate_coverage
        from tests.core.graph_test_helpers import (
            build_graph,
            make_code_ref,
            make_requirement,
            make_test_ref,
        )

        graph = build_graph(
            make_requirement(
                "REQ-200",
                level="PRD",
                assertions=[{"label": "A", "text": "a"}],
            ),
            make_code_ref(implements=["REQ-200-A"], source_path="src/impl.py"),
            make_test_ref(verifies=["REQ-200-A"], source_path="tests/test_a.py"),
        )
        annotate_coverage(graph)
        check = check_uncredited_evidence(graph)

        assert check.passed is True
        assert check.findings == []


class TestTestedBreakdownInHealth:
    """REQ-d00258-U: the tests.tested finding reports what came back."""

    def _graph(self) -> FederatedGraph:
        """One requirement: A passed, B failed, C awaiting a result."""

        def dim(fractions, **kwargs):
            return CoverageDimension(
                total=3,
                immediate_direct_by_label=dict(fractions),
                **kwargs,
            )

        req = _make_req("REQ-d00001")
        req.set_metric(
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
        return _make_graph(req)

    # Verifies: REQ-d00258-U
    def test_message_breaks_the_tested_figure_down(self):
        check = check_dimension_coverage(self._graph(), "tested", config={})

        assert "1 passed / 1 failed / 1 awaiting a result" in check.message
        assert check.details["tested_passed"] == 1
        assert check.details["tested_failed"] == 1
        assert check.details["tested_awaiting"] == 1

    # Verifies: REQ-d00258-V
    def test_breakdown_belongs_to_tested_alone(self):
        """It breaks Tested down, so it means nothing beside another dimension
        and must not appear in one."""
        check = check_dimension_coverage(self._graph(), "implemented", config={})

        assert "awaiting a result" not in check.message
        assert check.details["tested_passed"] == 0
        assert check.details["tested_failed"] == 0
        assert check.details["tested_awaiting"] == 0


class TestCheckExternalTests:
    """REQ-d00276: tests reaching no requirement are reported as their own
    set, split by what each returned, located at file and line, and failing
    the check only where one of them failed."""

    @staticmethod
    def _graph(*outside: tuple[str, int, str | None]):
        """A requirement with one test of its own, plus the given outsiders.

        Each outsider is ``(path, line, status)``; a status of None means that
        test produced no RESULT node at all. ``tests/test_in.py`` always names
        the requirement, so the estate is never empty and an outsider is
        reported for reaching no requirement rather than for being the only
        test there is.
        """
        from tests.core.graph_test_helpers import (
            build_graph,
            make_requirement,
            make_test_ref,
            make_test_result,
        )

        contents = [
            make_requirement(
                "REQ-100",
                level="PRD",
                assertions=[{"label": "A", "text": "a"}],
            ),
            make_test_ref(
                verifies=["REQ-100-A"],
                source_path="tests/test_in.py",
                start_line=3,
                end_line=4,
            ),
        ]
        for index, (path, line, status) in enumerate(outside):
            contents.append(
                make_test_ref(verifies=[], source_path=path, start_line=line, end_line=line + 1)
            )
            if status is not None:
                contents.append(
                    make_test_result(
                        f"result-{index}",
                        status=status,
                        test_id=f"test:{path}:{line}",
                        match="source",
                    )
                )
        return build_graph(*contents)

    # Verifies: REQ-d00276-A, REQ-d00276-C
    def test_failing_outsider_fails_the_check_at_the_configured_severity(self):
        """C: a failing test outside the estate is reported at the severity
        the project sets for it."""
        check = check_external_tests(
            self._graph(("tests/test_out.py", 9, "failed")),
            {"rules": {"coverage": {"external_test_failure": "error"}}},
        )

        assert check.name == "tests.external"
        assert check.category == "tests"
        assert check.severity == "error"
        assert check.passed is False

    # Verifies: REQ-d00276-C
    def test_warning_is_the_severity_when_nothing_is_configured(self):
        """C: the project configuring nothing gets a warning, not silence and
        not an error."""
        check = check_external_tests(self._graph(("tests/test_out.py", 9, "failed")), {})

        assert check.severity == "warning"
        assert check.passed is False

    # Verifies: REQ-d00276-A, REQ-d00276-C
    @pytest.mark.parametrize("status", ["passed", None], ids=["passed", "awaiting"])
    def test_outsider_that_did_not_fail_is_reported_without_failing(self, status):
        """A/C: a passing test outside the estate, and one still awaiting a
        result, are both disclosed -- neither is a defect to fail on."""
        check = check_external_tests(self._graph(("tests/test_out.py", 9, status)), {})

        assert check.passed is True
        assert check.severity == "info"
        assert len(check.findings) == 1
        assert "tests/test_out.py" in check.findings[0].file_path

    # Verifies: REQ-d00276-B
    def test_counts_split_by_what_each_test_returned(self):
        """B: passed, failed and awaiting are three states, counted apart."""
        check = check_external_tests(
            self._graph(
                ("tests/test_p.py", 3, "passed"),
                ("tests/test_f.py", 5, "failed"),
                ("tests/test_n.py", 7, None),
                ("tests/test_p2.py", 11, "passed"),
            ),
            {},
        )

        assert check.details == {"passed": 2, "failed": 1, "awaiting_result": 1}
        assert "2 passed, 1 failed, 1 awaiting a result" in check.message
        assert len(check.findings) == 4

    # Verifies: REQ-d00276-B, REQ-d00276-D
    def test_each_finding_names_its_file_line_and_verdict(self):
        """B/D: a reader is sent to the test the wording describes."""
        check = check_external_tests(
            self._graph(
                ("tests/test_p.py", 3, "passed"),
                ("tests/test_f.py", 5, "failed"),
                ("tests/test_n.py", 7, None),
            ),
            {},
        )

        located = {(f.file_path, f.line): f.message for f in check.findings}
        assert "(passed)" in located[("tests/test_p.py", 3)]
        assert "(failed)" in located[("tests/test_f.py", 5)]
        assert "(awaiting a result)" in located[("tests/test_n.py", 7)]

    # Verifies: REQ-d00323-T
    @pytest.mark.parametrize(
        ("status", "verdict"),
        [("failed", "failed"), ("passed", "passed"), ("skipped", "awaiting a result")],
    )
    def test_a_verdict_read_from_carried_results_says_why_they_are_carried(self, status, verdict):
        """T: a reader who does not rerun the target must know the verdict may
        describe another commit; a test awaiting a result has no verdict to qualify."""
        from elspais.graph import NodeKind

        graph = self._graph(("tests/test_out.py", 9, status))
        test = graph.find_by_id("test:tests/test_out.py:9")
        results = [c for c in test.iter_children() if c.kind == NodeKind.RESULT]
        assert results
        for result in results:
            result.set_field("carried_reason", "its run recorded no commit")

        check = check_external_tests(graph, {})

        (finding,) = check.findings
        if verdict == "awaiting a result":
            assert "(awaiting a result)" in finding.message
            assert "carried" not in finding.message
        else:
            assert f"({verdict}; carried results: its run recorded no commit)" in finding.message
        # The reason sits beside the verdict and never changes it.
        assert check.passed is (status != "failed")

    # Verifies: REQ-d00276-C
    def test_configuring_off_withholds_the_report(self):
        """C: a project may decide a failing outsider is not its problem. Set
        "off", the condition is not reported here at all -- the check is
        emitted as skipped, where the same graph under the default severity
        fails and names the test."""
        graph = self._graph(("tests/test_out.py", 9, "failed"))
        reported = check_external_tests(graph, {})
        assert reported.passed is False
        assert len(reported.findings) == 1

        check = check_external_tests(
            graph,
            {"rules": {"coverage": {"external_test_failure": "off"}}},
        )

        assert check.passed is True
        assert check.severity == "info"
        assert check.findings == []
        assert check.details["skipped"] is True

    # Verifies: REQ-d00276-A
    def test_every_test_reaching_a_requirement_passes_and_says_so(self):
        """A: with no such set to report, the check says the estate covers
        every test rather than reporting an empty one."""
        check = check_external_tests(self._graph(), {})

        assert check.passed is True
        assert check.severity == "info"
        assert check.message == "Every test reaches a requirement"
        assert check.findings == []

    # Verifies: REQ-d00276-A
    def test_reporting_moves_no_coverage_figure(self):
        """A: the check is read-only with respect to coverage -- an outsider
        neither credits nor discredits the requirement it does not name."""
        from elspais.graph.annotators import annotate_coverage

        graph = self._graph(("tests/test_out.py", 9, "failed"))
        annotate_coverage(graph)
        before = graph.find_by_id("REQ-100").get_metric("rollup_metrics")
        snapshot = (
            before.tested.immediate_direct,
            before.verified.immediate_direct,
            before.verified.has_failures,
        )

        check_external_tests(graph, {})

        after = graph.find_by_id("REQ-100").get_metric("rollup_metrics")
        assert (
            after.tested.immediate_direct,
            after.verified.immediate_direct,
            after.verified.has_failures,
        ) == snapshot
        # The outsider's failure is genuinely outside the figure it left alone.
        assert after.verified.has_failures is False
        assert after.tested.immediate_direct == 1.0
