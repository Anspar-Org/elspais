# Implements: REQ-d00010-A
"""Shared application state with auto-refresh.

Holds the in-memory FederatedGraph, config, and a snapshot of the files the
graph was built from. Detects changes to those files and rebuilds
automatically.
"""

from __future__ import annotations

import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from elspais.mcp.shared_state import SharedServerState, rebuild_shared_graph

#: The least time, in seconds, between two probes of the environment for
#: requests. A request answered within it reads the answer of the last probe.
PROBE_MIN_AGE = 5.0

if TYPE_CHECKING:
    from elspais.graph.federated import FederatedGraph
    from elspais.server.watch import WatchSet


@dataclass
class DetachedState:
    """Tracks rewind state for a single repo."""

    originating_branch: str
    originating_head: str


def _compute_allowed_roots(repo_root: Path, graph: FederatedGraph) -> list[Path]:
    """Derive the list of filesystem roots allowed for file serving.

    The federation being served is the authority on which roots are legitimate:
    every repository in it owns nodes the viewer must be able to open, whether
    the invoking repo named it directly or an associate's own declarations
    reached it. A repository that failed to load is included too — its root is
    where its files would be, and gating on load success would turn a build
    diagnostic into a silent access denial.
    """
    repo_resolved = repo_root.resolve()
    allowed: list[Path] = [repo_resolved]
    iter_repos = getattr(graph, "iter_repos", None)
    if iter_repos is None:
        return allowed
    for entry in iter_repos():
        candidate = Path(entry.repo_root).resolve()
        if candidate not in allowed:
            allowed.append(candidate)
    return allowed


class AppState:
    """Mutable application state shared by REST routes and MCP tools."""

    def __init__(
        self,
        graph: FederatedGraph,
        repo_root: Path,
        config: dict[str, Any],
        allowed_roots: list[Path] | None = None,
    ) -> None:
        # Single source of truth for graph/config, shared verbatim with the
        # MCP tools' _state when the MCP server is mounted (create_app passes
        # it to create_server). Both surfaces dereference this one holder, so
        # a rebuild-swap on either side is visible everywhere with nothing to
        # propagate or keep "in sync".
        self.shared = SharedServerState(
            {
                "graph": graph,
                "config": config,
                "working_dir": repo_root,
                "build_time": time.time(),
            }
        )
        self.repo_root = repo_root
        self._allowed_roots_override = allowed_roots
        self._mtimes: dict[str, float] = {}
        self._watch: WatchSet | None = None
        self._last_stale_check = 0.0
        # Implements: REQ-d00311-R
        # The probe digests the served graph's judgements saw; when the
        # environment was last probed again; and what changed in it where
        # pending mutations held a rebuild back.
        self._probe_digests: dict[tuple[str, str], str] = {}
        # Implements: REQ-d00313-E
        # The commit of each member's tree when the served graph was built.
        self._commits: dict[str, str] = {}
        self._last_probe = 0.0
        self._probe_lock = threading.Lock()
        self._environment_changed: list[str] = []
        self.snapshot_mtimes()
        # Implements: REQ-d00313-C
        # Published on the holder so every surface reading this graph can
        # disclose that it predates files on disk, the MCP tools included.
        self.shared.graph_predates = self.changed_files
        self.shared.environment_predates = lambda: list(self._environment_changed)
        # Change-detection state that lives outside the holder — this object's
        # mtime snapshot, and the config fingerprint recorded for the server
        # this object belongs to. Every rebuild must bring both forward,
        # including one reached through an MCP tool that knows nothing about
        # this object; registering them as hooks is what makes that true of
        # the one rebuild routine instead of each caller (REQ-p00004-O).
        self.shared.post_rebuild_hooks.append(self.snapshot_mtimes)
        self.shared.post_rebuild_hooks.append(self._refresh_daemon_config_hash)
        # Per-repo detached HEAD tracking (for rewind)
        self._repo_detached: dict[str, DetachedState] = {}

    @property
    def graph(self) -> FederatedGraph:
        return self.shared["graph"]

    @graph.setter
    def graph(self, value: FederatedGraph) -> None:
        self.shared["graph"] = value

    @property
    def allowed_roots(self) -> list[Path]:
        """Filesystem roots this server may serve files from.

        Derived from the live graph on each read rather than recorded at
        construction: a rebuild can bring new repositories into the federation,
        and an allowlist frozen at startup would refuse the files those
        repositories own. An explicitly supplied list is honoured verbatim.
        """
        if self._allowed_roots_override is not None:
            return self._allowed_roots_override
        return _compute_allowed_roots(self.repo_root, self.graph)

    @property
    def build_time(self) -> float:
        """When the live graph was last built from disk.

        Lives in the shared holder, not on AppState: the MCP save/refresh
        tools rebuild and swap the graph through the holder, and a
        build_time only this object could update would stay behind, making
        the viewer's staleness check report freshly-saved files as changed.
        """
        return self.shared["build_time"]

    @build_time.setter
    def build_time(self, value: float) -> None:
        self.shared["build_time"] = value

    @property
    def config(self) -> dict[str, Any]:
        return self.shared["config"]

    @config.setter
    def config(self, value: dict[str, Any]) -> None:
        self.shared["config"] = value

    def enter_detached(self, repo_name: str, branch: str, head_commit: str) -> None:
        """Record that a repo has rewound from its branch tip."""
        self._repo_detached[repo_name] = DetachedState(
            originating_branch=branch,
            originating_head=head_commit,
        )

    def leave_detached(self, repo_name: str) -> None:
        """Clear detached state for a specific repo."""
        self._repo_detached.pop(repo_name, None)

    @property
    def is_detached(self) -> bool:
        """True if any repo is in detached HEAD state."""
        return len(self._repo_detached) > 0

    def is_repo_detached(self, repo_name: str) -> bool:
        """Check if a specific repo is detached."""
        return repo_name in self._repo_detached

    def get_detached_state(self, repo_name: str) -> DetachedState | None:
        """Get detached state for a repo, or None."""
        return self._repo_detached.get(repo_name)

    @classmethod
    def from_config(
        cls,
        repo_root: Path,
        config: dict[str, Any] | None = None,
    ) -> AppState:
        """Build graph from config and create state."""
        from elspais.config import get_config
        from elspais.graph.factory import build_graph

        if config is None:
            config = get_config(start_path=repo_root, quiet=True)
        graph = build_graph(config=config, repo_root=repo_root)
        graph.load_comments()
        return cls(
            graph=graph,
            repo_root=repo_root,
            config=config,
        )

    # Implements: REQ-p00004-J, REQ-d00313-A+B
    def snapshot_mtimes(self) -> None:
        """Record what the served graph was built from, and each file's modification time.

        The set covers every member of the federation and the output area of
        every test target, and the configuration documents, so a long-running
        server notices a configuration edit (REQ-p00004-J) and results written
        after it built its graph (REQ-d00313-B).
        """
        from elspais.server.watch import snapshot, tree_commits, watch_set
        from elspais.utilities.fingerprint import probe_digests

        self._watch = watch_set(self._members())
        self._mtimes = snapshot(self._watch)
        # Implements: REQ-d00311-R
        self._probe_digests = probe_digests()
        # Implements: REQ-d00313-E
        self._commits = tree_commits(self._watch)
        self._environment_changed = []

    def _members(self) -> list[tuple[Path, dict[str, Any]]]:
        """The root and configuration of every member of the served federation."""
        iter_repos = getattr(self.graph, "iter_repos", None)
        if iter_repos is None:
            return [(self.repo_root, self.config)]
        return [(Path(entry.repo_root), entry.config or {}) for entry in iter_repos()]

    # Implements: REQ-p00004-O
    def _refresh_daemon_config_hash(self) -> None:
        """Bring the recorded config fingerprint forward after a rebuild.

        The rebuild re-read configuration from disk, so the fingerprint a CLI
        staleness check compares against must move with it or the CLI tears
        down a server that is already serving exactly that configuration.

        This is registered as a hook rather than performed by the rebuild
        routine so that it happens only for the process that actually owns the
        daemon record — the one serving the graph the daemon file describes. A
        different process rebuilding its own private graph in the same
        repository must not stamp this daemon record: a fingerprint that is falsely
        current suppresses a restart that is needed, which is worse than the
        needless restart a stale one costs.
        """
        from elspais.mcp.daemon import refresh_daemon_config_hash

        refresh_daemon_config_hash(self.repo_root)

    # Implements: REQ-p00015-E, REQ-d00313-A+D
    def changed_files(self) -> list[Path]:
        """The files the served graph was built from that changed since it was built."""
        from elspais.server.watch import changed_files

        if self._watch is None:
            return []
        return changed_files(self._watch, self._mtimes)

    # Implements: REQ-p00015-E
    def is_stale(self) -> bool:
        """Check if any file the served graph was built from changed since its build."""
        return bool(self.changed_files())

    # Implements: REQ-d00311-R
    def probe_environment(
        self, *, force: bool = False
    ) -> tuple[list[str], dict[tuple[str, str], str]] | None:
        """Probe the environment of every test target again, at most once per minimum age.

        The commit of each member's tree is read again on the same occasions.
        A toolchain changes without touching a file, so a request whose
        answer depends on the freshness of results asks for this before it is
        answered. Returns the changes against what the served graph's
        judgements saw and the digests just measured, or ``None`` where no
        probe ran: nothing is watched, or the last probe is younger than
        ``PROBE_MIN_AGE`` seconds, so a burst of requests pays for one probe.
        *force* probes whatever the age, for a request whose client asked for
        a fresh answer. A probe can take a while, so the caller runs this off
        the event loop.
        """
        from elspais.server.watch import commit_changes, environment_changes

        if self._watch is None or not (self._watch.probes or self._watch.commits):
            return None
        with self._probe_lock:
            now = time.time()
            if not force and now - self._last_probe < PROBE_MIN_AGE:
                return None
            self._last_probe = now
            changes, digests = environment_changes(self._watch, self._probe_digests)
            # Implements: REQ-d00313-E
            # A commit moves without touching a watched file, and it decides
            # which results are carried.
            changes.extend(commit_changes(self._watch, self._commits))
            return changes, digests

    # Implements: REQ-p00015-F, REQ-p00015-B, REQ-p00019-B, REQ-d00311-R
    def ensure_fresh(
        self, probed: tuple[list[str], dict[tuple[str, str], str]] | None = None
    ) -> bool:
        """Rebuild graph if files changed, or if *probed* found the environment changed.

        Returns True only when a rebuild completed and the new graph is the
        one now being served. A rebuild that was skipped (throttled, pending
        mutations, nothing stale) and a rebuild that was attempted and failed
        both return False: the caller must never be told an effect occurred
        that is not present in the served graph (REQ-p00015-F). A failure is
        reported with its cause on stderr rather than being swallowed
        (REQ-p00015-B).

        Throttled to at most one mtime check per second. A changed
        environment is never throttled, because the probe that found it
        already is.

        *probed* is what :meth:`probe_environment` returned. A rebuild for a
        changed environment takes the digests just measured rather than
        probing again.

        NEVER rebuilds over pending in-memory mutations: an auto-rebuild is
        a silent discard of every writer's unsaved work, the exact loss the
        mutation-history guards exist to prevent. Discarding requires an
        explicit, tip-guarded revert/reload/refresh. Implements: REQ-o00062-N
        """
        environment, digests = probed if probed is not None else ([], {})
        # What the latest probe found is what is disclosed, so an environment
        # that changed back stops being reported. A rebuild clears it.
        if probed is not None:
            self._environment_changed = list(environment)
        now = time.time()
        if not environment and now - self._last_stale_check < 1.0:
            return False
        self._last_stale_check = now
        # The pending-mutations check and the rebuild must be one atomic
        # unit: a writer landing a mutation between the check and the swap
        # would have its accepted work silently discarded by the rebuild.
        with self.shared.write_lock:
            try:
                has_pending = len(self.graph.mutation_log) > 0
            except AttributeError, TypeError:
                has_pending = False
            if has_pending:
                return False
            if not environment and not self.is_stale():
                return False
            try:
                self._rebuild(probes=digests)
            except Exception as exc:
                # Tolerated failure (visible, not swallowed): keep serving the
                # previous graph rather than crashing on a bad file state.
                print(
                    f"warning: auto-refresh rebuild failed, keeping old graph: {exc}",
                    file=sys.stderr,
                )
                return False
            return True

    # Implements: REQ-p00004-J, REQ-p00004-O, REQ-p00015-F
    def _rebuild(self, probes: dict[tuple[str, str], str] | None = None) -> None:
        """Rebuild the graph from disk through the one shared rebuild routine.

        This object owns no rebuild logic of its own. ``rebuild_shared_graph``
        re-reads config, publishes config and graph together under the shared
        write lock, and runs the post-rebuild hooks — this object's mtime
        re-snapshot and its daemon-fingerprint sync among them. It is the same
        routine the explicit reload surfaces reach, so every path leaves
        identical state behind it.

        Raises on failure so ``ensure_fresh()`` keeps serving the previous
        graph and reports honestly that no rebuild happened.
        """
        result = rebuild_shared_graph(self.shared, probes=probes)
        if not result.get("success"):
            raise RuntimeError(result.get("message", "graph rebuild failed"))
