"""A result is carried by the commit it was produced at, not by the files of the tree.

A report describes one commit: the commit of the tree it reads. A result is
fresh exactly when the run that produced it executed at that commit, and
carried when it executed at another commit or when either commit is unknown.
Files that change in the tree without changing the commit (a rewritten lock
file, a generated file, a downloaded tool) leave the result fresh, although
the content judgement still finds them and still decides what a stale-only
run executes.
"""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

import pytest

from elspais.config import load_config, validate_config
from elspais.graph.factory import build_graph
from elspais.graph.GraphNode import NodeKind, parse_structural_id
from elspais.utilities.fingerprint import FINGERPRINT_NAME, judge, target_folder
from tests.core.graph_test_helpers import record_run

_HOOK_GIT_VARS = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE")
_GIT_ENV = {
    **{k: v for k, v in os.environ.items() if k not in _HOOK_GIT_VARS},
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_AUTHOR_NAME": "Test",
    "GIT_AUTHOR_EMAIL": "test@example.com",
    "GIT_COMMITTER_NAME": "Test",
    "GIT_COMMITTER_EMAIL": "test@example.com",
}

_STAMP = "COMMIT"
_STAMPED = "0123456789abcdef0123456789abcdef01234567"
_OTHER_STAMPED = "fedcba9876543210fedcba9876543210fedcba98"

_SPEC = """\
# Requirements

---

### {ns}-d00001: {ns} One

The system SHALL do one.

## Assertions

A. The system SHALL do one.

*End* *{ns} One*
---

### {ns}-d00002: {ns} Two

The system SHALL do two.

## Assertions

A. The system SHALL do two.

*End* *{ns} Two*
---
"""

_CONFIG = """\
version = 5

[project]
name = "{name}"
namespace = "{ns}"

[levels.dev]
rank = 1
letter = "d"
implements = ["dev"]

[id-patterns]
canonical = "{{namespace}}-{{level.letter}}{{component}}"

[id-patterns.component]
style = "numeric"
digits = 5
leading_zeros = true

[scanning.spec]
directories = ["spec"]

[scanning.code]
directories = ["src"]

[scanning.test]
enabled = true
directories = ["tests"]
file_patterns = ["test_*.py"]
{scanning_extra}
[[scanning.test.targets]]
name = "a"
command = "true"
reporter = "junit"
results = "results.xml"
match = "source"
coverage = "lcov.info"
coverage_format = "lcov"
credit_coverage = "tested"

[rules.hierarchy]
allow_circular = false
allow_structural_orphans = true

[rules.format]
require_hash = false
require_assertions = false
require_status = false
{extra}"""

_CODE = """\
# Implements: {ns}-d00001-A
def thing():
    x = 1
    y = 2
    return x + y
"""

# Two of the function's three executable lines ran.
_LCOV = """\
SF:src/main.py
DA:3,1
DA:4,1
DA:5,0
end_of_record
"""

# One passing test and one failing test, so a carried failure can be read.
_RESULTS = """\
<?xml version="1.0" encoding="UTF-8"?>
<testsuite name="{prefix}" tests="2">
  <testcase name="test_{prefix}_one" classname="tests.test_{prefix}_one" time="0.01"/>
  <testcase name="test_{prefix}_two" classname="tests.test_{prefix}_two" time="0.01">
    <failure message="assertion failed">boom</failure>
  </testcase>
</testsuite>
"""

_ASSOCIATE_DECLARATION = """
[associates.asc]
path = "../assoc"
namespace = "ASC"
"""


def _git(root: Path, *args: str) -> str:
    done = subprocess.run(
        ["git", "-c", "commit.gpgsign=false", "-c", "core.hooksPath=/dev/null", *args],
        cwd=root,
        check=True,
        capture_output=True,
        text=True,
        env=_GIT_ENV,
    )
    return done.stdout.strip()


def _head(root: Path) -> str:
    return _git(root, "rev-parse", "HEAD")


def _write_tree(
    root: Path, *, name: str, ns: str, prefix: str, stamp: str | None = None, extra: str = ""
) -> None:
    """Write one project: two requirements, a source file, two tests, a lock file.

    With ``stamp``, the project declares the file ``COMMIT`` and the tree holds
    it, naming ``stamp``.
    """
    (root / "spec").mkdir(parents=True)
    (root / "spec" / "reqs.md").write_text(_SPEC.format(ns=ns), encoding="utf-8")
    (root / "src").mkdir()
    (root / "src" / "main.py").write_text(_CODE.format(ns=ns), encoding="utf-8")
    (root / "tests").mkdir()
    for number, word in enumerate(("one", "two"), start=1):
        test = f"test_{prefix}_{word}"
        (root / "tests" / f"{test}.py").write_text(
            f"# Verifies: {ns}-d0000{number}-A\ndef {test}():\n    pass\n", encoding="utf-8"
        )
    (root / "pubspec.lock").write_text("packages:\n  a: 1.0.0\n", encoding="utf-8")
    scanning_extra = f'source_commit_file = "{_STAMP}"\n' if stamp is not None else ""
    (root / ".elspais.toml").write_text(
        _CONFIG.format(name=name, ns=ns, scanning_extra=scanning_extra, extra=extra),
        encoding="utf-8",
    )
    if stamp is not None:
        (root / _STAMP).write_text(stamp + "\n", encoding="utf-8")


def _commit_all(root: Path) -> str:
    _git(root, "init", "-q", "-b", "main")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "first")
    return _head(root)


def _record(root: Path, prefix: str) -> None:
    record_run(root, "a", {"results.xml": _RESULTS.format(prefix=prefix), "lcov.info": _LCOV})


def _checkout(tmp_path: Path) -> tuple[Path, str]:
    """A committed checkout whose one target was run at HEAD; returns the root and HEAD."""
    root = tmp_path / "repo"
    _write_tree(root, name="repo", ns="REQ", prefix="repo")
    head = _commit_all(root)
    _record(root, "repo")
    return root, head


def _build(root: Path):
    return build_graph(config_path=root / ".elspais.toml", repo_root=root)


def _results(graph) -> dict[str, dict[str, dict]]:
    """Each RESULT node as ``{namespace: {test name: {"carried", "reason"}}}``."""
    found: dict[str, dict[str, dict]] = {}
    for node in graph.iter_by_kind(NodeKind.RESULT):
        namespace = parse_structural_id(node.id)[1]
        found.setdefault(namespace, {})[node.get_field("name")] = {
            "carried": bool(node.get_field("carried")),
            "reason": node.get_field("carried_reason"),
        }
    return found


def _carried(graph) -> dict[str, dict[str, bool]]:
    return {
        ns: {test: entry["carried"] for test, entry in tests.items()}
        for ns, tests in _results(graph).items()
    }


def _main_file(graph):
    return next(
        f
        for f in graph.iter_by_kind(NodeKind.FILE)
        if f.get_field("relative_path") == "src/main.py"
    )


def _patch_fingerprint_commit(root: Path, commit: str) -> None:
    """Rewrite the commit the recorded run of target ``a`` names."""
    folder = target_folder(root, validate_config(load_config(root / ".elspais.toml")), "a")
    path = folder / FINGERPRINT_NAME
    data = json.loads(path.read_text(encoding="utf-8"))
    data["commit"] = commit
    path.write_text(json.dumps(data, indent=1, sort_keys=True) + "\n", encoding="utf-8")


def _judge(root: Path):
    return judge(root, validate_config(load_config(root / ".elspais.toml")), "a")


# Changes to the tree that leave its commit where it was.
def _add_extra_file(root: Path) -> None:
    (root / "notes.txt").write_text("written after the run\n", encoding="utf-8")


def _rewrite_lock_file(root: Path) -> None:
    (root / "pubspec.lock").write_text("packages:\n  a: 1.0.1\n", encoding="utf-8")


def _generate_file(root: Path) -> None:
    (root / "build" / "generated").mkdir(parents=True)
    (root / "build" / "generated" / "main.g.dart").write_text("// generated\n", encoding="utf-8")


def _download_tool(root: Path) -> None:
    (root / "tools" / "bin").mkdir(parents=True)
    (root / "tools" / "bin" / "linter").write_bytes(b"\x7fELF\x02\x01\x01\x00" + bytes(64))


_SAME_COMMIT_CHANGES = [
    pytest.param(_add_extra_file, id="extra-file"),
    pytest.param(_rewrite_lock_file, id="rewritten-lock-file"),
    pytest.param(_generate_file, id="generated-file"),
    pytest.param(_download_tool, id="downloaded-tool"),
]


# --- results at the described commit -----------------------------------------


# Verifies: REQ-d00323-R+W
@pytest.mark.parametrize("change", _SAME_COMMIT_CHANGES)
def test_a_result_produced_at_the_described_commit_is_not_carried_whatever_the_files_hold(
    tmp_path: Path, change
) -> None:
    root, head = _checkout(tmp_path)
    change(root)

    # Negative control: the content judgement still sees the change.
    assert _judge(root).state == "stale"
    assert _head(root) == head

    graph = _build(root)
    results = _results(graph)

    assert _carried(graph) == {"REQ": {"test_repo_one": False, "test_repo_two": False}}
    assert {entry["reason"] for entry in results["REQ"].values()} == {""}


# --- results at another commit ------------------------------------------------


# Verifies: REQ-d00323-R+T
def test_a_result_produced_at_another_commit_is_carried_and_names_both_commits(
    tmp_path: Path,
) -> None:
    """HEAD moves with no change to any file, so only provenance can carry the result."""
    root, produced = _checkout(tmp_path)
    _git(root, "commit", "-q", "--allow-empty", "-m", "second")
    described = _head(root)

    assert described != produced
    assert _judge(root).state == "fresh"

    graph = _build(root)
    results = _results(graph)

    assert _carried(graph) == {"REQ": {"test_repo_one": True, "test_repo_two": True}}
    failed = results["REQ"]["test_repo_two"]["reason"]
    assert produced[:12] in failed
    assert described[:12] in failed


# Verifies: REQ-d00323-R+T
def test_a_result_whose_declared_commit_changed_is_carried(tmp_path: Path) -> None:
    """A tree with no history: the declared file is rewritten to name another commit."""
    root = tmp_path / "extracted"
    _write_tree(root, name="extracted", ns="REQ", prefix="ext", stamp=_STAMPED)
    _record(root, "ext")
    (root / _STAMP).write_text(_OTHER_STAMPED + "\n", encoding="utf-8")

    graph = _build(root)
    results = _results(graph)

    assert _carried(graph) == {"REQ": {"test_ext_one": True, "test_ext_two": True}}
    failed = results["REQ"]["test_ext_two"]["reason"]
    assert _STAMPED[:12] in failed
    assert _OTHER_STAMPED[:12] in failed


# --- unknown commits ----------------------------------------------------------


def _unknown_producer(tmp_path: Path) -> Path:
    """A checkout whose run recorded no commit; the report's commit is HEAD."""
    root, _ = _checkout(tmp_path)
    _patch_fingerprint_commit(root, "")
    return root


def _unknown_described(tmp_path: Path) -> Path:
    """A tree naming no commit; the run's record names one."""
    root = tmp_path / "extracted"
    _write_tree(root, name="extracted", ns="REQ", prefix="repo")
    _record(root, "repo")
    _patch_fingerprint_commit(root, _STAMPED)
    return root


def _both_unknown(tmp_path: Path) -> Path:
    """A tree naming no commit, run there, so its run recorded none either."""
    root = tmp_path / "extracted"
    _write_tree(root, name="extracted", ns="REQ", prefix="repo")
    _record(root, "repo")
    return root


# Verifies: REQ-d00323-S+T
@pytest.mark.parametrize(
    "make",
    [
        pytest.param(_unknown_producer, id="producing-commit-unknown"),
        pytest.param(_unknown_described, id="described-commit-unknown"),
        pytest.param(_both_unknown, id="both-unknown"),
    ],
)
def test_a_result_is_carried_where_either_commit_is_unknown(tmp_path: Path, make) -> None:
    root = make(tmp_path)

    assert _judge(root).state == "fresh"

    graph = _build(root)
    results = _results(graph)

    assert _carried(graph) == {"REQ": {"test_repo_one": True, "test_repo_two": True}}
    assert results["REQ"]["test_repo_two"]["reason"]


# Verifies: REQ-d00323-R+S
@pytest.mark.parametrize(
    ("recorded", "described", "fresh"),
    [
        pytest.param(_STAMPED, _STAMPED, True, id="same"),
        pytest.param(_STAMPED, _OTHER_STAMPED, False, id="different"),
        pytest.param("", _STAMPED, False, id="recorded-unknown"),
        pytest.param(_STAMPED, "", False, id="described-unknown"),
        pytest.param("", "", False, id="both-unknown"),
    ],
)
def test_the_carried_reason_is_empty_only_for_one_known_commit(
    recorded: str, described: str, fresh: bool
) -> None:
    from elspais.utilities.fingerprint import carried_reason

    reason = carried_reason({"commit": recorded}, described)

    assert (reason == "") is fresh
    if recorded and described and not fresh:
        assert recorded[:12] in reason
        assert described[:12] in reason


# Verifies: REQ-d00323-S
def test_a_result_with_no_fingerprint_has_a_carried_reason() -> None:
    from elspais.utilities.fingerprint import carried_reason

    assert carried_reason(None, _STAMPED)


# --- federation ---------------------------------------------------------------


@pytest.fixture
def federation(tmp_path: Path) -> tuple[Path, Path]:
    """A committed root federating an associate tree with no history but a declared file.

    The root declares no file; the associate declares ``COMMIT``, naming a
    commit the root's history does not hold. Each member ran its target in
    its own tree. Returns ``(root, associate)``.
    """
    root = tmp_path / "root"
    _write_tree(root, name="root", ns="REQ", prefix="root", extra=_ASSOCIATE_DECLARATION)
    _commit_all(root)
    assoc = tmp_path / "assoc"
    _write_tree(assoc, name="assoc", ns="ASC", prefix="asc", stamp=_STAMPED)
    _record(root, "root")
    _record(assoc, "asc")
    assert _head(root) != _STAMPED
    return root, assoc


# Verifies: REQ-d00323-X
# Verifies: REQ-d00335-G
def test_each_member_is_judged_against_the_commit_of_its_own_tree(
    federation: tuple[Path, Path],
) -> None:
    root, _ = federation

    assert _carried(_build(root)) == {
        "REQ": {"test_root_one": False, "test_root_two": False},
        "ASC": {"test_asc_one": False, "test_asc_two": False},
    }


# Verifies: REQ-d00323-X+T
def test_a_member_whose_tree_names_another_commit_has_its_results_carried(
    federation: tuple[Path, Path],
) -> None:
    root, assoc = federation
    (assoc / _STAMP).write_text(_OTHER_STAMPED + "\n", encoding="utf-8")

    graph = _build(root)

    assert _carried(graph) == {
        "REQ": {"test_root_one": False, "test_root_two": False},
        "ASC": {"test_asc_one": True, "test_asc_two": True},
    }
    failed = _results(graph)["ASC"]["test_asc_two"]["reason"]
    assert _STAMPED[:12] in failed
    assert _OTHER_STAMPED[:12] in failed


# --- line coverage ------------------------------------------------------------


# Verifies: REQ-d00323-U+W
@pytest.mark.parametrize("change", _SAME_COMMIT_CHANGES)
def test_line_coverage_measured_at_the_described_commit_is_not_carried(
    tmp_path: Path, change
) -> None:
    root, _ = _checkout(tmp_path)
    change(root)

    assert _judge(root).state == "stale"

    graph = _build(root)
    main = _main_file(graph)
    metrics = graph.find_by_id("REQ-d00001").get_metric("rollup_metrics")

    assert main.get_field("line_coverage")
    assert main.get_field("line_coverage_fresh") is True
    assert main.get_field("line_coverage_carried_reason") == ""
    assert metrics.code_tested.has_measurement
    assert metrics.code_tested.carried is False
    assert metrics.code_tested.carried_reason == ""


# Verifies: REQ-d00323-U+V
def test_line_coverage_measured_at_another_commit_is_carried_and_says_why(
    tmp_path: Path,
) -> None:
    root, produced = _checkout(tmp_path)
    _git(root, "commit", "-q", "--allow-empty", "-m", "second")
    described = _head(root)

    assert _judge(root).state == "fresh"

    graph = _build(root)
    main = _main_file(graph)
    metrics = graph.find_by_id("REQ-d00001").get_metric("rollup_metrics")

    assert main.get_field("line_coverage")
    assert main.get_field("line_coverage_fresh") is False
    assert metrics.code_tested.has_measurement
    assert metrics.code_tested.carried is True
    for reason in (
        main.get_field("line_coverage_carried_reason"),
        metrics.code_tested.carried_reason,
    ):
        assert produced[:12] in reason
        assert described[:12] in reason


# --- stale-only selection keeps the content judgement ---------------------------


# Verifies: REQ-d00315-C
@pytest.mark.parametrize("changed", [False, True], ids=["inputs-unchanged", "input-changed"])
def test_a_stale_only_run_selects_by_content_at_the_described_commit(
    tmp_path: Path, changed: bool
) -> None:
    """A run recorded at HEAD is executed again once an input changes, though HEAD did not move."""
    from elspais.commands.test_runner import not_fresh_targets

    root, head = _checkout(tmp_path)
    if changed:
        _rewrite_lock_file(root)
    config = validate_config(load_config(root / ".elspais.toml"))
    fingerprint = json.loads(
        (target_folder(root, config, "a") / FINGERPRINT_NAME).read_text(encoding="utf-8")
    )

    execute, carry = not_fresh_targets(config, root, None)

    assert fingerprint["commit"] == head == _head(root)
    assert (execute, carry) == (({"a"}, set()) if changed else (set(), {"a"}))
