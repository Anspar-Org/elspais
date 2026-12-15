"""Two callers that look for a daemon at the same moment start one between them.

A caller reads the daemon record and starts a daemon where it finds none.
Two callers that both read before either has written both find none; unless
the look and the start are one step, each starts its own process in the same
working tree, and the record names only the second.

The daemon is faked: what is under test is that the second caller looks after
the first has recorded its daemon, not the daemon itself.
"""

from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path

import pytest

from elspais.mcp import daemon
from elspais.mcp.daemon import _daemon_json_path, ensure_daemon, restart_daemon


def _quiet_daemon_module(monkeypatch) -> None:
    """Remove every effect of ensure_daemon that is not the look-then-start."""
    monkeypatch.setattr(daemon, "notify_registration", lambda repo_root: False)
    monkeypatch.setattr(daemon, "serving_difference", lambda info, repo_root: None)
    monkeypatch.setattr(daemon, "ensure_client_registered", lambda repo_root, info: True)
    monkeypatch.setattr(daemon, "resolve_client_pid", lambda: os.getpid())


# Verifies: REQ-o00075-B
def test_REQ_o00075_B_simultaneous_callers_start_one_daemon(tmp_path: Path, monkeypatch):
    _quiet_daemon_module(monkeypatch)
    starts: list[int] = []
    starts_lock = threading.Lock()

    def fake_start(repo_root, ttl_minutes=30, client_pid=None):
        with starts_lock:
            starts.append(client_pid)
            port = 50000 + len(starts)
        # A real start takes long enough for a second caller to look in
        # between; the record appears only once the daemon is serving.
        time.sleep(0.3)
        record = _daemon_json_path(repo_root)
        record.parent.mkdir(parents=True, exist_ok=True)
        # The test process stands in for the daemon so the record's pid is
        # one that is alive.
        record.write_text(json.dumps({"pid": os.getpid(), "port": port, "version": "test"}))
        return port

    monkeypatch.setattr(daemon, "start_daemon", fake_start)

    barrier = threading.Barrier(2)
    ports: list[int] = []
    errors: list[BaseException] = []

    def caller() -> None:
        try:
            barrier.wait()
            ports.append(ensure_daemon(tmp_path, ttl_minutes=30))
        except BaseException as exc:  # reported below, never swallowed
            errors.append(exc)

    threads = [threading.Thread(target=caller) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)

    assert errors == [], f"a caller failed: {errors!r}"
    assert len(starts) == 1, f"two callers started {len(starts)} daemons in one working tree"
    assert len(ports) == 2 and ports[0] == ports[1], f"the callers reached two daemons: {ports}"


# Verifies: REQ-o00075-G
def test_REQ_o00075_G_ensure_refused_by_cli_ttl_0_leaves_the_tree_untouched(
    tmp_path: Path, monkeypatch
):
    """A tree where no daemon may start gains no state directory from being asked."""
    monkeypatch.setattr(daemon, "notify_registration", lambda repo_root: False)

    with pytest.raises(RuntimeError, match=r"cli_ttl=0"):
        ensure_daemon(tmp_path, ttl_minutes=0)

    assert not (tmp_path / ".elspais").exists(), "a refused start wrote the tree's state directory"


# Verifies: REQ-o00075-G
def test_REQ_o00075_G_restart_refused_by_cli_ttl_0_leaves_the_tree_untouched(tmp_path: Path):
    result = restart_daemon(tmp_path, ttl_minutes=0)

    assert result["success"] is False
    assert "cli_ttl=0" in result["error"]
    assert not (tmp_path / ".elspais").exists(), "a refused restart wrote the state directory"
