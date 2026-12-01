"""Tests for a served graph noticing a changed environment when a request asks for it."""

from __future__ import annotations

from pathlib import Path

import pytest

from elspais.server.watch import environment_changes, watch_set
from elspais.utilities.fingerprint import forget_probes, judge, probe_digests

_CONFIG = """\
version = 5

[project]
name = "env"
namespace = "REQ"

[scanning.test]
enabled = true

[[scanning.test.targets]]
name = "unit"
reporter = "junit"
results = "junit.xml"
environment_probes = [{ name = "tool", command = "printenv TOOL_VERSION" }]
"""


def _repo(tmp_path: Path) -> Path:
    """A repository holding one recorded run of its target, so a judgement probes."""
    from elspais.config import get_config
    from elspais.utilities.fingerprint import finish_run, start_run

    (tmp_path / ".elspais.toml").write_text(_CONFIG, encoding="utf-8")
    config = get_config(start_path=tmp_path)
    folder = start_run(tmp_path, config, "unit")
    (folder / "junit.xml").write_text('<testsuite name="s" tests="0"/>\n', encoding="utf-8")
    finish_run(tmp_path, config, "unit")
    forget_probes()
    return tmp_path


@pytest.fixture(autouse=True)
def _probes(monkeypatch):
    monkeypatch.setenv("TOOL_VERSION", "1")
    forget_probes()
    yield
    forget_probes()


def _members(root: Path):
    from elspais.config import get_config

    return [(root, get_config(start_path=root))]


# Verifies: REQ-d00311-R
def test_a_changed_probe_is_named_and_an_unchanged_one_is_not(tmp_path, monkeypatch):
    root = _repo(tmp_path)
    members = _members(root)
    judge(root, members[0][1], "unit")
    recorded = probe_digests()
    watch = watch_set(members)

    assert environment_changes(watch, recorded) == ([], recorded)
    monkeypatch.setenv("TOOL_VERSION", "2")
    changes, measured = environment_changes(watch, recorded)
    assert changes == ["target unit: environment probe 'tool' changed"]
    assert measured != recorded


# Verifies: REQ-d00311-R
def test_the_watch_keys_each_probe_as_the_judgement_recorded_it(tmp_path):
    root = _repo(tmp_path)
    members = _members(root)
    judge(root, members[0][1], "unit")
    assert {w.probe.key for w in watch_set(members).probes} == set(probe_digests())


# Verifies: REQ-d00311-R
def test_a_probe_the_build_never_ran_is_not_watched(tmp_path, monkeypatch):
    root = _repo(tmp_path)
    watch = watch_set(_members(root))
    monkeypatch.setenv("TOOL_VERSION", "2")
    assert environment_changes(watch, {}) == ([], {})


def _state(root: Path):
    from elspais.server.state import AppState

    return AppState.from_config(repo_root=root)


# Verifies: REQ-d00311-R
def test_a_changed_environment_rebuilds_with_the_digests_just_measured(tmp_path, monkeypatch):
    root = _repo(tmp_path)
    state = _state(root)
    rebuilt: list = []
    monkeypatch.setattr(state, "_rebuild", lambda probes=None: rebuilt.append(probes))
    monkeypatch.setenv("TOOL_VERSION", "2")

    state._last_stale_check = 0
    assert state.ensure_fresh() is False, "a request that probes nothing rebuilds nothing"
    assert rebuilt == []

    probed = state.probe_environment()
    assert probed is not None
    assert state.ensure_fresh(probed) is True
    assert rebuilt == [probed[1]]


# Verifies: REQ-d00311-R
def test_the_environment_is_probed_at_most_once_per_minimum_age(tmp_path, monkeypatch):
    from elspais.server import state as state_module

    root = _repo(tmp_path)
    state = _state(root)
    assert state.probe_environment() is not None
    assert state.probe_environment() is None
    assert state.probe_environment(force=True) is not None, "a client asking for a fresh answer"
    monkeypatch.setattr(state_module, "PROBE_MIN_AGE", 0.0)
    assert state.probe_environment() is not None


# Verifies: REQ-d00311-R, REQ-d00313-C
def test_a_changed_environment_held_back_by_pending_work_is_disclosed_until_it_changes_back(
    tmp_path, monkeypatch
):
    from elspais.server import state as state_module
    from elspais.server.watch import graph_predates

    root = _repo(tmp_path)
    state = _state(root)
    monkeypatch.setattr(state_module, "PROBE_MIN_AGE", 0.0)
    monkeypatch.setattr(type(state.graph), "mutation_log", [object()], raising=False)
    monkeypatch.setenv("TOOL_VERSION", "2")

    assert state.ensure_fresh(state.probe_environment()) is False
    assert "target unit: environment probe 'tool' changed" in graph_predates(state.shared)

    monkeypatch.setenv("TOOL_VERSION", "1")
    assert state.ensure_fresh(state.probe_environment()) is False
    assert graph_predates(state.shared) == []


# Verifies: REQ-d00311-R
@pytest.mark.parametrize(
    ("method", "path", "probes"),
    [
        ("GET", "/api/run/checks", True),
        ("GET", "/api/export/checks", True),
        ("POST", "/mcp", True),
        ("GET", "/mcp", False),
        ("GET", "/api/dirty", False),
        ("GET", "/api/check-freshness", False),
        ("GET", "/api/search", False),
    ],
)
@pytest.mark.parametrize("prefix", ["", "/elspais"])
def test_only_a_request_whose_answer_depends_on_freshness_probes(method, path, probes, prefix):
    from starlette.requests import Request

    from elspais.server.middleware import AutoRefreshMiddleware

    middleware = AutoRefreshMiddleware(app=None, base_path=prefix)
    request = Request({"type": "http", "method": method, "path": prefix + path, "headers": []})
    assert middleware._asks_freshness(request) is probes


# Verifies: REQ-d00311-R
def test_a_rebuild_takes_the_digests_a_probe_just_measured_instead_of_probing_again(tmp_path):
    from elspais.mcp.shared_state import rebuild_shared_graph

    root = _repo(tmp_path)
    state = _state(root)
    (key,) = {w.probe.key for w in state._watch.probes}

    result = rebuild_shared_graph(state.shared, probes={key: "measured-just-now"})

    assert result["success"]
    assert probe_digests()[key] == "measured-just-now"


# --- the commit of a member's tree ---------------------------------------------

_COMMIT_CONFIG = """\
version = 5

[project]
name = "moves"
namespace = "REQ"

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

[scanning.test]
enabled = true
directories = ["tests"]
file_patterns = ["test_*.py"]
{scanning_extra}
[[scanning.test.targets]]
name = "unit"
reporter = "junit"
results = "junit.xml"
match = "source"

[rules.format]
require_hash = false
require_assertions = false
require_status = false
"""

_COMMIT_SPEC = """\
# Requirements

---

### REQ-d00001: One

## Assertions

A. The system SHALL do one.

*End* *One*
---
"""

_COMMIT_JUNIT = """\
<?xml version="1.0" encoding="UTF-8"?>
<testsuite name="s" tests="1">
  <testcase name="test_one" classname="tests.test_one" time="0.01"/>
</testsuite>
"""

_STAMP = "COMMIT"
_STAMPED = "0123456789abcdef0123456789abcdef01234567"
_OTHER_STAMPED = "fedcba9876543210fedcba9876543210fedcba98"


def _committed_repo(root: Path, *, stamp: str | None = None) -> Path:
    """A checkout whose one target ran at HEAD, so its result is fresh.

    No target declares an environment probe, so the commit is all that
    :meth:`AppState.probe_environment` watches. With *stamp*, the project
    declares the file ``COMMIT`` and the tree holds it, naming *stamp*.
    """
    from tests.core.graph_test_helpers import commit_tree, record_run

    root.mkdir(parents=True, exist_ok=True)
    extra = f'source_commit_file = "{_STAMP}"\n' if stamp is not None else ""
    (root / ".elspais.toml").write_text(
        _COMMIT_CONFIG.format(scanning_extra=extra), encoding="utf-8"
    )
    (root / "spec").mkdir()
    (root / "spec" / "reqs.md").write_text(_COMMIT_SPEC, encoding="utf-8")
    (root / "tests").mkdir()
    (root / "tests" / "test_one.py").write_text(
        "# Verifies: REQ-d00001-A\ndef test_one():\n    pass\n", encoding="utf-8"
    )
    if stamp is not None:
        (root / _STAMP).write_text(stamp + "\n", encoding="utf-8")
    commit_tree(root)
    record_run(root, "unit", {"junit.xml": _COMMIT_JUNIT})
    return root


def _carried_results(state) -> dict[str, bool]:
    from elspais.graph import NodeKind

    return {
        node.id: bool(node.get_field("carried"))
        for node in state.graph.iter_by_kind(NodeKind.RESULT)
    }


# Verifies: REQ-d00313-E
def test_a_new_commit_is_a_change_that_rebuilds_and_carries_the_results(tmp_path, monkeypatch):
    from elspais.server import state as state_module
    from tests.core.graph_test_helpers import advance_commit, git

    root = _committed_repo(tmp_path / "repo")
    produced = git(root, "rev-parse", "HEAD")
    state = _state(root)
    monkeypatch.setattr(state_module, "PROBE_MIN_AGE", 0.0)

    before = _carried_results(state)
    assert before, "the build read no result"
    assert not any(before.values()), "a result produced at the described commit is fresh"

    described = advance_commit(root)
    state._last_stale_check = 0
    assert state.ensure_fresh() is False, "no watched file changed: only the commit moved"
    assert _carried_results(state) == before

    probed = state.probe_environment(force=True)
    assert probed is not None, "nothing watches the commit"
    changes, _digests = probed
    (change,) = changes
    assert str(root) in change
    assert produced[:12] in change
    assert described[:12] in change

    assert state.ensure_fresh(probed) is True
    after = _carried_results(state)
    assert set(after) == set(before)
    assert all(after.values()), "results produced at the previous commit are carried"
    assert state.probe_environment(force=True) == ([], {}), "the rebuild recorded the new commit"


# Verifies: REQ-d00313-E
def test_an_unmoved_commit_is_no_change_and_rebuilds_nothing(tmp_path, monkeypatch):
    root = _committed_repo(tmp_path / "repo")
    state = _state(root)
    rebuilt: list = []
    monkeypatch.setattr(state, "_rebuild", lambda probes=None: rebuilt.append(probes))

    probed = state.probe_environment(force=True)
    assert probed == ([], {})
    state._last_stale_check = 0
    assert state.ensure_fresh(probed) is False
    assert rebuilt == []
    assert not any(_carried_results(state).values())


# Verifies: REQ-d00313-E
@pytest.mark.parametrize("declared", [True, False], ids=["declared", "undeclared"])
def test_a_declared_commit_file_is_watched_as_a_build_input(tmp_path, declared):
    import os

    root = _committed_repo(tmp_path / "repo", stamp=_STAMPED)
    if not declared:
        # The same file in the tree, but the project does not say it names the commit.
        toml = root / ".elspais.toml"
        toml.write_text(
            toml.read_text(encoding="utf-8").replace(f'source_commit_file = "{_STAMP}"\n', ""),
            encoding="utf-8",
        )
    state = _state(root)
    stamp = root / _STAMP

    assert (stamp in state._watch.files) is declared
    assert state.changed_files() == []

    stamp.write_text(_OTHER_STAMPED + "\n", encoding="utf-8")
    later = stamp.stat().st_mtime + 10
    os.utime(stamp, (later, later))

    assert (stamp in state.changed_files()) is declared
    assert state.is_stale() is declared
