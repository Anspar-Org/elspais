"""The commit of a tree, and the commit a run records.

A tree names its commit in one of three ways. A plain checkout names it by
its HEAD. A tree whose history was made for another purpose names it in a
file the project declares, and that file wins over the history. A tree with
no history at all names it in the same file. Where neither names a commit,
the commit is unknown, and an empty string stands for it.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

from elspais.utilities.fingerprint import finish_run, read_fingerprint, start_run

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
# A full commit name no history in these tests holds.
_STAMPED = "0123456789abcdef0123456789abcdef01234567"
_STAMPED_SHA256 = "89abcdef" * 8

_JUNIT = '<?xml version="1.0"?><testsuite name="s" tests="0"></testsuite>\n'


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


def _tree(root: Path) -> Path:
    (root / "src").mkdir(parents=True)
    (root / "src" / "a.py").write_text("x = 1\n", encoding="utf-8")
    return root


def _checkout(root: Path) -> tuple[Path, str]:
    """A git checkout of a tree with one commit; returns the root and HEAD."""
    _tree(root)
    _git(root, "init", "-q", "-b", "main")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "first")
    return root, _git(root, "rev-parse", "HEAD")


def _config(source_commit_file: str = "") -> dict:
    test: dict = {
        "enabled": True,
        "targets": [{"name": "unit", "reporter": "junit", "results": "junit.xml"}],
    }
    if source_commit_file:
        test["source_commit_file"] = source_commit_file
    return {"project": {"name": "commit", "namespace": "REQ"}, "scanning": {"test": test}}


def _recorded_commit(root: Path, config: dict) -> str:
    """Record one run of the target and return the commit its fingerprint names."""
    folder = start_run(root, config, "unit")
    (folder / "junit.xml").write_text(_JUNIT, encoding="utf-8")
    finish_run(root, config, "unit")
    fingerprint = read_fingerprint(folder)
    assert fingerprint is not None
    return fingerprint["commit"]


# --- tree_commit -------------------------------------------------------------


# Verifies: REQ-d00335-E
def test_a_plain_checkout_names_its_head(tmp_path: Path) -> None:
    root, head = _checkout(tmp_path / "repo")

    from elspais.utilities.git import tree_commit

    assert tree_commit(root) == head


# Verifies: REQ-d00335-E
def test_a_declared_file_the_checkout_does_not_hold_falls_back_to_head(tmp_path: Path) -> None:
    root, head = _checkout(tmp_path / "repo")

    from elspais.utilities.git import tree_commit

    assert tree_commit(root, _STAMP) == head


# Verifies: REQ-d00335-B+C
@pytest.mark.parametrize(
    ("text", "expected"),
    [
        pytest.param(_STAMPED + "\n", _STAMPED, id="sha1"),
        pytest.param(_STAMPED.upper() + "\n", _STAMPED, id="sha1-uppercase"),
        pytest.param("  " + _STAMPED_SHA256 + "\n\n", _STAMPED_SHA256, id="sha256-padded"),
    ],
)
def test_a_declared_file_wins_over_a_history_made_for_another_purpose(
    tmp_path: Path, text: str, expected: str
) -> None:
    """HEAD names an unrelated commit; the declared file names the source."""
    root, head = _checkout(tmp_path / "repo")
    (root / _STAMP).write_text(text, encoding="utf-8")

    assert head != expected
    from elspais.utilities.git import tree_commit

    assert tree_commit(root, _STAMP) == expected


# Verifies: REQ-d00335-C
def test_a_tree_with_no_history_takes_its_commit_from_the_declared_file(tmp_path: Path) -> None:
    root = _tree(tmp_path / "extracted")
    (root / _STAMP).write_text(_STAMPED + "\n", encoding="utf-8")

    from elspais.utilities.git import tree_commit

    assert tree_commit(root, _STAMP) == _STAMPED


# Verifies: REQ-d00335-B
def test_a_file_that_is_not_declared_names_nothing(tmp_path: Path) -> None:
    """The file counts only where the project declares it."""
    root = _tree(tmp_path / "extracted")
    (root / _STAMP).write_text(_STAMPED + "\n", encoding="utf-8")

    from elspais.utilities.git import tree_commit

    assert tree_commit(root) == ""


# Verifies: REQ-d00335-D
@pytest.mark.parametrize(
    "text",
    [
        pytest.param("", id="empty"),
        pytest.param("not a commit\n", id="garbage"),
        pytest.param(_STAMPED[:12] + "\n", id="abbreviated"),
        pytest.param(_STAMPED + "\n" + _STAMPED_SHA256[:40] + "\n", id="two-lines"),
        pytest.param(_STAMPED[:-1] + "g\n", id="not-hex"),
    ],
)
def test_a_malformed_declared_file_makes_the_commit_unknown_without_reading_head(
    tmp_path: Path, text: str
) -> None:
    root, head = _checkout(tmp_path / "repo")
    (root / _STAMP).write_text(text, encoding="utf-8")

    assert head
    from elspais.utilities.git import tree_commit

    assert tree_commit(root, _STAMP) == ""


# Verifies: REQ-d00335-F
@pytest.mark.parametrize("declared", ["", _STAMP], ids=["none-declared", "declared-absent"])
def test_a_tree_with_no_history_and_no_file_has_an_unknown_commit(
    tmp_path: Path, declared: str
) -> None:
    root = _tree(tmp_path / "extracted")

    from elspais.utilities.git import tree_commit

    assert tree_commit(root, declared) == ""


# Verifies: REQ-d00335-E+F
@pytest.mark.parametrize("tracked", [True, False], ids=["tracked-subdirectory", "untracked"])
def test_head_names_a_subdirectory_only_where_its_commit_holds_it(
    tmp_path: Path, tracked: bool
) -> None:
    """A tree extracted inside another checkout is not named by that checkout's HEAD."""
    outer, _ = _checkout(tmp_path / "outer")
    inner = _tree(outer / "nested")
    if tracked:
        _git(outer, "add", "-A")
        _git(outer, "commit", "-q", "-m", "track nested")
    head = _git(outer, "rev-parse", "HEAD")

    from elspais.utilities.git import tree_commit

    assert tree_commit(inner) == (head if tracked else "")


# Verifies: REQ-d00335-C+G
def test_commit_state_names_the_commit_tree_commit_names(tmp_path: Path) -> None:
    from elspais.utilities.git import commit_state

    root, _ = _checkout(tmp_path / "repo")
    (root / _STAMP).write_text(_STAMPED + "\n", encoding="utf-8")

    assert commit_state(root, _STAMP)[0] == _STAMPED


# --- the commit a run records -----------------------------------------------


# Verifies: REQ-d00335-A+E
def test_a_run_in_a_plain_checkout_records_its_head(tmp_path: Path) -> None:
    root, head = _checkout(tmp_path / "repo")

    assert _recorded_commit(root, _config(_STAMP)) == head


# Verifies: REQ-d00335-A+B+C
def test_a_run_in_a_made_history_records_the_declared_commit(tmp_path: Path) -> None:
    root, head = _checkout(tmp_path / "repo")
    (root / _STAMP).write_text(_STAMPED + "\n", encoding="utf-8")

    assert head != _STAMPED
    assert _recorded_commit(root, _config(_STAMP)) == _STAMPED


# Verifies: REQ-d00335-A+C
def test_a_run_in_a_tree_with_no_history_records_the_declared_commit(tmp_path: Path) -> None:
    root = _tree(tmp_path / "extracted")
    (root / _STAMP).write_text(_STAMPED + "\n", encoding="utf-8")

    assert _recorded_commit(root, _config(_STAMP)) == _STAMPED


# Verifies: REQ-d00335-A+F
def test_a_run_in_a_tree_naming_no_commit_records_an_unknown_commit(tmp_path: Path) -> None:
    root = _tree(tmp_path / "extracted")

    assert _recorded_commit(root, _config(_STAMP)) == ""
